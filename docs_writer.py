# =============================================================================
# DOCS WRITER — dark mode, moderní UI
# =============================================================================

import contextlib
import json
import logging
import os
import queue
import threading
import time
import random
import urllib.request
import webbrowser

import tkinter as tk
from tkinter import messagebox
import customtkinter as ctk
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

# ── Téma ─────────────────────────────────────────────────────────────────────
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# Tmavé barvy
BG          = "#10141C"
SIDEBAR_BG  = "#171D28"
PANEL_BG    = "#1B2330"
TOOLBAR_BG  = "#141B26"
BORDER      = "#303D50"
ACCENT      = "#4f6fff"
ACCENT_DIM  = "#2a3d99"
SUCCESS     = "#30D158"
WARN        = "#FF9F0A"
DANGER      = "#FF453A"
T_PRI       = "#F2F2F7"
T_SEC       = "#B1BED0"
T_TER       = "#8C9BB0"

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
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


# ── Lokalizace ────────────────────────────────────────────────────────────────
# tr(key) vrací text v aktuálním jazyce; chybějící klíč spadne na češtinu.

LANGUAGES = {"cs": "Čeština", "en": "English", "de": "Deutsch"}

STRINGS = {
    "cs": {
        "acc_off": "Zpřístupnění není povoleno",
        "permissions_checking": "Ověřuji oprávnění…",
        "permissions_ok": "●  Oprávnění jsou připravena  ·  Nastavení macOS ↗",
        "permissions_needed": "●  Dokonči oprávnění pro psaní a zkratky  ·  Otevřít nastavení ↗",
        "btn_paste": "Vložit text",
        "btn_clear": "Vymazat",
        "badge_error": "CHYBA PSANÍ",
        "sec_speed":     "RYCHLOST",
        "sec_style":     "STYL PSANÍ",
        "sl_jitter":     "Rozptyl úderů",
        "sl_sentence":   "Pauza po větě",
        "sl_thinking":   "Zamyšlení",
        "sl_typos":      "Překlepy",
        "off":           "vypnuto",
        "sec_history":   "HISTORIE DOKUMENTU",
        "rev_breaks":    "Revizní pauzy",
        "rev_hint":      "Delší přestávky (~3–7 s) rozsekají\nhistorii verzí jako u člověka.",
        "sl_rev_every":  "Zhruba každých",
        "sec_settings":  "NASTAVENÍ",
        "lang_label":    "Jazyk",
        "sec_hotkeys":   "KLÁVESOVÉ ZKRATKY",
        "hk_toggle":     "Start / pauza",
        "hk_stop":       "Stop",
        "hk_press":      "Stiskni zkratku…",
        "cd_switch":     "Přepni do cílové aplikace!",
        "btn_tutorial":  "📖  Tutoriál",
        "btn_updates":   "⬆  Zkontrolovat aktualizace",
        "acc_on":        "Zpřístupnění povoleno",
        "new_session":   "Pracovní plocha",
        "badge_ready":   "PŘIPRAVENO",
        "badge_typing":  "PÍŠU",
        "badge_break":   "PŘESTÁVKA ✍",
        "badge_paused":  "POZASTAVENO",
        "badge_done":    "HOTOVO ✓",
        "badge_stopped": "ZASTAVENO",
        "badge_perm":    "CHYBÍ OPRÁVNĚNÍ",
        "badge_in":      "Za {n}s…",
        "btn_stop":      "Stop",
        "btn_start":     "Start",
        "btn_pause":     "Pauza",
        "btn_resume":    "Pokračovat",
        "src_hdr":       "ZDROJ",
        "out_hdr":       "PRŮBĚH PSANÍ",
        "chars_zero":    "0 znaků",
        "chars_fmt":     "{c} znaků · {w} slov",
        "ph_src":        "Vlož text sem…",
        "ph_out":        "Sem se bude zobrazovat psaný text…",
        "hint_bar":      "{toggle} start/pauza   ·   {stop} stop",
        "upd_checking":  "Kontroluji…",
        "upd_fail":      "Kontrola selhala. Zkus to později.",
        "upd_download":  "⬆  Stáhnout v{v}",
        "upd_new":       "Je k dispozici nová verze!",
        "upd_latest":    "Máš nejnovější verzi ✓ (v{v})",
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
        "tut_p_use":     "1.  Vlož text do levého pole ZDROJ.\n"
                         "2.  Klikni Start (nebo zmáčkni {toggle} — funguje "
                         "odkudkoliv).\n"
                         "3.  Během 4sekundového odpočtu klikni do cílového "
                         "okna.\n"
                         "4.  Sleduj průběh v pravém panelu LIVE OUTPUT.\n"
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
        "tut_p_keys":    "V sidebaru v sekci KLÁVESOVÉ ZKRATKY klikni na "
                         "tlačítko u akce a stiskni novou kombinaci — uloží "
                         "se a platí hned, i globálně.",
        "tut_h_tips":    "Tipy",
        "tut_p_tips":    "•  Všechna nastavení jdou měnit i za běhu psaní.\n"
                         "•  {stop} funguje globálně — nemusíš se přepínat "
                         "zpátky.\n"
                         "•  Diakritika a jakýkoliv jazyk fungují (znaky se "
                         "posílají jako Unicode).",
    },
    "en": {
        "acc_off": "Accessibility is not allowed",
        "permissions_checking": "Checking permissions…",
        "permissions_ok": "●  Permissions ready  ·  macOS settings ↗",
        "permissions_needed": "●  Set up typing and shortcut permissions  ·  Open settings ↗",
        "btn_paste": "Paste text",
        "btn_clear": "Clear",
        "badge_error": "TYPING ERROR",
        "sec_speed":     "SPEED",
        "sec_style":     "TYPING STYLE",
        "sl_jitter":     "Keystroke variance",
        "sl_sentence":   "Sentence pause",
        "sl_thinking":   "Thinking pauses",
        "sl_typos":      "Typos",
        "off":           "off",
        "sec_history":   "DOCUMENT HISTORY",
        "rev_breaks":    "Revision breaks",
        "rev_hint":      "Longer breaks (~3–7 s) split the\nversion history like a human would.",
        "sl_rev_every":  "Roughly every",
        "sec_settings":  "SETTINGS",
        "lang_label":    "Language",
        "sec_hotkeys":   "KEYBOARD SHORTCUTS",
        "hk_toggle":     "Start / pause",
        "hk_stop":       "Stop",
        "hk_press":      "Press a shortcut…",
        "cd_switch":     "Switch to the target app!",
        "btn_tutorial":  "📖  Tutorial",
        "btn_updates":   "⬆  Check for updates",
        "acc_on":        "Accessibility enabled",
        "new_session":   "New session",
        "badge_ready":   "READY",
        "badge_typing":  "TYPING",
        "badge_break":   "BREAK ✍",
        "badge_paused":  "PAUSED",
        "badge_done":    "DONE ✓",
        "badge_stopped": "STOPPED",
        "badge_perm":    "PERMISSION MISSING",
        "badge_in":      "In {n}s…",
        "btn_stop":      "Stop",
        "btn_start":     "Start",
        "btn_pause":     "Pause",
        "btn_resume":    "Resume",
        "src_hdr":       "SOURCE",
        "out_hdr":       "LIVE OUTPUT",
        "chars_zero":    "0 characters",
        "chars_fmt":     "{c} characters · {w} words",
        "ph_src":        "Paste your text here…",
        "ph_out":        "Typed text will appear here…",
        "hint_bar":      "{toggle} start/pause   ·   {stop} stop",
        "upd_checking":  "Checking…",
        "upd_fail":      "Check failed. Please try again later.",
        "upd_download":  "⬆  Download v{v}",
        "upd_new":       "A new version is available!",
        "upd_latest":    "You're up to date ✓ (v{v})",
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
        "tut_p_use":     "1.  Paste your text into the left SOURCE box.\n"
                         "2.  Click Start (or press {toggle} — works from "
                         "anywhere).\n"
                         "3.  During the 4-second countdown click into the "
                         "target window.\n"
                         "4.  Watch the progress in the right LIVE OUTPUT "
                         "panel.\n"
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
        "tut_p_keys":    "In the sidebar under KEYBOARD SHORTCUTS click the "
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
    },
    "de": {
        "acc_off": "Bedienungshilfen nicht erlaubt",
        "permissions_checking": "Berechtigungen werden geprüft…",
        "permissions_ok": "●  Berechtigungen bereit  ·  macOS-Einstellungen ↗",
        "permissions_needed": "●  Schreib- und Tastaturzugriff einrichten  ·  Einstellungen öffnen ↗",
        "btn_paste": "Einfügen",
        "btn_clear": "Leeren",
        "badge_error": "SCHREIBFEHLER",
        "sec_speed":     "TEMPO",
        "sec_style":     "SCHREIBSTIL",
        "sl_jitter":     "Anschlag-Streuung",
        "sl_sentence":   "Satzpause",
        "sl_thinking":   "Nachdenken",
        "sl_typos":      "Tippfehler",
        "off":           "aus",
        "sec_history":   "DOKUMENTVERLAUF",
        "rev_breaks":    "Revisionspausen",
        "rev_hint":      "Längere Pausen (~3–7 s) teilen den\nVersionsverlauf wie bei einem Menschen.",
        "sl_rev_every":  "Etwa alle",
        "sec_settings":  "EINSTELLUNGEN",
        "lang_label":    "Sprache",
        "sec_hotkeys":   "TASTENKÜRZEL",
        "hk_toggle":     "Start / Pause",
        "hk_stop":       "Stopp",
        "hk_press":      "Kürzel drücken…",
        "cd_switch":     "Wechsle zur Ziel-App!",
        "btn_tutorial":  "📖  Tutorial",
        "btn_updates":   "⬆  Nach Updates suchen",
        "acc_on":        "Bedienungshilfen erlaubt",
        "new_session":   "Neue Session",
        "badge_ready":   "BEREIT",
        "badge_typing":  "TIPPT",
        "badge_break":   "PAUSE ✍",
        "badge_paused":  "PAUSIERT",
        "badge_done":    "FERTIG ✓",
        "badge_stopped": "GESTOPPT",
        "badge_perm":    "BERECHTIGUNG FEHLT",
        "badge_in":      "In {n}s…",
        "btn_stop":      "Stopp",
        "btn_start":     "Start",
        "btn_pause":     "Pause",
        "btn_resume":    "Weiter",
        "src_hdr":       "QUELLE",
        "out_hdr":       "LIVE OUTPUT",
        "chars_zero":    "0 Zeichen",
        "chars_fmt":     "{c} Zeichen · {w} Wörter",
        "ph_src":        "Text hier einfügen…",
        "ph_out":        "Der getippte Text erscheint hier…",
        "hint_bar":      "{toggle} Start/Pause   ·   {stop} Stopp",
        "upd_checking":  "Prüfe…",
        "upd_fail":      "Prüfung fehlgeschlagen. Später erneut versuchen.",
        "upd_download":  "⬆  v{v} herunterladen",
        "upd_new":       "Eine neue Version ist verfügbar!",
        "upd_latest":    "Du hast die neueste Version ✓ (v{v})",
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
        "tut_p_use":     "1.  Füge den Text links in das Feld QUELLE ein.\n"
                         "2.  Klicke Start (oder drücke {toggle} — "
                         "funktioniert überall).\n"
                         "3.  Klicke während des 4-Sekunden-Countdowns in "
                         "das Zielfenster.\n"
                         "4.  Verfolge den Fortschritt rechts im Panel LIVE "
                         "OUTPUT.\n"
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
        "tut_p_keys":    "Klicke in der Sidebar unter TASTENKÜRZEL auf die "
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


def _valid_hotkey(spec: str) -> bool:
    try:
        keyboard.HotKey.parse(spec)
        return True
    except Exception:
        return False


def _hotkey_label(spec: str) -> str:
    """'<ctrl>+<shift>+v' → '⌃⇧V', '<esc>' → 'ESC'."""
    out = ""
    for part in spec.split("+"):
        if part in _MOD_SYMBOLS:
            out += _MOD_SYMBOLS[part]
        elif part.startswith("<"):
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
    except AttributeError:
        return _accessibility_ok()


def _post_key(keycode: int = 0, char: str | None = None):
    down = Quartz.CGEventCreateKeyboardEvent(None, keycode, True)
    up   = Quartz.CGEventCreateKeyboardEvent(None, keycode, False)
    if char is not None:
        # Quartz počítá jednotky UTF-16; emoji potřebují dvě místo jedné.
        length = len(char.encode("utf-16-le")) // 2
        Quartz.CGEventKeyboardSetUnicodeString(down, length, char)
        Quartz.CGEventKeyboardSetUnicodeString(up,   length, char)
    Quartz.CGEventPost(Quartz.kCGSessionEventTap, down)
    Quartz.CGEventPost(Quartz.kCGSessionEventTap, up)


def type_char(char: str):
    if char == "\n":
        _post_key(keycode=_KEYCODE_RETURN)
    elif char == "\t":
        _post_key(keycode=_KEYCODE_TAB)
    else:
        _post_key(char=char)


def press_backspace():
    _post_key(keycode=_KEYCODE_BACKSPACE)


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
        self.status    = "idle"  # idle|countdown|typing|break|paused|completed|stopped

    @property
    def busy(self) -> bool:
        return self.status in ("countdown", "typing", "break", "paused")

    # ── Ovládání ─────────────────────────────────────────────────────────────

    def start(self, text: str):
        if self.busy:
            return
        self._stop_flag.clear()
        self._pause_flag.clear()
        self.pos       = 0
        self.total     = len(text)
        self.countdown = STARTUP_DELAY
        self.status    = "countdown"
        threading.Thread(target=self._run_safely, args=(text,), daemon=True).start()

    def _run_safely(self, text: str):
        try:
            self._run(text)
        except Exception:
            logging.exception("Typing failed")
            self.status = "error"

    def stop(self):
        self._stop_flag.set()
        self._pause_flag.clear()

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
        # Odpočet na přepnutí do cílové aplikace
        for remaining in range(STARTUP_DELAY, 0, -1):
            self.countdown = remaining
            if self._sleep(1.0):
                return
        self.countdown = 0
        self.status = "typing"

        next_break = self._next_break_at()
        prev = ""
        for i, char in enumerate(text):
            if self._sleep(0):
                return
            if self.typo_chance > 0:
                wrong = self._typo_for(char)
                if wrong:
                    type_char(wrong)
                    if self._sleep(random.uniform(0.12, 0.35)):
                        return
                    press_backspace()
                    if self._sleep(random.uniform(0.08, 0.20)):
                        return

            type_char(char)
            self.pos = i + 1

            # Revizní pauza na hranici slova — člověk se taky zvedne od klávesnice
            if (self.rev_breaks and char in " \n"
                    and time.monotonic() >= next_break):
                self.status = "break"
                if self._sleep(random.uniform(*REV_PAUSE)):
                    return
                self.status = "typing"
                next_break = self._next_break_at()

            if self._sleep(self._delay(char, prev)):
                return
            prev = char

        self.status = "completed"

    def _sleep(self, duration: float) -> bool:
        """Spí po malých krocích; reaguje na stop i pauzu. True = zastaveno."""
        end = time.monotonic() + duration
        while True:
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
            remaining = end - time.monotonic()
            if remaining <= 0:
                return False
            self._stop_flag.wait(min(0.05, remaining))

    # ── Model lidského psaní ─────────────────────────────────────────────────

    def _delay(self, char: str, prev: str) -> float:
        base  = 60.0 / (self.wpm * 5)                 # s/znak při daném WPM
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


# ── Hlavní aplikace ───────────────────────────────────────────────────────────

POLL_MS = 50  # ~20 fps — plynulé UI bez zahlcení Tk fronty


class DocsWriterApp(ctk.CTk):

    def __init__(self):
        super().__init__()
        self.title("Docs Writer")
        self.geometry("1120x720")
        self.minsize(980, 620)
        self.configure(fg_color=BG)

        self.engine       = TypingEngine()
        self._ph_src      = True
        self._source_text = ""
        self._ui_pos      = 0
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
        if self._hk["toggle"] == self._hk["stop"]:
            self._hk = {"toggle": DEFAULT_HOTKEY_TOGGLE, "stop": DEFAULT_HOTKEY_STOP}
        self._capture_listener = None

        self._layout()
        self._build_sidebar()
        self._build_main()

        # Globální zkratky fungují i když je fokus v cílové aplikaci
        self._hotkeys = None
        self.after(0, self._refresh_permissions)
        self.after(100, self._drain_ui_queue)
        # Nativní změna rámu musí proběhnout z Cocoa run loop, nikoli uvnitř
        # Python callbacku Tk (ten při vnořeném resize ztrácí stav GIL).
        from Foundation import NSOperationQueue
        NSOperationQueue.mainQueue().addOperationWithBlock_(self._style_native_window)

        self.protocol("WM_DELETE_WINDOW", self._on_close)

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
        trusted, monitoring = _accessibility_ok(), _input_monitoring_ok()
        state = (trusted, monitoring)
        if monitoring != self._hotkey_permission:
            self._hotkey_permission = monitoring
            self._start_hotkeys()
        if state != self._permission_cache:
            self._permission_cache = state
            self._acc_dot.configure(text_color=SUCCESS if trusted else WARN)
            self._acc_label.configure(text=tr("acc_on" if trusted else "acc_off"))
            self._permission_btn.configure(
                text=tr("permissions_ok" if all(state) else "permissions_needed"),
                text_color=T_SEC if all(state) else WARN)
        self.after(2000, self._refresh_permissions)

    def _open_permissions(self):
        pane = "Privacy_Accessibility" if not _accessibility_ok() else "Privacy_ListenEvent"
        webbrowser.open(f"x-apple.systempreferences:com.apple.preference.security?{pane}")

    def _capture_hotkey(self, which: str):
        """Po kliknutí na tlačítko zkratky nahraje další stisknutou kombinaci."""
        if self._capture_listener is not None:
            return
        if self.engine.busy:
            return
        if not _input_monitoring_ok():
            self._open_permissions()
            return
        self._hk_btns[which].configure(text=tr("hk_press"))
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
        self._capture_listener = listener
        listener.start()
        self.after(10000, lambda: self._cancel_capture(listener, which))

    def _cancel_capture(self, listener, which):
        if self._capture_listener is listener:
            listener.stop()
            self._apply_hotkey(which, self._hk[which])

    def _apply_hotkey(self, which: str, spec: str):
        self._capture_listener = None
        other = self._hk["stop" if which == "toggle" else "toggle"]
        if _valid_hotkey(spec) and spec != other:
            self._hk[which] = spec
            self._settings[f"hotkey_{which}"] = spec
            _save_settings(self._settings)
        self._start_hotkeys()
        self._hk_btns[which].configure(text=_hotkey_label(self._hk[which]))
        self._refresh_hotkey_labels()

    def _refresh_hotkey_labels(self):
        tg = _hotkey_label(self._hk["toggle"])
        if self.engine.busy:
            key = "btn_pause" if self.engine.status != "paused" else "btn_resume"
        else:
            key = "btn_start"
        self._start_btn.configure(text=f"{tr(key)}  {tg}")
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
        output = self._source_text[:self._ui_pos]
        self._ui_generation += 1
        if self._count_after is not None:
            self.after_cancel(self._count_after)
            self._count_after = None
        self._permission_cache = None
        if self._tut_win is not None and self._tut_win.winfo_exists():
            self._tut_win.destroy()
        self._tut_win     = None
        self._badge_cache = None
        self._update_url  = None
        for w in self.winfo_children():
            w.destroy()
        self._layout()
        self._build_sidebar()
        self._build_main()
        if output:
            self._out.configure(state="normal", text_color=T_PRI)
            self._out.delete("0.0", "end")
            self._out.insert("0.0", output)
            self._out.configure(state="disabled")
            self._progress_cache = None
            self._poll()
        if src.strip():
            self._src.delete("0.0", "end")
            self._src.insert("0.0", src)
            self._src.configure(text_color=T_PRI)
            self._ph_src = False
            self._update_src_count()

    # ── Layout mřížka ────────────────────────────────────────────────────────

    def _layout(self):
        self.grid_columnconfigure(0, weight=0, minsize=248)
        self.grid_columnconfigure(1, weight=0, minsize=1)
        self.grid_columnconfigure(2, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._sb = ctk.CTkFrame(self, width=248, corner_radius=0, fg_color=SIDEBAR_BG)
        self._sb.grid(row=0, column=0, sticky="nsew")
        self._sb.grid_propagate(False)

        ctk.CTkFrame(self, width=1, corner_radius=0, fg_color=BORDER).grid(
            row=0, column=1, sticky="ns")

        self._mn = ctk.CTkFrame(self, corner_radius=0, fg_color=BG)
        self._mn.grid(row=0, column=2, sticky="nsew")
        self._mn.grid_columnconfigure(0, weight=1)
        self._mn.grid_rowconfigure(2, weight=1)

    # ── Sidebar ───────────────────────────────────────────────────────────────

    def _build_sidebar(self):
        sb = self._sb

        # App header (pevný)
        hdr = ctk.CTkFrame(sb, fg_color="transparent")
        # Místo pro původní macOS tlačítka v levém horním rohu.
        hdr.pack(fill="x", padx=16, pady=(40, 12))

        icon = _doc_icon(hdr, bg=SIDEBAR_BG)
        icon.pack(side="left")

        meta = ctk.CTkFrame(hdr, fg_color="transparent")
        meta.pack(side="left", padx=(10, 0))
        ctk.CTkLabel(meta, text="Docs Writer",
                     font=ctk.CTkFont(size=14, weight="bold"),
                     text_color=T_PRI).pack(anchor="w")
        ctk.CTkLabel(meta, text=f"v{APP_VERSION}",
                     font=ctk.CTkFont(size=10),
                     text_color=T_TER).pack(anchor="w")
        self._bind_window_drag(hdr)

        _div(sb)

        # Posuvná část s nastavením stylu psaní
        sc = ctk.CTkScrollableFrame(sb, fg_color="transparent",
                                    scrollbar_button_color=BORDER,
                                    scrollbar_button_hover_color="#5A5A5E")
        sc.pack(fill="both", expand=True)

        e = self.engine   # init hodnoty z enginu — přežijí přestavbu UI

        _lbl(sc, tr("sec_speed"), padx=8)
        self._param_slider(
            sc, "WPM", 5, 480, e.wpm, 475,
            lambda v: str(round(v)),
            lambda v: setattr(self.engine, "wpm", round(v)))

        _div_in(sc)
        _lbl(sc, tr("sec_style"), padx=8)
        self._param_slider(
            sc, tr("sl_jitter"), 0, 90, round(e.jitter * 100), 18,
            lambda v: f"{int(v)} %",
            lambda v: setattr(self.engine, "jitter", v / 100))
        self._param_slider(
            sc, tr("sl_sentence"), 0, 200, round(e.sentence_pause * 100), 40,
            lambda v: f"{v / 100:.1f} s",
            lambda v: setattr(self.engine, "sentence_pause", v / 100))
        self._param_slider(
            sc, tr("sl_thinking"), 0, 20, round(e.thinking_chance * 100), 20,
            lambda v: f"{int(v)} %",
            lambda v: setattr(self.engine, "thinking_chance", v / 100))
        self._param_slider(
            sc, tr("sl_typos"), 0, 8, e.typo_chance * 100, 16,
            lambda v: f"{v:.1f} %" if v else tr("off"),
            lambda v: setattr(self.engine, "typo_chance", v / 100))

        _div_in(sc)
        _lbl(sc, tr("sec_history"), padx=8)
        rev_row = ctk.CTkFrame(sc, fg_color="transparent")
        rev_row.pack(fill="x", padx=8, pady=(6, 2))
        ctk.CTkLabel(rev_row, text=tr("rev_breaks"),
                     font=ctk.CTkFont(size=12), text_color=T_SEC).pack(side="left")
        self._rev_sw = ctk.CTkSwitch(rev_row, text="",
                                     onvalue=True, offvalue=False,
                                     progress_color=ACCENT,
                                     button_color="#FFFFFF",
                                     button_hover_color="#DDDDDD",
                                     command=lambda: setattr(
                                         self.engine, "rev_breaks",
                                         bool(self._rev_sw.get())))
        self._rev_sw.select() if e.rev_breaks else self._rev_sw.deselect()
        self._rev_sw.pack(side="right")
        ctk.CTkLabel(sc, text=tr("rev_hint"),
                     font=ctk.CTkFont(size=10), text_color=T_TER,
                     justify="left").pack(anchor="w", padx=8, pady=(0, 4))
        self._param_slider(
            sc, tr("sl_rev_every"), 15, 180, e.rev_interval, 33,
            lambda v: f"{int(v)} s",
            lambda v: setattr(self.engine, "rev_interval", int(v)))

        _div_in(sc)
        _lbl(sc, tr("sec_hotkeys"), padx=8)
        self._hk_btns = {}
        for which in ("toggle", "stop"):
            hk_row = ctk.CTkFrame(sc, fg_color="transparent")
            hk_row.pack(fill="x", padx=8, pady=(6, 2))
            ctk.CTkLabel(hk_row, text=tr(f"hk_{which}"),
                         font=ctk.CTkFont(size=12),
                         text_color=T_SEC).pack(side="left")
            btn = ctk.CTkButton(hk_row, text=_hotkey_label(self._hk[which]),
                                width=92, height=24, corner_radius=6,
                                fg_color="#3A3A3C", hover_color="#4A4A4E",
                                text_color=T_PRI,
                                font=ctk.CTkFont(size=11, family="Menlo"),
                                command=lambda w=which: self._capture_hotkey(w))
            btn.pack(side="right")
            self._hk_btns[which] = btn

        _div_in(sc)
        _lbl(sc, tr("sec_settings"), padx=8)
        lang_row = ctk.CTkFrame(sc, fg_color="transparent")
        lang_row.pack(fill="x", padx=8, pady=(6, 4))
        ctk.CTkLabel(lang_row, text=tr("lang_label"),
                     font=ctk.CTkFont(size=12),
                     text_color=T_SEC).pack(side="left")
        self._lang_menu = ctk.CTkOptionMenu(
            lang_row, values=list(LANGUAGES.values()),
            width=110, height=24, corner_radius=6,
            fg_color="#3A3A3C", button_color="#3A3A3C",
            button_hover_color="#4A4A4E",
            dropdown_fg_color=SIDEBAR_BG,
            font=ctk.CTkFont(size=11),
            command=self._on_language)
        self._lang_menu.set(LANGUAGES[_lang])
        self._lang_menu.pack(side="right")

        # Pevná spodní část
        _div(sb)

        # Countdown display (skryté dokud nezačne)
        self._cd_frame = ctk.CTkFrame(sb, fg_color=ACCENT_DIM, corner_radius=12)
        self._cd_frame.pack(fill="x", padx=16, pady=10)
        self._cd_frame.pack_forget()  # skryté

        ctk.CTkLabel(self._cd_frame,
                     text=tr("cd_switch"),
                     font=ctk.CTkFont(size=11, weight="bold"),
                     text_color="white").pack(pady=(10, 2))
        self._cd_num = ctk.CTkLabel(self._cd_frame, text=str(STARTUP_DELAY),
                                     font=ctk.CTkFont(size=42, weight="bold"),
                                     text_color="white")
        self._cd_num.pack(pady=(0, 10))

        btns = ctk.CTkFrame(sb, fg_color="transparent")
        btns.pack(fill="x", padx=16, pady=(10, 4))

        ctk.CTkButton(btns, text=tr("btn_tutorial"),
                      height=30, corner_radius=8,
                      fg_color="#3A3A3C", hover_color="#4A4A4E",
                      text_color=T_PRI, anchor="w",
                      font=ctk.CTkFont(size=12),
                      command=self._open_tutorial).pack(fill="x", pady=(0, 6))

        self._upd_btn = ctk.CTkButton(btns, text=tr("btn_updates"),
                                      height=30, corner_radius=8,
                                      fg_color="#3A3A3C", hover_color="#4A4A4E",
                                      text_color=T_PRI, anchor="w",
                                      font=ctk.CTkFont(size=12),
                                      command=self._check_updates)
        self._upd_btn.pack(fill="x")

        self._upd_lbl = ctk.CTkLabel(btns, text="",
                                     font=ctk.CTkFont(size=10),
                                     text_color=T_TER)
        self._upd_lbl.pack(anchor="w", pady=(4, 0))

        _div(sb)
        acc = ctk.CTkFrame(sb, fg_color="transparent")
        acc.pack(fill="x", padx=16, pady=8)
        self._acc_dot = ctk.CTkLabel(acc, text="●", text_color=T_TER,
                                    font=ctk.CTkFont(size=10))
        self._acc_dot.pack(side="left")
        self._acc_label = ctk.CTkLabel(acc, text=tr("permissions_checking"),
                                     font=ctk.CTkFont(size=11), text_color=T_SEC)
        self._acc_label.pack(side="left", padx=(6, 0))

    def _param_slider(self, parent, title, frm, to, init, steps, fmt, setter):
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(fill="x", padx=8, pady=(4, 8))

        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x")
        ctk.CTkLabel(row, text=title, font=ctk.CTkFont(size=11),
                     text_color=T_SEC).pack(side="left")
        val = ctk.CTkLabel(row, text=fmt(init),
                           font=ctk.CTkFont(size=12, weight="bold"),
                           text_color=ACCENT)
        val.pack(side="right")

        def on_change(v):
            val.configure(text=fmt(v))
            setter(v)

        s = ctk.CTkSlider(box, from_=frm, to=to, number_of_steps=steps,
                          button_color=ACCENT, button_hover_color="#3a52d4",
                          progress_color=ACCENT, fg_color=BORDER,
                          height=13, command=on_change)
        s.set(init)
        setter(init)
        s.pack(fill="x", pady=(4, 0))
        return s

    # ── Hlavní oblast ─────────────────────────────────────────────────────────

    def _build_main(self):
        m = self._mn

        # Toolbar
        tb = ctk.CTkFrame(m, height=76, corner_radius=0, fg_color=TOOLBAR_BG)
        tb.grid(row=0, column=0, sticky="ew")
        tb.grid_propagate(False)

        tb_l = ctk.CTkFrame(tb, fg_color="transparent")
        tb_l.pack(side="left", padx=18, fill="y")
        ctk.CTkLabel(tb_l, text=tr("new_session"),
                     font=ctk.CTkFont(size=18, weight="bold"),
                     text_color=T_PRI).pack(side="left")
        self._badge = ctk.CTkLabel(tb_l, text=f"  {tr('badge_ready')}  ",
                                    font=ctk.CTkFont(size=10, weight="bold"),
                                    text_color=T_SEC,
                                    fg_color="#3A3A3C",
                                    corner_radius=6)
        self._badge.pack(side="left", padx=10)
        self._bind_window_drag(tb_l)
        tb.bind("<ButtonPress-1>", self._begin_window_drag, add="+")
        tb.bind("<B1-Motion>", self._drag_window, add="+")

        tb_r = ctk.CTkFrame(tb, fg_color="transparent")
        tb_r.pack(side="right", padx=18, fill="y")

        self._stop_btn = ctk.CTkButton(tb_r, text=tr("btn_stop"),
                                        width=72, height=38, corner_radius=8,
                                        fg_color="#3A3A3C", hover_color="#4A4A4E",
                                        text_color=T_PRI,
                                        font=ctk.CTkFont(size=12, weight="bold"),
                                        command=self._on_stop, state="disabled")
        self._stop_btn.pack(side="left", padx=(0, 8))

        start_text = f"{tr('btn_start')}  {_hotkey_label(self._hk['toggle'])}"
        self._start_btn = ctk.CTkButton(tb_r, text=start_text,
                                         width=140, height=38, corner_radius=8,
                                         fg_color=ACCENT, hover_color="#3a52d4",
                                         text_color="white",
                                         font=ctk.CTkFont(size=12, weight="bold"),
                                         command=self._on_toggle, state="disabled")
        self._start_btn.pack(side="left")

        # Linka pod toolbarem
        self._permission_btn = ctk.CTkButton(
            m, text=tr("permissions_checking"), height=36, corner_radius=8,
            fg_color=SIDEBAR_BG, hover_color=BORDER, text_color=T_SEC,
            anchor="w", font=ctk.CTkFont(size=12), command=self._open_permissions)
        self._permission_btn.grid(row=1, column=0, sticky="ew", padx=16, pady=(12, 0))

        # Obsah ZDROJ | OUTPUT — dvě zaoblené karty
        content = ctk.CTkFrame(m, corner_radius=0, fg_color="transparent")
        content.grid(row=2, column=0, sticky="nsew")
        content.grid_columnconfigure(0, weight=1, uniform="panes")
        content.grid_columnconfigure(1, weight=1, uniform="panes")
        content.grid_rowconfigure(0, weight=1)

        # ZDROJ
        src_panel = ctk.CTkFrame(content, corner_radius=12,
                                 fg_color=PANEL_BG,
                                 border_width=1, border_color=BORDER)
        src_panel.grid(row=0, column=0, sticky="nsew", padx=(16, 8), pady=14)
        src_panel.grid_rowconfigure(2, weight=1)
        src_panel.grid_columnconfigure(0, weight=1)

        src_hdr = ctk.CTkFrame(src_panel, fg_color="transparent")
        src_hdr.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 4))
        ctk.CTkLabel(src_hdr, text=tr("src_hdr"),
                     font=ctk.CTkFont(size=10, weight="bold"),
                     text_color=T_TER).pack(side="left")
        self._src_count = ctk.CTkLabel(src_hdr, text=tr("chars_zero"),
                                        font=ctk.CTkFont(size=10, family="Menlo"),
                                        text_color=T_TER)
        self._src_count.pack(side="right")

        actions = ctk.CTkFrame(src_panel, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", padx=16, pady=(2, 12))
        self._paste_btn = ctk.CTkButton(
            actions, text=tr("btn_paste"), width=110, height=28,
            fg_color=BORDER, hover_color=ACCENT_DIM, command=self._paste_text)
        self._paste_btn.pack(side="left")
        self._clear_btn = ctk.CTkButton(
            actions, text=tr("btn_clear"), width=82, height=28,
            fg_color="transparent", hover_color=BORDER, text_color=T_SEC,
            command=self._clear_text)
        self._clear_btn.pack(side="left", padx=6)

        self._src = ctk.CTkTextbox(src_panel, corner_radius=0,
                                    fg_color=PANEL_BG, border_width=0,
                                    font=ctk.CTkFont(size=15),
                                    text_color=T_PRI, wrap="word",
                                    scrollbar_button_color=BORDER,
                                    scrollbar_button_hover_color="#5A5A5E")
        self._src.grid(row=2, column=0, sticky="nsew", padx=(12, 4), pady=(0, 12))
        self._init_src_placeholder()
        self._src.bind("<<Modified>>", self._source_modified)
        self._src._textbox.edit_modified(False)

        # OUTPUT
        out_panel = ctk.CTkFrame(content, corner_radius=12,
                                 fg_color=PANEL_BG,
                                 border_width=1, border_color=BORDER)
        out_panel.grid(row=0, column=1, sticky="nsew", padx=(8, 16), pady=14)
        out_panel.grid_rowconfigure(1, weight=1)
        out_panel.grid_columnconfigure(0, weight=1)

        out_hdr = ctk.CTkFrame(out_panel, fg_color="transparent")
        out_hdr.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 4))
        ctk.CTkLabel(out_hdr, text=tr("out_hdr"),
                     font=ctk.CTkFont(size=10, weight="bold"),
                     text_color=T_TER).pack(side="left")
        self._char_lbl = ctk.CTkLabel(out_hdr, text="0 / 0",
                                       font=ctk.CTkFont(size=10, family="Menlo"),
                                       text_color=T_TER)
        self._char_lbl.pack(side="right")

        self._out = ctk.CTkTextbox(out_panel, corner_radius=0,
                                    fg_color=PANEL_BG, border_width=0,
                                    font=ctk.CTkFont(size=15),
                                    text_color=T_PRI, wrap="word",
                                    state="disabled",
                                    scrollbar_button_color=BORDER,
                                    scrollbar_button_hover_color="#5A5A5E")
        self._out.grid(row=1, column=0, sticky="nsew", padx=(12, 4), pady=(0, 12))
        self._init_out_placeholder()

        # Status bar
        ctk.CTkFrame(m, height=1, corner_radius=0, fg_color=BORDER).grid(
            row=3, column=0, sticky="ew")

        sbar = ctk.CTkFrame(m, height=34, corner_radius=0, fg_color=TOOLBAR_BG)
        sbar.grid(row=4, column=0, sticky="ew")
        sbar.grid_propagate(False)
        m.grid_rowconfigure(4, weight=0)

        si = ctk.CTkFrame(sbar, fg_color="transparent")
        si.pack(fill="both", expand=True, padx=18)

        self._prog = ctk.CTkProgressBar(si, width=110, height=4,
                                         corner_radius=2,
                                         fg_color=BORDER,
                                         progress_color=ACCENT)
        self._prog.pack(side="left", pady=15)
        self._prog.set(0)

        self._pct_lbl = ctk.CTkLabel(si, text="0%",
                                      font=ctk.CTkFont(size=10, family="Menlo"),
                                      text_color=T_SEC)
        self._pct_lbl.pack(side="left", padx=(8, 0))

        _pipe(si)

        self._eta_lbl = ctk.CTkLabel(si, text="ETA —",
                                      font=ctk.CTkFont(size=10, family="Menlo"),
                                      text_color=T_SEC)
        self._eta_lbl.pack(side="left")

        self._hint_lbl = ctk.CTkLabel(
            si,
            text=tr("hint_bar").format(
                toggle=_hotkey_label(self._hk["toggle"]),
                stop=_hotkey_label(self._hk["stop"])),
            font=ctk.CTkFont(size=10, family="Menlo"),
            text_color=T_TER)
        self._hint_lbl.pack(side="right")

    # ── Placeholders ─────────────────────────────────────────────────────────

    def _paste_text(self):
        if self.engine.busy:
            return
        try:
            text = self.clipboard_get()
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
        self._src_out(None)

    def _source_modified(self, _event=None):
        if not self._src._textbox.edit_modified():
            return
        self._src._textbox.edit_modified(False)
        if self._count_after is not None:
            self.after_cancel(self._count_after)
        self._count_after = self.after(150, self._update_src_count)

    def _init_src_placeholder(self):
        self._src.insert("0.0", tr("ph_src"))
        self._src.configure(text_color=T_TER)
        self._ph_src = True
        self._src.bind("<FocusIn>",  self._src_in)
        self._src.bind("<FocusOut>", self._src_out)

    def _src_in(self, _):
        if self._ph_src:
            self._src.delete("0.0", "end")
            self._src.configure(text_color=T_PRI)
            self._ph_src = False

    def _src_out(self, _):
        if not self._src.get("0.0", "end-1c").strip():
            self._src.delete("0.0", "end")
            self._src.insert("0.0", tr("ph_src"))
            self._src.configure(text_color=T_TER)
            self._ph_src = True
        self._update_src_count()

    def _init_out_placeholder(self):
        self._out.configure(state="normal")
        self._out.insert("0.0", tr("ph_out"))
        self._out.configure(state="disabled", text_color=T_TER)

    def _update_src_count(self):
        self._count_after = None
        if self._ph_src:
            self._src_count.configure(text=tr("chars_zero"))
            self._start_btn.configure(state="disabled")
            return
        text  = self._src.get("0.0", "end-1c")
        words = len(text.split())
        self._src_count.configure(
            text=tr("chars_fmt").format(c=len(text), w=words))
        self._start_btn.configure(state="normal" if text.strip() else "disabled")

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
        win = self._lic_win = ctk.CTkToplevel(self, fg_color=BG)
        win.title("Docs Writer — licence")
        win.geometry("440x280")
        win.attributes("-topmost", True)

        head = ("Zkušební doba vypršela" if st.status == "expired"
                else f"Zkušební doba — zbývá {st.days_left} dní")
        ctk.CTkLabel(win, text=head, font=ctk.CTkFont(size=17, weight="bold"),
                     text_color=T_PRI).pack(pady=(24, 4))
        if st.message:
            ctk.CTkLabel(win, text=st.message, text_color=T_SEC).pack()

        entry = ctk.CTkEntry(win, placeholder_text="Licenční klíč z Gumroadu",
                             width=360)
        entry.pack(pady=(18, 6))
        info = ctk.CTkLabel(win, text="", text_color=T_SEC)
        info.pack()

        def do_activate():
            key = entry.get().strip()
            if not key:
                return
            info.configure(text="Ověřuji…", text_color=T_SEC)

            def worker():
                ok, msg = licensing.activate(key)

                def done():
                    info.configure(text=msg,
                                   text_color=SUCCESS if ok else DANGER)
                    if ok:
                        win.after(1500, win.destroy)
                self._ui_queue.put(lambda: done() if win.winfo_exists() else None)
            threading.Thread(target=worker, daemon=True).start()

        ctk.CTkButton(win, text="Aktivovat", fg_color=ACCENT,
                      hover_color=ACCENT_DIM, width=360,
                      command=do_activate).pack(pady=(10, 6))
        ctk.CTkButton(win, text="Koupit licenci", fg_color="transparent",
                      border_width=1, border_color=BORDER, text_color=T_PRI,
                      width=360,
                      command=lambda: webbrowser.open(licensing.BUY_URL)
                      ).pack()

    def _on_start(self):
        if self._ph_src:
            return
        if not licensing.allow_typing():
            self._open_license_window()
            return
        text = self._src.get("0.0", "end-1c")
        if not text.strip():
            return
        if not _accessibility_ok(prompt=True):
            self._badge_set(tr("badge_perm"), WARN, "#2e230d")
            messagebox.showwarning(tr("warn_title"), tr("warn_body"),
                                   parent=self)
            return

        self._source_text = text
        self._ui_pos      = 0
        self._progress_cache = None
        self._last_ui_status = None

        self._src.configure(state="disabled")
        self._stop_btn.configure(state="normal")
        self._paste_btn.configure(state="disabled")
        self._clear_btn.configure(state="disabled")
        self._start_btn.configure(
            text=f"{tr('btn_pause')}  {_hotkey_label(self._hk['toggle'])}")

        # Vyčistit output
        self._out.configure(state="normal")
        self._out.delete("0.0", "end")
        self._out.configure(state="disabled", text_color=T_PRI)

        self._prog.set(0)
        self._prog.configure(progress_color=ACCENT)
        self._pct_lbl.configure(text="0%")

        self.engine.start(text)
        self._poll()

    def _on_pause(self):
        if not self.engine.busy:
            return
        paused = self.engine.toggle_pause()
        key = "btn_resume" if paused else "btn_pause"
        self._start_btn.configure(
            text=f"{tr(key)}  {_hotkey_label(self._hk['toggle'])}")

    def _on_stop(self):
        if self.engine.busy:
            self.engine.stop()

    def _on_close(self):
        self._closing = True
        self.engine.stop()
        if self._hotkeys is not None:
            self._hotkeys.stop()
        if self._capture_listener is not None:
            self._capture_listener.stop()
        for after_id in self.tk.call("after", "info"):
            # Příkazy patří i potomkům; smaže je jejich vlastní destroy().
            self.tk.call("after", "cancel", after_id)
        self.destroy()

    # ── Polling smyčka (jediné místo, které sahá na widgety) ─────────────────

    def _poll(self):
        e  = self.engine
        st = e.status

        if st == "countdown" and (st, e.countdown) != self._last_ui_status:
            self._cd_frame.pack(fill="x", padx=16, pady=10)
            self._cd_num.configure(text=str(e.countdown))
            self._badge_set(tr("badge_in").format(n=e.countdown),
                            WARN, "#3d2e0a")
        elif st == "typing" and st != self._last_ui_status:
            self._cd_frame.pack_forget()
            self._badge_set(tr("badge_typing"), ACCENT, ACCENT_DIM)
        elif st == "break":
            self._badge_set(tr("badge_break"), WARN, "#3d2e0a")
        elif st == "paused":
            self._badge_set(tr("badge_paused"), T_SEC, BORDER)
        self._last_ui_status = (st, e.countdown) if st == "countdown" else st

        # Dávkový zápis nově napsaných znaků do live outputu
        if e.pos > self._ui_pos:
            new = self._source_text[self._ui_pos:e.pos]
            self._ui_pos = e.pos
            self._out.configure(state="normal")
            self._out.insert("end", new)
            self._out.see("end")
            self._out.configure(state="disabled")

        pct = e.pos / e.total if e.total else 0
        progress = (e.pos, e.total, e.wpm)
        if progress != self._progress_cache:
            self._progress_cache = progress
            self._prog.set(pct)
            self._pct_lbl.configure(text=f"{int(pct * 100)}%")
            self._char_lbl.configure(text=f"{e.pos} / {e.total}")
            cps = e.wpm * 5 / 60
            eta = max(0, round((e.total - e.pos) / cps)) if cps else 0
            self._eta_lbl.configure(text=f"~ {_fmt_eta(eta)}")

        if e.busy:
            self.after(POLL_MS, self._poll)
        else:
            self._finish(st)

    def _finish(self, result: str):
        self._cd_frame.pack_forget()
        self._src.configure(state="normal")
        self._stop_btn.configure(state="disabled")
        self._paste_btn.configure(state="normal")
        self._clear_btn.configure(state="normal")
        self._start_btn.configure(
            text=f"{tr('btn_start')}  {_hotkey_label(self._hk['toggle'])}")
        if result == "completed":
            self._badge_set(tr("badge_done"), SUCCESS, "#0d2e17")
            self._prog.set(1)
            self._prog.configure(progress_color=SUCCESS)
            self._pct_lbl.configure(text="100%")
            self._eta_lbl.configure(text="ETA 0s")
        elif result == "error":
            self._badge_set(tr("badge_error"), DANGER, "#2e0d0d")
        else:
            self._badge_set(tr("badge_stopped"), DANGER, "#2e0d0d")
            self._prog.configure(progress_color=ACCENT)

    def _badge_set(self, text: str, fg: str, bg: str):
        key = (text, fg, bg)
        if key == self._badge_cache:
            return
        self._badge_cache = key
        self._badge.configure(text=f"  {text}  ", text_color=fg, fg_color=bg)

    # ── Tutoriál ─────────────────────────────────────────────────────────────

    def _open_tutorial(self):
        if self._tut_win is not None and self._tut_win.winfo_exists():
            self._tut_win.lift()
            return

        win = ctk.CTkToplevel(self)
        win.title(tr("tut_title"))
        win.geometry("560x640")
        win.configure(fg_color=BG)
        self._tut_win = win

        box = ctk.CTkScrollableFrame(win, fg_color=BG,
                                     scrollbar_button_color=BORDER,
                                     scrollbar_button_hover_color="#5A5A5E")
        box.pack(fill="both", expand=True, padx=10, pady=10)

        def h(text):
            ctk.CTkLabel(box, text=text,
                         font=ctk.CTkFont(size=15, weight="bold"),
                         text_color=T_PRI).pack(anchor="w", padx=12, pady=(18, 4))

        def p(text):
            ctk.CTkLabel(box, text=text,
                         font=ctk.CTkFont(size=13),
                         text_color=T_SEC, wraplength=480,
                         justify="left").pack(anchor="w", padx=12, pady=(0, 4))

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
            newer  = _ver_tuple(latest) > _ver_tuple(APP_VERSION)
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
                                    fg_color=ACCENT, hover_color="#3a52d4",
                                    text_color="white")
            self._upd_lbl.configure(text=tr("upd_new"),
                                    text_color=SUCCESS)
        else:
            self._upd_lbl.configure(text=tr("upd_latest").format(v=APP_VERSION),
                                    text_color=SUCCESS)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _ver_tuple(v: str) -> tuple:
    parts = []
    for p in v.split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) if parts else (0,)


