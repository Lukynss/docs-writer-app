# =============================================================================
# DOCS WRITER — minimalistický editor, který text napíše za tebe
# =============================================================================

import contextlib
import json
import logging
import math
import os
import queue
import re
import threading
import time
import random
import unicodedata
import urllib.request
import webbrowser

import objc
import tkinter as tk
from tkinter import messagebox
import customtkinter as ctk
from packaging.version import parse as _parse_version
from pynput import keyboard
import pynput._util.darwin
import pynput.keyboard._darwin
import Quartz

# macOS 26 vyžaduje, aby se TIS* API (čtení rozložení klávesnice) volalo jen
# z hlavního vlákna — jinak systém proces zabije (SIGTRAP v
# dispatch_assert_queue). pynput je ale volá z vlákna listeneru, takže
# rozložení načteme přes _prime_keycode_context() na hlavním vlákně (až po
# vytvoření Tk okna — dřívější volání by inicializovalo NSApplication a
# rozbilo Tk) a pynputu podstrčíme nakešovanou hodnotu.
_KEYCODE_CONTEXT = None
_ORIG_KEYCODE_CONTEXT = pynput._util.darwin.keycode_context


def _prime_keycode_context():
    global _KEYCODE_CONTEXT
    with _ORIG_KEYCODE_CONTEXT() as ctx:
        _KEYCODE_CONTEXT = ctx


@contextlib.contextmanager
def _cached_keycode_context():
    yield _KEYCODE_CONTEXT


pynput._util.darwin.keycode_context = _cached_keycode_context
pynput.keyboard._darwin.keycode_context = _cached_keycode_context

import licensing   # paywall — zatím vypnutý, viz PAYMENTS.md

APP_VERSION = "3.2.1"
GITHUB_REPO = "Lukynss/docs-writer-app"
RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases"
UPDATE_API   = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"

# ── Téma: podle loga ──────────────────────────────────────────────────────────
# Vše vychází z původního loga: jeho modrá (#4F6FFF → #2A3D99) je jediný
# akcent, rám je tmavě modrý ve stejném odstínu, list má ohnutý roh jako
# papír v logu a právě dopsaný kousek textu je modrý s kurzorem — přesně
# jako rozepsaný poslední řádek v logu. Písmo je systémové SF, bez ozdob.
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

LOGO_BLUE     = "#4F6FFF"   # modrá z loga a ikony aplikace
LOGO_DEEP     = "#2A3D99"   # tmavý konec přechodu v ikoně

DESK          = "#121630"   # plocha kolem listu — tmavá modrá loga
SPINE         = "#0D1024"   # boční panel
SPINE_LINE    = "#1F2547"   # 1px oddělovače v panelu
CONTROL       = "#1D2344"   # tlačítka a klávesy v panelu
CONTROL_HOVER = "#272F58"
TRACK         = "#262D52"   # neaktivní část slideru a segmentů
EDGE          = "#38416F"   # obrys vedlejších tlačítek
PRIMARY       = "#4560F0"   # hlavní akce a modrý text na listu (logo, o tón hlubší
PRIMARY_HOVER = LOGO_BLUE   # kvůli kontrastu bílého písma)

PAPER         = "#FAFAFC"   # list — chladná bílá jako papír v logu
PAPER_RULE    = "#E4E6F0"   # linky a rámečky na listu
PAPER_FOLD    = "#D9DCE8"   # ohnutý roh listu
INK           = "#1B1F33"   # napsaný text
INK_SOFT      = "#6A7091"   # popisky na listu
PENCIL        = "#A3A7B8"   # text, který se teprve napíše (šedé řádky loga)
FRESH_CHARS   = 28          # kolik posledních znaků svítí modře u kurzoru

NOTE          = "#FFF2C2"   # žlutý lístek s upozorněním
NOTE_INK      = "#5B4706"
NOTE_BUTTON   = "#F4DD8D"
NOTE_HOVER    = "#EDD06A"

T_PRI   = "#EEF0FA"   # hlavní text na tmavé ploše
T_SEC   = "#A8AECB"   # popisky
T_TER   = "#7B82A6"   # nápovědy a metadata
LIVE    = "#8FA2FF"   # právě se píše
SUCCESS = "#9BD3A6"
WARN    = "#E9C47A"
DANGER  = "#EE9A90"

PAGE_FONT_SIZE = 16
PAGE_MEASURE   = 74          # cílová délka řádku na listu (znaků)

# ── Uživatelské nastavení (jazyk + zkratky, vedle license.json) ───────────────
CONFIG_DIR  = os.path.expanduser("~/Library/Application Support/Docs Writer")
CONFIG_PATH = os.path.join(CONFIG_DIR, "settings.json")

DEFAULT_HOTKEY_TOGGLE = "<ctrl>+<shift>+v"
DEFAULT_HOTKEY_STOP   = "<esc>"


def _load_settings() -> dict:
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_settings(cfg: dict):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = f"{CONFIG_PATH}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, CONFIG_PATH)
    except Exception:
        pass


# ── Lokalizace ────────────────────────────────────────────────────────────────
# tr(key) vrací text v aktuálním jazyce; chybějící klíč spadne na češtinu.

LANGUAGES = {"cs": "Čeština", "en": "English", "de": "Deutsch"}

