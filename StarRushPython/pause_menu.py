"""Reusable global Pause Menu preset (Start / Escape) for Project Cubed Party."""

from __future__ import annotations

from typing import Any

from ursina import Entity, Text, camera, color, destroy, mouse
from ursina.shaders import unlit_shader

from coords import color_rgb
from data.assets import FONT_PARTY_CONFETTI
from network import net_manager
from state import state

PAUSEABLE_SCENES = {
    "ScrambledGames",
    "LinearGames",
    "MiniGames",
    "SwiftAscend",
    "BossStomp",
    "SilenceBehStreet",
    "Unnamed1v3",
    "HideChocoSeek",
}


class PauseMenuPreset:
    """Global overlay pause menu opened with Start (controller btn 7) or Escape."""

    def __init__(self) -> None:
        self.is_open: bool = False
        self._cursor: int = 0
        self._guard: float = 0.0
        self._swallow_frames: int = 0
        self._options: list[tuple[str, str]] = []
        self._panel: Entity | None = None
        self._backdrop: Entity | None = None
        self._title: Text | None = None
        self._hint: Text | None = None
        self._row_bgs: list[Entity] = []
        self._row_txts: list[Text] = []

    def _build_options(self) -> list[tuple[str, str]]:
        opts = [
            ("resume", "Resume"),
            ("char_select", "Return to Character Select"),
            ("exit_mode", "Exit Mode"),
        ]
        if net_manager.mode in ("host", "client"):
            opts.append(("exit_lobby", "Exit Lobby"))
        return opts

    def open(self, scene_name: str = "") -> None:
        self.close()
        self._options = self._build_options()
        self._cursor = 0
        self._guard = 0.25
        self.is_open = True

        n = len(self._options)
        panel_h = 0.18 + 0.095 * n

        self._backdrop = Entity(
            parent=camera.ui,
            model="quad",
            position=(0.0, 0.0, -0.88),
            scale=(2.4, 1.6),
            color=color.rgba(*color_rgb(0, 0, 0, 145)),
            shader=unlit_shader,
        )
        self._panel = Entity(
            parent=camera.ui,
            model="quad",
            position=(0.0, 0.02, -0.89),
            scale=(0.62, panel_h),
            color=color.rgba(*color_rgb(22, 16, 38, 245)),
            shader=unlit_shader,
        )
        top_y = 0.02 + panel_h * 0.5 - 0.065
        self._title = Text(
            text="PAUSED",
            origin=(0, 0),
            position=(0.0, top_y, -0.91),
            scale=1.55,
            color=color.rgba(*color_rgb(255, 224, 92)),
            font=FONT_PARTY_CONFETTI,
        )
        self._row_bgs = []
        self._row_txts = []
        start_y = top_y - 0.115
        for i, (key, label) in enumerate(self._options):
            ry = start_y - i * 0.092
            is_foc = (i == self._cursor)
            bg_col = (
                color.rgba(*color_rgb(186, 52, 92, 245))
                if (is_foc and key == "exit_lobby")
                else (color.rgba(*color_rgb(138, 72, 210, 245)) if is_foc else color.rgba(*color_rgb(56, 42, 84, 225)))
            )
            bg = Entity(
                parent=camera.ui,
                model="quad",
                position=(0.0, ry, -0.90),
                scale=(0.50, 0.072),
                color=bg_col,
                shader=unlit_shader,
                collider="box",
            )
            txt = Text(
                text=label,
                origin=(0, 0),
                position=(0.0, ry, -0.92),
                scale=0.98,
                color=color.rgba(*color_rgb(255, 240, 140)) if is_foc else color.white,
            )
            self._row_bgs.append(bg)
            self._row_txts.append(txt)

        self._hint = Text(
            text="[Up/Down] Select   [A / Enter / Click] Confirm   [B / Start / Esc] Resume",
            origin=(0, 0),
            position=(0.0, 0.02 - panel_h * 0.5 - 0.045, -0.91),
            scale=0.72,
            color=color.rgba(*color_rgb(220, 220, 238)),
        )

    def close(self) -> None:
        self.is_open = False
        for e in (
            [self._backdrop, self._panel, self._title, self._hint]
            + list(self._row_bgs)
            + list(self._row_txts)
        ):
            if e is not None:
                try:
                    destroy(e)
                except Exception:
                    pass
        self._backdrop = None
        self._panel = None
        self._title = None
        self._hint = None
        self._row_bgs = []
        self._row_txts = []
        self._options = []

    def _activate(self, key: str, manager: Any) -> None:
        cur_name = getattr(getattr(manager, "current", None), "name", "")
        self.close()
        if key == "resume":
            return
        if key == "char_select":
            # Keep the active mode's Location so MenuSelect2D opens that mode's character select
            loc = state.StoredValues.GameValues.Location
            if not loc:
                if cur_name == "ScrambledGames":
                    state.StoredValues.GameValues.Location = "ScrambleGameSelect"
                else:
                    state.StoredValues.GameValues.Location = "MiniGameSelect"
            manager.change_scene("MenuSelect2D")
            return
        if key == "exit_mode":
            state.skip_title_to_lobby = True
            if net_manager.mode == "host":
                net_manager.broadcast_or_send({"type": "phase", "phase": "EXIT"})
            manager.change_scene("TitletoGame")
            return
        if key == "exit_lobby":
            if net_manager.mode in ("host", "client"):
                try:
                    net_manager.broadcast_or_send({"type": "exit_lobby"})
                except Exception:
                    pass
                try:
                    net_manager.reset()
                except Exception:
                    pass
            state.skip_title_to_lobby = False
            manager.change_scene("TitletoGame")
            return

    def update(self, dt: float, manager: Any, inp: Any) -> bool:
        """Returns True if pause menu consumed this frame (caller should skip scene update)."""
        cur_scene = getattr(manager, "current", None)
        cur_name = getattr(cur_scene, "name", "") if cur_scene is not None else ""

        if not self.is_open:
            if self._swallow_frames > 0:
                self._swallow_frames -= 1
                if inp.button_pressed(1, "START") or inp.button_pressed(1, "BACK") or inp.button_pressed(1, "B"):
                    self._swallow_frames = max(self._swallow_frames, 2)
                return True
            if cur_name in PAUSEABLE_SCENES and (
                inp.button_just_pressed(1, "START")
            ):
                self.open(cur_name)
                return True
            return False

        # Close automatically if scene changed underneath us
        if cur_name not in PAUSEABLE_SCENES:
            self.close()
            return False

        n = len(self._options)
        if n <= 0:
            self.close()
            return False

        if self._guard > 0.0:
            self._guard = max(0.0, self._guard - dt)

        if inp.axis_pushed_once(1, "Up") or inp.axis_pushed_once(1, "Left"):
            self._cursor = (self._cursor - 1) % n
        elif inp.axis_pushed_once(1, "Down") or inp.axis_pushed_once(1, "Right"):
            self._cursor = (self._cursor + 1) % n

        mouse_moved = False
        try:
            mv = mouse.velocity
            mouse_moved = (abs(mv[0]) + abs(mv[1])) > 1e-4
        except Exception:
            mouse_moved = False

        clicked: int | None = None
        for i, bg in enumerate(self._row_bgs):
            if bg.hovered:
                if mouse_moved:
                    self._cursor = i
                if mouse.left and self._guard <= 0.0:
                    self._cursor = i
                    clicked = i
            key = self._options[i][0]
            is_foc = (i == self._cursor)
            bg.color = (
                color.rgba(*color_rgb(186, 52, 92, 245))
                if (is_foc and key == "exit_lobby")
                else (color.rgba(*color_rgb(138, 72, 210, 245)) if is_foc else color.rgba(*color_rgb(56, 42, 84, 225)))
            )
            if i < len(self._row_txts):
                self._row_txts[i].color = color.rgba(*color_rgb(255, 240, 140)) if is_foc else color.white

        if self._guard <= 0.0 and (
            inp.button_just_pressed(1, "B")
            or inp.button_just_pressed(1, "START")
            or inp.button_just_pressed(1, "BACK")
        ):
            self._swallow_frames = 4
            self.close()
            return True

        if clicked is None and self._guard <= 0.0 and (
            inp.button_just_pressed(1, "A") or inp.button_just_released(1, "A")
        ):
            clicked = self._cursor

        if clicked is not None:
            self._swallow_frames = 4
            self._activate(self._options[clicked][0], manager)
            return True

        return True
