"""Testy bez okna: psaní, zkratky, nastavení, texty a licence.

Žádné klávesy se neposílají do macOS; engine běží nad simulovanou plochou
a virtuálním časem (viz support.py).
"""

import json
import os
import random
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
                os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]

import Quartz

import docs_writer as app
import licensing
from support import DOC, OTHER, OWN, PLAIN, simulation

SAMPLE = "Příliš žluťoučký kůň úpěl ďábelské ódy. Ano, i s 😀 a 👨‍👩‍👧‍👦!\n\tKonec."


# ── Psaní ─────────────────────────────────────────────────────────────────────

class TypingTests(unittest.TestCase):
    def test_text_arrives_exactly(self):
        with simulation(**PLAIN) as (engine, desk, _):
            engine._run(SAMPLE)
            self.assertEqual(desk.text(), SAMPLE)
            self.assertEqual(engine.status, "completed")
            self.assertEqual(engine.pos, len(SAMPLE))

    def test_text_arrives_exactly_with_every_human_effect(self):
        text = "Autumn came early. Mist lay low, and smoke rose.\n" * 12
        for seed in range(6):
            with simulation(seed=seed, typo_chance=0.3, thinking_chance=0.2,
                            rev_breaks=True, rev_interval=15) as (engine, desk, _):
                engine._run(text)
                self.assertEqual(desk.text(), text)
                self.assertIn("⌫", [key for _, _, key in desk.log])

    def test_typo_never_survives_a_stop(self):
        # Zastavení v libovolném okamžiku nesmí v dokumentu nechat cizí písmeno
        text = "hello world this is a test"
        for step in range(80):
            with simulation(seed=step, typo_chance=1.0, rev_breaks=False) as (engine, desk, clock):
                clock.at(0.05 * step, engine.request_stop)
                engine._run(text)
                self.assertEqual(desk.text(), text[:engine.pos], f"stop v {0.05 * step:.2f} s")

    def test_typo_left_by_focus_loss_is_fixed_on_continue(self):
        with simulation(seed=3, typo_chance=1.0, rev_breaks=False) as (engine, desk, clock):
            def leave():
                desk.front = OTHER
            clock.at(0.02, leave)
            clock.at(3, engine.request_stop)
            engine._run("abcdef")
            self.assertEqual(engine.status, "stopped")
            self.assertEqual(len(desk.text()), engine.pos + 1)   # překlep v dokumentu zůstal
            self.assertEqual(desk.text("Mail"), "")
            # Pokračování ho nejdřív smaže
            desk.front = DOC
            engine._stop_flag.clear()
            engine.typo_chance = 0
            engine._run("abcdef")
            self.assertEqual(desk.text(), "abcdef")

    def test_soft_newlines(self):
        with simulation(**PLAIN, soft_newline=True) as (engine, desk, _):
            engine._run("a\nb")
            self.assertEqual([key for _, _, key in desk.log], ["a", "⇧↩", "b"])

    def test_continue_from_position(self):
        text = "Ahoj 😀 světe"
        with simulation(**PLAIN) as (engine, desk, _):
            engine.pos = 7
            engine._run(text)
            self.assertEqual(desk.text(), text[7:])
            self.assertEqual(engine.status, "completed")

    def test_empty_remainder_completes(self):
        with simulation(**PLAIN) as (engine, desk, _):
            engine._run("\x00")
            self.assertEqual((engine.status, desk.text()), ("completed", ""))

    def test_stop_before_first_character(self):
        with simulation(**PLAIN) as (engine, desk, _):
            engine.stop()
            engine._run("test")
            self.assertEqual(desk.log, [])
            self.assertEqual(engine.status, "stopped")

    def test_failure_is_reported_and_releases_busy_state(self):
        engine = app.TypingEngine(front_app=lambda: DOC)
        with patch.object(engine, "_run", side_effect=RuntimeError("event failed")):
            with self.assertLogs(level="ERROR"):
                engine._run_safely("test")
        self.assertEqual(engine.status, "error")
        self.assertFalse(engine.busy)


