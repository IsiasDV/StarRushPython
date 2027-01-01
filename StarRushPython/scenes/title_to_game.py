"""Title Screen (with START + Settings panel) and level-camera 3D Lobby scene."""

from __future__ import annotations

import math
import random
from typing import Any

from ursina import Entity, Text, Button, Audio, window, camera, color, mouse, scene, Vec3, lerp
from ursina.shaders import unlit_shader

from scenes.base import BaseScene
from state import state
from network import net_manager
from settings import settings, list_audio_output_devices, short_device_label, RESOLUTION_MODES, apply_resolution_mode
from model_utils import (
    fit_glb_to_size,
    AnimatedToad,
    apply_scene_color_grade,
    create_blob_shadow,
    setup_scene_lighting,
    TOAD_EYE_OPEN,
    TOAD_EYE_HAPPY,
    TOAD_EYE_ANGRY,
    TOAD_MOUTH_SMILE,
    TOAD_MOUTH_OPEN,
)
from coords import (
    gd_ui_to_ursina,
    gd_ui_size_to_ursina,
    gd_3d_to_ursina,
    gd_3d_size_to_ursina,
    color_rgb,
)
from data.assets import (
    TEX_TITLE_BG_STRIPES,
    TEX_MP_EXIT_LOBBY_BTN,
    TEX_TITLE_BG_STARS,
    TEX_LOGO_TITLE,
    TEX_VERSION,
    TEX_FADE_WHITE,
    TEX_START_BUTTON,
    TEX_MULTIPLAYER_BUTTON,
    TEX_SETTINGS_BUTTON,
    TEX_SETTINGS_PANEL,
    TEX_PLACEHOLDER,
    TEX_CAMERA,
    MODEL_LOBBY,
    MODEL_LOBBY_SKYBOX,
    MODEL_LOBBY_MINIGAME_PREVIEW,
    MODEL_LOBBY_SCRAMBLE_PREVIEW,
    MODEL_CHARACTERS,
    SFX_TOAD_JUMP_POOL,
    MUSIC_GAME_START,
    FONT_PARTY_CONFETTI,
)
from data.layouts import TITLE_LOBBY_LAYOUT


TITLE_BG_COLOR = (72, 168, 255)
LOBBY_SKY_COLOR = (118, 198, 255)


def aim_camera_level(pos: Vec3, target: Vec3) -> None:
    """Position camera and compute pure yaw/pitch with roll strictly locked to 0."""
    camera.position = pos
    dx = target.x - pos.x
    dy = target.y - pos.y
    dz = target.z - pos.z
    horiz = max(0.0001, math.sqrt(dx * dx + dz * dz))
    yaw = math.degrees(math.atan2(dx, dz))
    pitch = -math.degrees(math.atan2(dy, horiz))
    camera.rotation = (pitch, yaw, 0.0)



TOAD_FACE_YAW_OFFSET = 180.0  # Verified: rotation_y=-90 faces +X, so +180 faces atan2(dx, dz) directly


def lerp_angle(current: float, target: float, t: float) -> float:
    delta = (target - current + 180.0) % 360.0 - 180.0
    return current + delta * t


