"""Společné pomůcky testů. Žádná klávesa se nikdy nepošle do macOS."""

import heapq
import itertools
import random
import time
from contextlib import ExitStack, contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import docs_writer as app

OWN = 999_001          # pid „okna Docs Writeru“ v simulaci
DOC = (10, "TextEdit")
OTHER = (20, "Mail")


class Clock:
    """Virtuální čas: minuty psaní proběhnou v testu za zlomek sekundy."""

    def __init__(self):
        self.now = 1000.0
        self._events = []
        self._order = itertools.count()

    def at(self, seconds, action):
        """Naplánuje událost za `seconds` od začátku."""
        heapq.heappush(self._events, (1000.0 + seconds, next(self._order), action))

    def advance(self, seconds):
        end = self.now + max(0.0, seconds)
        while self._events and self._events[0][0] <= end:
            when, _, action = heapq.heappop(self._events)
            self.now = max(self.now, when)
            action()
        self.now = max(self.now, end)      # událost mohla hodiny posunout (uspání)

    def monotonic(self):
        return self.now

    @property
    def elapsed(self):
        return self.now - 1000.0


class Flag:
    """threading.Event, který při čekání posouvá virtuální čas."""

    def __init__(self, clock):
        self._clock, self._set = clock, False

    def is_set(self):
        return self._set

    def set(self):
        self._set = True

    def clear(self):
        self._set = False

    def wait(self, timeout=None):
        if not self._set:
            self._clock.advance(0.05 if timeout is None else timeout)
        return self._set


class FakeWatch:
    """Sledování kliknutí: engine se o něm dozví o pár milisekund později."""

    DELAY = 0.004

    def __init__(self, clock):
        self.clock, self.pressed_at, self._clicked = clock, -99.0, -99.0

    def click(self):
        when = self.clock.now
        self._clicked = when
        def noticed():
            self.pressed_at = when
        self.clock.at(self.clock.elapsed + self.DELAY, noticed)

    def active(self):
        return self.DELAY <= self.clock.now - self._clicked < app.SWITCH_HOLD

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        pass


class Desk:
    """Simulovaná plocha: která aplikace je vpředu a co se do které napsalo."""

    def __init__(self, clock):
        self.clock = clock
        self.watch = FakeWatch(clock)
        self.front = DOC
        self.typed = {}            # název aplikace → znaky
        self.log = []              # (čas, aplikace, klávesa)
        self.alive = {DOC[0], OTHER[0], OWN}
        self.lost = []             # klávesy, které spadly do mezery při přepínání
        self.gap = (-1.0, -1.0)

    def click_to(self, app_, lag=0.08):
        """Kliknutí do jiné aplikace: klávesy tam míří hned, ale macOS novou
        aplikaci ohlásí až po chvíli."""
        now = self.clock.elapsed
        self.watch.click()
        if app_ != self.front:
            self.gap = (now, now + lag)
            self.clock.at(now + lag, lambda: setattr(self, "front", app_))

    def _press(self, key):
        self.clock.advance(app.KEY_HOLD)
        if self.gap[0] <= self.clock.elapsed - app.KEY_HOLD < self.gap[1]:
            self.lost.append(key)
            return
        name = self.front[1]
        self.log.append((self.clock.elapsed, name, key))
        buffer = self.typed.setdefault(name, [])
        if key == "⌫":
            if buffer:
                buffer.pop()
        else:
            buffer.append(key)

    def text(self, name=DOC[1]):
        return "".join(self.typed.get(name, []))


@contextmanager
def simulation(delay=0, seed=1, **style):
    """Engine nad virtuálním časem a plochou; vrací (engine, desk, clock)."""
    clock = Clock()
    desk = Desk(clock)
    random.seed(seed)
    with ExitStack() as stack:
        for patcher in (
                patch.object(app, "time", SimpleNamespace(
                    monotonic=clock.monotonic, sleep=clock.advance, time=time.time)),
                patch.object(app, "STARTUP_DELAY", delay),
                patch.object(app, "type_char", desk._press),
                patch.object(app, "press_backspace", lambda: desk._press("⌫")),
                patch.object(app, "press_soft_return", lambda: desk._press("⇧↩")),
                patch.object(app, "_pid_alive", lambda pid: pid in desk.alive)):
            stack.enter_context(patcher)
        engine = app.TypingEngine(front_app=lambda: desk.front, watch=desk.watch)
        engine._own_pid = OWN
        engine._stop_flag, engine._pause_flag = Flag(clock), Flag(clock)
        for name, value in style.items():
            setattr(engine, name, value)
        yield engine, desk, clock


PLAIN = dict(typo_chance=0, rev_breaks=False, thinking_chance=0)