class FocusTests(unittest.TestCase):
    """Klávesy smí dostat jen dokument, ve kterém psaní začalo."""

    TEXT = "The quick brown fox jumps over the lazy dog. " * 3

    def test_switching_away_pauses_and_returns(self):
        with simulation(**PLAIN) as (engine, desk, clock):
            seen = []
            def leave(): desk.front = OTHER
            def peek(): seen.append((engine.status, engine.target_name))
            def back(): desk.front = DOC
            clock.at(2.0, leave)
            clock.at(2.2, peek)
            clock.at(9.0, back)
            engine._run(self.TEXT)
            self.assertEqual(desk.text(), self.TEXT)
            self.assertEqual(desk.text("Mail"), "")
            self.assertEqual(seen, [("waiting", "TextEdit")])
            self.assertFalse([t for t, _, _ in desk.log if 2.05 < t < 9.0 + app.RETURN_GRACE - 0.1])

    def test_leaving_during_a_long_pause_shows_up_immediately(self):
        with simulation(typo_chance=0, thinking_chance=0, rev_breaks=False,
                        sentence_pause=2.0) as (engine, desk, clock):
            seen = []
            first_dot = []
            original = desk._press
            def press(key):
                original(key)
                if key == "." and not first_dot:
                    first_dot.append(clock.elapsed)
                    clock.at(clock.elapsed + 0.1, lambda: setattr(desk, "front", OTHER))
                    clock.at(clock.elapsed + 0.3, lambda: seen.append(engine.status))
                    clock.at(clock.elapsed + 4.0, lambda: setattr(desk, "front", DOC))
            with patch.object(app, "type_char", press):
                engine._run("Konec. Dál.")
            self.assertEqual(seen, ["waiting"])
            self.assertEqual(desk.text(), "Konec. Dál.")

    def _switch_and_return(self, *keys):
        """Přepnutí v libovolném okamžiku a po libovolně dlouhém stisku."""
        landed = 0
        text = self.TEXT[:60]
        for seed in range(400):
            hold = (0.02, 0.09, 0.24, 0.4, 1.5)[seed % 5]
            with simulation(seed=seed, wpm=480, rev_breaks=False, typo_chance=0.3) as (engine, desk, clock):
                clock.at(0.5 + seed * 0.0013, lambda: desk.switch_to(OTHER, hold, key=keys[seed % len(keys)]))
                clock.at(5.0, lambda: desk.switch_to(DOC, hold, key=keys[seed % len(keys)]))
                engine._run(text)
                self.assertEqual(desk.text(), text, f"seed {seed}")
                self.assertEqual(desk.text("Mail"), "", f"seed {seed}")
                landed += desk.while_pressed
        self.assertGreater(landed, 10)     # údery těsně po stisku test opravdu trefil

    def test_no_key_is_lost_or_doubled_while_a_click_switches_apps(self):
        self._switch_and_return(0)

    def test_no_key_is_lost_or_doubled_while_a_shortcut_switches_apps(self):
        self._switch_and_return(Quartz.kCGEventFlagMaskCommand, Quartz.kCGEventFlagMaskAlternate,
                                Quartz.kCGEventFlagMaskControl)

    def test_last_key_near_a_switch_is_typed_once(self):
        for step in range(150):
            with simulation(seed=5, wpm=480, jitter=0, **PLAIN) as (engine, desk, clock):
                clock.at(0.12 + step * 0.001, lambda: desk.switch_to(OTHER))
                clock.at(3.0, lambda: desk.switch_to(DOC))
                engine._run("abcdefghij")
                self.assertEqual((desk.text(), desk.text("Mail")), ("abcdefghij", ""), step)

    def test_click_inside_the_document_only_delays(self):
        with simulation(**PLAIN) as (engine, desk, clock):
            seen = []
            clock.at(1.0, lambda: desk.switch_to(DOC, hold=0.6))
            clock.at(1.1, lambda: seen.append(engine.status))
            engine._run(self.TEXT)
            self.assertEqual((desk.text(), seen), (self.TEXT, ["typing"]))
            self.assertFalse([t for t, _, _ in desk.log if 1.02 < t < 1.6 + app.SWITCH_HOLD])

    def test_missed_release_does_not_block_typing_forever(self):
        for kind, flags in ((Quartz.kCGEventLeftMouseDown, 0),
                            (Quartz.kCGEventFlagsChanged, Quartz.kCGEventFlagMaskCommand)):
            with simulation(**PLAIN) as (engine, desk, clock):
                clock.at(1.0, lambda: desk.watch.notice(kind, flags))
                engine._run(self.TEXT)
                self.assertEqual(desk.text(), self.TEXT)
                gap = max(b[0] - a[0] for a, b in zip(desk.log, desk.log[1:]))
                self.assertAlmostEqual(gap, app.HELD_LIMIT, delta=0.5)

    def test_watch_restarted_by_macos_forgets_held_keys(self):
        with simulation() as (_, desk, clock), patch.object(app.Quartz, "CGEventTapEnable") as enable:
            desk.watch.notice(Quartz.kCGEventLeftMouseDown)
            clock.advance(1)
            self.assertTrue(desk.watch.active())
            desk.watch._seen(None, Quartz.kCGEventTapDisabledByTimeout, None, None)
            clock.advance(app.SWITCH_HOLD + 0.01)
            self.assertFalse(desk.watch.active())
            enable.assert_called_once()

    def test_no_gap_while_a_long_press_is_being_released(self):
        # Psací vlákno se smí zeptat i uprostřed zpracování puštění
        with simulation() as (_, desk, clock):
            answers = []

            class Spy(type(desk.watch)):
                def __setattr__(self, name, value):
                    object.__setattr__(self, name, value)
                    if name in ("_button", "_modifier", "_last") and pressed:
                        answers.append(self.active())
            pressed = False
            desk.watch.notice(Quartz.kCGEventLeftMouseDown)
            clock.advance(2)
            desk.watch.__class__, pressed = Spy, True
            desk.watch.notice(Quartz.kCGEventLeftMouseUp)
            clock.advance(0.01)
            self.assertEqual(set(answers), {True})

    def test_random_switches_pauses_and_typos_never_damage_the_text(self):
        keys = (0, 0, Quartz.kCGEventFlagMaskCommand, Quartz.kCGEventFlagMaskControl)
        for seed in range(300):
            plan = random.Random(seed)
            with simulation(seed=seed, wpm=480, typo_chance=0.3, rev_breaks=False) as (engine, desk, clock):
                when = 0.3
                for _ in range(plan.randint(2, 6)):
                    when += plan.uniform(0.05, 1.5)
                    if plan.random() < 0.5:
                        style = dict(hold=plan.choice((0.02, 0.09, 0.5)), key=plan.choice(keys),
                                     lag=plan.choice((0.003, 0.03, 0.1)))
                        clock.at(when, lambda style=style: desk.switch_to(OTHER, **style))
                        when += plan.uniform(0.7, 2.5)
                        clock.at(when, lambda style=style: desk.switch_to(DOC, **style))
                        when += 0.6
                    else:
                        clock.at(when, engine.toggle_pause)
                        when += plan.uniform(0.1, 2)
                        clock.at(when, engine.toggle_pause)
                engine._run(self.TEXT)
                self.assertEqual((desk.text(), desk.text("Mail")), (self.TEXT, ""), f"seed {seed}")

    def test_never_types_into_own_window(self):
        with simulation(**PLAIN) as (engine, desk, clock):
            desk.front = (OWN, "Docs Writer")
            seen = []
            clock.at(3, lambda: seen.append((engine.status, engine.target)))
            clock.at(5, lambda: setattr(desk, "front", DOC))
            engine._run("text")
            self.assertEqual(seen, [("waiting", None)])
            self.assertEqual(desk.text("Docs Writer"), "")
            self.assertEqual(desk.text(), "text")

    def test_unknown_front_app_blocks_typing(self):
        with simulation(**PLAIN) as (engine, desk, clock):
            desk.front = None
            clock.at(2, engine.request_stop)
            engine._run("text")
            self.assertEqual((engine.status, desk.log), ("stopped", []))

    def test_quitting_the_target_waits_for_explicit_continue(self):
        with simulation(**PLAIN) as (engine, desk, clock):
            def quit_target():
                desk.alive.discard(DOC[0])
                desk.front = OTHER
            seen = []
            clock.at(2.0, quit_target)
            clock.at(4.0, lambda: seen.append((engine.status, engine.target)))
            clock.at(5.0, engine.toggle_pause)
            engine._run(self.TEXT)
            self.assertEqual(seen, [("paused", None)])
            # Až po výslovném pokračování píše dál do nové aplikace
            self.assertEqual(desk.text() + desk.text("Mail"), self.TEXT)

    def test_pause_freezes_and_resumes(self):
        with simulation(**PLAIN) as (engine, desk, clock):
            seen = []
            clock.at(2.0, engine.toggle_pause)
            clock.at(8.0, lambda: seen.append(engine.status))
            clock.at(10.0, engine.toggle_pause)
            engine._run(self.TEXT)
            self.assertEqual(seen, ["paused"])
            self.assertEqual(desk.text(), self.TEXT)
            self.assertFalse([t for t, _, _ in desk.log if 2.1 < t < 10.0])

    def test_pause_during_countdown_keeps_document_untouched(self):
        with simulation(delay=4, **PLAIN) as (engine, desk, clock):
            clock.at(1.5, engine.toggle_pause)
            clock.at(20, engine.toggle_pause)
            engine._run("ab")
            self.assertGreater(desk.log[0][0], 20)
            self.assertEqual(desk.text(), "ab")


