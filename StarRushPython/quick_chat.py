"""Simple synced Quick-Chat overlay (Select / Back / Tab / C) for Project Cubed Party."""

from __future__ import annotations

from typing import Any
from ursina import Entity, Text, camera, color, held_keys, mouse
from ursina.shaders import unlit_shader

from coords import color_rgb
from network import net_manager

QUICK_CHAT_MESSAGES: tuple[str, ...] = (
    "Hi!",
    "Ready!",
    "Let's go!",
    "Good game!",
    "Nice one!",
    "Hold on!",
    "Wait for me!",
    "Watch out!",
    "Rematch?",
    "LOL!",
)

_SLOT_COLORS: dict[int, tuple[int, int, int]] = {
    1: (110, 210, 255),
    2: (255, 145, 110),
    3: (255, 225, 95),
    4: (135, 245, 150),
}


def _is_chat_allowed_scene(manager: Any) -> bool:
    cur = getattr(manager, "current", None)
    if cur is None:
        return False
    cls = cur.__class__.__name__
    if cls == "TitleToGameScene":
        # Allow in 3D lobby or multiplayer lobby menu (not plain title screen)
        return bool(getattr(cur, "lobby_loaded", False))
    if cls in ("MenuSelect2D", "MenuSelect2DScene", "ScrambledGames", "ScrambledGamesScene"):
        # Covers MP lobby menu, character select, minigame select, map select,
        # Scramble Party map, and Scramble Party results (winner screen)
        return True
    name = str(getattr(cur, "name", "") or "")
    return name in ("MenuSelect2D", "ScrambledGames")


