"""Unified keyboard + auto-detecting gamepad input adapter mirroring GDevelop Gamepads extension."""

from __future__ import annotations

import time
from typing import Any

try:
    import pygame
    HAS_PYGAME = True
except ImportError:
    HAS_PYGAME = False


class InputHandler:
    """Polls up to 4 gamepads (via pygame) with automatic hot-plug detection and keyboard fallback for P1.

    Button mapping:
      - A:    Enter / Space / Gamepad Button 0  (Confirm in menus, Jump in minigames)
      - B:    F / Shift / X / Gamepad Button 1  (Punch action in minigames)
      - BACK:  Escape / Gamepad Button 6 (Back)   (Return / Close Settings)
      - START: Escape / Gamepad Button 7 (Start)  (Toggle Pause Menu)
    """

    def __init__(self) -> None:
        self.joysticks: list[Any] = []
        self._joystick_ids: dict[int, Any] = {}
        self._prev_buttons: dict[tuple[int, str], bool] = {}
        self._prev_axes: dict[tuple[int, str], bool] = {}
        self._curr_buttons: dict[tuple[int, str], bool] = {}
        self._curr_axes: dict[tuple[int, str], bool] = {}
        self._move_vec: dict[int, tuple[float, float]] = {}
        self._last_scan_time: float = 0.0
        self._scan_interval: float = 0.5  # seconds between automatic hot-plug checks

        if HAS_PYGAME:
            try:
                if not pygame.get_init():
                    pygame.init()
                if not pygame.joystick.get_init():
                    pygame.joystick.init()
                self.refresh_controllers()
            except Exception:
                self.joysticks = []

    def refresh_controllers(self) -> int:
        """Scan for newly plugged-in or disconnected controllers and rebuild the 1..4 player list."""
        if not HAS_PYGAME:
            return 0
        try:
            if not pygame.joystick.get_init():
                pygame.joystick.init()
            # Consume hot-plug events if pygame event queue is active
            joy_events = []
            for evt_name in ("JOYDEVICEADDED", "JOYDEVICEREMOVED"):
                evt_type = getattr(pygame, evt_name, None)
                if evt_type is not None:
                    joy_events.append(evt_type)
            if joy_events:
                for evt in pygame.event.get(joy_events):
                    _ = evt

            count = min(4, pygame.joystick.get_count())
            active: list[Any] = []
            for i in range(count):
                try:
                    js = pygame.joystick.Joystick(i)
                    if not js.get_init():
                        js.init()
                    active.append(js)
                except Exception:
                    continue
            self.joysticks = active
            self._last_scan_time = time.monotonic()
            return len(self.joysticks)
        except Exception:
            return len(self.joysticks)

    def _auto_detect_controllers(self) -> None:
        if not HAS_PYGAME:
            return
        now = time.monotonic()
        if now - self._last_scan_time < self._scan_interval:
            return
        self._last_scan_time = now
        try:
            # Check count mismatch or hot-plug events quickly
            dirty = False
            for evt_name in ("JOYDEVICEADDED", "JOYDEVICEREMOVED"):
                evt_type = getattr(pygame, evt_name, None)
                if evt_type is not None and pygame.event.get([evt_type]):
                    dirty = True
            current_count = min(4, pygame.joystick.get_count())
            if dirty or current_count != len(self.joysticks):
                self.refresh_controllers()
        except Exception:
            pass

    def connected_count(self) -> int:
        return max(1, len(self.joysticks))

    def controller_names(self) -> list[str]:
        names: list[str] = []
        for js in self.joysticks:
            try:
                names.append(str(js.get_name()))
            except Exception:
                names.append("Controller")
        return names

    def controller_is_connected(self, player_index_1based: int) -> bool:
        if player_index_1based == 1:
            return True
        return len(self.joysticks) >= player_index_1based

    def begin_frame(self, held_keys: dict[str, int] | None = None) -> None:
        self._prev_buttons = dict(self._curr_buttons)
        self._prev_axes = dict(self._curr_axes)
        self._curr_buttons.clear()
        self._curr_axes.clear()
        self._move_vec.clear()

        hk = held_keys or {}
        def k(name: str) -> bool:
            return bool(hk.get(name, 0))

        # Keyboard bindings for P1
        a_pressed = k("enter") or k("space")
        b_pressed = k("f") or k("left shift") or k("right shift") or k("shift") or k("x")
        back_pressed = k("escape")
        start_pressed = k("escape")

        mx = 0.0
        my = 0.0
        if k("left arrow") or k("a"):
            mx -= 1.0
        if k("right arrow") or k("d"):
            mx += 1.0
        if k("up arrow") or k("w"):
            my += 1.0
        if k("down arrow") or k("s"):
            my -= 1.0

        self._curr_buttons[(1, "A")] = a_pressed
        self._curr_buttons[(1, "B")] = b_pressed
        self._curr_buttons[(1, "X")] = k("e") or k("c") or k("r")
        self._curr_buttons[(1, "BACK")] = back_pressed
        self._curr_buttons[(1, "START")] = start_pressed
        self._curr_buttons[(1, "Click_Stick_Left")] = k("f1") or k("q")
        self._curr_buttons[(1, "Click_Stick_Right")] = k("f2") or k("e")
        self._curr_axes[(1, "Left")] = mx < -0.5
        self._curr_axes[(1, "Right")] = mx > 0.5
        self._curr_axes[(1, "Up")] = my > 0.5
        self._curr_axes[(1, "Down")] = my < -0.5
        self._move_vec[1] = (mx, my)

        if HAS_PYGAME:
            try:
                pygame.event.pump()
                self._auto_detect_controllers()
                for idx, js in enumerate(self.joysticks, start=1):
                    if not js.get_init():
                        continue
                    if js.get_numbuttons() > 0 and js.get_button(0):
                        self._curr_buttons[(idx, "A")] = True
                    if js.get_numbuttons() > 1 and js.get_button(1):
                        self._curr_buttons[(idx, "B")] = True
                    if (js.get_numbuttons() > 2 and js.get_button(2)) or (js.get_numbuttons() > 3 and js.get_button(3)):
                        self._curr_buttons[(idx, "X")] = True
                    if js.get_numbuttons() > 6 and js.get_button(6):
                        self._curr_buttons[(idx, "BACK")] = True
                    if js.get_numbuttons() > 7 and js.get_button(7):
                        self._curr_buttons[(idx, "START")] = True
                    if js.get_numbuttons() > 8 and js.get_button(8):
                        self._curr_buttons[(idx, "Click_Stick_Left")] = True
                    if js.get_numbuttons() > 9 and js.get_button(9):
                        self._curr_buttons[(idx, "Click_Stick_Right")] = True
                    ax = js.get_axis(0) if js.get_numaxes() > 0 else 0.0
                    ay = -js.get_axis(1) if js.get_numaxes() > 1 else 0.0
                    hx, hy = (0, 0)
                    if js.get_numhats() > 0:
                        hx, hy = js.get_hat(0)
                    if hx != 0 or hy != 0:
                        self._move_vec[idx] = (float(hx), float(hy))
                    elif abs(ax) > 0.2 or abs(ay) > 0.2:
                        self._move_vec[idx] = (ax, ay)
                    if ax < -0.5 or hx < 0:
                        self._curr_axes[(idx, "Left")] = True
                    elif ax > 0.5 or hx > 0:
                        self._curr_axes[(idx, "Right")] = True
                    if ay > 0.5 or hy > 0:
                        self._curr_axes[(idx, "Up")] = True
                    elif ay < -0.5 or hy < 0:
                        self._curr_axes[(idx, "Down")] = True
            except Exception:
                # If a controller was yanked mid-read, immediately rescan next pass
                self.refresh_controllers()

    def get_move_vector(self, player: int = 1) -> tuple[float, float]:
        return self._move_vec.get(player, (0.0, 0.0))

    def button_pressed(self, player: int, button: str) -> bool:
        return self._curr_buttons.get((player, button), False)

    def button_just_pressed(self, player: int, button: str) -> bool:
        return self._curr_buttons.get((player, button), False) and not self._prev_buttons.get((player, button), False)

    def button_just_released(self, player: int, button: str) -> bool:
        return self._prev_buttons.get((player, button), False) and not self._curr_buttons.get((player, button), False)

    def axis_pushed_once(self, player: int, direction: str) -> bool:
        return self._curr_axes.get((player, direction), False) and not self._prev_axes.get((player, direction), False)

    def axis_held(self, player: int, direction: str) -> bool:
        return self._curr_axes.get((player, direction), False)