class FrontAppTests(unittest.TestCase):
    """Kdo dostane klávesy: přední aplikace, nebo panel typu Spotlight."""

    def _front(self, front_pid, holder, running="Spotlight"):
        import AppKit
        front = Mock(processIdentifier=lambda: front_pid, localizedName=lambda: "TextEdit")
        panel = running and Mock(localizedName=lambda: running)
        with patch.object(AppKit, "NSWorkspace") as space, \
                patch.object(AppKit, "NSRunningApplication") as apps, \
                patch.object(app, "_keyboard_pid", return_value=holder) as asked:
            space.sharedWorkspace().frontmostApplication.return_value = front
            apps.runningApplicationWithProcessIdentifier_.return_value = panel
            return app._front_app(), asked.called

    def test_document_in_front(self):
        self.assertEqual(self._front(10, 10)[0], (10, "TextEdit"))

    def test_panel_that_takes_the_keyboard_wins(self):
        self.assertEqual(self._front(10, 30)[0], (30, "Spotlight"))
        self.assertEqual(self._front(10, 30, running=None)[0][0], 30)

    def test_unknown_keyboard_owner_falls_back_to_the_front_app(self):
        self.assertEqual(self._front(10, None)[0], (10, "TextEdit"))

    def test_own_window_is_never_queried(self):
        # Dotaz na vlastní okno by čekal na hlavní vlákno, které může čekat na engine
        self.assertEqual(self._front(os.getpid(), 10), ((os.getpid(), "TextEdit"), False))

    def test_accessibility_errors_mean_unknown(self):
        ax = Mock()
        with patch.object(app, "ApplicationServices", ax), patch.object(app, "_ax_system", None):
            ax.AXUIElementCopyAttributeValue.return_value = (-25204, None)
            self.assertIsNone(app._keyboard_pid())
            ax.AXUIElementCopyAttributeValue.return_value = (0, object())
            ax.AXUIElementGetPid.return_value = (0, 42)
            self.assertEqual(app._keyboard_pid(), 42)
            ax.AXUIElementSetMessagingTimeout.assert_called_once()   # jen poprvé