STRINGS = {
    "cs": {
        "eta_done": "hotovo",
        "eta_left": "zbývá {t}",
        "eta_est": "zabere asi {t}",
        "sl_wpm": "Slov za minutu",
        "perm_open": "Otevřít nastavení",
        "perm_note": "Než začnu psát, povol mi v macOS Zpřístupnění a Sledování vstupu.",
        "acc_off": "Zpřístupnění není povoleno",
        "permissions_checking": "Ověřuji oprávnění…",
        "btn_paste": "Vložit text",
        "btn_clear": "Vymazat",
        "badge_error": "Chyba při psaní",
        "sec_speed":     "Rychlost",
        "sec_style":     "Styl psaní",
        "sl_jitter":     "Rozptyl úderů",
        "sl_sentence":   "Pauza po větě",
        "sl_thinking":   "Zamyšlení",
        "sl_typos":      "Překlepy",
        "off":           "vypnuto",
        "sec_history":   "Historie dokumentu",
        "rev_breaks":    "Revizní pauzy",
        "rev_hint":      "Delší přestávky (~3–7 s) rozdělí historii verzí jako u člověka.",
        "sl_rev_every":  "Zhruba každých",
        "lang_label":    "Jazyk",
        "sec_hotkeys":   "Klávesové zkratky",
        "hk_toggle":     "Start / pauza",
        "hk_stop":       "Stop",
        "hk_press":      "Stiskni zkratku…",
        "cd_switch":     "Klikni do dokumentu, kam mám psát",
        "btn_tutorial":  "Jak to funguje",
        "btn_updates":   "Zkontrolovat aktualizace",
        "acc_on":        "Zpřístupnění povoleno",
        "new_session":   "Nový dokument",
        "badge_ready":   "Připraveno",
        "badge_typing":  "Píšu",
        "badge_break":   "Přestávka",
        "badge_paused":  "Pozastaveno",
        "badge_done":    "Dopsáno",
        "badge_stopped": "Zastaveno",
        "badge_perm":    "Chybí oprávnění",
        "badge_in":      "Začínám za {n} s",
        "btn_stop":      "Stop",
        "btn_start":     "Start",
        "btn_pause":     "Pauza",
        "btn_resume":    "Pokračovat",
        "chars_zero":    "0 znaků",
        "chars_fmt":     "{c} znaků · {w} slov",
        "ph_src":        "Sem vlož text… a já ho napíšu za tebe.",
        "hint_bar":      "{toggle} start/pauza   ·   {stop} stop",
        "upd_checking":  "Kontroluji…",
        "upd_fail":      "Kontrola selhala. Zkus to později.",
        "upd_download":  "Stáhnout v{v}",
        "upd_new":       "Je k dispozici nová verze!",
        "upd_latest":    "Máš nejnovější verzi (v{v})",
        "warn_title":    "Chybí oprávnění Zpřístupnění",
        "warn_body":     "macOS blokuje simulované klávesy — nic by se "
                         "nenapsalo.\n\nPovol Docs Writer v: Nastavení → "
                         "Soukromí a zabezpečení → Zpřístupnění.\n\nPozor: po "
                         "každé aktualizaci aplikace je potřeba starý záznam "
                         "ze seznamu smazat (−) a aplikaci přidat znovu (+).",
        "tut_title":     "Tutoriál — Docs Writer",
        "tut_h_what":    "K čemu Docs Writer je",
        "tut_p_what":    "Vloží se mu text a on ho „napíše“ do jakékoliv "
                         "aplikace — Google Docs, Word, Notion, prohlížeč… — "
                         "znak po znaku, jako by ho psal člověk. Náhodné "
                         "prodlevy, pauzy po větách, zamyšlení i občasné "
                         "překlepy, které si sám opraví backspacem.",
        "tut_h_perm":    "Co musíš povolit (macOS)",
        "tut_p_perm":    "Bez těchto oprávnění se okno otevře, ale nic se "
                         "nenapíše:\n\n"
                         "1.  Zpřístupnění — posílání kláves.\n"
                         "     Nastavení → Soukromí a zabezpečení → "
                         "Zpřístupnění → tlačítkem + přidej Docs Writer "
                         "a zapni přepínač.\n"
                         "2.  Sledování vstupu — globální zkratky ({toggle}, "
                         "{stop}).\n"
                         "     Nastavení → Soukromí a zabezpečení → Sledování "
                         "vstupu → povol Docs Writer.\n\n"
                         "Po aktualizaci aplikace bere macOS aplikaci jako "
                         "novou — starý záznam smaž tlačítkem − a přidej ji "
                         "znovu přes +.\n\n"
                         "Při spouštění ze zdrojáku se povoluje Terminál "
                         "(nebo IDE), ne Docs Writer.",
        "tut_h_use":     "Jak to použít",
        "tut_p_use":     "1.  Vlož text na list papíru uprostřed okna.\n"
                         "2.  Klikni Start (nebo zmáčkni {toggle} — funguje "
                         "odkudkoliv).\n"
                         "3.  Během 4sekundového odpočtu klikni do cílového "
                         "okna.\n"
                         "4.  Na listu uvidíš, kam psaní došlo — napsaný text "
                         "ztmavne, zbytek zůstává světle šedý a modrý kurzor "
                         "jede za ním.\n"
                         "5.  {toggle} = pauza / pokračovat, {stop} nebo Stop "
                         "= konec.",
        "tut_h_style":   "Styl psaní (sidebar)",
        "tut_p_style":   "•  WPM — rychlost psaní ve slovech za minutu.\n"
                         "•  Rozptyl úderů — jak moc se liší tempo "
                         "jednotlivých kláves. 0 % = robot, 90 % = hodně "
                         "nevyrovnané psaní.\n"
                         "•  Pauza po větě — základní délka zastavení po "
                         "tečce, čárce a novém odstavci.\n"
                         "•  Zamyšlení — šance, že se před slovem na chvíli "
                         "zastaví (0.5–1.8 s), jako když člověk přemýšlí co "
                         "dál.\n"
                         "•  Překlepy — šance na úder vedlejší klávesy s "
                         "okamžitou opravou. Nastav 0 pro vypnutí.",
        "tut_h_rev":     "Revizní pauzy a historie dokumentu",
        "tut_p_rev":     "Google Docs (i Word online) ukládá průběžně a z "
                         "pauz ve psaní skládá historii verzí. Když se text "
                         "„napíše“ jedním tahem bez přestávky, v historii to "
                         "vypadá podezřele strojově.\n\nRevizní pauzy proto "
                         "zhruba v nastaveném intervalu udělají delší "
                         "přestávku (3–7 s) na hranici slova — dokument se "
                         "uloží a historie pak vypadá jako přirozené lidské "
                         "psaní po částech. Pro delší texty klidně nastav "
                         "interval na 30–60 s.",
        "tut_h_keys":    "Vlastní zkratky",
        "tut_p_keys":    "V sidebaru v sekci Klávesové zkratky klikni na "
                         "tlačítko u akce a stiskni novou kombinaci — uloží "
                         "se a platí hned, i globálně.",
        "tut_h_tips":    "Tipy",
        "tut_p_tips":    "•  Všechna nastavení jdou měnit i za běhu psaní.\n"
                         "•  {stop} funguje globálně — nemusíš se přepínat "
                         "zpátky.\n"
                         "•  Diakritika a jakýkoliv jazyk fungují (znaky se "
                         "posílají jako Unicode).",
        "lic_title":     "Docs Writer — licence",
        "lic_expired":   "Zkušební doba vypršela",
        "lic_trial_days":"Zkušební doba — zbývá {d} dní",
        "lic_key_ph":    "Licenční klíč z Gumroadu",
        "lic_checking":  "Ověřuji…",
        "lic_btn_activate": "Aktivovat",
        "lic_btn_buy":   "Koupit licenci",
    },
    "en": {
        "eta_done": "done",
        "eta_left": "{t} left",
        "eta_est": "takes about {t}",
        "sl_wpm": "Words per minute",
        "perm_open": "Open settings",
        "perm_note": "Before I can type, allow Accessibility and Input Monitoring in macOS.",
        "acc_off": "Accessibility is not allowed",
        "permissions_checking": "Checking permissions…",
        "btn_paste": "Paste text",
        "btn_clear": "Clear",
        "badge_error": "Typing error",
        "sec_speed":     "Speed",
        "sec_style":     "Typing style",
        "sl_jitter":     "Keystroke variance",
        "sl_sentence":   "Sentence pause",
        "sl_thinking":   "Thinking pauses",
        "sl_typos":      "Typos",
        "off":           "off",
        "sec_history":   "Document history",
        "rev_breaks":    "Revision breaks",
        "rev_hint":      "Longer breaks (~3–7 s) split the version history the way a person would.",
        "sl_rev_every":  "Roughly every",
        "lang_label":    "Language",
        "sec_hotkeys":   "Keyboard shortcuts",
        "hk_toggle":     "Start / pause",
        "hk_stop":       "Stop",
        "hk_press":      "Press a shortcut…",
        "cd_switch":     "Click into the document I should write in",
        "btn_tutorial":  "How it works",
        "btn_updates":   "Check for updates",
        "acc_on":        "Accessibility enabled",
        "new_session":   "New document",
        "badge_ready":   "Ready",
        "badge_typing":  "Writing",
        "badge_break":   "Taking a break",
        "badge_paused":  "Paused",
        "badge_done":    "Finished",
        "badge_stopped": "Stopped",
        "badge_perm":    "Permission missing",
        "badge_in":      "Starting in {n} s",
        "btn_stop":      "Stop",
        "btn_start":     "Start",
        "btn_pause":     "Pause",
        "btn_resume":    "Resume",
        "chars_zero":    "0 characters",
        "chars_fmt":     "{c} characters · {w} words",
        "ph_src":        "Paste your text here… and I'll write it for you.",
        "hint_bar":      "{toggle} start/pause   ·   {stop} stop",
        "upd_checking":  "Checking…",
        "upd_fail":      "Check failed. Please try again later.",
        "upd_download":  "Download v{v}",
        "upd_new":       "A new version is available!",
        "upd_latest":    "You're up to date (v{v})",
        "warn_title":    "Accessibility permission missing",
        "warn_body":     "macOS is blocking simulated keystrokes — nothing "
                         "would be typed.\n\nAllow Docs Writer in: System "
                         "Settings → Privacy & Security → Accessibility.\n\n"
                         "Note: after every app update you must remove the "
                         "old entry (−) and add the app again (+).",
        "tut_title":     "Tutorial — Docs Writer",
        "tut_h_what":    "What Docs Writer does",
        "tut_p_what":    "Paste in a text and it \"types\" it into any other "
                         "application — Google Docs, Word, Notion, a "
                         "browser… — character by character, like a human "
                         "typist. Random delays, pauses after sentences, "
                         "thinking breaks and occasional typos it fixes "
                         "itself with backspace.",
        "tut_h_perm":    "What you must allow (macOS)",
        "tut_p_perm":    "Without these permissions the window opens but "
                         "nothing gets typed:\n\n"
                         "1.  Accessibility — sending keystrokes.\n"
                         "     System Settings → Privacy & Security → "
                         "Accessibility → add Docs Writer with + and enable "
                         "the switch.\n"
                         "2.  Input Monitoring — global shortcuts ({toggle}, "
                         "{stop}).\n"
                         "     System Settings → Privacy & Security → Input "
                         "Monitoring → allow Docs Writer.\n\n"
                         "After an app update macOS treats the app as new — "
                         "remove the old entry with − and add it again "
                         "with +.\n\n"
                         "When running from source, grant the permission to "
                         "Terminal (or your IDE), not Docs Writer.",
        "tut_h_use":     "How to use it",
        "tut_p_use":     "1.  Paste your text onto the sheet of paper.\n"
                         "2.  Click Start (or press {toggle} — works from "
                         "anywhere).\n"
                         "3.  During the 4-second countdown click into the "
                         "target window.\n"
                         "4.  Watch the page — written text turns dark, the "
                         "rest stays light grey and a blue cursor follows "
                         "along.\n"
                         "5.  {toggle} = pause / resume, {stop} or Stop = "
                         "end.",
        "tut_h_style":   "Typing style (sidebar)",
        "tut_p_style":   "•  WPM — typing speed in words per minute.\n"
                         "•  Keystroke variance — how much the per-key tempo "
                         "varies. 0 % = robot, 90 % = very uneven typing.\n"
                         "•  Sentence pause — base pause after a period, "
                         "comma or new paragraph.\n"
                         "•  Thinking pauses — chance of a short stop before "
                         "a word (0.5–1.8 s), like a human thinking ahead.\n"
                         "•  Typos — chance of hitting a neighbouring key "
                         "with an instant fix. Set 0 to disable.",
        "tut_h_rev":     "Revision breaks and document history",
        "tut_p_rev":     "Google Docs (and Word online) saves continuously "
                         "and builds the version history from pauses in "
                         "typing. Text \"typed\" in one uninterrupted go "
                         "looks suspiciously machine-like in the history."
                         "\n\nRevision breaks therefore insert a longer "
                         "pause (3–7 s) at a word boundary roughly at the "
                         "configured interval — the document saves and the "
                         "history looks like natural human writing in "
                         "chunks. For longer texts feel free to set the "
                         "interval to 30–60 s.",
        "tut_h_keys":    "Custom shortcuts",
        "tut_p_keys":    "In the sidebar under Keyboard shortcuts click the "
                         "button next to an action and press a new "
                         "combination — it is saved and takes effect "
                         "immediately, globally too.",
        "tut_h_tips":    "Tips",
        "tut_p_tips":    "•  All settings can be changed while typing is "
                         "running.\n"
                         "•  {stop} works globally — no need to switch back."
                         "\n"
                         "•  Diacritics and any language work (characters "
                         "are sent as Unicode).",
        "lic_title":     "Docs Writer — License",
        "lic_expired":   "Trial period has expired",
        "lic_trial_days":"Trial — {d} days remaining",
        "lic_key_ph":    "License key from Gumroad",
        "lic_checking":  "Verifying…",
        "lic_btn_activate": "Activate",
        "lic_btn_buy":   "Buy license",
    },
    "de": {
        "eta_done": "fertig",
        "eta_left": "noch {t}",
        "eta_est": "dauert ca. {t}",
        "sl_wpm": "Wörter pro Minute",
        "perm_open": "Einstellungen öffnen",
        "perm_note": "Bevor ich schreiben kann, erlaube Bedienungshilfen und Eingabeüberwachung in macOS.",
        "acc_off": "Bedienungshilfen nicht erlaubt",
        "permissions_checking": "Berechtigungen werden geprüft…",
        "btn_paste": "Einfügen",
        "btn_clear": "Leeren",
        "badge_error": "Schreibfehler",
        "sec_speed":     "Tempo",
        "sec_style":     "Schreibstil",
        "sl_jitter":     "Anschlag-Streuung",
        "sl_sentence":   "Satzpause",
        "sl_thinking":   "Nachdenken",
        "sl_typos":      "Tippfehler",
        "off":           "aus",
        "sec_history":   "Dokumentverlauf",
        "rev_breaks":    "Revisionspausen",
        "rev_hint":      "Längere Pausen (~3–7 s) teilen den Versionsverlauf wie bei einem Menschen.",
        "sl_rev_every":  "Etwa alle",
        "lang_label":    "Sprache",
        "sec_hotkeys":   "Tastenkürzel",
        "hk_toggle":     "Start / Pause",
        "hk_stop":       "Stopp",
        "hk_press":      "Kürzel drücken…",
        "cd_switch":     "Klicke in das Dokument, in das ich schreiben soll",
        "btn_tutorial":  "So funktioniert's",
        "btn_updates":   "Nach Updates suchen",
        "acc_on":        "Bedienungshilfen erlaubt",
        "new_session":   "Neues Dokument",
        "badge_ready":   "Bereit",
        "badge_typing":  "Schreibe",
        "badge_break":   "Pause",
        "badge_paused":  "Pausiert",
        "badge_done":    "Fertig",
        "badge_stopped": "Gestoppt",
        "badge_perm":    "Berechtigung fehlt",
        "badge_in":      "Start in {n} s",
        "btn_stop":      "Stopp",
        "btn_start":     "Start",
        "btn_pause":     "Pause",
        "btn_resume":    "Weiter",
        "chars_zero":    "0 Zeichen",
        "chars_fmt":     "{c} Zeichen · {w} Wörter",
        "ph_src":        "Füge deinen Text hier ein… und ich schreibe ihn für dich.",
        "hint_bar":      "{toggle} Start/Pause   ·   {stop} Stopp",
        "upd_checking":  "Prüfe…",
        "upd_fail":      "Prüfung fehlgeschlagen. Später erneut versuchen.",
        "upd_download":  "v{v} herunterladen",
        "upd_new":       "Eine neue Version ist verfügbar!",
        "upd_latest":    "Du hast die neueste Version (v{v})",
        "warn_title":    "Bedienungshilfen-Berechtigung fehlt",
        "warn_body":     "macOS blockiert simulierte Tastenanschläge — es "
                         "würde nichts getippt.\n\nErlaube Docs Writer in: "
                         "Systemeinstellungen → Datenschutz & Sicherheit → "
                         "Bedienungshilfen.\n\nHinweis: Nach jedem Update "
                         "der App musst du den alten Eintrag entfernen (−) "
                         "und die App neu hinzufügen (+).",
        "tut_title":     "Tutorial — Docs Writer",
        "tut_h_what":    "Wofür Docs Writer ist",
        "tut_p_what":    "Füge einen Text ein und er wird in jede andere "
                         "Anwendung „getippt“ — Google Docs, Word, Notion, "
                         "Browser… — Zeichen für Zeichen, wie von einem "
                         "Menschen. Zufällige Verzögerungen, Pausen nach "
                         "Sätzen, Nachdenkpausen und gelegentliche "
                         "Tippfehler, die er selbst mit Backspace "
                         "korrigiert.",
        "tut_h_perm":    "Was du erlauben musst (macOS)",
        "tut_p_perm":    "Ohne diese Berechtigungen öffnet sich das Fenster, "
                         "aber es wird nichts getippt:\n\n"
                         "1.  Bedienungshilfen — Tasten senden.\n"
                         "     Systemeinstellungen → Datenschutz & "
                         "Sicherheit → Bedienungshilfen → Docs Writer mit + "
                         "hinzufügen und Schalter aktivieren.\n"
                         "2.  Eingabeüberwachung — globale Kürzel ({toggle}, "
                         "{stop}).\n"
                         "     Systemeinstellungen → Datenschutz & "
                         "Sicherheit → Eingabeüberwachung → Docs Writer "
                         "erlauben.\n\n"
                         "Nach einem Update behandelt macOS die App als neu "
                         "— alten Eintrag mit − entfernen und die App mit + "
                         "neu hinzufügen.\n\n"
                         "Beim Start aus dem Quellcode wird das Terminal "
                         "(oder die IDE) berechtigt, nicht Docs Writer.",
        "tut_h_use":     "So benutzt du es",
        "tut_p_use":     "1.  Füge den Text auf das Blatt Papier ein.\n"
                         "2.  Klicke Start (oder drücke {toggle} — "
                         "funktioniert überall).\n"
                         "3.  Klicke während des 4-Sekunden-Countdowns in "
                         "das Zielfenster.\n"
                         "4.  Auf dem Blatt siehst du den Fortschritt — "
                         "Geschriebenes wird dunkel, der Rest bleibt hellgrau "
                         "und ein blauer Cursor folgt.\n"
                         "5.  {toggle} = Pause / Weiter, {stop} oder Stopp = "
                         "Ende.",
        "tut_h_style":   "Schreibstil (Sidebar)",
        "tut_p_style":   "•  WPM — Schreibtempo in Wörtern pro Minute.\n"
                         "•  Anschlag-Streuung — wie stark das Tempo der "
                         "einzelnen Tasten variiert. 0 % = Roboter, 90 % = "
                         "sehr unregelmäßig.\n"
                         "•  Satzpause — Grundpause nach Punkt, Komma und "
                         "neuem Absatz.\n"
                         "•  Nachdenken — Chance, vor einem Wort kurz "
                         "anzuhalten (0,5–1,8 s), wie ein Mensch, der "
                         "überlegt.\n"
                         "•  Tippfehler — Chance auf eine Nachbartaste mit "
                         "sofortiger Korrektur. 0 = deaktiviert.",
        "tut_h_rev":     "Revisionspausen und Dokumentverlauf",
        "tut_p_rev":     "Google Docs (auch Word online) speichert laufend "
                         "und baut aus Schreibpausen den Versionsverlauf. "
                         "Wird der Text in einem Zug „getippt“, sieht der "
                         "Verlauf verdächtig maschinell aus.\n\n"
                         "Revisionspausen machen deshalb etwa im "
                         "eingestellten Intervall eine längere Pause "
                         "(3–7 s) an einer Wortgrenze — das Dokument "
                         "speichert und der Verlauf sieht aus wie "
                         "natürliches menschliches Schreiben in Etappen. "
                         "Für längere Texte ruhig 30–60 s einstellen.",
        "tut_h_keys":    "Eigene Tastenkürzel",
        "tut_p_keys":    "Klicke in der Sidebar unter Tastenkürzel auf die "
                         "Taste neben einer Aktion und drücke eine neue "
                         "Kombination — sie wird gespeichert und gilt "
                         "sofort, auch global.",
        "tut_h_tips":    "Tipps",
        "tut_p_tips":    "•  Alle Einstellungen lassen sich auch während "
                         "des Tippens ändern.\n"
                         "•  {stop} funktioniert global — kein Zurückwechseln "
                         "nötig.\n"
                         "•  Diakritika und jede Sprache funktionieren "
                         "(Zeichen werden als Unicode gesendet).",
        "lic_title":     "Docs Writer — Lizenz",
        "lic_expired":   "Testphase abgelaufen",
        "lic_trial_days":"Testphase — noch {d} Tage",
        "lic_key_ph":    "Lizenzschlüssel von Gumroad",
        "lic_checking":  "Überprüfe…",
        "lic_btn_activate": "Aktivieren",
        "lic_btn_buy":   "Lizenz kaufen",
    },
}

