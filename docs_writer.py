# =============================================================================
# DOCS WRITER — minimalistický editor, který text napíše za tebe
# =============================================================================

import contextlib
import ctypes
import gc
import json
import logging
import math
import os
import queue
import re
import subprocess
import threading
import time
import random
import unicodedata
import urllib.request
import webbrowser

import objc
import tkinter as tk
import customtkinter as ctk
from packaging.version import parse as _parse_version
import ApplicationServices
import Quartz

import licensing   # paywall — zatím vypnutý, viz PAYMENTS.md

APP_VERSION = "3.3.1"
BUNDLE_ID   = "net.svasek.docswriter"
GITHUB_REPO = "Lukynss/docs-writer-app"
RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases"
UPDATE_API   = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
UPDATE_EVERY = 24 * 3600     # tichá kontrola aktualizací nejvýš jednou denně (s)
DONATE_URL   = ""            # stránka pro dobrovolný příspěvek; prázdné = nikde se nenabízí
DONATE_AFTER = (5, 30)       # po kolikátém dopsaném textu se na něj zeptat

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

GUIDE_DONE = "#2F8F5B"       # hotový krok na bílém listu

PAGE_FONT_SIZE = 16
PAGE_MEASURE   = 74          # cílová délka řádku na listu (znaků)
PAGE_TOP       = 24          # odsazení textu od horního okraje listu
SIDE_PAD       = 14          # vnitřní okraj skupin v bočním panelu
SETTINGS_WIDTH = 468         # šířka okna Nastavení

# ── Uživatelské nastavení (jazyk + zkratky, vedle license.json) ───────────────
CONFIG_DIR  = os.path.expanduser("~/Library/Application Support/Docs Writer")
CONFIG_PATH = os.path.join(CONFIG_DIR, "settings.json")

DEFAULT_HOTKEY_TOGGLE = "<ctrl>+<shift>+v"
DEFAULT_HOTKEY_STOP   = "<esc>"

# Parametry stylu psaní: atribut enginu → (nejméně, nejvíce, výchozí)
STYLE_LIMITS = {
    "wpm":             (5,   480,  180),
    "jitter":          (0.0, 0.90, 0.45),
    "sentence_pause":  (0.0, 2.0,  0.6),
    "thinking_chance": (0.0, 0.20, 0.06),
    "typo_chance":     (0.0, 0.08, 0.02),
    "rev_interval":    (15,  180,  45),
}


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
        logging.exception("Settings could not be saved")