class TempoTests(unittest.TestCase):
    TEXT = ("Autumn came earlier than anyone expected. Mist lay low over the meadows, "
            "and thin blue smoke rose from the chimneys.\n") * 25

    def _run(self, **style):
        with simulation(**style) as (engine, desk, clock):
            estimate = engine.estimate(app.TextStats(self.TEXT))
            engine._run(self.TEXT)
            self.assertEqual(desk.text(), self.TEXT)
            return clock.elapsed, estimate

    def test_speed_matches_the_slider(self):
        for wpm in (40, 180, 480):
            elapsed, _ = self._run(wpm=wpm, sentence_pause=0, **PLAIN)
            real = len(self.TEXT) / 5 / (elapsed / 60)
            self.assertAlmostEqual(real / wpm, 1.0, delta=0.08, msg=f"{wpm} WPM")

    def test_estimate_matches_reality(self):
        for wpm in (60, 180, 480):
            ratios = []
            for seed in range(5):
                elapsed, estimate = self._run(wpm=wpm, seed=seed)
                ratios.append(estimate / elapsed)
            self.assertAlmostEqual(sum(ratios) / len(ratios), 1.0, delta=0.12, msg=f"{wpm} WPM")

    def test_no_burst_after_a_stall(self):
        # Uspání počítače uprostřed psaní nesmí vypustit dávku kláves
        with simulation(wpm=180, jitter=0, **PLAIN) as (engine, desk, clock):
            clock.at(1.0, lambda: setattr(clock, "now", clock.now + 30))
            engine._run("abcdefghij" * 6)
            after = [t for t, _, _ in desk.log if t > 30]
            self.assertLess(len([t for t in after if t < after[0] + 0.3]), 8)

    def test_stats_subtract(self):
        whole = app.TextStats("Ahoj, světe.\nDál")
        whole.subtract("Ahoj, ")
        rest = app.TextStats("světe.\nDál")
        for name in app.TextStats.__slots__:
            self.assertEqual(getattr(whole, name), getattr(rest, name), name)


