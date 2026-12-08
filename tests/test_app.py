"""Regrese spuštění, vláken a simulace; žádné klávesy se neposílají do macOS."""

import os
import faulthandler
import queue
import threading
import unittest
from unittest.mock import Mock, patch

import docs_writer as app


class RuntimeTests(unittest.TestCase):
    def test_unicode_uses_utf16_length(self):
        with patch.object(app.Quartz, "CGEventCreateKeyboardEvent"), \
             patch.object(app.Quartz, "CGEventPost"), \
             patch.object(app.Quartz, "CGEventKeyboardSetUnicodeString") as setter:
            app.type_char("😀")
            self.assertEqual([call.args[1] for call in setter.call_args_list], [2, 2])

    def test_accessibility_failure_does_not_claim_permission(self):
        with patch("ApplicationServices.AXIsProcessTrustedWithOptions", side_effect=RuntimeError):
            with self.assertLogs(level="ERROR"):
                self.assertFalse(app._accessibility_ok())

    def test_typing_failure_releases_busy_state(self):
        engine = app.TypingEngine()
        with patch.object(engine, "_run", side_effect=RuntimeError("event failed")):
            with self.assertLogs(level="ERROR"):
                engine._run_safely("test")
        self.assertEqual(engine.status, "error")
        self.assertFalse(engine.busy)

    def test_stop_before_first_character(self):
        engine = app.TypingEngine()
        engine.stop()
        with patch.object(app, "STARTUP_DELAY", 0), patch.object(app, "type_char") as send:
            engine._run("test")
            send.assert_not_called()
        self.assertEqual(engine.status, "stopped")

    def test_text_is_preserved(self):
        engine = app.TypingEngine()
        engine.typo_chance = 0
        engine.rev_breaks = False
        with patch.object(app, "STARTUP_DELAY", 0), \
             patch.object(engine, "_sleep", return_value=False), \
             patch.object(app, "type_char") as send:
            engine._run("Příliš 😀\n\t")
        self.assertEqual("".join(c.args[0] for c in send.call_args_list), "Příliš 😀\n\t")
        self.assertEqual(engine.status, "completed")

    def test_all_languages_have_same_keys(self):
        for language in app.LANGUAGES:
            self.assertEqual(set(app.STRINGS[language]), set(app.STRINGS["cs"]))

    def test_hotkeys_enqueue_without_calling_tk(self):
        ui = Mock()
        ui._hotkeys = None
        ui._hk = {"toggle": app.DEFAULT_HOTKEY_TOGGLE, "stop": app.DEFAULT_HOTKEY_STOP}
        ui._ui_queue = queue.SimpleQueue()
        with patch.object(app, "_input_monitoring_ok", return_value=True), \
             patch.object(app, "_prime_keycode_context"), \
             patch.object(app.keyboard, "GlobalHotKeys") as hotkeys:
            app.DocsWriterApp._start_hotkeys(ui)
            callback = hotkeys.call_args.args[0][app.DEFAULT_HOTKEY_TOGGLE]
            thread = threading.Thread(target=callback)
            thread.start()
            thread.join(timeout=2)
        ui.after.assert_not_called()
        self.assertEqual(ui._ui_queue.get_nowait(), ui._on_toggle)

    def test_post_key_clears_modifier_flags(self):
        with patch.object(app.Quartz, "CGEventCreateKeyboardEvent", return_value=Mock()) as creator, \
             patch.object(app.Quartz, "CGEventSetFlags") as flag_setter, \
             patch.object(app.Quartz, "CGEventPost"), \
             patch.object(app.time, "sleep"):
            app._post_key(keycode=0, char="a")
            self.assertEqual(creator.call_count, 2)
            self.assertEqual(flag_setter.call_count, 2)
            # Verify modifier flags were explicitly reset to 0
            for call in flag_setter.call_args_list:
                self.assertEqual(call.args[1], 0)

    def test_hotkey_label_formatting(self):
        self.assertEqual(app._hotkey_label("<ctrl>+<shift>+v"), "⌃⇧V")
        self.assertEqual(app._hotkey_label("<esc>"), "ESC")
        self.assertEqual(app._hotkey_label("<ctrl>++"), "⌃+")
        self.assertEqual(app._hotkey_label("<cmd>+<alt>+a"), "⌘⌥A")

    def test_valid_hotkey_validation(self):
        # Hotkeys with modifiers or special keys must be valid
        self.assertTrue(app._valid_hotkey("<ctrl>+<shift>+v"))
        self.assertTrue(app._valid_hotkey("<esc>"))
        self.assertTrue(app._valid_hotkey("<ctrl>++"))
        self.assertTrue(app._valid_hotkey("<cmd>+a"))
        self.assertTrue(app._valid_hotkey("<ctrl>+<space>"))
        # Bare letters or characters without modifiers must be rejected to prevent hijacking system typing
        self.assertFalse(app._valid_hotkey("a"))
        self.assertFalse(app._valid_hotkey("x"))
        self.assertFalse(app._valid_hotkey(" "))
        self.assertFalse(app._valid_hotkey("+"))
        self.assertFalse(app._valid_hotkey(""))

    def test_grapheme_cluster_segmentation(self):
        # Emojis with ZWJ sequence must stay in one unit
        family = "👨‍👩‍👧‍👦"
        self.assertEqual(app.split_graphemes(family), [family])
        # Skin tone modifier must stay attached
        thumbs = "👍🏽"
        self.assertEqual(app.split_graphemes(thumbs), [thumbs])
        # Czech accented letters
        czech = "Příliš žluťoučký kůň"
        self.assertEqual("".join(app.split_graphemes(czech)), czech)

    def test_typing_engine_thread_safety_and_stop_restart(self):
        engine = app.TypingEngine()
        with patch.object(app, "STARTUP_DELAY", 0), \
             patch.object(app, "type_char"), \
             patch.object(app.time, "sleep"):
            engine.start("hello")
            self.assertTrue(engine.busy)
            engine.stop()
            self.assertEqual(engine.status, "stopped")
            # Rapid start immediately after stop should safely join and run cleanly
            engine.start("world")
            self.assertTrue(engine.busy)
            engine.stop()

    def test_typing_engine_pause_and_resume(self):
        engine = app.TypingEngine()
        self.assertFalse(engine._pause_flag.is_set())
        paused = engine.toggle_pause()
        self.assertTrue(paused)
        self.assertTrue(engine._pause_flag.is_set())
        resumed = engine.toggle_pause()
        self.assertFalse(resumed)
        self.assertFalse(engine._pause_flag.is_set())

    def test_typo_generation_and_casing(self):
        engine = app.TypingEngine()
        engine.typo_chance = 1.0  # Force typos
        # Upper case letter must produce upper case typo
        wrong_upper = engine._typo_for("A")
        self.assertIsNotNone(wrong_upper)
        self.assertTrue(wrong_upper.isupper())
        self.assertIn(wrong_upper.lower(), app._NEIGHBORS["a"])
        # Non-ASCII or punctuation should return None without error
        self.assertIsNone(engine._typo_for("č"))
        self.assertIsNone(engine._typo_for("!"))

    def test_version_comparison_semver(self):
        self.assertTrue(app._is_newer_version("3.2.2", "3.2.1"))
        self.assertTrue(app._is_newer_version("3.3.0", "3.2.1"))
        self.assertTrue(app._is_newer_version("4.0.0", "3.2.1"))
        self.assertFalse(app._is_newer_version("3.2.1", "3.2.1"))
        self.assertFalse(app._is_newer_version("3.2.0", "3.2.1"))
        # Pre-releases (rc2) are strictly older than final release 3.2.1
        self.assertFalse(app._is_newer_version("3.2.1-rc2", "3.2.1"))

    def test_atomic_settings_save_and_load(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file = os.path.join(tmpdir, "settings.json")
            with patch.object(app, "CONFIG_DIR", tmpdir), \
                 patch.object(app, "CONFIG_PATH", test_file):
                self.assertEqual(app._load_settings(), {})
                sample = {
                    "language": "en",
                    "wpm": 220,
                    "jitter": 0.5,
                    "rev_breaks": False
                }
                app._save_settings(sample)
                loaded = app._load_settings()
                self.assertEqual(loaded["language"], "en")
                self.assertEqual(loaded["wpm"], 220)
                self.assertEqual(loaded["jitter"], 0.5)
                self.assertFalse(loaded["rev_breaks"])

    def test_licensing_date_handling_and_offline_grace(self):
        import licensing
        from datetime import datetime, timezone, timedelta
        # Valid recent date within grace period
        recent = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
        days = licensing._days_since(recent)
        self.assertAlmostEqual(days, 5.0, delta=0.1)

        # Future date (clock tampering or license.json modification) must return inf
        future = (datetime.now(timezone.utc) + timedelta(days=100)).isoformat()
        self.assertEqual(licensing._days_since(future), float("inf"))

        # Corrupted / invalid date types must return inf instead of crashing
        self.assertEqual(licensing._days_since(""), float("inf"))
        self.assertEqual(licensing._days_since(None), float("inf"))
        self.assertEqual(licensing._days_since("invalid-date-string"), float("inf"))

    def test_hotkeys_collide(self):
        # Different modifier order represents identical hotkey
        self.assertTrue(app._hotkeys_collide("<ctrl>+<shift>+v", "<shift>+<ctrl>+v"))
        self.assertTrue(app._hotkeys_collide("<cmd>+<alt>+s", "<alt>+<cmd>+s"))
        # Disjoint keys do not collide
        self.assertFalse(app._hotkeys_collide("<cmd>+s", "<cmd>+p"))
        self.assertFalse(app._hotkeys_collide("<ctrl>+<shift>+v", "<ctrl>+v"))
        self.assertFalse(app._hotkeys_collide("<esc>", "<tab>"))
        # Case insensitive check
        self.assertTrue(app._hotkeys_collide("<Ctrl>+<Shift>+V", "<ctrl>+<shift>+v"))

    def test_null_byte_sanitization(self):
        engine = app.TypingEngine()
        with patch.object(app, "STARTUP_DELAY", 0), \
             patch.object(engine, "_sleep", return_value=False), \
             patch.object(app, "type_char") as mock_type:
            engine._run("a\x00b\x00c")
            typed = "".join(call.args[0] for call in mock_type.call_args_list)
            self.assertEqual(typed, "abc")

        # Test _post_key rejects null char
        with patch.object(app.Quartz, "CGEventCreateKeyboardEvent") as mock_event:
            app._post_key(keycode=0, char="\x00")
            mock_event.assert_not_called()

    def test_grapheme_subdivision_flags(self):
        england_flag = "🏴󠁧󠁢󠁥󠁮󠁧󠁿"
        clusters = app.split_graphemes(england_flag)
        self.assertEqual(clusters, [england_flag])

    def test_licensing_trial_day_one_is_not_eight(self):
        import licensing
        with patch.object(licensing, "LICENSING_ENABLED", True), \
             patch.object(licensing, "_load", return_value={"first_run": licensing._now_utc().isoformat()}):
            state = licensing.get_state()
            self.assertEqual(state.status, "trial")
            self.assertEqual(state.days_left, 7)


@unittest.skipUnless(os.environ.get("DOCS_WRITER_GUI_TEST") == "1", "opt-in macOS GUI test")
class WindowTests(unittest.TestCase):
    def test_window_permissions_editing_and_language(self):
        faulthandler.dump_traceback_later(15, repeat=False)
        with patch.object(app, "_load_settings", return_value={}), \
             patch.object(app, "_save_settings"), \
             patch.object(app, "_accessibility_ok", return_value=False), \
             patch.object(app, "_input_monitoring_ok", return_value=False):
            ui = app.DocsWriterApp()
            try:
                ui.update()
                self.assertTrue(ui.winfo_viewable())
                from AppKit import (NSWindowStyleMaskFullSizeContentView,
                                    NSWindowTitleHidden, NSWindowCloseButton,
                                    NSWindowMiniaturizeButton, NSWindowZoomButton)
                native = ui._native_window
                self.assertIsNotNone(native)
                self.assertEqual(native.titleVisibility(), NSWindowTitleHidden)
                self.assertTrue(native.titlebarAppearsTransparent())
                self.assertTrue(native.styleMask() & NSWindowStyleMaskFullSizeContentView)
                for button in (NSWindowCloseButton, NSWindowMiniaturizeButton, NSWindowZoomButton):
                    self.assertFalse(native.standardWindowButton_(button).isHidden())
                    self.assertTrue(native.standardWindowButton_(button).isEnabled())
                origin = (ui.winfo_x(), ui.winfo_y())
                ui._begin_window_drag(Mock(x_root=100, y_root=100))
                self.assertIsNotNone(ui._drag_origin)
                ui._drag_window(Mock(x_root=120, y_root=110))
                ui.update()
                self.assertEqual(ui.winfo_x(), origin[0] + 20)
                self.assertEqual(ui.winfo_y(), origin[1] + 10)
                ui._end_window_drag(Mock())
                self.assertIsNone(ui._drag_origin)
                ui.geometry(f"+{origin[0]}+{origin[1]}")
                self.assertEqual(ui._start_btn.cget("state"), "disabled")
                self.assertEqual(ui._acc_label.cget("text"), app.tr("acc_off"))
                self.assertIsNone(ui._hotkeys)
                ui._src_in(None)
                ui._src.insert("0.0", "Příliš žluťoučký 😀")
                ui._update_src_count()
                self.assertEqual(ui._start_btn.cget("state"), "normal")
                for language in app.LANGUAGES.values():
                    ui._on_language(language)
                    ui.geometry("980x620")
                    ui.update()
                    self.assertEqual(ui._src.get("0.0", "end-1c"), "Příliš žluťoučký 😀")
                    self.assertEqual(native.titleVisibility(), NSWindowTitleHidden)
                    self.assertTrue(native.styleMask() & NSWindowStyleMaskFullSizeContentView)
                    self.assertGreater(ui._src.winfo_width(), 200)
                    self.assertGreater(ui._page.winfo_width(), 400)
                    self.assertGreater(ui._start_btn.winfo_width(), 100)
                    ui._open_tutorial()
                    ui.update()
                    self.assertTrue(ui._tut_win.winfo_exists())
                ui._clear_text()
                self.assertEqual(ui._start_btn.cget("state"), "disabled")
            finally:
                ui._on_close()
                faulthandler.cancel_dump_traceback_later()


    def test_stopped_run_survives_language_switch(self):
        with patch.object(app, "_load_settings", return_value={}), \
             patch.object(app, "_save_settings"), \
             patch.object(app, "_accessibility_ok", return_value=False), \
             patch.object(app, "_input_monitoring_ok", return_value=False):
            ui = app.DocsWriterApp()
            try:
                ui.update()
                ui._src_in(None)
                ui._src.insert("0.0", "Ahoj 😀 světe, jak se máš?")
                ui.update()
                # Zastaveno po 8 znacích: zbytek zůstává „tužkou“
                ui._src._textbox.tag_add("pending", "1.0+8c", "end")
                ui._target_progress = 0.3
                ui._show_result("stopped")
                ui._on_language(app.LANGUAGES["en"])
                ui.update()
                tb = ui._src._textbox
                self.assertEqual(tb.get("1.0", tb.tag_nextrange("pending", "1.0")[0]),
                                 "Ahoj 😀 s")
                self.assertEqual(ui._badge.cget("text"), app.tr("badge_stopped"))
                self.assertEqual(ui._pct_lbl.cget("text"), "30 %")
                # Úprava textu běh zapomene
                ui._src.insert("end", "!")
                ui.update()
                self.assertEqual(tb.tag_nextrange("pending", "1.0"), ())
                self.assertEqual(ui._badge.cget("text"), app.tr("badge_ready"))
            finally:
                ui._on_close()


if __name__ == "__main__":
    unittest.main()
