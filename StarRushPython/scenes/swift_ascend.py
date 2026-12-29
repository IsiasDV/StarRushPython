"""Swift Ascend — Staircase Jump-Racing Minigame.

Features:
- 4-player race plus 2- and 3-player Ally Duel variants (mirroring 'You win some..').
- A button jumps up 1 step; B button jumps up 2 steps.
- Random metallic spikes placed on steps (never back-to-back), synced across MP.
- Landing on a spiked step launches you back down to the previous step and stuns for 0.25s.
- Centered ranked results screen with 'Next' (party/duel) or 'Replay'/'Exit' (standalone).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any

from ursina import Audio, Entity, Text, Vec3, camera, color, destroy, lerp, mouse, window
from ursina.shaders import unlit_shader

from data.assets import (
    FONT_PARTY_CONFETTI,
    MODEL_CHARACTERS,
    MODEL_SWIFT_ASCEND_MAP,
    MODEL_SWIFT_ASCEND_PODIUM,
    MODEL_SWIFT_ASCEND_SPIKE,
    MUSIC_SWIFT_ASCEND,
    SFX_GAME_END,
    SFX_TOAD_HIT_POOL,
    SFX_TOAD_LOSE_POOL,
    SFX_TOAD_JUMP_POOL,
    SFX_TOAD_WIN_POOL,
    get_char_sfx_pool,
    TEX_EXIT_BUTTON,
    TEX_FADE_BLACK,
    TEX_SWIFT_ASCEND_SKY_GRADIENT,
    TEX_FINISH_TEXT,
    TEX_NEXT_BUTTON,
    TEX_REPLAY_BUTTON,
)
from external_events.character_instruction import resolve_player_model_key
from coords import color_rgb
from model_utils import (
    LeaderCrownTracker,
    AnimatedToad,
    TOAD_FACE_YAW_OFFSET,
    TOAD_EYE_HAPPY,
    TOAD_EYE_SAD_OPEN,
    TOAD_EYE_SAD_CLOSED,
    TOAD_MOUTH_SMILE,
    TOAD_MOUTH_FROWN,
    aim_camera_level,
    apply_scene_color_grade,
    create_blob_shadow,
    fit_glb_to_size,
    setup_scene_lighting,
)
from network import net_manager
from results_screen import ResultsScreenPreset, ResultEntry
from start_sequence import StartSequencePreset
from settings import settings
from scenes.base import BaseScene
from state import state

NUM_STEPS = 21
MAP_NODE_SCALE = 1.6241653
MAP_WORLD_SCALE = 0.42
STEP_DEPTH = 0.900
STEP_HEIGHT = 0.417
STAIR_WIDTH = 8.4
STUN_DURATION = 0.25
JUMP_1_DUR = 0.19
JUMP_2_DUR = 0.27
KNOCKBACK_DUR = 0.26
INTRO_DUR = 3.4
COUNTDOWN_DUR = 3.0
FINISH_PAUSE_SECONDS = 2.6
# Podium spot offsets relative to top landing (fy, fz): 1st (tall center), 2nd (left), 3rd (right)
PODIUM_SPOTS = [
    (0.0, 0.85, 0.70),
    (-1.45, 0.42, 0.70),
    (1.45, 0.42, 0.70),
]


def _step_yz(step: int) -> tuple[float, float]:
    """Return exact (top_y, center_z) measured directly from JumpRaceMap.glb treads (0..21)."""
    s = max(0, min(NUM_STEPS, int(step)))
    if s == 0:
        return 0.005, -0.35
    if s == NUM_STEPS:
        return 8.76, 20.15
    # Linear fit through measured steps 1..20 (dy=0.9921*0.42=0.4167, dz=2.1426*0.42=0.9000)
    return float(0.42 + (s - 1) * 0.4167), float(0.90 + (s - 1) * 0.9000)


def _lane_x(idx: int, total: int) -> float:
    """Evenly space 2, 3, or 4 racers across the staircase width."""
    if total <= 1:
        return 0.0
    span = min(4.6, 1.45 * (total - 1))
    return -span * 0.5 + (span / (total - 1)) * idx


def _generate_spikes(num_steps: int = NUM_STEPS) -> list[int]:
    """Generate random spiked step indices; never back-to-back, never on start/finish."""
    spikes: list[int] = []
    prev_spiked = False
    for s in range(2, num_steps - 1):
        if prev_spiked:
            prev_spiked = False
            continue
        if random.random() < 0.34:
            spikes.append(s)
            prev_spiked = True
        else:
            prev_spiked = False
    return spikes


@dataclass
class AscendRacer:
    slot: int
    role: str  # "Human" | "CPU" | "Remote"
    char_key: str
    lane_idx: int
    total_racers: int
    toad: AnimatedToad
    shadow: Entity | None = None
    step: int = 0
    prev_safe_step: int = 0
    jumping: bool = False
    jump_t: float = 0.0
    jump_dur: float = JUMP_1_DUR
    jump_from_step: int = 0
    jump_to_step: int = 0
    knockback: bool = False
    kb_t: float = 0.0
    kb_from_step: int = 0
    kb_to_step: int = 0
    stun_timer: float = 0.0
    finished: bool = False
    finish_time: float = 0.0
    ai_timer: float = 0.0


class SwiftAscendScene(BaseScene):
    name = "SwiftAscend"

    def __init__(self, manager) -> None:
        super().__init__(manager)
        self.lights: list[Entity] = []
        self.racers: list[AscendRacer] = []
        self._leader_crowns = LeaderCrownTracker(scale=0.125, y_offset=1.22)
        self.spike_steps: set[int] = set()
        self.spike_entities: list[Entity] = []
        self.phase: str = "INTRO"
        self.intro_t: float = 0.0
        self._fade_t: float = 0.0
        self._fade_overlay: Entity | None = None
        self.countdown: float = COUNTDOWN_DUR
        self.podium_entity: Entity | None = None
        self.map_entity: Entity | None = None
        self.race_time: float = 0.0
        self.phase_text: Text | None = None
        self.hud_hint: Text | None = None
        self.progress_text: Text | None = None
        self.finish_order: list[AscendRacer] = []
        self.finish_graphic: Entity | None = None
        self.finish_timer: float = 0.0
        self.music: Audio | None = None
        self._net_send_acc: float = 0.0
        self._client_init_done: bool = False

        # Results UI
        self.results_entities: list[Any] = []
        self.results_models: list[AnimatedToad] = []
        self.next_btn: Entity | None = None
        self.replay_btn: Entity | None = None
        self.exit_btn: Entity | None = None
        self._results_cursor_idx: int = 0
        self._results_buttons_ready: bool = False
        self.results_preset = ResultsScreenPreset(self.tweens)
        self.start_preset = StartSequencePreset(self.tweens)
        self.sky_quad: Entity | None = None
        self._duel_winner_slot: int | None = None
        self._next_base_scale = (0.28, 0.14)
        self._replay_base_scale = (0.28, 0.16)
        self._exit_base_scale = (0.28, 0.16)

    def _play_sfx(self, pool: list[str], volume_mul: float = 1.0) -> None:
        if not pool:
            return
        try:
            Audio(random.choice(pool), autoplay=True, volume=0.65 * volume_mul)
        except Exception:
            pass

    def _start_music(self) -> None:
        if self.music is not None:
            return
        try:
            self.music = Audio(MUSIC_SWIFT_ASCEND, loop=True, autoplay=True, volume=settings.music_volume)
        except Exception:
            self.music = None

    def _build_staircase(self) -> None:
        # Load JumpRaceMap.glb with EXACT uniform scale & offset from measured tread geometry (zero grey bars!)
        fy, fz = _step_yz(NUM_STEPS)
        eff_s = MAP_WORLD_SCALE / MAP_NODE_SCALE
        try:
            mp = self.track(Entity(
                model=MODEL_SWIFT_ASCEND_MAP,
                position=(-3.78, 0.0, -4.245),
                rotation=(0, 0, 0),
                scale=(eff_s, eff_s, eff_s),
                double_sided=True,
            ))
            apply_scene_color_grade(mp, "sunny_day", (1.03, 1.0, 0.94, 1.0))
            self.map_entity = mp
        except Exception:
            self.map_entity = None

        # Place Podium.glb cleanly on the Step 21 top landing (matches screenshot 1)
        try:
            pod = self.track(Entity(
                model=MODEL_SWIFT_ASCEND_PODIUM,
                position=(0.0, fy, fz + 0.70),
                rotation=(0, 0, 0),
            ))
            fit_glb_to_size(pod, (4.6, 0.85, 1.55))
            apply_scene_color_grade(pod, "sunny_day", (1.05, 1.02, 0.95, 1.0))
            self.podium_entity = pod
        except Exception:
            self.podium_entity = None

    def _spawn_spikes(self, spike_list: list[int]) -> None:
        for e in self.spike_entities:
            try:
                destroy(e)
            except Exception:
                pass
        self.spike_entities.clear()
        self.spike_steps = set(int(s) for s in spike_list)
        for s in sorted(self.spike_steps):
            top_y, cz = _step_yz(s)
            # Metallic SpikeHazard.glb slightly embedded into the step tread
            for xi in (-3.0, -1.8, -0.6, 0.6, 1.8, 3.0):
                spk = self.track(Entity(
                    model=MODEL_SWIFT_ASCEND_SPIKE,
                    position=(xi, top_y + 0.05, cz),
                    double_sided=True,
                ))
                fit_glb_to_size(spk, (0.72, 0.48, 0.56))
                self.spike_entities.append(spk)

    def _get_participants(self) -> list[int]:
        if getattr(state, "scramble_duel_active", False):
            parts = list(getattr(state, "scramble_duel_participants", []) or [])
            if len(parts) >= 2:
                return sorted(int(s) for s in parts)
        if getattr(state, "standalone_duel_active", False):
            parts = list(getattr(state, "standalone_duel_participants", []) or [])
            if len(parts) >= 2:
                return sorted(int(s) for s in parts)
        return [1, 2, 3, 4]

    def _build_racers(self, participants: list[int], slot_chars: dict[int, str] | None = None) -> None:
        for r in self.racers:
            try:
                r.toad.destroy()
            except Exception:
                pass
            if r.shadow is not None:
                try:
                    destroy(r.shadow)
                except Exception:
                    pass
        self.racers.clear()
        self.finish_order.clear()
        cp = state.StoredValues.CharacterPlayers
        chars = {
            1: cp.CharacterP1,
            2: cp.CharacterP2,
            3: cp.CharacterP3,
            4: cp.CharacterP4,
        }
        pid = state.PlayerIdentification
        roles = {
            1: pid.AssignP1,
            2: pid.AssignP2,
            3: pid.AssignP3,
            4: pid.AssignP4,
        }
        default_pool = {1: "RedToad", 2: "BlueToad", 3: "GreenToad", 4: "YellowToad"}
        total = len(participants)
        y0, z0 = _step_yz(0)
        for idx, slot in enumerate(participants):
            raw_role = str(roles.get(slot, "Computer") or "Computer").lower()
            net_slot_type = str(net_manager.slots.get(slot, {}).get("type", "") or "").lower()
            if net_manager.mode == "singleplayer":
                role = "Human" if raw_role == "human" else "CPU"
            elif slot == net_manager.local_slot:
                role = "Human"
            elif raw_role in ("human", "remote") or net_slot_type == "human":
                role = "Remote"
            else:
                role = "CPU"
            if slot_chars and slot in slot_chars:
                ckey = resolve_player_model_key(slot_chars[slot])
            else:
                raw_char = chars.get(slot, "") or default_pool.get(slot, "RedToad")
                ckey = resolve_player_model_key(raw_char)
            lx = _lane_x(idx, total)
            toad = AnimatedToad(
                MODEL_CHARACTERS.get(ckey, MODEL_CHARACTERS["BaseToad"]),
                position=(lx, y0, z0),
                target_height=0.95,
            )
            toad.rotation_y = TOAD_FACE_YAW_OFFSET  # Face +Z up the staircase
            toad.play_anim("IdleRest", loop=True, speed=1.0)
            sh = self.track(create_blob_shadow(position=(lx, y0 + 0.03, z0), scale=0.84, alpha=0.72))
            self.racers.append(AscendRacer(
                slot=slot,
                role=role,
                char_key=ckey,
                lane_idx=idx,
                total_racers=total,
                toad=toad,
                shadow=sh,
                ai_timer=random.uniform(0.18, 0.42),
            ))

    def on_enter(self) -> None:
        window.color = color.rgba(*color_rgb(28, 10, 52))
        camera.fov = 58
        camera.rotation = (0.0, 0.0, 0.0)
        self.lights = setup_scene_lighting("swift_ascend")
        self.phase = "INTRO"
        self.intro_t = 0.0
        self.countdown = COUNTDOWN_DUR
        self.race_time = 0.0
        self.finish_order.clear()
        self.finish_graphic = None
        self.finish_timer = 0.0
        self.music = None
        self.results_entities.clear()
        self.results_models.clear()
        self.next_btn = None
        self.replay_btn = None
        self.exit_btn = None
        self._results_buttons_ready = False
        self._results_cursor_idx = 0
        self._duel_winner_slot = None
        self._net_send_acc = 0.0
        self._client_init_done = False

        self.sky_quad = self.track(Entity(
            model="quad",
            texture=TEX_SWIFT_ASCEND_SKY_GRADIENT,
            position=(0.0, 20.0, 120.0),
            scale=(240.0, 140.0),
            shader=unlit_shader,
            double_sided=True,
        ))
        try:
            self.sky_quad.setDepthWrite(False)
            self.sky_quad.setBin("background", 0)
        except Exception:
            pass
        self._build_staircase()
        participants = self._get_participants()
        self._build_racers(participants)

        if net_manager.mode != "client":
            spikes = _generate_spikes(NUM_STEPS)
            self._spawn_spikes(spikes)
            if net_manager.mode == "host":
                self._send_sa_init()
        else:
            net_manager.broadcast_or_send({"type": "sa_ready"})

        self.phase_text = self.track(Text(
            text="SWIFT ASCEND",
            origin=(0, 0),
            position=(0.0, 0.41, -0.5),
            scale=1.5,
            color=color.rgba(*color_rgb(255, 232, 92)),
            font=FONT_PARTY_CONFETTI,
        ))
        self.hud_hint = self.track(Text(
            text="[A / Space] Jump 1 Step   [B / Shift] Jump 2 Steps   Avoid Spikes!",
            origin=(0, 0),
            position=(0.0, -0.43, -0.5),
            scale=0.82,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        self.progress_text = self.track(Text(
            text="",
            origin=(-0.5, 0),
            position=(-0.82, 0.41, -0.5),
            scale=0.85,
            color=color.rgba(*color_rgb(255, 255, 255)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._fade_overlay = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_FADE_BLACK,
            position=(0.0, 0.0, -0.85),
            scale=(2.4, 1.5),
            alpha=0.0,
            shader=unlit_shader,
            visible=False,
        ))
        self._apply_intro_camera(0.0)
        self.results_preset.start_fade_in(0.55)

    def on_exit(self) -> None:
        if self.music is not None:
            try:
                self.music.stop()
            except Exception:
                pass
            self.music = None
        for r in self.racers:
            try:
                r.toad.destroy()
            except Exception:
                pass
        self.racers.clear()
        self.results_preset.clear()
        self.start_preset.dispose()
        for m in self.results_models:
            try:
                m.destroy()
            except Exception:
                pass
        self.results_models.clear()
        from lighting import clear_scene_lighting
        clear_scene_lighting(self.lights)
        self._leader_crowns.clear()
        super().on_exit()

    def _send_sa_init(self) -> None:
        if net_manager.mode != "host":
            return
        net_manager.broadcast_or_send({
            "type": "sa_init",
            "participants": [r.slot for r in self.racers],
            "spikes": sorted(self.spike_steps),
            "slot_chars": {str(r.slot): r.char_key for r in self.racers},
            "phase": self.phase,
            "countdown": self.countdown,
            "race_time": self.race_time,
        })

    def _racers_payload(self) -> list[dict[str, Any]]:
        return [
            {"slot": r.slot, "step": r.step, "finished": r.finished, "finish_time": r.finish_time}
            for r in self.racers
        ]

    def _snap_to_podium(self, r: AscendRacer, p_idx: int) -> None:
        fy_top, fz_top = _step_yz(NUM_STEPS)
        if 0 <= p_idx < len(PODIUM_SPOTS):
            px_off, py_off, pz_off = PODIUM_SPOTS[p_idx]
            r.toad.x = px_off
            r.toad.y = fy_top + py_off
            r.toad.z = fz_top + pz_off
            if r.shadow is not None:
                r.shadow.x, r.shadow.y, r.shadow.z = px_off, fy_top + py_off + 0.02, fz_top + pz_off
                r.shadow.scale = (0.72, 0.72, 1.0)
        r.toad.rotation_y = 0.0  # Face -Z toward the podium camera
        r.toad.play_anim("WinMinigame", loop=True, speed=1.0)

    def _sync_finish_order(self, order_slots: list[int] | None) -> None:
        if order_slots is not None:
            new_order: list[AscendRacer] = []
            for s in order_slots:
                rc = next((x for x in self.racers if x.slot == int(s)), None)
                if rc is not None and rc not in new_order:
                    rc.finished = True
                    rc.jumping = False
                    rc.knockback = False
                    new_order.append(rc)
            self.finish_order = new_order
        else:
            # Fallback: infer from finished flag + finish_time
            fin = [x for x in self.racers if x.finished]
            fin.sort(key=lambda x: (x.finish_time, x.slot))
            self.finish_order = fin
        for p_idx, rc in enumerate(self.finish_order):
            self._snap_to_podium(rc, p_idx)

    def _trigger_jump(self, r: AscendRacer, steps: int, *, from_net: bool = False) -> None:
        if r.finished or r.jumping or r.knockback or r.stun_timer > 0.0:
            return
        if self.phase != "PLAY" and not from_net:
            return
        r.prev_safe_step = r.step
        r.jump_from_step = r.step
        r.jump_to_step = min(NUM_STEPS, r.step + steps)
        r.jump_dur = JUMP_1_DUR if steps == 1 else JUMP_2_DUR
        r.jump_t = 0.0
        r.jumping = True
        r.toad.rotation_y = TOAD_FACE_YAW_OFFSET
        r.toad.play_anim("Jump", loop=False, speed=(1.45 if steps == 1 else 1.15), force_restart=True)
        self._play_sfx(get_char_sfx_pool(r.char_key, "jump", SFX_TOAD_JUMP_POOL), 0.65)
        if net_manager.mode == "host" and not from_net:
            net_manager.broadcast_or_send({
                "type": "sa_jump",
                "slot": r.slot,
                "steps": steps,
                "from_step": r.prev_safe_step,
            })

    def _update_racer_motion(self, r: AscendRacer, dt: float) -> None:
        lx = _lane_x(r.lane_idx, r.total_racers)
        r.toad.update_anim_loop(dt)

        if r.stun_timer > 0.0 and not r.knockback:
            r.stun_timer = max(0.0, r.stun_timer - dt)
            if r.stun_timer <= 0.0 and not r.finished:
                r.toad.play_anim("IdleRest", loop=True, speed=1.0)

        if r.jumping:
            r.jump_t = min(1.0, r.jump_t + dt / r.jump_dur)
            t = r.jump_t
            y0, z0 = _step_yz(r.jump_from_step)
            y1, z1 = _step_yz(r.jump_to_step)
            arc = math.sin(t * math.pi) * (0.62 if (r.jump_to_step - r.jump_from_step) == 1 else 1.05)
            r.toad.x = lx
            r.toad.y = lerp(y0, y1, t) + arc
            r.toad.z = lerp(z0, z1, t)
            if r.shadow is not None:
                gy = lerp(y0, y1, t)
                r.shadow.x, r.shadow.y, r.shadow.z = lx, gy + 0.03, r.toad.z
                s = max(0.32, 0.84 - arc * 0.35)
                r.shadow.scale = (s, s, 1.0)
            if r.jump_t >= 1.0:
                r.jumping = False
                r.step = r.jump_to_step
                r.toad.x, r.toad.y, r.toad.z = lx, y1, z1
                if r.step in self.spike_steps:
                    # Spike hit! Fly back down to previous step and stun for 0.25s
                    r.knockback = True
                    r.kb_t = 0.0
                    r.kb_from_step = r.step
                    r.kb_to_step = max(0, r.prev_safe_step)
                    r.stun_timer = STUN_DURATION
                    r.toad.play_anim("GetsAttacked", loop=False, speed=1.3, force_restart=True)
                    self._play_sfx(get_char_sfx_pool(r.char_key, "hit", SFX_TOAD_HIT_POOL), 0.88)
                elif r.step >= NUM_STEPS and not r.finished:
                    r.finished = True
                    r.finish_time = self.race_time
                    if r not in self.finish_order:
                        self.finish_order.append(r)
                    p_idx = self.finish_order.index(r)
                    self._snap_to_podium(r, p_idx)
                    self._play_sfx(get_char_sfx_pool(r.char_key, "win", SFX_TOAD_WIN_POOL), 0.88)
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "sa_state",
                            "phase": self.phase,
                            "countdown": self.countdown,
                            "race_time": self.race_time,
                            "racers": self._racers_payload(),
                            "finish_order": [x.slot for x in self.finish_order],
                        })
                else:
                    r.toad.play_anim("IdleRest", loop=True, speed=1.0)

        elif r.knockback:
            r.kb_t = min(1.0, r.kb_t + dt / KNOCKBACK_DUR)
            t = r.kb_t
            y0, z0 = _step_yz(r.kb_from_step)
            y1, z1 = _step_yz(r.kb_to_step)
            arc = math.sin(t * math.pi) * 0.95
            r.toad.x = lx
            r.toad.y = lerp(y0, y1, t) + arc
            r.toad.z = lerp(z0, z1, t)
            if r.shadow is not None:
                gy = lerp(y0, y1, t)
                r.shadow.x, r.shadow.y, r.shadow.z = lx, gy + 0.03, r.toad.z
                s = max(0.32, 0.84 - arc * 0.35)
                r.shadow.scale = (s, s, 1.0)
            if r.kb_t >= 1.0:
                r.knockback = False
                r.step = r.kb_to_step
                r.toad.x, r.toad.y, r.toad.z = lx, y1, z1
                # Keep remaining stun briefly after landing
                if r.stun_timer <= 0.0:
                    r.toad.play_anim("IdleRest", loop=True, speed=1.0)
        elif r.finished and r in self.finish_order:
            p_idx = self.finish_order.index(r)
            fy_top, fz_top = _step_yz(NUM_STEPS)
            if p_idx < len(PODIUM_SPOTS):
                px_off, py_off, pz_off = PODIUM_SPOTS[p_idx]
                r.toad.x, r.toad.y, r.toad.z = px_off, fy_top + py_off, fz_top + pz_off
                if r.shadow is not None:
                    r.shadow.x, r.shadow.y, r.shadow.z = px_off, fy_top + py_off + 0.02, fz_top + pz_off
                    r.shadow.scale = (0.72, 0.72, 1.0)
        else:
            ys, zs = _step_yz(r.step)
            r.toad.x, r.toad.y, r.toad.z = lx, ys, zs
            if r.shadow is not None:
                r.shadow.x, r.shadow.y, r.shadow.z = lx, ys + 0.03, zs
                r.shadow.scale = (0.84, 0.84, 1.0)

    def _update_cpu(self, r: AscendRacer, dt: float) -> None:
        if r.finished or r.jumping or r.knockback or r.stun_timer > 0.0:
            return
        r.ai_timer -= dt
        if r.ai_timer > 0.0:
            return
        nxt1 = r.step + 1
        nxt2 = r.step + 2
        if nxt1 in self.spike_steps:
            # Smartly jump 2 over spike (small mistake chance)
            jump = 1 if random.random() < 0.09 else 2
        elif nxt2 in self.spike_steps:
            jump = 2 if random.random() < 0.08 else 1
        else:
            jump = 2 if random.random() < 0.68 else 1
        self._trigger_jump(r, jump)
        r.ai_timer = random.uniform(0.14, 0.32)

    def _apply_intro_camera(self, t: float) -> None:
        """Scroll smoothly from top of steps (Podium.glb) down to the lined-up racers at step 0."""
        fy, fz = _step_yz(NUM_STEPS)
        # Screenshot 1: angled shot at top of the steps looking straight at the stone Podium
        top_pos = Vec3(3.4, fy + 2.35, fz - 4.2)
        top_look = Vec3(0.0, fy + 0.45, fz + 1.05)
        # Screenshot 2: starting line view showing all lined-up players at the bottom of the stairs
        start_pos = Vec3(0.0, 4.35, -6.8)
        start_look = Vec3(0.0, 1.45, 3.8)
        # Hold briefly on the Podium (0.0 -> 1.1s), then smoothly scroll down the staircase (1.1 -> INTRO_DUR)
        if t <= 1.1:
            u = 0.0
            drift = (t / 1.1) * 0.65
            aim_camera_level(Vec3(top_pos.x - drift, top_pos.y, top_pos.z), top_look)
        else:
            raw = min(1.0, max(0.0, (t - 1.1) / max(0.1, INTRO_DUR - 1.1)))
            u = raw * raw * (3.0 - 2.0 * raw)  # smoothstep
            cur_top_pos = Vec3(top_pos.x - 0.65, top_pos.y, top_pos.z)
            aim_camera_level(cur_top_pos + (start_pos - cur_top_pos) * u, top_look + (start_look - top_look) * u)

    def _sync_sky_backdrop(self) -> None:
        if self.sky_quad is None:
            return
        try:
            dist = 120.0
            aspect = max(0.5, float(getattr(window, "aspect_ratio", 16 / 9)))
            half_w = dist * math.tan(math.radians(float(camera.fov) * 0.5))
            half_h = half_w / aspect
            fwd = camera.forward.normalized()
            cp = camera.position
            self.sky_quad.position = cp + fwd * dist
            self.sky_quad.rotation = camera.rotation
            self.sky_quad.scale = (2.0 * half_w * 1.06, 2.0 * half_h * 1.06)
        except Exception:
            pass

    def _update_camera(self, lerp_amt: float) -> None:
        if not self.racers:
            return
        focus_r = next((r for r in self.racers if r.role == "Human"), None)
        if focus_r is None:
            focus_r = self.racers[0]
        # Side 3/4 follow angle matching reference screenshot (grassy left wall behind stairs, stone wall bottom-right)
        lx = float(focus_r.toad.x)
        ty, tz = _step_yz(focus_r.step)
        target_pos = Vec3(lx * 0.25 + 4.35, ty + 2.85, tz - 4.15)
        target_look = Vec3(lx * 0.15 - 0.85, ty + 1.05, tz + 2.65)
        aim_camera_level(camera.position + (target_pos - camera.position) * min(1.0, lerp_amt), target_look)

    def _build_ranked_places(self) -> list[tuple[AscendRacer, int]]:
        ordered = sorted(
            self.racers,
            key=lambda r: (0 if r.finished else 1, r.finish_time if r.finished else -r.step, r.slot),
        )
        ranked: list[tuple[AscendRacer, int]] = []
        for i, r in enumerate(ordered):
            if i == 0:
                ranked.append((r, 1))
            else:
                prev_r, prev_p = ranked[-1]
                tied = (
                    (r.finished and prev_r.finished and abs(r.finish_time - prev_r.finish_time) < 0.04)
                    or ((not r.finished) and (not prev_r.finished) and r.step == prev_r.step)
                )
                ranked.append((r, prev_p if tied else i + 1))
        return ranked

    def _enter_finish_phase(self) -> None:
        if self.phase in ("FINISH", "GAME_OVER"):
            return
        self.phase = "FINISH"
        self.finish_timer = FINISH_PAUSE_SECONDS
        if self.hud_hint:
            self.hud_hint.text = ""
        if self.phase_text:
            self.phase_text.text = ""
        def _stop_sa_music() -> None:
            if self.music is not None:
                try:
                    self.music.stop()
                except Exception:
                    pass
        self.start_preset.clear()
        self.finish_graphic = self.results_preset.start_finish(on_stop_music=_stop_sa_music)
        # Aim camera cleanly at the top podium celebrating the finishers
        fy_top, fz_top = _step_yz(NUM_STEPS)
        aim_camera_level(Vec3(0.0, fy_top + 2.45, fz_top - 5.1), Vec3(0.0, fy_top + 0.85, fz_top + 0.85))

    def _safe_set_alpha(self, ent: Entity | None, a: float) -> None:
        if ent is None:
            return
        try:
            ent.alpha = max(0.0, min(1.0, float(a)))
        except Exception:
            pass

    def _safe_set_pos(self, toad: AnimatedToad, pos: Vec3) -> None:
        try:
            toad.x, toad.y, toad.z = float(pos.x), float(pos.y), float(pos.z)
        except Exception:
            pass

    def _show_results(self) -> None:
        self.phase = "GAME_OVER"
        self._results_buttons_ready = False
        self._results_cursor_idx = 0
        if self.hud_hint:
            self.hud_hint.text = ""
        if self.phase_text:
            self.phase_text.text = ""
        if self.progress_text:
            self.progress_text.text = ""

        fg_to_exit = self.finish_graphic
        self.finish_graphic = None

        ranked = self._build_ranked_places()
        fy_top, fz_top = _step_yz(NUM_STEPS)
        cam_p = Vec3(0.0, fy_top + 2.55, fz_top - 5.2)
        cam_l = Vec3(0.0, fy_top + 0.85, fz_top + 0.85)
        aim_camera_level(cam_p, cam_l)

        if self.sky_quad is not None:
            self.sky_quad.visible = False
        # Keep ONLY finished podium racers visible behind the blue gradient backdrop
        for _r in self.racers:
            _on_podium = bool(_r.finished and _r in self.finish_order)
            _r.toad.root.visible = _on_podium
            if _r.shadow is not None:
                _r.shadow.visible = _on_podium

        is_party = bool(getattr(state, "scramble_duel_active", False) or getattr(state, "scramble_party_mg_active", False))
        entries = [
            ResultEntry(slot=r.slot, char_key=r.char_key, role=r.role, place=place, is_team_winner=(place == 1))
            for r, place in ranked
        ]
        self.results_preset.show(
            entries,
            finish_graphic=fg_to_exit,
            cam_pos=cam_p,
            is_team_mode=False,
            is_party_mode=is_party,
            backdrop_alpha=0.88,
            on_play_sfx=self._play_sfx,
        )
        self._duel_winner_slot = self.results_preset.duel_winner_slot

    def _return_to_party(self, w_slot: int) -> None:
        r_mode = "party_mg" if getattr(state, "scramble_party_mg_active", False) else "duel"
        setattr(state, "scramble_duel_winner_slot", int(w_slot))
        setattr(state, "scramble_return_mode", r_mode)
        setattr(state, "scramble_return_from_duel", True)
        state.scramble_duel_active = False
        state.scramble_duel_participants = []
        setattr(state, "scramble_party_mg_active", False)
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "sa_next",
                "winner_slot": int(w_slot),
                "return_mode": r_mode,
            })
        self.manager.change_scene("ScrambledGames")

    def _poll_network(self) -> bool:
        if net_manager.mode == "singleplayer":
            return False
        for m in net_manager.poll_messages():
            mt = m.get("type")
            if mt == "sa_ready" and net_manager.mode == "host":
                self._send_sa_init()
            elif mt == "sa_init" and net_manager.mode == "client":
                parts = [int(s) for s in m.get("participants", [1, 2, 3, 4])]
                spikes = [int(s) for s in m.get("spikes", [])]
                sc_raw = m.get("slot_chars", {}) or {}
                slot_chars = {int(k): str(v) for k, v in sc_raw.items()}
                self._build_racers(parts, slot_chars=slot_chars)
                self._spawn_spikes(spikes)
                if "phase" in m and str(m["phase"]) in ("COUNTDOWN", "PLAY"):
                    self.phase = str(m["phase"])
                    if self._fade_overlay is not None:
                        self._fade_overlay.visible = False
                        self._fade_overlay.alpha = 0.0
                    if self.phase == "PLAY":
                        self._start_music()
                self._client_init_done = True
            elif mt == "sa_input" and net_manager.mode == "host":
                slot = int(m.get("slot", 0))
                jump = 2 if int(m.get("jump", 1)) == 2 else 1
                r = next((x for x in self.racers if x.slot == slot), None)
                if r is not None and r.role == "Remote":
                    self._trigger_jump(r, jump)
            elif mt == "sa_jump" and net_manager.mode == "client":
                slot = int(m.get("slot", 0))
                jump = 2 if int(m.get("steps", 1)) == 2 else 1
                from_step = int(m.get("from_step", 0))
                r = next((x for x in self.racers if x.slot == slot), None)
                if r is not None and not r.finished:
                    r.jumping = False
                    r.knockback = False
                    r.stun_timer = 0.0
                    r.step = from_step
                    self._trigger_jump(r, jump, from_net=True)
            elif mt == "sa_state" and net_manager.mode == "client":
                new_ph = str(m.get("phase", self.phase))
                if new_ph in ("COUNTDOWN", "PLAY") and self._fade_overlay is not None:
                    self._fade_overlay.visible = False
                    self._fade_overlay.alpha = 0.0
                if new_ph == "PLAY" and self.phase != "PLAY":
                    self._start_music()
                    if self.phase_text:
                        self.phase_text.text = ""
                        self.phase_text.scale = 1.0
                    self.start_preset.play_start(hold_duration=0.72)
                elif new_ph == "COUNTDOWN" and self.phase != "COUNTDOWN":
                    if self.phase_text:
                        self.phase_text.text = ""
                        self.phase_text.scale = 1.0
                self.phase = new_ph
                if "intro_t" in m:
                    self.intro_t = float(m.get("intro_t", self.intro_t))
                self.countdown = float(m.get("countdown", self.countdown))
                self.race_time = float(m.get("race_time", self.race_time))
                for rs in m.get("racers", []):
                    r = next((x for x in self.racers if x.slot == int(rs["slot"])), None)
                    if r is None:
                        continue
                    new_step = int(rs["step"])
                    if new_step != r.step and not r.jumping and not r.knockback:
                        r.step = new_step
                    r.finished = bool(rs["finished"])
                    r.finish_time = float(rs["finish_time"])
                if "finish_order" in m:
                    self._sync_finish_order([int(s) for s in m["finish_order"]])
            elif mt == "sa_finish_banner" and net_manager.mode == "client":
                for rs in m.get("racers", []):
                    r = next((x for x in self.racers if x.slot == int(rs["slot"])), None)
                    if r is not None:
                        r.step = int(rs["step"])
                        r.finished = bool(rs["finished"])
                        r.finish_time = float(rs["finish_time"])
                self._sync_finish_order([int(s) for s in m["finish_order"]] if "finish_order" in m else None)
                self._enter_finish_phase()
                return True
            elif mt == "sa_finish" and net_manager.mode == "client":
                for rs in m.get("racers", []):
                    r = next((x for x in self.racers if x.slot == int(rs["slot"])), None)
                    if r is not None:
                        r.step = int(rs["step"])
                        r.finished = bool(rs["finished"])
                        r.finish_time = float(rs["finish_time"])
                self._sync_finish_order([int(s) for s in m["finish_order"]] if "finish_order" in m else None)
                self._show_results()
                return True
            elif mt == "sa_next" and net_manager.mode == "client":
                setattr(state, "scramble_duel_winner_slot", int(m.get("winner_slot", 0)))
                setattr(state, "scramble_return_mode", str(m.get("return_mode", "duel")))
                setattr(state, "scramble_return_from_duel", True)
                state.scramble_duel_active = False
                state.scramble_duel_participants = []
                setattr(state, "scramble_party_mg_active", False)
                self.manager.change_scene("ScrambledGames")
                return True
            elif mt == "phase" and net_manager.mode == "client":
                ph = str(m.get("phase", ""))
                if ph == "EXIT":
                    ResultsScreenPreset.handle_client_exit(self.manager, m)
                    return True
                elif ph == "EXIT_MG_SELECT":
                    ResultsScreenPreset.handle_client_exit_to_mg_select(self.manager, m)
                    return True
                elif ph == "REPLAY":
                    self.manager.change_scene("SwiftAscend")
                    return True
                elif ph == "EXIT_LOBBY":
                    state.skip_title_to_lobby = False
                    net_manager.reset()
                    self.manager.change_scene("TitletoGame")
                    return True
            elif mt == "exit_lobby" and net_manager.mode == "client":
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")
                return True
            elif mt == "mp_replay" and net_manager.mode == "client":
                self.manager.change_scene("SwiftAscend")
                return True
        return False

    def update(self, dt: float) -> None:
        super().update(dt)
        if self.manager.current is not self:
            return
        dt = min(dt, 0.05)
        inp = self.manager.input

        if self._poll_network():
            return

        self._sync_sky_backdrop()
        if self.racers and self.phase not in ("GAME_OVER",):
            self._leader_crowns.update(
                [
                    (
                        r.slot,
                        r.toad.root,
                        1.22,
                        (1 if r.finished else 0, -(float(r.finish_time) if r.finished else 0.0), int(r.step)),
                    )
                    for r in self.racers
                ],
                dt,
            )
        else:
            self._leader_crowns.hide_all()

        if self.phase == "INTRO":
            self.intro_t += dt
            self._apply_intro_camera(self.intro_t)
            if self.phase_text:
                self.phase_text.text = "SWIFT ASCEND"
            if self.intro_t >= INTRO_DUR:
                self.phase = "INTRO_FADE_OUT"
                self._fade_t = 0.0
                if self._fade_overlay is not None:
                    self._fade_overlay.visible = True
                    self._fade_overlay.alpha = 0.0
            return

        if self.phase == "INTRO_FADE_OUT":
            self._fade_t = min(1.0, self._fade_t + dt / 0.45)
            if self._fade_overlay is not None:
                self._fade_overlay.visible = True
                self._fade_overlay.alpha = self._fade_t
            if self._fade_t >= 1.0:
                # Snap camera directly behind this client's player while screen is fully black
                self._update_camera(1.0)
                self.phase = "INTRO_FADE_IN"
                self._fade_t = 0.0
            return

        if self.phase == "INTRO_FADE_IN":
            self._update_camera(1.0)
            self._fade_t = min(1.0, self._fade_t + dt / 0.45)
            if self._fade_overlay is not None:
                self._fade_overlay.visible = True
                self._fade_overlay.alpha = max(0.0, 1.0 - self._fade_t)
            if self._fade_t >= 1.0:
                if self._fade_overlay is not None:
                    self._fade_overlay.visible = False
                    self._fade_overlay.alpha = 0.0
                self.phase = "COUNTDOWN"
                self.countdown = COUNTDOWN_DUR
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({
                        "type": "sa_state",
                        "phase": self.phase,
                        "intro_t": self.intro_t,
                        "countdown": self.countdown,
                        "race_time": self.race_time,
                        "racers": [],
                    })
            return

        if self.phase == "COUNTDOWN":
            self._update_camera(dt * 5.0)
            if self.phase_text:
                self.phase_text.text = ""
                self.phase_text.scale = 1.0
            prev_sec = int(math.ceil(max(0.0, self.countdown)))
            if net_manager.mode != "client":
                self.countdown -= dt
                if self.countdown <= 0.0:
                    self.countdown = 0.0
                    self.phase = "PLAY"
                    self.race_time = 0.0
                    self._start_music()
                    self.start_preset.play_start(hold_duration=0.72)
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "sa_state",
                            "phase": self.phase,
                            "countdown": 0.0,
                            "race_time": 0.0,
                            "racers": [],
                        })
                else:
                    cur_sec = int(math.ceil(self.countdown))
                    frac = self.countdown - math.floor(max(0.0, self.countdown))
                    self.start_preset.show_countdown(cur_sec, frac)
                    if net_manager.mode == "host" and cur_sec != prev_sec:
                        net_manager.broadcast_or_send({
                            "type": "sa_state",
                            "phase": self.phase,
                            "countdown": self.countdown,
                            "race_time": 0.0,
                            "racers": [],
                        })
            else:
                # Advance locally between host integer-second sync packets so client never hangs on 3
                self.countdown = max(0.0, self.countdown - dt)
                if self.countdown > 0.0:
                    frac = self.countdown - math.floor(max(0.0, self.countdown))
                    self.start_preset.show_countdown(max(1, int(math.ceil(self.countdown))), frac)
                else:
                    self.start_preset.hide_countdown()
            return

        if self.phase == "PLAY":
            self.race_time += dt
            if self.race_time > 0.7 and self.phase_text:
                self.phase_text.text = "RACE TO THE TOP!"
                self.phase_text.scale = 1.0

            # Local human input: A = 1 step, B = 2 steps
            local_r = next((r for r in self.racers if r.role == "Human"), None)
            if local_r is not None and not local_r.finished:
                want_jump = 0
                if inp.button_just_pressed(1, "B"):
                    want_jump = 2
                elif inp.button_just_pressed(1, "A"):
                    want_jump = 1
                if want_jump > 0:
                    if net_manager.mode == "client":
                        net_manager.broadcast_or_send({
                            "type": "sa_input",
                            "slot": local_r.slot,
                            "jump": want_jump,
                        })
                    else:
                        self._trigger_jump(local_r, want_jump)

            for r in self.racers:
                if net_manager.mode != "client" and r.role == "CPU":
                    self._update_cpu(r, dt)
                self._update_racer_motion(r, dt)

            if self.progress_text and self.racers:
                parts = [f"P{r.slot}: {r.step}/{NUM_STEPS}" for r in self.racers]
                self.progress_text.text = "   ".join(parts)

            self._update_camera(dt * 6.5)

            if net_manager.mode != "client":
                needed_finishers = 1 if len(self.racers) <= 2 else min(3, len(self.racers))
                if len(self.finish_order) >= needed_finishers:
                    self._enter_finish_phase()
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "sa_finish_banner",
                            "racers": self._racers_payload(),
                            "finish_order": [x.slot for x in self.finish_order],
                        })
                    return

                if net_manager.mode == "host":
                    self._net_send_acc += dt
                    if self._net_send_acc >= 0.08:
                        self._net_send_acc = 0.0
                        net_manager.broadcast_or_send({
                            "type": "sa_state",
                            "phase": self.phase,
                            "countdown": self.countdown,
                            "race_time": self.race_time,
                            "racers": self._racers_payload(),
                            "finish_order": [x.slot for x in self.finish_order],
                        })

        elif self.phase == "FINISH":
            for r in self.racers:
                r.toad.update_anim_loop(dt)
            self.finish_timer -= dt
            if self.finish_timer <= 0.0 and net_manager.mode != "client":
                self._show_results()
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({
                        "type": "sa_finish",
                        "racers": self._racers_payload(),
                        "finish_order": [x.slot for x in self.finish_order],
                    })
            return

        elif self.phase == "GAME_OVER":
            for _r in self.racers:
                if _r.toad.root.visible:
                    _r.toad.update_anim_loop(dt)
            clicked = self.results_preset.update(dt, inp)
            if clicked == "NEXT" and net_manager.mode != "client":
                w_slot = int(self.results_preset.duel_winner_slot)
                self.results_preset.run_with_fade_out(lambda ws=w_slot: self._return_to_party(ws))
            elif clicked == "REPLAY" and net_manager.mode != "client":
                def _do_replay() -> None:
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "phase", "phase": "REPLAY"})
                        import time as _t; _t.sleep(0.05)
                    self.manager.change_scene("SwiftAscend")
                self.results_preset.run_with_fade_out(_do_replay)
            elif clicked == "RETURN_MG" and net_manager.mode != "client":
                self.results_preset.run_with_fade_out(lambda: ResultsScreenPreset.exit_to_minigame_select(self.manager))
            elif clicked == "EXIT" and net_manager.mode != "client":
                self.results_preset.run_with_fade_out(lambda: ResultsScreenPreset.exit_to_mode_select(self.manager))
            elif clicked == "EXIT_LOBBY":
                def _do_exit_lobby() -> None:
                    state.scramble_duel_active = False
                    state.scramble_duel_participants = []
                    setattr(state, "scramble_party_mg_active", False)
                    state.skip_title_to_lobby = True
                    self.manager.change_scene("TitletoGame")
                self.results_preset.run_with_fade_out(_do_exit_lobby)