class ThreadTests(unittest.TestCase):
    """Skutečné vlákno i hodiny — jen bez kláves."""

    def _engine(self):
        engine = app.TypingEngine(front_app=lambda: DOC)
        engine._own_pid = OWN
        engine.wpm = 480
        return engine

    def test_stop_and_immediate_restart(self):
        engine = self._engine()
        with patch.object(app, "STARTUP_DELAY", 0), patch.object(app, "type_char"):
            engine.start("hello " * 50)
            self.assertTrue(engine.busy)
            engine.stop()
            self.assertEqual(engine.status, "stopped")
            self.assertFalse(engine.busy)
            engine.start("world " * 50)
            self.assertTrue(engine.busy)
            engine.stop()

    def test_restart_never_leaves_two_threads(self):
        engine = self._engine()
        with patch.object(app, "STARTUP_DELAY", 1), patch.object(app, "type_char"):
            engine.start("první")
            first = engine._thread
            engine.stop()
            engine.start("druhý")
            self.assertIsNot(engine._thread, first)
            self.assertFalse(first.is_alive())
            self.assertEqual(engine.total, 5)
            engine.stop()

    def test_run_keeps_the_mac_awake_and_releases_it(self):
        import Foundation
        info = Mock()
        with patch.object(Foundation, "NSProcessInfo", Mock(processInfo=lambda: info)):
            with app._keep_awake():
                info.beginActivityWithOptions_reason_.assert_called_once()
                info.endActivity_.assert_not_called()
            info.endActivity_.assert_called_once()


# ── Text a klávesy ────────────────────────────────────────────────────────────

