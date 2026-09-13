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
                ui._drag_window(Mock(x_root=120, y_root=110))
                ui.update()
                self.assertEqual(ui.winfo_x(), origin[0] + 20)
                self.assertEqual(ui.winfo_y(), origin[1] + 10)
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
                    self.assertGreater(ui._out.winfo_width(), 200)
                    self.assertGreater(ui._start_btn.winfo_width(), 100)
                    ui._open_tutorial()
                    ui.update()
                    self.assertTrue(ui._tut_win.winfo_exists())
                ui._clear_text()
                self.assertEqual(ui._start_btn.cget("state"), "disabled")
            finally:
                ui._on_close()
                faulthandler.cancel_dump_traceback_later()


if __name__ == "__main__":
    unittest.main()
