"""Shared preset 5-step tweened results screen used by every minigame."""

from __future__ import annotations

import math
import random
import traceback
from dataclasses import dataclass
from typing import Any, Callable

from ursina import Audio, Entity, Text, Vec3, camera, color, destroy, lerp, mouse, window
from ursina.shaders import unlit_shader

from coords import color_rgb, gd_ui_size_to_ursina
from data.assets import (
    FONT_PARTY_CONFETTI,
    MODEL_CHARACTERS,
    MODEL_MEH_LOSE,
    MODEL_MEH_WIN,
    SFX_GAME_END,
    VO_AP_FINISH,
    SFX_TOAD_LOSE_POOL,
    SFX_TOAD_WIN_POOL,
    get_char_sfx_pool,
    TEX_EXIT_BUTTON,
    TEX_FINISH_TEXT,
    TEX_MP_EXIT_LOBBY_BTN,
    TEX_NEXT_BUTTON,
    SFX_RESULTS_CHIME,
    TEX_REPLAY_BUTTON,
    TEX_RETURN_MG_SELECT_BUTTON,
    TEX_RESULTS_BLUE_GRADIENT,
)
from model_utils import (
    AnimatedToad,
    TOAD_EYE_HAPPY,
    TOAD_EYE_SAD_CLOSED,
    TOAD_EYE_SAD_OPEN,
    TOAD_MOUTH_FROWN,
    TOAD_MOUTH_SMILE,
)
from network import net_manager
from settings import settings
from state import state
from tweens import TweenManager


@dataclass
class ResultEntry:
    """Normalized player entry passed into the shared results screen."""
    slot: int
    char_key: str
    role: str  # "Human", "CPU", "Remote", or "Net"
    place: int
    is_team_winner: bool = False