class TextTests(unittest.TestCase):
    def test_prepare_text(self):
        self.assertEqual(app.prepare_text("a\r\nb\rc\u2028d\u2029e\x0bf"), "a\nb\nc\nd\ne\nf")
        self.assertEqual(app.prepare_text("a\x00\x1b\x7f\ufeffb\t"), "ab\t")
        self.assertEqual(app.prepare_text("e\u0301"), "é")               # NFD z PDF
        self.assertEqual(app.prepare_text("x\ud800y"), "xy")             # osamocený surrogate
        self.assertEqual(app.prepare_text("👨‍👩‍👧 🇨🇿"), "👨‍👩‍👧 🇨🇿")

    def test_graphemes(self):
        for cluster in ("👨‍👩‍👧‍👦", "👍🏽", "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "🇨🇿", "1️⃣", "❤️"):
            self.assertEqual(app.split_graphemes(cluster), [cluster])
        self.assertEqual(app.split_graphemes("🇨🇿🇩🇪"), ["🇨🇿", "🇩🇪"])
        text = "Příliš žluťoučký kůň"
        self.assertEqual("".join(app.split_graphemes(text)), text)

    def test_unicode_uses_utf16_length(self):
        with patch.object(app.Quartz, "CGEventCreateKeyboardEvent"), \
             patch.object(app.Quartz, "CGEventSetFlags"), \
             patch.object(app.Quartz, "CGEventPost"), \
             patch.object(app.Quartz, "CGEventKeyboardSetUnicodeString") as setter:
            app.type_char("😀")
            self.assertEqual([call.args[1] for call in setter.call_args_list], [2, 2])

    def _posted(self, action):
        with patch.object(app.Quartz, "CGEventCreateKeyboardEvent", return_value=Mock()) as create, \
             patch.object(app.Quartz, "CGEventSetFlags") as flags, \
             patch.object(app.Quartz, "CGEventKeyboardSetUnicodeString") as text, \
             patch.object(app.Quartz, "CGEventPost") as post, \
             patch.object(app.time, "sleep"):
            action()
        return ([c.args[1:] for c in create.call_args_list],
                [c.args[1] for c in flags.call_args_list], text.call_args_list, post.call_count)

    def test_keys_ignore_held_modifiers(self):
        created, flags, _, posted = self._posted(lambda: app.type_char("a"))
        self.assertEqual((created, flags, posted), ([(0, True), (0, False)], [0, 0], 2))

    def test_special_keys(self):
        self.assertEqual(self._posted(lambda: app.type_char("\n"))[0][0][0], 36)
        self.assertEqual(self._posted(lambda: app.type_char("\t"))[0][0][0], 48)
        self.assertEqual(self._posted(app.press_backspace)[0][0][0], 51)
        created, flags, _, _ = self._posted(app.press_soft_return)
        self.assertEqual((created[0][0], flags), (36, [app.Quartz.kCGEventFlagMaskShift] * 2))

    def test_nul_is_never_posted(self):
        self.assertEqual(self._posted(lambda: app._post_key(char="\x00"))[3], 0)

    def test_oversized_cluster_is_split(self):
        zalgo = "a" + "\u0301" * 30
        self.assertEqual(self._posted(lambda: app.type_char(zalgo))[3], 2 * len(zalgo))

    def test_typo_candidates(self):
        engine = app.TypingEngine(front_app=lambda: DOC)
        engine.typo_chance = 1.0
        wrong = engine._typo_for("A")
        self.assertTrue(wrong.isupper())
        self.assertIn(wrong.lower(), app._NEIGHBORS["a"])
        self.assertIsNone(engine._typo_for("č"))
        self.assertIsNone(engine._typo_for("!"))


# ── Zkratky ───────────────────────────────────────────────────────────────────

class HotkeyTests(unittest.TestCase):
    def test_labels(self):
        for spec, label in (("<ctrl>+<shift>+v", "⌃⇧V"), ("<esc>", "ESC"),
                            ("<ctrl>++", "⌃+"), ("<cmd>+<alt>+a", "⌘⌥A"), ("<f5>", "F5")):
            self.assertEqual(app._hotkey_label(spec), label)

    def test_validation(self):
        for spec in ("<ctrl>+<shift>+v", "<esc>", "<ctrl>++", "<cmd>+j", "<ctrl>+<space>", "<f5>"):
            self.assertTrue(app._valid_hotkey(spec), spec)
        # Samotný znak nebo Shift+znak by zablokoval psaní v celém systému
        for spec in ("a", " ", "+", "", "<shift>+a", "<shift>+<space>", "<ctrl>", "<foo>+a",
                     "<ctrl>+ab", None, 5):
            self.assertFalse(app._valid_hotkey(spec), spec)

    def test_collisions(self):
        self.assertTrue(app._hotkeys_collide("<ctrl>+<shift>+v", "<shift>+<Ctrl>+V"))
        self.assertFalse(app._hotkeys_collide("<ctrl>+<shift>+v", "<ctrl>+v"))
        self.assertFalse(app._hotkeys_collide("<esc>", "<tab>"))
        self.assertFalse(app._hotkeys_collide("nesmysl", "nesmysl"))

    def test_system_shortcuts_are_reserved(self):
        for spec in ("<cmd>+c", "<cmd>+v", "<cmd>+q", "<cmd>+<space>", "<shift>+<cmd>+z"):
            self.assertTrue(app._reserved_hotkey(spec), spec)
        self.assertFalse(app._reserved_hotkey(app.DEFAULT_HOTKEY_TOGGLE))

    def test_every_named_key_has_a_code(self):
        for spec in ("<esc>", "<f1>", "v", "1"):
            self.assertIsInstance(app._keycode_for(spec), int)

    def test_real_registration_and_conflict(self):
        """Neobvyklá zkratka se zaregistruje; podruhé ji macOS odmítne."""
        spec = "<ctrl>+<alt>+<shift>+<cmd>+<f19>"
        first, second = app.GlobalHotkeys(Mock()), app.GlobalHotkeys(Mock())
        try:
            self.assertTrue(first.set("toggle", spec))
            with self.assertLogs(level="WARNING"):
                self.assertFalse(second.set("toggle", spec))
            first.clear("toggle")
            self.assertTrue(second.set("toggle", spec))
        finally:
            first.close()
            second.close()

    def test_stop_hotkey_only_sets_engine_flags(self):
        # Volá se uprostřed smyčky Tk — sáhnout na Tk by shodilo Python
        ui = Mock()
        app.DocsWriterApp._hotkey_pressed(ui, "stop")
        ui.engine.request_stop.assert_called_once_with()
        ui.after.assert_not_called()

    def test_start_hotkey_goes_through_the_queue(self):
        ui = Mock()
        ui.engine.busy = False
        app.DocsWriterApp._hotkey_pressed(ui, "toggle")
        ui._ui_queue.put.assert_called_once_with(ui._start_from_hotkey)
        ui.after.assert_not_called()


# ── Nastavení, texty, aktualizace, licence ────────────────────────────────────

class SettingsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "dir", "settings.json")
        for name, value in (("CONFIG_DIR", os.path.dirname(self.path)), ("CONFIG_PATH", self.path)):
            patcher = patch.object(app, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_round_trip_leaves_no_temporary_files(self):
        self.assertEqual(app._load_settings(), {})
        cfg = {"language": "en", "wpm": 220, "rev_breaks": False}
        app._save_settings(cfg)
        self.assertEqual(app._load_settings(), cfg)
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["settings.json"])

    def test_damaged_file_is_ignored(self):
        os.makedirs(os.path.dirname(self.path))
        for content in ("", "{", "[1, 2]", "null", "\x00\xff"):
            with open(self.path, "w", encoding="latin-1") as f:
                f.write(content)
            self.assertEqual(app._load_settings(), {})

    def test_numbers_are_clamped(self):
        limits = app.STYLE_LIMITS["wpm"]
        for value in ("180", None, True, float("nan"), float("inf"), [], {}):
            self.assertEqual(app._number(value, *limits), 180)
        self.assertEqual(app._number(99999, *limits), 480)
        self.assertEqual(app._number(-3, *limits), 5)

    def test_defaults_are_inside_limits(self):
        engine = app.TypingEngine(front_app=lambda: DOC)
        for name, (low, high, default) in app.STYLE_LIMITS.items():
            self.assertTrue(low <= default <= high, name)
            self.assertEqual(getattr(engine, name), default, name)


