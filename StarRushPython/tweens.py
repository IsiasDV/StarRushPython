"""Easing functions and tween manager matching GDevelop's TweenBehavior."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Any


def _clamp01(t: float) -> float:
    return 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)


def ease_linear(t: float) -> float:
    return _clamp01(t)


def ease_in_out_sine(t: float) -> float:
    t = _clamp01(t)
    return -(math.cos(math.pi * t) - 1.0) / 2.0


def ease_to(t: float) -> float:
    """Quadratic/cubic ease-out matching GDevelop 'easeTo' feel."""
    t = _clamp01(t)
    return 1.0 - (1.0 - t) ** 3


def ease_elastic(t: float) -> float:
    t = _clamp01(t)
    if t == 0.0 or t == 1.0:
        return t
    c4 = (2.0 * math.pi) / 3.0
    return (2.0 ** (-10.0 * t)) * math.sin((t * 10.0 - 0.75) * c4) + 1.0


def ease_bounce(t: float) -> float:
    t = _clamp01(t)
    n1 = 7.5625
    d1 = 2.75
    if t < 1.0 / d1:
        return n1 * t * t
    elif t < 2.0 / d1:
        t -= 1.5 / d1
        return n1 * t * t + 0.75
    elif t < 2.5 / d1:
        t -= 2.25 / d1
        return n1 * t * t + 0.9375
    else:
        t -= 2.625 / d1
        return n1 * t * t + 0.984375


def ease_swing_from(t: float) -> float:
    t = _clamp01(t)
    s = 1.70158
    return t * t * ((s + 1.0) * t - s)


def ease_swing_to(t: float) -> float:
    t = _clamp01(t)
    s = 1.70158
    t -= 1.0
    return t * t * ((s + 1.0) * t + s) + 1.0


def ease_swing_from_to(t: float) -> float:
    t = _clamp01(t)
    s = 1.70158 * 1.525
    t *= 2.0
    if t < 1.0:
        return 0.5 * (t * t * ((s + 1.0) * t - s))
    t -= 2.0
    return 0.5 * (t * t * ((s + 1.0) * t + s) + 2.0)


EASINGS: dict[str, Callable[[float], float]] = {
    "linear": ease_linear,
    "elastic": ease_elastic,
    "bounce": ease_bounce,
    "swingFrom": ease_swing_from,
    "swingTo": ease_swing_to,
    "swingFromTo": ease_swing_from_to,
    "easeTo": ease_to,
    "easeInOutSine": ease_in_out_sine,
}


@dataclass
class _Tween:
    name: str
    target: Any
    start: float
    end: float
    duration: float
    easing: Callable[[float], float]
    setter: Callable[[float], None]
    on_complete: Callable[[], None] | None = None
    elapsed: float = 0.0
    finished: bool = False


class TweenManager:
    """Tracks active tweens and supports GDevelop-style HasFinished checks."""

    def __init__(self) -> None:
        self._tweens: list[_Tween] = []
        self._finished_names: set[tuple[int, str]] = set()
        self._timers: list[tuple[float, Callable[[], None]]] = []

    def add(
        self,
        target: Any,
        name: str,
        start: float,
        end: float,
        duration: float,
        easing: str = "linear",
        setter: Callable[[float], None] | None = None,
        on_complete: Callable[[], None] | None = None,
    ) -> None:
        # Replace any existing tween with same (target, name)
        key = (id(target), name)
        self._finished_names.discard(key)
        self._tweens = [tw for tw in self._tweens if not (id(tw.target) == id(target) and tw.name == name)]

        fn = EASINGS.get(easing, ease_linear)
        if setter is None:
            setter = lambda _v: None

        tw = _Tween(
            name=name,
            target=target,
            start=float(start),
            end=float(end),
            duration=max(0.0001, float(duration)),
            easing=fn,
            setter=setter,
            on_complete=on_complete,
        )
        self._tweens.append(tw)

    def after(self, delay: float, callback: Callable[[], None]) -> None:
        """Schedule a GDevelop Wait(seconds) callback."""
        self._timers.append([max(0.0, float(delay)), callback])  # type: ignore[arg-type]

    def has_finished(self, target: Any, name: str) -> bool:
        return (id(target), name) in self._finished_names

    def cancel(self, target: Any, name: str | None = None) -> None:
        """Cancel active tween(s) for target (all names if name is None)."""
        tid = id(target)
        if name is None:
            self._tweens = [tw for tw in self._tweens if id(tw.target) != tid]
            self._finished_names = {k for k in self._finished_names if k[0] != tid}
        else:
            self._tweens = [tw for tw in self._tweens if not (id(tw.target) == tid and tw.name == name)]
            self._finished_names.discard((tid, name))

    def cancel_prefix(self, prefix: str) -> None:
        """Cancel all active tweens whose name starts with prefix."""
        self._tweens = [tw for tw in self._tweens if not tw.name.startswith(prefix)]
        self._finished_names = {k for k in self._finished_names if not k[1].startswith(prefix)}

    def clear(self) -> None:
        self._tweens.clear()
        self._finished_names.clear()
        self._timers.clear()

    def update(self, dt: float) -> None:
        # Update delayed callbacks
        if self._timers:
            remaining: list[Any] = []
            due: list[Callable[[], None]] = []
            for entry in self._timers:
                entry[0] -= dt
                if entry[0] <= 0.0:
                    due.append(entry[1])
                else:
                    remaining.append(entry)
            self._timers = remaining
            for cb in due:
                cb()

        # Update tweens
        if not self._tweens:
            return
        active: list[_Tween] = []
        completed: list[_Tween] = []
        for tw in self._tweens:
            tw.elapsed += dt
            progress = min(1.0, tw.elapsed / tw.duration)
            val = tw.start + (tw.end - tw.start) * tw.easing(progress)
            try:
                tw.setter(val)
            except Exception as exc:
                msg = str(exc).lower()
                if "destroyed" in msg or "empty" in msg or "nonetype" in msg:
                    # Drop dangling tween whose target entity was destroyed.
                    continue
                raise
            if progress >= 1.0:
                tw.finished = True
                completed.append(tw)
            else:
                active.append(tw)
        self._tweens = active
        for tw in completed:
            self._finished_names.add((id(tw.target), tw.name))
            if tw.on_complete is not None:
                tw.on_complete()
