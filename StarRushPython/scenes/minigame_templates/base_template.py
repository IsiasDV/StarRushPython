"""Reusable base template for synced multiplayer minigames in Star Rush Python.

Subclasses should prefer inheriting from one of the three specialized templates:
  - ``EliminationTemplate`` (last-standing / round elimination with punch & knockback)
  - ``RaceTemplate``        (checkpoint/lap races, no punching, custom race actions)
  - ``CollectionTemplate``  (score-based pickup/hold games with optional jump & carry)

All templates share:
  - Input handling (keyboard + controller via ``self.manager.input``)
  - Host-authoritative phase flow: ``READY`` -> ``MUSIC`` -> ``PLAY`` -> ``FINISH`` -> ``GAME_OVER``
  - Persistent multiplayer lobby handling (``REPLAY``, ``EXIT`` -> Character Select for mode, ``EXIT_LOBBY`` -> Title)
  - Host-synced random music track (``music_idx``) & Toad SFX pools (``mp_sfx`` / ``mp_sfx_req``)
  - Smooth 60 FPS interpolation of remote human & CPU racers
  - 5-step results screen with generation guard (prevents duplicate models/text)
  - Host-only controls on clients (clients only see ``Exit Lobby`` + ``Waiting for Host...``)
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass
from typing import Any

from ursina import Entity, Text, Vec3, camera, color, destroy, lerp, mouse, window
from ursina.shaders import unlit_shader

import state
from data.assets import (
    FONT_PARTY_CONFETTI,
    MINIGAME_MUSIC_TRACKS,
    MODEL_CHARACTERS,
    SFX_GAME_END,
    SFX_TOAD_FALL_POOL,
    SFX_TOAD_HIT_POOL,
    SFX_TOAD_JUMP_POOL,
    SFX_TOAD_LOSE_POOL,
    SFX_TOAD_WIN_POOL,
    TEX_EXIT_BUTTON,
    TEX_FADE_BLACK,
    TEX_FINISH_TEXT,
    TEX_MP_EXIT_LOBBY_BTN,
    TEX_REPLAY_BUTTON,
)
from model_utils import (
    AnimatedToad,
    TOAD_EYE_HAPPY,
    TOAD_EYE_OPEN,
    TOAD_EYE_SAD_CLOSED,
    TOAD_EYE_SAD_OPEN,
    TOAD_FACE_YAW_OFFSET,
    TOAD_MOUTH_FROWN,
    TOAD_MOUTH_OPEN,
    TOAD_MOUTH_SMILE,
    aim_camera_level,
    color_rgb,
    lerp_angle,
    separate_circle_actors,
)
from network import mp_log, net_manager
from results_screen import ResultsScreenPreset, ResultEntry
from start_sequence import StartSequencePreset
from scenes.base import BaseScene
from settings import settings

DEFAULT_MOVE_SPEED = 5.4
DEFAULT_JUMP_VEL = 8.4
DEFAULT_GRAVITY = 21.0
DEFAULT_CAM_POS = Vec3(0.0, 5.2, -10.5)
DEFAULT_CAM_LOOK = Vec3(0.0, 0.8, 0.0)
FINISH_PAUSE_SECONDS = 2.0


@dataclass
class TemplateRacer:
    """Shared racer state used by all three minigame templates."""

    slot: int
    role: str  # "Human", "CPU", or "Net"
    char_key: str
    toad: AnimatedToad
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    vz: float = 0.0
    grounded: bool = True
    alive: bool = True
    score: int = 0
    eliminated_round: int = 0
    eliminated_reason: str = ""
    # Combat (used by EliminationTemplate or CollectionTemplate when allow_punch=True)
    punch_timer: float = 0.0
    punch_cooldown: float = 0.0
    stun_timer: float = 0.0
    # Race (used by RaceTemplate)
    lap: int = 0
    checkpoint: int = 0
    progress: float = 0.0
    finished: bool = False
    finish_time: float = 0.0
    # Collection (used by CollectionTemplate)
    held_item_id: int | None = None
    # Smooth network interpolation target
    net_has_target: bool = False
    net_tx: float = 0.0
    net_ty: float = 0.0
    net_tz: float = 0.0
    net_try: float = 0.0
    net_anim: str = "IdleRest"
    # AI helper timers
    ai_timer: float = 0.0
    ai_target: Vec3 | None = None


class BaseMinigameTemplate(BaseScene):
    """Shared synced lifecycle for Star Rush minigames.

    Override in subclasses:
      - ``build_arena()``: spawn arena geometry, lighting, sky, hazards
      - ``get_spawn_points()``: return 4 ``Vec3`` starting positions
      - ``on_match_reset(reset_match)``: reset custom minigame state
      - ``on_play_update(dt)``: host/singleplayer game rules during ``MUSIC``/``PLAY``
      - ``on_cpu_update(racer, dt)``: optional AI steering/actions
      - ``check_win_condition()``: return True on host when match should end
      - ``rank_racers()``: return ``list[tuple[TemplateRacer, int]]`` sorted 1st..4th
      - ``serialize_extra_state()`` / ``apply_extra_state(data)``: custom ``world_state`` fields
      - ``on_custom_network_msg(msg)``: handle template- or game-specific messages
    """

    # Subclass capability flags
    ALLOW_JUMP: bool = True
    ALLOW_PUNCH: bool = False
    ALLOW_HOLD: bool = False
    CAM_POS: Vec3 = DEFAULT_CAM_POS
    CAM_LOOK: Vec3 = DEFAULT_CAM_LOOK
    READY_DURATION: float = 1.25
    MINIGAME_TITLE: str = "Minigame"

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self.phase: str = "READY"
        self.phase_timer: float = self.READY_DURATION
        self.round_num: int = 1
        self.match_elapsed: float = 0.0
        self.racers: list[TemplateRacer] = []
        self.elim_order: list[TemplateRacer] = []
        self._net_send_acc: float = 0.0
        self._start_banner_timer: float = 0.0

        # Audio pools & music
        self.jump_sfx = list(SFX_TOAD_JUMP_POOL)
        self.fall_sfx_pool = list(SFX_TOAD_FALL_POOL)
        self.lose_sfx_pool = list(SFX_TOAD_LOSE_POOL)
        self.hit_sfx_pool = list(SFX_TOAD_HIT_POOL)
        self.win_sfx_pool = list(SFX_TOAD_WIN_POOL)
        self.music_tracks = list(MINIGAME_MUSIC_TRACKS)
        self._music_idx: int = 0
        self.music: Any | None = None
        self.finish_sfx: Any | None = None
        self._sfx_pools: dict[str, list[Any]] = {
            "jump": self.jump_sfx,
            "fall": self.fall_sfx_pool,
            "lose": self.lose_sfx_pool,
            "hit": self.hit_sfx_pool,
            "win": self.win_sfx_pool,
        }

        # Shared HUD & results screen state
        self.banner_text: Text | None = None
        self.hud_text: Text | None = None
        self.round_text: Text | None = None
        self.finish_graphic: Entity | None = None
        self.results_entities: list[Any] = []
        self.results_models: list[AnimatedToad] = []
        self.results_backdrop: Entity | None = None
        self.replay_btn: Entity | None = None
        self.exit_btn: Entity | None = None
        self.exit_lobby_btn: Entity | None = None
        self._replay_base_scale = (0.28, 0.16)
        self._exit_base_scale = (0.28, 0.16)
        self._exit_lobby_base_scale = (0.31, 0.095)
        self._results_active: bool = False
        self._results_buttons_ready: bool = False
        self.results_preset = ResultsScreenPreset(self.tweens)
        self.start_preset = StartSequencePreset(self.tweens)
        self._results_cursor_idx: int = 0
        self._results_gen: int = 0

    # --- Hooks for subclasses ---
    def build_arena(self) -> None:
        """Spawn arena geometry, sky color, lights, and props."""

    def get_spawn_points(self) -> list[Vec3]:
        return [Vec3(-2.4, 0.0, 0.0), Vec3(-0.8, 0.0, 0.0), Vec3(0.8, 0.0, 0.0), Vec3(2.4, 0.0, 0.0)]

    def on_match_reset(self, reset_match: bool) -> None:
        """Reset custom minigame state on start/replay/new round."""

    def on_play_update(self, dt: float) -> None:
        """Per-frame game logic while ``phase == 'PLAY'`` (host/singleplayer authoritative)."""

    def on_cpu_update(self, r: TemplateRacer, dt: float) -> None:
        """Optional AI control hook for CPU racers."""

    def check_win_condition(self) -> bool:
        """Return True on host when the match should enter ``FINISH``."""
        return False

    def rank_racers(self) -> list[tuple[TemplateRacer, int]]:
        """Default ranking: alive first, then highest score, then slot order."""
        ordered = sorted(self.racers, key=lambda r: (0 if r.alive else 1, -r.score, r.slot))
        return [(r, idx + 1) for idx, r in enumerate(ordered[:4])]

    def serialize_extra_state(self) -> dict[str, Any]:
        return {}

    def apply_extra_state(self, data: dict[str, Any]) -> None:
        pass

    def on_custom_network_msg(self, msg: dict[str, Any]) -> None:
        pass

    def get_ground_y(self, x: float, z: float) -> float:
        return 0.0

    # --- Scene lifecycle ---
    def on_enter(self) -> None:
        self._clear_results_screen()
        self.round_num = 1
        self.match_elapsed = 0.0
        self.elim_order.clear()
        self.racers.clear()
        try:
            self.finish_sfx = Audio_safe(SFX_GAME_END, autoplay=False, volume=settings.sfx_volume)
        except Exception:
            self.finish_sfx = None

        aim_camera_level(self.CAM_POS, self.CAM_LOOK)
        self.build_arena()
        self._spawn_racers()
        self.results_preset.start_fade_in(0.55)

        self.round_text = self.track(Text(
            text=f"Round {self.round_num}",
            origin=(-0.5, 0.5),
            position=(-0.84, 0.44),
            scale=1.1,
            color=color.rgba(*color_rgb(255, 232, 120)),
            font=FONT_PARTY_CONFETTI,
        ))
        self.hud_text = self.track(Text(
            text="",
            origin=(0.5, 0.5),
            position=(0.84, 0.44),
            scale=0.88,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        self.banner_text = self.track(Text(
            text="Ready...",
            origin=(0, 0),
            position=(0, 0.14),
            scale=1.8,
            color=color.rgba(*color_rgb(255, 240, 120)),
            font=FONT_PARTY_CONFETTI,
        ))

        self._update_hud()
        self._start_new_round(reset_match=True)

    def on_exit(self) -> None:
        self._clear_results_screen()
        self._stop_music()
        for r in self.racers:
            try:
                r.toad.destroy()
            except Exception:
                pass
        self.racers.clear()
        if self.finish_graphic is not None:
            try:
                destroy(self.finish_graphic)
            except Exception:
                pass
            self.finish_graphic = None
        self.start_preset.dispose()
        super().on_exit()

    def _spawn_racers(self) -> None:
        spawns = self.get_spawn_points()
        cp = state.StoredValues.CharacterPlayers
        slots = [cp.CharacterP1, cp.CharacterP2, cp.CharacterP3, cp.CharacterP4]
        for i in range(4):
            slot_num = i + 1
            char_key = slots[i] if i < len(slots) else ["ToadR", "ToadB", "ToadG", "ToadY"][i]
            if net_manager.mode in ("host", "client"):
                if slot_num == net_manager.local_slot:
                    role = "Human"
                elif net_manager.slots.get(slot_num, {}).get("type") == "Human":
                    role = "Net"
                else:
                    role = "CPU"
            else:
                role = "Human" if i == 0 else "CPU"
            sp = spawns[i % len(spawns)]
            toad = AnimatedToad(
                MODEL_CHARACTERS.get(char_key, MODEL_CHARACTERS["BaseToad"]),
                position=(sp.x, sp.y, sp.z),
                target_height=0.92,
            )
            toad.rotation_y = TOAD_FACE_YAW_OFFSET
            toad.play_anim("IdleRest", loop=True, speed=1.0)
            r = TemplateRacer(
                slot=slot_num, role=role, char_key=char_key, toad=toad,
                x=float(sp.x), y=float(sp.y), z=float(sp.z),
            )
            self.racers.append(r)

    def _update_hud(self) -> None:
        if self.hud_text is None:
            return
        parts = []
        for r in self.racers:
            tag = "YOU" if r.role == "Human" else ("NET" if r.role == "Net" else "CPU")
            parts.append(f"P{r.slot} {tag}: {r.score}" if self.ALLOW_HOLD else f"P{r.slot} {tag}: {'OK' if r.alive else 'OUT'}")
        self.hud_text.text = "   ".join(parts)

    # --- Audio & Music (host-authoritative) ---
    def _pick_random_music(self, track_idx: int | None = None) -> None:
        self._stop_music()
        if self.music is not None:
            try:
                destroy(self.music)
            except Exception:
                pass
            self.music = None
        if not self.music_tracks:
            return
        try:
            from ursina import Audio
            if track_idx is None:
                self._music_idx = random.randrange(len(self.music_tracks))
            else:
                self._music_idx = int(track_idx) % len(self.music_tracks)
            self.music = Audio(self.music_tracks[self._music_idx], loop=True, autoplay=False, volume=settings.music_volume)
        except Exception:
            self.music = None

    def _stop_music(self) -> None:
        if self.music is not None:
            try:
                self.music.stop()
            except Exception:
                pass

    def _play_sfx_by_idx(self, pool_name: str, idx: int, vol_scale: float = 1.0) -> None:
        pool = self._sfx_pools.get(pool_name)
        if not pool:
            return
        try:
            from ursina import Audio
            choice = pool[int(idx) % len(pool)]
            vol = max(0.0, min(1.0, settings.sfx_volume * vol_scale))
            Audio(choice, autoplay=True, volume=vol)
        except Exception:
            pass

    def _play_random_sfx(self, pool_name: str, vol_scale: float = 1.0) -> None:
        pool = self._sfx_pools.get(pool_name)
        if not pool:
            return
        if net_manager.mode == "client":
            if self.phase not in ("FINISH", "GAME_OVER") and pool_name == "jump":
                net_manager.broadcast_or_send({"type": "mp_sfx_req", "pool": pool_name, "vol": round(float(vol_scale), 2)})
            return
        idx = random.randrange(len(pool))
        self._play_sfx_by_idx(pool_name, idx, vol_scale)
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({"type": "mp_sfx", "pool": pool_name, "idx": idx, "vol": round(float(vol_scale), 2)})

    # --- Round / Match flow ---
    def _start_new_round(self, reset_match: bool = False) -> None:
        self._clear_results_screen()
        if reset_match:
            self.round_num = 1
            self.match_elapsed = 0.0
            self.elim_order.clear()
            for r in self.racers:
                r.alive = True
                r.score = 0
                r.eliminated_round = 0
                r.eliminated_reason = ""
                r.lap = 0
                r.checkpoint = 0
                r.progress = 0.0
                r.finished = False
                r.finish_time = 0.0
                r.held_item_id = None
                r.toad.root.visible = True

        spawns = self.get_spawn_points()
        for i, r in enumerate(self.racers):
            if r.alive:
                sp = spawns[i % len(spawns)]
                r.x, r.y, r.z = float(sp.x), float(sp.y), float(sp.z)
                r.vx = r.vy = r.vz = 0.0
                r.grounded = True
                r.punch_timer = 0.0
                r.punch_cooldown = 0.0
                r.stun_timer = 0.0
                r.toad.x, r.toad.y, r.toad.z = r.x, r.y, r.z
                r.toad.rotation_y = TOAD_FACE_YAW_OFFSET
                r.toad.play_anim("IdleRest", loop=True, speed=1.0)
            r.toad.root.visible = r.alive

        self.on_match_reset(reset_match)
        self.phase = "READY"
        self.phase_timer = self.READY_DURATION
        self._start_banner_timer = 0.0
        if self.round_text:
            self.round_text.text = f"Round {self.round_num}"
        if self.banner_text:
            self.banner_text.visible = True
            self.banner_text.text = "Ready..."
            self.banner_text.color = color.rgba(*color_rgb(255, 240, 120))
        aim_camera_level(self.CAM_POS, self.CAM_LOOK)
        if net_manager.mode != "client":
            self._pick_random_music()
        self._update_hud()

    def _begin_play_phase(self) -> None:
        self.phase = "PLAY"
        if self.music is not None:
            try:
                self.music.volume = settings.music_volume
                self.music.play()
            except Exception:
                pass
        if self.banner_text:
            self.banner_text.text = ""
            self.banner_text.visible = False
        self._start_banner_timer = 0.0
        self.start_preset.play_start(hold_duration=0.72)
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({"type": "phase", "phase": "PLAY", "music_idx": self._music_idx})

    def _trigger_finish(self, from_host: bool = False) -> None:
        if self.phase in ("FINISH", "GAME_OVER"):
            return
        if net_manager.mode == "client" and not from_host:
            return
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "phase",
                "phase": "FINISH",
                "elim_order": [r.slot for r in self.elim_order],
                "elim_rounds": {str(r.slot): int(r.eliminated_round) for r in self.racers},
                "alive": {str(r.slot): bool(r.alive) for r in self.racers},
                "scores": {str(r.slot): int(r.score) for r in self.racers},
            })
        self.phase = "FINISH"
        self.phase_timer = FINISH_PAUSE_SECONDS
        if self.banner_text:
            self.banner_text.visible = False
        self.start_preset.clear()
        self.finish_graphic = self.results_preset.start_finish(
            on_stop_music=self._stop_music,
            finish_sfx=self.finish_sfx,
        )

    # --- Controls & physics ---
    def _update_human_base(self, r: TemplateRacer, dt: float) -> None:
        if not r.alive or r.stun_timer > 0.0:
            return
        inp = self.manager.input
        mx = (1.0 if inp.is_held(1, "Right") else 0.0) - (1.0 if inp.is_held(1, "Left") else 0.0)
        mz = (1.0 if inp.is_held(1, "Up") else 0.0) - (1.0 if inp.is_held(1, "Down") else 0.0)
        mag = math.hypot(mx, mz)
        if mag > 0.01:
            nx, nz = mx / mag, mz / mag
            r.vx = nx * DEFAULT_MOVE_SPEED
            r.vz = nz * DEFAULT_MOVE_SPEED
            r.toad.rotation_y = math.degrees(math.atan2(nx, nz)) + TOAD_FACE_YAW_OFFSET
            if r.grounded and r.punch_timer <= 0.0:
                r.toad.play_anim("Walking", loop=True, speed=1.3)
        else:
            r.vx = lerp(r.vx, 0.0, min(1.0, dt * 12.0))
            r.vz = lerp(r.vz, 0.0, min(1.0, dt * 12.0))
            if r.grounded and r.punch_timer <= 0.0:
                r.toad.play_anim("IdleRest", loop=True, speed=1.0)

        if self.ALLOW_JUMP and r.grounded and inp.button_just_released(1, "A"):
            r.vy = DEFAULT_JUMP_VEL
            r.grounded = False
            r.toad.play_anim("Jump", loop=False, speed=1.2)
            self._play_random_sfx("jump", 1.0)

    def _apply_physics_base(self, r: TemplateRacer, dt: float) -> None:
        r.x += r.vx * dt
        r.z += r.vz * dt
        r.vy -= DEFAULT_GRAVITY * dt
        r.y += r.vy * dt
        gy = self.get_ground_y(r.x, r.z)
        if r.y <= gy:
            r.y = gy
            r.vy = 0.0
            r.grounded = True
        r.toad.x, r.toad.y, r.toad.z = r.x, r.y, r.z

    # --- Multiplayer sync ---
    def _apply_net_racer(self, r: TemplateRacer, rd: dict[str, Any]) -> None:
        r.net_has_target = True
        r.net_tx = float(rd.get("x", r.x))
        r.net_ty = float(rd.get("y", r.y))
        r.net_tz = float(rd.get("z", r.z))
        r.net_try = float(rd.get("ry", r.toad.rotation_y))
        if "alive" in rd:
            r.alive = bool(rd["alive"])
            r.toad.root.visible = r.alive
        if "score" in rd:
            r.score = int(rd["score"])
        anim = str(rd.get("anim", ""))
        if anim and anim != r.net_anim:
            r.net_anim = anim
            if r.toad.has_anim(anim):
                r.toad.play_anim(anim, loop=anim in ("IdleRest", "Walking"), speed=1.2)

    def _smooth_net_racers(self, dt: float) -> None:
        a_pos = min(1.0, dt * 16.0)
        a_rot = min(1.0, dt * 14.0)
        for r in self.racers:
            if r.role == "Human" or not r.net_has_target:
                continue
            r.x = lerp(r.x, r.net_tx, a_pos)
            r.y = lerp(r.y, r.net_ty, a_pos)
            r.z = lerp(r.z, r.net_tz, a_pos)
            r.toad.x, r.toad.y, r.toad.z = r.x, r.y, r.z
            r.toad.rotation_y = lerp_angle(r.toad.rotation_y, r.net_try, a_rot)

    def _sync_network(self, dt: float) -> None:
        if net_manager.mode == "singleplayer":
            return
        for msg in net_manager.poll_messages():
            mtype = msg.get("type")
            if mtype == "mp_sfx":
                self._play_sfx_by_idx(str(msg.get("pool", "")), int(msg.get("idx", 0)), float(msg.get("vol", 1.0)))
            elif mtype == "mp_sfx_req" and net_manager.mode == "host":
                pname = str(msg.get("pool", ""))
                pool = self._sfx_pools.get(pname)
                if pool:
                    pvol = float(msg.get("vol", 1.0))
                    pidx = random.randrange(len(pool))
                    self._play_sfx_by_idx(pname, pidx, pvol)
                    net_manager.broadcast_or_send({"type": "mp_sfx", "pool": pname, "idx": pidx, "vol": round(pvol, 2)})
            elif mtype == "player_state":
                slot = int(msg.get("slot", 0))
                for r in self.racers:
                    if r.slot == slot and r.role != "Human":
                        self._apply_net_racer(r, msg)
            elif mtype == "world_state" and net_manager.mode == "client":
                for rd in msg.get("racers", []):
                    slot = int(rd.get("slot", 0))
                    for r in self.racers:
                        if r.slot == slot:
                            if r.role != "Human":
                                self._apply_net_racer(r, rd)
                            else:
                                if "alive" in rd:
                                    r.alive = bool(rd["alive"])
                                    r.toad.root.visible = r.alive
                                if "score" in rd:
                                    r.score = int(rd["score"])
                if "round" in msg:
                    self.round_num = int(msg["round"])
                    if self.round_text:
                        self.round_text.text = f"Round {self.round_num}"
                self.apply_extra_state(msg.get("extra", {}))
                self._update_hud()
            elif mtype == "phase" and net_manager.mode == "client":
                ph = msg.get("phase")
                mp_log("CLIENT", f"{self.__class__.__name__} RECV phase={ph}")
                if ph == "PLAY":
                    if "music_idx" in msg:
                        self._pick_random_music(int(msg["music_idx"]))
                    self._begin_play_phase()
                elif ph == "READY":
                    self.round_num = int(msg.get("round", self.round_num + 1))
                    self._start_new_round(reset_match=False)
                elif ph == "REPLAY":
                    self._start_new_round(reset_match=True)
                elif ph in ("FINISH", "GAME_OVER"):
                    self._apply_authoritative_end_state(msg)
                    if ph == "FINISH":
                        self._trigger_finish(from_host=True)
                    else:
                        self.phase = "GAME_OVER"
                        self._show_results_screen()
                elif ph == "EXIT":
                    ResultsScreenPreset.handle_client_exit(self.manager, msg)
                    return
                elif ph == "EXIT_MG_SELECT":
                    ResultsScreenPreset.handle_client_exit_to_mg_select(self.manager, msg)
                    return
                elif ph == "EXIT_LOBBY":
                    state.skip_title_to_lobby = False
                    net_manager.reset()
                    self.manager.change_scene("TitletoGame")
                    return
            else:
                self.on_custom_network_msg(msg)

        self._net_send_acc += dt
        if self._net_send_acc >= 0.05:
            self._net_send_acc = 0.0
            local = next((r for r in self.racers if r.role == "Human"), None)
            if local is not None:
                net_manager.broadcast_or_send({
                    "type": "player_state",
                    "slot": local.slot,
                    "x": round(local.x, 3),
                    "y": round(local.y, 3),
                    "z": round(local.z, 3),
                    "ry": round(local.toad.rotation_y, 1),
                    "anim": local.toad.current_anim,
                })
            if net_manager.mode == "host":
                net_manager.broadcast_or_send({
                    "type": "world_state",
                    "round": self.round_num,
                    "phase": self.phase,
                    "racers": [{
                        "slot": r.slot,
                        "x": round(r.x, 3),
                        "y": round(r.y, 3),
                        "z": round(r.z, 3),
                        "ry": round(r.toad.rotation_y, 1),
                        "alive": r.alive,
                        "score": r.score,
                        "anim": r.toad.current_anim,
                    } for r in self.racers],
                    "extra": self.serialize_extra_state(),
                })
        self._smooth_net_racers(dt)

    def _apply_authoritative_end_state(self, msg: dict[str, Any]) -> None:
        er = msg.get("elim_rounds", {})
        sc = msg.get("scores", {})
        am = msg.get("alive", {})
        slot_map = {r.slot: r for r in self.racers}
        eo = [int(x) for x in msg.get("elim_order", [])]
        self.elim_order = [slot_map[s] for s in eo if s in slot_map]
        for r in self.racers:
            if str(r.slot) in er:
                r.eliminated_round = int(er[str(r.slot)])
            if str(r.slot) in sc:
                r.score = int(sc[str(r.slot)])
            r.alive = bool(am[str(r.slot)]) if str(r.slot) in am else (r not in self.elim_order)
            r.toad.root.visible = r.alive
        self._update_hud()

    # --- Results screen (generation-guarded, host-only controls on clients) ---
    def _clear_results_screen(self) -> None:
        self.results_preset.clear()
        self.start_preset.clear()
        self._results_gen += 1
        self._results_active = False
        self._results_buttons_ready = False
        self._results_cursor_idx = 0
        for m in self.results_models:
            try:
                m.destroy()
            except Exception:
                pass
        self.results_models.clear()
        for e in self.results_entities:
            try:
                destroy(e)
            except Exception:
                pass
        self.results_entities.clear()
        self.results_backdrop = None
        self.replay_btn = None
        self.exit_btn = None
        self.exit_lobby_btn = None

    def _show_results_screen(self) -> None:
        fg_to_exit = self.finish_graphic
        self.finish_graphic = None
        self.results_preset.finish_graphic = None
        self._clear_results_screen()
        self._results_active = True
        for r in self.racers:
            r.toad.root.visible = bool(r.alive)
        if self.banner_text:
            self.banner_text.visible = False

        ranked = self.rank_racers()
        is_party_mode = bool(
            getattr(state, "scramble_duel_active", False)
            or getattr(state, "scramble_party_mg_active", False)
        )
        entries = [
            ResultEntry(slot=r.slot, char_key=r.char_key, role=r.role, place=place, is_team_winner=(place == 1))
            for r, place in ranked
        ]
        self.results_preset.show(
            entries,
            finish_graphic=fg_to_exit,
            is_team_mode=False,
            is_party_mode=is_party_mode,
            backdrop_alpha=0.88,
        )

    def update(self, dt: float) -> None:
        super().update(dt)
        if self.manager.current is not self:
            return
        dt = min(dt, 0.05)
        inp = self.manager.input

        # Escape / Start / Back is now handled by the global PauseMenuPreset (no instant exit).

        if self.phase == "FINISH":
            self._sync_network(dt)
            if self.phase != "FINISH" or net_manager.mode == "client":
                return
            self.phase_timer -= dt
            if self.phase_timer <= 0:
                net_manager.broadcast_or_send({
                    "type": "phase", "phase": "GAME_OVER",
                    "elim_order": [r.slot for r in self.elim_order],
                    "elim_rounds": {str(r.slot): int(r.eliminated_round) for r in self.racers},
                    "alive": {str(r.slot): bool(r.alive) for r in self.racers},
                    "scores": {str(r.slot): int(r.score) for r in self.racers},
                })
                self.phase = "GAME_OVER"
                self._show_results_screen()
            return

        if self.phase == "GAME_OVER":
            clicked_action = self.results_preset.update(dt, inp)
            if clicked_action == "NEXT" and net_manager.mode != "client":
                def _do_next() -> None:
                    w_slot = int(self.results_preset.duel_winner_slot)
                    r_mode = "party_mg" if getattr(state, "scramble_party_mg_active", False) else "duel"
                    setattr(state, "scramble_duel_winner_slot", w_slot)
                    setattr(state, "scramble_return_mode", r_mode)
                    setattr(state, "scramble_return_from_duel", True)
                    state.scramble_duel_active = False
                    state.scramble_duel_participants = []
                    setattr(state, "scramble_party_mg_active", False)
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "phase",
                            "phase": "DUEL_NEXT",
                            "winner_slot": w_slot,
                            "return_mode": r_mode,
                        })
                        time.sleep(0.05)
                    self.manager.change_scene("ScrambledGames")
                self.results_preset.run_with_fade_out(_do_next)
                return
            if clicked_action == "REPLAY" and net_manager.mode != "client":
                def _do_replay() -> None:
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "phase", "phase": "REPLAY"})
                    self._start_new_round(reset_match=True)
                    self.results_preset.start_fade_in(0.45)
                self.results_preset.run_with_fade_out(_do_replay)
                return
            if clicked_action == "RETURN_MG" and net_manager.mode != "client":
                self.results_preset.run_with_fade_out(lambda: ResultsScreenPreset.exit_to_minigame_select(self.manager))
                return
            if clicked_action == "EXIT" and net_manager.mode != "client":
                self.results_preset.run_with_fade_out(lambda: ResultsScreenPreset.exit_to_mode_select(self.manager))
                return
            if clicked_action == "EXIT_LOBBY":
                def _do_exit_lobby() -> None:
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "phase", "phase": "EXIT_LOBBY"})
                        time.sleep(0.05)
                    state.skip_title_to_lobby = False
                    net_manager.reset()
                    self.manager.change_scene("TitletoGame")
                self.results_preset.run_with_fade_out(_do_exit_lobby)
                return
            self._sync_network(dt)
            return

        self._sync_network(dt)
        if self._start_banner_timer > 0.0:
            self._start_banner_timer -= dt
            if self._start_banner_timer <= 0.0 and self.banner_text:
                self.banner_text.visible = False

        if self.phase == "READY":
            if net_manager.mode != "client":
                self.phase_timer -= dt
                if self.phase_timer <= 0:
                    self._begin_play_phase()
            return

        if self.phase == "PLAY":
            self.match_elapsed += dt
            for r in self.racers:
                if not r.alive:
                    continue
                if r.role == "Human":
                    self._update_human_base(r, dt)
                    self._apply_physics_base(r, dt)
                elif r.role == "CPU" and net_manager.mode != "client":
                    self.on_cpu_update(r, dt)
                    self._apply_physics_base(r, dt)
            alive_racers = [r for r in self.racers if r.alive]
            if len(alive_racers) >= 2:
                separate_circle_actors(alive_racers, min_dist=0.88)
                for r in alive_racers:
                    r.toad.x = r.x
                    r.toad.z = r.z
                    if getattr(r, "shadow", None) is not None:
                        r.shadow.x = r.x
                        r.shadow.z = r.z
            self.on_play_update(dt)
            if net_manager.mode != "client" and self.check_win_condition():
                self._trigger_finish()


def Audio_safe(path: str, autoplay: bool = False, volume: float = 1.0) -> Any:
    from ursina import Audio
    return Audio(path, autoplay=autoplay, volume=volume)
