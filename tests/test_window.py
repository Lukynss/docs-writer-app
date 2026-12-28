"""Testy skutečného okna (DOCS_WRITER_GUI_TEST=1).

Okno se otevře, ale aplikace se nikdy neaktivuje, klávesy jdou jen do paměti
a nastavení, síť ani systémové zkratky se nepoužijí.
"""

import os
import sys
import time
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, patch

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
                os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]

import docs_writer as app

TEXT = "Ahoj 😀 světe, jak se máš?\nDruhý odstavec."


class FakeHotkeys:
    """Místo registrace v macOS si jen pamatuje, co platí."""

    taken = set()

    def __init__(self, on_press):
        self.press = on_press
        self.active = {}

    def set(self, action, spec):
        self.active.pop(action, None)
        if spec in self.taken:
            return False
        self.active[action] = spec
        return True

    def clear(self, action):
        self.active.pop(action, None)

    def close(self):
        self.active.clear()


@unittest.skipUnless(os.environ.get("DOCS_WRITER_GUI_TEST") == "1", "opt-in macOS GUI test")
class WindowTests(unittest.TestCase):
    def setUp(self):
        self.typed = []
        self.front = (10, "TextEdit")
        self.trusted = True
        self.saved = []
        self.settings = {"language": "cs"}
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        FakeHotkeys.taken = set()
        for name, value in (
                ("_load_settings", lambda: dict(self.settings)),
                ("_save_settings", lambda cfg: self.saved.append(dict(cfg))),
                ("_accessibility_ok", lambda prompt=False: self.trusted),
                ("_front_app", lambda: self.front),
                ("_pid_alive", lambda pid: True),
                ("_activate_app", lambda pid: self.activated.append(pid)),
                ("_open_url", None),
                ("GlobalHotkeys", FakeHotkeys),
                ("STARTUP_DELAY", 0),
                ("KEY_HOLD", 0),
                ("type_char", self.typed.append),
                ("press_backspace", lambda: self.typed.pop()),
                ("press_soft_return", lambda: self.typed.append("\n"))):
            if hasattr(app, name):
                self.stack.enter_context(patch.object(app, name, value))
        self.stack.enter_context(patch.object(app.DocsWriterApp, "_auto_update", lambda s: None))
        self.stack.enter_context(patch.object(app.ctk.CTkToplevel, "focus_force", lambda s: None))
        self.activated = []

    def open(self, **settings):
        self.settings.update(settings)
        ui = app.DocsWriterApp()
        self.stack.callback(ui._on_close)
        from AppKit import NSApplication
        NSApplication.sharedApplication().setActivationPolicy_(2)   # nikdy nebrat fokus
        self.spin(ui, 0.1)
        return ui

    @staticmethod
    def spin(ui, seconds=0.0, until=None):
        end = time.monotonic() + (seconds or 8)
        while time.monotonic() < end:
            ui.update()
            if until is not None and until():
                return
            time.sleep(0.004)
        if until is not None:
            raise AssertionError("Stav nenastal včas")

    def run_to_end(self, ui):
        ui.engine.wpm = 480
        ui.engine.sentence_pause = ui.engine.thinking_chance = ui.engine.typo_chance = 0
        ui.engine.rev_breaks = False
        ui._on_start()
        self.spin(ui, until=lambda: ui._last_result is not None)

    # ── Okno ─────────────────────────────────────────────────────────────────

    def test_native_window(self):
        from AppKit import (NSWindowStyleMaskFullSizeContentView, NSWindowTitleHidden,
                            NSWindowCloseButton, NSWindowMiniaturizeButton, NSWindowZoomButton)
        ui = self.open()
        native = ui._native_window
        self.assertTrue(ui.winfo_viewable())
        self.assertEqual(native.titleVisibility(), NSWindowTitleHidden)
        self.assertTrue(native.styleMask() & NSWindowStyleMaskFullSizeContentView)
        for button in (NSWindowCloseButton, NSWindowMiniaturizeButton, NSWindowZoomButton):
            self.assertTrue(native.standardWindowButton_(button).isEnabled())
        origin = (ui.winfo_x(), ui.winfo_y())
        ui._begin_window_drag(Mock(x_root=100, y_root=100))
        ui._drag_window(Mock(x_root=120, y_root=110))
        ui.update()
        self.assertEqual((ui.winfo_x(), ui.winfo_y()), (origin[0] + 20, origin[1] + 10))
        ui._end_window_drag()

    def test_opening_writes_nothing(self):
        ui = self.open(trusted_version=app.APP_VERSION)
        self.spin(ui, 0.6)
        self.assertEqual(self.saved, [])

    def test_allow_first_removes_an_entry_of_an_older_version(self):
        """Verze před 3.3.0 si povolení nepamatovaly, starý záznam se ale maže i po nich."""
        calls = []
        self.stack.enter_context(patch.object(app, "_reset_own_permission",
                                              lambda: calls.append("reset")))
        self.stack.enter_context(patch.object(
            app, "_accessibility_ok",
            lambda prompt=False: calls.append("prompt") if prompt else self.trusted))
        self.trusted = False
        ui = self.open()
        ui._request_permission()
        self.assertEqual(calls, ["reset", "prompt"])
        calls.clear()
        ui._asked_permission = False
        self.trusted = True                # mezitím zapnuté povolení nesmí zrušit
        ui._request_permission()
        self.assertEqual(calls, ["prompt"])

    def test_memory_is_never_cleaned_inside_a_macos_call(self):
        """Písmo Tk uklizené uvnitř volání z macOS shodí celý proces."""
        self.stack.enter_context(patch.object(app, "CLEANUP_MS", 300))
        ui = self.open()
        inside, cleaned = [False], []

        class Probe:
            def __del__(self):
                cleaned.append(inside[0])

        def macos_call():
            inside[0] = True
            for _ in range(5000):          # dost na to, aby Python začal uklízet sám
                probe = Probe()
                probe.me = probe
            del probe
            inside[0] = False
        app._on_main(macos_call)
        self.spin(ui, until=lambda: len(cleaned) == 5000)
        self.assertFalse(any(cleaned))

    def test_damaged_settings_still_open(self):
        ui = self.open(language=5, wpm="fast", jitter=float("nan"), sections=[1], window="x",
                       hotkey_toggle="<foo>", hotkey_stop=7, rev_breaks="yes",
                       latest_version=3, last_update_check="včera")
        self.assertEqual(ui.engine.wpm, 180)
        self.assertEqual(ui._hk["toggle"], app.DEFAULT_HOTKEY_TOGGLE)
        self.assertIs(ui.engine.rev_breaks, True)

    def test_window_from_a_missing_monitor_comes_back(self):
        ui = self.open(window="5000x4000+9000+9000")
        self.assertLessEqual(ui.winfo_width(), max(900, ui.winfo_screenwidth()))
        self.assertLess(ui.winfo_x(), ui.winfo_screenwidth())

    def test_menu_shortcuts_reach_macos(self):
        from AppKit import NSApplication
        ui = self.open()
        self.spin(ui, 0.2)
        found = {}
        def walk(menu):
            for item in menu.itemArray():
                if item.keyEquivalent():
                    found[str(item.keyEquivalent())] = str(item.title())
                if item.submenu():
                    walk(item.submenu())
        walk(NSApplication.sharedApplication().mainMenu())
        for key in (",", "q", "w", "n", "z", "x", "c", "v", "a", "."):
            self.assertIn(key, {k.lower() for k in found}, found)
        self.assertEqual(found[","], app.tr("menu_settings"))

    # ── Text na listu ────────────────────────────────────────────────────────

    def test_placeholder_is_not_text(self):
        ui = self.open()
        self.assertEqual(ui._get_text(), "")
        self.assertTrue(ui._placeholder.winfo_ismapped())
        self.assertEqual(ui._start_btn.cget("state"), "disabled")
        ui._tb.insert("1.0", "x")
        self.spin(ui, 0.3)
        self.assertFalse(ui._placeholder.winfo_ismapped())
        self.assertEqual(ui._start_btn.cget("state"), "normal")
        ui._tb.delete("1.0", "end")
        self.spin(ui, 0.3)
        self.assertTrue(ui._placeholder.winfo_ismapped())
        self.assertEqual(ui._start_btn.cget("state"), "disabled")

    def test_paste_replaces_selection_and_undo_returns_it(self):
        ui = self.open()
        with patch.object(ui, "clipboard_get", return_value="nový"):
            ui._tb.insert("1.0", "starý text")
            ui._tb.edit_separator()
            ui._tb.tag_add("sel", "1.0", "1.5")
            ui._tb.mark_set("insert", "1.5")
            ui._paste_text()
            self.assertEqual(ui._get_text(), "nový text")
        ui._tb.edit_undo()
        while ui._get_text() != "starý text":
            ui._tb.edit_undo()

    def test_empty_clipboard_explains_itself(self):
        ui = self.open()
        with patch.object(ui, "clipboard_get", side_effect=app.tk.TclError):
            ui._paste_text()
        ui.update()
        self.assertIn(app.tr("toast_clip"), ui._toast_lbl.cget("text"))

    def test_clear_can_be_undone(self):
        ui = self.open()
        ui._tb.insert("1.0", TEXT)
        self.spin(ui, 0.2)
        ui._clear_text()
        self.assertEqual(ui._get_text(), "")
        ui._tb.edit_undo()
        self.assertEqual(ui._get_text(), TEXT)

    # ── Běh ──────────────────────────────────────────────────────────────────

    def test_full_run_updates_the_page(self):
        ui = self.open()
        ui._tb.insert("1.0", TEXT)
        self.run_to_end(ui)
        self.assertEqual("".join(self.typed), TEXT)
        self.assertEqual(ui._badge.cget("text"), app.tr("badge_done"))
        self.assertEqual(ui._pct_lbl.cget("text"), "100 %")
        self.assertEqual(ui._tb.tag_ranges("pending"), ())
        self.assertTrue(ui._settings["onboarded"])
        self.assertNotIn("stop", ui._hotkeys.active)       # ESC patří zase ostatním

    def test_stop_then_continue_types_the_rest_once(self):
        ui = self.open()
        text = "Ahoj 😀 světe. " * 8
        ui._tb.insert("1.0", text)
        ui.engine.wpm, ui.engine.typo_chance = 480, 0.3
        ui.engine.sentence_pause = 0
        ui._on_start()
        self.assertEqual(ui._hotkeys.active["stop"], app.DEFAULT_HOTKEY_STOP)
        self.spin(ui, until=lambda: ui.engine.pos > 15)
        ui._hotkeys.press("stop")
        self.spin(ui, until=lambda: ui._last_result is not None)
        position = ui._resume_at
        self.assertGreater(position, 15)
        self.assertEqual("".join(self.typed), text[:position])
        pending = ui._tb.tag_ranges("pending")
        self.assertEqual(ui._tb.get("1.0", pending[0]), text[:position])
        self.assertIn(app.tr("btn_resume"), ui._start_btn.cget("text"))
        self.run_to_end(ui)
        self.assertEqual("".join(self.typed), text)
        self.assertEqual(self.activated, [10])             # vrátil dokument dopředu

    def test_start_over(self):
        ui = self.open()
        ui._tb.insert("1.0", TEXT)
        ui.engine.wpm = 480
        ui._on_start()
        self.spin(ui, until=lambda: ui.engine.pos > 4)
        ui._on_stop()
        self.spin(ui, until=lambda: ui._last_result is not None)
        self.typed.clear()
        ui.engine.sentence_pause = ui.engine.thinking_chance = ui.engine.typo_chance = 0
        ui._on_second()
        self.spin(ui, until=lambda: ui._last_result is not None)
        self.assertEqual("".join(self.typed), TEXT)

    def test_editing_forgets_the_stopped_place(self):
        ui = self.open()
        ui._tb.insert("1.0", TEXT)
        self.spin(ui, 0.2)
        ui._resume_at, ui._target_progress = 8, 0.2
        ui._tb.tag_add("pending", "1.0+8c", "end")
        ui._show_result("stopped")
        self.assertEqual(ui._badge.cget("text"), app.tr("badge_stopped"))
        ui._tb.insert("end", "!")
        self.spin(ui, 0.2)
        self.assertEqual((ui._resume_at, ui._tb.tag_ranges("pending")), (0, ()))
        self.assertEqual(ui._badge.cget("text"), app.tr("badge_ready"))
        self.assertIn(app.tr("btn_start"), ui._start_btn.cget("text"))

    def test_losing_focus_shows_waiting(self):
        ui = self.open()
        ui._tb.insert("1.0", TEXT * 5)
        ui.engine.wpm = 480
        ui._on_start()
        self.spin(ui, until=lambda: ui.engine.pos > 5)
        self.front = (20, "Mail")
        expected = app.tr("badge_waiting_app").format(app="TextEdit")
        self.spin(ui, until=lambda: ui._badge.cget("text") == expected)
        count = len(self.typed)
        self.spin(ui, 0.3)
        self.assertEqual(len(self.typed), count)

    def test_page_is_read_only_while_typing(self):
        ui = self.open()
        ui._tb.insert("1.0", TEXT * 5)
        ui._on_start()
        ui._tb.insert("1.0", "zásah")
        ui._clear_text()
        with patch.object(ui, "clipboard_get", return_value="zásah"):
            ui._paste_text()
        self.assertEqual(ui._get_text(), TEXT * 5)

    def test_missing_permission_blocks_start_and_recovers(self):
        self.trusted = False
        ui = self.open()
        self.assertTrue(ui._guide.winfo_ismapped())
        ui._tb.insert("1.0", TEXT)
        self.spin(ui, 0.2)
        self.assertTrue(ui._perm_note.winfo_ismapped())
        ui._on_start()
        self.assertFalse(ui.engine.busy)
        self.assertEqual(ui._badge.cget("text"), app.tr("badge_perm"))
        self.trusted = True
        ui._refresh_permissions()
        ui.update()
        self.assertFalse(ui._perm_note.winfo_ismapped())
        self.assertEqual(ui._badge.cget("text"), app.tr("badge_ready"))

    def test_permission_revoked_while_typing_pauses(self):
        ui = self.open()
        ui._tb.insert("1.0", TEXT * 5)
        ui._on_start()
        self.trusted = False
        ui._refresh_permissions()
        self.assertTrue(ui.engine.paused)

    def test_permission_lost_after_update_is_explained(self):
        self.trusted = False
        ui = self.open(trusted_version="3.2.1", onboarded=True)
        self.assertTrue(ui._permission_lost())
        ui._tb.insert("1.0", TEXT)
        self.spin(ui, 0.2)
        self.assertEqual(ui._perm_note_lbl.cget("text"), app.tr("perm_lost"))

    # ── Nastavení ────────────────────────────────────────────────────────────

    def test_language_switch_keeps_text_and_stopped_run(self):
        ui = self.open()
        ui._tb.insert("1.0", TEXT)
        self.spin(ui, 0.2)
        ui._resume_at, ui._target_progress = 8, 0.3
        ui._show_result("stopped")
        for name in ("English", "Deutsch", "Čeština"):
            ui._open_settings()
            ui._on_language(name)
            ui.geometry("900x600")
            self.spin(ui, 0.15)
            self.assertEqual(ui._get_text(), TEXT)
            self.assertEqual(ui._resume_at, 8)
            self.assertEqual(ui._tb.get("1.0", ui._tb.tag_ranges("pending")[0]), TEXT[:8])
            self.assertEqual(ui._badge.cget("text"), app.tr("badge_stopped"))
            self.assertTrue(ui._settings_win.winfo_exists())
            self.assertGreater(ui._src.winfo_width(), 400)
            # Nic nesmí být užší než svůj text
            for button in (ui._start_btn, ui._second_btn, ui._paste_btn):
                self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
            ui._open_tutorial()
            ui.update()
            self.assertTrue(ui._tut_win.winfo_exists())

    def test_shortcut_recording(self):
        ui = self.open()
        ui._open_settings()
        ui._capture_hotkey("toggle")
        self.assertNotIn("toggle", ui._hotkeys.active)     # jde nahrát i stejná
        ui._apply_hotkey("toggle", "<ctrl>+<alt>+j")
        self.assertEqual(ui._hk["toggle"], "<ctrl>+<alt>+j")
        self.assertEqual(ui._hotkeys.active["toggle"], "<ctrl>+<alt>+j")
        self.assertIn("⌃⌥J", ui._start_btn.cget("text"))
        FakeHotkeys.taken = {"<ctrl>+<alt>+k"}
        for spec, reason in (("a", "hk_invalid"), ("<cmd>+c", "hk_reserved"),
                             ("<esc>", "hk_same"), ("<ctrl>+<alt>+k", None)):
            ui._capture_hotkey("toggle")
            ui._apply_hotkey("toggle", spec)
            self.assertEqual(ui._hk["toggle"], "<ctrl>+<alt>+j", spec)
            if reason:
                self.assertEqual(ui._hk_note.cget("text"), app.tr(reason))
        ui._capture_hotkey("stop")
        ui._settings_win.destroy()                         # zavření nahrávání ukončí
        ui.update()
        self.assertIsNone(ui._recording_which)
        self.assertIsNone(ui._key_monitor)

    def test_recording_reads_a_real_key_event(self):
        """Událost se zařadí jen do vlastní aplikace, ne do systému."""
        from AppKit import NSApplication, NSEvent, NSEventTypeKeyDown
        ui = self.open()
        ui._open_settings()
        self.spin(ui, 0.2)
        ui._capture_hotkey("toggle")
        flags = (1 << 18) | (1 << 19)                      # ⌃⌥
        event = NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(
            NSEventTypeKeyDown, (0, 0), flags, 0, ui._native_window.windowNumber(), None,
            "", "", False, 96)                             # F5
        NSApplication.sharedApplication().postEvent_atStart_(event, True)
        self.spin(ui, until=lambda: ui._recording_which is None)
        self.assertEqual(ui._hk["toggle"], "<ctrl>+<alt>+<f5>")

    def test_slider_is_saved_once_after_a_pause(self):
        ui = self.open(trusted_version=app.APP_VERSION)
        for wpm in range(200, 230):
            ui._update_setting("wpm", wpm)
        ui.update()
        self.assertEqual(self.saved, [])
        self.spin(ui, 0.6)
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.saved[0]["wpm"], 229)

    def test_update_is_remembered_until_installed(self):
        ui = self.open(latest_version="99.0.0")
        self.assertTrue(ui._upd_pill.winfo_ismapped())
        ui._update_checked(None)                           # tichá kontrola selhala
        self.assertEqual(ui._update["state"], "new")
        ui._update_checked({"state": "latest", "version": app.APP_VERSION, "url": ""})
        ui.update()
        self.assertFalse(ui._upd_pill.winfo_ismapped())

    # ── Dobrovolný příspěvek ─────────────────────────────────────────────────

    def finish_texts(self, ui, count):
        """Dopíše krátký text; vrátí, po kolikátém se aplikace zeptala."""
        asked = []
        self.spin(ui, 0.1)                 # vložení textu musí okno zpracovat před startem
        for number in range(1, count + 1):
            self.run_to_end(ui)
            ui.update()
            if ui._donate_note.winfo_ismapped():
                asked.append(number)
        return asked

    def test_donation_is_nowhere_without_a_link(self):
        self.stack.enter_context(patch.object(app, "DONATE_URL", ""))
        ui = self.open(finished_texts=4)
        ui._tb.insert("1.0", "a")
        self.assertEqual(self.finish_texts(ui, 2), [])
        self.assertEqual(ui._settings["finished_texts"], 4)
        ui._open_settings()
        labels = [ui._menu.nametowidget(ui._menu.entrycget(0, "menu")).entrycget(i, "label")
                  for i in range(2)]
        self.assertNotIn(app.tr("menu_donate"), labels)

    def test_donation_asks_twice_when_ignored(self):
        self.stack.enter_context(patch.object(app, "DONATE_URL", "https://example.com/x"))
        ui = self.open()
        ui._tb.insert("1.0", "a")
        self.assertEqual(self.finish_texts(ui, 7), [5])    # další psaní ji schová
        ui._settings["finished_texts"] = 28
        self.assertEqual(self.finish_texts(ui, 4), [2])
        ui._settings["finished_texts"] = "rozbité"
        self.assertEqual(self.finish_texts(ui, 1), [])

    def test_any_answer_ends_the_asking(self):
        self.stack.enter_context(patch.object(app, "DONATE_URL", "https://example.com/x"))
        for answer, opened in (("_answer_donation", 0), ("_donate", 1)):
            self.settings = {"language": "cs", "finished_texts": 4}
            ui = self.open()
            ui._tb.insert("1.0", "a")
            self.assertEqual(self.finish_texts(ui, 1), [1])
            with patch.object(app.webbrowser, "open") as browser:
                getattr(ui, answer)()
            self.assertEqual(browser.call_count, opened)
            ui.update()
            self.assertFalse(ui._donate_note.winfo_ismapped())
            ui._settings["finished_texts"] = 29
            self.assertEqual(self.finish_texts(ui, 1), [])
            ui._flush_settings()
            self.assertTrue(self.saved[-1]["donate_answered"])

    def test_donation_never_covers_the_permission_note(self):
        self.stack.enter_context(patch.object(app, "DONATE_URL", "https://example.com/x"))
        ui = self.open(finished_texts=4, onboarded=True)
        ui._tb.insert("1.0", "a")
        self.assertEqual(self.finish_texts(ui, 1), [1])
        ui._open_settings()
        ui._on_language("Deutsch")                         # přestavba okna ji zachová
        self.assertTrue(ui._donate_note.winfo_ismapped())
        self.trusted = ui._trusted = False                 # i pro pravidelnou kontrolu
        ui._sync_permission()
        ui.update()
        self.assertTrue(ui._perm_note.winfo_ismapped())
        self.assertFalse(ui._donate_note.winfo_ismapped())

    def test_notes_wrap_in_the_smallest_window(self):
        """Hned po otevření, bez změny velikosti: zalomí se text, tlačítka zůstanou celá."""
        self.stack.enter_context(patch.object(app, "DONATE_URL", "https://example.com/x"))
        for lang in ("cs", "en", "de"):
            self.settings = {"language": lang, "onboarded": True, "window": "900x600+80+80"}
            self.trusted = True
            ui = self.open()
            ui._tb.insert("1.0", TEXT)
            self.spin(ui, 0.2)
            self.assertEqual(ui.winfo_width(), 900)
            for note, trusted in ((ui._donate_note, True), (ui._perm_note, False)):
                ui._donate_asked, self.trusted, ui._trusted = True, trusted, trusted
                ui._sync_permission()
                self.spin(ui, 0.1)
                self.assertTrue(note.winfo_ismapped())
                for part in note.winfo_children():
                    self.assertGreaterEqual(part.winfo_width(), part.winfo_reqwidth(), lang)
            ui._on_close()

    def test_next_text_hides_the_question(self):
        self.stack.enter_context(patch.object(app, "DONATE_URL", "https://example.com/x"))
        ui = self.open(finished_texts=4)
        ui._tb.insert("1.0", "a")
        self.assertEqual(self.finish_texts(ui, 1), [1])
        ui._tb.insert("1.0", TEXT)
        self.spin(ui, 0.2)
        ui._on_start()
        self.assertTrue(ui.engine.busy)
        self.assertEqual(ui._donate_note.grid_info(), {})  # hned, ne až po dopsání

    def test_stopped_text_does_not_count(self):
        self.stack.enter_context(patch.object(app, "DONATE_URL", "https://example.com/x"))
        ui = self.open(finished_texts=4)
        ui._tb.insert("1.0", TEXT)
        ui.engine.pos, ui.engine.total = 3, len(TEXT)
        ui._run_text = TEXT
        ui._finish("stopped")
        ui.update()
        self.assertEqual(ui._settings["finished_texts"], 4)
        self.assertFalse(ui._donate_note.winfo_ismapped())

    def test_close_while_typing(self):
        ui = self.open()
        ui._tb.insert("1.0", TEXT * 5)
        ui._on_start()
        self.spin(ui, 0.2)
        started = time.monotonic()
        ui._on_close()
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertFalse(ui.engine.busy)
        count = len(self.typed)
        time.sleep(0.2)
        self.assertEqual(len(self.typed), count)

    def test_panel_buttons_work_without_taking_focus(self):
        from AppKit import NSApplication
        ui = self.open()
        ui._tb.insert("1.0", TEXT * 5)
        ui._on_start()
        self.spin(ui, until=lambda: ui.engine.pos > 2)
        self.spin(ui, 0.2)
        panel = ui._panel
        self.assertTrue(panel.visible)
        self.assertTrue(panel._panel.isVisible())
        panel._buttons[0].performClick_(None)
        self.spin(ui, until=lambda: ui.engine.status == "paused")
        panel._buttons[0].performClick_(None)
        self.spin(ui, until=lambda: ui.engine.status == "typing")
        self.assertFalse(NSApplication.sharedApplication().isActive())
        self.assertFalse(panel._panel.isKeyWindow())
        panel._buttons[1].performClick_(None)
        self.spin(ui, until=lambda: ui._last_result == "stopped")


if __name__ == "__main__":
    unittest.main()
