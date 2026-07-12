# =============================================================================
# DOCS WRITER — dark mode, moderní UI
# =============================================================================

import contextlib
import json
import os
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

APP_VERSION = "3.1.0"
GITHUB_REPO = "Lukynss/docs-writer-app"
RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases"
UPDATE_API   = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"

# ── Téma ─────────────────────────────────────────────────────────────────────
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# Tmavé barvy
BG          = "#1C1C1E"
SIDEBAR_BG  = "#2C2C2E"
PANEL_BG    = "#252527"
TOOLBAR_BG  = "#232325"
BORDER      = "#3A3A3C"
ACCENT      = "#4f6fff"
ACCENT_DIM  = "#2a3d99"
SUCCESS     = "#30D158"
WARN        = "#FF9F0A"
DANGER      = "#FF453A"
T_PRI       = "#F2F2F7"
T_SEC       = "#8E8E93"
T_TER       = "#48484A"

# ── Klávesová simulace (Quartz) ───────────────────────────────────────────────
STARTUP_DELAY = 4

_KEYCODE_RETURN    = 36
_KEYCODE_TAB       = 48
_KEYCODE_BACKSPACE = 51


def _accessibility_ok() -> bool:
    """True, pokud smí proces posílat klávesy (oprávnění Zpřístupnění).
    Když oprávnění chybí, macOS zároveň aplikaci nabídne v nastavení."""
    try:
        from ApplicationServices import (AXIsProcessTrustedWithOptions,
                                         kAXTrustedCheckOptionPrompt)
        return bool(AXIsProcessTrustedWithOptions(
            {kAXTrustedCheckOptionPrompt: True}))
    except Exception:
        return True   # když API není k dispozici, psaní neblokovat