class TitleToGameScene(BaseScene):
    name = "TitletoGame"

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self.lobby_movement_count: int = 0
        self.title_stars: list[dict[str, Any]] = []
        self.title_stripes: Entity | None = None
        self.logo: Entity | None = None
        self.version_logo: Entity | None = None
        self.start_btn: Entity | None = None
        self.mp_btn: Entity | None = None
        self.settings_btn: Entity | None = None
        self.settings_open: bool = False
        self.settings_group: list[Any] = []
        self.sfx_label: Text | None = None
        self.music_label: Text | None = None
        self.fs_btn: dict[str, Any] | None = None
        self.fov_btn: dict[str, Any] | None = None
        self.audio_btn: dict[str, Any] | None = None
        self.audio_note: Text | None = None
        self._audio_devices: list[str] = ["Default"]
        self._title_cursor_idx: int = 0
        self._settings_cursor_idx: int = 0
        self._last_title_mouse: tuple[float, float] = (-99.0, -99.0)
        self._last_settings_mouse: tuple[float, float] = (-99.0, -99.0)
        self._settings_row_labels: list[Text] = []
        self._settings_row_buttons: list[list[dict[str, Any]]] = []

        self.title_exiting: bool = False
        self.lobby_loaded: bool = False
        self.character: AnimatedToad | None = None
        self.character_state: str = "Walking"
        self.box_markers: dict[str, dict[str, Any]] = {}
        self.cam_markers: dict[str, dict[str, Any]] = {}
        self.debug_entities: list[Entity] = []
        self.lights: list[Entity] = []
        self.lobby_hint: Text | None = None
        self.exit_lobby_btn: Entity | None = None
        self.lobby_minigame_preview: Entity | None = None
        self.lobby_scramble_preview: Entity | None = None
        self._lobby_skybox: Entity | None = None
        self._lobby_preview_t: float = 0.0
        self._mg_preview_base_y: float = 0.0
        self._sc_preview_base_y: float = 0.0
        self._exit_lobby_base_scale = (0.28, 0.086)
        self.lobby_spot_text: Text | None = None
        self.white_fade: Entity | None = None
        self.jump_sfx: list[Audio] = []
        self.bg_music: Audio | None = None
        self._mode_transitioning = False
        self._buttons_ready = False
        self._start_base_scale = (0.34, 0.19)
        self._mp_base_scale = (0.32, 0.18)
        self._settings_base_scale = (0.30, 0.15)
        self._cam_target_pos = Vec3(0, 3.0, 8.0)
        self._cam_look_target = Vec3(0, 1.2, 0)
        self._cam_cur_pos = Vec3(0, 3.0, 8.0)
        self._cam_cur_look = Vec3(0, 1.2, 0)

    def _make_ui_sprite(
        self,
        tex: str,
        x: float,
        y: float,
        w: float,
        h: float,
        z: float = 0.0,
        collider: str | None = None,
        tint: tuple[float, float, float, float] | None = None,
    ) -> Entity:
        ux, uy = gd_ui_to_ursina(x, y)
        sw, sh = gd_ui_size_to_ursina(w, h)
        e = Entity(
            parent=camera.ui,
            model="quad",
            texture=tex,
            position=(ux, uy, z),
            scale=(sw, sh),
            shader=unlit_shader,
            collider=collider,
        )
        if tint is not None:
            e.color = color.rgba(*tint)
        return self.track(e)

    def _set_ui_pos_px(self, entity: Entity, x: float, y: float) -> None:
        ux, uy = gd_ui_to_ursina(x, y)
        entity.x = ux
        entity.y = uy

    def on_enter(self) -> None:
        window.color = color.rgba(*color_rgb(*TITLE_BG_COLOR))
        camera.fov = settings.camera_fov
        camera.rotation = (0, 0, 0)
        self.title_exiting = False
        self.lobby_loaded = False
        self.exit_lobby_btn = None
        self.lobby_minigame_preview = None
        self.lobby_scramble_preview = None
        self._lobby_preview_t = 0.0
        self._mp_auto_lobby = bool(getattr(state, "skip_title_to_lobby", False))
        state.skip_title_to_lobby = False
        if self._mp_auto_lobby:
            window.color = color.rgba(*color_rgb(*LOBBY_SKY_COLOR))
        self._mode_transitioning = False
        self._buttons_ready = False
        self.settings_open = False
        self.lobby_movement_count = 0
        self.title_stars.clear()
        self.debug_entities.clear()
        self.box_markers.clear()
        self.cam_markers.clear()
        self.settings_group.clear()
        self._settings_row_labels.clear()
        self._settings_row_buttons.clear()
        self._title_cursor_idx = 0
        self._settings_cursor_idx = 0
        self._last_title_mouse = (float(mouse.x), float(mouse.y))
        self._last_settings_mouse = (float(mouse.x), float(mouse.y))
        self.lights.clear()
        self.exit_lobby_btn = None

        self.jump_sfx = [
            Audio(p, autoplay=False, volume=settings.sfx_volume) for p in SFX_TOAD_JUMP_POOL
        ]
        try:
            self.bg_music = Audio(MUSIC_GAME_START, loop=True, autoplay=True, volume=settings.music_volume)
        except Exception:
            self.bg_music = None

        self.title_stripes = self._make_ui_sprite(
            TEX_TITLE_BG_STRIPES, 400, 240, 820, 490, z=0.45,
            tint=color_rgb(130, 200, 255, 110),
        )
        self._spawn_star_layer(400, 240)
        self._spawn_title_ui()

    def on_exit(self) -> None:
        if self.character is not None:
            self.character.destroy()
            self.character = None
        if self.bg_music is not None:
            try:
                self.bg_music.stop()
            except Exception:
                pass
            self.bg_music = None
        from lighting import clear_scene_lighting
        clear_scene_lighting(self.lights)
        super().on_exit()

    def _spawn_star_layer(self, center_x: float, center_y: float) -> None:
        e = self._make_ui_sprite(
            TEX_TITLE_BG_STARS, center_x, center_y, 800, 480, z=0.35,
            tint=color_rgb(255, 255, 255, 180),
        )
        self.title_stars.append({"entity": e, "cx": center_x, "cy": center_y, "spawned_next": False})

    def _spawn_title_ui(self) -> None:
        self.logo = self._make_ui_sprite(TEX_LOGO_TITLE, 400, -180, 620, 170, z=0.0)
        self.version_logo = self._make_ui_sprite(TEX_VERSION, 620, -140, 130, 42, z=-0.05)
        self.start_btn = self._make_ui_sprite(TEX_START_BUTTON, 275, 600, 200, 82, z=-0.1, collider="box")
        self._start_base_scale = (self.start_btn.scale_x, self.start_btn.scale_y)
        self.mp_btn = self._make_ui_sprite(TEX_MULTIPLAYER_BUTTON, 525, 600, 200, 82, z=-0.1, collider="box")
        self._mp_base_scale = (self.mp_btn.scale_x, self.mp_btn.scale_y)
        self.settings_btn = self._make_ui_sprite(TEX_SETTINGS_BUTTON, 400, 660, 113, 74, z=-0.1, collider="box")
        self._settings_base_scale = (self.settings_btn.scale_x, self.settings_btn.scale_y)

        self.tweens.add(self.logo, "LogoInY", -180, 140, 0.7, "elastic",
                        setter=lambda v: setattr(self.logo, "y", gd_ui_to_ursina(0, v)[1]))
        self.tweens.after(0.25, lambda: self.tweens.add(
            self.version_logo, "VerInY", -140, 202, 0.55, "elastic",
            setter=lambda v: setattr(self.version_logo, "y", gd_ui_to_ursina(0, v)[1]),
        ))
        self.tweens.after(0.32, lambda: self.tweens.add(
            self.start_btn, "StartInY", 600, 305, 0.45, "swingTo",
            setter=lambda v: setattr(self.start_btn, "y", gd_ui_to_ursina(0, v)[1]),
        ))
        self.tweens.after(0.38, lambda: self.tweens.add(
            self.mp_btn, "MpInY", 600, 305, 0.45, "swingTo",
            setter=lambda v: setattr(self.mp_btn, "y", gd_ui_to_ursina(0, v)[1]),
        ))
        self.tweens.after(0.45, lambda: self.tweens.add(
            self.settings_btn, "SettingsInY", 660, 412, 0.45, "swingTo",
            setter=lambda v: setattr(self.settings_btn, "y", gd_ui_to_ursina(0, v)[1]),
            on_complete=self._mark_buttons_ready,
        ))
        self._build_settings_panel()

    def _mark_buttons_ready(self) -> None:
        self._buttons_ready = True

    def _make_settings_btn(
        self,
        label: str,
        x: float,
        y: float,
        sx: float,
        sy: float,
        cb: Any,
        bg_rgb: tuple[int, int, int] = (32, 118, 224),
        hover_rgb: tuple[int, int, int] = (62, 154, 255),
        text_scale: float = 0.92,
    ) -> dict[str, Any]:
        # Border / shadow frame
        frame = self.track(Entity(
            parent=camera.ui,
            model="quad",
            color=color.rgba(*color_rgb(12, 34, 78)),
            position=(x, y, -0.58),
            scale=(sx + 0.012, sy + 0.012),
            shader=unlit_shader,
            enabled=False,
        ))
        bg = self.track(Entity(
            parent=camera.ui,
            model="quad",
            color=color.rgba(*color_rgb(*bg_rgb)),
            position=(x, y, -0.59),
            scale=(sx, sy),
            shader=unlit_shader,
            collider="box",
            enabled=False,
        ))
        txt = self.track(Text(
            text=label,
            origin=(0, 0),
            position=(x, y, -0.62),
            scale=text_scale,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
            enabled=False,
        ))
        entry = {
            "frame": frame,
            "bg": bg,
            "txt": txt,
            "cb": cb,
            "bg_rgb": bg_rgb,
            "hover_rgb": hover_rgb,
            "was_pressed": False,
            "row": 0,
        }
        return entry

    def _build_settings_panel(self) -> None:
        self._audio_devices = list_audio_output_devices()
        if settings.audio_device not in self._audio_devices:
            self._audio_devices.append(settings.audio_device)

        self._settings_buttons: list[dict[str, Any]] = []
        self._settings_mouse_down: bool = False

        dim = self.track(Entity(
            parent=camera.ui, model="quad", color=color.rgba(0, 0, 0, 0.58),
            scale=(2.4, 1.5), position=(0, 0, -0.45), shader=unlit_shader, enabled=False,
        ))
        panel = self._make_ui_sprite(TEX_SETTINGS_PANEL, 400, 240, 470, 352, z=-0.50)
        panel.enabled = False

        title = self.track(Text(
            text="SETTINGS", origin=(0, 0), position=(0, 0.258, -0.62),
            scale=1.55, color=color.rgba(*color_rgb(255, 224, 92)), font=FONT_PARTY_CONFETTI, enabled=False,
        ))

        def make_row_label(txt: str, y_val: float) -> Text:
            return self.track(Text(
                text=txt, origin=(-0.5, 0), position=(-0.310, y_val, -0.62),
                scale=0.88, color=color.white, font=FONT_PARTY_CONFETTI, enabled=False,
            ))

        def add_btn(*args: Any, **kwargs: Any) -> dict[str, Any]:
            b = self._make_settings_btn(*args, **kwargs)
            self._settings_buttons.append(b)
            return b

        # Row 1: SFX Volume
        lbl_sfx = make_row_label("SFX Volume", 0.165)
        self.sfx_label = self.track(Text(
            text=f"{int(round(settings.sfx_volume * 100))}%", origin=(0, 0),
            position=(0.165, 0.165, -0.62), scale=0.90, color=color.rgba(*color_rgb(255, 240, 140)),
            font=FONT_PARTY_CONFETTI, enabled=False,
        ))
        sfx_minus = add_btn("-", 0.068, 0.165, 0.058, 0.050, lambda: self._adjust_sfx(-0.1))
        sfx_plus = add_btn("+", 0.262, 0.165, 0.058, 0.050, lambda: self._adjust_sfx(0.1))

        # Row 2: Music Volume
        lbl_mus = make_row_label("Music Volume", 0.090)
        self.music_label = self.track(Text(
            text=f"{int(round(settings.music_volume * 100))}%", origin=(0, 0),
            position=(0.165, 0.090, -0.62), scale=0.90, color=color.rgba(*color_rgb(255, 240, 140)),
            font=FONT_PARTY_CONFETTI, enabled=False,
        ))
        mus_minus = add_btn("-", 0.068, 0.090, 0.058, 0.050, lambda: self._adjust_music(-0.1))
        mus_plus = add_btn("+", 0.262, 0.090, 0.058, 0.050, lambda: self._adjust_music(0.1))

        # Row 3: Fullscreen
        lbl_fs = make_row_label("Fullscreen", 0.015)
        self.fs_btn = add_btn(
            "ON" if settings.fullscreen else "OFF", 0.165, 0.015, 0.252, 0.050,
            self._toggle_fullscreen,
            bg_rgb=(42, 184, 88) if settings.fullscreen else (86, 108, 142),
            hover_rgb=(66, 212, 114) if settings.fullscreen else (112, 136, 174),
        )

        # Row 4: Leader Crown toggle (replaces FOV)
        lbl_fov = make_row_label("Leader Crown", -0.060)
        self.fov_btn = add_btn(
            "ON" if settings.show_leader_crown else "OFF",
            0.165, -0.060, 0.252, 0.050,
            self._toggle_leader_crown,
            bg_rgb=(42, 184, 88) if settings.show_leader_crown else (86, 108, 142),
            hover_rgb=(66, 212, 114) if settings.show_leader_crown else (112, 136, 174),
        )

        # Row 5: Audio Output
        lbl_aud = make_row_label("Audio Output", -0.125)
        self.audio_btn = add_btn(
            short_device_label(settings.audio_device, 16),
            0.165, -0.125, 0.252, 0.048, self._cycle_audio_device,
            text_scale=0.78,
        )

        # Row 6: Resolution / Aspect Ratio (AUTO, 16:9, 4:3)
        lbl_res = make_row_label("Resolution", -0.188)
        self.res_btn = add_btn(
            self._resolution_label(),
            0.165, -0.188, 0.252, 0.048, lambda: self._cycle_resolution_mode(1),
            text_scale=0.80,
        )

        self.audio_note = self.track(Text(
            text="Restart game to apply audio output", origin=(0, 0),
            position=(0.0, -0.232, -0.62), scale=0.60, color=color.rgba(*color_rgb(205, 228, 255)),
            font=FONT_PARTY_CONFETTI, enabled=False,
        ))

        # DONE button cleanly inside the gold frame
        close_btn = add_btn(
            "DONE", 0.0, -0.278, 0.20, 0.050, lambda: self._set_settings_open(False),
            bg_rgb=(42, 184, 88), hover_rgb=(66, 212, 114), text_scale=1.00,
        )

        self._settings_row_labels = [lbl_sfx, lbl_mus, lbl_fs, lbl_fov, lbl_aud, lbl_res]
        self._settings_row_buttons = [
            [sfx_minus, sfx_plus],
            [mus_minus, mus_plus],
            [self.fs_btn],
            [self.fov_btn],
            [self.audio_btn],
            [self.res_btn],
            [close_btn],
        ]
        for row_idx, rbtns in enumerate(self._settings_row_buttons):
            for rb in rbtns:
                rb["row"] = row_idx

        self.settings_group = [
            dim, panel, title,
            lbl_sfx, self.sfx_label,
            lbl_mus, self.music_label,
            lbl_fs, lbl_fov, lbl_aud, self.audio_note,
        ]
        for b in (sfx_minus, sfx_plus, mus_minus, mus_plus, self.fs_btn, self.fov_btn, self.audio_btn, close_btn):
            self.settings_group.extend([b["frame"], b["bg"], b["txt"]])

    def _set_settings_open(self, is_open: bool) -> None:
        if is_open:
            self._audio_devices = list_audio_output_devices()
            if settings.audio_device not in self._audio_devices:
                self._audio_devices.append(settings.audio_device)
            if self.audio_btn:
                self.audio_btn["txt"].text = short_device_label(settings.audio_device, 16)
            self._settings_cursor_idx = 0
            self._last_settings_mouse = (float(mouse.x), float(mouse.y))
        else:
            self._last_title_mouse = (float(mouse.x), float(mouse.y))
        self.settings_open = is_open
        for e in self.settings_group:
            e.enabled = is_open

    def _update_settings_buttons(self) -> None:
        inp = self.manager.input


        pressed_now = bool(mouse.left)
        just_clicked = pressed_now and not self._settings_mouse_down
        self._settings_mouse_down = pressed_now

        mx, my = float(mouse.x), float(mouse.y)
        mouse_moved = abs(mx - self._last_settings_mouse[0]) > 0.002 or abs(my - self._last_settings_mouse[1]) > 0.002
        if mouse_moved:
            self._last_settings_mouse = (mx, my)

        # Controller / keyboard row navigation
        num_rows = len(self._settings_row_buttons) or 6
        if inp.axis_pushed_once(1, "Up"):
            self._settings_cursor_idx = (self._settings_cursor_idx - 1) % num_rows
        elif inp.axis_pushed_once(1, "Down"):
            self._settings_cursor_idx = (self._settings_cursor_idx + 1) % num_rows

        # Adjust / toggle / cycle with Left / Right
        if inp.axis_pushed_once(1, "Left"):
            if self._settings_cursor_idx == 0:
                self._adjust_sfx(-0.1)
            elif self._settings_cursor_idx == 1:
                self._adjust_music(-0.1)
            elif self._settings_cursor_idx == 2:
                self._toggle_fullscreen()
            elif self._settings_cursor_idx == 3:
                self._toggle_leader_crown()
            elif self._settings_cursor_idx == 4:
                self._cycle_audio_device(-1)
            elif self._settings_cursor_idx == 5:
                self._cycle_resolution_mode(-1)
        elif inp.axis_pushed_once(1, "Right"):
            if self._settings_cursor_idx == 0:
                self._adjust_sfx(0.1)
            elif self._settings_cursor_idx == 1:
                self._adjust_music(0.1)
            elif self._settings_cursor_idx == 2:
                self._toggle_fullscreen()
            elif self._settings_cursor_idx == 3:
                self._toggle_leader_crown()
            elif self._settings_cursor_idx == 4:
                self._cycle_audio_device(1)
            elif self._settings_cursor_idx == 5:
                self._cycle_resolution_mode(1)

        # Confirm with A / Enter
        if inp.button_just_released(1, "A"):
            if self._settings_cursor_idx == 2:
                self._toggle_fullscreen()
            elif self._settings_cursor_idx == 3:
                self._toggle_leader_crown()
            elif self._settings_cursor_idx == 4:
                self._cycle_audio_device(1)
            elif self._settings_cursor_idx == 5:
                self._cycle_resolution_mode(1)
            elif self._settings_cursor_idx == 6:
                self._set_settings_open(False)
                return

        # Mouse hover updates focus only when mouse actually moves
        for b in self._settings_buttons:
            bg = b["bg"]
            is_hov = bool(bg.hovered)
            if mouse_moved and is_hov:
                self._settings_cursor_idx = b["row"]
            is_focused_row = (b["row"] == self._settings_cursor_idx)
            target_rgb = b["hover_rgb"] if (is_hov or is_focused_row) else b["bg_rgb"]
            bg.color = color.rgba(*color_rgb(*target_rgb))
            b["frame"].color = color.rgba(*color_rgb(255, 224, 92)) if is_focused_row else color.rgba(*color_rgb(12, 34, 78))
            if is_hov and just_clicked:
                b["cb"]()
                break

        for r_idx, lbl in enumerate(self._settings_row_labels):
            lbl.color = color.rgba(*color_rgb(255, 232, 110)) if r_idx == self._settings_cursor_idx else color.white

    def _adjust_sfx(self, delta: float) -> None:
        settings.sfx_volume = max(0.0, min(1.0, round(settings.sfx_volume + delta, 2)))
        settings.save()
        if self.sfx_label:
            self.sfx_label.text = f"{int(round(settings.sfx_volume * 100))}%"
        for s in self.jump_sfx:
            s.volume = settings.sfx_volume

    def _adjust_music(self, delta: float) -> None:
        settings.music_volume = max(0.0, min(1.0, round(settings.music_volume + delta, 2)))
        settings.save()
        if self.music_label:
            self.music_label.text = f"{int(round(settings.music_volume * 100))}%"
        if self.bg_music:
            self.bg_music.volume = settings.music_volume

    def _toggle_fullscreen(self) -> None:
        settings.fullscreen = not settings.fullscreen
        settings.save()
        window.fullscreen = settings.fullscreen
        if self.fs_btn:
            self.fs_btn["txt"].text = "ON" if settings.fullscreen else "OFF"
            self.fs_btn["bg_rgb"] = (42, 184, 88) if settings.fullscreen else (86, 108, 142)
            self.fs_btn["hover_rgb"] = (66, 212, 114) if settings.fullscreen else (112, 136, 174)
            self.fs_btn["bg"].color = color.rgba(*color_rgb(*self.fs_btn["bg_rgb"]))

    def _toggle_leader_crown(self) -> None:
        settings.show_leader_crown = not bool(getattr(settings, "show_leader_crown", True))
        settings.save()
        if self.fov_btn:
            on = settings.show_leader_crown
            self.fov_btn["txt"].text = "ON" if on else "OFF"
            self.fov_btn["bg_rgb"] = (42, 184, 88) if on else (86, 108, 142)
            self.fov_btn["hover_rgb"] = (66, 212, 114) if on else (112, 136, 174)
            self.fov_btn["bg"].color = color.rgba(*color_rgb(*self.fov_btn["bg_rgb"]))

    def _resolution_label(self) -> str:
        mode = str(getattr(settings, "resolution_mode", "AUTO") or "AUTO").upper()
        if mode == "16:9":
            return "16:9 (1280x720)"
        if mode == "4:3":
            return "4:3 (800x600)"
        return "AUTO"

    def _cycle_resolution_mode(self, step: int = 1) -> None:
        cur = str(getattr(settings, "resolution_mode", "AUTO") or "AUTO").upper()
        try:
            idx = RESOLUTION_MODES.index(cur)
        except ValueError:
            idx = 0
        nxt = RESOLUTION_MODES[(idx + step) % len(RESOLUTION_MODES)]
        settings.resolution_mode = nxt
        settings.save()
        apply_resolution_mode(nxt, resize_window=True)
        if getattr(self, "res_btn", None):
            self.res_btn["txt"].text = self._resolution_label()

    def _cycle_audio_device(self, step: int = 1) -> None:
        if not self._audio_devices:
            self._audio_devices = list_audio_output_devices()
        try:
            idx = self._audio_devices.index(settings.audio_device)
        except ValueError:
            idx = 0
        settings.audio_device = self._audio_devices[(idx + step) % len(self._audio_devices)]
        settings.save()
        if self.audio_btn:
            self.audio_btn["txt"].text = short_device_label(settings.audio_device, 16)

    def _fade_out_title_to_lobby(self) -> None:
        if self.title_exiting or self.settings_open:
            return
        self.title_exiting = True
        for obj, dur in (
            (self.logo, 0.25),
            (self.version_logo, 0.25),
            (self.start_btn, 0.2),
            (self.mp_btn, 0.2),
            (self.settings_btn, 0.2),
            (self.title_stripes, 0.45),
        ):
            if obj is not None:
                self.tweens.add(obj, "ToDelete", obj.alpha, 0.0, dur, "linear",
                                setter=lambda v, o=obj: setattr(o, "alpha", v))
        for st in self.title_stars:
            obj = st["entity"]
            self.tweens.add(obj, "ToOpacityDelete", obj.alpha, 0.0, 0.45, "linear",
                            setter=lambda v, o=obj: setattr(o, "alpha", v))
        self.tweens.after(0.30, self._enter_lobby)

    def _enter_lobby(self) -> None:
        if self.lobby_loaded:
            return
        self.lobby_loaded = True
        state.StoredValues.GameValues.Location = "PartyLobbySelect"
        window.color = color.rgba(*color_rgb(*LOBBY_SKY_COLOR))
        camera.fov = settings.camera_fov

        for obj in (self.logo, self.version_logo, self.start_btn, self.mp_btn, self.settings_btn, self.title_stripes):
            if obj is not None:
                obj.enabled = False
        for st in self.title_stars:
            st["entity"].enabled = False

        self.lights = setup_scene_lighting("sunny_day")

        # Rotate ModelLobby so Plane.001 (Minigame TV Screen at local +X) faces +Z right behind ToDemoMiniGame!
        for inst in TITLE_LOBBY_LAYOUT:
            name = inst["name"]
            pos = gd_3d_to_ursina(*inst["pos"])
            sz = gd_3d_size_to_ursina(*inst["size"])
            rot_x, rot_y, angle = inst["rot"]
            if name == "ModelLobby":
                e = Entity(model=MODEL_LOBBY, position=pos, rotation=(0, -90, 0))
                fit_glb_to_size(e, sz)
                apply_scene_color_grade(e, 'sunny_day', (1.06, 1.02, 0.92, 1.0))
                self.track(e)
                self._lobby_building_ent = e
                # Big rotating 3D skybox (BgSkySummerSun.glb) wrapping the entire 3D lobby
                try:
                    camera.clip_plane_far = max(float(getattr(camera, "clip_plane_far", 1000.0)), 1000.0)
                except Exception:
                    pass
                try:
                    sky = Entity(
                        model=MODEL_LOBBY_SKYBOX,
                        position=pos,
                        scale=1.35,
                        double_sided=True,
                        shader=unlit_shader,
                    )
                    self._lobby_skybox = self.track(sky)
                except Exception as exc:
                    print(f"[LOBBY SKYBOX] Failed to load {MODEL_LOBBY_SKYBOX}: {exc}")
                # Hide legacy built-in board mesh (Plane.001) and record its exact parent + local transform
                self._builtin_board_np = None
                try:
                    board_np = e.find("**/Plane.001")
                    if not board_np.isEmpty():
                        self._builtin_board_np = (
                            board_np.getParent(),
                            board_np.getPos(),
                            board_np.getHpr(),
                            board_np.getScale(),
                        )
                        board_np.hide()
                except Exception:
                    self._builtin_board_np = None
            elif name == "BoxPositionGet":
                marker_id = inst["vars"].get("ID", "")
                self.box_markers[marker_id] = inst
                dbg = Entity(model="cube", texture=TEX_PLACEHOLDER, position=pos,
                             scale=(0.55, 0.55, 0.55), visible=settings.show_debug_markers)
                self.debug_entities.append(self.track(dbg))
            elif name == "CameraPositionGet":
                cam_id = inst["vars"].get("ID", "")
                self.cam_markers[cam_id] = inst
                dbg = Entity(model="cube", texture=TEX_CAMERA, position=pos,
                             scale=(0.55, 0.55, 0.55), visible=settings.show_debug_markers)
                self.debug_entities.append(self.track(dbg))

        # Compute Scramble Party spot ON the circular path around ModelLobby (center ~(395, 224))
        b_cx, b_cy = 395.0, 224.0
        start_gd = self.box_markers.get("ToStartPos", {"pos": (754, -300, 0)})["pos"]
        mini_gd = self.box_markers.get("ToDemoMiniGame", {"pos": (353, -430, 0)})["pos"]
        ang_start = math.atan2(start_gd[1] - b_cy, start_gd[0] - b_cx)
        ang_mini = math.atan2(mini_gd[1] - b_cy, mini_gd[0] - b_cx)
        r_path = math.hypot(mini_gd[0] - b_cx, mini_gd[1] - b_cy)
        # Step symmetrically past Minigame Select along the same circular ring
        d_ang = ang_mini - ang_start
        while d_ang > math.pi:
            d_ang -= 2.0 * math.pi
        while d_ang < -math.pi:
            d_ang += 2.0 * math.pi
        ang_scr = ang_mini + d_ang * 1.00
        scr_x = b_cx + math.cos(ang_scr) * r_path
        scr_y = b_cy + math.sin(ang_scr) * r_path
        self.box_markers["ToScrambleLobby"] = {"pos": (scr_x, scr_y, 0.0)}
        # Jump target inward toward building face along the ring
        self.box_markers["JumpToScramble"] = {
            "pos": (b_cx + math.cos(ang_scr) * (r_path * 0.72), b_cy + math.sin(ang_scr) * (r_path * 0.72), 36.0)
        }

        def _fit_uniform(ent: Entity, max_dim: float) -> None:
            try:
                tb = ent.getTightBounds(ent)
                if tb is not None:
                    dims = tb[1] - tb[0]
                    m = max(float(dims.x), float(dims.y), float(dims.z), 1e-4)
                    s = max_dim / m
                    ent.scale = (s, s, s)
            except Exception:
                pass

        # Dynamic Minigame preview: MinigameSelectionLobby.glb already bakes Plane.001's exact rotation & scale,
        # so copy ONLY bparent + bpos (no extra hpr/scale, otherwise it rotates 90° flat & doubles in size!)
        self.lobby_minigame_preview = self.track(Entity(model=MODEL_LOBBY_MINIGAME_PREVIEW))
        binfo = getattr(self, "_builtin_board_np", None)
        if binfo is not None:
            bparent, bpos, bhpr, bscale = binfo
            self.lobby_minigame_preview.reparentTo(bparent)
            self.lobby_minigame_preview.setPos(bpos)
            self._mg_preview_base_y = float(bpos.y)
        else:
            mg_pos = gd_3d_to_ursina(353, -260, 110)
            self.lobby_minigame_preview.position = mg_pos
            self.lobby_minigame_preview.rotation = (0, 0, -90)
            _fit_uniform(self.lobby_minigame_preview, 3.0)
            self._mg_preview_base_local_z = float(self.lobby_minigame_preview.getZ())

        # Dynamic Scramble Party preview: uniformly scaled and rotated to face straight outward along Spot 2's radius
        sc_pos_gd = (b_cx + math.cos(ang_scr) * (r_path * 0.78), b_cy + math.sin(ang_scr) * (r_path * 0.78), 115.0)
        sc_pos = gd_3d_to_ursina(*sc_pos_gd)
        b_center_u = gd_3d_to_ursina(b_cx, b_cy, 0.0)
        rad_sc_x = sc_pos[0] - b_center_u[0]
        rad_sc_z = sc_pos[2] - b_center_u[2]
        sc_yaw = math.degrees(math.atan2(rad_sc_x, rad_sc_z)) + 180.0
        self.lobby_scramble_preview = self.track(Entity(
            model=MODEL_LOBBY_SCRAMBLE_PREVIEW,
            position=sc_pos,
            rotation=(0, sc_yaw, 0),
        ))
        _fit_uniform(self.lobby_scramble_preview, 3.2)
        self._sc_preview_base_y = float(self.lobby_scramble_preview.y)
        self._sc_preview_base_yaw = sc_yaw

        intro_pos = self.box_markers.get("IntroScnStartPos", {"pos": (969, -564, -27)})["pos"]
        self.character = AnimatedToad(
            MODEL_CHARACTERS["BaseToad"],
            position=gd_3d_to_ursina(*intro_pos),
            target_height=1.05,
        )
        self.character.rotation_y = TOAD_FACE_YAW_OFFSET
        self._lobby_shadow = self.track(create_blob_shadow(
            position=(self.character.x, self.character.y + 0.03, self.character.z),
            scale=0.92,
            alpha=0.72,
        ))
        self._set_character_state("Walking")

        to_start = self.box_markers.get("ToStartPos", {"pos": (754, -300, 0)})["pos"]
        self._tween_character_to(to_start, "MoveToStartLobbyPos", 0.55)
        self.tweens.after(0.6, lambda: self._set_character_state("Idle"))

        self._update_camera_targets()
        # Start ~300 GD units (3.0 Ursina units) further back along the radial line and smoothly zoom in while Toad walks up
        b_c = Vec3(*gd_3d_to_ursina(395.0, 224.0, 0.0))
        zoom_dir = Vec3(self._cam_target_pos.x - b_c.x, 0.0, self._cam_target_pos.z - b_c.z)
        if zoom_dir.length() > 0.01:
            zoom_dir.normalize()
        else:
            zoom_dir = Vec3(0.0, 0.0, 1.0)
        self._cam_cur_pos = Vec3(self._cam_target_pos.x + zoom_dir.x * 3.0, self._cam_target_pos.y + 0.65, self._cam_target_pos.z + zoom_dir.z * 3.0)
        self._cam_cur_look = Vec3(self._cam_look_target)
        aim_camera_level(self._cam_cur_pos, self._cam_cur_look)

        self.lobby_spot_text = self.track(Text(
            text="Party Lobby  (Main Door)",
            origin=(0, 0),
            position=(0, 0.43),
            scale=1.35,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        hint_str = (
            "[Left / Right] Move    [Enter / A] Select"
            if net_manager.mode in ("host", "client")
            else "[Left / Right] Move    [Enter / A] Select    [Esc] Title"
        )
        self.lobby_hint = self.track(Text(
            text=hint_str,
            origin=(0, 0),
            position=(0, -0.44),
            scale=0.82,
            color=color.rgba(*color_rgb(245, 248, 255)),
        ))
        if net_manager.mode in ("host", "client"):
            self._exit_lobby_base_scale = (0.28, 0.28 / (340.0 / 104.0))
            self.exit_lobby_btn = self.track(Entity(
                parent=camera.ui,
                model="quad",
                texture=TEX_MP_EXIT_LOBBY_BTN,
                position=(0.66, 0.42, -0.5),
                scale=self._exit_lobby_base_scale,
                shader=unlit_shader,
                collider="box",
            ))

    def _set_character_state(self, new_state: str) -> None:
        self.character_state = new_state
        if self.character is None:
            return
        anim_map = {
            "Idle": ("IdleRest", True, 1.25),
            "Walking": ("Walking", True, 1.5),
            "Jumping": ("Jump", False, 1.3),
            "Punching": ("Punch", False, 1.2),
            "TPOSE": ("T-POSE", True, 1.0),
        }
        anim_name, loop, speed = anim_map.get(new_state, ("IdleRest", True, 1.0))
        self.character.play_anim(anim_name, loop=loop, speed=speed)
        if new_state == "Jumping" and self.jump_sfx:
            if net_manager.mode == "client":
                return
            idx = random.randrange(len(self.jump_sfx))
            snd = self.jump_sfx[idx]
            snd.volume = settings.sfx_volume
            self.tweens.after(0.12, snd.play)
            if net_manager.mode == "host":
                net_manager.broadcast_or_send({"type": "lobby_sfx", "idx": idx})

    def _tween_character_to(
        self,
        target_gd_pos: tuple[float, float, float],
        tween_name: str,
        duration: float,
        easing: str = "linear",
    ) -> None:
        if self.character is None:
            return
        tx, _, tz = gd_3d_to_ursina(*target_gd_pos)
        sx, _, sz = self.character.x, self.character.y, self.character.z
        self.tweens.add(self.character, tween_name + "_x", sx, tx, duration, easing,
                        setter=lambda v: setattr(self.character, "x", v))
        self.tweens.add(self.character, tween_name + "_z", sz, tz, duration, easing,
                        setter=lambda v: setattr(self.character, "z", v))

    def _update_camera_targets(self) -> None:
        """Level third-person framing showing Toad + lobby building & Minigame TV behind spot 1."""
        if self.character is None:
            return
        cx, cy, cz = self.character.x, self.character.y, self.character.z
        # Radial outward camera framing around the circular lobby building center (matches Blender reference shots)
        b_center = Vec3(*gd_3d_to_ursina(395.0, 224.0, 0.0))
        spot_keys = {0: "ToStartPos", 1: "ToDemoMiniGame", 2: "ToScrambleLobby"}
        spot_gd = self.box_markers.get(spot_keys.get(self.lobby_movement_count, "ToStartPos"), {"pos": (754, -300, 0)})["pos"]
        spot_u = Vec3(*gd_3d_to_ursina(*spot_gd))
        rad = Vec3(spot_u.x - b_center.x, 0.0, spot_u.z - b_center.z)
        if rad.length() < 0.01:
            rad = Vec3(0.0, 0.0, 1.0)
        rad.normalize()
        # Camera sits outward along the radius facing straight inward at the door / board / Scramble preview
        self._cam_target_pos = Vec3(spot_u.x + rad.x * 6.8, spot_u.y + 2.25, spot_u.z + rad.z * 6.8)
        self._cam_look_target = Vec3(
            b_center.x + rad.x * 2.2,
            spot_u.y + 1.45,
            b_center.z + rad.z * 2.2,
        )
        if self.lobby_spot_text:
            labels = {
                0: "Party Lobby  (Main Door)",
                1: "Minigame Select  (Press Enter / A)",
                2: "Scramble Party  (Press Enter / A)",
            }
            self.lobby_spot_text.text = labels.get(self.lobby_movement_count, "Party Lobby  (Main Door)")

    def _trigger_mode_select(self) -> None:
        if self._mode_transitioning or self.character is None:
            return
        if self.character_state != "Idle":
            return

        if self.lobby_movement_count == 0:
            if net_manager.mode == "host":
                net_manager.broadcast_or_send({"type": "lobby_punch"})
            self._set_character_state("Punching")
            self.tweens.after(0.85, lambda: self._set_character_state("Idle"))
        elif self.lobby_movement_count in (1, 2):
            target_loc = "ScrambleGameSelect" if self.lobby_movement_count == 2 else "MiniGameSelect"
            self._mode_transitioning = True
            self.white_fade = self._make_ui_sprite(TEX_FADE_WHITE, 400, 240, 1440, 1220, z=-0.9)
            if net_manager.mode == "host":
                net_manager.broadcast_or_send({"type": "lobby_jump", "location": target_loc})
            self.white_fade.alpha = 0.0
            self._set_character_state("Jumping")
            self.character.set_expression(eye=TOAD_EYE_HAPPY, mouth=TOAD_MOUTH_OPEN)
            jump_key = "JumpToScramble" if self.lobby_movement_count == 2 else "JumpToMiniDemo"
            jump_target = self.box_markers.get(jump_key, {"pos": (370, -230, 36)})["pos"]
            base_y = float(self.character.y)
            # Visible jump arc right into the selected Minigame TV!
            def _do_jump_arc() -> None:
                if self.character is None:
                    return
                self._tween_character_to(jump_target, "JumpToMini", 0.85, "easeInOutSine")
                self.tweens.add(
                    self.character, "JumpArcY", 0.0, 1.0, 0.85, "linear",
                    setter=lambda u, y0=base_y: setattr(self.character, "y", y0 + 2.35 * (4.0 * u * (1.0 - u))) if self.character is not None else None,
                )
            self.tweens.after(0.20, _do_jump_arc)
            self.tweens.after(0.45, lambda: self.tweens.add(
                self.white_fade, "FadeInWhite", 0.0, 1.0, 0.85, "linear",
                setter=lambda v: setattr(self.white_fade, "alpha", v),
            ))
            state.StoredValues.GameValues.Location = target_loc
            def _go_mode_select() -> None:
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "goto_mode_select", "location": state.StoredValues.GameValues.Location})
                self.manager.push_scene("MenuSelect2D")
            self.tweens.after(1.3, _go_mode_select)

    def update(self, dt: float) -> None:
        super().update(dt)
        if self.manager.current is not self:
            return
        inp = self.manager.input

        sh = getattr(self, '_lobby_shadow', None)
        if sh is not None and self.character is not None:
            sh.x = self.character.x
            sh.z = self.character.z
            sh.y = 0.03
            h = max(0.0, self.character.y)
            s = max(0.45, 0.92 - h * 0.18)
            sh.scale = (s, s, 1.0)
        if getattr(self, "_mp_auto_lobby", False) and not self.lobby_loaded:
            self._mp_auto_lobby = False
            self._enter_lobby()
            return

        if net_manager.mode == "client":
            for m in net_manager.poll_messages():
                mt = m.get("type")
                if mt == "lobby_jump" and self.lobby_loaded and not self._mode_transitioning:
                    self._mode_transitioning = True
                    if self.white_fade is None:
                        self.white_fade = self._make_ui_sprite(TEX_FADE_WHITE, 400, 240, 1440, 1220, z=-0.9)
                    if self.character is not None:
                        self.white_fade.alpha = 0.0
                        self._set_character_state("Jumping")
                        self.character.set_expression(eye=TOAD_EYE_HAPPY, mouth=TOAD_MOUTH_OPEN)
                        jump_key = "JumpToScramble" if str(m.get("location", "")) == "ScrambleGameSelect" else "JumpToMiniDemo"
                        jump_target = self.box_markers.get(jump_key, {"pos": (370, -230, 36)})["pos"]
                        base_y = float(self.character.y)
                        def _client_jump_arc() -> None:
                            if self.character is None:
                                return
                            self._tween_character_to(jump_target, "JumpToMini", 0.85, "easeInOutSine")
                            self.tweens.add(
                                self.character, "JumpArcY", 0.0, 1.0, 0.85, "linear",
                                setter=lambda u, y0=base_y: setattr(self.character, "y", y0 + 2.35 * (4.0 * u * (1.0 - u))) if self.character is not None else None,
                            )
                        self.tweens.after(0.20, _client_jump_arc)
                        self.tweens.after(0.45, lambda: self.tweens.add(
                            self.white_fade, "FadeInWhite", 0.0, 1.0, 0.85, "linear",
                            setter=lambda v: setattr(self.white_fade, "alpha", v),
                        ))
                elif mt == "goto_mode_select":
                    state.StoredValues.GameValues.Location = str(m.get("location", "MiniGameSelect"))
                    self.manager.push_scene("MenuSelect2D")
                    return
                elif mt == "lobby_punch" and self.lobby_loaded and self.character is not None:
                    self._set_character_state("Punching")
                    self.tweens.after(0.85, lambda: self._set_character_state("Idle"))
                elif mt == "lobby_sfx" and self.jump_sfx:
                    idx = int(m.get("idx", 0)) % len(self.jump_sfx)
                    snd = self.jump_sfx[idx]
                    snd.volume = settings.sfx_volume
                    self.tweens.after(0.12, snd.play)
                elif mt == "exit_lobby":
                    state.skip_title_to_lobby = False
                    net_manager.reset()
                    self.manager.change_scene("TitletoGame")
                    return
                elif mt == "lobby_sync" and self.lobby_loaded:
                    new_spot = int(m.get("spot", 0))
                    if new_spot != self.lobby_movement_count and self.character is not None:
                        self.lobby_movement_count = new_spot
                        self._update_camera_targets()
                        self._set_character_state("Walking")
                        spot_map = {
                            0: ("ToStartPos", "MoveToStartLobbyPos", -65),
                            1: ("ToDemoMiniGame", "MoveToDemoMiniPos", 65),
                            2: ("ToScrambleLobby", "MoveToScrambleLobbyPos", 65),
                        }
                        mkey, tname, yaw = spot_map.get(new_spot, spot_map[0])
                        self.character.rotation_y = yaw
                        self._tween_character_to(self.box_markers[mkey]["pos"], tname, 0.5)
                        self.tweens.after(0.5, lambda: self._set_character_state("Idle"))

        if not self.lobby_loaded:
            keep: list[dict[str, Any]] = []
            for st in self.title_stars:
                st["cx"] -= 1.5 * (dt * 60.0)
                st["cy"] += 0.12 * (dt * 60.0)
                self._set_ui_pos_px(st["entity"], st["cx"], st["cy"])
                if st["cx"] < 400 and not st["spawned_next"]:
                    st["spawned_next"] = True
                    self._spawn_star_layer(st["cx"] + 800, st["cy"] - 48)
                if st["cx"] < -380:
                    st["entity"].enabled = False
                else:
                    keep.append(st)
            self.title_stars = keep

            if self.settings_open:
                self._update_settings_buttons()
                if inp.button_just_released(1, "BACK"):
                    self._set_settings_open(False)
                return

            if not self._buttons_ready or self.title_exiting or self.settings_open:
                return

            mx, my = float(mouse.x), float(mouse.y)
            mouse_moved = abs(mx - self._last_title_mouse[0]) > 0.002 or abs(my - self._last_title_mouse[1]) > 0.002
            if mouse_moved:
                self._last_title_mouse = (mx, my)

            # Controller / keyboard navigation: 0=START, 1=MULTIPLAYER, 2=SETTINGS
            if inp.axis_pushed_once(1, "Left"):
                self._title_cursor_idx = 0
            elif inp.axis_pushed_once(1, "Right"):
                self._title_cursor_idx = 1
            elif inp.axis_pushed_once(1, "Down"):
                self._title_cursor_idx = 2
            elif inp.axis_pushed_once(1, "Up"):
                if self._title_cursor_idx == 2:
                    self._title_cursor_idx = 0

            # Mouse hover updates selection only when mouse actually moves
            if mouse_moved:
                if self.start_btn is not None and self.start_btn.hovered:
                    self._title_cursor_idx = 0
                elif self.mp_btn is not None and self.mp_btn.hovered:
                    self._title_cursor_idx = 1
                elif self.settings_btn is not None and self.settings_btn.hovered:
                    self._title_cursor_idx = 2

            if self.start_btn is not None:
                mul = 1.12 if self._title_cursor_idx == 0 else 1.0
                self.start_btn.scale_x = lerp(self.start_btn.scale_x, self._start_base_scale[0] * mul, min(1.0, dt * 14))
                self.start_btn.scale_y = lerp(self.start_btn.scale_y, self._start_base_scale[1] * mul, min(1.0, dt * 14))
                if self.start_btn.hovered and mouse.left:
                    self._fade_out_title_to_lobby()
                    return

            if self.mp_btn is not None:
                mul = 1.12 if self._title_cursor_idx == 1 else 1.0
                self.mp_btn.scale_x = lerp(self.mp_btn.scale_x, self._mp_base_scale[0] * mul, min(1.0, dt * 14))
                self.mp_btn.scale_y = lerp(self.mp_btn.scale_y, self._mp_base_scale[1] * mul, min(1.0, dt * 14))
                if self.mp_btn.hovered and mouse.left:
                    self.manager.change_scene("MultiplayerMenu")
                    return

            if self.settings_btn is not None:
                mul = 1.12 if self._title_cursor_idx == 2 else 1.0
                self.settings_btn.scale_x = lerp(self.settings_btn.scale_x, self._settings_base_scale[0] * mul, min(1.0, dt * 14))
                self.settings_btn.scale_y = lerp(self.settings_btn.scale_y, self._settings_base_scale[1] * mul, min(1.0, dt * 14))
                if self.settings_btn.hovered and mouse.left:
                    self._set_settings_open(True)
                    return

            if inp.button_just_released(1, "A"):
                if self._title_cursor_idx == 0:
                    self._fade_out_title_to_lobby()
                elif self._title_cursor_idx == 1:
                    self.manager.change_scene("MultiplayerMenu")
                elif self._title_cursor_idx == 2:
                    self._set_settings_open(True)
            return

        # --- 3D LOBBY ---
        self._lobby_preview_t += dt
        if self._lobby_skybox is not None:
            self._lobby_skybox.rotation_y = (self._lobby_preview_t * 4.0) % 360.0
        if self.lobby_minigame_preview is not None:
            binfo = getattr(self, "_builtin_board_np", None)
            if binfo is not None:
                base_y = float(binfo[1].y)
                self.lobby_minigame_preview.setY(base_y + math.sin(self._lobby_preview_t * 2.0) * 0.08)
        if self.lobby_scramble_preview is not None:
            self.lobby_scramble_preview.y = self._sc_preview_base_y + math.sin(self._lobby_preview_t * 2.1 + 1.4) * 0.12
            self.lobby_scramble_preview.rotation_y = getattr(self, "_sc_preview_base_yaw", 180.0) + math.sin(self._lobby_preview_t * 1.1 + 1.0) * 6.0
        if self.exit_lobby_btn is not None:
            mul = 1.08 if self.exit_lobby_btn.hovered else 1.0
            self.exit_lobby_btn.scale_x = lerp(self.exit_lobby_btn.scale_x, self._exit_lobby_base_scale[0] * mul, min(1.0, dt * 14))
            self.exit_lobby_btn.scale_y = lerp(self.exit_lobby_btn.scale_y, self._exit_lobby_base_scale[1] * mul, min(1.0, dt * 14))
            if self.exit_lobby_btn.hovered and mouse.left:
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "exit_lobby"})
                    import time as _t; _t.sleep(0.05)
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")
                return

        if net_manager.mode == "client":
            # Clients watch P1 navigate the 3D Lobby; controls stay disabled until Character Select
            self._update_camera_targets()
            smooth = min(1.0, dt * 4.5)
            self._cam_cur_pos = lerp(self._cam_cur_pos, self._cam_target_pos, smooth)
            self._cam_cur_look = lerp(self._cam_cur_look, self._cam_look_target, smooth)
            aim_camera_level(self._cam_cur_pos, self._cam_cur_look)
            if self.character is not None:
                if self.character_state == "Jumping":
                    self.character.set_expression(eye=TOAD_EYE_HAPPY, mouth=TOAD_MOUTH_OPEN)
                else:
                    self.character.set_expression(eye=TOAD_EYE_OPEN, mouth=TOAD_MOUTH_SMILE)
                    self.character.update_blink(dt)
                if self.character_state == "Idle" and not self._mode_transitioning:
                    dx = camera.position.x - self.character.x
                    dz = camera.position.z - self.character.z
                    face_yaw = math.degrees(math.atan2(dx, dz)) + TOAD_FACE_YAW_OFFSET
                    self.character.rotation_y = lerp_angle(self.character.rotation_y, face_yaw, min(1.0, dt * 8.0))
            if self.lobby_hint is not None:
                self.lobby_hint.text = "Waiting for Host to choose a mode..."
            return

        if inp.button_just_released(1, "BACK"):
            if net_manager.mode in ("host", "client"):
                return
            self.manager.change_scene("TitletoGame")
            return

        if inp.button_pressed(1, "Click_Stick_Left"):
            for d in self.debug_entities:
                d.visible = False
        if inp.button_pressed(1, "Click_Stick_Right"):
            for d in self.debug_entities:
                d.visible = True

        # Smoothly lerp position + target and ALWAYS enforce rotation_z == 0 (zero tilt!)
        self._update_camera_targets()
        smooth = min(1.0, dt * 4.5)
        self._cam_cur_pos = lerp(self._cam_cur_pos, self._cam_target_pos, smooth)
        self._cam_cur_look = lerp(self._cam_cur_look, self._cam_look_target, smooth)
        aim_camera_level(self._cam_cur_pos, self._cam_cur_look)

        # Update 3D lobby Toad facial expressions & natural blinking
        if self.character is not None:
            if self.character_state == "Jumping":
                self.character.set_expression(eye=TOAD_EYE_HAPPY, mouth=TOAD_MOUTH_OPEN)
            elif self.character_state == "Punching":
                self.character.set_expression(eye=TOAD_EYE_ANGRY, mouth=TOAD_MOUTH_OPEN)
            else:
                self.character.set_expression(eye=TOAD_EYE_OPEN, mouth=TOAD_MOUTH_SMILE)
                self.character.update_blink(dt)

        # Turn Toad smoothly to face the camera whenever standing idle
        if self.character is not None and self.character_state == "Idle" and not self._mode_transitioning:
            dx = camera.position.x - self.character.x
            dz = camera.position.z - self.character.z
            face_yaw = math.degrees(math.atan2(dx, dz)) + TOAD_FACE_YAW_OFFSET
            self.character.rotation_y = lerp_angle(self.character.rotation_y, face_yaw, min(1.0, dt * 8.0))

        if self._mode_transitioning:
            return

        _spot_nav = {
            0: ("ToStartPos", "MoveToStartLobbyPos"),
            1: ("ToDemoMiniGame", "MoveToDemoMiniPos"),
            2: ("ToScrambleLobby", "MoveToScrambleLobbyPos"),
        }
        if inp.axis_pushed_once(1, "Left") and self.lobby_movement_count > 0:
            self.lobby_movement_count -= 1
            if net_manager.mode == "host":
                net_manager.broadcast_or_send({"type": "lobby_sync", "spot": self.lobby_movement_count})
            mkey, tname = _spot_nav[self.lobby_movement_count]
            self._set_character_state("Walking")
            if self.character:
                self.character.rotation_y = -65
            self._tween_character_to(self.box_markers[mkey]["pos"], tname, 0.5)
            self.tweens.after(0.5, lambda: self._set_character_state("Idle"))

        if inp.axis_pushed_once(1, "Right") and self.lobby_movement_count < 2:
            self.lobby_movement_count += 1
            if net_manager.mode == "host":
                net_manager.broadcast_or_send({"type": "lobby_sync", "spot": self.lobby_movement_count})
            mkey, tname = _spot_nav[self.lobby_movement_count]
            self._set_character_state("Walking")
            if self.character:
                self.character.rotation_y = 65
            self._tween_character_to(self.box_markers[mkey]["pos"], tname, 0.5)
            self.tweens.after(0.5, lambda: self._set_character_state("Idle"))

        if inp.button_just_released(1, "A"):
            self._trigger_mode_select()