class StringTests(unittest.TestCase):
    def test_languages_share_keys_and_placeholders(self):
        import re
        fields = lambda text: sorted(re.findall(r"{(\w+)}", text))
        for lang in app.LANGUAGES:
            self.assertEqual(set(app.STRINGS[lang]), set(app.STRINGS["cs"]))
            for key, text in app.STRINGS[lang].items():
                self.assertTrue(text.strip(), f"{lang}/{key}")
                self.assertEqual(fields(text), fields(app.STRINGS["cs"][key]), f"{lang}/{key}")

    def test_every_used_key_exists_and_none_is_left_over(self):
        import re
        folder = Path(app.__file__).parent
        source = "".join((folder / name).read_text(encoding="utf-8")
                         for name in ("docs_writer.py", "licensing.py"))
        start, end = source.index("STRINGS = {"), source.index("def tr(")
        body = source[:start] + source[end:]
        quoted = set(re.findall(r"""["']([a-z][a-z0-9_]*)["']""", body))
        dynamic = tuple(re.findall(r'tr\(f"([a-z_]+)\{', body))
        for key in re.findall(r'\btr\("([a-z0-9_]+)"\)', body):
            self.assertIn(key, app.STRINGS["cs"])
        unused = [k for k in app.STRINGS["cs"] if k not in quoted and not k.startswith(dynamic)]
        self.assertEqual(unused, [])

    def test_panel_texts_fit(self):
        from AppKit import NSAttributedString, NSFont, NSFontAttributeName
        def width(text, font):
            return NSAttributedString.alloc().initWithString_attributes_(
                text, {NSFontAttributeName: font}).size().width
        small = NSFont.monospacedDigitSystemFontOfSize_weight_(11.5, 0.0)
        bold = NSFont.systemFontOfSize_weight_(13, 0.3)
        room = app.RunPanel.WIDTH - 62 - 90 - 4
        for lang, strings in app.STRINGS.items():
            for key in ("panel_countdown_sub", "panel_waiting_sub"):
                self.assertLessEqual(width(strings[key], small), room, f"{lang}/{key}")
            for key in ("panel_no_text_sub", "panel_perm_sub"):
                self.assertLessEqual(width(strings[key], small), room + 72, f"{lang}/{key}")
            for text in (strings["panel_countdown"],
                         strings["badge_waiting_app"].format(app="Microsoft Word")):
                self.assertLessEqual(width(text, bold), room, f"{lang}/{text}")