def _post_key(keycode: int = 0, char: str | None = None):
    down = Quartz.CGEventCreateKeyboardEvent(None, keycode, True)
    up   = Quartz.CGEventCreateKeyboardEvent(None, keycode, False)
    if char is not None:
        Quartz.CGEventKeyboardSetUnicodeString(down, len(char), char)
        Quartz.CGEventKeyboardSetUnicodeString(up,   len(char), char)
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
        self._stop_flag.clear()
        self._pause_flag.clear()
        self.pos       = 0
        self.total     = len(text)
        self.countdown = STARTUP_DELAY
        self.status    = "countdown"
        threading.Thread(target=self._run, args=(text,), daemon=True).start()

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
            time.sleep(min(0.05, remaining))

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
        self.geometry("960x620")
        self.minsize(780, 520)
        self.configure(fg_color=BG)

        self.engine       = TypingEngine()
        self._ph_src      = True
        self._source_text = ""
        self._ui_pos      = 0
        self._badge_cache = None
        self._tut_win     = None
        self._update_url  = None

        self._layout()
        self._build_sidebar()
        self._build_main()

        # Globální zkratky fungují i když je fokus v cílové aplikaci
        _prime_keycode_context()   # TIS* jen z hlavního vlákna, viz nahoře
        self._hotkeys = keyboard.GlobalHotKeys({
            "<esc>":            lambda: self.after(0, self._on_stop),
            "<ctrl>+<shift>+v": lambda: self.after(0, self._on_toggle),
        })
        self._hotkeys.daemon = True
        self._hotkeys.start()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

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
        hdr.pack(fill="x", padx=16, pady=(20, 12))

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

        _div(sb)

        # Posuvná část s nastavením stylu psaní
        sc = ctk.CTkScrollableFrame(sb, fg_color="transparent",
                                    scrollbar_button_color=BORDER,
                                    scrollbar_button_hover_color="#5A5A5E")
        sc.pack(fill="both", expand=True)

        _lbl(sc, "RYCHLOST", padx=8)
        self._param_slider(
            sc, "WPM", 60, 480, 180, 42,
            lambda v: str(int(v)),
            lambda v: setattr(self.engine, "wpm", int(v)))

        _div_in(sc)
        _lbl(sc, "STYL PSANÍ", padx=8)
        self._param_slider(
            sc, "Rozptyl úderů", 0, 90, 45, 18,
            lambda v: f"{int(v)} %",
            lambda v: setattr(self.engine, "jitter", v / 100))
        self._param_slider(
            sc, "Pauza po větě", 0, 200, 60, 40,
            lambda v: f"{v / 100:.1f} s",
            lambda v: setattr(self.engine, "sentence_pause", v / 100))
        self._param_slider(
            sc, "Zamyšlení", 0, 20, 6, 20,
            lambda v: f"{int(v)} %",
            lambda v: setattr(self.engine, "thinking_chance", v / 100))
        self._param_slider(
            sc, "Překlepy", 0, 8, 2, 16,
            lambda v: f"{v:.1f} %" if v else "vypnuto",
            lambda v: setattr(self.engine, "typo_chance", v / 100))

        _div_in(sc)
        _lbl(sc, "HISTORIE DOKUMENTU", padx=8)
        rev_row = ctk.CTkFrame(sc, fg_color="transparent")
        rev_row.pack(fill="x", padx=8, pady=(6, 2))
        ctk.CTkLabel(rev_row, text="Revizní pauzy",
                     font=ctk.CTkFont(size=12), text_color=T_SEC).pack(side="left")
        self._rev_sw = ctk.CTkSwitch(rev_row, text="",
                                     onvalue=True, offvalue=False,
                                     progress_color=ACCENT,
                                     button_color="#FFFFFF",
                                     button_hover_color="#DDDDDD",
                                     command=lambda: setattr(
                                         self.engine, "rev_breaks",
                                         bool(self._rev_sw.get())))
        self._rev_sw.select()
        self._rev_sw.pack(side="right")
        ctk.CTkLabel(sc, text="Delší přestávky (~3–7 s) rozsekají\nhistorii verzí jako u člověka.",
                     font=ctk.CTkFont(size=10), text_color=T_TER,
                     justify="left").pack(anchor="w", padx=8, pady=(0, 4))
        self._param_slider(
            sc, "Zhruba každých", 15, 180, 45, 33,
            lambda v: f"{int(v)} s",
            lambda v: setattr(self.engine, "rev_interval", int(v)))

        # Pevná spodní část
        _div(sb)

        # Countdown display (skryté dokud nezačne)
        self._cd_frame = ctk.CTkFrame(sb, fg_color=ACCENT_DIM, corner_radius=12)
        self._cd_frame.pack(fill="x", padx=16, pady=10)
        self._cd_frame.pack_forget()  # skryté

        ctk.CTkLabel(self._cd_frame,
                     text="Přepni do cílové aplikace!",
                     font=ctk.CTkFont(size=11, weight="bold"),
                     text_color="white").pack(pady=(10, 2))
        self._cd_num = ctk.CTkLabel(self._cd_frame, text=str(STARTUP_DELAY),
                                     font=ctk.CTkFont(size=42, weight="bold"),
                                     text_color="white")
        self._cd_num.pack(pady=(0, 10))

        btns = ctk.CTkFrame(sb, fg_color="transparent")
        btns.pack(fill="x", padx=16, pady=(10, 4))

        ctk.CTkButton(btns, text="📖  Tutoriál",
                      height=30, corner_radius=8,
                      fg_color="#3A3A3C", hover_color="#4A4A4E",
                      text_color=T_PRI, anchor="w",
                      font=ctk.CTkFont(size=12),
                      command=self._open_tutorial).pack(fill="x", pady=(0, 6))

        self._upd_btn = ctk.CTkButton(btns, text="⬆  Zkontrolovat aktualizace",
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
        ctk.CTkLabel(acc, text="●", text_color=SUCCESS,
                     font=ctk.CTkFont(size=10)).pack(side="left")
        ctk.CTkLabel(acc, text="Accessibility povoleno",
                     font=ctk.CTkFont(size=11), text_color=T_SEC).pack(side="left", padx=(6, 0))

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
        tb = ctk.CTkFrame(m, height=54, corner_radius=0, fg_color=TOOLBAR_BG)
        tb.grid(row=0, column=0, sticky="ew")
        tb.grid_propagate(False)

        tb_l = ctk.CTkFrame(tb, fg_color="transparent")
        tb_l.pack(side="left", padx=18, fill="y")
        ctk.CTkLabel(tb_l, text="Nová session",
                     font=ctk.CTkFont(size=13, weight="bold"),
                     text_color=T_PRI).pack(side="left")
        self._badge = ctk.CTkLabel(tb_l, text="  READY  ",
                                    font=ctk.CTkFont(size=10, weight="bold"),
                                    text_color=T_SEC,
                                    fg_color="#3A3A3C",
                                    corner_radius=6)
        self._badge.pack(side="left", padx=10)

        tb_r = ctk.CTkFrame(tb, fg_color="transparent")
        tb_r.pack(side="right", padx=18, fill="y")

        self._stop_btn = ctk.CTkButton(tb_r, text="Stop",
                                        width=72, height=32, corner_radius=8,
                                        fg_color="#3A3A3C", hover_color="#4A4A4E",
                                        text_color=T_PRI,
                                        font=ctk.CTkFont(size=12, weight="bold"),
                                        command=self._on_stop)
        self._stop_btn.pack(side="left", padx=(0, 8))

        self._start_btn = ctk.CTkButton(tb_r, text="Start  ⌃⇧V",
                                         width=140, height=32, corner_radius=8,
                                         fg_color=ACCENT, hover_color="#3a52d4",
                                         text_color="white",
                                         font=ctk.CTkFont(size=12, weight="bold"),
                                         command=self._on_toggle)
        self._start_btn.pack(side="left")

        # Linka pod toolbarem
        ctk.CTkFrame(m, height=1, corner_radius=0, fg_color=BORDER).grid(
            row=1, column=0, sticky="ew")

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
        src_panel.grid_rowconfigure(1, weight=1)
        src_panel.grid_columnconfigure(0, weight=1)

        src_hdr = ctk.CTkFrame(src_panel, fg_color="transparent")
        src_hdr.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 4))
        ctk.CTkLabel(src_hdr, text="ZDROJ",
                     font=ctk.CTkFont(size=10, weight="bold"),
                     text_color=T_TER).pack(side="left")
        self._src_count = ctk.CTkLabel(src_hdr, text="0 znaků",
                                        font=ctk.CTkFont(size=10, family="Menlo"),
                                        text_color=T_TER)
        self._src_count.pack(side="right")

        self._src = ctk.CTkTextbox(src_panel, corner_radius=0,
                                    fg_color=PANEL_BG, border_width=0,
                                    font=ctk.CTkFont(size=13),
                                    text_color=T_PRI, wrap="word",
                                    scrollbar_button_color=BORDER,
                                    scrollbar_button_hover_color="#5A5A5E")
        self._src.grid(row=1, column=0, sticky="nsew", padx=(12, 4), pady=(0, 12))
        self._init_src_placeholder()
        self._src.bind("<KeyRelease>", lambda _e: self._update_src_count())

        # OUTPUT
        out_panel = ctk.CTkFrame(content, corner_radius=12,
                                 fg_color=PANEL_BG,
                                 border_width=1, border_color=BORDER)
        out_panel.grid(row=0, column=1, sticky="nsew", padx=(8, 16), pady=14)
        out_panel.grid_rowconfigure(1, weight=1)
        out_panel.grid_columnconfigure(0, weight=1)

        out_hdr = ctk.CTkFrame(out_panel, fg_color="transparent")
        out_hdr.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 4))
        ctk.CTkLabel(out_hdr, text="LIVE OUTPUT",
                     font=ctk.CTkFont(size=10, weight="bold"),
                     text_color=T_TER).pack(side="left")
        self._char_lbl = ctk.CTkLabel(out_hdr, text="0 / 0",
                                       font=ctk.CTkFont(size=10, family="Menlo"),
                                       text_color=T_TER)
        self._char_lbl.pack(side="right")

        self._out = ctk.CTkTextbox(out_panel, corner_radius=0,
                                    fg_color=PANEL_BG, border_width=0,
                                    font=ctk.CTkFont(size=13),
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

        ctk.CTkLabel(si, text="⌃⇧V start/pauza   ·   ESC stop",
                     font=ctk.CTkFont(size=10, family="Menlo"),
                     text_color=T_TER).pack(side="right")

    # ── Placeholders ─────────────────────────────────────────────────────────

    def _init_src_placeholder(self):
        self._src.insert("0.0", "Vlož text sem…")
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
            self._src.insert("0.0", "Vlož text sem…")
            self._src.configure(text_color=T_TER)
            self._ph_src = True
        self._update_src_count()

    def _init_out_placeholder(self):
        self._out.configure(state="normal")
        self._out.insert("0.0", "Sem se bude zobrazovat psaný text…")
        self._out.configure(state="disabled", text_color=T_TER)

    def _update_src_count(self):
        if self._ph_src:
            self._src_count.configure(text="0 znaků")
            return
        text  = self._src.get("0.0", "end-1c")
        words = len(text.split())
        self._src_count.configure(text=f"{len(text)} znaků · {words} slov")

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
                self.after(0, done)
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
        if not _accessibility_ok():
            self._badge_set("CHYBÍ OPRÁVNĚNÍ", WARN, "#2e230d")
            messagebox.showwarning(
                "Chybí oprávnění Zpřístupnění",
                "macOS blokuje simulované klávesy — nic by se nenapsalo.\n\n"
                "Povol Docs Writer v: Nastavení → Soukromí a zabezpečení "
                "→ Zpřístupnění.\n\n"
                "Pozor: po každém novém sestavení .app je potřeba starý "
                "záznam ze seznamu smazat (−) a aplikaci přidat znovu (+).",
                parent=self)
            return

        self._source_text = text
        self._ui_pos      = 0

        self._src.configure(state="disabled")
        self._start_btn.configure(text="Pauza  ⌃⇧V")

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
        if paused:
            self._start_btn.configure(text="Pokračovat  ⌃⇧V")
        else:
            self._start_btn.configure(text="Pauza  ⌃⇧V")

    def _on_stop(self):
        if self.engine.busy:
            self.engine.stop()

    def _on_close(self):
        self.engine.stop()
        self.destroy()

    # ── Polling smyčka (jediné místo, které sahá na widgety) ─────────────────

    def _poll(self):
        e  = self.engine
        st = e.status

        if st == "countdown":
            self._cd_frame.pack(fill="x", padx=16, pady=10)
            self._cd_num.configure(text=str(e.countdown))
            self._badge_set(f"Za {e.countdown}s…", WARN, "#3d2e0a")
        elif st == "typing":
            self._cd_frame.pack_forget()
            self._badge_set("TYPING", ACCENT, ACCENT_DIM)
        elif st == "break":
            self._badge_set("PŘESTÁVKA ✍", WARN, "#3d2e0a")
        elif st == "paused":
            self._badge_set("PAUSED", T_SEC, BORDER)

        # Dávkový zápis nově napsaných znaků do live outputu
        if e.pos > self._ui_pos:
            new = self._source_text[self._ui_pos:e.pos]
            self._ui_pos = e.pos
            self._out.configure(state="normal")
            self._out.insert("end", new)
            self._out.see("end")
            self._out.configure(state="disabled")

        pct = e.pos / e.total if e.total else 0
        self._prog.set(pct)
        self._pct_lbl.configure(text=f"{int(pct * 100)}%")
        self._char_lbl.configure(text=f"{e.pos} / {e.total}")

        if st == "typing":
            cps = e.wpm * 5 / 60
            eta = max(0, round((e.total - e.pos) / cps)) if cps else 0
            self._eta_lbl.configure(text=f"ETA {_fmt_eta(eta)}")

        if e.busy:
            self.after(POLL_MS, self._poll)
        else:
            self._finish(st)

    def _finish(self, result: str):
        self._cd_frame.pack_forget()
        self._src.configure(state="normal")
        self._start_btn.configure(text="Start  ⌃⇧V")
        if result == "completed":
            self._badge_set("HOTOVO ✓", SUCCESS, "#0d2e17")
            self._prog.set(1)
            self._prog.configure(progress_color=SUCCESS)
            self._pct_lbl.configure(text="100%")
            self._eta_lbl.configure(text="ETA 0s")
        else:
            self._badge_set("ZASTAVENO", DANGER, "#2e0d0d")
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
        win.title("Tutoriál — Docs Writer")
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

        h("K čemu Docs Writer je")
        p("Vloží se mu text a on ho „napíše“ do jakékoliv aplikace — Google Docs, "
          "Word, Notion, prohlížeč… — znak po znaku, jako by ho psal člověk. "
          "Náhodné prodlevy, pauzy po větách, zamyšlení i občasné překlepy, "
          "které si sám opraví backspacem.")

        h("Jak to použít")
        p("1.  Vlož text do levého pole ZDROJ.\n"
          "2.  Klikni Start (nebo zmáčkni ⌃⇧V — funguje odkudkoliv).\n"
          "3.  Během 4sekundového odpočtu klikni do cílového okna.\n"
          "4.  Sleduj průběh v pravém panelu LIVE OUTPUT.\n"
          "5.  ⌃⇧V = pauza / pokračovat, ESC nebo Stop = konec.")

        h("Styl psaní (sidebar)")
        p("•  WPM — rychlost psaní ve slovech za minutu.\n"
          "•  Rozptyl úderů — jak moc se liší tempo jednotlivých kláves. "
          "0 % = robot, 90 % = hodně nevyrovnané psaní.\n"
          "•  Pauza po větě — základní délka zastavení po tečce, čárce "
          "a novém odstavci.\n"
          "•  Zamyšlení — šance, že se před slovem na chvíli zastaví "
          "(0.5–1.8 s), jako když člověk přemýšlí co dál.\n"
          "•  Překlepy — šance na úder vedlejší klávesy s okamžitou opravou. "
          "Nastav 0 pro vypnutí.")

        h("Revizní pauzy a historie dokumentu")
        p("Google Docs (i Word online) ukládá průběžně a z pauz ve psaní "
          "skládá historii verzí. Když se text „napíše“ jedním tahem bez "
          "přestávky, v historii to vypadá podezřele strojově.\n\n"
          "Revizní pauzy proto zhruba v nastaveném intervalu udělají delší "
          "přestávku (3–7 s) na hranici slova — dokument se uloží a historie "
          "pak vypadá jako přirozené lidské psaní po částech. Pro delší texty "
          "klidně nastav interval na 30–60 s.")

        h("Když se nic nepíše")
        p("macOS blokuje simulované klávesy, dokud aplikaci nepovolíš v:\n"
          "Nastavení → Soukromí a zabezpečení → Zpřístupnění.\n"
          "Pro globální zkratky může chtít i Sledování vstupu "
          "(Input Monitoring).")

        h("Tipy")
        p("•  Všechna nastavení jdou měnit i za běhu psaní.\n"
          "•  ESC funguje globálně — nemusíš se přepínat zpátky.\n"
          "•  Diakritika a jakýkoliv jazyk fungují (znaky se posílají "
          "jako Unicode).")

    # ── Aktualizace z GitHubu ────────────────────────────────────────────────

    def _check_updates(self):
        if self._update_url:
            webbrowser.open(self._update_url)
            return
        self._upd_lbl.configure(text="Kontroluji…", text_color=T_TER)
        threading.Thread(target=self._fetch_update, daemon=True).start()

    def _fetch_update(self):
        try:
            req = urllib.request.Request(
                UPDATE_API, headers={"User-Agent": "DocsWriter"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.load(resp)
            latest = data.get("tag_name", "").lstrip("vV")
            url    = data.get("html_url", RELEASES_URL)
            newer  = _ver_tuple(latest) > _ver_tuple(APP_VERSION)
            self.after(0, lambda: self._show_update(latest, newer, url))
        except Exception:
            self.after(0, lambda: self._upd_lbl.configure(
                text="Nepodařilo se ověřit (je nastavené GITHUB_REPO?)",
                text_color=WARN))

    def _show_update(self, latest: str, newer: bool, url: str):
        if newer:
            self._update_url = url
            self._upd_btn.configure(text=f"⬆  Stáhnout v{latest}",
                                    fg_color=ACCENT, hover_color="#3a52d4",
                                    text_color="white")
            self._upd_lbl.configure(text="Je k dispozici nová verze!",
                                    text_color=SUCCESS)
        else:
            self._upd_lbl.configure(text=f"Máš nejnovější verzi ✓ (v{APP_VERSION})",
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


if __name__ == "__main__":
    licensing.refresh_in_background()   # no-op, dokud je paywall vypnutý
    app = DocsWriterApp()
    # Až po vytvoření Tk okna — dřívější NSApplication.sharedApplication()
    # by Tk podstrčilo obyčejnou NSApplication místo TKApplication a Tk
    # by spadl (chybějící selektor macOSVersion).
    _set_dock_icon()
    app.mainloop()