_lang = "cs"


def tr(key: str) -> str:
    return STRINGS.get(_lang, {}).get(key) or STRINGS["cs"].get(key, key)


# ── Klávesové zkratky (pynput spec ↔ zobrazení) ───────────────────────────────

_MOD_KEYS = {
    keyboard.Key.ctrl: "ctrl",  keyboard.Key.ctrl_l: "ctrl",  keyboard.Key.ctrl_r: "ctrl",
    keyboard.Key.shift: "shift", keyboard.Key.shift_l: "shift", keyboard.Key.shift_r: "shift",
    keyboard.Key.alt: "alt",   keyboard.Key.alt_l: "alt",   keyboard.Key.alt_r: "alt",
    keyboard.Key.alt_gr: "alt",
    keyboard.Key.cmd: "cmd",   keyboard.Key.cmd_l: "cmd",   keyboard.Key.cmd_r: "cmd",
}

_MOD_SYMBOLS = {"<cmd>": "⌘", "<ctrl>": "⌃", "<alt>": "⌥", "<shift>": "⇧"}


_ALLOWED_UNMODIFIED_KEYS = {
    "<esc>", "<f1>", "<f2>", "<f3>", "<f4>", "<f5>", "<f6>",
    "<f7>", "<f8>", "<f9>", "<f10>", "<f11>", "<f12>",
    "<pause>", "<print_screen>", "<scroll_lock>"
}


def _parse_hotkey_parts(spec: str) -> list[str]:
    parts = []
    start = 0
    for i, c in enumerate(spec):
        if c == "+" and i != start:
            parts.append(spec[start:i])
            start = i + 1
    if start < len(spec):
        parts.append(spec[start:])
    return parts


def _valid_hotkey(spec: str) -> bool:
    try:
        parsed = keyboard.HotKey.parse(spec)
        if not parsed:
            return False
        parts = _parse_hotkey_parts(spec)
        mods = [p for p in parts if p in _MOD_SYMBOLS]
        keys = [p for p in parts if p not in _MOD_SYMBOLS]
        if not keys:
            return False
        # Zakázat samotné běžné znaky (např. 'a', 'x', mezerník) bez modifikátoru,
        # což by blokovalo normální psaní napříč celým macOS.
        if not mods:
            first = keys[0].lower()
            if first not in _ALLOWED_UNMODIFIED_KEYS:
                return False
        return True
    except Exception:
        return False


def _hotkeys_collide(hk1: str, hk2: str) -> bool:
    """True, pokud dvě specifikace reprezentují stejnou kombinaci kláves bez ohledu na pořadí."""
    try:
        p1 = keyboard.HotKey.parse(hk1)
        p2 = keyboard.HotKey.parse(hk2)
        return bool(p1 and p2 and set(p1) == set(p2))
    except Exception:
        return False


def _hotkey_label(spec: str) -> str:
    """'<ctrl>+<shift>+v' → '⌃⇧V', '<ctrl>++' → '⌃+', '<esc>' → 'ESC'."""
    parts = _parse_hotkey_parts(spec)
    out = ""
    for part in parts:
        if part in _MOD_SYMBOLS:
            out += _MOD_SYMBOLS[part]
        elif part.startswith("<") and part.endswith(">"):
            out += part[1:-1].upper()
        else:
            out += part.upper()
    return out


# ── Klávesová simulace (Quartz) ───────────────────────────────────────────────
STARTUP_DELAY = 4

_KEYCODE_RETURN    = 36
_KEYCODE_TAB       = 48
_KEYCODE_BACKSPACE = 51


def _accessibility_ok(prompt: bool = False) -> bool:
    """True, pokud smí proces posílat klávesy (oprávnění Zpřístupnění).
    Když oprávnění chybí, macOS zároveň aplikaci nabídne v nastavení."""
    try:
        from ApplicationServices import (AXIsProcessTrustedWithOptions,
                                         kAXTrustedCheckOptionPrompt)
        return bool(AXIsProcessTrustedWithOptions(
            {kAXTrustedCheckOptionPrompt: prompt}))
    except Exception:
        logging.exception("Accessibility check failed")
        return False


def _input_monitoring_ok() -> bool:
    try:
        return bool(Quartz.CGPreflightListenEventAccess())
    except Exception:
        return _accessibility_ok()


def _post_key(keycode: int = 0, char: str | None = None):
    if char == "\x00":
        return
    with objc.autorelease_pool():
        down = Quartz.CGEventCreateKeyboardEvent(None, keycode, True)
        up   = Quartz.CGEventCreateKeyboardEvent(None, keycode, False)
        # Vynulovat modifikátory, aby syntetické události nepřevzaly aktuální hardwarový stav (Cmd/Ctrl/Shift/Caps Lock)
        Quartz.CGEventSetFlags(down, 0)
        Quartz.CGEventSetFlags(up, 0)
        if char is not None:
            # Quartz počítá jednotky UTF-16; emoji potřebují dvě místo jedné.
            length = len(char.encode("utf-16-le")) // 2
            Quartz.CGEventKeyboardSetUnicodeString(down, length, char)
            Quartz.CGEventKeyboardSetUnicodeString(up,   length, char)
        Quartz.CGEventPost(Quartz.kCGSessionEventTap, down)
        time.sleep(0.006)  # Mikrodoba stisku (~6 ms) pro spolehlivé zachycení v Electron/web aplikacích
        Quartz.CGEventPost(Quartz.kCGSessionEventTap, up)


def type_char(char: str):
    if char in ("\n", "\r"):
        _post_key(keycode=_KEYCODE_RETURN)
    elif char == "\t":
        _post_key(keycode=_KEYCODE_TAB)
    else:
        _post_key(char=char)


def press_backspace():
    _post_key(keycode=_KEYCODE_BACKSPACE)


def split_graphemes(text: str) -> list[str]:
    """Rozdělí text na grafémové klastry (emoji se ZWJ sekvencemi, skin-tone modifikátory, vlajky, diakritika)."""
    clusters = []
    current = []

    for ch in text:
        cat = unicodedata.category(ch)
        is_extend = (
            cat in ("Mn", "Mc", "Me")
            or ch == "\u200d"
            or "\ufe00" <= ch <= "\ufe0f"
            or "\U000E0020" <= ch <= "\U000E007F"
        )
        is_modifier = ("\U0001F3FB" <= ch <= "\U0001F3FF")
        is_ri = ("\U0001F1E6" <= ch <= "\U0001F1FF")

        if current:
            last = current[-1]
            last_is_ri = ("\U0001F1E6" <= last <= "\U0001F1FF")
            last_is_zwj = (last == "\u200d")

            if is_extend or is_modifier or last_is_zwj or (is_ri and last_is_ri and len(current) == 1):
                current.append(ch)
                continue
            clusters.append("".join(current))
            current = [ch]
        else:
            current.append(ch)

    if current:
        clusters.append("".join(current))
    return clusters


# ── Typing engine ─────────────────────────────────────────────────────────────

# Sousední klávesy na QWERTY — pro simulaci překlepů
_NEIGHBORS = {
    "a": "qs", "b": "vn", "c": "xv", "d": "sf", "e": "wr", "f": "dg",
    "g": "fh", "h": "gj", "i": "uo", "j": "hk", "k": "jl", "l": "k",
    "m": "n",  "n": "bm", "o": "ip", "p": "o",  "q": "wa", "r": "et",
    "s": "ad", "t": "ry", "u": "yi", "v": "cb", "w": "qe", "x": "zc",
    "y": "tu", "z": "x",
}

THINKING_LEN = (0.5, 1.8)   # délka zamyšlení (s)
REV_PAUSE    = (2.5, 7.0)   # délka revizní pauzy (s) — rozseká historii Google Docs


