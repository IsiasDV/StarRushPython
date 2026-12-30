"""WinnerStarResults scene — Final Scramble Party coin-to-star tally and synced elimination reveal."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any

from ursina import Entity, Text, Vec3, camera, color, destroy, lerp, mouse, window
from ursina.shaders import unlit_shader

from coords import color_rgb
from data.assets import (
    FONT_PARTY_CONFETTI,
    MODEL_CHARACTERS,
    MODEL_MEH_WIN,
    MODEL_NPC_REFEREE,
    SFX_GAME_END,
    VO_AP_WINNER,
    VO_AP_NAME_P,
    SFX_TOAD_LOSE_POOL,
    SFX_TOAD_WIN_POOL,
    TEX_EXIT_BUTTON,
    TEX_RESULTS_BLUE_GRADIENT,
    TEX_SCRAMBLE_TEXTBOX,
    get_char_sfx_pool,
)
from model_utils import (
    AnimatedToad,
    TOAD_EYE_HAPPY,
    TOAD_MOUTH_SMILE,
    aim_camera_level,
    setup_scene_lighting,
)
from network import net_manager
from scenes.base import BaseScene
from state import state


ALLY_MODEL_MAP = {
    "Beh": MODEL_NPC_REFEREE,
    "Base Toad": MODEL_CHARACTERS["BaseToad"],
}
ALLY_YAW_OFFSET = {
    "Beh": 90.0,
    "Base Toad": 0.0,
}

CHAR_DISPLAY_NAMES = {
    "RedToad": "Red Toad",
    "BlueToad": "Blue Toad",
    "GreenToad": "Green Toad",
    "YellowToad": "Yellow Toad",
    "BaseToad": "Base Toad",
    "VoidClassic": "Void",
    "Meh": "Meh",
}


@dataclass
class ContestantEntry:
    slot: int
    char_key: str
    role: str
    coins: int
    stars: int
    allies: list[str] = field(default_factory=list)
    place: int = 1
    model: AnimatedToad | None = None
    ally_models: list[AnimatedToad] = field(default_factory=list)
    card_bg: Entity | None = None
    card_txt: Text | None = None
    home_x: float = 0.0
    home_ui_x: float = 0.0
    eliminated: bool = False
    elim_progress: float = 0.0
    elim_dir: float = 1.0


class WinnerStarResultsScene(BaseScene):
    """Side-by-side final standings with 10-coin -> 1-star tally and synced elimination reveal."""

    name = "WinnerStarResults"

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self.lights: list[Any] = []
        self.entries: list[ContestantEntry] = []
        self.phase: str = "TALLY_MSG"
        self.phase_t: float = 0.0
        self._tally_acc: float = 0.0
        self._elim_timers: list[float] = [2.8, 3.0, 4.0]
        self._elim_order: list[ContestantEntry] = []
        self._elim_idx: int = 0
        self._elim_wait_t: float = 0.0
        self._winner_entry: ContestantEntry | None = None
        self._winner_shown_t: float = 0.0
        self._vo_name_timer: float = 0.0
        self._vo_name_slot: int = 0

        self._textbox_bg: Entity | None = None
        self._textbox_txt: Text | None = None
        self._textbox_hint: Text | None = None
        self._winner_txt: Text | None = None
        self._exit_btn: Entity | None = None
        self._exit_btn_base: tuple[float, float] = (0.30, 0.12)
        self._exit_shown: bool = False
        self._cam_pos = Vec3(0.0, 1.35, -6.2)
        self._cam_look = Vec3(0.0, 0.65, 0.0)

    def _play_sfx(self, pool: list[str], volume: float = 0.85) -> None:
        if not pool:
            return
        try:
            from ursina import Audio
            Audio(random.choice(pool), autoplay=True, loop=False, volume=volume)
        except Exception:
            pass

    def _set_textbox(self, text: str | None, hint: str = "") -> None:
        for e in (self._textbox_bg, self._textbox_txt, self._textbox_hint):
            if e is not None:
                try:
                    destroy(e)
                except Exception:
                    pass
        self._textbox_bg = None
        self._textbox_txt = None
        self._textbox_hint = None
        if not text:
            return
        self._textbox_bg = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_SCRAMBLE_TEXTBOX,
            position=(0.0, -0.34, -0.60),
            scale=(1.28, 0.24),
            shader=unlit_shader,
        ))
        self._textbox_txt = self.track(Text(
            text=text,
            origin=(0, 0),
            position=(0.0, -0.32, -0.62),
            scale=1.08,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        if hint:
            self._textbox_hint = self.track(Text(
                text=hint,
                origin=(0, 0),
                position=(0.0, -0.41, -0.62),
                scale=0.68,
                color=color.rgba(*color_rgb(255, 224, 120)),
            ))

    def _refresh_card_text(self, ce: ContestantEntry) -> None:
        if ce.card_txt is None:
            return
        cname = CHAR_DISPLAY_NAMES.get(ce.char_key, ce.char_key)
        tag = "YOU" if ce.role == "Human" else ("NET" if ce.role in ("Remote", "Net") else "CPU")
        ce.card_txt.text = f"P{ce.slot} {tag}  •  {cname}\nStars: {ce.stars}   Coins: {ce.coins}"

    def _compute_rankings(self) -> None:
        ordered = sorted(self.entries, key=lambda e: (e.stars, e.coins, -e.slot), reverse=True)
        for idx, ce in enumerate(ordered):
            ce.place = idx + 1
        # Eliminate 4th -> 3rd -> 2nd (all except index 0 = winner)
        self._elim_order = list(reversed(ordered[1:]))
        self._winner_entry = ordered[0] if ordered else None

    def _spawn_contestants(self) -> None:
        raw_players = list(getattr(state, "scramble_final_results", []) or [])
        if not raw_players:
            cp = state.StoredValues.CharacterPlayers
            fallback_chars = [
                cp.CharacterP1 or "RedToad",
                cp.CharacterP2 or "BlueToad",
                cp.CharacterP3 or "GreenToad",
                cp.CharacterP4 or "YellowToad",
            ]
            raw_players = [
                {"slot": i + 1, "char_key": fallback_chars[i], "role": "Human" if i == 0 else "Computer", "coins": 25 - i * 5, "stars": 0, "allies": []}
                for i in range(4)
            ]

        n = len(raw_players)
        xs = [-2.55, -0.85, 0.85, 2.55] if n == 4 else [(-1.6 * (n - 1) / 2.0) + i * 1.6 for i in range(n)]
        ui_xs = [-0.54, -0.18, 0.18, 0.54] if n == 4 else [(-0.42 * (n - 1) / 2.0) + i * 0.42 for i in range(n)]

        for i, pd in enumerate(raw_players):
            ck = str(pd.get("char_key", "RedToad"))
            ce = ContestantEntry(
                slot=int(pd.get("slot", i + 1)),
                char_key=ck,
                role=str(pd.get("role", "Computer")),
                coins=int(pd.get("coins", 0)),
                stars=int(pd.get("stars", 0)),
                allies=list(pd.get("allies", []) or []),
                home_x=xs[i],
                home_ui_x=ui_xs[i],
                elim_dir=-1.0 if xs[i] < 0 else 1.0,
            )
            m_path = MODEL_CHARACTERS.get(ck, MODEL_CHARACTERS["BaseToad"])
            toad = AnimatedToad(m_path, position=(ce.home_x, 0.0, 0.0), target_height=1.18)
            toad.rotation_y = 0.0
            toad.play_anim("IdleRest", loop=True, speed=1.0)
            ce.model = toad

            # Spawn collected allies standing cleanly behind this contestant
            for ai, a_name in enumerate(ce.allies):
                a_path = ALLY_MODEL_MAP.get(a_name, MODEL_CHARACTERS["BaseToad"])
                row = (ai // 2) + 1
                side = -0.48 if (ai % 2 == 0) else 0.48
                if len(ce.allies) == 1:
                    side = 0.0
                ax = ce.home_x + side
                az = 0.92 * row
                am = AnimatedToad(a_path, position=(ax, 0.0, az), target_height=0.92)
                am.rotation_y = ALLY_YAW_OFFSET.get(a_name, 0.0)
                am.play_anim("IdleRest", loop=True, speed=1.0)
                ce.ally_models.append(am)

            ce.card_bg = self.track(Entity(
                parent=camera.ui,
                model="quad",
                position=(ce.home_ui_x, 0.34, -0.35),
                scale=(0.32, 0.13),
                color=color.rgba(*color_rgb(20, 14, 38, 225)),
                shader=unlit_shader,
            ))
            ce.card_txt = self.track(Text(
                text="",
                origin=(0, 0),
                position=(ce.home_ui_x, 0.34, -0.37),
                scale=0.72,
                color=color.rgba(*color_rgb(255, 232, 128)),
                font=FONT_PARTY_CONFETTI,
            ))
            self._refresh_card_text(ce)
            self.entries.append(ce)

    def on_enter(self) -> None:
        window.color = color.rgba(*color_rgb(6, 18, 51))
        self.lights = setup_scene_lighting("results")
        aim_camera_level(self._cam_pos, self._cam_look)

        aspect = max(0.5, float(getattr(window, "aspect_ratio", 16 / 9)))
        fwd = camera.forward.normalized()
        bg_dist = 10.5
        bg_half_w = bg_dist * math.tan(math.radians(float(camera.fov) * 0.5))
        bg_half_h = bg_half_w / aspect
        bg_pos = self._cam_pos + fwd * bg_dist
        bg = self.track(Entity(
            model="quad",
            texture=TEX_RESULTS_BLUE_GRADIENT,
            position=(bg_pos.x, bg_pos.y, bg_pos.z),
            scale=(2.0 * bg_half_w * 1.12, 2.0 * bg_half_h * 1.12),
            shader=unlit_shader,
            double_sided=True,
        ))
        bg.rotation = camera.rotation
        try:
            bg.setDepthWrite(False)
        except Exception:
            pass

        raw_timers = list(getattr(state, "scramble_result_timers", []) or [])
        if len(raw_timers) >= 3:
            self._elim_timers = [float(raw_timers[0]), float(raw_timers[1]), float(raw_timers[2])]
        else:
            self._elim_timers = [
                round(random.uniform(2.0, 5.0), 2),
                round(random.uniform(2.0, 5.0), 2),
                round(random.uniform(3.0, 6.0), 2),
            ]

        self._spawn_contestants()
        self.phase = "TALLY_MSG"
        self.phase_t = 0.0
        self._set_textbox(
            "10 Coins equals 1 Star, let's tally the results!",
            "Host: [A / Enter / Click] to start" if net_manager.mode == "host" else "",
        )

    def _poll_net(self) -> None:
        if net_manager.mode not in ("host", "client"):
            return
        for msg in net_manager.poll_messages():
            mt = msg.get("type")
            if mt == "phase" and msg.get("phase") == "EXIT" and net_manager.mode == "client":
                state.skip_title_to_lobby = True
                self.manager.change_scene("TitletoGame")
                return
            if mt == "exit_lobby" and net_manager.mode == "client":
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")
                return
            if mt == "winner_results_step" and net_manager.mode == "client":
                st = str(msg.get("step", ""))
                if st == "TALLYING" and self.phase == "TALLY_MSG":
                    self.phase = "TALLYING"
                    self.phase_t = 0.0
                    self._tally_acc = 0.0
                elif st == "ELIMINATING" and self.phase in ("TALLY_MSG", "TALLYING", "WHO_WON_MSG"):
                    self._set_textbox(None)
                    self._compute_rankings()
                    self.phase = "ELIMINATING"
                    self._elim_idx = 0
                    self._elim_wait_t = 0.0

    def _swap_to_winner_model(self, ce: ContestantEntry) -> None:
        if ce.model is None:
            return
        if "meh" in ce.char_key.lower():
            pos = (ce.model.x, ce.model.y, ce.model.z)
            try:
                ce.model.destroy()
            except Exception:
                pass
            win_m = AnimatedToad(MODEL_MEH_WIN, position=pos, target_height=1.18)
            win_m.rotation_y = 0.0
            win_m.play_anim("WinMinigame" if win_m.has_anim("WinMinigame") else "IdleRest", loop=True, speed=1.0)
            ce.model = win_m
        else:
            ce.model.play_anim("WinMinigame" if ce.model.has_anim("WinMinigame") else "Jump", loop=True, speed=1.0)
            ce.model.set_expression(eye=TOAD_EYE_HAPPY, mouth=TOAD_MOUTH_SMILE)
        for am in ce.ally_models:
            am.play_anim("Jump" if am.has_anim("Jump") else "IdleRest", loop=True, speed=1.0)

    def _show_exit_button(self) -> None:
        if self._exit_shown:
            return
        self._exit_shown = True
        self._exit_btn = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_EXIT_BUTTON,
            position=(0.0, -0.36, -0.65),
            scale=self._exit_btn_base,
            shader=unlit_shader,
            collider="box",
        ))

    def _trigger_exit(self) -> None:
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({"type": "phase", "phase": "EXIT"})
        state.skip_title_to_lobby = True
        self.manager.change_scene("TitletoGame")

    def update(self, dt: float) -> None:
        super().update(dt)
        dt = min(float(dt), 0.05)
        inp = self.manager.input

        self._poll_net()
        if self.manager.current is not self:
            return

        if self._vo_name_timer > 0.0:
            self._vo_name_timer -= dt
            if self._vo_name_timer <= 0.0 and self._vo_name_slot in VO_AP_NAME_P:
                self._play_sfx([VO_AP_NAME_P[self._vo_name_slot]], 1.0)
                self._vo_name_slot = 0

        # Keep animations running cleanly
        for ce in self.entries:
            if ce.model is not None:
                ce.model.update_anim_loop(dt)
            for am in ce.ally_models:
                am.update_anim_loop(dt)

        self.phase_t += dt

        if self.phase == "TALLY_MSG":
            advance = self.phase_t >= 1.9
            if net_manager.mode != "client" and (inp.button_just_pressed(1, "A") or mouse.left):
                advance = True
            if advance and net_manager.mode != "client":
                self.phase = "TALLYING"
                self.phase_t = 0.0
                self._tally_acc = 0.25
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "winner_results_step", "step": "TALLYING"})
            elif advance and self.phase_t >= 2.2:
                self.phase = "TALLYING"
                self.phase_t = 0.0
                self._tally_acc = 0.25

        elif self.phase == "TALLYING":
            self._tally_acc += dt
            if self._tally_acc >= 0.45:
                self._tally_acc = 0.0
                any_converted = False
                for ce in self.entries:
                    if ce.coins >= 10:
                        ce.coins -= 10
                        ce.stars += 1
                        self._refresh_card_text(ce)
                        any_converted = True
                if any_converted:
                    self._play_sfx(SFX_TOAD_WIN_POOL, 0.45)
                else:
                    self.phase = "WHO_WON_MSG"
                    self.phase_t = 0.0
                    self._set_textbox("Alright! Who won this time?")

        elif self.phase == "WHO_WON_MSG":
            advance = self.phase_t >= 1.8
            if net_manager.mode != "client" and (inp.button_just_pressed(1, "A") or mouse.left):
                advance = True
            if advance:
                self._set_textbox(None)
                self._compute_rankings()
                self.phase = "ELIMINATING"
                self._elim_idx = 0
                self._elim_wait_t = 0.0
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "winner_results_step", "step": "ELIMINATING"})

        elif self.phase == "ELIMINATING":
            # Animate already-eliminated contestants sliding off-screen
            for ce in self.entries:
                if ce.eliminated and ce.elim_progress < 1.0:
                    ce.elim_progress = min(1.0, ce.elim_progress + dt * 2.1)
                    ease = ce.elim_progress * ce.elim_progress
                    dx = ce.elim_dir * 7.5 * ease
                    dux = ce.elim_dir * 1.45 * ease
                    if ce.model is not None:
                        ce.model.x = ce.home_x + dx
                    for ai, am in enumerate(ce.ally_models):
                        row = (ai // 2) + 1
                        side = -0.48 if (ai % 2 == 0) else 0.48
                        if len(ce.ally_models) == 1:
                            side = 0.0
                        am.x = ce.home_x + side + dx
                    if ce.card_bg is not None:
                        ce.card_bg.x = ce.home_ui_x + dux
                    if ce.card_txt is not None:
                        ce.card_txt.x = ce.home_ui_x + dux

            if self._elim_idx < len(self._elim_order):
                wait_dur = self._elim_timers[min(self._elim_idx, len(self._elim_timers) - 1)]
                self._elim_wait_t += dt
                if self._elim_wait_t >= wait_dur:
                    ce = self._elim_order[self._elim_idx]
                    ce.eliminated = True
                    ce.elim_progress = 0.0
                    self._play_sfx(get_char_sfx_pool(ce.char_key, "lose", SFX_TOAD_LOSE_POOL), 0.72)
                    self._elim_idx += 1
                    self._elim_wait_t = 0.0
            else:
                # All losers triggered — wait until everyone finishes sliding off, center winner
                all_done = all(ce.elim_progress >= 1.0 for ce in self._elim_order)
                if self._winner_entry is not None:
                    w = self._winner_entry
                    spd = min(1.0, dt * 4.5)
                    if w.model is not None:
                        w.model.x = lerp(w.model.x, 0.0, spd)
                    for ai, am in enumerate(w.ally_models):
                        side = -0.48 if (ai % 2 == 0) else 0.48
                        if len(w.ally_models) == 1:
                            side = 0.0
                        am.x = lerp(am.x, side, spd)
                    if w.card_bg is not None:
                        w.card_bg.x = lerp(w.card_bg.x, 0.0, spd)
                    if w.card_txt is not None:
                        w.card_txt.x = lerp(w.card_txt.x, 0.0, spd)
                if all_done:
                    self.phase = "WINNER_WAIT"
                    self.phase_t = 0.0

        elif self.phase == "WINNER_WAIT":
            if self._winner_entry is not None:
                w = self._winner_entry
                if w.model is not None:
                    w.model.x = lerp(w.model.x, 0.0, min(1.0, dt * 8.0))
                if w.card_bg is not None:
                    w.card_bg.x = lerp(w.card_bg.x, 0.0, min(1.0, dt * 8.0))
                if w.card_txt is not None:
                    w.card_txt.x = lerp(w.card_txt.x, 0.0, min(1.0, dt * 8.0))
            if self.phase_t >= 0.5:
                self.phase = "WINNER_SHOW"
                self.phase_t = 0.0
                self._winner_shown_t = 0.0
                if self._winner_entry is not None:
                    w = self._winner_entry
                    self._swap_to_winner_model(w)
                    self._play_sfx([SFX_GAME_END], 0.85)
                    self._play_sfx([VO_AP_WINNER], 1.0)
                    self._vo_name_slot = max(1, min(4, int(w.slot)))
                    self._vo_name_timer = 1.52
                    self._play_sfx(get_char_sfx_pool(w.char_key, "win", SFX_TOAD_WIN_POOL), 0.95)
                    cname = CHAR_DISPLAY_NAMES.get(w.char_key, w.char_key)
                    self._winner_txt = self.track(Text(
                        text=f"{cname} is the winner!",
                        origin=(0, 0),
                        position=(0.0, -0.18, -0.55),
                        scale=1.55,
                        color=color.rgba(*color_rgb(255, 224, 88)),
                        font=FONT_PARTY_CONFETTI,
                    ))

        elif self.phase == "WINNER_SHOW":
            self._winner_shown_t += dt
            if not self._exit_shown and self._winner_shown_t >= 4.0:
                self._show_exit_button()
            if self._exit_shown and self._exit_btn is not None:
                hov = bool(self._exit_btn.hovered)
                mul = 1.08 if hov else 1.0
                self._exit_btn.scale_x = lerp(self._exit_btn.scale_x, self._exit_btn_base[0] * mul, min(1.0, dt * 14))
                self._exit_btn.scale_y = lerp(self._exit_btn.scale_y, self._exit_btn_base[1] * mul, min(1.0, dt * 14))
                if (hov and mouse.left) or inp.button_just_pressed(1, "A"):
                    self._trigger_exit()

    def on_exit(self) -> None:
        for ce in self.entries:
            if ce.model is not None:
                try:
                    ce.model.destroy()
                except Exception:
                    pass
            for am in ce.ally_models:
                try:
                    am.destroy()
                except Exception:
                    pass
        self.entries.clear()
        try:
            from lighting import clear_scene_lighting
            clear_scene_lighting(self.lights)
        except Exception:
            pass
        self.lights = []
        super().on_exit()