class UpdateTests(unittest.TestCase):
    def test_version_comparison(self):
        for newer, older in (("3.2.2", "3.2.1"), ("3.10.0", "3.9.9"), ("4.0", "3.2.1"),
                             ("3.2.1", "3.2.1-rc2")):
            self.assertTrue(app._is_newer_version(newer, older), newer)
            self.assertFalse(app._is_newer_version(older, newer), older)
        self.assertFalse(app._is_newer_version("3.2.1", "3.2.1"))
        self.assertFalse(app._is_newer_version("", "3.2.1"))
        self.assertFalse(app._is_newer_version("nesmysl", "3.2.1"))

    def _fetch(self, payload, quiet=False):
        ui = Mock()
        response = Mock()
        response.__enter__ = lambda s: s
        response.__exit__ = lambda *a: False
        response.read.return_value = json.dumps(payload).encode()
        with patch.object(app.urllib.request, "urlopen", return_value=response):
            app.DocsWriterApp._fetch_update(ui, quiet)
        ui._ui_queue.put.call_args.args[0]()
        return ui._update_checked.call_args.args[0]

    def test_new_release(self):
        url = f"{app.RELEASES_URL}/tag/v99.0.0"
        self.assertEqual(self._fetch({"tag_name": "v99.0.0", "html_url": url}),
                         {"state": "new", "version": "99.0.0", "url": url})

    def test_foreign_link_is_not_opened(self):
        for url in ("https://evil.example/x", "file:///etc/passwd", None):
            self.assertEqual(self._fetch({"tag_name": "v99.0.0", "html_url": url})["url"],
                             app.RELEASES_URL)

    def test_broken_answer(self):
        for payload in ({}, [], {"tag_name": None}):
            with self.assertLogs(level="WARNING"):
                self.assertEqual(self._fetch(payload), {"state": "failed"})
            with self.assertLogs(level="WARNING"):
                self.assertIsNone(self._fetch(payload, quiet=True))


class PermissionTests(unittest.TestCase):
    def test_failed_check_does_not_claim_permission(self):
        with patch("ApplicationServices.AXIsProcessTrustedWithOptions", side_effect=RuntimeError):
            with self.assertLogs(level="ERROR"):
                self.assertFalse(app._accessibility_ok())

    def test_source_run_never_resets_permissions(self):
        with patch.object(app.subprocess, "run") as run:
            app._reset_own_permission()
            run.assert_not_called()

    def test_bundle_resets_only_itself(self):
        with patch.object(app, "_is_bundled", return_value=True), \
             patch.object(app.subprocess, "run") as run:
            app._reset_own_permission()
            self.assertEqual(run.call_args.args[0],
                             ["/usr/bin/tccutil", "reset", "Accessibility", app.BUNDLE_ID])


class LicensingTests(unittest.TestCase):
    def test_disabled_paywall_touches_nothing(self):
        with patch.object(licensing, "_load") as load:
            self.assertFalse(licensing.LICENSING_ENABLED)
            self.assertTrue(licensing.allow_typing())
            load.assert_not_called()

    def test_dates(self):
        now = datetime.now(timezone.utc)
        self.assertAlmostEqual(licensing._days_since((now - timedelta(days=5)).isoformat()),
                               5.0, delta=0.1)
        for value in ((now + timedelta(days=100)).isoformat(), "", None, "nesmysl"):
            self.assertEqual(licensing._days_since(value), float("inf"))

    def test_trial_starts_with_seven_days(self):
        with patch.object(licensing, "LICENSING_ENABLED", True), \
             patch.object(licensing, "_load",
                          return_value={"first_run": licensing._now_utc().isoformat()}):
            state = licensing.get_state()
            self.assertEqual((state.status, state.days_left), ("trial", 7))


if __name__ == "__main__":
    unittest.main()