class TypingEngine:
    """Píše text do aktivní aplikace ve vlákně na pozadí.

    Stav hlásí přes atributy (pos, total, countdown, status) — UI je čte
    pollingem z hlavního vlákna, takže se nikdy nesahá na widgety odjinud.
    Všechny parametry stylu psaní jdou měnit i za běhu.
    """

    def __init__(self):
        self._stop_flag  = threading.Event()
        self._pause_flag = threading.Event()
        self._thread     = None

        # Parametry stylu psaní (nastavují slidery v sidebaru, i za běhu)
        self.wpm             = 180
        self.jitter          = 0.45   # ± rozptyl mezi údery (0–1)
        self.sentence_pause  = 0.6    # základ pauzy po interpunkci (s)
        self.thinking_chance = 0.06   # šance na zamyšlení před slovem
        self.typo_chance     = 0.02   # šance na překlep s opravou
        self.rev_breaks      = True   # delší pauzy → přirozená historie revizí
        self.rev_interval    = 45     # zhruba jak často (s)

        # Sdílený stav pro UI
        self.pos       = 0
        self.total     = 0
        self.countdown = 0
        self.status    = "idle"  # idle|countdown|typing|break|paused|completed|stopped|error

    @property
    def busy(self) -> bool:
        thread_alive = self._thread is not None and self._thread.is_alive()
        return thread_alive or self.status in ("countdown", "typing", "break", "paused")

    # ── Ovládání ─────────────────────────────────────────────────────────────

    def start(self, text: str):
        if self._thread is not None and self._thread.is_alive():
            self._stop_flag.set()
            self._thread.join(timeout=1.0)
            if self._thread.is_alive():
                return
        if self.status in ("countdown", "typing", "break", "paused"):
            return
        clean_text = text.replace("\x00", "")
        self._stop_flag.clear()
        self._pause_flag.clear()
        self.pos       = 0
        self.total     = len(clean_text)
        self.countdown = STARTUP_DELAY
        self.status    = "countdown"
        t = threading.Thread(target=self._run_safely, args=(clean_text,), daemon=True)
        self._thread = t
        t.start()

    def _run_safely(self, text: str):
        try:
            self._run(text)
        except Exception:
            logging.exception("Typing failed")
            self.status = "error"

    def stop(self):
        self._stop_flag.set()
        self._pause_flag.clear()
        if self._thread is not None and self._thread.is_alive():
            if threading.current_thread() != self._thread:
                self._thread.join(timeout=1.0)
        self.status = "stopped"

    def toggle_pause(self) -> bool:
        if self._pause_flag.is_set():
            self._pause_flag.clear()
            return False
        self._pause_flag.set()
        return True

    # ── Běh ve vlákně ────────────────────────────────────────────────────────

    def _next_break_at(self) -> float:
        return time.monotonic() + self.rev_interval * random.uniform(0.7, 1.3)

    def _run(self, text: str):
        norm_text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
        units = split_graphemes(norm_text)
        self.total = len(norm_text)

        # Odpočet na přepnutí do cílové aplikace
        for remaining in range(STARTUP_DELAY, 0, -1):
            self.countdown = remaining
            if self._sleep(1.0):
                return
        self.countdown = 0
        self.status = "typing"

        next_break = self._next_break_at()
        prev = ""
        current_pos = 0
        for unit in units:
            if self._sleep(0):
                return
            if self.typo_chance > 0 and len(unit) == 1:
                wrong = self._typo_for(unit)
                if wrong:
                    type_char(wrong)
                    if self._sleep(random.uniform(0.12, 0.35)):
                        return
                    press_backspace()
                    if self._sleep(random.uniform(0.08, 0.20)):
                        return

            type_char(unit)
            current_pos += len(unit)
            self.pos = current_pos

            # Revizní pauza na hranici slova — člověk se taky zvedne od klávesnice
            if (self.rev_breaks and unit in (" ", "\n")
                    and time.monotonic() >= next_break):
                self.status = "break"
                if self._sleep(random.uniform(*REV_PAUSE)):
                    return
                self.status = "typing"
                next_break = self._next_break_at()

            if self._sleep(self._delay(unit, prev)):
                return
            prev = unit

        self.status = "completed"

    def _sleep(self, duration: float) -> bool:
        """Spí po malých krocích; reaguje na stop i pauzu bez ztráty zbývajícího času. True = zastaveno."""
        if duration <= 0:
            if self._stop_flag.is_set():
                self.status = "stopped"
                return True
            return False

        remaining = duration
        while remaining > 0:
            if self._stop_flag.is_set():
                self.status = "stopped"
                return True
            if self._pause_flag.is_set():
                resume_to = self.status
                self.status = "paused"
                while self._pause_flag.is_set():
                    if self._stop_flag.is_set():
                        self.status = "stopped"
                        return True
                    time.sleep(0.05)
                self.status = resume_to
            step = min(0.05, remaining)
            if self._stop_flag.wait(step):
                self.status = "stopped"
                return True
            remaining -= step
        return False

    # ── Model lidského psaní ─────────────────────────────────────────────────

    def _delay(self, char: str, prev: str) -> float:
        wpm   = max(5, self.wpm)
        base  = 60.0 / (wpm * 5)                     # s/znak při daném WPM
        j     = self.jitter
        delay = base * random.uniform(max(0.1, 1.0 - j), 1.0 + j)

        sp = self.sentence_pause
        if char in ".!?":
            delay += sp * random.uniform(0.8, 2.0)    # konec věty
        elif char in ",;:":
            delay += sp * random.uniform(0.25, 0.7)
        elif char == "\n":
            delay += sp * random.uniform(0.7, 1.5)    # nový odstavec
        elif char == " " and random.random() < 0.15:
            delay += random.uniform(0.10, 0.35)       # nádech mezi slovy

        if random.random() < 0.05:
            delay *= 0.4                              # rychlý výbuch znaků

        if prev == " " and random.random() < self.thinking_chance:
            delay += random.uniform(*THINKING_LEN)    # zamyšlení nad slovem

        return delay

    def _typo_for(self, char: str) -> str | None:
        low = char.lower()
        if low in _NEIGHBORS and random.random() < self.typo_chance:
            wrong = random.choice(_NEIGHBORS[low])
            return wrong.upper() if char.isupper() else wrong
        return None


# Klávesy, které nic nepíšou — nesmí smazat poznámku na prázdném papíře
_NON_EDIT_KEYS = {
    "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R",
    "Meta_L", "Meta_R", "Super_L", "Super_R", "Caps_Lock", "Escape", "Tab",
    "Left", "Right", "Up", "Down", "Home", "End", "Prior", "Next",
}


def _dot_sep(parent) -> ctk.CTkLabel:
    sep = ctk.CTkLabel(parent, text="·", text_color=T_TER,
                       font=ctk.CTkFont(size=12))
    sep.pack(side="left", padx=9)
    return sep


def _page_fold(parent, bg: str, size: int = 26) -> tk.Canvas:
    """Ohnutý pravý horní roh listu — stejný motiv jako papír v logu."""
    c = tk.Canvas(parent, width=size, height=size, bg=bg,
                  highlightthickness=0, bd=0)
    c.create_polygon(0, 0, 0, size, size, size, fill=PAPER_FOLD, outline=PAPER_FOLD)
    return c


def _caret(parent) -> tk.Frame:
    """Modrý kurzor, který jede po listu za posledním napsaným znakem."""
    return tk.Frame(parent, bg=PRIMARY, width=2, highlightthickness=0, bd=0)