def _number(value, lo, hi, default):
    """Číslo z nastavení v povolených mezích; poškozená hodnota (text, NaN,
    true…) nesmí shodit start aplikace."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    if not math.isfinite(value):
        return default
    return max(lo, min(hi, value))


# ── Lokalizace ────────────────────────────────────────────────────────────────
# tr(key) vrací text v aktuálním jazyce; chybějící klíč spadne na češtinu.

LANGUAGES = {"cs": "Čeština", "en": "English", "de": "Deutsch"}

STRINGS = {
    "cs": {
        # Boční panel
        "sec_speed":     "Rychlost",
        "sl_wpm":        "Slov za minutu",
        "sec_style":     "Styl psaní",
        "sl_jitter":     "Rozptyl úderů",
        "sl_sentence":   "Pauza po větě",
        "sl_thinking":   "Zamyšlení",
        "sl_typos":      "Překlepy",
        "off":           "vypnuto",
        "style_reset":   "Obnovit výchozí",
        "sec_history":   "Přestávky",
        "rev_breaks":    "Delší přestávky",
        "rev_hint":      "Pauzy 3–7 s mezi slovy. Dokument se mezitím uloží a historie verzí se rozdělí na menší kroky.",
        "sl_rev_every":  "Zhruba každých",
        "btn_settings":  "Nastavení",
        "btn_tutorial":  "Jak to funguje",
        "permissions_checking": "Ověřuji oprávnění…",
        "acc_on":        "Zpřístupnění povoleno",
        "acc_off":       "Chybí Zpřístupnění",
        # Hlavní plocha
        "new_session":   "Nový dokument",
        "btn_paste":     "Vložit text",
        "btn_clear":     "Vymazat",
        "btn_start":     "Start",
        "btn_pause":     "Pauza",
        "btn_resume":    "Pokračovat",
        "btn_stop":      "Stop",
        "btn_restart":   "Od začátku",
        "badge_ready":   "Připraveno",
        "badge_in":      "Začínám za {n} s",
        "badge_waiting": "Čekám na dokument",
        "badge_waiting_app": "Čekám na {app}",
        "badge_typing":  "Píšu",
        "badge_typing_app": "Píšu · {app}",
        "badge_break":   "Přestávka",
        "badge_paused":  "Pozastaveno",
        "badge_done":    "Dopsáno",
        "badge_stopped": "Zastaveno",
        "badge_error":   "Chyba při psaní",
        "badge_perm":    "Chybí oprávnění",
        "cd_switch":     "Klikni do dokumentu, kam mám psát",
        "cd_waiting":    "Čekám, až klikneš do dokumentu",
        "ph_src":        "Sem vlož text… a já ho napíšu za tebe.",
        "chars_zero":    "0 znaků",
        "chars_fmt":     "{c} znaků · {w} slov",
        "eta_est":       "Zabere asi {t}",
        "eta_left":      "zbývá {t}",
        "eta_done":      "hotovo",
        "hint_bar":      "{toggle} start/pauza   ·   {stop} stop",
        "toast_clip":    "Ve schránce není žádný text",
        "toast_cleared": "Vymazáno · ⌘Z vrátí text zpět",
        "toast_no_text": "Na listu není žádný text",
        # Oprávnění a první spuštění
        "perm_allow":    "Povolit",
        "perm_note":     "Než začnu psát, povol mi v macOS Zpřístupnění.",
        "perm_lost":     "macOS po aktualizaci oprávnění zrušil. Klikni na Povolit a zapni Docs Writer v seznamu znovu.",
        "guide_perm":    "Povol Zpřístupnění",
        "guide_perm_sub": "macOS ho vyžaduje, aby aplikace směla psát do jiných oken.",
        "guide_perm_done": "Zpřístupnění povoleno",
        "guide_text":    "Vlož nebo napiš text",
        "guide_text_sub": "Klikni kamkoliv na list, nebo použij Vložit text.",
        "guide_start":   "Dej Start a klikni do dokumentu",
        "guide_start_sub": "Po odpočtu {n} s začnu psát tam, kde bliká kurzor.",
        # Plovoucí panel
        "panel_countdown": "Klikni do dokumentu",
        "panel_countdown_sub": "Začnu psát tam, kde bliká kurzor",
        "panel_waiting_sub": "Vrať se a budu pokračovat",
        "panel_break_sub": "Za chvíli pokračuji",
        "panel_no_text_sub": "Vlož text do Docs Writeru a zkus to znovu",
        "panel_perm_sub": "Povol Docs Writer v nastavení macOS",
        "tip_pause":     "Pauza / pokračovat",
        "tip_stop":      "Zastavit",
        # Nastavení
        "sec_hotkeys":   "Klávesové zkratky",
        "hk_toggle":     "Start / pauza",
        "hk_stop":       "Stop",
        "hk_press":      "Stiskni zkratku…",
        "hk_hint":       "Fungují i v jiných aplikacích. Stop jen během psaní.",
        "hk_invalid":    "Zkratka potřebuje ⌘, ⌃ nebo ⌥ (nebo klávesu F1–F20).",
        "hk_reserved":   "Tuhle zkratku používá macOS a jiné aplikace.",
        "hk_same":       "Tuhle zkratku už má druhá akce.",
        "hk_taken":      "{hk} drží systém nebo jiná aplikace. Vyber jinou.",
        "sec_typing":    "Psaní",
        "opt_panel":     "Panel s průběhem nad dokumentem",
        "opt_panel_sub": "Odpočet, průběh a pauza, i když je okno schované.",
        "opt_softnl":    "Nové řádky psát jako ⇧↩",
        "opt_softnl_sub": "Pro chaty, kde Enter odesílá zprávu.",
        "lang_label":    "Jazyk",
        "sec_updates":   "Aktualizace",
        "opt_updates":   "Kontrolovat automaticky",
        "opt_updates_sub": "Jednou denně se zeptá GitHubu na nejnovější verzi. Text ani nastavení neodesílá.",
        "btn_updates":   "Zkontrolovat aktualizace",
        "btn_check":     "Zkontrolovat",
        "upd_checking":  "Kontroluji…",
        "upd_fail":      "Kontrola selhala. Zkus to později.",
        "upd_download":  "Stáhnout v{v}",
        "upd_new":       "Je k dispozici nová verze v{v}",
        "upd_latest":    "Máš nejnovější verzi (v{v})",
        "sec_support":  "Podpora",
        "opt_donate":   "Dobrovolný příspěvek",
        "opt_donate_sub":"Aplikace je zdarma a nic nezamyká. Jestli ti šetří čas, můžeš podpořit její vývoj.",
        "btn_donate":   "Přispět",
        "btn_no_thanks":"Ne, díky",
        "donate_ask":   "Docs Writer je zdarma. Jestli ti šetří čas, můžeš podpořit jeho vývoj.",
        "menu_donate":  "Přispět na vývoj…",
        # Nabídky
        "menu_about":    "O aplikaci Docs Writer",
        "menu_settings": "Nastavení…",
        "menu_hide":     "Skrýt Docs Writer",
        "menu_hide_others": "Skrýt ostatní",
        "menu_show_all": "Zobrazit vše",
        "menu_services": "Služby",
        "menu_quit":     "Ukončit Docs Writer",
        "menu_file":     "Soubor",
        "menu_new":      "Nový dokument",
        "menu_close":    "Zavřít okno",
        "menu_edit":     "Úpravy",
        "menu_undo":     "Zpět",
        "menu_redo":     "Znovu",
        "menu_cut":      "Vyjmout",
        "menu_copy":     "Kopírovat",
        "menu_paste":    "Vložit",
        "menu_select_all": "Vybrat vše",
        "menu_run":      "Psaní",
        "menu_run_toggle": "Start / pauza",
        "menu_window":   "Okno",
        "menu_help":     "Nápověda",
        # Návod
        "tut_title":     "Jak to funguje",
        "tut_h_use":     "V kostce",
        "tut_p_use":     "1.  Vlož text na list.\n"
                         "2.  Dej Start, nebo kdekoliv stiskni {toggle}.\n"
                         "3.  Během odpočtu klikni do dokumentu, kam mám psát.\n"
                         "4.  Píšu tam, kde bliká kurzor. {toggle} mě pozastaví, "
                         "{stop} zastaví.",
        "tut_h_focus":   "Když se přepneš jinam",
        "tut_p_focus":   "Píšu jen do aplikace, ve které jsem začal. Přepneš-li "
                         "se jinam, počkám a po návratu do dokumentu navážu. "
                         "Klávesy se tak nedostanou do cizí aplikace.\n\n"
                         "Hlídám celou aplikaci, ne jednotlivé karty a okna. "
                         "Uvnitř stejné aplikace proto kurzor nepřesouvej, "
                         "dokud nedopíšu nebo mě nepozastavíš.",
        "tut_h_stop":    "Zastavení a pokračování",
        "tut_p_stop":    "Po zastavení zůstane nenapsaný zbytek šedý. "
                         "Pokračovat naváže přesně na posledním znaku, "
                         "Od začátku napíše celý text znovu. Úprava textu "
                         "místo zastavení zruší.",
        "tut_h_style":   "Styl psaní",
        "tut_p_style":   "•  Slov za minutu – tempo bez pauz. Běžný písař "
                         "zvládne 40–80.\n"
                         "•  Rozptyl úderů – jak nepravidelné je tempo.\n"
                         "•  Pauza po větě – zastavení po tečce, čárce "
                         "a odstavci.\n"
                         "•  Zamyšlení – šance, že se před slovem na chvíli "
                         "zastavím.\n"
                         "•  Překlepy – šance na vedlejší klávesu, kterou hned "
                         "opravím.\n"
                         "•  Přestávky – delší pauzy, během kterých se dokument "
                         "uloží a historie verzí se rozdělí na menší kroky.\n\n"
                         "Všechno jde měnit i během psaní.",
        "tut_h_perm":    "Oprávnění",
        "tut_p_perm":    "Potřebuji jediné: Zpřístupnění (Nastavení systému → "
                         "Soukromí a zabezpečení → Zpřístupnění). Bez něj macOS "
                         "klávesy do jiných aplikací nepustí.\n\n"
                         "Po aktualizaci ho může být potřeba povolit znovu. "
                         "Když je Docs Writer v seznamu zapnutý, a přesto "
                         "nepíše, odeber ho tlačítkem − a přidej znovu.",
        "tut_h_tips":    "Dobré vědět",
        "tut_p_tips":    "•  V chatech Enter odesílá zprávu. V Nastavení zapni "
                         "nové řádky jako ⇧↩.\n"
                         "•  Automatické opravy a doplňování závorek dělá "
                         "cílová aplikace. Když vadí, vypni je v ní.\n"
                         "•  Text zůstává jen v tomto Macu a po zavření "
                         "aplikace se neukládá.",
        # Licence
        "lic_title":     "Docs Writer – licence",
        "lic_expired":   "Zkušební doba vypršela",
        "lic_trial_days":"Zkušební doba – zbývá {d} dní",
        "lic_key_ph":    "Licenční klíč z Gumroadu",
        "lic_checking":  "Ověřuji…",
        "lic_btn_activate": "Aktivovat",
        "lic_btn_buy":   "Koupit licenci",
        "lic_msg_invalid": "Neplatný licenční klíč.",
        "lic_msg_refunded": "Licence byla vrácena nebo stornována.",
        "lic_msg_offline": "Licenci se dlouho nepodařilo ověřit online.",
        "lic_msg_trial_over": "Kup licenci, nebo zadej klíč.",
        "lic_msg_activated": "Licence aktivována, díky za podporu!",
        "lic_msg_network": "Ověření se nepodařilo. Zkontroluj připojení k internetu.",
    },
    "en": {
        "sec_speed":     "Speed",
        "sl_wpm":        "Words per minute",
        "sec_style":     "Typing style",
        "sl_jitter":     "Keystroke variance",
        "sl_sentence":   "Sentence pause",
        "sl_thinking":   "Thinking pauses",
        "sl_typos":      "Typos",
        "off":           "off",
        "style_reset":   "Restore defaults",
        "sec_history":   "Breaks",
        "rev_breaks":    "Longer breaks",
        "rev_hint":      "Pauses of 3–7 s between words. The document saves meanwhile and its version history splits into smaller steps.",
        "sl_rev_every":  "Roughly every",
        "btn_settings":  "Settings",
        "btn_tutorial":  "How it works",
        "permissions_checking": "Checking permissions…",
        "acc_on":        "Accessibility allowed",
        "acc_off":       "Accessibility missing",
        "new_session":   "New document",
        "btn_paste":     "Paste text",
        "btn_clear":     "Clear",
        "btn_start":     "Start",
        "btn_pause":     "Pause",
        "btn_resume":    "Continue",
        "btn_stop":      "Stop",
        "btn_restart":   "Start over",
        "badge_ready":   "Ready",
        "badge_in":      "Starting in {n} s",
        "badge_waiting": "Waiting for a document",
        "badge_waiting_app": "Waiting for {app}",
        "badge_typing":  "Writing",
        "badge_typing_app": "Writing · {app}",
        "badge_break":   "Taking a break",
        "badge_paused":  "Paused",
        "badge_done":    "Finished",
        "badge_stopped": "Stopped",
        "badge_error":   "Typing error",
        "badge_perm":    "Permission missing",
        "cd_switch":     "Click into the document I should write in",
        "cd_waiting":    "Waiting for you to click into a document",
        "ph_src":        "Paste your text here… and I'll write it for you.",
        "chars_zero":    "0 characters",
        "chars_fmt":     "{c} characters · {w} words",
        "eta_est":       "Takes about {t}",
        "eta_left":      "{t} left",
        "eta_done":      "done",
        "hint_bar":      "{toggle} start/pause   ·   {stop} stop",
        "toast_clip":    "There is no text on the clipboard",
        "toast_cleared": "Cleared · ⌘Z brings the text back",
        "toast_no_text": "There is no text on the page",
        "perm_allow":    "Allow",
        "perm_note":     "Before I can type, allow Accessibility in macOS.",
        "perm_lost":     "macOS revoked the permission after the update. Click Allow and switch Docs Writer on in the list again.",
        "guide_perm":    "Allow Accessibility",
        "guide_perm_sub": "macOS requires it before an app may type into other windows.",
        "guide_perm_done": "Accessibility allowed",
        "guide_text":    "Paste or write your text",
        "guide_text_sub": "Click anywhere on the page, or use Paste text.",
        "guide_start":   "Press Start and click into your document",
        "guide_start_sub": "After a {n}-second countdown I write where the cursor blinks.",
        "panel_countdown": "Click into your document",
        "panel_countdown_sub": "I'll write where the cursor blinks",
        "panel_waiting_sub": "Come back and I'll continue",
        "panel_break_sub": "Continuing in a moment",
        "panel_no_text_sub": "Paste a text into Docs Writer and try again",
        "panel_perm_sub": "Allow Docs Writer in macOS settings",
        "tip_pause":     "Pause / continue",
        "tip_stop":      "Stop",
        "sec_hotkeys":   "Keyboard shortcuts",
        "hk_toggle":     "Start / pause",
        "hk_stop":       "Stop",
        "hk_press":      "Press a shortcut…",
        "hk_hint":       "They work in other apps too. Stop only while writing.",
        "hk_invalid":    "A shortcut needs ⌘, ⌃ or ⌥ (or a key F1–F20).",
        "hk_reserved":   "macOS and other apps use this shortcut.",
        "hk_same":       "The other action already uses this shortcut.",
        "hk_taken":      "{hk} is held by the system or another app. Choose another one.",
        "sec_typing":    "Typing",
        "opt_panel":     "Progress panel above the document",
        "opt_panel_sub": "Countdown, progress and pause, even with the window hidden.",
        "opt_softnl":    "Type new lines as ⇧↩",
        "opt_softnl_sub": "For chats where Enter sends the message.",
        "lang_label":    "Language",
        "sec_updates":   "Updates",
        "opt_updates":   "Check automatically",
        "opt_updates_sub": "Asks GitHub for the latest version once a day. Never sends your text or settings.",
        "btn_updates":   "Check for updates",
        "btn_check":     "Check now",
        "upd_checking":  "Checking…",
        "upd_fail":      "Check failed. Please try again later.",
        "upd_download":  "Download v{v}",
        "upd_new":       "Version {v} is available",
        "upd_latest":    "You're up to date (v{v})",
        "sec_support":  "Support",
        "opt_donate":   "Voluntary contribution",
        "opt_donate_sub":"The app is free and nothing is locked. If it saves you time, you can support its development.",
        "btn_donate":   "Contribute",
        "btn_no_thanks":"No thanks",
        "donate_ask":   "Docs Writer is free. If it saves you time, you can support its development.",
        "menu_donate":  "Contribute to Development…",
        "menu_about":    "About Docs Writer",
        "menu_settings": "Settings…",
        "menu_hide":     "Hide Docs Writer",
        "menu_hide_others": "Hide Others",
        "menu_show_all": "Show All",
        "menu_services": "Services",
        "menu_quit":     "Quit Docs Writer",
        "menu_file":     "File",
        "menu_new":      "New Document",
        "menu_close":    "Close Window",
        "menu_edit":     "Edit",
        "menu_undo":     "Undo",
        "menu_redo":     "Redo",
        "menu_cut":      "Cut",
        "menu_copy":     "Copy",
        "menu_paste":    "Paste",
        "menu_select_all": "Select All",
        "menu_run":      "Writing",
        "menu_run_toggle": "Start / Pause",
        "menu_window":   "Window",
        "menu_help":     "Help",
        "tut_title":     "How it works",
        "tut_h_use":     "In short",
        "tut_p_use":     "1.  Paste your text onto the page.\n"
                         "2.  Press Start, or {toggle} from anywhere.\n"
                         "3.  During the countdown click into the document I "
                         "should write in.\n"
                         "4.  I write where the cursor blinks. {toggle} pauses "
                         "me, {stop} stops me.",
        "tut_h_focus":   "When you switch away",
        "tut_p_focus":   "I only type into the app I started in. Switch "
                         "elsewhere and I wait, then pick up once you return "
                         "to the document. Keystrokes don't end up in another "
                         "app.\n\n"
                         "I watch the whole app, not its individual tabs and "
                         "windows. So don't move the cursor within the same "
                         "app until I finish or you pause me.",
        "tut_h_stop":    "Stopping and continuing",
        "tut_p_stop":    "After a stop the unwritten rest stays grey. Continue "
                         "picks up at the exact character, Start over writes "
                         "the whole text again. Editing the text forgets the "
                         "stopping point.",
        "tut_h_style":   "Typing style",
        "tut_p_style":   "•  Words per minute – tempo without pauses. An "
                         "average typist manages 40–80.\n"
                         "•  Keystroke variance – how uneven the tempo is.\n"
                         "•  Sentence pause – the stop after a period, comma "
                         "and paragraph.\n"
                         "•  Thinking pauses – chance of a short stop before "
                         "a word.\n"
                         "•  Typos – chance of hitting a neighbouring key and "
                         "fixing it right away.\n"
                         "•  Breaks – longer pauses during which the document "
                         "saves and its version history splits into smaller "
                         "steps.\n\n"
                         "Everything can be changed while I write.",
        "tut_h_perm":    "Permission",
        "tut_p_perm":    "I need just one: Accessibility (System Settings → "
                         "Privacy & Security → Accessibility). Without it macOS "
                         "won't pass keystrokes to other apps.\n\n"
                         "After an update you may need to allow it again. If "
                         "Docs Writer is switched on in the list and still "
                         "doesn't type, remove it with − and add it again.",
        "tut_h_tips":    "Good to know",
        "tut_p_tips":    "•  In chats Enter sends the message. Turn on new "
                         "lines as ⇧↩ in Settings.\n"
                         "•  Autocorrect and automatic brackets come from the "
                         "target app. Turn them off there if they interfere.\n"
                         "•  Your text stays on this Mac and isn't saved after "
                         "you quit the app.",
        "lic_title":     "Docs Writer – License",
        "lic_expired":   "Trial period has expired",
        "lic_trial_days":"Trial – {d} days remaining",
        "lic_key_ph":    "License key from Gumroad",
        "lic_checking":  "Verifying…",
        "lic_btn_activate": "Activate",
        "lic_btn_buy":   "Buy license",
        "lic_msg_invalid": "Invalid license key.",
        "lic_msg_refunded": "This license was refunded or cancelled.",
        "lic_msg_offline": "The license couldn't be verified online for a long time.",
        "lic_msg_trial_over": "Buy a license or enter your key.",
        "lic_msg_activated": "License activated, thank you for your support!",
        "lic_msg_network": "Verification failed. Check your internet connection.",
    },
    "de": {
        "sec_speed":     "Tempo",
        "sl_wpm":        "Wörter pro Minute",
        "sec_style":     "Schreibstil",
        "sl_jitter":     "Anschlag-Streuung",
        "sl_sentence":   "Satzpause",
        "sl_thinking":   "Nachdenken",
        "sl_typos":      "Tippfehler",
        "off":           "aus",
        "style_reset":   "Standard wiederherstellen",
        "sec_history":   "Pausen",
        "rev_breaks":    "Längere Pausen",
        "rev_hint":      "Pausen von 3–7 s zwischen Wörtern. Das Dokument wird dabei gespeichert, der Versionsverlauf teilt sich in kleinere Schritte.",
        "sl_rev_every":  "Etwa alle",
        "btn_settings":  "Einstellungen",
        "btn_tutorial":  "So funktioniert's",
        "permissions_checking": "Berechtigungen werden geprüft…",
        "acc_on":        "Bedienungshilfen erlaubt",
        "acc_off":       "Bedienungshilfen fehlen",
        "new_session":   "Neues Dokument",
        "btn_paste":     "Text einfügen",
        "btn_clear":     "Leeren",
        "btn_start":     "Start",
        "btn_pause":     "Pause",
        "btn_resume":    "Fortsetzen",
        "btn_stop":      "Stopp",
        "btn_restart":   "Von vorn",
        "badge_ready":   "Bereit",
        "badge_in":      "Start in {n} s",
        "badge_waiting": "Warte auf ein Dokument",
        "badge_waiting_app": "Warte auf {app}",
        "badge_typing":  "Schreibe",
        "badge_typing_app": "Schreibe · {app}",
        "badge_break":   "Kurze Pause",
        "badge_paused":  "Pausiert",
        "badge_done":    "Fertig",
        "badge_stopped": "Gestoppt",
        "badge_error":   "Fehler beim Schreiben",
        "badge_perm":    "Berechtigung fehlt",
        "cd_switch":     "Klicke in das Dokument, in das ich schreiben soll",
        "cd_waiting":    "Ich warte, bis du in ein Dokument klickst",
        "ph_src":        "Füge deinen Text hier ein… und ich schreibe ihn für dich.",
        "chars_zero":    "0 Zeichen",
        "chars_fmt":     "{c} Zeichen · {w} Wörter",
        "eta_est":       "Dauert etwa {t}",
        "eta_left":      "noch {t}",
        "eta_done":      "fertig",
        "hint_bar":      "{toggle} Start/Pause   ·   {stop} Stopp",
        "toast_clip":    "In der Zwischenablage ist kein Text",
        "toast_cleared": "Geleert · ⌘Z holt den Text zurück",
        "toast_no_text": "Auf dem Blatt ist kein Text",
        "perm_allow":    "Erlauben",
        "perm_note":     "Bevor ich schreiben kann, erlaube in macOS die Bedienungshilfen.",
        "perm_lost":     "macOS hat die Berechtigung nach dem Update entzogen. Klicke auf Erlauben und schalte Docs Writer in der Liste wieder ein.",
        "guide_perm":    "Bedienungshilfen erlauben",
        "guide_perm_sub": "macOS verlangt das, bevor eine App in andere Fenster schreiben darf.",
        "guide_perm_done": "Bedienungshilfen erlaubt",
        "guide_text":    "Text einfügen oder schreiben",
        "guide_text_sub": "Klicke irgendwo auf das Blatt oder nutze Text einfügen.",
        "guide_start":   "Start drücken und ins Dokument klicken",
        "guide_start_sub": "Nach {n} s Countdown schreibe ich dort, wo der Cursor blinkt.",
        "panel_countdown": "Klicke in dein Dokument",
        "panel_countdown_sub": "Ich schreibe, wo der Cursor blinkt",
        "panel_waiting_sub": "Komm zurück, dann geht es weiter",
        "panel_break_sub": "Gleich geht es weiter",
        "panel_no_text_sub": "Füge einen Text in Docs Writer ein",
        "panel_perm_sub": "Erlaube Docs Writer in den macOS-Einstellungen",
        "tip_pause":     "Pause / fortsetzen",
        "tip_stop":      "Stoppen",
        "sec_hotkeys":   "Tastenkürzel",
        "hk_toggle":     "Start / Pause",
        "hk_stop":       "Stopp",
        "hk_press":      "Kürzel drücken…",
        "hk_hint":       "Gelten auch in anderen Apps. Stopp nur beim Schreiben.",
        "hk_invalid":    "Ein Kürzel braucht ⌘, ⌃ oder ⌥ (oder eine Taste F1–F20).",
        "hk_reserved":   "Dieses Kürzel nutzen macOS und andere Apps.",
        "hk_same":       "Dieses Kürzel hat schon die andere Aktion.",
        "hk_taken":      "{hk} ist vom System oder einer anderen App belegt. Wähle ein anderes.",
        "sec_typing":    "Schreiben",
        "opt_panel":     "Fortschritt über dem Dokument",
        "opt_panel_sub": "Countdown, Fortschritt und Pause, auch bei verdecktem Fenster.",
        "opt_softnl":    "Neue Zeilen als ⇧↩ schreiben",
        "opt_softnl_sub": "Für Chats, in denen Enter die Nachricht sendet.",
        "lang_label":    "Sprache",
        "sec_updates":   "Updates",
        "opt_updates":   "Automatisch suchen",
        "opt_updates_sub": "Fragt GitHub einmal täglich nach der neuesten Version. Text und Einstellungen werden nie gesendet.",
        "btn_updates":   "Nach Updates suchen",
        "btn_check":     "Jetzt suchen",
        "upd_checking":  "Prüfe…",
        "upd_fail":      "Prüfung fehlgeschlagen. Später erneut versuchen.",
        "upd_download":  "v{v} herunterladen",
        "upd_new":       "Version {v} ist verfügbar",
        "upd_latest":    "Du hast die neueste Version (v{v})",
        "sec_support":  "Unterstützung",
        "opt_donate":   "Freiwilliger Beitrag",
        "opt_donate_sub":"Die App ist kostenlos und nichts ist gesperrt. Wenn sie dir Zeit spart, kannst du die Entwicklung unterstützen.",
        "btn_donate":   "Beitragen",
        "btn_no_thanks":"Nein, danke",
        "donate_ask":   "Docs Writer ist kostenlos. Wenn es dir Zeit spart, kannst du die Entwicklung unterstützen.",
        "menu_donate":  "Zur Entwicklung beitragen…",
        "menu_about":    "Über Docs Writer",
        "menu_settings": "Einstellungen…",
        "menu_hide":     "Docs Writer ausblenden",
        "menu_hide_others": "Andere ausblenden",
        "menu_show_all": "Alle einblenden",
        "menu_services": "Dienste",
        "menu_quit":     "Docs Writer beenden",
        "menu_file":     "Ablage",
        "menu_new":      "Neues Dokument",
        "menu_close":    "Fenster schließen",
        "menu_edit":     "Bearbeiten",
        "menu_undo":     "Widerrufen",
        "menu_redo":     "Wiederholen",
        "menu_cut":      "Ausschneiden",
        "menu_copy":     "Kopieren",
        "menu_paste":    "Einsetzen",
        "menu_select_all": "Alles auswählen",
        "menu_run":      "Schreiben",
        "menu_run_toggle": "Start / Pause",
        "menu_window":   "Fenster",
        "menu_help":     "Hilfe",
        "tut_title":     "So funktioniert's",
        "tut_h_use":     "Kurz gesagt",
        "tut_p_use":     "1.  Füge deinen Text auf dem Blatt ein.\n"
                         "2.  Drücke Start oder überall {toggle}.\n"
                         "3.  Klicke während des Countdowns in das Dokument, "
                         "in das ich schreiben soll.\n"
                         "4.  Ich schreibe, wo der Cursor blinkt. {toggle} "
                         "pausiert mich, {stop} stoppt mich.",
        "tut_h_focus":   "Wenn du woanders hinwechselst",
        "tut_p_focus":   "Ich schreibe nur in die App, in der ich begonnen "
                         "habe. Wechselst du weg, warte ich und mache weiter, "
                         "sobald du zurück im Dokument bist. So landen keine "
                         "Tasten in einer fremden App.\n\n"
                         "Ich achte auf die ganze App, nicht auf einzelne Tabs "
                         "und Fenster. Bewege den Cursor in derselben App also "
                         "nicht, bis ich fertig bin oder du mich pausierst.",
        "tut_h_stop":    "Stoppen und fortsetzen",
        "tut_p_stop":    "Nach dem Stopp bleibt der ungeschriebene Rest grau. "
                         "Fortsetzen macht genau beim letzten Zeichen weiter, "
                         "Von vorn schreibt den ganzen Text neu. Änderst du den "
                         "Text, wird die Stelle vergessen.",
        "tut_h_style":   "Schreibstil",
        "tut_p_style":   "•  Wörter pro Minute – Tempo ohne Pausen. Üblich sind "
                         "beim Tippen 40–80.\n"
                         "•  Anschlag-Streuung – wie ungleichmäßig das Tempo "
                         "ist.\n"
                         "•  Satzpause – Halt nach Punkt, Komma und Absatz.\n"
                         "•  Nachdenken – Chance auf einen kurzen Halt vor "
                         "einem Wort.\n"
                         "•  Tippfehler – Chance auf eine Nachbartaste, die ich "
                         "gleich korrigiere.\n"
                         "•  Pausen – längere Unterbrechungen, in denen das "
                         "Dokument gespeichert wird und sich der "
                         "Versionsverlauf in kleinere Schritte teilt.\n\n"
                         "Alles lässt sich auch während des Schreibens ändern.",
        "tut_h_perm":    "Berechtigung",
        "tut_p_perm":    "Ich brauche nur eine: Bedienungshilfen "
                         "(Systemeinstellungen → Datenschutz & Sicherheit → "
                         "Bedienungshilfen). Ohne sie lässt macOS keine Tasten "
                         "an andere Apps durch.\n\n"
                         "Nach einem Update musst du sie eventuell erneut "
                         "erlauben. Ist Docs Writer in der Liste aktiv und "
                         "schreibt trotzdem nicht, entferne es mit − und füge "
                         "es neu hinzu.",
        "tut_h_tips":    "Gut zu wissen",
        "tut_p_tips":    "•  In Chats sendet Enter die Nachricht. Aktiviere in "
                         "den Einstellungen neue Zeilen als ⇧↩.\n"
                         "•  Autokorrektur und automatische Klammern kommen von "
                         "der Ziel-App. Schalte sie dort aus, wenn sie stören.\n"
                         "•  Dein Text bleibt auf diesem Mac und wird nach dem "
                         "Beenden nicht gespeichert.",
        "lic_title":     "Docs Writer – Lizenz",
        "lic_expired":   "Testphase abgelaufen",
        "lic_trial_days":"Testphase – noch {d} Tage",
        "lic_key_ph":    "Lizenzschlüssel von Gumroad",
        "lic_checking":  "Überprüfe…",
        "lic_btn_activate": "Aktivieren",
        "lic_btn_buy":   "Lizenz kaufen",
        "lic_msg_invalid": "Ungültiger Lizenzschlüssel.",
        "lic_msg_refunded": "Diese Lizenz wurde erstattet oder storniert.",
        "lic_msg_offline": "Die Lizenz konnte lange nicht online geprüft werden.",
        "lic_msg_trial_over": "Kaufe eine Lizenz oder gib deinen Schlüssel ein.",
        "lic_msg_activated": "Lizenz aktiviert, danke für deine Unterstützung!",
        "lic_msg_network": "Prüfung fehlgeschlagen. Kontrolliere die Internetverbindung.",
    },
}

_lang = "cs"


def tr(key: str) -> str:
    return STRINGS.get(_lang, {}).get(key) or STRINGS["cs"].get(key, key)


def _system_language() -> str:
    """Jazyk pro první spuštění podle macOS; slovenština dostane češtinu."""
    try:
        from Foundation import NSLocale
        for code in NSLocale.preferredLanguages():
            short = str(code)[:2].lower()
            if short in LANGUAGES or short == "sk":
                return "cs" if short == "sk" else short
    except Exception:
        logging.exception("System language is not available")
    return "en"


# ── Klávesové zkratky (zápis ↔ zobrazení ↔ kód klávesy) ───────────────────────
# Zápis v settings.json zůstává stejný jako ve starších verzích:
# "<ctrl>+<shift>+v", "<esc>", "<cmd>+<alt>+<f5>"…

_MOD_SYMBOLS = {"<cmd>": "⌘", "<ctrl>": "⌃", "<alt>": "⌥", "<shift>": "⇧"}

_NAMED_KEYCODES = {
    "<esc>": 53, "<enter>": 36, "<tab>": 48, "<space>": 49, "<backspace>": 51,
    "<delete>": 117, "<home>": 115, "<end>": 119, "<page_up>": 116,
    "<page_down>": 121, "<left>": 123, "<right>": 124, "<down>": 125, "<up>": 126,
    "<f1>": 122, "<f2>": 120, "<f3>": 99, "<f4>": 118, "<f5>": 96, "<f6>": 97,
    "<f7>": 98, "<f8>": 100, "<f9>": 101, "<f10>": 109, "<f11>": 103, "<f12>": 111,
    "<f13>": 105, "<f14>": 107, "<f15>": 113, "<f16>": 106, "<f17>": 64,
    "<f18>": 79, "<f19>": 80, "<f20>": 90,
}
_KEY_SYMBOLS = {
    "<esc>": "ESC", "<enter>": "↩", "<tab>": "⇥", "<space>": "␣",
    "<backspace>": "⌫", "<delete>": "⌦", "<left>": "←", "<right>": "→",
    "<up>": "↑", "<down>": "↓", "<page_up>": "⇞", "<page_down>": "⇟",
    "<home>": "↖", "<end>": "↘",
}

# Rozložení US pro případ, že znak zkratky v aktuálním rozložení není
_ANSI_KEYCODES = {c: k for k, c in enumerate("asdfhgzxcv\0bqweryt123465=97-80]ou[ip\0lj'k;\\,/nm.")
                  if c != "\0"} | {"`": 50}

# Klávesy, které smí být zkratkou i bez modifikátoru (nic nepíšou)
_ALLOWED_UNMODIFIED_KEYS = {"<esc>"} | {f"<f{n}>" for n in range(1, 21)}

# Systémová zkratka se registruje pro celý macOS — tyhle by rozbily všechny aplikace
_RESERVED_HOTKEYS = {f"<cmd>+{c}" for c in "acvxzqwsnophmtfr,"} | {
    "<cmd>+<tab>", "<cmd>+<space>", "<cmd>+<shift>+z", "<cmd>+<shift>+<tab>"}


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


def _split_hotkey(spec: str) -> tuple[frozenset, str] | None:
    """'<ctrl>+<shift>+v' → ({'<ctrl>', '<shift>'}, 'v'); neplatný zápis → None."""
    if not isinstance(spec, str):
        return None
    parts = _parse_hotkey_parts(spec.lower())
    mods = frozenset(p for p in parts if p in _MOD_SYMBOLS)
    keys = [p for p in parts if p not in _MOD_SYMBOLS]
    if len(keys) != 1:
        return None
    key = keys[0]
    if key not in _NAMED_KEYCODES and (len(key) != 1 or not key.isprintable() or key.isspace()):
        return None
    return mods, key


def _valid_hotkey(spec: str) -> bool:
    parsed = _split_hotkey(spec)
    if parsed is None:
        return False
    mods, key = parsed
    # Samotné znaky ani Shift+znak zkratkou být nesmí — zablokovaly by
    # normální psaní v celém macOS.
    return bool(mods - {"<shift>"}) or key in _ALLOWED_UNMODIFIED_KEYS


def _hotkeys_collide(hk1: str, hk2: str) -> bool:
    """True, pokud jde o stejnou kombinaci kláves bez ohledu na pořadí modifikátorů."""
    p1, p2 = _split_hotkey(hk1), _split_hotkey(hk2)
    return p1 is not None and p1 == p2


def _reserved_hotkey(spec: str) -> bool:
    return any(_hotkeys_collide(spec, r) for r in _RESERVED_HOTKEYS)


def _hotkey_label(spec: str) -> str:
    """'<ctrl>+<shift>+v' → '⌃⇧V', '<ctrl>++' → '⌃+', '<esc>' → 'ESC'."""
    out = ""
    for part in _parse_hotkey_parts(spec):
        if part in _MOD_SYMBOLS:
            out += _MOD_SYMBOLS[part]
        elif part in _KEY_SYMBOLS:
            out += _KEY_SYMBOLS[part]
        elif part.startswith("<") and part.endswith(">"):
            out += part[1:-1].upper()
        else:
            out += part.upper()
    return out


# ── Systémové zkratky (Carbon RegisterEventHotKey) ────────────────────────────
# Na rozdíl od odposlechu klávesnice nepotřebují oprávnění Sledování vstupu,
# aplikace díky nim nevidí žádné jiné klávesy než svou zkratku a systém je
# nemůže potichu vypnout.

class _HotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class _EventType(ctypes.Structure):
    _fields_ = [("cls", ctypes.c_uint32), ("kind", ctypes.c_uint32)]


_HOTKEY_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p,
                                   ctypes.c_void_p, ctypes.c_void_p)
_CARBON_MODS = {"<cmd>": 0x0100, "<shift>": 0x0200, "<alt>": 0x0800, "<ctrl>": 0x1000}
_carbon_lib = None


def _fourcc(code: str) -> int:
    return int.from_bytes(code.encode("ascii"), "big")


def _carbon():
    """Carbon s typy argumentů (bez nich by se 64bitové ukazatele uřízly)."""
    global _carbon_lib
    if _carbon_lib is None:
        lib = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        ptr, u32 = ctypes.c_void_p, ctypes.c_uint32
        lib.GetEventDispatcherTarget.restype = ptr
        lib.InstallEventHandler.argtypes = [ptr, _HOTKEY_HANDLER, ctypes.c_ulong,
                                            ctypes.POINTER(_EventType), ptr, ctypes.POINTER(ptr)]
        lib.RemoveEventHandler.argtypes = [ptr]
        lib.RegisterEventHotKey.argtypes = [u32, u32, _HotKeyID, ptr, u32, ctypes.POINTER(ptr)]
        lib.UnregisterEventHotKey.argtypes = [ptr]
        lib.GetEventParameter.argtypes = [ptr, u32, u32, ptr, ctypes.c_ulong, ptr, ptr]
        for name in ("TISCopyCurrentKeyboardLayoutInputSource",
                     "TISCopyCurrentASCIICapableKeyboardLayoutInputSource"):
            getattr(lib, name).restype = ptr
            getattr(lib, name).argtypes = []
        lib.TISGetInputSourceProperty.restype = ptr
        lib.TISGetInputSourceProperty.argtypes = [ptr, ptr]
        lib.LMGetKbdType.restype = ctypes.c_uint8
        lib.UCKeyTranslate.argtypes = [ptr, ctypes.c_uint16, ctypes.c_uint16, u32, u32, u32,
                                       ctypes.POINTER(u32), ctypes.c_ulong,
                                       ctypes.POINTER(ctypes.c_ulong), ptr]
        cf = lib.core_foundation = ctypes.CDLL(
            "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cf.CFDataGetBytePtr.restype = ptr
        cf.CFDataGetBytePtr.argtypes = [ptr]
        cf.CFRelease.argtypes = [ptr]
        _carbon_lib = lib
    return _carbon_lib


def _layout_chars() -> dict[int, str]:
    """Kód klávesy → znak bez modifikátorů v aktuálním rozložení klávesnice.
    Volat jen z hlavního vlákna (TIS* jinde macOS zabije proces)."""
    lib = _carbon()
    prop = ctypes.c_void_p.in_dll(lib, "kTISPropertyUnicodeKeyLayoutData")
    chars: dict[int, str] = {}
    # Nelatinské rozložení (azbuka) znak „v“ nemá — doplní ho latinské
    for copy_source in (lib.TISCopyCurrentKeyboardLayoutInputSource,
                        lib.TISCopyCurrentASCIICapableKeyboardLayoutInputSource):
        source = copy_source()
        if not source:
            continue
        try:
            data = lib.TISGetInputSourceProperty(source, prop)
            layout = lib.core_foundation.CFDataGetBytePtr(data) if data else None
            if not layout:
                continue
            for code in range(51):
                if code in chars and chars[code].isascii():
                    continue
                dead, length = ctypes.c_uint32(0), ctypes.c_ulong(0)
                buf = ctypes.create_string_buffer(16)
                status = lib.UCKeyTranslate(layout, code, 0, 0, lib.LMGetKbdType(), 1,
                                            ctypes.byref(dead), 8, ctypes.byref(length), buf)
                char = buf.raw[:length.value * 2].decode("utf-16-le", "ignore") if status == 0 else ""
                if len(char) == 1 and char.isprintable() and not char.isspace():
                    chars[code] = char.lower()
        finally:
            lib.core_foundation.CFRelease(source)
    return chars


def _keycode_for(key: str) -> int | None:
    if key in _NAMED_KEYCODES:
        return _NAMED_KEYCODES[key]
    with contextlib.suppress(Exception):
        for code, char in _layout_chars().items():
            if char == key:
                return code
    return _ANSI_KEYCODES.get(key)


def _spec_from_event(keycode: int, flags: int) -> str | None:
    """Stisknutá klávesa (NSEvent) → zápis zkratky."""
    from AppKit import (NSEventModifierFlagCommand, NSEventModifierFlagControl,
                        NSEventModifierFlagOption, NSEventModifierFlagShift)
    mods = [name for name, mask in (("<cmd>", NSEventModifierFlagCommand),
                                    ("<ctrl>", NSEventModifierFlagControl),
                                    ("<alt>", NSEventModifierFlagOption),
                                    ("<shift>", NSEventModifierFlagShift)) if flags & mask]
    named = {code: name for name, code in _NAMED_KEYCODES.items()}
    key = named.get(keycode) or _layout_chars().get(keycode)
    return "+".join(mods + [key]) if key else None


class GlobalHotkeys:
    """Zkratky platné v celém systému.

    `on_press(akce)` volá macOS na hlavním vlákně, ale uprostřed smyčky Tk —
    nesmí proto sahat na Tk, jen nastavit vlajky enginu a zařadit práci do
    fronty.
    """

    def __init__(self, on_press):
        self._on_press = on_press
        self._refs = {}          # akce → (ukazatel registrace, číslo)
        self._names = {}         # číslo → akce
        self._next_id = 1
        lib = _carbon()
        self._target = lib.GetEventDispatcherTarget()
        self._callback = _HOTKEY_HANDLER(self._handle)   # držet naživu!
        self._handler = ctypes.c_void_p()
        event = _EventType(_fourcc("keyb"), 5)           # kEventHotKeyPressed
        status = lib.InstallEventHandler(self._target, self._callback, 1,
                                         ctypes.byref(event), None, ctypes.byref(self._handler))
        if status != 0:
            raise OSError(f"InstallEventHandler failed: {status}")

    def _handle(self, _next_handler, event, _user):
        try:
            hotkey = _HotKeyID()
            _carbon().GetEventParameter(event, _fourcc("----"), _fourcc("hkid"), None,
                                        ctypes.sizeof(hotkey), None, ctypes.byref(hotkey))
            action = self._names.get(hotkey.id)
            if action is not None:
                self._on_press(action)
        except Exception:
            logging.exception("Global shortcut failed")
        return 0

    def set(self, action: str, spec: str) -> bool:
        """Zaregistruje zkratku; False = kombinaci už drží systém nebo jiná aplikace."""
        self.clear(action)
        parsed = _split_hotkey(spec)
        keycode = _keycode_for(parsed[1]) if parsed else None
        if keycode is None:
            return False
        mods = sum(_CARBON_MODS[m] for m in parsed[0])
        number, ref = self._next_id, ctypes.c_void_p()
        self._next_id += 1
        status = _carbon().RegisterEventHotKey(
            keycode, mods, _HotKeyID(_fourcc("DWri"), number),
            self._target, 0, ctypes.byref(ref))
        if status != 0:
            logging.warning("Shortcut %s not registered: %s", spec, status)
            return False
        self._refs[action] = (ref, number)
        self._names[number] = action
        return True

    def clear(self, action: str):
        ref, number = self._refs.pop(action, (None, None))
        if ref is not None:
            _carbon().UnregisterEventHotKey(ref)
            self._names.pop(number, None)

    def close(self):
        for action in list(self._refs):
            self.clear(action)
        if self._handler:
            _carbon().RemoveEventHandler(self._handler)
            self._handler = None


# ── macOS: oprávnění, aplikace v popředí, bdělost ─────────────────────────────

def _on_main(block):
    """Spustí práci s AppKitem z Cocoa smyčky. Uvnitř callbacku Tk by změna
    okna vnořeně zavolala Tk a Python by přišel o stav vlákna."""
    from Foundation import NSOperationQueue

    def safely():
        try:
            block()
        except Exception:
            logging.exception("AppKit call failed")
    NSOperationQueue.mainQueue().addOperationWithBlock_(safely)


def _accessibility_ok(prompt: bool = False) -> bool:
    """True, pokud smí proces posílat klávesy (oprávnění Zpřístupnění).
    S `prompt` macOS aplikaci zároveň nabídne v nastavení."""
    try:
        from ApplicationServices import (AXIsProcessTrustedWithOptions,
                                         kAXTrustedCheckOptionPrompt)
        return bool(AXIsProcessTrustedWithOptions(
            {kAXTrustedCheckOptionPrompt: prompt}))
    except Exception:
        logging.exception("Accessibility check failed")
        return False


def _is_bundled() -> bool:
    try:
        from Foundation import NSBundle
        return NSBundle.mainBundle().bundleIdentifier() == BUNDLE_ID
    except Exception:
        return False


def _reset_own_permission():
    """Smaže zastaralý záznam Zpřístupnění (jen pro tuhle aplikaci).

    Verze do 3.3.0 měly pokaždé jiný podpis: v nastavení je aplikace dál zapnutá, ale
    macOS jí klávesy nepustí. Dřív musel uživatel záznam ručně odebrat přes −.
    """
    if not _is_bundled():
        return
    try:
        subprocess.run(["/usr/bin/tccutil", "reset", "Accessibility", BUNDLE_ID],
                       timeout=5, check=False, capture_output=True)
    except Exception:
        logging.exception("Accessibility entry could not be reset")


def _keyboard_pid() -> int | None:
    """Pid aplikace, která drží klávesnici, nebo None, když to nejde zjistit."""
    global _ax_system
    if _ax_system is None:
        _ax_system = ApplicationServices.AXUIElementCreateSystemWide()
        # Zaseknutá cizí aplikace nesmí zdržet psaní ani okno (výchozí je 6 s)
        ApplicationServices.AXUIElementSetMessagingTimeout(_ax_system, 0.1)
    error, element = ApplicationServices.AXUIElementCopyAttributeValue(
        _ax_system, "AXFocusedApplication", None)
    if error or element is None:
        return None
    error, pid = ApplicationServices.AXUIElementGetPid(element, None)
    return None if error else int(pid)


_ax_system = None


def _front_app() -> tuple[int, str] | None:
    """(pid, název) aplikace, která právě dostává klávesy.

    Spotlight, Raycast a podobné panely si klávesnici vezmou, i když macOS dál
    hlásí vpředu dokument. Proto se kromě přední aplikace ptá i na to, kdo
    klávesnici opravdu drží.
    """
    with objc.autorelease_pool():
        from AppKit import NSRunningApplication, NSWorkspace
        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is None:
            return None
        pid = int(app.processIdentifier())
        if pid != os.getpid():
            holder = _keyboard_pid()
            if holder not in (None, pid):
                pid = holder
                app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) or app
        return pid, str(app.localizedName() or "")


# Klávesy, kterými se přepínají aplikace a plochy nebo otevírá Spotlight
_SWITCH_KEYS = (Quartz.kCGEventFlagMaskCommand | Quartz.kCGEventFlagMaskAlternate
                | Quartz.kCGEventFlagMaskControl)


class SwitchWatch:
    """Pozná, že se uživatel právě přepíná do jiné aplikace.

    Klávesy začnou chodit jinam ve chvíli, kdy uživatel pustí tlačítko myši
    nebo ⌘ (⌘⇥), ale novou aplikaci v popředí macOS ohlásí až o jednotky až
    desítky milisekund později. Stejně se zkratkou s ⌘, ⌥ nebo ⌃ otevírá
    Spotlight a jemu podobné panely nebo přepíná plocha. Úder v téhle mezeře
    by skončil jinde, proto se po celou dobu stisku a chvíli po něm nepíše.
    Dokud uživatel tlačítko drží, dostává klávesy pořád dokument — úder těsně
    po stisku se tedy neztratí. Znaky z klávesnice nevidí.
    """

    def __init__(self):
        self._last     = 0.0       # poslední pohyb tlačítka myši nebo modifikátoru
        self._button   = False     # drží se tlačítko myši
        self._modifier = False     # drží se ⌘, ⌥ nebo ⌃
        self._tap      = None
        self._stop     = threading.Event()

    def __enter__(self):
        self._stop.clear()
        self._button = self._modifier = False
        threading.Thread(target=self._listen, daemon=True).start()
        return self

    def __exit__(self, *_exc):
        self._stop.set()

    def active(self) -> bool:
        """True = s dalším úderem počkat, než se ukáže, komu klávesy patří."""
        # Pořadí je důležité: _seen() zapisuje čas dřív než příznaky, tady se
        # čtou opačně. Jinak by při puštění proklouzl úder do nové aplikace.
        hold = HELD_LIMIT if self._button or self._modifier else SWITCH_HOLD
        return time.monotonic() - self._last < hold

    def _listen(self):
        try:
            kinds = [Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp]
            # Modifikátory jen s už uděleným oprávněním — nikdy o další nežádat
            if Quartz.CGPreflightListenEventAccess():
                kinds.append(Quartz.kCGEventFlagsChanged)
            self._tap = Quartz.CGEventTapCreate(
                Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
                Quartz.kCGEventTapOptionListenOnly, sum(1 << k for k in kinds), self._seen, None)
            if self._tap is None:
                return
            source = Quartz.CFMachPortCreateRunLoopSource(None, self._tap, 0)
            Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetCurrent(), source,
                                      Quartz.kCFRunLoopDefaultMode)
            while not self._stop.is_set():
                Quartz.CFRunLoopRunInMode(Quartz.kCFRunLoopDefaultMode, 0.25, False)
            Quartz.CFMachPortInvalidate(self._tap)
        except Exception:
            logging.exception("Switch detection unavailable")

    def _seen(self, _proxy, kind, event, _info):
        self._last = time.monotonic()
        if kind in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
            self._button = self._modifier = False      # puštění mohlo mezitím utéct
            Quartz.CGEventTapEnable(self._tap, True)
            return event
        if kind != Quartz.kCGEventFlagsChanged:
            self._button = kind == Quartz.kCGEventLeftMouseDown
        self._modifier = bool(Quartz.CGEventGetFlags(event) & _SWITCH_KEYS)
        return event


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass          # cizí proces — běží, jen na něj nemáme práva
    return True


def _activate_app(pid: int):
    """Vrátí do popředí aplikaci, do které se píše."""
    from AppKit import NSApplication, NSRunningApplication
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is None or app.isTerminated():
        return
    ours = NSApplication.sharedApplication()
    if ours.respondsToSelector_("yieldActivationToApplication:"):
        ours.yieldActivationToApplication_(app)   # macOS 14+: předat aktivaci
    app.activateWithOptions_(0)
    if not ours.isActive():
        # Aplikaci na pozadí (klik v panelu, zkratka) macOS předchozí žádost
        # odmítne; přes Zpřístupnění, které k psaní stejně máme, to jde.
        with contextlib.suppress(Exception):
            from ApplicationServices import (AXUIElementCreateApplication,
                                             AXUIElementSetAttributeValue)
            AXUIElementSetAttributeValue(AXUIElementCreateApplication(pid), "AXFrontmost", True)


@contextlib.contextmanager
def _keep_awake():
    """Po dobu psaní zakáže App Nap a uspání displeje — zamčená obrazovka by
    dlouhý text přerušila a zpomalené časovače rozbily tempo."""
    info = token = None
    try:
        from Foundation import (NSProcessInfo, NSActivityUserInitiated,
                                NSActivityIdleDisplaySleepDisabled)
        info = NSProcessInfo.processInfo()
        token = info.beginActivityWithOptions_reason_(
            NSActivityUserInitiated | NSActivityIdleDisplaySleepDisabled,
            "Docs Writer is typing")
    except Exception:
        logging.exception("Could not keep the system awake")
    try:
        yield
    finally:
        if token is not None:
            info.endActivity_(token)


# ── Příprava textu ────────────────────────────────────────────────────────────

_LINE_BREAKS = dict.fromkeys(map(ord, "\r\x0b\x0c\x85\u2028\u2029"), "\n")


def prepare_text(text: str) -> str:
    """Text tak, jak se opravdu napíše: NFC, jednotné konce řádků a bez
    řídicích znaků, které by cílová aplikace vzala jako příkaz (ESC, NUL…)."""
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n")).translate(_LINE_BREAKS)
    return "".join(c for c in text
                   if c in "\n\t" or (c != "\ufeff"
                                      and unicodedata.category(c) not in ("Cc", "Cs")))


# ── Klávesová simulace (Quartz) ───────────────────────────────────────────────
STARTUP_DELAY = 4
KEY_HOLD      = 0.006   # mikrodoba stisku pro spolehlivé zachycení v Electron/web aplikacích

# PyObjC načítá jména až při prvním použití a dvě vlákna naráz to rozbije:
# co používá psaní na pozadí, načíst hned tady na hlavním vlákně.
for _name in ("CGEventCreateKeyboardEvent", "CGEventSetFlags", "CGEventKeyboardSetUnicodeString",
              "CGEventPost", "CGEventTapCreate", "CGEventTapEnable", "CGEventGetFlags",
              "CGPreflightListenEventAccess", "CFMachPortCreateRunLoopSource",
              "CFMachPortInvalidate", "CFRunLoopAddSource", "CFRunLoopGetCurrent",
              "CFRunLoopRunInMode", "kCFRunLoopDefaultMode", "kCGSessionEventTap",
              "kCGHeadInsertEventTap", "kCGEventTapOptionListenOnly", "kCGEventLeftMouseDown",
              "kCGEventLeftMouseUp", "kCGEventFlagsChanged",
              "kCGEventFlagMaskShift", "kCGEventTapDisabledByTimeout",
              "kCGEventTapDisabledByUserInput"):
    getattr(Quartz, _name)
for _name in ("AXUIElementCreateSystemWide", "AXUIElementSetMessagingTimeout",
              "AXUIElementCopyAttributeValue", "AXUIElementGetPid"):
    getattr(ApplicationServices, _name)
del _name

_KEYCODE_RETURN    = 36
_KEYCODE_TAB       = 48
_KEYCODE_BACKSPACE = 51
_MAX_UNITS         = 20   # víc jednotek UTF-16 jedna událost klávesnice neunese


def _post_key(keycode: int = 0, char: str | None = None, flags: int = 0):
    if char == "\x00":
        return
    with objc.autorelease_pool():
        down = Quartz.CGEventCreateKeyboardEvent(None, keycode, True)
        up   = Quartz.CGEventCreateKeyboardEvent(None, keycode, False)
        # Pevné modifikátory, aby syntetické události nepřevzaly aktuální
        # hardwarový stav (Cmd/Ctrl/Shift/Caps Lock)
        Quartz.CGEventSetFlags(down, flags)
        Quartz.CGEventSetFlags(up, flags)
        if char is not None:
            # Quartz počítá jednotky UTF-16; emoji potřebují dvě místo jedné.
            length = len(char.encode("utf-16-le")) // 2
            Quartz.CGEventKeyboardSetUnicodeString(down, length, char)
            Quartz.CGEventKeyboardSetUnicodeString(up,   length, char)
        Quartz.CGEventPost(Quartz.kCGSessionEventTap, down)
        time.sleep(KEY_HOLD)
        Quartz.CGEventPost(Quartz.kCGSessionEventTap, up)


def type_char(char: str):
    if char in ("\n", "\r"):
        _post_key(keycode=_KEYCODE_RETURN)
    elif char == "\t":
        _post_key(keycode=_KEYCODE_TAB)
    elif len(char.encode("utf-16-le")) // 2 <= _MAX_UNITS:
        _post_key(char=char)
    else:
        for part in char:          # extrémně dlouhý shluk po kódových bodech
            _post_key(char=part)


def press_soft_return():
    """⇧↩ — nový řádek, který v chatu neodešle rozepsanou zprávu."""
    _post_key(keycode=_KEYCODE_RETURN, flags=Quartz.kCGEventFlagMaskShift)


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

THINKING_LEN = (0.5, 1.8)     # délka zamyšlení (s)
REV_PAUSE    = (2.5, 7.0)     # délka přestávky na hranici slova (s)
TYPO_NOTICE  = (0.12, 0.35)   # než si překlepu všimne (s)
TYPO_FIX     = (0.08, 0.20)   # než po opravě pokračuje (s)
RETURN_GRACE = 0.8            # po návratu do dokumentu počkat na umístění kurzoru (s)
SWITCH_HOLD  = 0.25           # po kliknutí nebo ⌘ ⌥ ⌃ počkat, jestli se aplikace nepřepíná (s)
HELD_LIMIT   = 10.0           # nejdéle takhle čekat na puštění tlačítka nebo klávesy (s)
BURST_CHANCE = 0.05           # rychlý výbuch znaků
BURST_SPEED  = 0.4
BREATH       = (0.15, 0.10, 0.35)   # nádech mezi slovy: šance, od, do (s)


class TypingEngine:
    """Píše text do aktivní aplikace ve vlákně na pozadí.

    Stav hlásí přes atributy (pos, total, countdown, status, target_name) — UI
    je čte pollingem z hlavního vlákna, takže se nikdy nesahá na widgety odjinud.
    Všechny parametry stylu psaní jdou měnit i za běhu.

    Klávesy dostává jen aplikace, ve které psaní začalo. Přepneš-li jinam (nebo
    do okna Docs Writeru), engine počká ve stavu `waiting` a po návratu naváže.
    """

    ACTIVE = ("countdown", "waiting", "typing", "break", "paused")

    def __init__(self, front_app=None, watch=None):
        self._stop_flag  = threading.Event()
        self._pause_flag = threading.Event()
        self._thread     = None
        self._front_app  = front_app or _front_app
        self._watch      = watch or SwitchWatch()
        self._own_pid    = os.getpid()

        # Parametry stylu psaní (nastavují slidery v sidebaru, i za běhu)
        self.wpm             = 180
        self.jitter          = 0.45   # ± rozptyl mezi údery (0–1)
        self.sentence_pause  = 0.6    # základ pauzy po interpunkci (s)
        self.thinking_chance = 0.06   # šance na zamyšlení před slovem
        self.typo_chance     = 0.02   # šance na překlep s opravou
        self.rev_breaks      = True   # delší přestávky → menší kroky v historii verzí
        self.rev_interval    = 45     # zhruba jak často (s)
        self.soft_newline    = False  # nový řádek jako ⇧↩ (chaty)

        # Sdílený stav pro UI
        self.pos         = 0
        self.total       = 0
        self.countdown   = 0
        self.status      = "idle"  # idle|completed|stopped|error nebo ACTIVE
        self.target      = None    # pid aplikace, do které se píše
        self.target_name = ""

        self._due   = 0.0          # kdy má přijít další úder (monotonic)
        self._stray = False        # v dokumentu zůstal neopravený překlep

    @property
    def busy(self) -> bool:
        thread_alive = self._thread is not None and self._thread.is_alive()
        return thread_alive or self.status in self.ACTIVE

    @property
    def paused(self) -> bool:
        return self._pause_flag.is_set()

    # ── Ovládání ─────────────────────────────────────────────────────────────

    def start(self, text: str, pos: int = 0):
        """Začne psát od znaku `pos` (pokračování zastaveného běhu)."""
        if self._thread is not None and self._thread.is_alive():
            self._stop_flag.set()
            self._thread.join(timeout=1.0)
            if self._thread.is_alive():
                return
        if self.status in self.ACTIVE:
            return
        clean_text = prepare_text(text)
        self._stop_flag.clear()
        self._pause_flag.clear()
        self.total     = len(clean_text)
        self.pos       = max(0, min(pos, self.total))
        if self.pos == 0:
            self._stray = False
        self.target    = None
        self.countdown = STARTUP_DELAY
        self.status    = "countdown"
        t = threading.Thread(target=self._run_safely, args=(clean_text,), daemon=True)
        self._thread = t
        t.start()

    def _run_safely(self, text: str):
        try:
            with _keep_awake(), self._watch:
                self._run(text)
        except Exception:
            logging.exception("Typing failed")
            self.status = "error"

    def request_stop(self):
        """Zastaví psaní bez čekání na vlákno (volá i systémová zkratka)."""
        self._stop_flag.set()
        self._pause_flag.clear()

    def stop(self):
        was_active = self.busy
        self.request_stop()
        if self._thread is not None and self._thread.is_alive():
            if threading.current_thread() != self._thread:
                self._thread.join(timeout=1.0)
        # Vlákno mohlo mezitím poslední znak dopsat — to není zastavení
        if self.status in self.ACTIVE or not was_active:
            self.status = "stopped"

    def toggle_pause(self, retarget: bool = False) -> bool:
        """Pauza / pokračování. `retarget` = pokračovat v aplikaci, která je
        právě vpředu (zkratka stisknutá přímo v ní). Vrací True při pauze."""
        if self._pause_flag.is_set():
            if retarget:
                self.target = None
            self._pause_flag.clear()
            return False
        self._pause_flag.set()
        return True

    # ── Běh ve vlákně ────────────────────────────────────────────────────────

    def _next_break_at(self) -> float:
        return time.monotonic() + self.rev_interval * random.uniform(0.7, 1.3)

    def _run(self, text: str):
        text = prepare_text(text)
        self.total = len(text)
        units = split_graphemes(text[self.pos:])
        self._due = time.monotonic()

        # Odpočet na přepnutí do cílové aplikace
        for remaining in range(STARTUP_DELAY, 0, -1):
            self.countdown = remaining
            if self._sleep(1.0):
                return
        self.countdown = 0

        if not self._gate():
            return
        if self._stray and not self._fix_typo():
            return

        next_break = self._next_break_at()
        prev = ""
        for i, unit in enumerate(units):
            if not self._gate():
                return
            wrong = self._typo_for(unit)
            if wrong and not (self._typo(wrong) and self._gate()):
                return

            if unit == "\n" and self.soft_newline:
                press_soft_return()
            else:
                type_char(unit)
            self.pos += len(unit)
            if i == len(units) - 1:
                break                      # za posledním znakem už se nečeká

            # Přestávka na hranici slova — člověk se taky zvedne od klávesnice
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

    def _accepts(self, front: tuple[int, str] | None) -> bool:
        """Smí klávesy dostat aplikace, která je právě vpředu?"""
        return (front is not None and front[0] != self._own_pid
                and self.target in (None, front[0]))

    def _gate(self) -> bool:
        """Pustí dál, jen když se smí psát: bez pauzy a s cílovou aplikací
        vpředu. False = zastaveno."""
        blocked = False
        settled = None       # od kdy je cílová aplikace zpátky vpředu
        while not self._stop_flag.is_set():
            if self._pause_flag.is_set():
                blocked, settled = True, None
                self.status = "paused"
            else:
                front = self._front_app()
                now = time.monotonic()
                if self._accepts(front) and self._watch.active():
                    pass                   # chvilku vyčkat, komu klávesy patří
                elif self._accepts(front):
                    settled = settled or now
                    self.status = "typing"
                    if not blocked or now - settled >= RETURN_GRACE:
                        self.target, self.target_name = front
                        if blocked:
                            self._due = now
                        return True
                else:
                    blocked, settled = True, None
                    if self.target is not None and not _pid_alive(self.target):
                        # Cílová aplikace skončila: počkat na výslovné Pokračovat
                        self.target = None
                        self._pause_flag.set()
                        continue
                    self.status = "waiting"
            self._stop_flag.wait(0.03)
        self.status = "stopped"
        return False

    # ── Překlepy ─────────────────────────────────────────────────────────────

    def _typo(self, wrong: str) -> bool:
        type_char(wrong)
        self._stray = True
        self._stop_flag.wait(random.uniform(*TYPO_NOTICE))
        return self._fix_typo()

    def _fix_typo(self) -> bool:
        """Smaže překlep. Oprava má přednost i před Stopem a pauzou — v dokumentu
        nesmí zůstat znak, který do textu nepatří."""
        while self._watch.active():
            time.sleep(0.02)
        if self.target is None or not self._accepts(self._front_app()):
            if not self._gate():
                return False       # smaže se, až se bude pokračovat
        press_backspace()
        self._stray = False
        return not self._sleep(random.uniform(*TYPO_FIX))

    def _sleep(self, duration: float) -> bool:
        """Počká na další úder; reaguje na stop i pauzu bez ztráty zbývajícího
        času. True = zastaveno.

        Měří se proti plánovanému času úderu, ne od konce toho minulého — jinak
        by stisk klávesy a zpoždění časovačů ukrajovaly z nastavených WPM.
        Dohání se nejvýš desetina sekundy, aby po zaseknutí nepřišla dávka kláves.
        """
        self._due = max(self._due, time.monotonic() - 0.1) + max(0.0, duration)
        while not self._stop_flag.is_set():
            left = self._due - time.monotonic()
            if self._pause_flag.is_set():
                resume_to, self.status = self.status, "paused"
                while self._pause_flag.is_set() and not self._stop_flag.wait(0.03):
                    pass
                self._due = time.monotonic() + max(0.4, left)
                if not self._stop_flag.is_set():
                    self.status = resume_to
                continue
            if left <= 0:
                return False
            if self.target is not None and not self._accepts(self._front_app()):
                # Odchod z dokumentu poznat hned, ne až po dlouhé pauze
                resume_to = self.status
                if not self._gate():
                    return True
                self.status = resume_to
                self._due = time.monotonic() + left
                continue
            self._stop_flag.wait(min(0.05, left))
        self.status = "stopped"
        return True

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
        elif char == " " and random.random() < BREATH[0]:
            delay += random.uniform(*BREATH[1:]) * self._breath_scale()   # nádech

        if random.random() < BURST_CHANCE:
            delay *= BURST_SPEED                      # rychlý výbuch znaků

        if prev == " " and random.random() < self.thinking_chance:
            delay += random.uniform(*THINKING_LEN)    # zamyšlení nad slovem

        return delay

    def _breath_scale(self) -> float:
        """Rychlý písař mezi slovy vydechne kratčeji — jinak by nádechy při
        480 WPM ukrojily šestinu nastavené rychlosti."""
        return min(1.0, STYLE_LIMITS["wpm"][2] / max(5, self.wpm))

    def _typo_for(self, char: str) -> str | None:
        low = char.lower()
        if low in _NEIGHBORS and random.random() < self.typo_chance:
            wrong = random.choice(_NEIGHBORS[low])
            return wrong.upper() if char.isupper() else wrong
        return None

    # ── Odhad trvání ─────────────────────────────────────────────────────────

    def estimate(self, stats: "TextStats") -> float:
        """Očekávaná doba psaní (s) včetně pauz — stejný model jako _delay()."""
        sp   = self.sentence_pause
        time_ = stats.chars * 60.0 / (max(5, self.wpm) * 5)
        time_ += sp * (1.4 * stats.ends + 0.475 * stats.commas + 1.1 * stats.lines)
        time_ += stats.spaces * BREATH[0] * sum(BREATH[1:]) / 2 * self._breath_scale()
        time_ *= 1 - BURST_CHANCE * (1 - BURST_SPEED)
        time_ += stats.spaces * self.thinking_chance * sum(THINKING_LEN) / 2
        time_ += stats.letters * self.typo_chance * (sum(TYPO_NOTICE) + sum(TYPO_FIX)) / 2
        if self.rev_breaks:   # první přestávka přijde až po celém intervalu
            breaks = max(0.0, time_ / max(15, self.rev_interval) - 0.5)
            time_ += breaks * sum(REV_PAUSE) / 2
        return time_


class TextStats:
    """Počty, ze kterých se odhaduje trvání; jdou průběžně odečítat."""

    __slots__ = ("chars", "ends", "commas", "lines", "spaces", "letters")

    def __init__(self, text: str = ""):
        self.chars   = len(text)
        self.ends    = sum(map(text.count, ".!?"))
        self.commas  = sum(map(text.count, ",;:"))
        self.lines   = text.count("\n")
        self.spaces  = text.count(" ")
        self.letters = sum(map(text.lower().count, _NEIGHBORS))

    def subtract(self, text: str):
        self._change(text, -1)

    def add(self, text: str):
        self._change(text, 1)

    def _change(self, text: str, sign: int):
        part = TextStats(text)
        for name in self.__slots__:
            setattr(self, name, max(0, getattr(self, name) + sign * getattr(part, name)))


# ── Plovoucí panel nad dokumentem ─────────────────────────────────────────────

_panel_target_class = None


def _panel_target(on_pause, on_stop):
    """Cíl akcí nativních tlačítek. Třída Objective-C jde založit jen jednou."""
    global _panel_target_class
    from Foundation import NSObject
    if _panel_target_class is None:
        class DocsWriterPanelTarget(NSObject):
            def pauseRun_(self, _sender):
                self.on_pause()

            def stopRun_(self, _sender):
                self.on_stop()
        _panel_target_class = DocsWriterPanelTarget
    target = _panel_target_class.alloc().init()
    target.on_pause, target.on_stop = on_pause, on_stop
    return target


def _ns_color(hex_color: str, alpha: float = 1.0):
    from AppKit import NSColor
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, alpha)


class RunPanel:
    """Malý nativní panel, který je vidět nad dokumentem, i když okno Docs
    Writeru zakrývá cílová aplikace. Nikdy nepřebírá fokus, takže psaní pod ním
    běží dál i při kliknutí na Pauzu.

    Všechny metody se smí volat z Tk — práci s AppKitem samy předají Cocoa smyčce.
    Akce tlačítek přicházejí zpoza Tk, nesmí na něj tedy sahat.
    """

    WIDTH, HEIGHT, MARGIN = 372, 64, 24

    def __init__(self, on_pause, on_stop):
        self._actions = (on_pause, on_stop)
        self._panel = None
        self._shown = None        # poslední zobrazený stav, ať se nekreslí zbytečně
        self._hide_token = 0
        self.visible = False

    # ── Volání z UI ──────────────────────────────────────────────────────────

    def show(self, title: str, subtitle: str, badge: str, progress: float,
             controls: bool = True, paused: bool = False, hide_after: float = 0):
        """`badge` je číslo odpočtu, nebo název symbolu SF."""
        state = (title, subtitle, badge, round(progress, 3), controls, paused)
        if state == self._shown and self.visible:
            return
        self._shown = state
        self.visible = True
        self._hide_token += 1
        token = self._hide_token
        _on_main(lambda: self._render(*state))
        if hide_after:
            _on_main(lambda: self._hide_later(token, hide_after))

    def hide(self):
        if self.visible:
            self.visible = False
            self._shown = None
            self._hide_token += 1
            _on_main(self._order_out)

    def close(self):
        """Zavřít hned — po zániku Tk už Cocoa smyčka nemusí běžet."""
        self.visible = False
        self._hide_token += 1
        if self._panel is not None:
            self._panel.orderOut_(None)
            self._panel.close()
            self._panel = None

    # ── Cocoa ────────────────────────────────────────────────────────────────

    def _hide_later(self, token, seconds):
        from Foundation import NSTimer

        def fire(_timer):
            if token == self._hide_token:
                self.visible = False
                self._shown = None
                self._order_out()
        NSTimer.scheduledTimerWithTimeInterval_repeats_block_(seconds, False, fire)

    def _order_out(self):
        if self._panel is not None and not self.visible:
            self._panel.orderOut_(None)

    def _build(self):
        from AppKit import (
            NSPanel, NSMakeRect, NSView, NSTextField, NSFont, NSButton, NSImageView,
            NSVisualEffectView, NSVisualEffectMaterialHUDWindow, NSVisualEffectStateActive,
            NSVisualEffectBlendingModeBehindWindow, NSAppearance, NSColor,
            NSWindowStyleMaskBorderless, NSWindowStyleMaskNonactivatingPanel,
            NSBackingStoreBuffered, NSStatusWindowLevel, NSTextAlignmentCenter,
            NSWindowCollectionBehaviorCanJoinAllSpaces, NSLineBreakByTruncatingTail,
            NSWindowCollectionBehaviorFullScreenAuxiliary, NSWindowCollectionBehaviorStationary)
        w, h = self.WIDTH, self.HEIGHT
        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, w, h),
            NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel,
            NSBackingStoreBuffered, False)
        panel.setReleasedWhenClosed_(False)
        panel.setTitle_("Docs Writer Panel")
        panel.setLevel_(NSStatusWindowLevel)
        panel.setHidesOnDeactivate_(False)
        panel.setBecomesKeyOnlyIfNeeded_(True)
        panel.setMovableByWindowBackground_(True)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(NSColor.clearColor())
        panel.setHasShadow_(True)
        panel.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                     | NSWindowCollectionBehaviorFullScreenAuxiliary
                                     | NSWindowCollectionBehaviorStationary)
        panel.setAppearance_(NSAppearance.appearanceNamed_("NSAppearanceNameVibrantDark"))

        glass = NSVisualEffectView.alloc().initWithFrame_(NSMakeRect(0, 0, w, h))
        glass.setMaterial_(NSVisualEffectMaterialHUDWindow)
        glass.setBlendingMode_(NSVisualEffectBlendingModeBehindWindow)
        glass.setState_(NSVisualEffectStateActive)
        glass.setWantsLayer_(True)
        glass.layer().setCornerRadius_(16)
        glass.layer().setMasksToBounds_(True)
        # Tmavě modrý nádech drží barvu aplikace i nad bílým dokumentem
        tint = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, w, h))
        tint.setWantsLayer_(True)
        tint.layer().setBackgroundColor_(_ns_color(DESK, 0.82).CGColor())
        glass.addSubview_(tint)
        panel.setContentView_(glass)

        def label(x, y, width, height, font, color):
            field = NSTextField.labelWithString_("")
            field.setFrame_(NSMakeRect(x, y, width, height))
            field.setFont_(font)
            field.setTextColor_(color)
            field.setLineBreakMode_(NSLineBreakByTruncatingTail)
            glass.addSubview_(field)
            return field

        tile = NSView.alloc().initWithFrame_(NSMakeRect(14, 14, 36, 36))
        tile.setWantsLayer_(True)
        tile.layer().setCornerRadius_(9)
        tile.layer().setBackgroundColor_(_ns_color(PRIMARY).CGColor())
        glass.addSubview_(tile)
        self._digit = label(14, 19, 36, 26, NSFont.monospacedDigitSystemFontOfSize_weight_(20, 0.4),
                            NSColor.whiteColor())
        self._digit.setAlignment_(NSTextAlignmentCenter)
        self._symbol = NSImageView.alloc().initWithFrame_(NSMakeRect(23, 23, 18, 18))
        self._symbol.setContentTintColor_(NSColor.whiteColor())
        glass.addSubview_(self._symbol)

        self._title = label(62, 33, w - 62 - 90, 18, NSFont.systemFontOfSize_weight_(13, 0.3),
                            _ns_color(T_PRI))
        self._subtitle = label(62, 15, w - 62 - 90, 16,
                               NSFont.monospacedDigitSystemFontOfSize_weight_(11.5, 0.0),
                               _ns_color(T_SEC))

        self._track = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, 0, 3))
        self._track.setWantsLayer_(True)
        self._track.layer().setBackgroundColor_(_ns_color(LOGO_BLUE).CGColor())
        glass.addSubview_(self._track)

        self._target = _panel_target(*self._actions)   # tlačítka cíl nedrží
        self._buttons = []
        for x, name, tip, action in ((w - 82, "pause.fill", tr("tip_pause"), "pauseRun:"),
                                     (w - 46, "stop.fill", tr("tip_stop"), "stopRun:")):
            button = NSButton.buttonWithTitle_target_action_("", self._target, action)
            button.setFrame_(NSMakeRect(x, 17, 30, 30))
            button.setBordered_(False)
            button.setImage_(self._icon(name, 13, tip))
            button.setContentTintColor_(_ns_color(T_PRI))
            button.setToolTip_(tip)
            button.setWantsLayer_(True)
            button.layer().setCornerRadius_(15)
            button.layer().setBackgroundColor_(NSColor.whiteColor().colorWithAlphaComponent_(0.10).CGColor())
            glass.addSubview_(button)
            self._buttons.append(button)
        self._panel = panel
        self._place()

    @staticmethod
    def _icon(name: str, size: float, description: str = ""):
        from AppKit import NSImage, NSImageSymbolConfiguration
        image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, description)
        if image is None:
            return None
        return image.imageWithSymbolConfiguration_(
            NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, 0.4))

    def _place(self):
        """Dole uprostřed obrazovky, na které se právě pracuje."""
        from AppKit import NSScreen, NSMakePoint
        screen = NSScreen.mainScreen() or (NSScreen.screens() or [None])[0]
        if screen is None:
            return
        area = screen.visibleFrame()
        self._panel.setFrameOrigin_(NSMakePoint(
            area.origin.x + (area.size.width - self.WIDTH) / 2,
            area.origin.y + self.MARGIN))

    def _render(self, title, subtitle, badge, progress, controls, paused):
        from AppKit import NSMakeRect
        if not self.visible:
            return
        if self._panel is None:
            self._build()
        elif not self._panel.isVisible():
            self._place()
        digit = badge.isdigit()
        self._digit.setStringValue_(badge if digit else "")
        self._symbol.setHidden_(digit)
        if not digit:
            self._symbol.setImage_(self._icon(badge, 15))
        self._title.setStringValue_(title)
        self._subtitle.setStringValue_(subtitle)
        text_width = self.WIDTH - 62 - (90 if controls else 18)
        for field in (self._title, self._subtitle):
            frame = field.frame()
            field.setFrame_(NSMakeRect(frame.origin.x, frame.origin.y,
                                       text_width, frame.size.height))
        self._track.setFrame_(NSMakeRect(0, 0, self.WIDTH * max(0.0, min(1.0, progress)), 3))
        for button in self._buttons:
            button.setHidden_(not controls)
        self._buttons[0].setImage_(self._icon("play.fill" if paused else "pause.fill", 13,
                                              tr("tip_pause")))
        self._panel.orderFrontRegardless()


# ── Drobné prvky ──────────────────────────────────────────────────────────────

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


def _decimal(value: float, places: int = 1) -> str:
    """Desetinné číslo podle jazyka (v češtině a němčině čárka)."""
    text = f"{value:.{places}f}"
    return text if _lang == "en" else text.replace(".", ",")


def _fmt_duration(sec: float) -> str:
    """45 s · 2 min 10 s · 14 min · 1 h 05 min — nad minutu po 5 s, ať údaj neposkakuje."""
    sec = max(1, round(sec))
    if sec < 60:
        return f"{sec} s"
    if sec < 600:
        sec = round(sec / 5) * 5
        minutes, rest = divmod(sec, 60)
        return f"{minutes} min {rest:02d} s" if rest else f"{minutes} min"
    minutes = round(sec / 60)
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d} min"


class _StepNumber(tk.Canvas):
    """Číslo kroku v kolečku (CTkLabel by se podle textu protáhl do elipsy)."""

    SIZE = 28

    def __init__(self, parent, text: str, active: bool):
        super().__init__(parent, width=self.SIZE, height=self.SIZE, bg=PAPER,
                         highlightthickness=0, bd=0)
        self._oval = self.create_oval(1, 1, self.SIZE - 1, self.SIZE - 1, outline="")
        self._text = self.create_text(self.SIZE / 2, self.SIZE / 2, text=text,
                                      font=ctk.CTkFont(size=13, weight="bold"))
        self.set(text, PRIMARY if active else PAPER_RULE, "#FFFFFF" if active else INK_SOFT)

    def set(self, text: str, fill: str, color: str):
        self.itemconfigure(self._oval, fill=fill)
        self.itemconfigure(self._text, text=text, fill=color)


# ── Hlavní aplikace ───────────────────────────────────────────────────────────

POLL_MS = 50   # ~20 fps — plynulé UI bez zahlcení Tk fronty
ANIM_MS = 30   # animace běží jen, když se něco opravdu hýbe
HIDDEN_POLL_MS = 250   # okno zakryté dokumentem se nemusí kreslit tak často
CLEANUP_MS = 5000      # jak často uklidit paměť, viz _collect_garbage


class DocsWriterApp(ctk.CTk):

    def __init__(self):
        gc.disable()                    # uklízí jen _collect_garbage
        super().__init__()
        self.title("Docs Writer")
        self.minsize(900, 600)
        self.configure(fg_color=DESK)

        self.engine       = TypingEngine()
        self._run_text    = ""          # text běžícího / zastaveného běhu
        self._ink_pos     = 0           # kam až je text na listu „napsaný“
        self._left        = TextStats() # co ještě zbývá (pro odhad času)
        self._resume_at   = 0           # odkud jde pokračovat po zastavení
        self._last_target = None        # aplikace posledního běhu
        self._last_result = None
        self._badge_cache = None
        self._controls_cache = None
        self._status_cache = None
        self._tut_win     = None
        self._lic_win     = None
        self._settings_win = None
        self._ui_queue    = queue.SimpleQueue()
        self._closing     = False
        self._count_after = None
        self._save_after  = None
        self._toast_after = None
        self._native_window = None
        self._drag_origin = None
        self._asked_permission = False
        self._donate_asked = False      # prosba o příspěvek je právě na ploše

        # Animační stav pro plynulé přechody
        self._visual_progress = 0.0
        self._target_progress = 0.0
        self._pulse_phase     = 0.0
        self._animating       = False

        # Uložené nastavení (jazyk, zkratky, styl psaní, okno)
        global _lang
        self._settings = _load_settings()
        saved_lang = self._settings.get("language")
        _lang = saved_lang if saved_lang in LANGUAGES else _system_language()
        self._hk = {"toggle": DEFAULT_HOTKEY_TOGGLE, "stop": DEFAULT_HOTKEY_STOP}
        for which in ("toggle", "stop"):
            saved = self._settings.get(f"hotkey_{which}")
            if isinstance(saved, str) and _valid_hotkey(saved):
                self._hk[which] = saved
        if _hotkeys_collide(self._hk["toggle"], self._hk["stop"]):
            self._hk = {"toggle": DEFAULT_HOTKEY_TOGGLE, "stop": DEFAULT_HOTKEY_STOP}
        self._recording_which = None
        self._key_monitor = None
        self._update = self._known_update()

        e = self.engine
        for key, limits in STYLE_LIMITS.items():
            value = _number(self._settings.get(key), *limits)
            setattr(e, key, int(value) if isinstance(limits[2], int) else float(value))
        if isinstance(self._settings.get("rev_breaks"), bool):
            e.rev_breaks = self._settings["rev_breaks"]
        e.soft_newline = self._settings.get("soft_newline") is True
        if not isinstance(self._settings.get("sections"), dict):
            self._settings["sections"] = {}

        self._restore_window()
        self._trusted = _accessibility_ok()
        self._remember_trust()
        self._panel = RunPanel(self._toggle_pause, self.engine.request_stop)
        self._build_ui()

        # Zkratky fungují, i když je fokus v cílové aplikaci
        self._hotkeys = None
        self._start_hotkeys()
        self._layout_id = None
        self.after(2000, self._refresh_permissions)
        self.after(100, self._drain_ui_queue)
        self.after(CLEANUP_MS, self._collect_garbage)
        self.after(4000, self._auto_update)
        # Nativní změna rámu musí proběhnout z Cocoa run loop, nikoli uvnitř
        # Python callbacku Tk (ten při vnořeném resize ztrácí stav GIL).
        _on_main(self._style_native_window)

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        # Bez vlastních příkazů by ⌘Q ukončilo proces mimo _on_close a klik na
        # ikonu v Docku by minimalizované okno nevrátil.
        self.createcommand("::tk::mac::Quit", self._on_close)
        self.createcommand("::tk::mac::ReopenApplication", self._reopen)
        self.createcommand("::tk::mac::ShowPreferences", self._open_settings)
        self.createcommand("::tk::mac::ShowHelp", self._open_tutorial)

    def report_callback_exception(self, exc, val, tb):
        logging.error("Unhandled exception in Tk callback", exc_info=(exc, val, tb))

    def _collect_garbage(self):
        """Uklidí paměť tady, kde se na Tk sahat smí.

        Písma a proměnné Tk po sobě mažou i v Tcl. Kdyby je Python uklidil sám
        od sebe uprostřed volání z macOS (panel, zkratka, časovač), zavolal by
        Tk zevnitř jeho vlastní smyčky, přišel o stav vlákna a proces by spadl.
        Automatický úklid je proto vypnutý."""
        gc.collect()
        self.after(CLEANUP_MS, self._collect_garbage)

    # ── Ukládání nastavení ───────────────────────────────────────────────────

    def _set_setting(self, key: str, value):
        """Zapamatuje volbu; na disk jde až po chvíli klidu (slider jich pošle desítky)."""
        self._settings[key] = value
        if self._save_after is not None:
            self.after_cancel(self._save_after)
        self._save_after = self.after(400, self._flush_settings)

    def _flush_settings(self):
        if self._save_after is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._save_after)
            self._save_after = None
        _save_settings(self._settings)

    def _update_setting(self, key: str, value):
        """Parametr stylu psaní: platí hned, i za běhu."""
        setattr(self.engine, key, value)
        self._set_setting(key, value)
        self._show_estimate()

    # ── Nativní okno bez samostatného titulkového pruhu ───────────────────────

    def _restore_window(self):
        size, position = "1120x720", ""
        saved = re.fullmatch(r"(\d{3,5})x(\d{3,5})\+(-?\d+)\+(-?\d+)",
                             str(self._settings.get("window", "")))
        if saved:
            w, h, x, y = map(int, saved.groups())
            if self._on_some_screen(x, y, w):
                position = f"+{x}+{y}"
            else:                          # velký monitor je odpojený
                w = min(w, self.winfo_screenwidth())
                h = min(h, self.winfo_screenheight() - 80)
            size = f"{max(900, w)}x{max(600, h)}"
        self.geometry(size + position)

    @staticmethod
    def _on_some_screen(x: int, y: int, width: int) -> bool:
        """Záhlaví uložené polohy musí být vidět (odpojený monitor)."""
        try:
            from AppKit import NSScreen
            screens = [s.frame() for s in NSScreen.screens()]
            top = screens[0].size.height          # Cocoa počítá y odspodu
            cx, cy = x + width / 2, top - (y + 20)
            return any(f.origin.x <= cx <= f.origin.x + f.size.width
                       and f.origin.y <= cy <= f.origin.y + f.size.height for f in screens)
        except Exception:
            return False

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

    @staticmethod
    def _style_toplevel(title: str, color: str, dark: bool):
        """Vedlejší okno: titulek splyne s obsahem místo šedého pruhu."""
        def style():
            from AppKit import NSApplication, NSAppearance
            for window in NSApplication.sharedApplication().windows():
                if window.title() == title:
                    window.setAppearance_(NSAppearance.appearanceNamed_(
                        "NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua"))
                    window.setTitlebarAppearsTransparent_(True)
                    window.setBackgroundColor_(_ns_color(color))
        _on_main(style)

    def _center_on_main(self, win, width: int, height: int):
        x = self.winfo_x() + (self.winfo_width() - width) // 2
        y = self.winfo_y() + max(0, (self.winfo_height() - height) // 3)
        win.geometry(f"{width}x{height}+{x}+{y}")

    def _bind_window_drag(self, widget):
        widget.bind("<ButtonPress-1>", self._begin_window_drag, add="+")
        widget.bind("<B1-Motion>", self._drag_window, add="+")
        widget.bind("<ButtonRelease-1>", self._end_window_drag, add="+")
        widget.bind("<Double-Button-1>", self._title_double_click, add="+")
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

    def _title_double_click(self, _event=None):
        """Dvojklik na záhlaví dělá totéž co v ostatních oknech macOS."""
        self._drag_origin = None
        action = None
        with contextlib.suppress(Exception):
            from Foundation import NSUserDefaults
            action = NSUserDefaults.standardUserDefaults().stringForKey_("AppleActionOnDoubleClick")
        if action == "Minimize":
            self.iconify()
        elif action != "None":
            self.state("normal" if self.state() == "zoomed" else "zoomed")

    def _reopen(self):
        self.deiconify()
        self.lift()

    # ── Nabídka v horní liště ────────────────────────────────────────────────

    def _build_menu(self):
        bar = tk.Menu(self, tearoff=0)

        app_menu = tk.Menu(bar, name="apple", tearoff=0)
        app_menu.add_command(label=tr("menu_about"),
                             command=lambda: self.tk.call("::tk::mac::standardAboutPanel"))
        app_menu.add_command(label=tr("btn_updates") + "…", command=self._check_updates_visibly)
        if DONATE_URL:
            app_menu.add_command(label=tr("menu_donate"), command=self._donate)
        app_menu.add_separator()
        bar.add_cascade(menu=app_menu)

        file_menu = tk.Menu(bar, tearoff=0)
        file_menu.add_command(label=tr("menu_new"), accelerator="Command-N",
                              command=self._clear_text)
        file_menu.add_separator()
        file_menu.add_command(label=tr("menu_close"), accelerator="Command-W",
                              command=self._close_front_window)
        bar.add_cascade(label=tr("menu_file"), menu=file_menu)

        edit_menu = tk.Menu(bar, tearoff=0)
        for key, accelerator, event in (("menu_undo", "Command-Z", "<<Undo>>"),
                                        ("menu_redo", "Command-Shift-Z", "<<Redo>>"),
                                        (None, None, None),
                                        ("menu_cut", "Command-X", "<<Cut>>"),
                                        ("menu_copy", "Command-C", "<<Copy>>"),
                                        ("menu_paste", "Command-V", "<<Paste>>"),
                                        ("menu_select_all", "Command-A", "<<SelectAll>>")):
            if key is None:
                edit_menu.add_separator()
            else:
                edit_menu.add_command(label=tr(key), accelerator=accelerator,
                                      command=lambda ev=event: self._edit_command(ev))
        bar.add_cascade(label=tr("menu_edit"), menu=edit_menu)

        run_menu = tk.Menu(bar, tearoff=0)
        run_menu.add_command(label=tr("menu_run_toggle"), accelerator="Command-Return",
                             command=self._on_toggle)
        run_menu.add_command(label=tr("btn_stop"), accelerator="Command-.",
                             command=self._on_stop)
        run_menu.add_command(label=tr("btn_restart"),
                             command=lambda: self._on_start(restart=True))
        bar.add_cascade(label=tr("menu_run"), menu=run_menu)

        bar.add_cascade(label=tr("menu_window"), menu=tk.Menu(bar, name="window", tearoff=0))
        bar.add_cascade(label=tr("menu_help"), menu=tk.Menu(bar, name="help", tearoff=0))

        self.configure(menu=bar)
        self._menu = bar
        _on_main(self._localize_app_menu)

    @staticmethod
    def _localize_app_menu():
        """Položky, které do nabídky aplikace přidává Tk, umí jen anglicky."""
        from AppKit import NSApplication
        main = NSApplication.sharedApplication().mainMenu()
        if main is None or main.numberOfItems() == 0 or main.itemAtIndex_(0).submenu() is None:
            return
        titles = {"hide:": "menu_hide", "hideOtherApplications:": "menu_hide_others",
                  "unhideAllApplications:": "menu_show_all", "terminate:": "menu_quit",
                  "orderFrontStandardAboutPanel:": "menu_about"}
        for item in main.itemAtIndex_(0).submenu().itemArray():
            action = str(item.action() or "")
            if action in titles:
                item.setTitle_(tr(titles[action]))
            elif item.keyEquivalent() == ",":
                item.setTitle_(tr("menu_settings"))
            elif item.keyEquivalent() == "q":
                item.setTitle_(tr("menu_quit"))
            elif item.title() == "Services":
                item.setTitle_(tr("menu_services"))

    def _edit_command(self, event: str):
        widget = self.focus_get() or self._tb
        if event == "<<Paste>>" and widget is self._tb:
            self._paste_text()
        else:
            widget.event_generate(event)

    def _close_front_window(self):
        front = self.focus_get()
        for name in ("_settings_win", "_tut_win", "_lic_win"):
            win = getattr(self, name)
            if (win is not None and win.winfo_exists()
                    and front is not None and front.winfo_toplevel() is win):
                win.destroy()
                return
        self._on_close()

    # ── Globální zkratky ─────────────────────────────────────────────────────

    def _start_hotkeys(self):
        """Start/pauza platí pořád, Stop jen během psaní — jinak by ESC
        přestal fungovat ve všech ostatních aplikacích."""
        try:
            if self._hotkeys is None:
                self._hotkeys = GlobalHotkeys(self._hotkey_pressed)
            self._toggle_registered = self._hotkeys.set("toggle", self._hk["toggle"])
            if self.engine.busy:
                self._hotkeys.set("stop", self._hk["stop"])
            else:
                self._hotkeys.clear("stop")
        except Exception:
            logging.exception("Global shortcuts unavailable")
            self._toggle_registered = False

    def _hotkey_pressed(self, action: str):
        # Volá macOS uprostřed smyčky Tk: jen vlajky enginu a fronta, nikdy Tk.
        if action == "stop":
            self.engine.request_stop()
        elif self.engine.busy:
            self._toggle_pause()
        else:
            self._ui_queue.put(self._start_from_hotkey)

    def _toggle_pause(self):
        """Pauza / pokračování odkudkoliv (zkratka, panel, tlačítko). Při
        pokračování vrátí dopředu dokument, do kterého se píše. Nesahá na Tk."""
        if not self.engine.busy:
            return
        target = self.engine.target
        paused = self.engine.toggle_pause()
        if not paused and target is not None:
            front = _front_app()
            if front is None or front[0] != target:
                _on_main(lambda: _activate_app(target))

    def _start_from_hotkey(self):
        if not self._get_text().strip():
            self.bell()
            self._toast(tr("toast_no_text"))
            self._panel_message(tr("toast_no_text"), tr("panel_no_text_sub"), "doc")
            return
        if not _accessibility_ok():
            self._panel_message(tr("badge_perm"), tr("panel_perm_sub"), "lock.fill")
        self._on_start()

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
        if not self._closing:
            self.after(100, self._drain_ui_queue)

    def _capture_hotkey(self, which: str):
        """Po kliknutí na tlačítko zkratky nahraje další stisknutou kombinaci.
        Druhé kliknutí nahrávání zruší."""
        if self.engine.busy:
            return
        if self._recording_which is not None:
            again = self._recording_which == which
            self._end_capture()
            if again:
                return
        from AppKit import NSEvent, NSEventMaskKeyDown
        self._recording_which = which
        self._hk_message("")
        self._hk_btns[which].configure(text=tr("hk_press"), fg_color=PRIMARY)
        if self._hotkeys is not None:      # ať jde znovu nahrát i současná zkratka
            self._hotkeys.clear("toggle")

        def on_key(event):
            try:
                spec = _spec_from_event(event.keyCode(), event.modifierFlags())
                if spec:
                    self._ui_queue.put(lambda: self._apply_hotkey(which, spec))
            except Exception:
                logging.exception("Shortcut could not be read")
            return None                    # klávesa se dál nedostane

        # Jen klávesy poslané tomuhle oknu — žádný odposlech systému
        self._key_monitor = NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            NSEventMaskKeyDown, on_key)
        self.after(10000, lambda: self._capture_timeout(which))

    def _capture_timeout(self, which: str):
        if self._recording_which == which:
            self._end_capture()

    def _end_capture(self):
        if self._key_monitor is not None:
            from AppKit import NSEvent
            NSEvent.removeMonitor_(self._key_monitor)
            self._key_monitor = None
        self._recording_which = None
        self._start_hotkeys()
        self._refresh_hotkey_labels()

    def _apply_hotkey(self, which: str, spec: str):
        if self._recording_which != which:
            return                         # zpožděná druhá klávesa
        previous = self._hk[which]
        other = self._hk["stop" if which == "toggle" else "toggle"]
        problem = None
        if not _valid_hotkey(spec):
            problem = tr("hk_invalid")
        elif _reserved_hotkey(spec):
            problem = tr("hk_reserved")
        elif _hotkeys_collide(spec, other):
            problem = tr("hk_same")
        elif self._hotkeys is not None:
            # Zkušební registrace pozná kombinaci, kterou už drží někdo jiný
            if self._hotkeys.set("probe", spec):
                self._hotkeys.clear("probe")
            else:
                problem = tr("hk_taken").format(hk=_hotkey_label(spec))
        self._hk[which] = previous if problem else spec
        self._end_capture()
        if problem:
            self._hk_message(problem)
        else:
            self._set_setting(f"hotkey_{which}", spec)

    def _hk_message(self, text: str):
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._hk_note.configure(text=text or tr("hk_hint"),
                                    text_color=WARN if text else T_TER)

    def _refresh_hotkey_labels(self):
        self._controls_cache = None
        self._sync_controls()
        self._hint_lbl.configure(text=tr("hint_bar").format(
            toggle=_hotkey_label(self._hk["toggle"]), stop=_hotkey_label(self._hk["stop"])))
        if self._settings_win is not None and self._settings_win.winfo_exists():
            for which, btn in self._hk_btns.items():
                btn.configure(text=_hotkey_label(self._hk[which]), fg_color=CONTROL)

    # ── Oprávnění ────────────────────────────────────────────────────────────

    def _refresh_permissions(self):
        if self._closing:
            return
        try:
            trusted = _accessibility_ok()
            if trusted != self._trusted:
                self._trusted = trusted
                self._remember_trust()
                self._sync_permission()
                if not trusted and self.engine.busy and not self.engine.paused:
                    self.engine.toggle_pause()     # klávesy by mizely do prázdna
            # Po přepnutí rozložení klávesnice leží znak zkratky na jiné klávese
            if self._recording_which is None and self._hotkeys is not None:
                keycode = _keycode_for(_split_hotkey(self._hk["toggle"])[1])
                if self._layout_id not in (None, keycode):
                    self._start_hotkeys()
                self._layout_id = keycode
        except Exception:
            logging.exception("Permission refresh failed")
        finally:
            if not self._closing:
                self.after(2000, self._refresh_permissions)

    def _remember_trust(self):
        if self._trusted and self._settings.get("trusted_version") != APP_VERSION:
            self._set_setting("trusted_version", APP_VERSION)

    def _permission_lost(self) -> bool:
        """Oprávnění fungovalo v jiné verzi — macOS ho po aktualizaci zrušil."""
        known = self._settings.get("trusted_version")
        return not self._trusted and bool(known) and known != APP_VERSION

    def _sync_permission(self):
        """Stav oprávnění na listu, v panelu i v návodu na prázdném listu."""
        ok = self._trusted
        self._acc_dot.configure(text_color=SUCCESS if ok else WARN)
        self._acc_label.configure(text=tr("acc_on" if ok else "acc_off"))
        guide = self._page_empty() and not (ok and self._settings.get("onboarded") is True)
        note = not ok and not guide
        lost = self._permission_lost()

        self._perm_note_lbl.configure(text=tr("perm_lost" if lost else "perm_note"))
        self._perm_note.grid() if note else self._perm_note.grid_remove()
        self._sync_donation()              # chybějící oprávnění má na místě přednost

        number, title, sub, button = self._guide_perm
        number.set("✓" if ok else "1", GUIDE_DONE if ok else PRIMARY, "#FFFFFF")
        title.configure(text=tr("guide_perm_done" if ok else "guide_perm"),
                        text_color=INK_SOFT if ok else INK)
        sub.configure(text=tr("perm_lost" if lost else "guide_perm_sub"))
        if ok:
            sub.grid_remove()
            button.grid_remove()
        else:
            sub.grid()
            button.grid()
        self._guide_text_num.set("2", PRIMARY if ok else PAPER_RULE,
                                 "#FFFFFF" if ok else INK_SOFT)
        if ok and self._badge_cache == (tr("badge_perm"), WARN):
            self._badge_set(tr("badge_stopped" if self._resume_at else "badge_ready"), T_TER)
        if guide != self._guide_visible:
            self._guide_visible = guide
            if guide:
                self._place_overlays()
            else:
                self._guide.place_forget()

    def _request_permission(self):
        if self._asked_permission:
            self._open_permissions()
            return
        self._asked_permission = True
        if not _accessibility_ok():
            # V seznamu může být zapnutá starší verze. Přepínač pak svítí, ale
            # platí jen pro její podpis, proto začít vždy s čistým záznamem.
            _reset_own_permission()
        _accessibility_ok(prompt=True)     # systémové okno s cestou do nastavení

    def _open_permissions(self):
        url = "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"

        def open_pane():
            from AppKit import NSWorkspace
            from Foundation import NSURL
            NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(url))
        _on_main(open_pane)

    # ── Animace ──────────────────────────────────────────────────────────────

    def _animate(self):
        """Rozběhne animaci; sama se zastaví, když není co hýbat."""
        if not self._animating and not self._closing:
            self._animating = True
            self.after(ANIM_MS, self._anim_tick)

    def _anim_tick(self):
        self._animating = False
        if self._closing:
            return
        again = False

        # 1. Plynulý dojezd linky průběhu na listu
        delta = self._target_progress - self._visual_progress
        if delta:
            self._visual_progress = (self._target_progress if abs(delta) < 0.0015
                                     else self._visual_progress + delta * 0.22)
            self._set_progress_line(self._visual_progress)
            again = self._visual_progress != self._target_progress

        self._pulse_phase = (self._pulse_phase + 0.12) % (2 * math.pi)
        pulse = (math.sin(self._pulse_phase) + 1.0) / 2.0  # 0.0 -> 1.0

        # 2. Kurzor bliká, jen když se zrovna nepíše; odpočet jemně pulzuje
        st = self.engine.status
        if st in ("break", "paused", "waiting"):
            self._caret_tick = (self._caret_tick + 1) % 34   # ~1 s cyklus
            if self._caret_tick in (0, 17):
                self._caret.configure(bg=PAPER if self._caret_tick else PRIMARY)
            again = True
        elif self._caret_tick:
            self._caret_tick = 0
            self._caret.configure(bg=PRIMARY)
        if self._cd_frame.winfo_ismapped():
            self._cd_frame.configure(border_color=_lerp_color(PAPER_RULE, LOGO_BLUE, pulse))
            again = True

        if again:
            self._animate()

    # ── Stavba rozhraní a jazyk ──────────────────────────────────────────────

    def _build_ui(self):
        self._layout()
        self._build_sidebar()
        self._build_main()
        self._build_menu()
        self._sync_text()
        self._sync_permission()
        self._sync_controls()
        self._render_update()

    def _on_language(self, display_name: str):
        global _lang
        code = {v: k for k, v in LANGUAGES.items()}.get(display_name, _lang)
        if code == _lang:
            return
        if self.engine.busy:   # za běhu se UI nepřestavuje
            self._lang_menu.set(LANGUAGES[_lang])
            return
        _lang = code
        self._set_setting("language", code)
        self._rebuild_ui()

    def _rebuild_ui(self):
        """Zahodí a znovu postaví všechny widgety v aktuálním jazyce."""
        src = self._get_text()
        result, resume_at, progress = self._last_result, self._resume_at, self._target_progress
        settings_at = None
        if self._settings_win is not None and self._settings_win.winfo_exists():
            settings_at = f"+{self._settings_win.winfo_x()}+{self._settings_win.winfo_y()}"
        if self._recording_which is not None:
            self._end_capture()
        for after_id in (self._count_after, self._toast_after):
            if after_id is not None:
                self.after_cancel(after_id)
        self._count_after = self._toast_after = None
        for win in (self._tut_win, self._lic_win, self._settings_win):
            if win is not None and win.winfo_exists():
                win.destroy()
        self._tut_win = self._lic_win = self._settings_win = None
        self._badge_cache = self._controls_cache = self._status_cache = None
        self._panel.close()
        self._panel = RunPanel(self._toggle_pause, self.engine.request_stop)
        for w in self.winfo_children():
            w.destroy()
        self._last_result, self._resume_at = None, 0
        self._build_ui()
        if src:
            self._tb.insert("1.0", src)
            self._tb.edit_reset()            # vložení není krok, který jde vrátit
            self._tb.edit_modified(False)    # nevyvolat reset běhu z <<Modified>>
            self._sync_text()
            self._sync_permission()
        if result is not None:
            # Stav posledního běhu přežije přestavbu (zastaveno v půlce = zbytek tužkou)
            self._resume_at = resume_at
            if resume_at:
                self._tb.tag_add("pending", f"1.0+{resume_at}c", "end")
            self._target_progress = self._visual_progress = progress
            self._set_progress_line(progress)
            self._show_result(result)
        if settings_at is not None:
            self._open_settings()
            self._settings_win.geometry(settings_at)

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

    # ── Boční panel: jak se má psát ──────────────────────────────────────────

    def _build_sidebar(self):
        sb = self._sb

        # Značka; 40 px nahoře patří semaforu macOS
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

        # ── Pevná spodní část: nová verze, nastavení, návod, oprávnění ──
        acc = ctk.CTkFrame(sb, fg_color="transparent", cursor="pointinghand")
        acc.pack(side="bottom", fill="x", padx=22, pady=(4, 14))
        self._acc_dot = ctk.CTkLabel(acc, text="●", text_color=T_TER,
                                     font=ctk.CTkFont(size=10))
        self._acc_dot.pack(side="left")
        self._acc_label = ctk.CTkLabel(acc, text=tr("permissions_checking"),
                                       font=ctk.CTkFont(size=12), text_color=T_SEC)
        self._acc_label.pack(side="left", padx=(7, 0))
        for w in (acc, self._acc_dot, self._acc_label):
            w.bind("<Button-1>", lambda _e: self._open_permissions(), add="+")

        links = ctk.CTkFrame(sb, fg_color="transparent")
        links.pack(side="bottom", fill="x", padx=10)
        self._upd_pill = ctk.CTkButton(links, text="", height=32, corner_radius=8,
                                       fg_color=PAPER, hover_color="#FFFFFF", text_color=INK,
                                       font=ctk.CTkFont(size=13, weight="bold"),
                                       command=self._open_update)
        self._settings_link = self._side_link(links, tr("btn_settings"), self._open_settings)
        self._settings_link.pack(fill="x")
        ctk.CTkLabel(self._settings_link, text="⌘,", font=ctk.CTkFont(size=12), text_color=T_TER,
                     width=20).place(relx=1.0, x=-12, rely=0.5, anchor="e")
        self._side_link(links, tr("btn_tutorial"), self._open_tutorial).pack(fill="x", pady=(2, 0))
        ctk.CTkFrame(sb, height=1, corner_radius=0, fg_color=SPINE_LINE).pack(
            side="bottom", fill="x", padx=18, pady=(6, 8))

        # Posuvná část s nastavením stylu
        sc = ctk.CTkScrollableFrame(sb, fg_color="transparent",
                                    scrollbar_button_color=CONTROL,
                                    scrollbar_button_hover_color=CONTROL_HOVER)
        sc.pack(fill="both", expand=True)
        self._auto_hide_scrollbar(sc)

        e = self.engine
        self._sliders = {}

        s_speed = self._section(sc, "speed", tr("sec_speed"), True)
        self._style_slider(s_speed, "wpm", tr("sl_wpm"), 1, 1, lambda v: f"{round(v)} WPM")

        s_style = self._section(sc, "style", tr("sec_style"), True)
        self._style_slider(s_style, "jitter", tr("sl_jitter"), 5, 100,
                           lambda v: f"{round(v)} %")
        self._style_slider(s_style, "sentence_pause", tr("sl_sentence"), 5, 100,
                           lambda v: f"{_decimal(v / 100, 2 if round(v) % 10 else 1)} s"
                           if v else tr("off"))
        self._style_slider(s_style, "thinking_chance", tr("sl_thinking"), 1, 100,
                           lambda v: f"{round(v)} %" if v else tr("off"))
        self._style_slider(s_style, "typo_chance", tr("sl_typos"), 0.5, 100,
                           lambda v: f"{_decimal(v)} %" if v else tr("off"))
        self._reset_btn = ctk.CTkButton(
            s_style, text=tr("style_reset"), height=24, width=20, corner_radius=6,
            fg_color="transparent", hover_color=CONTROL, text_color=LIVE,
            font=ctk.CTkFont(size=12), command=self._reset_style)

        s_hist = self._section(sc, "history", tr("sec_history"), False)
        rev_row = ctk.CTkFrame(s_hist, fg_color="transparent")
        rev_row.pack(fill="x", padx=SIDE_PAD, pady=(0, 2))
        ctk.CTkLabel(rev_row, text=tr("rev_breaks"),
                     font=ctk.CTkFont(size=12), text_color=T_SEC).pack(side="left")
        self._rev_sw = self._switch(rev_row, e.rev_breaks,
                                    lambda on: self._update_setting("rev_breaks", on))
        self._rev_sw.pack(side="right")
        ctk.CTkLabel(s_hist, text=tr("rev_hint"),
                     font=ctk.CTkFont(size=11), text_color=T_TER,
                     wraplength=196, justify="left").pack(anchor="w", padx=SIDE_PAD, pady=(0, 8))
        self._style_slider(s_hist, "rev_interval", tr("sl_rev_every"), 5, 1,
                           lambda v: f"{round(v)} s")
        self._sync_reset()

    @staticmethod
    def _side_link(parent, text: str, command) -> ctk.CTkButton:
        return ctk.CTkButton(parent, text=text, height=30, corner_radius=7,
                             fg_color="transparent", hover_color=CONTROL,
                             text_color=T_PRI, anchor="w",
                             font=ctk.CTkFont(size=13), command=command)

    @staticmethod
    def _switch(parent, value: bool, on_change) -> ctk.CTkSwitch:
        sw = ctk.CTkSwitch(parent, text="", width=40, onvalue=True, offvalue=False,
                           fg_color=TRACK, progress_color=LOGO_BLUE,
                           button_color=PAPER, button_hover_color="#FFFFFF")
        sw.select() if value else sw.deselect()
        sw.configure(command=lambda: on_change(bool(sw.get())))
        return sw

    @staticmethod
    def _auto_hide_scrollbar(frame: ctk.CTkScrollableFrame):
        """Posuvník je vidět, jen když je co posouvat (jako v macOS)."""
        canvas, bar = frame._parent_canvas, frame._scrollbar

        def sync(_event=None):
            if not canvas.winfo_exists():
                return
            fits = frame.winfo_reqheight() <= canvas.winfo_height()
            if fits and bar.winfo_manager():
                bar.grid_remove()
                canvas.yview_moveto(0)
            elif not fits and not bar.winfo_manager():
                bar.grid()
        for widget in (frame, canvas):
            widget.bind("<Configure>", lambda _e: frame.after_idle(sync), add="+")

    def _section(self, parent, key: str, title: str, default_open: bool) -> ctk.CTkFrame:
        """Sbalitelná skupina nastavení; stav se pamatuje v settings.json."""
        opened = bool(self._settings["sections"].get(key, default_open))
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
            self._settings["sections"][key] = now_open
            self._set_setting("sections", self._settings["sections"])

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

    def _style_slider(self, parent, key: str, title: str, step: float, scale: int, fmt):
        """Posuvník jednoho parametru enginu. `scale` převádí na zobrazené jednotky.
        Po kliknutí nebo Tabem jde jemně doladit šipkami (⇧ = po deseti krocích)."""
        lo, hi, default = STYLE_LIMITS[key]
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(fill="x", padx=SIDE_PAD, pady=(2, 8))

        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x")
        ctk.CTkLabel(row, text=title, height=18, font=ctk.CTkFont(size=12),
                     text_color=T_SEC).pack(side="left")
        val = ctk.CTkLabel(row, height=18, font=ctk.CTkFont(size=12, weight="bold"),
                           text_color=T_PRI)
        val.pack(side="right")

        slider = ctk.CTkSlider(box, from_=lo * scale, to=hi * scale,
                               number_of_steps=round((hi - lo) * scale / step),
                               fg_color=TRACK, progress_color=LOGO_BLUE,
                               button_color=PAPER, button_hover_color="#FFFFFF",
                               height=14, border_width=5)
        # Dráha slideru je uvnitř odsazená — vyrovnat ji s popiskem
        slider.pack(fill="x", pady=(4, 0))

        def show(shown):
            shown = min(hi * scale, max(lo * scale, round(shown / step) * step))
            val.configure(text=fmt(shown))
            slider.set(shown)
            return shown

        def apply(shown):
            value = show(shown) / scale
            self._update_setting(key, round(value) if isinstance(default, int) else round(value, 4))
            self._sync_reset()

        def nudge(direction):
            def handler(event):
                steps = 10 if event.state & 0x1 else 1
                apply(slider.get() + direction * steps * step)
                return "break"
            return handler

        show(getattr(self.engine, key) * scale)
        slider.configure(command=apply)
        canvas = slider._canvas
        canvas.configure(takefocus=1)
        canvas.bind("<Button-1>", lambda _e: canvas.focus_set(), add="+")
        for keysym, direction in (("Left", -1), ("Down", -1), ("Right", 1), ("Up", 1)):
            canvas.bind(f"<{keysym}>", nudge(direction))
            canvas.bind(f"<Shift-{keysym}>", nudge(direction))
        canvas.bind("<FocusIn>", lambda _e: slider.configure(button_color="#FFFFFF",
                                                             fg_color=EDGE), add="+")
        canvas.bind("<FocusOut>", lambda _e: slider.configure(button_color=PAPER,
                                                              fg_color=TRACK), add="+")
        self._sliders[key] = (slider, lambda: show(getattr(self.engine, key) * scale))

    _STYLE_GROUP = ("jitter", "sentence_pause", "thinking_chance", "typo_chance")

    def _reset_style(self):
        for key in self._STYLE_GROUP:
            self._update_setting(key, STYLE_LIMITS[key][2])
            self._sliders[key][1]()
        self._sync_reset()

    def _sync_reset(self):
        """„Obnovit výchozí“ se ukáže, jen když je co vracet."""
        changed = any(abs(getattr(self.engine, k) - STYLE_LIMITS[k][2]) > 1e-6
                      for k in self._STYLE_GROUP)
        if changed and not self._reset_btn.winfo_manager():
            self._reset_btn.pack(anchor="w", padx=SIDE_PAD - 7, pady=(0, 2))
        elif not changed and self._reset_btn.winfo_manager():
            self._reset_btn.pack_forget()

    # ── Hlavní oblast: tichá podložka s listem papíru ─────────────────────────

    def _build_main(self):
        m = self._mn
        self._paste_primary = None
        self._guide_visible = False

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
        tb.bind("<Double-Button-1>", self._title_double_click, add="+")

        tb_r = ctk.CTkFrame(tb, fg_color="transparent")
        tb_r.pack(side="right", padx=28, pady=(24, 12))
        self._start_btn = ctk.CTkButton(tb_r, text="",
                                        width=160, height=36, corner_radius=9,
                                        fg_color=CONTROL, hover_color=PRIMARY_HOVER,
                                        text_color="#FFFFFF", text_color_disabled="#7480A8",
                                        font=ctk.CTkFont(size=13, weight="bold"),
                                        command=self._on_toggle)
        self._start_btn.pack(side="right")
        # Druhé tlačítko je vidět, jen když má co dělat: Stop, nebo Od začátku
        self._second_btn = ctk.CTkButton(tb_r, text="", width=96, height=36, corner_radius=9,
                                         fg_color="transparent", hover_color=CONTROL,
                                         border_width=1, border_color=EDGE,
                                         text_color=T_PRI, font=ctk.CTkFont(size=13),
                                         command=self._on_second)

        # Žlutý lístek s oprávněním — jen dokud chybí
        self._perm_note = ctk.CTkFrame(m, corner_radius=8, fg_color=NOTE)
        self._perm_note.grid(row=1, column=0, sticky="ew", padx=28, pady=(0, 12))
        self._perm_note_lbl = ctk.CTkLabel(self._perm_note, text=tr("perm_note"),
                                           font=ctk.CTkFont(size=13), text_color=NOTE_INK,
                                           anchor="w", justify="left")
        self._perm_note_lbl.pack(side="left", padx=(16, 8), pady=10)
        ctk.CTkButton(self._perm_note, text=tr("perm_allow"), height=28, width=96,
                      corner_radius=7, fg_color=NOTE_BUTTON, hover_color=NOTE_HOVER,
                      text_color=NOTE_INK, font=ctk.CTkFont(size=12, weight="bold"),
                      command=self._request_permission).pack(side="right", padx=10)
        self._perm_note.grid_remove()

        # Prosba o příspěvek: na stejném místě, ale klidná. Není to upozornění.
        self._donate_note = ctk.CTkFrame(m, corner_radius=8, fg_color=CONTROL)
        self._donate_note.grid(row=1, column=0, sticky="ew", padx=28, pady=(0, 12))
        for key, command, look in (
                ("btn_donate", self._donate, {"fg_color": EDGE, "hover_color": PRIMARY}),
                ("btn_no_thanks", self._answer_donation,
                 {"fg_color": "transparent", "hover_color": CONTROL_HOVER})):
            ctk.CTkButton(self._donate_note, text=tr(key), height=28, width=92, corner_radius=7,
                          text_color=T_PRI, font=ctk.CTkFont(size=12, weight="bold"),
                          command=command, **look).pack(
                side="right", padx=(0, 10) if key == "btn_donate" else (0, 4))
        # Text až po tlačítkách: když je málo místa, zalomí se on, ne ona
        self._donate_lbl = ctk.CTkLabel(self._donate_note, text=tr("donate_ask"),
                                        font=ctk.CTkFont(size=13), text_color=T_PRI,
                                        anchor="w", justify="left")
        self._donate_lbl.pack(side="left", padx=(16, 8), pady=10)
        self._donate_note.grid_remove()

        def wrap_notes(_event=None):
            width = m.winfo_width()
            self._perm_note_lbl.configure(wraplength=max(200, width - 56 - 170))
            self._donate_lbl.configure(wraplength=max(200, width - 56 - 250))
        m.bind("<Configure>", wrap_notes, add="+")
        wrap_notes()                       # plocha už velikost má, událost by nepřišla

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
                                   wrap="word", undo=True, autoseparators=True, maxundo=200,
                                   scrollbar_button_color=PAPER_RULE,
                                   scrollbar_button_hover_color="#C6CED8")
        self._src.grid(row=2, column=0, sticky="nsew", padx=(8, 6), pady=(4, 10))
        text = self._tb = self._src._textbox
        text.configure(spacing1=2, spacing2=6, spacing3=12, pady=PAGE_TOP,
                       insertbackground=INK, insertwidth=2,
                       selectbackground="#DDE3FF", selectforeground=INK)
        text.tag_configure("pending", foreground=PENCIL)
        text.tag_configure("fresh", foreground=PRIMARY)
        text.tag_raise("sel")
        self._measure_font = ctk.CTkFont(size=PAGE_FONT_SIZE)
        self._caret = _caret(text)
        self._caret_tick = 0
        self._src.bind("<Configure>", self._fit_page, add="+")
        self._src.bind("<<Modified>>", self._source_modified)
        text.edit_modified(False)

        # Výzva leží nad prázdným listem, není součástí textu: nedá se zkopírovat,
        # smazat ani omylem napsat a nepřekáží diktování a vstupu diakritiky.
        self._placeholder = tk.Label(text, text=tr("ph_src"), fg=PENCIL, bg=PAPER,
                                     font=self._measure_font, bd=0, padx=0, pady=0,
                                     cursor="xterm")
        self._placeholder.bind("<Button-1>", lambda _e: text.focus_set())
        self._build_guide(text)

        # Odpočet — kartička na listu, než se přepneš do dokumentu
        self._cd_frame = ctk.CTkFrame(page, corner_radius=14, fg_color=PAPER,
                                      border_width=1, border_color=PAPER_RULE)
        self._cd_num = ctk.CTkLabel(self._cd_frame, text=str(STARTUP_DELAY),
                                    font=ctk.CTkFont(size=72, weight="bold"),
                                    text_color=PRIMARY)
        self._cd_num.pack(padx=56, pady=(18, 0))
        self._cd_text = ctk.CTkLabel(self._cd_frame, text=tr("cd_switch"),
                                     font=ctk.CTkFont(size=15), text_color=INK_SOFT,
                                     wraplength=300, justify="center")
        self._cd_text.pack(padx=32, pady=(0, 24))

        self._toast_lbl = ctk.CTkLabel(page, text="", height=34, corner_radius=17,
                                       fg_color=INK, text_color=PAPER,
                                       font=ctk.CTkFont(size=13))

        # Stavový řádek pod listem
        sbar = ctk.CTkFrame(m, height=46, corner_radius=0, fg_color=DESK)
        sbar.grid(row=3, column=0, sticky="ew")
        sbar.grid_propagate(False)
        si = ctk.CTkFrame(sbar, fg_color="transparent")
        si.pack(fill="both", expand=True, padx=30)
        self._pct_lbl = ctk.CTkLabel(si, text="", font=ctk.CTkFont(size=12, weight="bold"),
                                     text_color=T_PRI, width=0)
        self._pct_lbl.pack(side="left")
        self._eta_lbl = ctk.CTkLabel(si, text="", font=ctk.CTkFont(size=12), text_color=T_SEC)
        self._eta_lbl.pack(side="left")
        self._hint_lbl = ctk.CTkLabel(
            si, text=tr("hint_bar").format(toggle=_hotkey_label(self._hk["toggle"]),
                                           stop=_hotkey_label(self._hk["stop"])),
            font=ctk.CTkFont(size=12), text_color=T_TER)
        self._hint_lbl.pack(side="right")

    def _build_guide(self, parent):
        """Tři kroky na prázdném listu — první spuštění bez průvodce navíc.
        Zmizí s prvním textem a po prvním dopsaném textu už se nevrátí."""
        box = self._guide = tk.Frame(parent, bg=PAPER, highlightthickness=0, bd=0,
                                     cursor="arrow")
        box.grid_columnconfigure(1, weight=1)

        def step(row, number, title, sub, active):
            num = _StepNumber(box, str(number), active)
            num.grid(row=row * 2, column=0, sticky="nw", padx=(0, 14))
            head = ctk.CTkLabel(box, text=title, height=28, text_color=INK, anchor="w",
                                font=ctk.CTkFont(size=14, weight="bold"))
            head.grid(row=row * 2, column=1, sticky="w")
            desc = ctk.CTkLabel(box, text=sub, text_color=INK_SOFT, anchor="w", justify="left",
                                font=ctk.CTkFont(size=13), wraplength=380, height=18)
            desc.grid(row=row * 2 + 1, column=1, sticky="w", pady=(0, 18))
            return num, head, desc

        allow = ctk.CTkButton(box, text=tr("perm_allow"), width=88, height=30, corner_radius=8,
                              fg_color=PRIMARY, hover_color=PRIMARY_HOVER, text_color="#FFFFFF",
                              font=ctk.CTkFont(size=13, weight="bold"),
                              command=self._request_permission)
        allow.grid(row=0, column=2, rowspan=2, sticky="ne", padx=(24, 0))
        self._guide_perm = (*step(0, 1, tr("guide_perm"), tr("guide_perm_sub"), True), allow)
        self._guide_text_num = step(1, 2, tr("guide_text"), tr("guide_text_sub"), False)[0]
        step(2, 3, tr("guide_start"), tr("guide_start_sub").format(n=STARTUP_DELAY), False)

    def _place_overlays(self):
        """Výzva a návod sedí přesně tam, kde začne text."""
        pad = int(self._tb.cget("padx"))
        if self._page_empty():
            self._placeholder.place(x=pad, y=PAGE_TOP + 2, bordermode="outside")
        else:
            self._placeholder.place_forget()
        if self._guide_visible:
            self._guide.place(x=pad, y=PAGE_TOP + 58, bordermode="outside")

    def _set_progress_line(self, value: float):
        # CTk kreslí i při 0 % kulatou tečku — schovat ji barvou podkladu
        self._prog.configure(progress_color=LOGO_BLUE if value > 0.003 else PAPER_RULE)
        self._prog.set(value)

    def _fit_page(self, event=None):
        """Drží řádky na listu v čitelné délce (okraje rostou se šířkou)."""
        width = event.width if event is not None else self._src.winfo_width()
        measure = self._measure_font.measure("n") * PAGE_MEASURE
        pad = max(36, (width - measure) // 2)
        self._tb.configure(padx=pad)
        self._place_overlays()
        if self.engine.busy:
            self.after_idle(self._place_caret)

    def _place_caret(self):
        """Posadí kurzor hned za poslední napsaný znak."""
        tb = self._tb
        if not self.engine.busy or self.engine.status == "countdown":
            self._caret.place_forget()
            return
        after_glyph = tb.compare("typed", "!=", "1.0") and tb.get("typed-1c") != "\n"
        box = tb.bbox("typed-1c" if after_glyph else "typed")
        if box is None:
            self._caret.place_forget()
            return
        # Text počítá padx/pady do vnitřního okraje — souřadnice bereme zvenku
        x = box[0] + box[2] if after_glyph else box[0]
        self._caret.place(x=x, y=box[1], height=box[3], bordermode="outside")

    def _toast(self, text: str):
        """Krátká zpráva dole na listu."""
        if self._toast_after is not None:
            self.after_cancel(self._toast_after)
        self._toast_lbl.configure(text=f"  {text}  ")
        self._toast_lbl.place(relx=0.5, rely=1.0, y=-22, anchor="s")
        self._toast_lbl.lift()

        def hide():
            self._toast_after = None
            self._toast_lbl.place_forget()
        self._toast_after = self.after(2800, hide)

    # ── Papír: vkládání, prázdný stav a počítadlo ────────────────────────────

    def _get_text(self) -> str:
        return self._tb.get("1.0", "end-1c")

    def _page_empty(self) -> bool:
        return bool(self._tb.compare("end-1c", "==", "1.0"))

    def _paste_text(self):
        if self.engine.busy:
            return
        try:
            text = self.clipboard_get().replace("\x00", "")
        except tk.TclError:
            text = ""
        if not text:
            self._toast(tr("toast_clip"))
            return
        tb = self._tb
        tb.edit_separator()
        if tb.tag_ranges("sel"):           # vložení nahrazuje výběr, jako všude jinde
            tb.delete("sel.first", "sel.last")
        tb.insert("insert", text)
        tb.edit_separator()
        tb.see("insert")
        tb.focus_set()

    def _clear_text(self):
        if self.engine.busy or self._page_empty():
            return
        self._tb.edit_separator()
        self._tb.delete("1.0", "end")
        self._tb.edit_separator()
        self._tb.focus_set()
        self._toast(tr("toast_cleared"))

    def _source_modified(self, _event=None):
        if not self._tb.edit_modified():
            return
        self._tb.edit_modified(False)
        if not self.engine.busy:
            self._forget_run()       # úprava: zbytek přestává být „tužkou“
        self._place_overlays()
        self._sync_permission()
        if self._count_after is not None:
            self.after_cancel(self._count_after)
        self._count_after = self.after(120, self._sync_text)

    def _forget_run(self):
        """Zapomene výsledek a místo zastavení posledního běhu."""
        if self._last_result is None and not self._resume_at:
            return
        self._last_result = None
        self._resume_at = 0
        self._tb.tag_remove("pending", "1.0", "end")
        self._target_progress = self._visual_progress = 0.0
        self._set_progress_line(0)
        self._pct_lbl.configure(text="")
        self._status_cache = None
        self._badge_set(tr("badge_ready"), T_TER)
        self._sync_controls()

    def _sync_text(self):
        """Počítadlo, hlavní akce a odhad podle obsahu listu."""
        self._count_after = None
        text = self._get_text()
        self._src_count.configure(
            text=tr("chars_fmt").format(c=len(text), w=len(text.split())) if text
            else tr("chars_zero"))
        self._place_overlays()
        if not self.engine.busy:
            if not self._resume_at:
                self._left = TextStats(text)
            self._sync_controls()
            self._show_estimate()

    def _show_estimate(self):
        """Jak dlouho bude psaní trvat — včetně pauz, ne jen z holých WPM."""
        if self.engine.busy or getattr(self, "_eta_lbl", None) is None:
            return
        if self._last_result == "completed":
            self._eta_lbl.configure(text="")
        elif self._left.chars and self._get_text().strip():
            duration = _fmt_duration(self.engine.estimate(self._left))
            if self._resume_at:
                self._eta_lbl.configure(text="   ·   " + tr("eta_left").format(t=duration))
            else:
                self._eta_lbl.configure(text=tr("eta_est").format(t=duration))
        else:
            self._eta_lbl.configure(text="")

    def _sync_controls(self):
        """Jediné místo, které rozhoduje o popiscích a dostupnosti tlačítek."""
        busy = self.engine.busy
        has_text = not self._page_empty() and bool(self._get_text().strip()) if not busy else True
        if busy:
            primary = "btn_resume" if self.engine.paused else "btn_pause"
        else:
            primary = "btn_resume" if self._resume_at else "btn_start"
        second = "btn_stop" if busy else "btn_restart" if self._resume_at else None
        empty = not busy and self._page_empty()
        state = (primary, second, has_text, busy, empty)
        if state == self._controls_cache:
            return
        self._controls_cache = state

        # Vypnutý Start nesmí vypadat jako modré hlavní tlačítko
        self._start_btn.configure(
            text=f"{tr(primary)}   {_hotkey_label(self._hk['toggle'])}",
            state="normal" if has_text else "disabled",
            fg_color=PRIMARY if has_text else CONTROL)
        if second:
            self._second_btn.configure(text=tr(second))
            self._second_btn.pack(side="right", padx=(0, 10))
        else:
            self._second_btn.pack_forget()
        self._paste_btn.configure(state="disabled" if busy else "normal")
        self._clear_btn.configure(state="disabled" if busy or empty else "normal")
        # Na prázdném listu je Vložit text hlavní akcí, jinak jen odkaz
        if empty != self._paste_primary:
            self._paste_primary = empty
            self._paste_btn.configure(
                fg_color=PRIMARY if empty else "transparent",
                hover_color=PRIMARY_HOVER if empty else PAPER_RULE,
                text_color="#FFFFFF" if empty else INK)

    # ── Akce ─────────────────────────────────────────────────────────────────

    def _on_toggle(self):
        if self.engine.busy:
            self._toggle_pause()
            self._sync_controls()
        else:
            self._on_start()

    def _on_second(self):
        if self.engine.busy:
            self._on_stop()
        else:
            self._on_start(restart=True)

    def _on_start(self, restart: bool = False):
        if self.engine.busy:
            return
        raw = self._get_text()
        if not raw.strip():
            return
        if not licensing.allow_typing():
            self._open_license_window()
            return
        if not _accessibility_ok():
            self._badge_set(tr("badge_perm"), WARN)
            self._request_permission()
            return

        pos = 0 if restart else self._resume_at
        tb = self._tb
        text = prepare_text(raw)
        if text != raw:                    # ukázat přesně to, co se napíše
            tb.delete("1.0", "end")
            tb.insert("1.0", text)
            tb.edit_reset()
            tb.edit_modified(False)
        self._run_text    = text
        self._ink_pos     = pos
        self._left        = TextStats(text[pos:])
        self._last_result = None
        self._status_cache = None
        self._donate_asked = False
        self._sync_donation()

        # Nenapsaný text je světle šedý a postupně tmavne, jak se píše. Pozici
        # drží značka: počítat ji pokaždé od začátku by u dlouhého textu
        # zahltilo procesor.
        tb.tag_remove("sel", "1.0", "end")
        tb.tag_remove("fresh", "1.0", "end")
        tb.tag_remove("pending", "1.0", "end")
        tb.mark_set("typed", f"1.0+{pos}c")
        tb.mark_gravity("typed", "left")
        tb.tag_add("pending", "typed", "end")
        tb.see("typed")
        tb.configure(state="disabled")
        self._target_progress = self._visual_progress = pos / len(text)
        self._set_progress_line(self._visual_progress)

        self.engine.start(text, pos)
        self._start_hotkeys()              # od teď platí i Stop
        self._sync_controls()
        if pos and not restart and self._last_target is not None and _pid_alive(self._last_target):
            target = self._last_target     # pokračuje se tam, kde se skončilo
            _on_main(lambda: _activate_app(target))
        self._poll()

    def _on_stop(self):
        if self.engine.busy:
            self.engine.request_stop()

    def _on_close(self):
        if self._closing:
            return
        self._closing = True
        self.engine.stop()
        if self.state() == "normal":
            self._settings["window"] = self.geometry()
        self._flush_settings()
        if self._key_monitor is not None:
            with contextlib.suppress(Exception):
                from AppKit import NSEvent
                NSEvent.removeMonitor_(self._key_monitor)
        if self._hotkeys is not None:
            self._hotkeys.close()
        with contextlib.suppress(Exception):
            self._panel.close()
        for win in (self._settings_win, self._lic_win, self._tut_win):
            if win is not None and win.winfo_exists():
                win.destroy()
        with contextlib.suppress(Exception):
            for after_id in self.tk.splitlist(self.tk.call("after", "info")):
                with contextlib.suppress(Exception):
                    self.tk.call("after", "cancel", after_id)
        self.destroy()

    # ── Polling smyčka (jediné místo, které za běhu sahá na widgety) ─────────

    def _poll(self):
        if self._closing:
            return
        busy = self.engine.busy
        self._advance_ink()
        if busy:
            self._show_status()
            self._sync_controls()
            self._place_caret()
            self.after(POLL_MS if self._on_view() else HIDDEN_POLL_MS, self._poll)
        else:
            # Vlákno skončilo před čtením stavu, takže tenhle je konečný
            self._finish(self.engine.status)

    def _advance_ink(self):
        """Nově napsané znaky přejdou z tužky na inkoust, poslední svítí modře."""
        pos = self.engine.pos
        if pos < self._ink_pos:            # úder se ztratil při přepínání, píše se znovu
            back = self._run_text[pos:self._ink_pos]
            self._ink_pos = pos
            self._left.add(back)
            self._tb.mark_set("typed", f"typed-{len(back)}c")
            self._tb.tag_add("pending", "typed", "end")
        if pos <= self._ink_pos:
            return
        new = self._run_text[self._ink_pos:pos]
        self._ink_pos = pos
        self._left.subtract(new)
        tb = self._tb
        tb.tag_remove("fresh", f"typed-{FRESH_CHARS}c", "typed")
        tb.tag_remove("pending", "typed", f"typed+{len(new)}c")
        tb.mark_set("typed", f"typed+{len(new)}c")
        tb.tag_add("fresh", f"typed-{FRESH_CHARS}c", "typed")
        tb.see("typed")
        self._target_progress = pos / self.engine.total if self.engine.total else 0.0
        # Posun o pár pixelů rovnou — animace by kvůli němu překreslovala celé okno
        if abs(self._target_progress - self._visual_progress) < 0.02:
            self._visual_progress = self._target_progress
            self._set_progress_line(self._visual_progress)

    def _on_view(self) -> bool:
        """Je z okna vidět aspoň kousek? (Při psaní ho často celé kryje dokument.)"""
        try:
            from AppKit import NSWindowOcclusionStateVisible
            return bool(self._native_window.occlusionState() & NSWindowOcclusionStateVisible)
        except Exception:
            return True

    def _show_status(self):
        """Stav běhu do hlavičky, na list, do stavového řádku a do panelu."""
        e = self.engine
        st, app_name, target = e.status, e.target_name, e.target
        percent = f"{int(100 * e.pos / e.total) if e.total else 0} %"
        left = tr("eta_left").format(t=_fmt_duration(e.estimate(self._left)))
        state = (st, e.countdown, app_name, target, percent, left, e.wpm)
        panel_wanted = self._panel_wanted()
        if state == self._status_cache and panel_wanted == self._panel.visible:
            return
        self._status_cache = state

        subtitle, controls = f"{percent}  ·  {left}", True
        if st == "countdown":
            badge, color = tr("badge_in").format(n=e.countdown), WARN
            title, subtitle, icon = tr("panel_countdown"), tr("panel_countdown_sub"), str(e.countdown)
        elif st == "waiting":
            badge = (tr("badge_waiting_app").format(app=app_name) if target
                     else tr("badge_waiting"))
            color, title, icon = WARN, badge, "cursorarrow.click.2"
            subtitle = tr("panel_waiting_sub" if target else "panel_countdown_sub")
        elif st == "break":
            badge, color, title, icon = tr("badge_break"), WARN, tr("badge_break"), "cup.and.saucer.fill"
            subtitle = f"{percent}  ·  {tr('panel_break_sub')}"
        elif st == "paused":
            badge, color, title, icon = tr("badge_paused"), T_TER, tr("badge_paused"), "pause.fill"
        else:
            badge = tr("badge_typing_app").format(app=app_name) if app_name else tr("badge_typing")
            color, title, icon = LIVE, badge, "pencil"
        self._badge_set(badge, color)

        # Kartička na listu: odpočet, nebo výzva, když se ještě nepřepnulo
        if st == "countdown" or (st == "waiting" and target is None):
            if st == "countdown":
                self._cd_num.configure(text=str(e.countdown))
                self._cd_num.pack(padx=56, pady=(18, 0), before=self._cd_text)
                self._cd_text.pack_configure(pady=(0, 24))
            else:                             # není co odpočítávat, stačí výzva
                self._cd_num.pack_forget()
                self._cd_text.pack_configure(pady=24)
            self._cd_text.configure(text=tr("cd_switch" if st == "countdown" else "cd_waiting"))
            if not self._cd_frame.winfo_manager():
                self._cd_frame.place(relx=0.5, rely=0.46, anchor="center")
        elif st != "paused" or e.pos > 0:
            self._cd_frame.place_forget()

        self._pct_lbl.configure(text=percent)
        self._eta_lbl.configure(text=f"   ·   {left}   ·   {e.wpm} WPM")
        self._animate()

        if panel_wanted:
            self._panel.show(title, subtitle, icon, e.pos / e.total if e.total else 0,
                             controls=controls, paused=st == "paused")
        else:
            self._panel.hide()

    def _panel_wanted(self) -> bool:
        """Panel má smysl, jen když okno Docs Writeru není to, na co se díváš."""
        if self._settings.get("panel") is False:
            return False
        from AppKit import NSApplication
        return not NSApplication.sharedApplication().isActive()

    def _panel_message(self, title: str, subtitle: str, icon: str, seconds: float = 2.6):
        if self._panel_wanted():
            self._panel.show(title, subtitle, icon, 0, controls=False, hide_after=seconds)

    def _finish(self, result: str):
        self._last_target = self.engine.target or self._last_target
        tb = self._tb
        tb.tag_remove("fresh", "1.0", "end")
        tb.configure(state="normal")
        self._cd_frame.place_forget()
        self._caret.place_forget()
        self._start_hotkeys()              # Stop (ESC) vrátit ostatním aplikacím
        self._resume_at = self.engine.pos if 0 < self.engine.pos < self.engine.total else 0
        if result == "completed":
            if self._settings.get("onboarded") is not True:
                self._set_setting("onboarded", True)
            self._count_finished()
        self._show_result(result)

        if result == "completed":
            self._panel_message(tr("badge_done"), tr("chars_fmt").format(
                c=len(self._run_text), w=len(self._run_text.split())), "checkmark")
        elif result == "error":
            self._panel_message(tr("badge_error"), "", "exclamationmark.triangle.fill")
        else:
            percent = int(100 * self.engine.pos / self.engine.total) if self.engine.total else 0
            self._panel_message(tr("badge_stopped"), f"{percent} %", "stop.fill", 1.6)

    def _show_result(self, result: str):
        self._last_result = result
        if result == "completed":
            self._tb.tag_remove("pending", "1.0", "end")
            self._target_progress = 1.0
            self._pct_lbl.configure(text="100 %")
            self._badge_set(tr("badge_done"), SUCCESS)
        elif self._resume_at:
            self._pct_lbl.configure(text=f"{int(self._target_progress * 100)} %")
            self._left = TextStats(self._get_text()[self._resume_at:])
            self._badge_set(tr("badge_error" if result == "error" else "badge_stopped"),
                            DANGER if result == "error" else T_TER)
        else:
            # Zastaveno dřív, než padl první znak — jako by se nic nestalo
            self._forget_run()
            self._tb.tag_remove("pending", "1.0", "end")
            self._pct_lbl.configure(text="")
            self._badge_set(tr("badge_error" if result == "error" else "badge_ready"),
                            DANGER if result == "error" else T_TER)
        self._sync_controls()
        self._show_estimate()
        if result == "completed":
            self._eta_lbl.configure(text="   ·   " + tr("eta_done"))
        self._animate()

    # ── Dobrovolný příspěvek ─────────────────────────────────────────────────
    # Nic neodemyká a nikam se nehlásí: počet dopsaných textů zůstává v nastavení.

    def _count_finished(self):
        """Zeptá se po pátém dopsaném textu, a když zůstane bez odpovědi, naposled
        po třicátém. Jakákoli odpověď prosbu ukončí navždy."""
        if not DONATE_URL or self._settings.get("donate_answered") is True:
            return
        count = int(_number(self._settings.get("finished_texts"), 0, 10**6, 0)) + 1
        self._set_setting("finished_texts", count)
        self._donate_asked = count in DONATE_AFTER
        self._sync_donation()

    def _sync_donation(self):
        if self._donate_asked and self._trusted:
            self._donate_note.grid()
        else:
            self._donate_note.grid_remove()

    def _answer_donation(self):
        self._donate_asked = False
        self._sync_donation()
        self._set_setting("donate_answered", True)

    def _donate(self):
        self._answer_donation()
        webbrowser.open(DONATE_URL)

    def _badge_set(self, text: str, color: str):
        key = (text, color)
        if key == self._badge_cache:
            return
        self._badge_cache = key
        self._badge.configure(text=text)
        self._status_dot.configure(text_color=color)

    # ── Okno Nastavení (⌘,) ──────────────────────────────────────────────────

    def _open_settings(self):
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.lift()
            self._settings_win.focus_force()
            return
        win = self._settings_win = ctk.CTkToplevel(self, fg_color=SPINE)
        win.title(tr("btn_settings"))
        win.resizable(False, False)
        win.bind("<Destroy>", lambda e: self._end_capture()
                 if e.widget is win and self._recording_which and not self._closing else None)

        body = ctk.CTkFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(10, 22))

        def group(title):
            ctk.CTkLabel(body, text=title, height=18, text_color=T_SEC,
                         font=ctk.CTkFont(size=12, weight="bold")).pack(
                anchor="w", padx=4, pady=(14, 6))
            card = ctk.CTkFrame(body, fg_color=DESK, corner_radius=10,
                                border_width=1, border_color=SPINE_LINE)
            card.pack(fill="x")
            return card

        def row(card, title, sub=None, last=False, wrap=300):
            line = ctk.CTkFrame(card, fg_color="transparent")
            line.pack(fill="x", padx=14, pady=(9, 9))
            texts = ctk.CTkFrame(line, fg_color="transparent")
            texts.pack(side="left")
            ctk.CTkLabel(texts, text=title, height=20, text_color=T_PRI,
                         font=ctk.CTkFont(size=13)).pack(anchor="w")
            if sub:
                ctk.CTkLabel(texts, text=sub, height=16, text_color=T_TER, justify="left",
                             wraplength=wrap, font=ctk.CTkFont(size=11)).pack(anchor="w")
            if not last:
                ctk.CTkFrame(card, height=1, corner_radius=0, fg_color=SPINE_LINE).pack(
                    fill="x", padx=14)
            return line

        keys = group(tr("sec_hotkeys"))
        self._hk_btns = {}
        for which in ("toggle", "stop"):
            line = row(keys, tr(f"hk_{which}"), last=which == "stop")
            btn = ctk.CTkButton(line, text=_hotkey_label(self._hk[which]),
                                width=132, height=28, corner_radius=7,
                                fg_color=CONTROL, hover_color=CONTROL_HOVER,
                                text_color=T_PRI, font=ctk.CTkFont(size=13),
                                command=lambda w=which: self._capture_hotkey(w))
            btn.pack(side="right")
            self._hk_btns[which] = btn
        self._hk_note = ctk.CTkLabel(body, text=tr("hk_hint"), height=16, text_color=T_TER,
                                     font=ctk.CTkFont(size=11), wraplength=400, justify="left")
        self._hk_note.pack(anchor="w", padx=4, pady=(6, 0))
        if not self._toggle_registered:
            self._hk_message(tr("hk_taken").format(hk=_hotkey_label(self._hk["toggle"])))

        typing = group(tr("sec_typing"))
        line = row(typing, tr("opt_panel"), tr("opt_panel_sub"))
        self._switch(line, self._settings.get("panel") is not False,
                     lambda on: self._set_setting("panel", on)).pack(side="right")
        line = row(typing, tr("opt_softnl"), tr("opt_softnl_sub"), last=True)
        self._switch(line, self.engine.soft_newline, self._set_soft_newline).pack(side="right")

        updates = group(tr("sec_updates"))
        line = row(updates, tr("opt_updates"), tr("opt_updates_sub"))
        self._switch(line, self._settings.get("auto_update") is not False,
                     lambda on: self._set_setting("auto_update", on)).pack(side="right")
        line = ctk.CTkFrame(updates, fg_color="transparent")
        line.pack(fill="x", padx=14, pady=9)
        self._upd_lbl = ctk.CTkLabel(line, text="", height=28, text_color=T_SEC,
                                     font=ctk.CTkFont(size=12))
        self._upd_lbl.pack(side="left")
        self._upd_btn = ctk.CTkButton(line, text=tr("btn_check"), width=132, height=28,
                                      corner_radius=7, fg_color=CONTROL,
                                      hover_color=CONTROL_HOVER, text_color=T_PRI,
                                      font=ctk.CTkFont(size=13), command=self._update_action)
        self._upd_btn.pack(side="right")
        self._render_update()

        if DONATE_URL:
            line = row(group(tr("sec_support")), tr("opt_donate"), tr("opt_donate_sub"),
                       last=True, wrap=240)
            ctk.CTkButton(line, text=tr("btn_donate"), width=132, height=28, corner_radius=7,
                          fg_color=CONTROL, hover_color=CONTROL_HOVER, text_color=T_PRI,
                          font=ctk.CTkFont(size=13), command=self._donate).pack(side="right")

        lang = group(tr("lang_label"))
        self._lang_menu = ctk.CTkSegmentedButton(
            lang, values=list(LANGUAGES.values()), height=30,
            corner_radius=7, border_width=2,
            fg_color=TRACK, unselected_color=TRACK,
            unselected_hover_color=CONTROL,
            selected_color=PRIMARY, selected_hover_color=PRIMARY_HOVER,
            text_color=T_PRI, font=ctk.CTkFont(size=13),
            command=self._on_language)
        self._lang_menu.set(LANGUAGES[_lang])
        self._lang_menu.pack(fill="x", padx=12, pady=12)
        if self.engine.busy:               # za běhu se UI nepřestavuje
            self._lang_menu.configure(state="disabled")

        win.update_idletasks()
        self._center_on_main(win, SETTINGS_WIDTH, body.winfo_reqheight() + 32)
        self._style_toplevel(tr("btn_settings"), SPINE, dark=True)
        win.bind("<Escape>", lambda _e: win.destroy() if not self._recording_which else None)
        win.after(50, lambda: win.focus_force() if win.winfo_exists() else None)

    def _set_soft_newline(self, on: bool):
        self.engine.soft_newline = on
        self._set_setting("soft_newline", on)

    # ── Návod — čte se na bílém listu ────────────────────────────────────────

    def _open_tutorial(self):
        if self._tut_win is not None and self._tut_win.winfo_exists():
            self._tut_win.lift()
            return

        win = ctk.CTkToplevel(self, fg_color=PAPER)
        win.title(tr("tut_title"))
        win.minsize(440, 420)
        self._center_on_main(win, 580, 660)
        self._tut_win = win

        box = ctk.CTkScrollableFrame(win, fg_color=PAPER,
                                     scrollbar_button_color=PAPER_RULE,
                                     scrollbar_button_hover_color="#C6CED8")
        box.pack(fill="both", expand=True, padx=(12, 6), pady=(0, 12))
        self._auto_hide_scrollbar(box)

        def paragraph(line):
            """Odstavec; řádky „1.  …“ a „•  …“ dostanou zavěšené odsazení."""
            marker, _, rest = line.partition("  ")
            listed = bool(re.fullmatch(r"\d+\.|•", marker))
            row = ctk.CTkFrame(box, fg_color="transparent")
            row.pack(fill="x", padx=20, pady=(0, 5))
            style = dict(font=ctk.CTkFont(size=13), text_color="#3C4656", height=18)
            if listed:
                ctk.CTkLabel(row, text=marker, width=22, anchor="w", **style).pack(
                    side="left", anchor="n")
            text = ctk.CTkLabel(row, text=rest if listed else line, wraplength=480,
                                justify="left", **style)
            text.pack(side="left", anchor="n")
            paragraphs.append((text, 22 if listed else 0))

        paragraphs = []
        hotkeys = {"toggle": _hotkey_label(self._hk["toggle"]),
                   "stop":   _hotkey_label(self._hk["stop"])}
        for section in ("use", "focus", "stop", "style", "perm", "tips"):
            ctk.CTkLabel(box, text=tr(f"tut_h_{section}"),
                         font=ctk.CTkFont(size=16, weight="bold"),
                         text_color=INK).pack(anchor="w", padx=20, pady=(18, 6))
            for line in tr(f"tut_p_{section}").format(**hotkeys).split("\n"):
                if line:
                    paragraph(line)
        box.bind("<Configure>", lambda e: [p.configure(wraplength=max(280, e.width - 44 - indent))
                                           for p, indent in paragraphs], add="+")
        self._style_toplevel(tr("tut_title"), PAPER, dark=False)

    # ── Aktualizace z GitHubu ────────────────────────────────────────────────

    def _known_update(self) -> dict:
        """Nalezená verze se připomíná i po dalším spuštění, ne až za den."""
        version = self._settings.get("latest_version")
        if isinstance(version, str) and _is_newer_version(version, APP_VERSION):
            return {"state": "new", "version": version, "url": RELEASES_URL}
        return {"state": "idle"}

    def _auto_update(self):
        """Tichá kontrola jednou denně; ozve se, jen když je co stáhnout."""
        if self._closing:
            return
        last = _number(self._settings.get("last_update_check"), 0, float("inf"), 0)
        age = time.time() - last
        if self._settings.get("auto_update") is not False and not 0 <= age < UPDATE_EVERY:
            self._check_updates(quiet=True)
        self.after(3600_000, self._auto_update)

    def _check_updates_visibly(self):
        self._open_settings()
        self._check_updates()

    def _update_action(self):
        if self._update["state"] == "new":
            self._open_update()
        else:
            self._check_updates()

    def _open_update(self):
        webbrowser.open(self._update.get("url", RELEASES_URL))

    def _check_updates(self, quiet: bool = False):
        if self._update["state"] == "checking":
            return
        if not quiet or self._update["state"] != "new":   # tichá kontrola nic neschová
            self._update = {"state": "checking"}
            self._render_update()
        threading.Thread(target=self._fetch_update, args=(quiet,), daemon=True).start()

    def _fetch_update(self, quiet: bool):
        try:
            req = urllib.request.Request(
                UPDATE_API, headers={"User-Agent": "DocsWriter",
                                     "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.load(resp)
            latest = str(data.get("tag_name") or "").lstrip("vV")
            url    = str(data.get("html_url") or "")
            if not latest:
                raise ValueError("Release has no version tag")
            if not url.startswith(f"{RELEASES_URL}/"):
                url = RELEASES_URL
            newer = _is_newer_version(latest, APP_VERSION)
            result = {"state": "new" if newer else "latest", "version": latest, "url": url}
        except Exception as error:
            logging.warning("Update check failed: %s", error)
            result = None if quiet else {"state": "failed"}
        self._ui_queue.put(lambda: self._update_checked(result))

    def _update_checked(self, result: dict | None):
        self._update = result or self._known_update()
        if self._update["state"] in ("new", "latest") and result:
            self._settings["latest_version"] = result["version"]
            self._set_setting("last_update_check", int(time.time()))
        self._render_update()

    def _render_update(self):
        state, version = self._update["state"], self._update.get("version", "")
        if state == "new":
            self._upd_pill.configure(text=tr("upd_download").format(v=version))
            self._upd_pill.pack(fill="x", pady=(0, 8), before=self._settings_link)
        else:
            self._upd_pill.pack_forget()
        if self._settings_win is None or not self._settings_win.winfo_exists():
            return
        text, color = {
            "checking": (tr("upd_checking"), T_TER),
            "failed":   (tr("upd_fail"), WARN),
            "latest":   (tr("upd_latest").format(v=APP_VERSION), SUCCESS),
            "new":      (tr("upd_new").format(v=version), SUCCESS),
        }.get(state, (f"Docs Writer {APP_VERSION}", T_SEC))
        self._upd_lbl.configure(text=text, text_color=color)
        new = state == "new"
        self._upd_btn.configure(
            text=tr("upd_download").format(v=version) if new else tr("btn_check"),
            state="disabled" if state == "checking" else "normal",
            fg_color=PRIMARY if new else CONTROL,
            hover_color=PRIMARY_HOVER if new else CONTROL_HOVER)

    # ── Licenční okno (objeví se jen se zapnutým paywallem, viz PAYMENTS.md) ──

    def _open_license_window(self):
        if self._lic_win is not None and self._lic_win.winfo_exists():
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
            ctk.CTkLabel(win, text=tr(st.message), text_color=T_SEC).pack()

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
                    info.configure(text=tr(msg),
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
    if not smoke_test:                  # kontrola startu nikomu nebere fokus
        with contextlib.suppress(Exception):
            from AppKit import NSApplication
            NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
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