class ResultsScreenPreset:
    """Reusable, generation-guarded 5-step Mario-Party-style results screen.

    Sequence:
      0. Tween optional finish graphic up & fade out (`FinishExit`, 0.48s easeTo).
      1. Fade in world-space cartoony blue gradient backdrop (`ResultsFade`, 0.50s linear).
      2. Spawn fresh showcase AnimatedToad models facing the camera (centered by player count).
      3. Slide winners in from left & losers from right (`ResultSlide_i`, 0.62s easeTo, staggered).
      4. After 0.90s, show headline + rank labels + staggered win/lose Toad voices.
      5. After 0.32s, fade in Next (party/duel) or Replay/Exit (+ Exit Lobby in MP).
    """

    def __init__(self, tweens: TweenManager) -> None:
        self.tweens = tweens
        self.active: bool = False
        self.gen: int = 0
        self.buttons_ready: bool = False
        self.cursor_idx: int = 0
        self.duel_winner_slot: int = 0

        self.finish_graphic: Entity | None = None
        self.backdrop: Entity | None = None
        self.entities: list[Entity] = []
        self._transition_overlay: Entity | None = None
        self._action_fading: bool = False
        self._up_hold_grace: float = 0.0
        self.models: list[AnimatedToad] = []

        self.next_btn: Entity | None = None
        self.replay_btn: Entity | None = None
        self.exit_btn: Entity | None = None
        self.return_mg_btn: Entity | None = None
        self.exit_lobby_btn: Entity | None = None
        self._next_base_scale: tuple[float, float] = gd_ui_size_to_ursina(108, 54)
        self._replay_base_scale: tuple[float, float] = gd_ui_size_to_ursina(100, 50)
        self._exit_base_scale: tuple[float, float] = gd_ui_size_to_ursina(100, 50)
        self._return_mg_base_scale: tuple[float, float] = (0.50, 0.50 / (680.0 / 128.0))
        self._exit_lobby_base_scale: tuple[float, float] = (0.22, 0.22 / (340.0 / 104.0))

    @staticmethod
    def _safe_set_alpha(ent: Entity | None, a: float) -> None:
        if ent is None:
            return
        try:
            ent.alpha = max(0.0, min(1.0, float(a)))
        except Exception:
            pass

    @staticmethod
    def _safe_destroy(ent: Entity | None) -> None:
        if ent is None:
            return
        try:
            destroy(ent)
        except Exception:
            pass

    @staticmethod
    def _safe_set_pos(toad: AnimatedToad, pos: Vec3) -> None:
        try:
            toad.x, toad.y, toad.z = float(pos.x), float(pos.y), float(pos.z)
        except Exception:
            pass

    @staticmethod
    def _default_play_sfx(pool: list[str], volume: float) -> None:
        if not pool:
            return
        try:
            Audio(random.choice(pool), autoplay=True, volume=volume)
        except Exception:
            pass

    def clear(self) -> None:
        self.gen += 1
        self._action_fading = False
        self._up_hold_grace = 0.0
        if self._transition_overlay is not None:
            self._safe_destroy(self._transition_overlay)
            self._transition_overlay = None
        self.active = False
        self.buttons_ready = False
        self.cursor_idx = 0
        for m in self.models:
            try:
                m.destroy()
            except Exception:
                pass
        self.models.clear()
        for e in self.entities:
            self._safe_destroy(e)
        self.entities.clear()
        try:
            Audio(VO_AP_FINISH, autoplay=True, loop=False, volume=min(1.0, float(getattr(settings, "sfx_volume", 0.9)) * 1.05))
        except Exception:
            pass
        if self.finish_graphic is not None:
            self._safe_destroy(self.finish_graphic)
            self.finish_graphic = None
        self.backdrop = None
        self.next_btn = None
        self.replay_btn = None
        self.exit_btn = None
        self.return_mg_btn = None
        self.exit_lobby_btn = None

    def start_finish(
        self,
        *,
        on_stop_music: Callable[[], None] | None = None,
        finish_sfx: Any = None,
    ) -> Entity:
        """Unified Finish! event: stop music, play gameEnd.ogg, and bounce in gameFinishText.png."""
        if on_stop_music is not None:
            try:
                on_stop_music()
            except Exception:
                pass
        if finish_sfx is not None:
            try:
                finish_sfx.volume = settings.sfx_volume
                finish_sfx.play()
            except Exception:
                pass
        else:
            try:
                Audio(SFX_GAME_END, autoplay=True, volume=settings.sfx_volume)
            except Exception:
                pass
        if self.finish_graphic is not None:
            self._safe_destroy(self.finish_graphic)
            self.finish_graphic = None
        fw, fh = 0.64, 0.64 / (541.0 / 171.0)
        fg = Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_FINISH_TEXT,
            position=(0.0, 0.06, -0.7),
            scale=(0.01, 0.01),
            shader=unlit_shader,
        )
        self.finish_graphic = fg
        self.tweens.add(
            fg, "FinishPopX", 0.01, fw, 0.42, "bounce",
            setter=lambda v, e=fg: setattr(e, "scale_x", v) if e is self.finish_graphic else None,
        )
        self.tweens.add(
            fg, "FinishPopY", 0.01, fh, 0.42, "bounce",
            setter=lambda v, e=fg: setattr(e, "scale_y", v) if e is self.finish_graphic else None,
        )
        return fg

    def show(
        self,
        entries: list[ResultEntry],
        *,
        finish_graphic: Entity | None = None,
        cam_pos: Vec3 | None = None,
        is_team_mode: bool = False,
        is_party_mode: bool | None = None,
        backdrop_alpha: float = 0.88,
        backdrop_texture: str | None = None,
        on_play_sfx: Callable[[list[str], float], None] | None = None,
        isolated_layer: bool = True,
    ) -> None:
        try:
            if finish_graphic is None:
                finish_graphic = self.finish_graphic
            self.finish_graphic = None
            if is_party_mode is None:
                is_party_mode = bool(
                    getattr(state, "scramble_duel_active", False)
                    or getattr(state, "scramble_party_mg_active", False)
                    or getattr(state.StoredValues.GameValues, "IsScrambleGamestyle", False)
                )
            self.clear()
            self.active = True
            my_gen = self.gen

            if finish_graphic is not None:
                self.entities.append(finish_graphic)
                start_y = float(finish_graphic.y)

                def _step_finish_exit(p: float, e: Entity = finish_graphic, y0: float = start_y, g: int = my_gen) -> None:
                    if not self.active or g != self.gen or e not in self.entities:
                        return
                    try:
                        e.y = y0 + (0.72 - y0) * p
                    except Exception:
                        pass
                    self._safe_set_alpha(e, max(0.0, 1.0 - p))

                self.tweens.add(
                    finish_graphic, "FinishExit", 0.0, 1.0, 0.48, "easeTo",
                    setter=_step_finish_exit,
                    on_complete=lambda e=finish_graphic: self._safe_destroy(e),
                )

            # Tie & winner tracking for party/duel return
            is_tie = len(entries) >= 2 and entries[0].place == entries[1].place
            self.duel_winner_slot = 0 if (is_tie or not entries) else int(entries[0].slot)

            aspect = max(0.5, float(getattr(window, "aspect_ratio", 16 / 9)))
            # --- STEP 1: Fade in dark-blue gradient smoothly over the live scene first ---
            ui_fade = Entity(
                parent=camera.ui,
                model="quad",
                texture=backdrop_texture or TEX_RESULTS_BLUE_GRADIENT,
                position=(0.0, 0.0, 0.05),
                scale=(aspect * 1.06, 1.06),
                shader=unlit_shader,
            )
            self._safe_set_alpha(ui_fade, 0.0)
            self.backdrop = ui_fade
            self.entities.append(ui_fade)

            def _after_fade(g: int = my_gen) -> None:
                if not self.active or g != self.gen:
                    return
                if isolated_layer:
                    cp = Vec3(0.0, 1200.0, 0.0)
                    camera.position = cp
                    camera.rotation = (0.0, 0.0, 0.0)
                    window.color = color.rgba(*color_rgb(6, 18, 51))
                    fwd = Vec3(0.0, 0.0, 1.0)
                    right = Vec3(1.0, 0.0, 0.0)
                    up = Vec3(0.0, 1.0, 0.0)
                else:
                    cp = cam_pos if cam_pos is not None else Vec3(camera.position.x, camera.position.y, camera.position.z)
                    camera.rotation_z = 0.0
                    fwd = camera.forward.normalized()
                    right = camera.right.normalized()
                    up = camera.up.normalized()

                bg_dist = 4.25
                bg_half_w = bg_dist * math.tan(math.radians(float(camera.fov) * 0.5))
                bg_half_h = bg_half_w / aspect
                bg_center = cp + fwd * bg_dist
                bg = Entity(
                    model="quad",
                    texture=backdrop_texture or TEX_RESULTS_BLUE_GRADIENT,
                    position=(bg_center.x, bg_center.y, bg_center.z),
                    scale=(2.0 * bg_half_w * 1.04, 2.0 * bg_half_h * 1.04),
                    shader=unlit_shader,
                    double_sided=True,
                )
                bg.rotation = camera.rotation
                try:
                    bg.setDepthWrite(False)
                except Exception:
                    pass
                self._safe_set_alpha(bg, 1.0 if isolated_layer else float(backdrop_alpha))
                self.backdrop = bg
                self.entities.append(bg)
                self._safe_destroy(ui_fade)
                self._step2_and_3(entries, cp, fwd, right, up, is_team_mode, is_party_mode, on_play_sfx, g)

            self.tweens.add(
                ui_fade, "ResultsFade", 0.0, 1.0 if isolated_layer else float(backdrop_alpha), 0.50, "linear",
                setter=lambda v, b=ui_fade, g=my_gen: self._safe_set_alpha(b, v) if g == self.gen else None,
                on_complete=_after_fade,
            )
        except Exception:
            traceback.print_exc()

    def _step2_and_3(
        self,
        entries: list[ResultEntry],
        cam_p: Vec3,
        fwd: Vec3,
        right: Vec3,
        up: Vec3,
        is_team_mode: bool,
        is_party_mode: bool,
        on_play_sfx: Callable[[list[str], float], None] | None,
        my_gen: int,
    ) -> None:
        if not self.active or my_gen != self.gen:
            return
        try:
            model_dist = 3.85
            models_root = cam_p + fwd * model_dist
            aspect = max(0.5, float(getattr(window, "aspect_ratio", 16 / 9)))
            half_w_3d = model_dist * math.tan(math.radians(float(camera.fov) * 0.5))
            half_h_3d = half_w_3d / aspect
            ui_to_3d = 2.0 * half_h_3d
            fov_scale = half_h_3d / 1.38

            n = len(entries)
            if n == 1:
                x_ui = [0.0]
            elif n == 2:
                x_ui = [-0.22, 0.22]
            elif n == 3:
                x_ui = [-0.36, 0.0, 0.36]
            else:
                x_ui = [-0.52, -0.175, 0.175, 0.52]

            place_heights = {1: 0.86, 2: 0.72, 3: 0.66, 4: 0.62}
            y_shift = -0.095 * ui_to_3d
            off_x = half_w_3d + 1.4 * fov_scale
            left_cnt = max(1, n // 2)
            x_starts = [
                (-off_x - 0.5 + 0.5 * idx) if idx < left_cnt else (off_x + 0.5 * (idx - left_cnt))
                for idx in range(max(1, n))
            ]

            max_place = max((e.place for e in entries), default=1)
            for i, entry in enumerate(entries):
                start_pos = models_root + right * x_starts[i] + up * y_shift
                target_pos = models_root + right * (x_ui[i] * ui_to_3d) + up * y_shift
                is_win = entry.is_team_winner if is_team_mode else (entry.place == 1)
                is_meh = "meh" in str(entry.char_key or "").lower()
                if is_meh:
                    model_path = MODEL_MEH_WIN if is_win else MODEL_MEH_LOSE
                else:
                    model_path = MODEL_CHARACTERS.get(entry.char_key, MODEL_CHARACTERS["BaseToad"])
                toad = AnimatedToad(
                    model_path,
                    position=(start_pos.x, start_pos.y, start_pos.z),
                    target_height=place_heights.get(entry.place, 0.62) * fov_scale,
                )
                toad.rotation_y = 0.0
                if is_win:
                    toad.play_anim("WinMinigame" if toad.has_anim("WinMinigame") else "Jump", loop=True, speed=1.0)
                    toad.set_expression(eye=TOAD_EYE_HAPPY, mouth=TOAD_MOUTH_SMILE)
                    if is_meh:
                        toad.set_meh_winner_expression(True)
                else:
                    lose_anim = "LoseNotLast" if (entry.place in (2, 3) and toad.has_anim("LoseNotLast")) else "Lose"
                    if toad.has_anim(lose_anim):
                        toad.play_anim_loop_from(lose_anim, start_frac=0.5, speed=1.0)
                    else:
                        toad.play_anim("IdleRest", loop=True, speed=0.95)
                    toad.set_expression(
                        eye=TOAD_EYE_SAD_CLOSED if entry.place >= 4 else TOAD_EYE_SAD_OPEN,
                        mouth=TOAD_MOUTH_FROWN,
                    )
                    if is_meh:
                        toad.set_meh_last_place_anim(True)
                self.models.append(toad)

                sx, sy, sz = start_pos.x, start_pos.y, start_pos.z
                tx, ty, tz = target_pos.x, target_pos.y, target_pos.z
                delay = i * 0.07

                def _start_slide(
                    t_obj: AnimatedToad = toad,
                    a: tuple[float, float, float] = (sx, sy, sz),
                    b: tuple[float, float, float] = (tx, ty, tz),
                    idx: int = i,
                    g: int = my_gen,
                ) -> None:
                    if not self.active or g != self.gen:
                        return
                    self.tweens.add(
                        t_obj.root, f"ResultSlide_{idx}", 0.0, 1.0, 0.62, "easeTo",
                        setter=lambda pv, to=t_obj, p0=a, p1=b: self._safe_set_pos(
                            to,
                            Vec3(
                                p0[0] + (p1[0] - p0[0]) * pv,
                                p0[1] + (p1[1] - p0[1]) * pv,
                                p0[2] + (p1[2] - p0[2]) * pv,
                            ),
                        ),
                    )

                if delay <= 0.0:
                    _start_slide()
                else:
                    self.tweens.after(delay, _start_slide)

            def _play_chime(g: int = my_gen) -> None:
                if not self.active or g != self.gen:
                    return
                try:
                    from ursina import Audio as _UrsinaAudio
                    _UrsinaAudio(SFX_RESULTS_CHIME, autoplay=True, volume=min(1.0, settings.sfx_volume * 0.92))
                except Exception:
                    play_sfx_cb = on_play_sfx if on_play_sfx is not None else self._default_play_sfx
                    play_sfx_cb([SFX_RESULTS_CHIME], 0.92)

            # Play minigame results chime 0.75s before the character win/lose SFX at 0.90s
            self.tweens.after(0.15, _play_chime)
            self.tweens.after(
                0.90,
                lambda g=my_gen: self._step4_labels(entries, x_ui, is_team_mode, is_party_mode, on_play_sfx, g),
            )
        except Exception:
            traceback.print_exc()

    def _step4_labels(
        self,
        entries: list[ResultEntry],
        x_ui: list[float],
        is_team_mode: bool,
        is_party_mode: bool,
        on_play_sfx: Callable[[list[str], float], None] | None,
        my_gen: int,
    ) -> None:
        if not self.active or my_gen != self.gen:
            return
        try:
            play_sfx = on_play_sfx if on_play_sfx is not None else self._default_play_sfx
            is_tie = bool(entries) and (
                (len(entries) >= 2 and entries[0].place == entries[1].place)
                or all(e.place != 1 for e in entries)
            )
            human_won = any(
                e.role == "Human" and (e.is_team_winner if is_team_mode else e.place == 1)
                for e in entries
            )
            if is_tie and not is_team_mode:
                headline, hl_col = "TIE!", color.rgba(*color_rgb(218, 226, 238))
            elif human_won:
                headline, hl_col = "YOU WIN!", color.rgba(*color_rgb(255, 226, 86))
            else:
                headline, hl_col = "GAME OVER", color.rgba(*color_rgb(255, 110, 110))

            for idx_r, entry in enumerate(entries):
                is_win_r = entry.is_team_winner if is_team_mode else (entry.place == 1)
                pool_r = get_char_sfx_pool(entry.char_key, "win" if is_win_r else "lose", SFX_TOAD_WIN_POOL if is_win_r else SFX_TOAD_LOSE_POOL)
                vol_r = 1.0 if entry.role == "Human" else 0.78
                delay_r = idx_r * 0.16
                if delay_r <= 0.0:
                    play_sfx(pool_r, vol_r)
                else:
                    self.tweens.after(delay_r, lambda pr=pool_r, vr=vol_r, g=my_gen: play_sfx(pr, vr) if g == self.gen else None)

            self.entities.append(Text(
                text=headline, origin=(0, 0), position=(0.0, 0.36, -0.5),
                scale=2.0, color=hl_col, font=FONT_PARTY_CONFETTI,
            ))

            rank_labels = ["1ST", "2ND", "3RD", "4TH"]
            rank_colors = [
                color.rgba(*color_rgb(255, 218, 68)),
                color.rgba(*color_rgb(218, 226, 238)),
                color.rgba(*color_rgb(215, 146, 88)),
                color.rgba(*color_rgb(165, 178, 198)),
            ]
            for i, entry in enumerate(entries):
                p_idx = max(0, min(3, entry.place - 1))
                if is_team_mode:
                    label = "WINNER" if entry.is_team_winner else "LOSER"
                    lbl_col = color.rgba(*color_rgb(255, 218, 68)) if entry.is_team_winner else color.rgba(*color_rgb(175, 185, 205))
                else:
                    label = rank_labels[p_idx]
                    lbl_col = rank_colors[p_idx]
                tag = "YOU" if entry.role == "Human" else ("NET" if entry.role in ("Remote", "Net") else "CPU")
                self.entities.append(Text(
                    text=f"{label}\n{tag}",
                    origin=(0, 0),
                    position=(x_ui[i], -0.17, -0.58),
                    scale=1.18 if entry.place == 1 else 0.96,
                    color=lbl_col,
                    font=FONT_PARTY_CONFETTI,
                ))

            self.tweens.after(0.32, lambda g=my_gen: self._step5_buttons(is_party_mode, g))
        except Exception:
            traceback.print_exc()

    def _step5_buttons(self, is_party_mode: bool, my_gen: int) -> None:
        if not self.active or my_gen != self.gen:
            return
        try:
            is_mp = net_manager.mode in ("host", "client")
            is_client = (net_manager.mode == "client")
            btns_to_fade: list[Entity] = []

            if is_party_mode:
                if is_client:
                    self.entities.append(Text(
                        text="Waiting for Host...", origin=(0, 0), position=(0.0, -0.32, -0.6),
                        scale=0.95, color=color.rgba(*color_rgb(245, 248, 255)),
                    ))
                else:
                    nw, nh = gd_ui_size_to_ursina(108, 54)
                    self._next_base_scale = (nw, nh)
                    self.next_btn = Entity(
                        parent=camera.ui, model="quad", texture=TEX_NEXT_BUTTON,
                        position=(0.0, -0.355, -0.6), scale=(nw, nh),
                        shader=unlit_shader, collider="box",
                    )
                    self._safe_set_alpha(self.next_btn, 0.0)
                    self.entities.append(self.next_btn)
                    btns_to_fade.append(self.next_btn)
            elif is_client:
                self.entities.append(Text(
                    text="Waiting for Host...", origin=(0, 0), position=(0.0, -0.32, -0.6),
                    scale=0.95, color=color.rgba(*color_rgb(245, 248, 255)),
                ))
            else:
                is_mg_mode = (str(getattr(state.StoredValues.GameValues, "Location", "") or "") == "MiniGameSelect")
                rw, rh = gd_ui_size_to_ursina(100, 50)
                ew, eh = gd_ui_size_to_ursina(100, 50)
                self._replay_base_scale = (rw, rh)
                self._exit_base_scale = (ew, eh)

                if is_mg_mode:
                    if is_mp:
                        # 4 buttons for multiplayer minigame mode
                        rmw = 0.44
                        rmh = rmw / (680.0 / 128.0)
                        lw = 0.24
                        lh = lw / (340.0 / 104.0)
                        self._return_mg_base_scale = (rmw, rmh)
                        self._exit_lobby_base_scale = (lw, lh)
                        rx, rmx, ex, lx = -0.58, -0.14, 0.29, 0.59
                    else:
                        # 3 buttons for singleplayer minigame mode
                        rmw = 0.48
                        rmh = rmw / (680.0 / 128.0)
                        self._return_mg_base_scale = (rmw, rmh)
                        rx, rmx, ex, lx = -0.44, 0.00, 0.44, 0.0

                    self.replay_btn = Entity(
                        parent=camera.ui, model="quad", texture=TEX_REPLAY_BUTTON,
                        position=(rx, -0.355, -0.6), scale=(rw, rh),
                        shader=unlit_shader, collider="box",
                    )
                    self.return_mg_btn = Entity(
                        parent=camera.ui, model="quad", texture=TEX_RETURN_MG_SELECT_BUTTON,
                        position=(rmx, -0.355, -0.6), scale=(rmw, rmh),
                        shader=unlit_shader, collider="box",
                    )
                    self.exit_btn = Entity(
                        parent=camera.ui, model="quad", texture=TEX_EXIT_BUTTON,
                        position=(ex, -0.355, -0.6), scale=(ew, eh),
                        shader=unlit_shader, collider="box",
                    )
                    self._safe_set_alpha(self.replay_btn, 0.0)
                    self._safe_set_alpha(self.return_mg_btn, 0.0)
                    self._safe_set_alpha(self.exit_btn, 0.0)
                    self.entities.extend([self.replay_btn, self.return_mg_btn, self.exit_btn])
                    btns_to_fade.extend([self.replay_btn, self.return_mg_btn, self.exit_btn])

                    if is_mp:
                        self.exit_lobby_btn = Entity(
                            parent=camera.ui, model="quad", texture=TEX_MP_EXIT_LOBBY_BTN,
                            position=(lx, -0.355, -0.6), scale=(lw, lh),
                            shader=unlit_shader, collider="box",
                        )
                        self._safe_set_alpha(self.exit_lobby_btn, 0.0)
                        self.entities.append(self.exit_lobby_btn)
                        btns_to_fade.append(self.exit_lobby_btn)
                else:
                    rx = -0.14
                    ex = 0.14
                    self.replay_btn = Entity(
                        parent=camera.ui, model="quad", texture=TEX_REPLAY_BUTTON,
                        position=(rx, -0.355, -0.6), scale=(rw, rh),
                        shader=unlit_shader, collider="box",
                    )
                    self.exit_btn = Entity(
                        parent=camera.ui, model="quad", texture=TEX_EXIT_BUTTON,
                        position=(ex, -0.355, -0.6), scale=(ew, eh),
                        shader=unlit_shader, collider="box",
                    )
                    self._safe_set_alpha(self.replay_btn, 0.0)
                    self._safe_set_alpha(self.exit_btn, 0.0)
                    self.entities.extend([self.replay_btn, self.exit_btn])
                    btns_to_fade.extend([self.replay_btn, self.exit_btn])

            if not btns_to_fade:
                self.buttons_ready = True
            for idx_b, b in enumerate(btns_to_fade):
                is_last = (idx_b == len(btns_to_fade) - 1)
                self.tweens.add(
                    b, f"BtnFade_{idx_b}", 0.0, 1.0, 0.45, "linear",
                    setter=lambda v, ent=b, g=my_gen: self._safe_set_alpha(ent, v) if g == self.gen else None,
                    on_complete=(lambda g=my_gen: setattr(self, "buttons_ready", True) if g == self.gen else None) if is_last else None,
                )
        except Exception:
            traceback.print_exc()

    @staticmethod
    def _is_up_held(inp: Any) -> bool:
        from ursina import held_keys
        if held_keys["up arrow"] or held_keys["w"]:
            return True
        if inp is not None:
            try:
                if hasattr(inp, "axis_held") and inp.axis_held(1, "Up"):
                    return True
            except Exception:
                pass
            try:
                if hasattr(inp, "get_move_vector") and inp.get_move_vector(1)[1] > 0.4:
                    return True
            except Exception:
                pass
        return False

    def update(self, dt: float, inp: Any) -> str | None:
        """Advance showcase animations and handle button hover/selection.

        Returns one of: "NEXT", "REPLAY", "RETURN_MG", "EXIT", "EXIT_LOBBY", or None.
        """
        for m in self.models:
            try:
                m.update_anim_loop(dt)
            except Exception:
                pass
        if self._is_up_held(inp):
            self._up_hold_grace = 1.0
        elif self._up_hold_grace > 0.0:
            self._up_hold_grace = max(0.0, self._up_hold_grace - dt)

        if not self.buttons_ready or self._action_fading:
            return None

        btn_items: list[tuple[str, Entity, tuple[float, float]]] = []
        if self.next_btn is not None and net_manager.mode != "client":
            btn_items.append(("NEXT", self.next_btn, self._next_base_scale))
        if self.replay_btn is not None and net_manager.mode != "client":
            btn_items.append(("REPLAY", self.replay_btn, self._replay_base_scale))
        if self.return_mg_btn is not None and net_manager.mode != "client":
            btn_items.append(("RETURN_MG", self.return_mg_btn, self._return_mg_base_scale))
        if self.exit_btn is not None and net_manager.mode != "client":
            btn_items.append(("EXIT", self.exit_btn, self._exit_base_scale))
        if self.exit_lobby_btn is not None:
            btn_items.append(("EXIT_LOBBY", self.exit_lobby_btn, self._exit_lobby_base_scale))
        if not btn_items:
            return None

        self.cursor_idx %= len(btn_items)
        if len(btn_items) > 1:
            left_hit = (inp.axis_pushed_once(1, "Left") if hasattr(inp, "axis_pushed_once") else False) or inp.button_just_pressed(1, "Left")
            right_hit = (inp.axis_pushed_once(1, "Right") if hasattr(inp, "axis_pushed_once") else False) or inp.button_just_pressed(1, "Right")
            if left_hit:
                self.cursor_idx = (self.cursor_idx - 1) % len(btn_items)
            elif right_hit:
                self.cursor_idx = (self.cursor_idx + 1) % len(btn_items)

        clicked: str | None = None
        for i, (act, btn, base_sc) in enumerate(btn_items):
            if getattr(btn, "hovered", False) or mouse.hovered_entity == btn:
                self.cursor_idx = i
                if mouse.left:
                    clicked = act

        for i, (act, btn, base_sc) in enumerate(btn_items):
            focused = (i == self.cursor_idx)
            mul = 1.10 if focused else 0.96
            btn.scale_x = lerp(btn.scale_x, base_sc[0] * mul, min(1.0, dt * 14))
            btn.scale_y = lerp(btn.scale_y, base_sc[1] * mul, min(1.0, dt * 14))
            shade = 1.0 if focused else 0.72
            try:
                btn.color = color.rgba(shade, shade, shade, btn.alpha)
            except Exception:
                pass

        if clicked is None and inp.button_just_released(1, "A"):
            clicked = btn_items[self.cursor_idx][0]
        if clicked == "RETURN_MG":
            hold_up = bool(self._up_hold_grace > 0.0 or self._is_up_held(inp))
            setattr(state, "_pending_return_mg_hold_up", hold_up)
        return clicked

    def start_fade_in(self, duration: float = 0.55) -> None:
        """Smooth black fade-in overlay on scene entry so minigames never hard-cut in."""
        if self._transition_overlay is not None:
            self._safe_destroy(self._transition_overlay)
            self._transition_overlay = None
        ov = Entity(
            parent=camera.ui,
            model="quad",
            color=color.black,
            position=(0.0, 0.0, -0.95),
            scale=(2.6, 1.7),
            shader=unlit_shader,
        )
        self._safe_set_alpha(ov, 1.0)
        self._transition_overlay = ov
        my_gen = self.gen

        def _step_in(a: float, e: Entity = ov, g: int = my_gen) -> None:
            if g != self.gen or self._transition_overlay is not e:
                return
            self._safe_set_alpha(e, a)

        def _done_in(e: Entity = ov, g: int = my_gen) -> None:
            if g != self.gen or self._transition_overlay is not e:
                return
            self._safe_destroy(e)
            self._transition_overlay = None

        self.tweens.add(
            ov,
            "transition_fade",
            1.0,
            0.0,
            max(0.05, float(duration)),
            easing="linear",
            setter=_step_in,
            on_complete=_done_in,
        )

    def run_with_fade_out(self, callback: Any, duration: float = 0.45) -> bool:
        """Fade screen smoothly to black, then execute callback (prevents double-clicks)."""
        if self._action_fading:
            return False
        self._action_fading = True
        if self._transition_overlay is not None:
            self._safe_destroy(self._transition_overlay)
            self._transition_overlay = None
        ov = Entity(
            parent=camera.ui,
            model="quad",
            color=color.black,
            position=(0.0, 0.0, -0.95),
            scale=(2.6, 1.7),
            shader=unlit_shader,
        )
        self._safe_set_alpha(ov, 0.0)
        self._transition_overlay = ov
        my_gen = self.gen

        def _step_out(a: float, e: Entity = ov, g: int = my_gen) -> None:
            if g != self.gen or self._transition_overlay is not e:
                return
            self._safe_set_alpha(e, a)

        def _done_out(cb: Any = callback, g: int = my_gen) -> None:
            if g != self.gen:
                return
            self._action_fading = False
            try:
                cb()
            except Exception:
                traceback.print_exc()

        self.tweens.add(
            ov,
            "transition_fade",
            0.0,
            1.0,
            max(0.05, float(duration)),
            easing="linear",
            setter=_step_out,
            on_complete=_done_out,
        )
        return True

    @staticmethod
    def exit_to_mode_select(manager: Any) -> None:
        """Return host (and synced MP clients) to character select for the current mode."""
        loc = str(getattr(state.StoredValues.GameValues, "Location", "") or "")
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({"type": "phase", "phase": "EXIT", "location": loc})
            import time as _t
            _t.sleep(0.05)
        state.scramble_duel_active = False
        state.scramble_duel_participants = []
        setattr(state, "scramble_party_mg_active", False)
        state.StoredValues.GameValues.IsScrambleGamestyle = False
        setattr(state, "standalone_duel_active", False)
        setattr(state, "standalone_duel_participants", [])
        setattr(state, "standalone_mg_style", "")
        manager.change_scene("MenuSelect2D")

    @staticmethod
    def handle_client_exit(manager: Any, msg: dict[str, Any] | None = None) -> None:
        """Handle host-broadcast EXIT by returning client to character select for that mode."""
        if msg and msg.get("location"):
            state.StoredValues.GameValues.Location = str(msg["location"])
        state.scramble_duel_active = False
        state.scramble_duel_participants = []
        setattr(state, "scramble_party_mg_active", False)
        state.StoredValues.GameValues.IsScrambleGamestyle = False
        setattr(state, "standalone_duel_active", False)
        setattr(state, "standalone_duel_participants", [])
        setattr(state, "standalone_mg_style", "")
        manager.change_scene("MenuSelect2D")

    @staticmethod
    def _apply_yellow_toad_egg() -> None:
        pid = state.PlayerIdentification
        cp = state.StoredValues.CharacterPlayers
        for i in range(1, 5):
            setattr(pid, f"AssignP{i}", "Computer")
            setattr(cp, f"CharacterP{i}", "YellowToad")

    @staticmethod
    def exit_to_minigame_select(manager: Any) -> None:
        """Return host (and synced MP clients) straight to the Minigame Selection menu.

        Preserves existing Player/CPU settings from Character Select, except for the
        built-in easter egg: with 1 Human + 1 CPU, holding Up while pressing Return
        to Minigame Selection resets all 4 slots to YellowToad CPUs.
        """
        from ursina import held_keys
        loc = "MiniGameSelect"
        state.StoredValues.GameValues.Location = loc

        pid = state.PlayerIdentification
        assigns = [getattr(pid, f"AssignP{i}", "") for i in range(1, 5)]
        humans = sum(1 for a in assigns if a == "Human")
        cpus = sum(1 for a in assigns if a == "Computer")
        holding_up = bool(getattr(state, "_pending_return_mg_hold_up", False))
        setattr(state, "_pending_return_mg_hold_up", False)
        if not holding_up:
            holding_up = ResultsScreenPreset._is_up_held(getattr(manager, "input", None))
        egg_triggered = (humans == 1 and cpus == 1 and holding_up)
        if egg_triggered:
            ResultsScreenPreset._apply_yellow_toad_egg()

        if net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "phase",
                "phase": "EXIT_MG_SELECT",
                "location": loc,
                "yellow_toad_egg": egg_triggered,
            })
            import time as _t
            _t.sleep(0.05)
        state.scramble_duel_active = False
        state.scramble_duel_participants = []
        setattr(state, "scramble_party_mg_active", False)
        state.StoredValues.GameValues.IsScrambleGamestyle = False
        setattr(state, "standalone_duel_active", False)
        setattr(state, "standalone_duel_participants", [])
        setattr(state, "standalone_mg_style", "")
        setattr(state, "skip_setup_to_mg_select", True)
        manager.change_scene("MenuSelect2D")

    @staticmethod
    def handle_client_exit_to_mg_select(manager: Any, msg: dict[str, Any] | None = None) -> None:
        """Handle host-broadcast EXIT_MG_SELECT by returning client directly to Minigame Selection."""
        state.StoredValues.GameValues.Location = str((msg or {}).get("location") or "MiniGameSelect")
        if msg and msg.get("yellow_toad_egg"):
            ResultsScreenPreset._apply_yellow_toad_egg()
        state.scramble_duel_active = False
        state.scramble_duel_participants = []
        setattr(state, "scramble_party_mg_active", False)
        state.StoredValues.GameValues.IsScrambleGamestyle = False
        setattr(state, "standalone_duel_active", False)
        setattr(state, "standalone_duel_participants", [])
        setattr(state, "standalone_mg_style", "")
        setattr(state, "skip_setup_to_mg_select", True)
        manager.change_scene("MenuSelect2D")