def _lerp_color(hex_a: str, hex_b: str, t: float) -> str:
    """Plynule interpoluje mezi dvěma hex barvami (#RRGGBB)."""
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = int(hex_a[1:3], 16), int(hex_a[3:5], 16), int(hex_a[5:7], 16)
    r2, g2, b2 = int(hex_b[1:3], 16), int(hex_b[3:5], 16), int(hex_b[5:7], 16)
    r = int(r1 + (r2 - r1) * t)
    g = int(g1 + (g2 - g1) * t)
    b = int(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


# ── Hlavní aplikace ───────────────────────────────────────────────────────────

POLL_MS = 50  # ~20 fps — plynulé UI bez zahlcení Tk fronty


class DocsWriterApp(ctk.CTk):

    def __init__(self):
        super().__init__()
        self.title("Docs Writer")
        self.geometry("1120x720")
        self.minsize(980, 620)
        self.configure(fg_color=DESK)

        self.engine       = TypingEngine()
        self._ph_src      = True
        self._source_text = ""
        self._ui_pos      = 0
        self._tk_pos      = 0
        self._last_result = None
        self._badge_cache = None
        self._tut_win     = None
        self._update_url  = None
        self._ui_queue = queue.SimpleQueue()
        self._closing = False
        self._permission_cache = None
        self._progress_cache = None
        self._hotkey_permission = None
        self._count_after = None
        self._ui_generation = 0
        self._update_pending = False
        self._last_ui_status = None
        self._native_window = None
        self._drag_origin = None

        # Animační stav pro plynulé přechody
        self._visual_progress = 0.0
        self._target_progress = 0.0
        self._pulse_phase     = 0.0
        self._recording_which = None
        self._anim_running    = True

        # Uložené nastavení (jazyk + zkratky)
        global _lang
        self._settings = _load_settings()
        if self._settings.get("language") in LANGUAGES:
            _lang = self._settings["language"]
        self._hk = {"toggle": DEFAULT_HOTKEY_TOGGLE, "stop": DEFAULT_HOTKEY_STOP}
        for which in ("toggle", "stop"):
            saved = self._settings.get(f"hotkey_{which}")
            if isinstance(saved, str) and _valid_hotkey(saved):
                self._hk[which] = saved
        if _hotkeys_collide(self._hk["toggle"], self._hk["stop"]):
            self._hk = {"toggle": DEFAULT_HOTKEY_TOGGLE, "stop": DEFAULT_HOTKEY_STOP}
        self._capture_listener = None

        # Uložené parametry stylu psaní (přetrvají restart aplikace)
        e = self.engine
        if "wpm" in self._settings and isinstance(self._settings["wpm"], (int, float)):
            e.wpm = int(max(5, min(480, self._settings["wpm"])))
        if "jitter" in self._settings and isinstance(self._settings["jitter"], (int, float)):
            e.jitter = float(max(0.0, min(0.90, self._settings["jitter"])))
        if "sentence_pause" in self._settings and isinstance(self._settings["sentence_pause"], (int, float)):
            e.sentence_pause = float(max(0.0, min(2.0, self._settings["sentence_pause"])))
        if "thinking_chance" in self._settings and isinstance(self._settings["thinking_chance"], (int, float)):
            e.thinking_chance = float(max(0.0, min(0.20, self._settings["thinking_chance"])))
        if "typo_chance" in self._settings and isinstance(self._settings["typo_chance"], (int, float)):
            e.typo_chance = float(max(0.0, min(0.08, self._settings["typo_chance"])))
        if "rev_breaks" in self._settings and isinstance(self._settings["rev_breaks"], bool):
            e.rev_breaks = self._settings["rev_breaks"]
        if "rev_interval" in self._settings and isinstance(self._settings["rev_interval"], (int, float)):
            e.rev_interval = int(max(15, min(180, self._settings["rev_interval"])))

        self._layout()
        self._build_sidebar()
        self._build_main()

        # Globální zkratky fungují i když je fokus v cílové aplikaci
        self._hotkeys = None
        self.after(0, self._refresh_permissions)
        self.after(100, self._drain_ui_queue)
        self.after(30, self._anim_tick)
        # Nativní změna rámu musí proběhnout z Cocoa run loop, nikoli uvnitř
        # Python callbacku Tk (ten při vnořeném resize ztrácí stav GIL).
        from Foundation import NSOperationQueue
        NSOperationQueue.mainQueue().addOperationWithBlock_(self._style_native_window)

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def report_callback_exception(self, exc, val, tb):
        logging.error("Unhandled exception in Tk callback", exc_info=(exc, val, tb))

    def _update_setting(self, key: str, value):
        setattr(self.engine, key, value)
        self._settings[key] = value
        _save_settings(self._settings)

    # ── Nativní okno bez samostatného titulkového pruhu ───────────────────────

    def _style_native_window(self):
        # AppKit smí přijít až po vytvoření Tk, jinak hrozí pád při startu.
        try:
            from AppKit import (NSApplication, NSWindowStyleMaskFullSizeContentView,
                                NSWindowTitleHidden)
            window = next((w for w in NSApplication.sharedApplication().windows()
                           if w.title() == "Docs Writer"), None)
            if window is None:
                return
            window.setStyleMask_(window.styleMask() | NSWindowStyleMaskFullSizeContentView)
            window.setTitleVisibility_(NSWindowTitleHidden)
            window.setTitlebarAppearsTransparent_(True)
            self._native_window = window
        except Exception:
            logging.exception("Could not integrate the native title bar")

    def _bind_window_drag(self, widget):
        widget.bind("<ButtonPress-1>", self._begin_window_drag, add="+")
        widget.bind("<B1-Motion>", self._drag_window, add="+")
        widget.bind("<ButtonRelease-1>", self._end_window_drag, add="+")
        for child in widget.winfo_children():
            if isinstance(child, (ctk.CTkFrame, ctk.CTkLabel, tk.Canvas)):
                self._bind_window_drag(child)

    def _begin_window_drag(self, event):
        self._drag_origin = (event.x_root, event.y_root, self.winfo_x(), self.winfo_y())

    def _drag_window(self, event):
        if self._drag_origin is not None:
            mouse_x, mouse_y, window_x, window_y = self._drag_origin
            x = window_x + event.x_root - mouse_x
            y = window_y + event.y_root - mouse_y
            self.geometry(f"+{x}+{y}")

    def _end_window_drag(self, _event=None):
        self._drag_origin = None

    # ── Globální zkratky ─────────────────────────────────────────────────────

    def _start_hotkeys(self):
        if self._hotkeys is not None:
            self._hotkeys.stop()
        self._hotkeys = None
        if not _input_monitoring_ok():
            return
        try:
            _prime_keycode_context()  # TIS* výhradně na hlavním vlákně po Tk.
            self._hotkeys = keyboard.GlobalHotKeys({
                self._hk["stop"]: lambda: self._ui_queue.put(self._on_stop),
                self._hk["toggle"]: lambda: self._ui_queue.put(self._on_toggle),
            })
            self._hotkeys.daemon = True
            self._hotkeys.start()
        except Exception:
            logging.exception("Global shortcuts unavailable")
            self._hotkeys = None

    def _drain_ui_queue(self):
        if self._closing:
            return
        for _ in range(30):
            try:
                callback = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except Exception:
                logging.exception("UI callback failed")
        self.after(100, self._drain_ui_queue)

    def _refresh_permissions(self):
        if self._closing:
            return
        try:
            trusted, monitoring = _accessibility_ok(), _input_monitoring_ok()
            state = (trusted, monitoring)
            if monitoring != self._hotkey_permission:
                self._hotkey_permission = monitoring
                self._start_hotkeys()
            if state != self._permission_cache:
                self._permission_cache = state
                self._acc_dot.configure(text_color=SUCCESS if trusted else WARN)
                self._acc_label.configure(text=tr("acc_on" if trusted else "acc_off"))
                self._show_perm_note(not all(state))
        finally:
            if not self._closing:
                self.after(2000, self._refresh_permissions)

    def _open_permissions(self):
        pane = "Privacy_Accessibility" if not _accessibility_ok() else "Privacy_ListenEvent"
        url = f"x-apple.systempreferences:com.apple.preference.security?{pane}"
        if not webbrowser.open(url):
            import subprocess
            with contextlib.suppress(Exception):
                subprocess.Popen(["open", url])

    def _capture_hotkey(self, which: str):
        """Po kliknutí na tlačítko zkratky nahraje další stisknutou kombinaci."""
        if self._capture_listener is not None:
            return
        if self.engine.busy:
            return
        if not _input_monitoring_ok():
            self._open_permissions()
            return
        self._recording_which = which
        self._hk_btns[which].configure(text=f"⏺ {tr('hk_press')}")
        if self._hotkeys is not None:
            self._hotkeys.stop()
        self._hotkeys = None
        _prime_keycode_context()

        mods = set()

        def on_press(key):
            mod = _MOD_KEYS.get(key)
            if mod:
                mods.add(mod)
                return None
            k = listener.canonical(key)
            if isinstance(k, keyboard.KeyCode) and k.char and k.char.strip():
                token = k.char.lower()
            elif isinstance(key, keyboard.Key):
                token = f"<{key.name}>"
            else:
                return None   # neidentifikovatelná klávesa — čekat dál
            parts = [f"<{m}>" for m in ("cmd", "ctrl", "alt", "shift")
                     if m in mods]
            spec = "+".join(parts + [token])
            self._ui_queue.put(lambda: self._apply_hotkey(which, spec))
            return False      # ukončí listener

        def on_release(key):
            mods.discard(_MOD_KEYS.get(key))

        listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        listener.daemon = True
        self._capture_listener = listener
        listener.start()
        self.after(10000, lambda: self._cancel_capture(listener, which))

    def _cancel_capture(self, listener, which):
        if self._capture_listener is listener:
            listener.stop()
            self._recording_which = None
            self._apply_hotkey(which, self._hk[which])

    def _apply_hotkey(self, which: str, spec: str):
        self._capture_listener = None
        self._recording_which = None
        other = self._hk["stop" if which == "toggle" else "toggle"]
        if _valid_hotkey(spec) and not _hotkeys_collide(spec, other):
            self._hk[which] = spec
            self._settings[f"hotkey_{which}"] = spec
            _save_settings(self._settings)
        self._start_hotkeys()
        self._hk_btns[which].configure(
            text=_hotkey_label(self._hk[which]),
            fg_color=CONTROL,
            text_color=T_PRI)
        self._refresh_hotkey_labels()

    def _anim_tick(self):
        if self._closing or not self._anim_running:
            return

        # 1. Plynulý dojezd linky průběhu na listu
        delta = self._target_progress - self._visual_progress
        if abs(delta) > 0.0005:
            if abs(delta) < 0.0015:
                self._visual_progress = self._target_progress
            else:
                self._visual_progress += delta * 0.22
            self._set_progress_line(self._visual_progress)

        self._pulse_phase = (self._pulse_phase + 0.12) % (2 * math.pi)
        sine_val = (math.sin(self._pulse_phase) + 1.0) / 2.0  # 0.0 -> 1.0

        # 2. Kurzor bliká jen v pauze a přestávce; odpočet jemně pulzuje
        st = self.engine.status
        if st in ("break", "paused") and self._caret.winfo_ismapped():
            self._caret_tick = (self._caret_tick + 1) % 34   # ~1 s cyklus
            self._caret.configure(bg=PRIMARY if self._caret_tick < 17 else PAPER)
        elif st == "typing" and self._caret_tick:
            self._caret_tick = 0
            self._caret.configure(bg=PRIMARY)
        if st == "countdown" and self._cd_frame.winfo_ismapped():
            self._cd_frame.configure(
                border_color=_lerp_color(PAPER_RULE, INK_SOFT, sine_val))

        # 3. Pulzování klávesy při nahrávání nové zkratky
        if self._capture_listener is not None and self._recording_which:
            btn = self._hk_btns.get(self._recording_which)
            if btn and btn.winfo_exists():
                btn.configure(fg_color=_lerp_color(CONTROL, "#3B5272", sine_val),
                              text_color=T_PRI)

        self.after(30, self._anim_tick)

    def _refresh_hotkey_labels(self):
        tg = _hotkey_label(self._hk["toggle"])
        if self.engine.busy:
            key = "btn_pause" if self.engine.status != "paused" else "btn_resume"
        else:
            key = "btn_start"
        self._start_btn.configure(text=f"{tr(key)}   {tg}")
        self._hint_lbl.configure(text=tr("hint_bar").format(
            toggle=tg, stop=_hotkey_label(self._hk["stop"])))

    # ── Jazyk ────────────────────────────────────────────────────────────────

    def _on_language(self, display_name: str):
        global _lang
        code = {v: k for k, v in LANGUAGES.items()}.get(display_name, _lang)
        if code == _lang:
            return
        if self.engine.busy:   # za běhu se UI nepřestavuje
            self._lang_menu.set(LANGUAGES[_lang])
            return
        _lang = code
        self._settings["language"] = code
        _save_settings(self._settings)
        self._rebuild_ui()

    def _rebuild_ui(self):
        """Zahodí a znovu postaví všechny widgety v aktuálním jazyce."""
        src = "" if self._ph_src else self._src.get("0.0", "end-1c")
        # Stav posledního běhu přežije přestavbu (zastaveno v půlce = zbytek tužkou)
        pending = self._src._textbox.tag_nextrange("pending", "1.0")
        pend_at = None
        if pending:
            # Délka v Pythonu = kódové body, stejně jako Tk „+Nc“ (count by
            # v Tk 8.6 počítal emoji dvakrát)
            pend_at = len(self._src._textbox.get("1.0", pending[0]))
        result, progress = self._last_result, self._target_progress
        self._ui_generation += 1
        if self._count_after is not None:
            self.after_cancel(self._count_after)
            self._count_after = None
        self._permission_cache = None
        if self._tut_win is not None and self._tut_win.winfo_exists():
            self._tut_win.destroy()
        self._tut_win     = None
        if getattr(self, "_lic_win", None) is not None and self._lic_win.winfo_exists():
            self._lic_win.destroy()
        self._lic_win     = None
        self._badge_cache = None
        self._update_url  = None
        for w in self.winfo_children():
            w.destroy()
        self._layout()
        self._build_sidebar()
        self._build_main()
        if src.strip():
            self._src_in(None)
            self._src.insert("0.0", src)
            tb = self._src._textbox
            tb.edit_modified(False)   # nevyvolat reset běhu z <<Modified>>
            if pend_at is not None:
                tb.tag_add("pending", f"1.0+{pend_at}c", "end")
            self._update_src_count()
            if result is not None:
                self._target_progress = self._visual_progress = progress
                self._set_progress_line(progress)
                self._pct_lbl.configure(text=f"{int(progress * 100)} %")
                self._show_result(result)

    # ── Layout mřížka ────────────────────────────────────────────────────────

    def _layout(self):
        self.grid_columnconfigure(0, weight=0, minsize=256)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._sb = ctk.CTkFrame(self, width=256, corner_radius=0, fg_color=SPINE)
        self._sb.grid(row=0, column=0, sticky="nsew")
        self._sb.grid_propagate(False)

        self._mn = ctk.CTkFrame(self, corner_radius=0, fg_color=DESK)
        self._mn.grid(row=0, column=1, sticky="nsew")
        self._mn.grid_columnconfigure(0, weight=1)
        self._mn.grid_rowconfigure(2, weight=1)

    # ── Sidebar ───────────────────────────────────────────────────────────────

    def _build_sidebar(self):
        sb = self._sb

        # Značka psaná perem; 40 px nahoře patří semaforu macOS
        hdr = ctk.CTkFrame(sb, fg_color="transparent")
        hdr.pack(fill="x", padx=18, pady=(40, 16))
        _doc_icon(hdr, bg=SPINE).pack(side="left", pady=(2, 0))
        meta = ctk.CTkFrame(hdr, fg_color="transparent")
        meta.pack(side="left", padx=(12, 0))
        ctk.CTkLabel(meta, text="Docs Writer", height=20,
                     font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=T_PRI).pack(anchor="w")
        ctk.CTkLabel(meta, text=f"v{APP_VERSION}", height=14,
                     font=ctk.CTkFont(size=11),
                     text_color=T_TER).pack(anchor="w")
        self._bind_window_drag(hdr)

        # Posuvná část s nastavením
        sc = ctk.CTkScrollableFrame(sb, fg_color="transparent",
                                    scrollbar_button_color=CONTROL,
                                    scrollbar_button_hover_color=CONTROL)
        sc.pack(fill="both", expand=True)

        e = self.engine

        s_speed = self._section(sc, "speed", tr("sec_speed"), True)
        self._param_slider(
            s_speed, tr("sl_wpm"), 5, 480, e.wpm, 475,
            lambda v: f"{round(v)} WPM",
            self._set_wpm)

        s_style = self._section(sc, "style", tr("sec_style"), True)
        self._param_slider(
            s_style, tr("sl_jitter"), 0, 90, round(e.jitter * 100), 18,
            lambda v: f"{int(v)} %",
            lambda v: self._update_setting("jitter", v / 100))
        self._param_slider(
            s_style, tr("sl_sentence"), 0, 200, round(e.sentence_pause * 100), 40,
            lambda v: f"{v / 100:.1f} s",
            lambda v: self._update_setting("sentence_pause", v / 100))
        self._param_slider(
            s_style, tr("sl_thinking"), 0, 20, round(e.thinking_chance * 100), 20,
            lambda v: f"{int(v)} %",
            lambda v: self._update_setting("thinking_chance", v / 100))
        self._param_slider(
            s_style, tr("sl_typos"), 0, 8, round(e.typo_chance * 100, 1), 16,
            lambda v: f"{v:.1f} %" if v else tr("off"),
            lambda v: self._update_setting("typo_chance", v / 100))

        s_hist = self._section(sc, "history", tr("sec_history"), False)
        rev_row = ctk.CTkFrame(s_hist, fg_color="transparent")
        rev_row.pack(fill="x", padx=12, pady=(0, 2))
        ctk.CTkLabel(rev_row, text=tr("rev_breaks"),
                     font=ctk.CTkFont(size=12), text_color=T_SEC).pack(side="left")
        self._rev_sw = ctk.CTkSwitch(rev_row, text="", width=40,
                                     onvalue=True, offvalue=False,
                                     fg_color=TRACK,
                                     progress_color=LOGO_BLUE,
                                     button_color=PAPER,
                                     button_hover_color="#FFFFFF",
                                     command=lambda: self._update_setting(
                                         "rev_breaks",
                                         bool(self._rev_sw.get())))
        self._rev_sw.select() if e.rev_breaks else self._rev_sw.deselect()
        self._rev_sw.pack(side="right")
        ctk.CTkLabel(s_hist, text=tr("rev_hint"),
                     font=ctk.CTkFont(size=11), text_color=T_TER,
                     wraplength=200, justify="left").pack(anchor="w", padx=12, pady=(0, 8))
        self._param_slider(
            s_hist, tr("sl_rev_every"), 15, 180, e.rev_interval, 33,
            lambda v: f"{int(v)} s",
            lambda v: self._update_setting("rev_interval", int(v)))

        s_keys = self._section(sc, "hotkeys", tr("sec_hotkeys"), False)
        self._hk_btns = {}
        for which in ("toggle", "stop"):
            hk_row = ctk.CTkFrame(s_keys, fg_color="transparent")
            hk_row.pack(fill="x", padx=12, pady=3)
            ctk.CTkLabel(hk_row, text=tr(f"hk_{which}"),
                         font=ctk.CTkFont(size=12),
                         text_color=T_SEC).pack(side="left")
            btn = ctk.CTkButton(hk_row, text=_hotkey_label(self._hk[which]),
                                width=84, height=26, corner_radius=6,
                                fg_color=CONTROL, hover_color=CONTROL_HOVER,
                                text_color=T_PRI,
                                font=ctk.CTkFont(size=12),
                                command=lambda w=which: self._capture_hotkey(w))
            btn.pack(side="right")
            self._hk_btns[which] = btn

        s_lang = self._section(sc, "language", tr("lang_label"), False)
        self._lang_menu = ctk.CTkSegmentedButton(
            s_lang, values=list(LANGUAGES.values()), height=28,
            corner_radius=7, border_width=2,
            fg_color=TRACK, unselected_color=TRACK,
            unselected_hover_color=CONTROL,
            selected_color=PRIMARY, selected_hover_color=PRIMARY_HOVER,
            text_color=T_PRI, font=ctk.CTkFont(size=12),
            command=self._on_language)
        self._lang_menu.set(LANGUAGES[_lang])
        self._lang_menu.pack(fill="x", padx=12)

        # ── Pevná spodní část: návod, aktualizace, oprávnění ──
        ctk.CTkFrame(sb, height=1, corner_radius=0, fg_color=SPINE_LINE).pack(
            fill="x", padx=18, pady=(6, 8))
        links = ctk.CTkFrame(sb, fg_color="transparent")
        links.pack(fill="x", padx=10)

        ctk.CTkButton(links, text=tr("btn_tutorial"), height=30, corner_radius=7,
                      fg_color="transparent", hover_color=CONTROL,
                      text_color=T_PRI, anchor="w",
                      font=ctk.CTkFont(size=13),
                      command=self._open_tutorial).pack(fill="x")
        self._upd_btn = ctk.CTkButton(links, text=tr("btn_updates"),
                                      height=30, corner_radius=7,
                                      fg_color="transparent", hover_color=CONTROL,
                                      text_color=T_PRI, anchor="w",
                                      font=ctk.CTkFont(size=13),
                                      command=self._check_updates)
        self._upd_btn.pack(fill="x", pady=(2, 0))
        self._upd_lbl = ctk.CTkLabel(links, text="", height=16,
                                     font=ctk.CTkFont(size=11),
                                     text_color=T_TER)
        self._upd_lbl.pack(anchor="w", padx=12)

        acc = ctk.CTkFrame(sb, fg_color="transparent", cursor="pointinghand")
        acc.pack(fill="x", padx=22, pady=(2, 14))
        self._acc_dot = ctk.CTkLabel(acc, text="●", text_color=T_TER,
                                     font=ctk.CTkFont(size=10))
        self._acc_dot.pack(side="left")
        self._acc_label = ctk.CTkLabel(acc, text=tr("permissions_checking"),
                                       font=ctk.CTkFont(size=12), text_color=T_SEC)
        self._acc_label.pack(side="left", padx=(7, 0))
        for w in (acc, self._acc_dot, self._acc_label):
            w.bind("<Button-1>", lambda _e: self._open_permissions(), add="+")

    def _section(self, parent, key: str, title: str, default_open: bool) -> ctk.CTkFrame:
        """Sbalitelná skupina nastavení; stav se pamatuje v settings.json."""
        opened = self._settings.get("sections", {}).get(key, default_open)
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(fill="x", padx=4, pady=(0, 2))
        body = ctk.CTkFrame(box, fg_color="transparent")

        def toggle():
            now_open = not body.winfo_manager()
            if now_open:
                body.pack(fill="x", pady=(0, 10))
            else:
                body.pack_forget()
            chevron.configure(text="▾" if now_open else "▸")
            self._settings.setdefault("sections", {})[key] = now_open
            _save_settings(self._settings)

        head = ctk.CTkButton(box, text=title, anchor="w", height=32, corner_radius=7,
                             fg_color="transparent", hover_color=CONTROL,
                             text_color=T_PRI,
                             font=ctk.CTkFont(size=13, weight="bold"),
                             command=toggle)
        head.pack(fill="x")
        chevron = ctk.CTkLabel(head, text="▾" if opened else "▸", width=16,
                               font=ctk.CTkFont(size=15), text_color=T_SEC)
        chevron.place(relx=1.0, x=-12, rely=0.5, anchor="e")
        chevron.bind("<Button-1>", lambda _e: toggle())
        if opened:
            body.pack(fill="x", pady=(0, 10))
        return body

    def _set_wpm(self, v):
        self._update_setting("wpm", round(v))
        # Při přestavbě UI ještě visí odkazy na zničené widgety — přeskočit
        page = getattr(self, "_src", None)
        if not self.engine.busy and page is not None and page.winfo_exists():
            self._update_src_count()

    def _param_slider(self, parent, title, frm, to, init, steps, fmt, setter):
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(fill="x", padx=12, pady=(2, 8))

        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x")
        ctk.CTkLabel(row, text=title, height=18, font=ctk.CTkFont(size=12),
                     text_color=T_SEC).pack(side="left")
        val = ctk.CTkLabel(row, text=fmt(init), height=18,
                           font=ctk.CTkFont(size=12, weight="bold"),
                           text_color=T_PRI)
        val.pack(side="right")

        def on_change(v):
            val.configure(text=fmt(v))
            setter(v)

        s = ctk.CTkSlider(box, from_=frm, to=to, number_of_steps=steps,
                          fg_color=TRACK, progress_color=LOGO_BLUE,
                          button_color=PAPER, button_hover_color="#FFFFFF",
                          height=14, command=on_change)
        s.set(init)
        setter(init)
        s.pack(fill="x", pady=(4, 0))
        return s

    # ── Hlavní oblast: tichá podložka s listem papíru ─────────────────────────

    def _build_main(self):
        m = self._mn
        self._note_visible = False
        self._paste_primary = None

        # Hlavička — 84 px, aby obsah seděl pod semaforem macOS
        tb = ctk.CTkFrame(m, height=84, corner_radius=0, fg_color=DESK)
        tb.grid(row=0, column=0, sticky="ew")
        tb.grid_propagate(False)

        tb_l = ctk.CTkFrame(tb, fg_color="transparent")
        tb_l.pack(side="left", padx=(28, 0), pady=(24, 12))
        ctk.CTkLabel(tb_l, text=tr("new_session"),
                     font=ctk.CTkFont(size=20, weight="bold"),
                     text_color=T_PRI).pack(side="left")
        self._status_dot = ctk.CTkLabel(tb_l, text="●", text_color=T_TER,
                                        font=ctk.CTkFont(size=10))
        self._status_dot.pack(side="left", padx=(18, 0))
        self._badge = ctk.CTkLabel(tb_l, text=tr("badge_ready"),
                                   font=ctk.CTkFont(size=13), text_color=T_SEC)
        self._badge.pack(side="left", padx=(6, 0))
        self._bind_window_drag(tb_l)
        tb.bind("<ButtonPress-1>", self._begin_window_drag, add="+")
        tb.bind("<B1-Motion>", self._drag_window, add="+")
        tb.bind("<ButtonRelease-1>", self._end_window_drag, add="+")

        tb_r = ctk.CTkFrame(tb, fg_color="transparent")
        tb_r.pack(side="right", padx=28, pady=(24, 12))
        self._stop_btn = ctk.CTkButton(tb_r, text=tr("btn_stop"),
                                       width=78, height=36, corner_radius=9,
                                       fg_color="transparent", hover_color=CONTROL,
                                       border_width=1, border_color=EDGE,
                                       text_color=T_PRI, text_color_disabled="#56657A",
                                       font=ctk.CTkFont(size=13),
                                       command=self._on_stop, state="disabled")
        self._stop_btn.pack(side="left", padx=(0, 10))
        start_text = f"{tr('btn_start')}   {_hotkey_label(self._hk['toggle'])}"
        self._start_btn = ctk.CTkButton(tb_r, text=start_text,
                                        width=160, height=36, corner_radius=9,
                                        fg_color=CONTROL, hover_color=PRIMARY_HOVER,
                                        text_color="#FFFFFF", text_color_disabled="#5E6E84",
                                        font=ctk.CTkFont(size=13, weight="bold"),
                                        command=self._on_toggle, state="disabled")
        self._start_btn.pack(side="left")

        # Žlutý lístek s oprávněními — jen dokud nejsou povolená
        self._perm_note = ctk.CTkFrame(m, corner_radius=8, fg_color=NOTE)
        self._perm_note.grid(row=1, column=0, sticky="ew", padx=28, pady=(0, 12))
        self._perm_note_lbl = ctk.CTkLabel(self._perm_note, text=tr("perm_note"),
                                           font=ctk.CTkFont(size=13), text_color=NOTE_INK,
                                           anchor="w", justify="left")
        self._perm_note_lbl.pack(side="left", padx=(16, 8), pady=10)
        ctk.CTkButton(self._perm_note, text=tr("perm_open"), height=28,
                      corner_radius=7, fg_color=NOTE_BUTTON, hover_color=NOTE_HOVER,
                      text_color=NOTE_INK, font=ctk.CTkFont(size=12, weight="bold"),
                      command=self._open_permissions).pack(side="right", padx=10)
        self._perm_note.grid_remove()
        m.bind("<Configure>", lambda e: self._perm_note_lbl.configure(
            wraplength=max(200, e.width - 56 - 230)), add="+")

        # Bílý list
        sheet = ctk.CTkFrame(m, fg_color="transparent")
        sheet.grid(row=2, column=0, sticky="nsew", padx=28)
        sheet.grid_columnconfigure(0, weight=1)
        sheet.grid_rowconfigure(0, weight=1)
        page = self._page = ctk.CTkFrame(sheet, corner_radius=12, fg_color=PAPER)
        page.grid(row=0, column=0, sticky="nsew")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        page_hdr = ctk.CTkFrame(page, fg_color="transparent")
        page_hdr.grid(row=0, column=0, sticky="ew", padx=(18, 40), pady=(12, 6))
        _page_fold(page, bg=DESK).place(relx=1.0, y=0, anchor="ne")
        self._paste_btn = ctk.CTkButton(
            page_hdr, text=tr("btn_paste"), width=40, height=30, corner_radius=8,
            fg_color="transparent", hover_color=PAPER_RULE,
            text_color=INK, text_color_disabled=PENCIL,
            font=ctk.CTkFont(size=13), command=self._paste_text)
        self._paste_btn.pack(side="left")
        self._clear_btn = ctk.CTkButton(
            page_hdr, text=tr("btn_clear"), width=40, height=30, corner_radius=8,
            fg_color="transparent", hover_color=PAPER_RULE,
            text_color=INK_SOFT, text_color_disabled=PENCIL,
            font=ctk.CTkFont(size=13), command=self._clear_text)
        self._clear_btn.pack(side="left", padx=(4, 0))
        self._src_count = ctk.CTkLabel(page_hdr, text=tr("chars_zero"),
                                       font=ctk.CTkFont(size=12),
                                       text_color=INK_SOFT)
        self._src_count.pack(side="right", padx=8)

        # Linka průběhu = horní okraj stránky, plní se inkoustem
        self._prog = ctk.CTkProgressBar(page, height=3, corner_radius=2,
                                        fg_color=PAPER_RULE, progress_color=PAPER_RULE)
        self._prog.grid(row=1, column=0, sticky="ew", padx=26)
        self._prog.set(0)

        self._src = ctk.CTkTextbox(page, corner_radius=0, border_width=0,
                                   fg_color=PAPER, text_color=INK,
                                   font=ctk.CTkFont(size=PAGE_FONT_SIZE),
                                   wrap="word",
                                   scrollbar_button_color=PAPER_RULE,
                                   scrollbar_button_hover_color="#C6CED8")
        self._src.grid(row=2, column=0, sticky="nsew", padx=(8, 6), pady=(4, 10))
        tb_text = self._src._textbox
        tb_text.configure(spacing1=2, spacing2=6, spacing3=12, pady=24,
                          insertbackground=INK, insertwidth=2,
                          selectbackground="#DDE3FF", selectforeground=INK)
        tb_text.tag_configure("ph", foreground=PENCIL)
        tb_text.tag_configure("pending", foreground=PENCIL)
        tb_text.tag_configure("fresh", foreground=PRIMARY)
        self._measure_font = ctk.CTkFont(size=PAGE_FONT_SIZE)
        self._caret = _caret(tb_text)
        self._caret_tick = 0
        self._src.bind("<Configure>", self._fit_page, add="+")
        self._init_src_placeholder()
        self._src.bind("<<Modified>>", self._source_modified)
        tb_text.edit_modified(False)

        # Odpočet — kartička na listu, než se přepneš do dokumentu
        self._cd_frame = ctk.CTkFrame(page, corner_radius=14, fg_color=PAPER,
                                      border_width=1, border_color=PAPER_RULE)
        self._cd_num = ctk.CTkLabel(self._cd_frame, text=str(STARTUP_DELAY),
                                    font=ctk.CTkFont(size=72, weight="bold"),
                                    text_color=PRIMARY)
        self._cd_num.pack(padx=56, pady=(18, 0))
        ctk.CTkLabel(self._cd_frame, text=tr("cd_switch"),
                     font=ctk.CTkFont(size=15), text_color=INK_SOFT,
                     wraplength=300, justify="center").pack(padx=32, pady=(0, 24))

        # Stavový řádek pod listem
        sbar = ctk.CTkFrame(m, height=46, corner_radius=0, fg_color=DESK)
        sbar.grid(row=3, column=0, sticky="ew")
        sbar.grid_propagate(False)
        si = ctk.CTkFrame(sbar, fg_color="transparent")
        si.pack(fill="both", expand=True, padx=30)

        self._pct_lbl = ctk.CTkLabel(si, text="0 %",
                                     font=ctk.CTkFont(size=12, weight="bold"),
                                     text_color=T_PRI)
        self._pct_lbl.pack(side="left")
        _dot_sep(si)
        self._speed_lbl = ctk.CTkLabel(si, text=f"{self.engine.wpm} WPM",
                                       font=ctk.CTkFont(size=12), text_color=T_SEC)
        self._speed_lbl.pack(side="left")
        self._eta_sep = _dot_sep(si)
        self._eta_lbl = ctk.CTkLabel(si, text="", font=ctk.CTkFont(size=12),
                                     text_color=T_SEC)
        self._eta_lbl.pack(side="left")
        self._hint_lbl = ctk.CTkLabel(
            si, text=tr("hint_bar").format(toggle=_hotkey_label(self._hk["toggle"]),
                                           stop=_hotkey_label(self._hk["stop"])),
            font=ctk.CTkFont(size=12), text_color=T_TER)
        self._hint_lbl.pack(side="right")
        self._update_src_count()

    def _set_start_enabled(self, enabled: bool):
        # Vypnutý Start nesmí vypadat jako modré hlavní tlačítko
        self._start_btn.configure(state="normal" if enabled else "disabled",
                                  fg_color=PRIMARY if enabled else CONTROL)

    def _set_progress_line(self, value: float):
        # CTk kreslí i při 0 % kulatou tečku — schovat ji barvou podkladu
        self._prog.configure(progress_color=LOGO_BLUE if value > 0.003 else PAPER_RULE)
        self._prog.set(value)

    def _show_perm_note(self, visible: bool):
        if visible == self._note_visible:
            return
        self._note_visible = visible
        if visible:
            self._perm_note.grid()
        else:
            self._perm_note.grid_remove()

    def _set_eta(self, text: str):
        self._eta_lbl.configure(text=text)
        if text and not self._eta_lbl.winfo_manager():
            self._eta_sep.pack(side="left", padx=9)
            self._eta_lbl.pack(side="left")
        elif not text:
            self._eta_sep.pack_forget()
            self._eta_lbl.pack_forget()

    def _fit_page(self, event=None):
        """Drží řádky na listu v čitelné délce (okraje rostou se šířkou)."""
        width = event.width if event is not None else self._src.winfo_width()
        measure = self._measure_font.measure("n") * PAGE_MEASURE
        pad = max(36, (width - measure) // 2)
        self._src._textbox.configure(padx=pad)
        if self.engine.busy:
            self.after_idle(self._place_caret)

    def _place_caret(self):
        """Posadí kurzor hned za poslední napsaný znak."""
        if not self.engine.busy or self.engine.status == "countdown":
            self._caret.place_forget()
            return
        tb = self._src._textbox
        pos = self._tk_pos
        last = f"1.0+{pos - 1}c" if pos else None
        if last is None or tb.get(last) == "\n":
            index, after_glyph = f"1.0+{pos}c", False
        else:
            index, after_glyph = last, True
        box = tb.bbox(index)
        if box is None:
            self._caret.place_forget()
            return
        # Text počítá padx/pady do vnitřního okraje — souřadnice bereme zvenku
        x = box[0] + box[2] if after_glyph else box[0]
        self._caret.place(x=x, y=box[1], height=box[3], bordermode="outside")

    # ── Papír: vkládání, prázdný stav a počítadlo ────────────────────────────

    def _paste_text(self):
        if self.engine.busy:
            return
        try:
            text = self.clipboard_get().replace("\x00", "")
        except tk.TclError:
            return
        self._src_in(None)
        self._src.insert("insert", text)
        self._src.focus_set()
        self._update_src_count()

    def _clear_text(self):
        if self.engine.busy:
            return
        self._src.delete("0.0", "end")
        self._ph_src = False
        self._reset_run_view()
        if self.focus_get() is not self._src._textbox:
            self._src_out(None)
        else:
            self._update_src_count()

    def _source_modified(self, _event=None):
        tb = self._src._textbox
        if not tb.edit_modified():
            return
        tb.edit_modified(False)
        if not self.engine.busy:
            # Úprava po doběhnutí: zbytek přestává být „tužkou“, průběh se nuluje
            tb.tag_remove("pending", "1.0", "end")
            self._reset_run_view()
        if self._count_after is not None:
            self.after_cancel(self._count_after)
        self._count_after = self.after(150, self._update_src_count)

    def _reset_run_view(self):
        self._last_result = None
        if self._target_progress == 0 and self._badge_cache is None:
            return
        self._target_progress = self._visual_progress = 0.0
        self._set_progress_line(0)
        self._pct_lbl.configure(text="0 %")
        self._badge_cache = None
        self._badge.configure(text=tr("badge_ready"))
        self._status_dot.configure(text_color=T_TER)

    def _init_src_placeholder(self):
        self._show_placeholder()
        # Výzva na listu zůstává i s fokusem — zmizí až při psaní/vkládání
        self._src.bind("<FocusIn>",  self._src_focus)
        self._src.bind("<KeyPress>", self._src_key)
        self._src.bind("<FocusOut>", self._src_out)

    def _src_focus(self, _event=None):
        if self._ph_src:
            tb = self._src._textbox
            tb.tag_remove("sel", "1.0", "end")
            tb.mark_set("insert", "1.0")

    def _src_key(self, event):
        # Vazba widgetu běží před třídou Text, takže znak se vloží už do prázdna
        if self._ph_src and event.keysym not in _NON_EDIT_KEYS:
            self._src_in(None)

    def _show_placeholder(self):
        self._src.delete("0.0", "end")
        self._src.insert("0.0", tr("ph_src"), "ph")
        self._ph_src = True

    def _src_in(self, _):
        if self._ph_src:
            self._src.delete("0.0", "end")
            self._src._textbox.tag_remove("sel", "1.0", "end")
            self._ph_src = False

    def _src_out(self, _):
        if not self.engine.busy and not self._src.get("0.0", "end-1c").strip():
            self._show_placeholder()
        self._update_src_count()

    def _style_paste(self, empty: bool):
        """Na prázdném listu je Vložit text hlavní akcí, jinak jen odkaz."""
        if empty == getattr(self, "_paste_primary", None):
            return
        self._paste_primary = empty
        if empty:
            self._paste_btn.configure(fg_color=PRIMARY, hover_color=PRIMARY_HOVER,
                                      text_color="#FFFFFF")
        else:
            self._paste_btn.configure(fg_color="transparent", hover_color=PAPER_RULE,
                                      text_color=INK)

    def _update_src_count(self):
        self._count_after = None
        self._style_paste(self._ph_src or not self._src.get("0.0", "end-1c").strip())
        if self._ph_src:
            self._src_count.configure(text=tr("chars_zero"))
            self._set_start_enabled(False)
            if not self.engine.busy:
                self._set_eta("")
            return
        text  = self._src.get("0.0", "end-1c")
        words = len(text.split())
        self._src_count.configure(
            text=tr("chars_fmt").format(c=len(text), w=words))
        if self.engine.busy:
            return
        self._set_start_enabled(bool(text.strip()))
        # Odhad, jak dlouho bude psaní trvat (bez pauz)
        cps = self.engine.wpm * 5 / 60
        est = round(len(text) / cps) if cps and text.strip() else 0
        self._set_eta(tr("eta_est").format(t=_fmt_eta(est)) if est else "")
        self._speed_lbl.configure(text=f"{self.engine.wpm} WPM")

    # ── Akce ─────────────────────────────────────────────────────────────────

    def _on_toggle(self):
        if self.engine.busy:
            self._on_pause()
        else:
            self._on_start()

    # ── Licenční okno (objeví se jen se zapnutým paywallem, viz PAYMENTS.md) ──

    def _open_license_window(self):
        if getattr(self, "_lic_win", None) is not None and self._lic_win.winfo_exists():
            self._lic_win.lift()
            return
        st  = licensing.get_state()
        win = self._lic_win = ctk.CTkToplevel(self, fg_color=SPINE)
        win.title(tr("lic_title"))
        win.geometry("440x290")
        win.attributes("-topmost", True)

        head = (tr("lic_expired") if st.status == "expired"
                else tr("lic_trial_days").format(d=st.days_left))
        ctk.CTkLabel(win, text=head,
                     font=ctk.CTkFont(size=18, weight="bold"),
                     text_color=T_PRI).pack(pady=(26, 4))
        if st.message:
            ctk.CTkLabel(win, text=st.message, text_color=T_SEC).pack()

        entry = ctk.CTkEntry(win, placeholder_text=tr("lic_key_ph"),
                             width=360, height=34, corner_radius=8,
                             fg_color=TRACK, border_color=CONTROL,
                             text_color=T_PRI, placeholder_text_color=T_TER)
        entry.pack(pady=(18, 6))
        info = ctk.CTkLabel(win, text="", text_color=T_SEC)
        info.pack()

        def do_activate():
            key = entry.get().strip()
            if not key:
                return
            info.configure(text=tr("lic_checking"), text_color=T_SEC)

            def worker():
                ok, msg = licensing.activate(key)

                def done():
                    info.configure(text=msg,
                                   text_color=SUCCESS if ok else DANGER)
                    if ok:
                        win.after(1500, win.destroy)
                self._ui_queue.put(lambda: done() if win.winfo_exists() else None)
            threading.Thread(target=worker, daemon=True).start()

        ctk.CTkButton(win, text=tr("lic_btn_activate"), width=360, height=36,
                      corner_radius=9, fg_color=PAPER, hover_color="#FFFFFF",
                      text_color=INK, font=ctk.CTkFont(size=13, weight="bold"),
                      command=do_activate).pack(pady=(10, 6))
        ctk.CTkButton(win, text=tr("lic_btn_buy"), width=360, height=36,
                      corner_radius=9, fg_color="transparent",
                      hover_color=CONTROL, border_width=1, border_color=EDGE,
                      text_color=T_PRI, font=ctk.CTkFont(size=13),
                      command=lambda: webbrowser.open(licensing.BUY_URL)
                      ).pack()

    def _on_start(self):
        if self._ph_src:
            return
        if not licensing.allow_typing():
            self._open_license_window()
            return
        text = self._src.get("0.0", "end-1c").replace("\x00", "")
        if not text.strip():
            return
        if not _accessibility_ok(prompt=True):
            self._badge_set(tr("badge_perm"), WARN)
            messagebox.showwarning(tr("warn_title"), tr("warn_body"),
                                   parent=self)
            return

        # Normalizovat konce řádků a Unicode pro shodný výpočet v UI i simulaci
        text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
        self._source_text = text
        self._ui_pos      = 0
        self._tk_pos      = 0
        self._last_result = None
        self._progress_cache = None
        self._last_ui_status = None
        self._visual_progress = 0.0
        self._target_progress = 0.0

        # Celý text je nejdřív světle šedý a postupně tmavne, jak se píše
        tb = self._src._textbox
        self._src.delete("0.0", "end")
        self._src.insert("0.0", text)
        tb.tag_add("pending", "1.0", "end")
        tb.mark_set("insert", "1.0")
        tb.see("1.0")
        self._src.configure(state="disabled")

        self._stop_btn.configure(state="normal")
        self._paste_btn.configure(state="disabled")
        self._clear_btn.configure(state="disabled")
        self._start_btn.configure(
            text=f"{tr('btn_pause')}   {_hotkey_label(self._hk['toggle'])}")

        self._set_progress_line(0)
        self._pct_lbl.configure(text="0 %")

        self.engine.start(text)
        self._poll()

    def _on_pause(self):
        if not self.engine.busy:
            return
        paused = self.engine.toggle_pause()
        key = "btn_resume" if paused else "btn_pause"
        self._start_btn.configure(
            text=f"{tr(key)}   {_hotkey_label(self._hk['toggle'])}")

    def _on_stop(self):
        if self.engine.busy:
            self.engine.stop()

    def _on_close(self):
        self._closing = True
        self._anim_running = False
        self.engine.stop()
        if self._hotkeys is not None:
            self._hotkeys.stop()
            with contextlib.suppress(Exception):
                self._hotkeys.join(timeout=0.5)
        if self._capture_listener is not None:
            self._capture_listener.stop()
            with contextlib.suppress(Exception):
                self._capture_listener.join(timeout=0.5)
        if getattr(self, "_lic_win", None) is not None and self._lic_win.winfo_exists():
            self._lic_win.destroy()
        if self._tut_win is not None and self._tut_win.winfo_exists():
            self._tut_win.destroy()
        with contextlib.suppress(Exception):
            for after_id in self.tk.call("after", "info"):
                with contextlib.suppress(Exception):
                    self.tk.call("after", "cancel", after_id)
        self.destroy()

    # ── Polling smyčka (jediné místo, které sahá na widgety) ─────────────────

    def _poll(self):
        e  = self.engine
        st = e.status

        if st == "countdown" and (st, e.countdown) != self._last_ui_status:
            self._cd_num.configure(text=str(e.countdown))
            if not self._cd_frame.winfo_ismapped():
                self._cd_frame.place(relx=0.5, rely=0.46, anchor="center")
            self._badge_set(tr("badge_in").format(n=e.countdown), WARN)
        elif st == "typing" and st != self._last_ui_status:
            self._cd_frame.place_forget()
            self._badge_set(tr("badge_typing"), LIVE)
        elif st == "break":
            self._badge_set(tr("badge_break"), WARN)
        elif st == "paused":
            self._badge_set(tr("badge_paused"), T_TER)
        self._last_ui_status = (st, e.countdown) if st == "countdown" else st

        # Pero obtahuje nově napsané znaky z tužky na inkoust
        if e.pos > self._ui_pos:
            new = self._source_text[self._ui_pos:e.pos]
            self._ui_pos = e.pos
            start = self._tk_pos
            self._tk_pos += len(new)
            tb = self._src._textbox
            tb.tag_remove("pending", f"1.0+{start}c", f"1.0+{self._tk_pos}c")
            tb.tag_remove("fresh", "1.0", "end")
            tb.tag_add("fresh", f"1.0+{max(0, self._tk_pos - FRESH_CHARS)}c",
                       f"1.0+{self._tk_pos}c")
            tb.see(f"1.0+{self._tk_pos}c")
        if e.busy:
            self._place_caret()

        pct = e.pos / e.total if e.total else 0
        progress = (e.pos, e.total, e.wpm)
        if progress != self._progress_cache:
            self._progress_cache = progress
            self._target_progress = pct
            self._pct_lbl.configure(text=f"{int(pct * 100)} %")
            self._speed_lbl.configure(text=f"{e.wpm} WPM")
            cps = e.wpm * 5 / 60
            eta = max(0, round((e.total - e.pos) / cps)) if cps else 0
            self._set_eta(tr("eta_left").format(t=_fmt_eta(eta)))

        if e.busy:
            self.after(POLL_MS, self._poll)
        else:
            # Vlákno mohlo skončit mezi čteními — rozhoduje až konečný stav
            self._finish(e.status)

    def _finish(self, result: str):
        self._src._textbox.tag_remove("fresh", "1.0", "end")
        self._cd_frame.place_forget()
        self._caret.place_forget()
        self._src.configure(state="normal")
        self._stop_btn.configure(state="disabled")
        self._paste_btn.configure(state="normal")
        self._clear_btn.configure(state="normal")
        self._start_btn.configure(
            text=f"{tr('btn_start')}   {_hotkey_label(self._hk['toggle'])}")
        self._show_result(result)

    def _show_result(self, result: str):
        self._last_result = result
        if result == "completed":
            self._src._textbox.tag_remove("pending", "1.0", "end")
            self._target_progress = 1.0
            self._visual_progress = 1.0
            self._set_progress_line(1.0)
            self._pct_lbl.configure(text="100 %")
            self._set_eta(tr("eta_done"))
            self._badge_set(tr("badge_done"), SUCCESS)
        elif result == "error":
            self._badge_set(tr("badge_error"), DANGER)
        else:
            self._badge_set(tr("badge_stopped"), T_TER)

    def _badge_set(self, text: str, color: str):
        key = (text, color)
        if key == self._badge_cache:
            return
        self._badge_cache = key
        self._badge.configure(text=text)
        self._status_dot.configure(text_color=color)

    # ── Návod — čte se na bílém listu ────────────────────────────────────────

    def _open_tutorial(self):
        if self._tut_win is not None and self._tut_win.winfo_exists():
            self._tut_win.lift()
            return

        win = ctk.CTkToplevel(self)
        win.title(tr("tut_title"))
        win.geometry("600x680")
        win.minsize(500, 500)
        win.configure(fg_color=PAPER)
        self._tut_win = win

        box = ctk.CTkScrollableFrame(win, fg_color=PAPER,
                                     scrollbar_button_color=PAPER_RULE,
                                     scrollbar_button_hover_color="#C6CED8")
        box.pack(fill="both", expand=True, padx=16, pady=12)

        brand = ctk.CTkFrame(box, fg_color="transparent")
        brand.pack(anchor="w", padx=20, pady=(14, 0))
        _doc_icon(brand, bg=PAPER).pack(side="left", padx=(0, 12))
        ctk.CTkLabel(brand, text="Docs Writer",
                     font=ctk.CTkFont(size=24, weight="bold"),
                     text_color=INK).pack(side="left")

        def h(text):
            ctk.CTkLabel(box, text=text,
                         font=ctk.CTkFont(size=16, weight="bold"),
                         text_color=INK).pack(anchor="w", padx=20, pady=(20, 6))

        def p(text):
            ctk.CTkLabel(box, text=text,
                         font=ctk.CTkFont(size=13),
                         text_color="#3C4656", wraplength=500,
                         justify="left").pack(anchor="w", padx=20, pady=(0, 4))

        hotkeys = {"toggle": _hotkey_label(self._hk["toggle"]),
                   "stop":   _hotkey_label(self._hk["stop"])}
        for section in ("what", "perm", "use", "style", "rev", "keys", "tips"):
            h(tr(f"tut_h_{section}"))
            p(tr(f"tut_p_{section}").format(**hotkeys))

    # ── Aktualizace z GitHubu ────────────────────────────────────────────────

    def _check_updates(self):
        if self._update_url:
            webbrowser.open(self._update_url)
            return
        if self._update_pending:
            return
        self._update_pending = True
        self._upd_lbl.configure(text=tr("upd_checking"), text_color=T_TER)
        threading.Thread(target=self._fetch_update, args=(self._ui_generation,), daemon=True).start()

    def _fetch_update(self, generation):
        try:
            req = urllib.request.Request(
                UPDATE_API, headers={"User-Agent": "DocsWriter"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.load(resp)
            latest = data.get("tag_name", "").lstrip("vV")
            url    = data.get("html_url", RELEASES_URL)
            newer  = _is_newer_version(latest, APP_VERSION)
            if not url.startswith(f"{RELEASES_URL}/"):
                url = RELEASES_URL
            self._ui_queue.put(lambda: self._complete_update(generation, latest, newer, url))
        except Exception:
            self._ui_queue.put(lambda: self._complete_update(generation))

    def _complete_update(self, generation, latest=None, newer=False, url=None):
        self._update_pending = False
        if generation != self._ui_generation:
            return
        if latest is None:
            self._upd_lbl.configure(text=tr("upd_fail"), text_color=WARN)
        else:
            self._show_update(latest, newer, url)

    def _show_update(self, latest: str, newer: bool, url: str):
        if newer:
            self._update_url = url
            self._upd_btn.configure(text=tr("upd_download").format(v=latest),
                                    fg_color=PAPER, hover_color="#FFFFFF",
                                    text_color=INK)
            self._upd_lbl.configure(text=tr("upd_new"),
                                    text_color=SUCCESS)
        else:
            self._upd_lbl.configure(text=tr("upd_latest").format(v=APP_VERSION),
                                    text_color=SUCCESS)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _is_newer_version(latest_str: str, current_str: str) -> bool:
    if not latest_str:
        return False
    try:
        return _parse_version(latest_str) > _parse_version(current_str)
    except Exception:
        def to_ints(s):
            nums = re.findall(r"\d+", s.split("-")[0])
            return tuple(int(n) for n in nums) if nums else (0,)
        return to_ints(latest_str) > to_ints(current_str)


def _ver_tuple(v: str) -> tuple:
    try:
        parsed = _parse_version(v)
        return (parsed.major, parsed.minor, parsed.micro)
    except Exception:
        parts = []
        for p in v.split("-")[0].split("."):
            digits = "".join(ch for ch in p if ch.isdigit())
            parts.append(int(digits) if digits else 0)
        return tuple(parts) if parts else (0,)


def _fmt_eta(sec: int) -> str:
    if sec >= 60:
        return f"{sec // 60}m {sec % 60:02d}s"
    return f"{sec}s"


def _doc_icon(parent, bg: str) -> tk.Canvas:
    """Původní logo: modrý zaoblený čtverec s řádky dokumentu."""
    s, r = 32, 6
    c = tk.Canvas(parent, width=s, height=s, bg=bg, highlightthickness=0)
    # zaoblené modré pozadí
    for args in [
        (0,   0,   2*r, 2*r,  90,  90),
        (s-2*r, 0, s, 2*r,    0,  90),
        (0,   s-2*r, 2*r, s, 180,  90),
        (s-2*r, s-2*r, s, s, 270,  90),
    ]:
        c.create_arc(*args[:4], start=args[4], extent=args[5],
                     fill=LOGO_BLUE, outline=LOGO_BLUE)
    c.create_rectangle(r, 0, s-r, s, fill=LOGO_BLUE, outline=LOGO_BLUE)
    c.create_rectangle(0, r, s, s-r, fill=LOGO_BLUE, outline=LOGO_BLUE)
    # řádky dokumentu
    lh, lx1, lx2 = 2, 6, 26
    for y in (9, 14, 19):
        c.create_rectangle(lx1, y, lx2, y + lh, fill="white", outline="")
    # poslední řádek useknutý → vypadá jako rozepsaná věta
    c.create_rectangle(lx1, 24, lx1 + 11, 24 + lh, fill="white", outline="")
    return c


# ── Spuštění ──────────────────────────────────────────────────────────────────

def _set_dock_icon():
    """Nastaví ikonu v Docku při běhu ze zdrojáku (v .app ji řeší icon.icns)."""
    png = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "assets", "icon_1024.png")
    if not os.path.exists(png):
        return
    try:
        from AppKit import NSApplication, NSImage
        NSApplication.sharedApplication().setApplicationIconImage_(
            NSImage.alloc().initWithContentsOfFile_(png))
    except Exception:
        pass


def main(smoke_test=False):
    licensing.refresh_in_background()   # no-op, dokud je paywall vypnutý
    app = DocsWriterApp()
    # Až po vytvoření Tk okna — dřívější NSApplication.sharedApplication()
    # by Tk podstrčilo obyčejnou NSApplication místo TKApplication a Tk
    # by spadl (chybějící selektor macOSVersion).
    _set_dock_icon()
    try:
        from AppKit import NSApplication
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    except Exception:
        pass
    smoke_result = []
    if smoke_test:
        def finish_smoke_test():
            smoke_result.append(app.winfo_viewable() and app._src.winfo_width() > 100)
            app._on_close()
        app.after(2000, finish_smoke_test)
    app.mainloop()
    if smoke_test:
        if smoke_result != [True]:
            raise RuntimeError("Startup smoke test failed")
        print(f"STARTUP_OK version={APP_VERSION}", flush=True)


if __name__ == "__main__":
    import sys
    main(smoke_test="--smoke-test" in sys.argv)