def _fmt_eta(sec: int) -> str:
    if sec >= 60:
        return f"{sec // 60}m {sec % 60:02d}s"
    return f"{sec}s"


def _doc_icon(parent, bg: str) -> tk.Canvas:
    s, r = 32, 6
    c = tk.Canvas(parent, width=s, height=s, bg=bg, highlightthickness=0)
    # rounded blue background
    for args in [
        (0,   0,   2*r, 2*r,  90,  90),
        (s-2*r, 0, s, 2*r,    0,  90),
        (0,   s-2*r, 2*r, s, 180,  90),
        (s-2*r, s-2*r, s, s, 270,  90),
    ]:
        c.create_arc(*args[:4], start=args[4], extent=args[5],
                     fill=ACCENT, outline=ACCENT)
    c.create_rectangle(r, 0, s-r, s, fill=ACCENT, outline=ACCENT)
    c.create_rectangle(0, r, s, s-r, fill=ACCENT, outline=ACCENT)
    # document lines
    lh, lx1, lx2 = 2, 6, 26
    for y in (9, 14, 19):
        c.create_rectangle(lx1, y, lx2, y + lh, fill="white", outline="")
    # last line cut off  →  looks like mid-sentence
    c.create_rectangle(lx1, 24, lx1 + 11, 24 + lh, fill="white", outline="")
    return c


def _div(parent):
    ctk.CTkFrame(parent, height=1, corner_radius=0,
                 fg_color=BORDER).pack(fill="x")

def _div_in(parent):
    ctk.CTkFrame(parent, height=1, corner_radius=0,
                 fg_color=BORDER).pack(fill="x", padx=8, pady=(8, 0))

def _lbl(parent, text, padx=16):
    ctk.CTkLabel(parent, text=text,
                 font=ctk.CTkFont(size=9, weight="bold"),
                 text_color=T_TER).pack(anchor="w", padx=padx, pady=(12, 0))

def _pipe(parent):
    ctk.CTkLabel(parent, text="|", text_color=T_TER,
                 font=ctk.CTkFont(size=10, family="Menlo")).pack(side="left", padx=10)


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