class QuickChatPreset:
    """Global quick-chat picker and compact bottom-left chatbox synced over net_manager."""

    MAX_LINES = 5
    FADE_AFTER = 9.0

    def __init__(self) -> None:
        self.menu_open: bool = False
        self.cursor: int = 0
        self._guard: float = 0.0
        self._messages: list[tuple[int, str, float]] = []  # (slot, text, age_seconds)
        self._pill_bg: Entity | None = None
        self._pill_lbl: Text | None = None
        self._log_bg: Entity | None = None
        self._log_texts: list[Text] = []
        self._menu_bg: Entity | None = None
        self._menu_title: Text | None = None
        self._menu_rows: list[Entity] = []
        self._menu_labels: list[Text] = []
        self._built: bool = False
        self._prev_tab: bool = False
        self._prev_c: bool = False
        self._prev_mouse_left: bool = False

    def _ensure_ui(self) -> None:
        if self._built:
            return
        self._built = True

        # Subtle toggle pill (bottom-left)
        self._pill_bg = Entity(
            parent=camera.ui,
            model="quad",
            collider="box",
            position=(-0.74, -0.44, -0.78),
            scale=(0.24, 0.048),
            color=color.rgba(*color_rgb(24, 30, 46, 200)),
            shader=unlit_shader,
            enabled=False,
        )
        self._pill_lbl = Text(
            text="[Select] Chat",
            origin=(0, 0),
            position=(-0.74, -0.44, -0.79),
            scale=0.82,
            color=color.rgba(*color_rgb(235, 242, 255)),
            enabled=False,
        )

        # Compact chat log box (above pill)
        self._log_bg = Entity(
            parent=camera.ui,
            model="quad",
            position=(-0.60, -0.30, -0.77),
            scale=(0.52, 0.21),
            color=color.rgba(*color_rgb(16, 20, 32, 185)),
            shader=unlit_shader,
            enabled=False,
        )
        for i in range(self.MAX_LINES):
            t = Text(
                text="",
                origin=(-0.5, 0),
                position=(-0.835, -0.22 - i * 0.038, -0.79),
                scale=0.78,
                color=color.white,
                enabled=False,
            )
            self._log_texts.append(t)

        # Quick-chat picker panel
        n = len(QUICK_CHAT_MESSAGES)
        row_h = 0.042
        panel_h = 0.09 + n * row_h
        panel_y = -0.39 + panel_h * 0.5
        self._menu_bg = Entity(
            parent=camera.ui,
            model="quad",
            position=(-0.66, panel_y, -0.82),
            scale=(0.40, panel_h),
            color=color.rgba(*color_rgb(20, 26, 44, 232)),
            shader=unlit_shader,
            enabled=False,
        )
        self._menu_title = Text(
            text="QUICK CHAT",
            origin=(0, 0),
            position=(-0.66, panel_y + panel_h * 0.5 - 0.032, -0.84),
            scale=0.92,
            color=color.rgba(*color_rgb(255, 224, 96)),
            enabled=False,
        )
        top_row_y = panel_y + panel_h * 0.5 - 0.075
        for i, msg in enumerate(QUICK_CHAT_MESSAGES):
            ry = top_row_y - i * row_h
            bg = Entity(
                parent=camera.ui,
                model="quad",
                collider="box",
                position=(-0.66, ry, -0.83),
                scale=(0.36, row_h - 0.005),
                color=color.rgba(*color_rgb(46, 56, 86, 220)),
                shader=unlit_shader,
                enabled=False,
            )
            lbl = Text(
                text=msg,
                origin=(0, 0),
                position=(-0.66, ry, -0.84),
                scale=0.80,
                color=color.white,
                enabled=False,
            )
            self._menu_rows.append(bg)
            self._menu_labels.append(lbl)

    def _set_menu_visible(self, vis: bool) -> None:
        self.menu_open = bool(vis)
        if not self._built:
            return
        if self._menu_bg is not None:
            self._menu_bg.enabled = self.menu_open
        if self._menu_title is not None:
            self._menu_title.enabled = self.menu_open
        for bg in self._menu_rows:
            bg.enabled = self.menu_open
        for lbl in self._menu_labels:
            lbl.enabled = self.menu_open

    def _hide_all(self) -> None:
        self._set_menu_visible(False)
        if not self._built:
            return
        if self._pill_bg is not None:
            self._pill_bg.enabled = False
        if self._pill_lbl is not None:
            self._pill_lbl.enabled = False
        if self._log_bg is not None:
            self._log_bg.enabled = False
        for t in self._log_texts:
            t.enabled = False

    def push_message(self, slot: int, text: str) -> None:
        clean = str(text or "").strip()[:48]
        if not clean:
            return
        self._messages.append((max(1, min(4, int(slot or 1))), clean, 0.0))
        if len(self._messages) > self.MAX_LINES:
            self._messages = self._messages[-self.MAX_LINES:]

    def send_message(self, text: str) -> None:
        slot = int(getattr(net_manager, "local_slot", 1) or 1)
        clean = str(text or "").strip()[:48]
        if not clean:
            return
        self.push_message(slot, clean)
        if net_manager.mode in ("host", "client"):
            net_manager.broadcast_or_send({
                "type": "chat_msg",
                "slot": slot,
                "text": clean,
            })

    def update(self, dt: float, manager: Any, inp: Any) -> bool:
        """Returns True when the chat picker menu is open and consuming input."""
        dt = min(float(dt), 0.05)

        # Always drain incoming chat messages (works in host, client, and relay)
        if hasattr(net_manager, "pop_chat_messages"):
            for cm in net_manager.pop_chat_messages():
                self.push_message(int(cm.get("slot", 1) or 1), str(cm.get("text", "")))

        # Age existing messages
        if self._messages:
            self._messages = [(s, txt, age + dt) for (s, txt, age) in self._messages]

        allowed = _is_chat_allowed_scene(manager)
        if not allowed:
            self._hide_all()
            return False

        self._ensure_ui()
        if self._guard > 0.0:
            self._guard = max(0.0, self._guard - dt)

        tab_now = bool(held_keys.get("tab", 0))
        c_now = bool(held_keys.get("c", 0))
        mouse_now = bool(mouse.left)
        tab_just = tab_now and not self._prev_tab
        c_just = c_now and not self._prev_c
        mouse_just = mouse_now and not self._prev_mouse_left
        self._prev_tab = tab_now
        self._prev_c = c_now
        self._prev_mouse_left = mouse_now

        # Show toggle pill
        if self._pill_bg is not None:
            self._pill_bg.enabled = True
            self._pill_bg.color = color.rgba(
                *color_rgb(56, 86, 148, 225) if (self.menu_open or self._pill_bg.hovered)
                else color_rgb(24, 30, 46, 200)
            )
        if self._pill_lbl is not None:
            self._pill_lbl.enabled = True

        # Toggle menu with Select (BACK), Tab, C, or clicking the pill
        pill_clicked = bool(self._pill_bg is not None and self._pill_bg.hovered and mouse_just)
        toggle_pressed = (
            inp.button_just_pressed(1, "BACK")
            or tab_just
            or c_just
            or pill_clicked
        )
        if toggle_pressed and self._guard <= 0.0:
            self._set_menu_visible(not self.menu_open)
            self._guard = 0.16
            return self.menu_open

        # Render chatbox log (visible while menu open or while any line is fresh)
        recent = [m for m in self._messages if self.menu_open or m[2] < self.FADE_AFTER]
        show_log = bool(recent) and (not self.menu_open)
        if self._log_bg is not None:
            self._log_bg.enabled = show_log
        for i, t in enumerate(self._log_texts):
            if show_log and i < len(recent):
                s, txt, age = recent[i]
                alpha = 1.0 if age < (self.FADE_AFTER - 1.5) else max(0.0, (self.FADE_AFTER - age) / 1.5)
                rgb = _SLOT_COLORS.get(s, (240, 240, 240))
                t.text = f"P{s}: {txt}"
                t.color = color.rgba(rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0, alpha)
                t.enabled = True
            else:
                t.enabled = False

        if not self.menu_open:
            return False

        # Menu navigation & selection
        n = len(QUICK_CHAT_MESSAGES)
        if inp.axis_pushed_once(1, "Up"):
            self.cursor = (self.cursor - 1) % n
        elif inp.axis_pushed_once(1, "Down"):
            self.cursor = (self.cursor + 1) % n

        picked: int | None = None
        for i, bg in enumerate(self._menu_rows):
            if bg.hovered:
                self.cursor = i
                if mouse_just and self._guard <= 0.0:
                    picked = i
            foc = (i == self.cursor)
            bg.color = (
                color.rgba(*color_rgb(92, 138, 224, 242))
                if foc else color.rgba(*color_rgb(46, 56, 86, 210))
            )
            self._menu_labels[i].color = color.rgba(*color_rgb(255, 244, 150)) if foc else color.white

        if self._guard <= 0.0 and inp.button_just_pressed(1, "B"):
            self._set_menu_visible(False)
            self._guard = 0.16
            return True

        if picked is None and self._guard <= 0.0 and inp.button_just_pressed(1, "A"):
            picked = self.cursor

        if picked is not None:
            self.send_message(QUICK_CHAT_MESSAGES[picked])
            self._set_menu_visible(False)
            self._guard = 0.20
            return True

        return True
