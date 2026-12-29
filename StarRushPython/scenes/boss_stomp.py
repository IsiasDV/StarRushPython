"""Boss Stomp minigame ('BossStomp') featuring Snomba on BossGameMapStomp.glb.

Reuses StartSequencePreset (synced 3-2-1 + Start! graphic) and ResultsScreenPreset
(synced finish banner + dark-blue gradient results screen + mode buttons).
Boss AI/fight mechanics are stubbed cleanly for now: Snomba spawns center-arena,
plays Idle (and reacts with Hurt when hit), and all players/CPUs can move, Punch,
and Kick in full multiplayer sync.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

from ursina import Audio, DirectionalLight, Entity, Text, Vec3, camera, color, destroy, held_keys, lerp, raycast
from ursina.shaders import unlit_shader

from coords import color_rgb
from data.assets import (
    TEX_FINISH_BONUS,
    FONT_PARTY_CONFETTI,
    MODEL_BOSS_STOMP_MAP,
    MODEL_CHARACTERS,
    MODEL_SNOMBA,
    MUSIC_BOSS_STOMP,
    SFX_TOAD_HIT_POOL,
    SFX_SNOMBA_ATTACK,
    SFX_SNOMBA_HURT,
    SFX_SNOMBA_DEATH,
    SFX_SNOMBA_MINI_ATTACK,
    SFX_SNOMBA_MINI_HURT,
    SFX_SNOMBA_MINI_DEATH,
    SFX_TOAD_JUMP_POOL,
    get_char_sfx_pool,
)
from lighting import apply_scene_lighting, clear_scene_lighting, get_lighting_state
from model_utils import (
    LeaderCrownTracker,
    AnimatedToad,
    TOAD_FACE_YAW_OFFSET,
    aim_camera_level,
    apply_scene_color_grade,
    create_blob_shadow,
    lerp_angle,
    separate_circle_actors,
    setup_scene_lighting,
)
from network import net_manager
from results_screen import ResultEntry, ResultsScreenPreset
from scenes.base import BaseScene
from settings import settings
from start_sequence import StartSequencePreset
from state import state

# BossGameMapStomp.glb's Plane node already has scale=[5, 5, 5], so 0.35 gives effective scale 1.75
MAP_SCALE = 0.40
FLOOR_Y = 0.16
ARENA_HALF_X = 5.5
ARENA_HALF_Z = 4.5

BOSS_TARGET_HEIGHT = 2.45  # Slightly smaller main Snomba
BOSS_SHADOW_SCALE = 1.98
BOSS_FACE_YAW_OFFSET = -90.0  # Snomba.glb faces forward when rotated -90 deg
BOSS_POS = Vec3(0.0, FLOOR_Y + 0.12, 1.05)

BOSS_MAX_HP = 100
MINI_SPAWN_HP = BOSS_MAX_HP // 2
FINISHER_DUR = 5.0
FINISHER_BONUS = 3
FINISH_PAUSE_SECONDS = 2.2

# Top-down angle framing the slightly larger grassy arena and inner stone walls
CAM_REST_POS = Vec3(0.0, 19.2, -6.4)
CAM_REST_LOOK = Vec3(0.0, 0.2, 0.15)

# Intro pulls back far enough to show Snomba and surrounding arena before zooming to overhead
CAM_INTRO_SIDE_POS = Vec3(11.5, 8.5, -10.0)
CAM_INTRO_CLOSE_POS = Vec3(0.0, 8.5, -13.5)
CAM_INTRO_CLOSE_LOOK = Vec3(0.0, 2.0, 0.8)

INTRO_DUR = 3.4
COUNTDOWN_DUR = 3.0
MOVE_SPEED = 4.6
ATTACK_DUR = 0.38
KICK_DUR = 0.46
ATTACK_RANGE = 2.65
HIT_FLASH_DUR = 0.38

# Fallback outer safety bounds (real collision uses BossGameMapStomp.glb mesh raycasts)
SAFETY_HALF_X = 8.6
SAFETY_HALF_Z = 7.5
PLAYER_COLL_RADIUS = 0.48
BOSS_COLL_RADIUS = 0.98

# Jump & stomp physics
GRAVITY = 28.0
JUMP_SPEED = 11.4
STOMP_BOUNCE_SPEED = 10.6
BOSS_STOMP_RADIUS = 1.48
BOSS_STOMP_HEIGHT_MIN = 0.95
BOSS_STOMP_DAMAGE = 3
BOSS_STOMP_POINTS = 3
BOSS_STOMP_CD = 0.45

# Boss wander + slingshot wall-slam attack
BOSS_HALF_X = ARENA_HALF_X - 0.55
BOSS_HALF_Z = ARENA_HALF_Z - 0.45
BOSS_WANDER_SPEED = 2.65
BOSS_IDLE_MIN = 2.6
BOSS_IDLE_MAX = 4.4
BOSS_WINDUP_DUR = 0.75
BOSS_PULLBACK_SPEED = 2.1
BOSS_DASH_SPEED = 13.5
BOSS_RECOVER_DUR = 0.55
BOSS_HIT_RADIUS = 1.48

# Smaller, faster Mini Snomba summoned at 50% HP (shares HP pool, grants +1 bonus point per hit)
MINI_TARGET_HEIGHT = 1.52
MINI_SHADOW_SCALE = 1.25
MINI_COLL_RADIUS = 0.65
MINI_ATTACK_RANGE = 2.05
MINI_STOMP_RADIUS = 1.05
MINI_STOMP_HEIGHT_MIN = 0.68
MINI_HIT_RADIUS = 1.05
MINI_WANDER_SPEED = 4.10
MINI_IDLE_MIN = 1.7
MINI_IDLE_MAX = 3.0
MINI_WINDUP_DUR = 0.58
MINI_PULLBACK_SPEED = 2.8
MINI_DASH_SPEED = 16.5
MINI_RECOVER_DUR = 0.45
BOSS_HIT_PENALTY = 2
BOSS_KB_SPEED = 8.2
BOSS_KB_DUR = 0.42
BOSS_INVULN_DUR = 1.0

# Player-vs-player punch/kick knockback & anti-clipping
PVP_HIT_RANGE = 1.65
PVP_KB_SPEED = 6.2
PVP_KB_DUR = 0.30
PVP_INVULN_DUR = 0.45
PLAYER_MIN_SEP = 0.92

SPAWN_OFFSETS = [
    (-2.4, -1.9),
    (-0.85, -2.2),
    (0.85, -2.2),
    (2.4, -1.9),
]


@dataclass
class BossPlayer:
    slot: int
    role: str  # "Human", "Remote", "CPU"
    char_key: str
    toad: AnimatedToad
    shadow: Entity
    x: float = 0.0
    y: float = FLOOR_Y
    z: float = 0.0
    vy: float = 0.0
    grounded: bool = True
    stomp_cd: float = 0.0
    ry: float = TOAD_FACE_YAW_OFFSET
    action_timer: float = 0.0
    action_kind: str = ""  # "", "punch", "kick"
    score: int = 0
    ai_timer: float = 0.4
    ai_dir_x: float = 0.0
    ai_dir_z: float = 0.0
    kb_vx: float = 0.0
    kb_vz: float = 0.0
    kb_timer: float = 0.0
    invuln_timer: float = 0.0
    net_tx: float = 0.0
    net_ty: float = FLOOR_Y
    net_tz: float = 0.0
    net_try: float = TOAD_FACE_YAW_OFFSET


class BossStompScene(BaseScene):
    name = "BossStomp"

    def __init__(self, manager) -> None:
        super().__init__(manager)
        self.phase: str = "INTRO"  # INTRO -> COUNTDOWN -> PLAY -> FINISH -> GAME_OVER
        self.intro_t: float = 0.0
        self.countdown: float = COUNTDOWN_DUR
        self.play_time: float = 0.0
        self.finish_timer: float = 0.0
        self.finisher_timer: float = 0.0
        self.finisher_slot: int = 0
        self._finisher_banner: Entity | None = None
        self._leader_crowns = LeaderCrownTracker(scale=0.13, y_offset=1.22)

        self.map_entity: Entity | None = None
        self._wall_segs: list[tuple[float, float, float, float, float, float]] = []  # (ax, az, bx, bz, min_y, max_y)
        self._floor_tris: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]] = []
        self._arena_bounds: tuple[float, float, float, float] = (-ARENA_HALF_X, ARENA_HALF_X, -ARENA_HALF_Z, ARENA_HALF_Z)
        self.boss: AnimatedToad | None = None
        self.boss_shadow: Entity | None = None
        self.boss_hp: int = BOSS_MAX_HP
        self.boss_hurt_timer: float = 0.0
        self.boss_x: float = float(BOSS_POS.x)
        self.boss_y: float = float(BOSS_POS.y)
        self.boss_z: float = float(BOSS_POS.z)
        self.boss_ry: float = BOSS_FACE_YAW_OFFSET
        self.boss_base_scale: Vec3 = Vec3(1.0, 1.0, 1.0)
        self.boss_atk_state: str = "idle"  # idle | windup | dash | recover
        self.boss_atk_timer: float = 2.8
        self.boss_dir_x: float = 0.0
        self.boss_dir_z: float = -1.0
        self.boss_wander_x: float = 2.0
        self.boss_wander_z: float = 0.5
        self.boss_wander_timer: float = 0.0
        self.boss_wander_bob: float = 0.0
        self.net_boss_tx: float = float(BOSS_POS.x)
        self.net_boss_ty: float = float(BOSS_POS.y)
        self.net_boss_tz: float = float(BOSS_POS.z)
        self.net_boss_try: float = BOSS_FACE_YAW_OFFSET
        self.mini: AnimatedToad | None = None
        self.mini_shadow: Entity | None = None
        self.mini_active: bool = False
        self.mini_hurt_timer: float = 0.0
        self.mini_x: float = 0.0
        self.mini_y: float = FLOOR_Y + 0.12
        self.mini_z: float = 0.0
        self.mini_ry: float = BOSS_FACE_YAW_OFFSET
        self.mini_base_scale: Vec3 = Vec3(1.0, 1.0, 1.0)
        self.mini_atk_state: str = "idle"
        self.mini_atk_timer: float = 1.8
        self.mini_dir_x: float = 0.0
        self.mini_dir_z: float = -1.0
        self.mini_wander_x: float = -2.2
        self.mini_wander_z: float = -0.5
        self.mini_wander_timer: float = 0.0
        self.mini_wander_bob: float = 0.0
        self.net_mini_tx: float = 0.0
        self.net_mini_ty: float = FLOOR_Y + 0.12
        self.net_mini_tz: float = 0.0
        self.net_mini_try: float = BOSS_FACE_YAW_OFFSET
        self.hp_bar_frame: Entity | None = None
        self.hp_bar_bg: Entity | None = None
        self.hp_bar_fill: Entity | None = None
        self.hp_bar_label: Text | None = None
        self.score_hud_text: Text | None = None

        self.players: list[BossPlayer] = []
        self.lights: list[Any] = []
        self._lighting_preset: str = "boss_arena"
        self.phase_text: Text | None = None
        self.controls_text: Text | None = None
        self.boss_label_text: Text | None = None
        self._fade_overlay: Entity | None = None

        self.results_preset = ResultsScreenPreset(self.tweens)
        self.start_preset = StartSequencePreset(self.tweens)
        self.finish_graphic: Entity | None = None
        self.punch_ring: Entity | None = None
        self._punch_ring_t: float = 0.0
        self.music: Audio | None = None

        self._net_send_acc: float = 0.0
        self._client_ready_acc: float = 0.0
        self._slot_chars_cache: dict[int, str] = {}

    def _play_sfx(self, pool: list[str], volume_mul: float = 0.7) -> None:
        if not pool:
            return
        try:
            a = Audio(random.choice(pool), autoplay=True, loop=False, volume=settings.sfx_volume * volume_mul)
            self.tweens.after(1.2, lambda snd=a: destroy(snd))
        except Exception:
            pass

    def _resolve_char_key(self, raw_name: str) -> str:
        n = (raw_name or "RedToad").strip()
        if n in MODEL_CHARACTERS:
            return n
        low = n.lower()
        for k in MODEL_CHARACTERS:
            if k.lower() in low or low in k.lower():
                return k
        return "BaseToad"

    def _active_slots(self) -> list[int]:
        if net_manager.mode in ("host", "client"):
            return [1, 2, 3, 4]
        pid = state.PlayerIdentification
        assigns = [pid.AssignP1, pid.AssignP2, pid.AssignP3, pid.AssignP4]
        return [i + 1 for i, a in enumerate(assigns) if a in ("Human", "Computer")] or [1, 2, 3, 4]

    def _default_slot_chars(self) -> dict[int, str]:
        cp = state.StoredValues.CharacterPlayers
        return {
            1: cp.CharacterP1 or "RedToad",
            2: cp.CharacterP2 or "BlueToad",
            3: cp.CharacterP3 or "GreenToad",
            4: cp.CharacterP4 or "YellowToad",
        }

    def _spawn_arena(self) -> None:
        # Soft stone/dusk sky behind the pit walls
        from ursina import window
        window.color = color.rgba(*color_rgb(34, 38, 48))

        self._lighting_preset = "boss_arena"
        self.lights = setup_scene_lighting(self._lighting_preset)

        try:
            mp = self.track(Entity(
                model=MODEL_BOSS_STOMP_MAP,
                position=(0.0, FLOOR_Y, 0.0),
                rotation=(0.0, 0.0, 0.0),
                scale=(MAP_SCALE, MAP_SCALE, MAP_SCALE),
                double_sided=True,
            ))
            apply_scene_color_grade(mp, "sunny_day", (1.02, 1.0, 0.96, 1.0))
            self.map_entity = mp
            self._build_map_collision(mp)
        except Exception:
            self.map_entity = None

        # Spawn Snomba boss centered on the grassy arena facing the players (-Z)
        try:
            boss = AnimatedToad(
                MODEL_SNOMBA,
                position=(BOSS_POS.x, BOSS_POS.y, BOSS_POS.z),
                target_height=BOSS_TARGET_HEIGHT,
            )
            boss.rotation_y = BOSS_FACE_YAW_OFFSET
            boss.play_anim("Idle", loop=True, speed=1.0)
            self.boss = boss
            self.boss_base_scale = Vec3(boss.root.scale_x, boss.root.scale_y, boss.root.scale_z)
            self.boss_shadow = self.track(create_blob_shadow(
                position=(BOSS_POS.x, FLOOR_Y + 0.03, BOSS_POS.z),
                scale=BOSS_SHADOW_SCALE,
                alpha=0.72,
            ))
        except Exception:
            self.boss = None
            self.boss_shadow = None

    def _spawn_players(self, slot_chars: dict[int, str] | None = None) -> None:
        for p in self.players:
            try:
                p.toad.destroy()
            except Exception:
                pass
            if p.shadow is not None:
                try:
                    destroy(p.shadow)
                except Exception:
                    pass
        self.players.clear()

        chars = slot_chars if slot_chars else self._default_slot_chars()
        self._slot_chars_cache = {int(k): str(v) for k, v in chars.items()}
        slots = self._active_slots()
        is_mp = net_manager.mode in ("host", "client")
        local_slot = int(net_manager.local_slot or 1) if is_mp else 1
        human_slots = {
            int(s) for s, info in (net_manager.slots or {}).items()
            if str(info.get("type", "")).lower() == "human"
        } or ({1, 2} if is_mp else {1})

        for idx, slot in enumerate(slots):
            if is_mp:
                if slot == local_slot:
                    role = "Human"
                elif slot in human_slots:
                    role = "Remote"
                else:
                    role = "CPU"
            else:
                a = str(getattr(state.PlayerIdentification, f"AssignP{slot}", "Computer") or "Computer").lower()
                role = "Human" if a == "human" else "CPU"

            ckey = self._resolve_char_key(chars.get(slot, "RedToad"))
            ox, oz = SPAWN_OFFSETS[idx % len(SPAWN_OFFSETS)]
            toad = AnimatedToad(
                MODEL_CHARACTERS.get(ckey, MODEL_CHARACTERS["BaseToad"]),
                position=(ox, FLOOR_Y, oz),
                target_height=1.15,
            )
            # Face +Z toward Snomba
            yaw = TOAD_FACE_YAW_OFFSET
            toad.rotation_y = yaw
            toad.play_anim("IdleRest", loop=True, speed=1.0)
            sh = self.track(create_blob_shadow(position=(ox, FLOOR_Y + 0.03, oz), scale=0.84, alpha=0.72))
            self.players.append(BossPlayer(
                slot=slot,
                role=role,
                char_key=ckey,
                toad=toad,
                shadow=sh,
                x=ox,
                z=oz,
                ry=yaw,
                net_tx=ox,
                net_tz=oz,
                net_try=yaw,
                ai_timer=random.uniform(0.3, 0.9),
            ))

    def _build_hud(self) -> None:
        self.boss_label_text = self.track(Text(
            text="SNOMBA  (BOSS)",
            origin=(0, 0),
            position=(0.0, 0.43, -0.55),
            scale=1.15,
            color=color.rgba(*color_rgb(255, 224, 92)),
            font=FONT_PARTY_CONFETTI,
        ))
        self.phase_text = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0.0, 0.34, -0.55),
            scale=1.0,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        self.controls_text = self.track(Text(
            text="[WASD / Arrows] Move   [A / Space] Jump   [B / Shift] Attack",
            origin=(0, 0),
            position=(0.0, -0.44, -0.55),
            scale=0.82,
            color=color.rgba(*color_rgb(240, 245, 255)),
            font=FONT_PARTY_CONFETTI,
        ))
        # Vertical Boss Health Bar on the left (green -> red at <= 50% HP)
        bar_x = -0.78
        bar_y = 0.0
        bar_w = 0.048
        bar_h = 0.54
        self._hp_bar_h = bar_h
        self._hp_bar_y = bar_y
        self.hp_bar_frame = self.track(Entity(
            parent=camera.ui,
            model="quad",
            color=color.rgba(*color_rgb(18, 22, 32)),
            position=(bar_x, bar_y, -0.55),
            scale=(bar_w + 0.018, bar_h + 0.018),
            shader=unlit_shader,
        ))
        self.hp_bar_bg = self.track(Entity(
            parent=camera.ui,
            model="quad",
            color=color.rgba(*color_rgb(48, 52, 64)),
            position=(bar_x, bar_y, -0.56),
            scale=(bar_w, bar_h),
            shader=unlit_shader,
        ))
        self.hp_bar_fill = self.track(Entity(
            parent=camera.ui,
            model="quad",
            color=color.rgba(*color_rgb(56, 224, 88)),
            position=(bar_x, bar_y, -0.57),
            scale=(bar_w, bar_h),
            shader=unlit_shader,
        ))
        self.hp_bar_label = self.track(Text(
            text=f"{BOSS_MAX_HP}/{BOSS_MAX_HP}",
            origin=(0, 0),
            position=(bar_x, bar_y + bar_h * 0.5 + 0.045, -0.60),
            scale=0.82,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        self.score_hud_text = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0.0, 0.36, -0.55),
            scale=0.82,
            color=color.rgba(*color_rgb(245, 250, 255)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._refresh_boss_hud()
        self._fade_overlay = self.track(Entity(
            parent=camera.ui,
            model="quad",
            color=color.black,
            position=(0.0, 0.0, -0.9),
            scale=(2.4, 1.5),
            shader=unlit_shader,
        ))
        self._fade_overlay.alpha = 0.0
        self._fade_overlay.visible = False

    def on_enter(self) -> None:
        self.phase = "INTRO"
        self.intro_t = 0.0
        self.countdown = COUNTDOWN_DUR
        self.play_time = 0.0
        self.boss_hp = BOSS_MAX_HP
        self.boss_hurt_timer = 0.0
        self.boss_x = float(BOSS_POS.x)
        self.boss_y = float(BOSS_POS.y)
        self.boss_z = float(BOSS_POS.z)
        self.boss_ry = BOSS_FACE_YAW_OFFSET
        self.boss_atk_state = "idle"
        self.boss_atk_timer = 2.8
        self.boss_dir_x = 0.0
        self.boss_dir_z = -1.0
        self.boss_wander_x = random.uniform(-2.8, 2.8)
        self.boss_wander_z = random.uniform(-1.8, 2.0)
        self.boss_wander_timer = 1.8
        self.boss_wander_bob = 0.0
        self.net_boss_tx = self.boss_x
        self.net_boss_ty = self.boss_y
        self.net_boss_tz = self.boss_z
        self.net_boss_try = BOSS_FACE_YAW_OFFSET
        self._destroy_mini()

        self._spawn_arena()
        self._spawn_players()
        self._build_hud()
        self._update_camera(0.0)
        self.results_preset.start_fade_in(0.55)

        if net_manager.mode == "host":
            self._send_bs_init()
        elif net_manager.mode == "client":
            net_manager.broadcast_or_send({"type": "bs_ready"})

    def _start_music(self) -> None:
        if self.music is not None:
            return
        try:
            self.music = Audio(MUSIC_BOSS_STOMP, loop=True, autoplay=True, volume=settings.music_volume)
        except Exception:
            self.music = None

    def _stop_music(self) -> None:
        if self.music is not None:
            try:
                self.music.stop()
            except Exception:
                pass
            try:
                destroy(self.music)
            except Exception:
                pass
            self.music = None

    def on_exit(self) -> None:
        self._stop_music()
        self.results_preset.clear()
        self.start_preset.dispose()
        for p in self.players:
            try:
                p.toad.destroy()
            except Exception:
                pass
        self.players.clear()
        if self.boss is not None:
            try:
                self.boss.destroy()
            except Exception:
                pass
            self.boss = None
        self._destroy_mini()
        clear_scene_lighting(self.lights)
        self._leader_crowns.clear()
        super().on_exit()

    def _refresh_boss_hud(self) -> None:
        hp = max(0, min(BOSS_MAX_HP, int(self.boss_hp)))
        frac = hp / float(BOSS_MAX_HP)
        if self.hp_bar_fill is not None:
            new_h = max(0.001, self._hp_bar_h * frac)
            self.hp_bar_fill.scale_y = new_h
            # Anchor fill to the bottom of the bar frame
            bottom_y = self._hp_bar_y - self._hp_bar_h * 0.5
            self.hp_bar_fill.y = bottom_y + new_h * 0.5
            self.hp_bar_fill.visible = (hp > 0)
            if hp <= BOSS_MAX_HP // 2:
                self.hp_bar_fill.color = color.rgba(*color_rgb(235, 58, 58))
            else:
                self.hp_bar_fill.color = color.rgba(*color_rgb(56, 224, 88))
        if self.hp_bar_label is not None:
            self.hp_bar_label.text = f"{hp}/{BOSS_MAX_HP}"
        if self.score_hud_text is not None and self.players:
            self.score_hud_text.text = "   ".join(f"P{p.slot}: {p.score}" for p in self.players)

    def _trigger_finisher(self, killer_slot: int, *, from_net: bool = False) -> None:
        if self.phase in ("FINISHER", "FINISH", "GAME_OVER"):
            return
        if net_manager.mode == "client" and not from_net:
            return
        self.boss_hp = 0
        self.finisher_slot = int(killer_slot)
        self.finisher_timer = FINISHER_DUR
        self.phase = "FINISHER"
        if not from_net:
            kp = next((x for x in self.players if x.slot == self.finisher_slot), None)
            if kp is not None:
                kp.score += FINISHER_BONUS
        self._refresh_boss_hud()
        _bonus_tex = TEX_FINISH_BONUS.get(self.finisher_slot, TEX_FINISH_BONUS[1])
        if self._finisher_banner is None:
            from ursina.shaders import unlit_shader as _unlit_sh
            from panda3d.core import TransparencyAttrib as _TA
            self._finisher_banner = self.track(Entity(
                parent=camera.ui,
                model="quad",
                texture=_bonus_tex,
                position=(0.0, -0.26, -0.55),
                scale=(0.66, 0.66 / 2.884),
                shader=_unlit_sh,
            ))
            try:
                self._finisher_banner.setTransparency(_TA.MAlpha)
            except Exception:
                pass
        else:
            self._finisher_banner.texture = _bonus_tex
            self._finisher_banner.scale = (0.66, 0.66 / 2.884)
            self._finisher_banner.enabled = True
        # True slow-motion playback on Snomba & all player actors
        try:
            if self.boss is not None and self.boss.actor is not None:
                self.boss.actor.setPlayRate(0.22, self.boss.current_anim or "IdleRest")
        except Exception:
            pass
        for _pl in self.players:
            try:
                if _pl.toad is not None and _pl.toad.actor is not None:
                    _pl.toad.actor.setPlayRate(0.25, _pl.toad.current_anim or "IdleRest")
            except Exception:
                pass
        self._play_sfx([SFX_SNOMBA_HURT], 0.95)
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "bs_finisher",
                "finisher_slot": self.finisher_slot,
                "boss_hp": 0,
                "scores": {str(p.slot): int(p.score) for p in self.players},
            })

    def _trigger_finish(self, *, from_net: bool = False) -> None:
        if self.phase in ("FINISH", "GAME_OVER"):
            return
        if net_manager.mode == "client" and not from_net:
            return
        if self._finisher_banner is not None:
            self._finisher_banner.enabled = False
        for _pl in self.players:
            try:
                fy = self._sample_floor_y(_pl.x, _pl.z)
                _pl.y = fy
                _pl.vy = 0.0
                _pl.grounded = True
                _pl.toad.root.y = fy
                if _pl.shadow is not None:
                    _pl.shadow.position = (_pl.x, fy + 0.03, _pl.z)
            except Exception:
                pass
        self.boss_hp = 0
        self._refresh_boss_hud()
        self.phase = "FINISH"
        self.finish_timer = FINISH_PAUSE_SECONDS
        self._stop_music()
        self.start_preset.clear()
        self.finish_graphic = self.results_preset.start_finish()
        self._play_sfx([SFX_SNOMBA_DEATH], 0.95)
        if self.mini_active:
            self.tweens.after(0.14, lambda: self._play_sfx([SFX_SNOMBA_MINI_DEATH], 0.88))
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "bs_finish",
                "boss_hp": 0,
                "scores": {str(p.slot): int(p.score) for p in self.players},
            })

    def _send_bs_init(self) -> None:
        net_manager.broadcast_or_send({
            "type": "bs_init",
            "phase": self.phase,
            "intro_t": self.intro_t,
            "countdown": self.countdown,
            "boss_hp": self.boss_hp,
            "boss_x": round(self.boss_x, 3),
            "boss_y": round(self.boss_y, 3),
            "boss_z": round(self.boss_z, 3),
            "boss_ry": round(self.boss_ry, 1),
            "boss_atk_state": self.boss_atk_state,
            "slot_chars": {str(k): v for k, v in self._slot_chars_cache.items()},
            "lighting": get_lighting_state(getattr(self, "_lighting_preset", "boss_arena")),
        })

    def _destroy_mini(self) -> None:
        self.mini_active = False
        self.mini_hurt_timer = 0.0
        self.mini_atk_state = "idle"
        self.mini_atk_timer = random.uniform(MINI_IDLE_MIN, MINI_IDLE_MAX)
        self.mini_wander_timer = 0.0
        self.mini_wander_bob = 0.0
        if self.mini is not None:
            try:
                self.mini.destroy()
            except Exception:
                pass
            self.mini = None
        if self.mini_shadow is not None:
            try:
                destroy(self.mini_shadow)
            except Exception:
                pass
            self.mini_shadow = None

    def _spawn_mini(self, sx: float | None = None, sz: float | None = None) -> None:
        if self.mini_active and self.mini is not None:
            return
        bx0, bx1, bz0, bz1 = self._arena_bounds
        if sx is None or sz is None:
            # Spawn opposite side of the main boss inside the arena
            ox = -2.4 if self.boss_x >= 0.0 else 2.4
            oz = -1.6 if self.boss_z >= 0.0 else 1.6
            sx = max(bx0 + MINI_COLL_RADIUS + 0.2, min(bx1 - MINI_COLL_RADIUS - 0.2, self.boss_x + ox))
            sz = max(bz0 + MINI_COLL_RADIUS + 0.2, min(bz1 - MINI_COLL_RADIUS - 0.2, self.boss_z + oz))
        sy = self._sample_floor_y(sx, sz, FLOOR_Y + 0.12) + 0.12
        self.mini_x = self.net_mini_tx = float(sx)
        self.mini_y = self.net_mini_ty = float(sy)
        self.mini_z = self.net_mini_tz = float(sz)
        self.mini_ry = self.net_mini_try = BOSS_FACE_YAW_OFFSET
        self.mini_atk_state = "idle"
        self.mini_atk_timer = random.uniform(MINI_IDLE_MIN, MINI_IDLE_MAX)
        self.mini_wander_x = random.uniform(bx0 + MINI_COLL_RADIUS, bx1 - MINI_COLL_RADIUS)
        self.mini_wander_z = random.uniform(bz0 + MINI_COLL_RADIUS, bz1 - MINI_COLL_RADIUS)
        self.mini_wander_timer = 0.6
        self.mini_wander_bob = 0.0
        self.mini_hurt_timer = 0.0
        self.mini_active = True
        try:
            mini = AnimatedToad(
                MODEL_SNOMBA,
                position=(self.mini_x, self.mini_y, self.mini_z),
                target_height=MINI_TARGET_HEIGHT,
            )
            mini.rotation_y = self.mini_ry
            mini.play_anim("Idle", loop=True, speed=1.18)
            self.mini = mini
            self.mini_base_scale = Vec3(mini.root.scale_x, mini.root.scale_y, mini.root.scale_z)
            self.mini_shadow = self.track(create_blob_shadow(
                position=(self.mini_x, FLOOR_Y + 0.03, self.mini_z),
                scale=MINI_SHADOW_SCALE,
                alpha=0.68,
            ))
        except Exception:
            self.mini = None
            self.mini_shadow = None
        self._play_sfx(SFX_TOAD_JUMP_POOL, 0.92)

    def _check_mini_summon(self) -> None:
        if (
            net_manager.mode != "client"
            and self.phase == "PLAY"
            and not self.mini_active
            and 0 < self.boss_hp <= MINI_SPAWN_HP
        ):
            self._spawn_mini()

    def _sync_mini_visual(self) -> None:
        if self.mini is None:
            return
        self.mini.x = self.mini_x
        self.mini.y = self.mini_y
        self.mini.z = self.mini_z
        self.mini.rotation_y = self.mini_ry
        if self.mini_shadow is not None:
            fy = self._sample_floor_y(self.mini_x, self.mini_z, self.mini_y)
            self.mini_shadow.x = self.mini_x
            self.mini_shadow.y = fy + 0.03
            self.mini_shadow.z = self.mini_z

    def _show_punch_fx(self, x: float, y: float, z: float, ry: float) -> None:
        if self.punch_ring is None:
            self.punch_ring = self.track(Entity(
                model="circle",
                color=color.rgba(255, 255, 255, 0.90),
                scale=0.1,
                rotation_x=90,
                visible=False,
                shader=unlit_shader,
            ))
        rad = math.radians(ry - TOAD_FACE_YAW_OFFSET)
        fx, fz = math.sin(rad), math.cos(rad)
        self.punch_ring.visible = True
        self.punch_ring.position = Vec3(x + fx * 0.78, y + 0.55, z + fz * 0.78)
        self.punch_ring.scale = 0.28
        self._punch_ring_t = 0.26

    def _trigger_action(self, p: BossPlayer, kind: str, *, from_net: bool = False) -> None:
        if (p.action_timer > 0.0 and not from_net) or (self.phase != "PLAY" and not from_net):
            return
        p.action_kind = kind
        p.action_timer = KICK_DUR if kind == "kick" else ATTACK_DUR
        anim = "AirKick" if kind == "kick" else "Punch"
        p.toad.play_anim(anim, loop=False, speed=1.25, force_restart=True)
        self._play_sfx(get_char_sfx_pool(p.char_key, "attack", SFX_TOAD_JUMP_POOL), 0.78 if kind == "punch" else 0.88)
        self._show_punch_fx(p.x, p.y, p.z, p.ry)

        # Deal 1 damage to Snomba (+1 pt) or Mini Snomba (+2 pts) when punching/kicking in range
        hit_any = False
        if self.mini_active and self.boss_hp > 0:
            mdist = math.hypot(p.x - self.mini_x, p.z - self.mini_z)
            if mdist <= MINI_ATTACK_RANGE:
                hit_any = True
                self.mini_hurt_timer = HIT_FLASH_DUR
                if self.mini is not None:
                    self.mini.play_anim("Hurt", loop=False, speed=1.35, force_restart=True)
                self._play_sfx([SFX_SNOMBA_MINI_HURT], 0.88)
                if net_manager.mode != "client":
                    p.score += 2
                    self.boss_hp = max(0, self.boss_hp - 1)
                    self._refresh_boss_hud()
                    if self.boss_hp <= 0:
                        self._trigger_finisher(p.slot)
        if not hit_any:
            dist = math.hypot(p.x - self.boss_x, p.z - self.boss_z)
            if dist <= ATTACK_RANGE and self.boss_hp > 0:
                self.boss_hurt_timer = HIT_FLASH_DUR
                if self.boss is not None:
                    self.boss.play_anim("Hurt", loop=False, speed=1.25, force_restart=True)
                self._play_sfx([SFX_SNOMBA_HURT], 0.92)
                if net_manager.mode != "client":
                    p.score += 1
                    self.boss_hp = max(0, self.boss_hp - 1)
                    self._refresh_boss_hud()
                    self._check_mini_summon()
                    if self.boss_hp <= 0:
                        self._trigger_finisher(p.slot)

        # PvP punch/kick knockback against other players (host/SP authoritative)
        if net_manager.mode != "client" and self.phase == "PLAY":
            for other in self.players:
                if other.slot == p.slot or other.invuln_timer > 0.0:
                    continue
                odx = other.x - p.x
                odz = other.z - p.z
                odist = math.hypot(odx, odz)
                if odist <= PVP_HIT_RANGE:
                    if odist < 1e-4:
                        ang = math.radians(p.ry - TOAD_FACE_YAW_OFFSET)
                        nx, nz = math.sin(ang), math.cos(ang)
                    else:
                        nx, nz = odx / odist, odz / odist
                    kb_vx = nx * PVP_KB_SPEED
                    kb_vz = nz * PVP_KB_SPEED
                    self._apply_player_knockback(other, kb_vx, kb_vz, PVP_KB_DUR, PVP_INVULN_DUR)
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "bs_pvp_hit",
                            "slot": other.slot,
                            "kb_vx": round(kb_vx, 3),
                            "kb_vz": round(kb_vz, 3),
                            "kb_dur": PVP_KB_DUR,
                            "invuln": PVP_INVULN_DUR,
                        })

        if not from_net and net_manager.mode in ("host", "client"):
            net_manager.broadcast_or_send({
                "type": "bs_action",
                "slot": p.slot,
                "action": kind,
                "x": round(p.x, 3),
                "y": round(p.y, 3),
                "z": round(p.z, 3),
                "ry": round(p.ry, 1),
            })

    def _apply_player_knockback(
        self,
        p: BossPlayer,
        kb_vx: float,
        kb_vz: float,
        kb_dur: float,
        invuln_dur: float,
    ) -> None:
        p.kb_vx = kb_vx
        p.kb_vz = kb_vz
        p.kb_timer = kb_dur
        p.invuln_timer = max(p.invuln_timer, invuln_dur)
        p.action_timer = 0.0
        p.action_kind = ""
        p.toad.play_anim("GetsAttacked", loop=False, speed=1.35, force_restart=True)
        self._play_sfx(get_char_sfx_pool(p.char_key, "hit", SFX_TOAD_HIT_POOL), 0.85)

    def _trigger_jump(self, p: BossPlayer, *, from_net: bool = False) -> None:
        if (not p.grounded and not from_net) or (self.phase != "PLAY" and not from_net):
            return
        p.grounded = False
        p.vy = JUMP_SPEED
        p.toad.play_anim("Jump", loop=False, speed=1.2, force_restart=True)
        self._play_sfx(get_char_sfx_pool(p.char_key, "jump", SFX_TOAD_JUMP_POOL), 0.68)
        if not from_net and net_manager.mode in ("host", "client"):
            net_manager.broadcast_or_send({
                "type": "bs_jump",
                "slot": p.slot,
                "x": round(p.x, 3),
                "y": round(p.y, 3),
                "z": round(p.z, 3),
            })

    def _trigger_stomp(
        self,
        p: BossPlayer,
        *,
        target: str = "boss",
        from_net: bool = False,
        new_score: int | None = None,
        new_hp: int | None = None,
    ) -> None:
        if self.boss_hp <= 0 and not from_net:
            return
        p.vy = STOMP_BOUNCE_SPEED
        p.grounded = False
        p.stomp_cd = BOSS_STOMP_CD
        p.toad.play_anim("Jump", loop=False, speed=1.35, force_restart=True)
        if target == "mini" and self.mini_active:
            self.mini_hurt_timer = HIT_FLASH_DUR
            if self.mini is not None:
                self.mini.play_anim("Hurt", loop=False, speed=1.4, force_restart=True)
            self._play_sfx([SFX_SNOMBA_MINI_HURT], 0.92)
        else:
            self.boss_hurt_timer = HIT_FLASH_DUR
            if self.boss is not None:
                self.boss.play_anim("Hurt", loop=False, speed=1.3, force_restart=True)
            self._play_sfx([SFX_SNOMBA_HURT], 0.95)
        if from_net:
            if new_score is not None:
                p.score = int(new_score)
            if new_hp is not None:
                self.boss_hp = max(0, int(new_hp))
            self._refresh_boss_hud()
            return
        if net_manager.mode == "client":
            if p.role == "Human":
                net_manager.broadcast_or_send({
                    "type": "bs_stomp_req",
                    "slot": p.slot,
                    "target": target,
                    "x": round(p.x, 3),
                    "y": round(p.y, 3),
                    "z": round(p.z, 3),
                })
            return
        pts = (BOSS_STOMP_POINTS + 1) if (target == "mini" and self.mini_active) else BOSS_STOMP_POINTS
        p.score += pts
        self.boss_hp = max(0, self.boss_hp - BOSS_STOMP_DAMAGE)
        self._refresh_boss_hud()
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "bs_stomp",
                "slot": p.slot,
                "target": target,
                "score": int(p.score),
                "boss_hp": int(self.boss_hp),
            })
        self._check_mini_summon()
        if self.boss_hp <= 0:
            self._trigger_finisher(p.slot)

    def _build_map_collision(self, mp: Entity) -> None:
        """Extract exact world-space floor triangles and stone wall segments directly from BossGameMapStomp.glb's Panda3D GeomNodes."""
        self._wall_segs.clear()
        self._floor_tris.clear()
        try:
            from panda3d.core import GeomVertexReader, GeomTriangles, NodePath
            root_np = NodePath(mp)
            from ursina import scene as _uscene
            # Walk every GeomNode inside the loaded GLB model
            for geom_np in mp.findAllMatches("**/+GeomNode"):
                gn = geom_np.node()
                mat = geom_np.getMat(_uscene)
                for gi in range(gn.getNumGeoms()):
                    geom = gn.getGeom(gi)
                    vdata = geom.getVertexData()
                    if not vdata.hasColumn("vertex"):
                        continue
                    vreader = GeomVertexReader(vdata, "vertex")
                    verts: list[tuple[float, float, float]] = []
                    while not vreader.isAtEnd():
                        pt = mat.xformPoint(vreader.getData3f())
                        verts.append((float(pt.x), float(pt.y), float(pt.z)))
                    for pi in range(geom.getNumPrimitives()):
                        prim = geom.getPrimitive(pi).decompose()
                        if not isinstance(prim, GeomTriangles):
                            continue
                        n_tris = prim.getNumPrimitives()
                        for ti in range(n_tris):
                            s = prim.getPrimitiveStart(ti)
                            i0 = prim.getVertex(s)
                            i1 = prim.getVertex(s + 1)
                            i2 = prim.getVertex(s + 2)
                            if i0 >= len(verts) or i1 >= len(verts) or i2 >= len(verts):
                                continue
                            pa, pb, pc = verts[i0], verts[i1], verts[i2]
                            ux, uy, uz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
                            vx, vy, vz = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
                            nx = uy * vz - uz * vy
                            ny = uz * vx - ux * vz
                            nz = ux * vy - uy * vx
                            nl = math.sqrt(nx * nx + ny * ny + nz * nz)
                            if nl < 1e-6:
                                continue
                            abs_ny = abs(ny / nl)
                            min_y = min(pa[1], pb[1], pc[1])
                            max_y = max(pa[1], pb[1], pc[1])
                            avg_y = (pa[1] + pb[1] + pc[1]) / 3.0
                            if abs_ny >= 0.65 and avg_y <= FLOOR_Y + 0.65:
                                self._floor_tris.append((pa, pb, pc))
                            elif abs_ny < 0.65 and max_y >= FLOOR_Y + 0.25:
                                # Keep horizontal-span edges of each wall triangle for exact 2D circle-vs-segment push-out
                                for ea, eb in ((pa, pb), (pb, pc), (pc, pa)):
                                    if math.hypot(eb[0] - ea[0], eb[2] - ea[2]) >= 0.08:
                                        self._wall_segs.append((
                                            ea[0], ea[2], eb[0], eb[2],
                                            min(ea[1], eb[1]), max(ea[1], eb[1]),
                                        ))
        except Exception:
            self._wall_segs.clear()
            self._floor_tris.clear()

        if self._floor_tris:
            xs = [v[0] for tri in self._floor_tris for v in tri]
            zs = [v[2] for tri in self._floor_tris for v in tri]
            # Tighten fallback bounds slightly inside the extracted floor extent
            self._arena_bounds = (
                max(-ARENA_HALF_X - 0.8, min(xs) + 0.35),
                min(ARENA_HALF_X + 0.8, max(xs) - 0.35),
                max(-ARENA_HALF_Z - 0.8, min(zs) + 0.35),
                min(ARENA_HALF_Z + 0.8, max(zs) - 0.35),
            )
        else:
            self._arena_bounds = (-ARENA_HALF_X, ARENA_HALF_X, -ARENA_HALF_Z, ARENA_HALF_Z)

    @staticmethod
    def _point_in_tri_y(
        px: float, pz: float,
        a: tuple[float, float, float],
        b: tuple[float, float, float],
        c: tuple[float, float, float],
    ) -> float | None:
        v0x, v0z = c[0] - a[0], c[2] - a[2]
        v1x, v1z = b[0] - a[0], b[2] - a[2]
        v2x, v2z = px - a[0], pz - a[2]
        dot00 = v0x * v0x + v0z * v0z
        dot01 = v0x * v1x + v0z * v1z
        dot02 = v0x * v2x + v0z * v2z
        dot11 = v1x * v1x + v1z * v1z
        dot12 = v1x * v2x + v1z * v2z
        denom = dot00 * dot11 - dot01 * dot01
        if abs(denom) < 1e-8:
            return None
        inv = 1.0 / denom
        u = (dot11 * dot02 - dot01 * dot12) * inv
        v = (dot00 * dot12 - dot01 * dot02) * inv
        eps = -0.02
        if u >= eps and v >= eps and (u + v) <= 1.0 - eps:
            return a[1] + u * (c[1] - a[1]) + v * (b[1] - a[1])
        return None

    def _sample_floor_y(self, x: float, z: float, ref_y: float = FLOOR_Y) -> float:
        best_y: float | None = None
        for a, b, c in self._floor_tris:
            y = self._point_in_tri_y(x, z, a, b, c)
            if y is not None:
                if best_y is None or abs(y - ref_y) < abs(best_y - ref_y):
                    best_y = y
        return best_y if best_y is not None else FLOOR_Y

    def _is_on_floor(self, x: float, z: float) -> bool:
        if not self._floor_tris:
            min_x, max_x, min_z, max_z = self._arena_bounds
            return min_x <= x <= max_x and min_z <= z <= max_z
        for a, b, c in self._floor_tris:
            if self._point_in_tri_y(x, z, a, b, c) is not None:
                return True
        return False

    def _push_out_of_walls(self, x: float, z: float, cur_y: float, radius: float) -> tuple[float, float, bool]:
        hit = False
        r2 = radius * radius
        for _ in range(3):
            pushed = False
            for ax, az, bx, bz, min_y, max_y in self._wall_segs:
                # Ignore segments far above or below actor body
                if max_y < cur_y + 0.10 or min_y > cur_y + 1.60:
                    continue
                abx, abz = bx - ax, bz - az
                ab_len2 = abx * abx + abz * abz
                if ab_len2 < 1e-8:
                    continue
                t = ((x - ax) * abx + (z - az) * abz) / ab_len2
                if t < 0.0:
                    t = 0.0
                elif t > 1.0:
                    t = 1.0
                cx = ax + abx * t
                cz = az + abz * t
                dx = x - cx
                dz = z - cz
                d2 = dx * dx + dz * dz
                if d2 < r2:
                    hit = True
                    pushed = True
                    d = math.sqrt(d2)
                    if d < 1e-5:
                        # Push back toward arena center (0, 0)
                        len_c = math.hypot(-x, -z) or 1.0
                        x += (-x / len_c) * (radius + 0.02)
                        z += (-z / len_c) * (radius + 0.02)
                    else:
                        push = (radius - d)
                        x += (dx / d) * push
                        z += (dz / d) * push
            if not pushed:
                break
        return x, z, hit

    def _resolve_map_move(
        self,
        cur_x: float,
        cur_z: float,
        target_x: float,
        target_z: float,
        cur_y: float,
        radius: float = PLAYER_COLL_RADIUS,
    ) -> tuple[float, float, bool]:
        """Move smoothly against extracted BossGameMapStomp.glb stone wall segments and floor bounds."""
        min_x, max_x, min_z, max_z = self._arena_bounds
        # Sub-step fast motion (like Snomba's dash) so nothing can ever tunnel through a wall
        total_dx = target_x - cur_x
        total_dz = target_z - cur_z
        total_dist = math.hypot(total_dx, total_dz)
        steps = max(1, int(math.ceil(total_dist / max(0.18, radius * 0.45))))
        nx, nz = cur_x, cur_z
        hit_wall = False
        sx = total_dx / steps
        sz = total_dz / steps

        for _ in range(steps):
            cand_x = nx + sx
            cand_z = nz + sz
            cand_x, cand_z, hw = self._push_out_of_walls(cand_x, cand_z, cur_y, radius)
            if hw:
                hit_wall = True
            # Also guarantee actor never leaves the grassy floor polygon
            if cand_x < min_x:
                cand_x = min_x
                hit_wall = True
            elif cand_x > max_x:
                cand_x = max_x
                hit_wall = True
            if cand_z < min_z:
                cand_z = min_z
                hit_wall = True
            elif cand_z > max_z:
                cand_z = max_z
                hit_wall = True
            if not self._is_on_floor(cand_x, cand_z):
                # Slide along single axis if diagonal step leaves the floor
                if self._is_on_floor(cand_x, nz):
                    cand_z = nz
                    hit_wall = True
                elif self._is_on_floor(nx, cand_z):
                    cand_x = nx
                    hit_wall = True
                else:
                    cand_x, cand_z = nx, nz
                    hit_wall = True
                    break
            nx, nz = cand_x, cand_z

        return nx, nz, hit_wall

    def _sync_boss_visual(self) -> None:
        if self.boss is not None:
            self.boss.x = self.boss_x
            self.boss.y = self.boss_y
            self.boss.z = self.boss_z
            self.boss.rotation_y = self.boss_ry
            bs = self.boss_base_scale
            if self.boss_atk_state == "windup":
                self.boss.root.scale = Vec3(bs.x * 1.12, bs.y * 0.84, bs.z * 1.12)
                try:
                    self.boss.root.setColorScale(1.28, 0.72, 0.68, 1.0)
                except Exception:
                    pass
            elif self.boss_atk_state == "dash":
                self.boss.root.scale = Vec3(bs.x * 0.92, bs.y * 1.05, bs.z * 1.18)
                try:
                    self.boss.root.setColorScale(1.22, 0.82, 0.76, 1.0)
                except Exception:
                    pass
            else:
                self.boss.root.scale = Vec3(bs.x, bs.y, bs.z)
                try:
                    self.boss.root.setColorScale(1.0, 1.0, 1.0, 1.0)
                except Exception:
                    pass
        if self.boss_shadow is not None:
            g_y = self._sample_floor_y(self.boss_x, self.boss_z, self.boss_y)
            self.boss_shadow.x = self.boss_x
            self.boss_shadow.y = g_y + 0.03
            self.boss_shadow.z = self.boss_z

    def _update_mini(self, dt: float) -> None:
        if not self.mini_active or self.mini is None or self.phase != "PLAY" or self.boss_hp <= 0:
            self._sync_mini_visual()
            return
        base_floor = self._sample_floor_y(self.mini_x, self.mini_z, self.mini_y) + 0.12
        if self.mini_atk_state == "idle":
            self.mini_wander_timer -= dt
            wdx = self.mini_wander_x - self.mini_x
            wdz = self.mini_wander_z - self.mini_z
            wdist = math.hypot(wdx, wdz)
            if self.mini_wander_timer <= 0.0 or wdist < 0.42:
                bx0, bx1, bz0, bz1 = self._arena_bounds
                self.mini_wander_x = random.uniform(bx0 + MINI_COLL_RADIUS, bx1 - MINI_COLL_RADIUS)
                self.mini_wander_z = random.uniform(bz0 + MINI_COLL_RADIUS, bz1 - MINI_COLL_RADIUS)
                self.mini_wander_timer = random.uniform(0.8, 1.5)
            else:
                nx_dir, nz_dir = wdx / wdist, wdz / wdist
                tx = self.mini_x + nx_dir * MINI_WANDER_SPEED * dt
                tz = self.mini_z + nz_dir * MINI_WANDER_SPEED * dt
                self.mini_x, self.mini_z, hit_w = self._resolve_map_move(
                    self.mini_x, self.mini_z, tx, tz, base_floor, MINI_COLL_RADIUS
                )
                if hit_w:
                    self.mini_wander_timer = 0.0
                target_ry = math.degrees(math.atan2(nx_dir, nz_dir)) + BOSS_FACE_YAW_OFFSET
                self.mini_ry = lerp_angle(self.mini_ry, target_ry, min(1.0, dt * 10.5))
                self.mini_wander_bob += dt
                self.mini_y = base_floor + abs(math.sin(self.mini_wander_bob * 9.0)) * 0.14

            self.mini_atk_timer -= dt
            if self.mini_atk_timer <= 0.0:
                target = random.choice(self.players) if self.players else None
                if target is not None:
                    dx = target.x - self.mini_x
                    dz = target.z - self.mini_z
                    d = math.hypot(dx, dz)
                    if d < 0.01:
                        ang = random.uniform(0.0, math.tau)
                        self.mini_dir_x, self.mini_dir_z = math.sin(ang), math.cos(ang)
                    else:
                        self.mini_dir_x, self.mini_dir_z = dx / d, dz / d
                else:
                    ang = random.uniform(0.0, math.tau)
                    self.mini_dir_x, self.mini_dir_z = math.sin(ang), math.cos(ang)
                self.mini_ry = math.degrees(math.atan2(self.mini_dir_x, self.mini_dir_z)) + BOSS_FACE_YAW_OFFSET
                self.mini_atk_state = "windup"
                self.mini_atk_timer = MINI_WINDUP_DUR
                self.mini_y = base_floor
        elif self.mini_atk_state == "windup":
            self.mini_atk_timer -= dt
            self.mini_y = base_floor
            tx = self.mini_x - self.mini_dir_x * MINI_PULLBACK_SPEED * dt
            tz = self.mini_z - self.mini_dir_z * MINI_PULLBACK_SPEED * dt
            self.mini_x, self.mini_z, _ = self._resolve_map_move(
                self.mini_x, self.mini_z, tx, tz, base_floor, MINI_COLL_RADIUS
            )
            if self.mini_atk_timer <= 0.0:
                self.mini_atk_state = "dash"
                self._play_sfx([SFX_SNOMBA_MINI_ATTACK], 0.85)
        elif self.mini_atk_state == "dash":
            self.mini_y = base_floor
            tx = self.mini_x + self.mini_dir_x * MINI_DASH_SPEED * dt
            tz = self.mini_z + self.mini_dir_z * MINI_DASH_SPEED * dt
            self.mini_x, self.mini_z, hit_wall = self._resolve_map_move(
                self.mini_x, self.mini_z, tx, tz, base_floor, MINI_COLL_RADIUS
            )
            for p in self.players:
                if p.invuln_timer > 0.0 or p.y >= self.mini_y + MINI_STOMP_HEIGHT_MIN:
                    continue
                dx = p.x - self.mini_x
                dz = p.z - self.mini_z
                dist = math.hypot(dx, dz)
                if dist <= MINI_HIT_RADIUS:
                    nx, nz = (-self.mini_dir_z, self.mini_dir_x) if dist < 1e-4 else (dx / dist, dz / dist)
                    kb_vx = nx * BOSS_KB_SPEED * 0.9
                    kb_vz = nz * BOSS_KB_SPEED * 0.9
                    p.score = max(0, p.score - BOSS_HIT_PENALTY)
                    self._apply_player_knockback(p, kb_vx, kb_vz, BOSS_KB_DUR * 0.85, BOSS_INVULN_DUR)
                    self._refresh_boss_hud()
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "bs_boss_hit",
                            "slot": p.slot,
                            "score": int(p.score),
                            "kb_vx": round(kb_vx, 3),
                            "kb_vz": round(kb_vz, 3),
                            "kb_dur": round(BOSS_KB_DUR * 0.85, 3),
                            "invuln": BOSS_INVULN_DUR,
                        })
            if self.mini_x <= -SAFETY_HALF_X + 0.1 or self.mini_x >= SAFETY_HALF_X - 0.1:
                hit_wall = True
            if self.mini_z <= -SAFETY_HALF_Z + 0.1 or self.mini_z >= SAFETY_HALF_Z - 0.1:
                hit_wall = True
            if hit_wall:
                self.mini_atk_state = "recover"
                self.mini_atk_timer = MINI_RECOVER_DUR
                self.mini_hurt_timer = MINI_RECOVER_DUR
                self.mini.play_anim("Hurt", loop=False, speed=1.35, force_restart=True)
                self._play_sfx([SFX_SNOMBA_MINI_HURT], 0.86)
        elif self.mini_atk_state == "recover":
            self.mini_y = base_floor
            self.mini_atk_timer -= dt
            if self.mini_atk_timer <= 0.0:
                self.mini_atk_state = "idle"
                self.mini_atk_timer = random.uniform(MINI_IDLE_MIN, MINI_IDLE_MAX)
                self.mini_wander_timer = 0.0
        self._sync_mini_visual()

    def _update_boss(self, dt: float) -> None:
        if self.boss is None or self.phase != "PLAY" or self.boss_hp <= 0:
            self._sync_boss_visual()
            return

        if net_manager.mode == "client":
            self.boss_x = lerp(self.boss_x, self.net_boss_tx, min(1.0, dt * 16.0))
            self.boss_y = lerp(self.boss_y, self.net_boss_ty, min(1.0, dt * 16.0))
            self.boss_z = lerp(self.boss_z, self.net_boss_tz, min(1.0, dt * 16.0))
            self.boss_ry = lerp_angle(self.boss_ry, self.net_boss_try, min(1.0, dt * 14.0))
            self._sync_boss_visual()
            if self.mini_active and self.mini is not None:
                self.mini_x = lerp(self.mini_x, self.net_mini_tx, min(1.0, dt * 18.0))
                self.mini_y = lerp(self.mini_y, self.net_mini_ty, min(1.0, dt * 18.0))
                self.mini_z = lerp(self.mini_z, self.net_mini_tz, min(1.0, dt * 18.0))
                self.mini_ry = lerp_angle(self.mini_ry, self.net_mini_try, min(1.0, dt * 16.0))
                self._sync_mini_visual()
            return

        # Host / singleplayer authoritative wander + slingshot wall-slam state machine
        base_floor = self._sample_floor_y(self.boss_x, self.boss_z, self.boss_y) + 0.12
        if self.boss_atk_state == "idle":
            # Patrol smoothly around the arena while idle
            self.boss_wander_timer -= dt
            wdx = self.boss_wander_x - self.boss_x
            wdz = self.boss_wander_z - self.boss_z
            wdist = math.hypot(wdx, wdz)
            if self.boss_wander_timer <= 0.0 or wdist < 0.45:
                bx0, bx1, bz0, bz1 = self._arena_bounds
                self.boss_wander_x = random.uniform(bx0 + BOSS_COLL_RADIUS, bx1 - BOSS_COLL_RADIUS)
                self.boss_wander_z = random.uniform(bz0 + BOSS_COLL_RADIUS, bz1 - BOSS_COLL_RADIUS)
                self.boss_wander_timer = random.uniform(1.1, 2.2)
            else:
                nx_dir, nz_dir = wdx / wdist, wdz / wdist
                tx = self.boss_x + nx_dir * BOSS_WANDER_SPEED * dt
                tz = self.boss_z + nz_dir * BOSS_WANDER_SPEED * dt
                self.boss_x, self.boss_z, hit_w = self._resolve_map_move(
                    self.boss_x, self.boss_z, tx, tz, base_floor, BOSS_COLL_RADIUS
                )
                if hit_w:
                    self.boss_wander_timer = 0.0
                target_ry = math.degrees(math.atan2(nx_dir, nz_dir)) + BOSS_FACE_YAW_OFFSET
                self.boss_ry = lerp_angle(self.boss_ry, target_ry, min(1.0, dt * 7.5))
                self.boss_wander_bob += dt
                self.boss_y = base_floor + abs(math.sin(self.boss_wander_bob * 6.5)) * 0.16

            self.boss_atk_timer -= dt
            if self.boss_atk_timer <= 0.0:
                target = random.choice(self.players) if self.players else None
                if target is not None:
                    dx = target.x - self.boss_x
                    dz = target.z - self.boss_z
                    d = math.hypot(dx, dz)
                    if d < 0.01:
                        ang = random.uniform(0.0, math.tau)
                        self.boss_dir_x, self.boss_dir_z = math.sin(ang), math.cos(ang)
                    else:
                        self.boss_dir_x, self.boss_dir_z = dx / d, dz / d
                else:
                    ang = random.uniform(0.0, math.tau)
                    self.boss_dir_x, self.boss_dir_z = math.sin(ang), math.cos(ang)
                self.boss_ry = math.degrees(math.atan2(self.boss_dir_x, self.boss_dir_z)) + BOSS_FACE_YAW_OFFSET
                self.boss_atk_state = "windup"
                self.boss_atk_timer = BOSS_WINDUP_DUR
                self.boss_y = base_floor
        elif self.boss_atk_state == "windup":
            self.boss_atk_timer -= dt
            self.boss_y = base_floor
            # Pull back opposite the launch direction as a clear telegraph
            tx = self.boss_x - self.boss_dir_x * BOSS_PULLBACK_SPEED * dt
            tz = self.boss_z - self.boss_dir_z * BOSS_PULLBACK_SPEED * dt
            self.boss_x, self.boss_z, _ = self._resolve_map_move(
                self.boss_x, self.boss_z, tx, tz, base_floor, BOSS_COLL_RADIUS
            )
            if self.boss_atk_timer <= 0.0:
                self.boss_atk_state = "dash"
                self._play_sfx([SFX_SNOMBA_ATTACK], 0.90)
        elif self.boss_atk_state == "dash":
            self.boss_y = base_floor
            tx = self.boss_x + self.boss_dir_x * BOSS_DASH_SPEED * dt
            tz = self.boss_z + self.boss_dir_z * BOSS_DASH_SPEED * dt
            self.boss_x, self.boss_z, hit_wall = self._resolve_map_move(
                self.boss_x, self.boss_z, tx, tz, base_floor, BOSS_COLL_RADIUS
            )
            # Check hit against grounded/low players during the slingshot dash
            for p in self.players:
                if p.invuln_timer > 0.0 or p.y >= self.boss_y + BOSS_STOMP_HEIGHT_MIN:
                    continue
                dx = p.x - self.boss_x
                dz = p.z - self.boss_z
                dist = math.hypot(dx, dz)
                if dist <= BOSS_HIT_RADIUS:
                    if dist < 1e-4:
                        nx, nz = -self.boss_dir_z, self.boss_dir_x
                    else:
                        nx, nz = dx / dist, dz / dist
                    kb_vx = nx * BOSS_KB_SPEED
                    kb_vz = nz * BOSS_KB_SPEED
                    p.score = max(0, p.score - BOSS_HIT_PENALTY)
                    self._apply_player_knockback(p, kb_vx, kb_vz, BOSS_KB_DUR, BOSS_INVULN_DUR)
                    self._refresh_boss_hud()
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "bs_boss_hit",
                            "slot": p.slot,
                            "score": int(p.score),
                            "kb_vx": round(kb_vx, 3),
                            "kb_vz": round(kb_vz, 3),
                            "kb_dur": BOSS_KB_DUR,
                            "invuln": BOSS_INVULN_DUR,
                        })
            if self.boss_x <= -SAFETY_HALF_X + 0.1 or self.boss_x >= SAFETY_HALF_X - 0.1:
                hit_wall = True
            if self.boss_z <= -SAFETY_HALF_Z + 0.1 or self.boss_z >= SAFETY_HALF_Z - 0.1:
                hit_wall = True
            if hit_wall:
                self.boss_atk_state = "recover"
                self.boss_atk_timer = BOSS_RECOVER_DUR
                self.boss_hurt_timer = BOSS_RECOVER_DUR
                self.boss.play_anim("Hurt", loop=False, speed=1.2, force_restart=True)
                self._play_sfx([SFX_SNOMBA_HURT], 0.95)
        elif self.boss_atk_state == "recover":
            self.boss_y = base_floor
            self.boss_atk_timer -= dt
            if self.boss_atk_timer <= 0.0:
                self.boss_atk_state = "idle"
                self.boss_atk_timer = random.uniform(BOSS_IDLE_MIN, BOSS_IDLE_MAX)
                self.boss_wander_timer = 0.0

        self._sync_boss_visual()
        self._update_mini(dt)

    def _clamp_arena(self, x: float, z: float, cur_y: float = FLOOR_Y, cur_x: float | None = None, cur_z: float | None = None) -> tuple[float, float]:
        if cur_x is not None and cur_z is not None:
            nx, nz, _ = self._resolve_map_move(cur_x, cur_z, x, z, cur_y, PLAYER_COLL_RADIUS)
        else:
            nx = max(-SAFETY_HALF_X, min(SAFETY_HALF_X, x))
            nz = max(-SAFETY_HALF_Z, min(SAFETY_HALF_Z, z))
        # Soft push out from boss body ONLY when near ground level so players can jump onto Snomba
        if cur_y < self.boss_y + BOSS_STOMP_HEIGHT_MIN:
            dx = nx - self.boss_x
            dz = nz - self.boss_z
            dist = math.hypot(dx, dz)
            min_d = 1.45
            if dist < min_d:
                if dist < 0.001:
                    dx, dz, dist = 0.0, -1.0, 1.0
                px = self.boss_x + (dx / dist) * min_d
                pz = self.boss_z + (dz / dist) * min_d
                nx, nz, _ = self._resolve_map_move(nx, nz, px, pz, cur_y, PLAYER_COLL_RADIUS)
        return nx, nz

    def _update_camera(self, dt: float) -> None:
        if self.players and self.phase not in ("GAME_OVER",):
            self._leader_crowns.update(
                [(p.slot, p.toad.root, 1.22, int(p.score)) for p in self.players],
                dt,
            )
        else:
            self._leader_crowns.hide_all()
        if self.phase == "INTRO":
            t = max(0.0, min(1.0, self.intro_t / INTRO_DUR))
            if t < 0.55:
                # Orbit/zoom close onto Snomba so the intro shows off the boss
                u = t / 0.55
                u = u * u * (3.0 - 2.0 * u)
                pos = lerp(CAM_INTRO_SIDE_POS, CAM_INTRO_CLOSE_POS, u)
                look = CAM_INTRO_CLOSE_LOOK
            else:
                # Smoothly zoom out to the resting Blender screenshot camera angle
                u = (t - 0.55) / 0.45
                u = u * u * (3.0 - 2.0 * u)
                pos = lerp(CAM_INTRO_CLOSE_POS, CAM_REST_POS, u)
                look = lerp(CAM_INTRO_CLOSE_LOOK, CAM_REST_LOOK, u)
            aim_camera_level(pos, look)
        else:
            cur_pos = lerp(camera.position, CAM_REST_POS, min(1.0, max(0.15, dt * 6.0)))
            aim_camera_level(cur_pos, CAM_REST_LOOK)

    def _handle_network(self) -> None:
        if net_manager.mode not in ("host", "client"):
            return
        msgs = net_manager.poll_messages()
        for m in msgs:
            mt = str(m.get("type", ""))
            if mt == "bs_ready" and net_manager.mode == "host":
                self._send_bs_init()
            elif mt == "bs_init" and net_manager.mode == "client":
                sc = {int(k): str(v) for k, v in (m.get("slot_chars") or {}).items()}
                if sc and sc != self._slot_chars_cache:
                    self._spawn_players(sc)
                if "intro_t" in m:
                    self.intro_t = float(m["intro_t"])
                if "countdown" in m:
                    self.countdown = float(m["countdown"])
                if "boss_hp" in m:
                    self.boss_hp = int(m["boss_hp"])
                    self._refresh_boss_hud()
                if "boss_x" in m:
                    self.boss_x = self.net_boss_tx = float(m["boss_x"])
                if "boss_y" in m:
                    self.boss_y = self.net_boss_ty = float(m["boss_y"])
                if "boss_z" in m:
                    self.boss_z = self.net_boss_tz = float(m["boss_z"])
                if "boss_ry" in m:
                    self.boss_ry = self.net_boss_try = float(m["boss_ry"])
                if "boss_atk_state" in m:
                    self.boss_atk_state = str(m["boss_atk_state"])
                if isinstance(m.get("lighting"), dict):
                    l_preset = str(m["lighting"].get("preset", "boss_arena"))
                    if l_preset != getattr(self, "_lighting_preset", ""):
                        clear_scene_lighting(self.lights)
                        self._lighting_preset = l_preset
                        self.lights = apply_scene_lighting(m["lighting"], shadows=True)
                ph = str(m.get("phase", self.phase))
                if ph in ("INTRO", "COUNTDOWN", "PLAY"):
                    self.phase = ph
            elif mt == "bs_state" and net_manager.mode == "client":
                new_ph = str(m.get("phase", self.phase))
                if new_ph == "PLAY" and self.phase != "PLAY":
                    self._start_music()
                    self.start_preset.play_start(hold_duration=0.72)
                    if self.phase_text:
                        self.phase_text.text = ""
                self.phase = new_ph
                if "intro_t" in m:
                    self.intro_t = float(m["intro_t"])
                if "countdown" in m:
                    self.countdown = float(m["countdown"])
                if "boss_hp" in m:
                    self.boss_hp = int(m["boss_hp"])
                if "boss_x" in m:
                    self.net_boss_tx = float(m["boss_x"])
                if "boss_y" in m:
                    self.net_boss_ty = float(m["boss_y"])
                if "boss_z" in m:
                    self.net_boss_tz = float(m["boss_z"])
                if "boss_ry" in m:
                    self.net_boss_try = float(m["boss_ry"])
                if "boss_atk_state" in m:
                    new_bs = str(m["boss_atk_state"])
                    if new_bs == "recover" and self.boss_atk_state != "recover" and self.boss is not None:
                        self.boss_hurt_timer = BOSS_RECOVER_DUR
                        self.boss.play_anim("Hurt", loop=False, speed=1.2, force_restart=True)
                        self._play_sfx([SFX_SNOMBA_HURT], 0.95)
                    elif new_bs == "dash" and self.boss_atk_state != "dash":
                        self._play_sfx([SFX_SNOMBA_ATTACK], 0.90)
                    self.boss_atk_state = new_bs
                if m.get("mini_active"):
                    if not self.mini_active:
                        self._spawn_mini(float(m.get("mini_x", 0.0)), float(m.get("mini_z", 0.0)))
                    if "mini_x" in m:
                        self.net_mini_tx = float(m["mini_x"])
                    if "mini_y" in m:
                        self.net_mini_ty = float(m["mini_y"])
                    if "mini_z" in m:
                        self.net_mini_tz = float(m["mini_z"])
                    if "mini_ry" in m:
                        self.net_mini_try = float(m["mini_ry"])
                    if "mini_atk_state" in m:
                        new_ms = str(m["mini_atk_state"])
                        if new_ms == "recover" and self.mini_atk_state != "recover" and self.mini is not None:
                            self.mini_hurt_timer = MINI_RECOVER_DUR
                            self.mini.play_anim("Hurt", loop=False, speed=1.35, force_restart=True)
                            self._play_sfx([SFX_SNOMBA_MINI_HURT], 0.86)
                        elif new_ms == "dash" and self.mini_atk_state != "dash":
                            self._play_sfx([SFX_SNOMBA_MINI_ATTACK], 0.85)
                        self.mini_atk_state = new_ms
                for ps in m.get("players", []):
                    p = next((x for x in self.players if x.slot == int(ps["slot"])), None)
                    if p is None or p.role == "Human":
                        continue
                    p.net_tx = float(ps["x"])
                    p.net_ty = float(ps.get("y", FLOOR_Y))
                    p.net_tz = float(ps["z"])
                    p.net_try = float(ps["ry"])
                    if "vy" in ps:
                        p.vy = float(ps["vy"])
                    if "grounded" in ps:
                        p.grounded = bool(ps["grounded"])
                    p.score = int(ps.get("score", p.score))
                self._refresh_boss_hud()
            elif mt == "bs_boss_hit" and net_manager.mode == "client":
                p = next((x for x in self.players if x.slot == int(m.get("slot", 0))), None)
                if p is not None:
                    p.score = int(m.get("score", max(0, p.score - BOSS_HIT_PENALTY)))
                    self._apply_player_knockback(
                        p,
                        float(m.get("kb_vx", 0.0)),
                        float(m.get("kb_vz", 0.0)),
                        float(m.get("kb_dur", BOSS_KB_DUR)),
                        float(m.get("invuln", BOSS_INVULN_DUR)),
                    )
                    self._refresh_boss_hud()
            elif mt == "bs_pvp_hit" and net_manager.mode == "client":
                p = next((x for x in self.players if x.slot == int(m.get("slot", 0))), None)
                if p is not None:
                    if "x" in m:
                        p.x = p.net_tx = float(m["x"])
                    if "z" in m:
                        p.z = p.net_tz = float(m["z"])
                    self._apply_player_knockback(
                        p,
                        float(m.get("kb_vx", 0.0)),
                        float(m.get("kb_vz", 0.0)),
                        float(m.get("kb_dur", PVP_KB_DUR)),
                        float(m.get("invuln", PVP_INVULN_DUR)),
                    )
            elif mt == "bs_finisher" and net_manager.mode == "client":
                sc_map = m.get("scores") or {}
                for p in self.players:
                    if str(p.slot) in sc_map:
                        p.score = int(sc_map[str(p.slot)])
                self._trigger_finisher(int(m.get("finisher_slot", 1)), from_net=True)
            elif mt == "bs_finish" and net_manager.mode == "client":
                sc_map = m.get("scores") or {}
                for p in self.players:
                    if str(p.slot) in sc_map:
                        p.score = int(sc_map[str(p.slot)])
                self._trigger_finish(from_net=True)
            elif mt == "bs_move" and net_manager.mode == "host":
                p = next((x for x in self.players if x.slot == int(m.get("slot", 0))), None)
                if p is not None and p.role == "Remote":
                    p.net_tx = float(m.get("x", p.x))
                    p.net_ty = float(m.get("y", p.y))
                    p.net_tz = float(m.get("z", p.z))
                    p.net_try = float(m.get("ry", p.ry))
                    if "vy" in m:
                        p.vy = float(m["vy"])
                    if "grounded" in m:
                        p.grounded = bool(m["grounded"])
            elif mt == "bs_jump":
                p = next((x for x in self.players if x.slot == int(m.get("slot", 0))), None)
                if p is not None and p.role != "Human":
                    p.x = p.net_tx = float(m.get("x", p.x))
                    p.y = p.net_ty = float(m.get("y", p.y))
                    p.z = p.net_tz = float(m.get("z", p.z))
                    self._trigger_jump(p, from_net=True)
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send(m)
            elif mt == "bs_stomp_req" and net_manager.mode == "host":
                p = next((x for x in self.players if x.slot == int(m.get("slot", 0))), None)
                if (
                    p is not None
                    and p.role == "Remote"
                    and self.phase == "PLAY"
                    and self.boss_hp > 0
                    and p.stomp_cd <= 0.0
                ):
                    sx = float(m.get("x", p.net_tx))
                    sy = float(m.get("y", p.net_ty))
                    sz = float(m.get("z", p.net_tz))
                    tgt = str(m.get("target", "boss"))
                    if tgt == "mini" and self.mini_active:
                        mdist = math.hypot(sx - self.mini_x, sz - self.mini_z)
                        if (
                            mdist <= MINI_STOMP_RADIUS + 0.85
                            and sy >= self.mini_y + MINI_STOMP_HEIGHT_MIN - 0.35
                            and sy <= self.mini_y + 2.8
                        ):
                            p.x = p.net_tx = sx
                            p.y = p.net_ty = sy
                            p.z = p.net_tz = sz
                            self._trigger_stomp(p, target="mini")
                    else:
                        bdist = math.hypot(sx - self.boss_x, sz - self.boss_z)
                        if (
                            bdist <= BOSS_STOMP_RADIUS + 0.85
                            and sy >= self.boss_y + BOSS_STOMP_HEIGHT_MIN - 0.35
                            and sy <= self.boss_y + 3.4
                        ):
                            p.x = p.net_tx = sx
                            p.y = p.net_ty = sy
                            p.z = p.net_tz = sz
                            self._trigger_stomp(p, target="boss")
            elif mt == "bs_stomp" and net_manager.mode == "client":
                p = next((x for x in self.players if x.slot == int(m.get("slot", 0))), None)
                if p is not None:
                    if p.role == "Human" and p.stomp_cd > 0.0:
                        # Local client already bounced optimistically; just confirm authoritative score & HP
                        p.score = int(m.get("score", p.score))
                        self.boss_hp = max(0, int(m.get("boss_hp", self.boss_hp)))
                        self._refresh_boss_hud()
                    else:
                        self._trigger_stomp(
                            p,
                            target=str(m.get("target", "boss")),
                            from_net=True,
                            new_score=int(m.get("score", p.score)),
                            new_hp=int(m.get("boss_hp", self.boss_hp)),
                        )
            elif mt == "bs_action":
                sl = int(m.get("slot", 0))
                p = next((x for x in self.players if x.slot == sl), None)
                if p is not None and p.slot != int(net_manager.local_slot or 1):
                    p.x = p.net_tx = float(m.get("x", p.x))
                    p.y = p.net_ty = float(m.get("y", p.y))
                    p.z = p.net_tz = float(m.get("z", p.z))
                    p.ry = p.net_try = float(m.get("ry", p.ry))
                    self._trigger_action(p, str(m.get("action", "punch")), from_net=True)
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send(m)
            elif mt == "phase" and net_manager.mode == "client":
                ph = str(m.get("phase", ""))
                if ph == "EXIT":
                    ResultsScreenPreset.handle_client_exit(self.manager, m)
                    return
                elif ph == "EXIT_MG_SELECT":
                    ResultsScreenPreset.handle_client_exit_to_mg_select(self.manager, m)
                    return
                elif ph == "EXIT_LOBBY":
                    state.skip_title_to_lobby = False
                    net_manager.reset()
                    self.manager.change_scene("TitletoGame")
                    return
                elif ph == "REPLAY":
                    self.manager.change_scene("BossStomp")
                    return
                elif ph == "FINISH":
                    self._trigger_finish(from_net=True)
                    return
                elif ph == "NEXT":
                    setattr(state, "scramble_boss_winner_slots", [int(s) for s in (m.get("winner_slots") or [])])
                    setattr(state, "scramble_return_mode", "boss_mg")
                    setattr(state, "scramble_return_from_duel", True)
                    state.scramble_duel_active = False
                    state.scramble_duel_participants = []
                    setattr(state, "scramble_party_mg_active", False)
                    self.manager.change_scene("ScrambledGames")
                    return

    def _show_results(self) -> None:
        self.phase = "GAME_OVER"
        self.start_preset.clear()
        ranked = sorted(self.players, key=lambda p: (-p.score, p.slot))
        max_sc = ranked[0].score if ranked else 0
        winner_slots = [p.slot for p in ranked if p.score == max_sc]
        setattr(state, "scramble_boss_winner_slots", winner_slots)
        for hud_ent in (
            self.hp_bar_frame,
            self.hp_bar_bg,
            self.hp_bar_fill,
            self.hp_bar_label,
            self.score_hud_text,
            self.boss_label_text,
            self.controls_text,
            self.phase_text,
        ):
            if hud_ent is not None:
                hud_ent.visible = False
        entries = [
            ResultEntry(
                slot=p.slot,
                char_key=p.char_key,
                role=p.role,
                place=(1 if p.score == max_sc else i + 1),
                is_team_winner=False,
            )
            for i, p in enumerate(ranked)
        ]
        is_party = bool(getattr(state, "scramble_party_mg_active", False) or getattr(state, "scramble_duel_active", False))
        self.results_preset.show(
            entries,
            finish_graphic=self.finish_graphic,
            is_team_mode=False,
            is_party_mode=is_party,
            backdrop_alpha=1.0,
            on_play_sfx=self._play_sfx,
            isolated_layer=True,
        )

    def _update_players(self, dt: float, inp: Any) -> None:
        for p in self.players:
            p.toad.update_anim_loop(dt)
            if p.invuln_timer > 0.0:
                p.invuln_timer = max(0.0, p.invuln_timer - dt)
            if p.stomp_cd > 0.0:
                p.stomp_cd = max(0.0, p.stomp_cd - dt)

            if p.kb_timer > 0.0:
                p.kb_timer = max(0.0, p.kb_timer - dt)
                p.x, p.z = self._clamp_arena(p.x + p.kb_vx * dt, p.z + p.kb_vz * dt, p.y, p.x, p.z)
                p.kb_vx *= max(0.0, 1.0 - dt * 5.0)
                p.kb_vz *= max(0.0, 1.0 - dt * 5.0)
                if p.kb_timer <= 0.0:
                    p.kb_vx = 0.0
                    p.kb_vz = 0.0
                    p.toad.play_anim("IdleRest", loop=True, speed=1.0)

            elif p.action_timer > 0.0:
                p.action_timer = max(0.0, p.action_timer - dt)
                if p.action_kind == "kick":
                    fwd_x = math.sin(math.radians(p.ry - TOAD_FACE_YAW_OFFSET))
                    fwd_z = math.cos(math.radians(p.ry - TOAD_FACE_YAW_OFFSET))
                    p.x, p.z = self._clamp_arena(p.x + fwd_x * 2.2 * dt, p.z + fwd_z * 2.2 * dt, p.y, p.x, p.z)
                if p.action_timer <= 0.0:
                    p.action_kind = ""
                    if p.grounded:
                        p.toad.play_anim("IdleRest", loop=True, speed=1.0)

            elif self.phase == "PLAY":
                if p.role == "Human":
                    mx, mz = inp.get_move_vector(1)
                    if abs(mx) < 0.05 and abs(mz) < 0.05:
                        if held_keys["a"] or held_keys["left arrow"] or inp.button_pressed(1, "Left"):
                            mx -= 1.0
                        if held_keys["d"] or held_keys["right arrow"] or inp.button_pressed(1, "Right"):
                            mx += 1.0
                        if held_keys["w"] or held_keys["up arrow"] or inp.button_pressed(1, "Up"):
                            mz += 1.0
                        if held_keys["s"] or held_keys["down arrow"] or inp.button_pressed(1, "Down"):
                            mz -= 1.0
                    mag = math.hypot(mx, mz)
                    if mag > 0.1:
                        mx /= max(1.0, mag)
                        mz /= max(1.0, mag)
                        p.x, p.z = self._clamp_arena(
                            p.x + mx * MOVE_SPEED * dt,
                            p.z + mz * MOVE_SPEED * dt,
                            p.y, p.x, p.z,
                        )
                        target_ry = math.degrees(math.atan2(mx, mz)) + TOAD_FACE_YAW_OFFSET
                        p.ry = lerp_angle(p.ry, target_ry, min(1.0, dt * 14.0))
                        if p.grounded:
                            p.toad.play_anim("Walking", loop=True, speed=1.35)
                    elif p.grounded:
                        p.toad.play_anim("IdleRest", loop=True, speed=1.0)

                    # A / Space = Jump, B / Shift = Attack
                    if inp.button_just_pressed(1, "A"):
                        self._trigger_jump(p)
                    elif inp.button_just_pressed(1, "B"):
                        self._trigger_action(p, "punch")

                elif p.role == "CPU" and net_manager.mode != "client":
                    p.ai_timer -= dt
                    dx = self.boss_x - p.x
                    dz = self.boss_z - p.z
                    dist = math.hypot(dx, dz)
                    if p.ai_timer <= 0.0:
                        if dist <= 2.6 and p.grounded and random.random() < 0.45:
                            p.ry = math.degrees(math.atan2(dx, dz)) + TOAD_FACE_YAW_OFFSET
                            if dist > 0.05:
                                p.ai_dir_x, p.ai_dir_z = dx / dist, dz / dist
                            self._trigger_jump(p)
                            p.ai_timer = random.uniform(0.65, 1.25)
                        elif dist <= ATTACK_RANGE * 0.92 and random.random() < 0.65:
                            p.ry = math.degrees(math.atan2(dx, dz)) + TOAD_FACE_YAW_OFFSET
                            self._trigger_action(p, "punch")
                            p.ai_timer = random.uniform(0.55, 1.15)
                        else:
                            ang = math.atan2(dx, dz) + random.uniform(-0.55, 0.55)
                            p.ai_dir_x, p.ai_dir_z = math.sin(ang), math.cos(ang)
                            p.ai_timer = random.uniform(0.45, 0.95)
                    if p.action_timer <= 0.0 and (dist > 1.55 or not p.grounded):
                        p.x, p.z = self._clamp_arena(
                            p.x + p.ai_dir_x * (MOVE_SPEED * 0.78) * dt,
                            p.z + p.ai_dir_z * (MOVE_SPEED * 0.78) * dt,
                            p.y, p.x, p.z,
                        )
                        target_ry = math.degrees(math.atan2(p.ai_dir_x, p.ai_dir_z)) + TOAD_FACE_YAW_OFFSET
                        p.ry = lerp_angle(p.ry, target_ry, min(1.0, dt * 10.0))
                        if p.grounded:
                            p.toad.play_anim("Walking", loop=True, speed=1.2)
                    elif p.action_timer <= 0.0 and p.grounded:
                        p.toad.play_anim("IdleRest", loop=True, speed=1.0)
                else:
                    # Remote synced player smoothing + walk/idle animation sync
                    old_rx, old_rz = p.x, p.z
                    p.x = lerp(p.x, p.net_tx, min(1.0, dt * 14.0))
                    p.y = lerp(p.y, p.net_ty, min(1.0, dt * 14.0))
                    p.z = lerp(p.z, p.net_tz, min(1.0, dt * 14.0))
                    p.ry = lerp_angle(p.ry, p.net_try, min(1.0, dt * 14.0))
                    if p.action_timer <= 0.0 and p.kb_timer <= 0.0 and p.grounded:
                        rmove = math.hypot(p.x - old_rx, p.z - old_rz) / max(1e-4, dt)
                        if rmove > 0.35:
                            p.toad.play_anim("Walking", loop=True, speed=1.2)
                        else:
                            p.toad.play_anim("IdleRest", loop=True, speed=1.0)

            # Vertical jump physics & real mesh floor grounding (for local / host-sim players)
            floor_y = self._sample_floor_y(p.x, p.z, p.y)
            if p.role != "Remote":
                if not p.grounded or p.y > floor_y + 0.02:
                    p.vy -= GRAVITY * dt
                    p.y += p.vy * dt
                    # Boss Stomp detection while falling onto Snomba!
                    if (
                        self.phase == "PLAY"
                        and (net_manager.mode != "client" or p.role == "Human")
                        and self.boss_hp > 0
                        and p.stomp_cd <= 0.0
                        and p.vy <= 0.0
                    ):
                        stomped = False
                        if self.mini_active:
                            mdist = math.hypot(p.x - self.mini_x, p.z - self.mini_z)
                            if mdist <= MINI_STOMP_RADIUS and p.y >= self.mini_y + MINI_STOMP_HEIGHT_MIN and p.y <= self.mini_y + 2.35:
                                self._trigger_stomp(p, target="mini")
                                stomped = True
                        if not stomped:
                            bdist = math.hypot(p.x - self.boss_x, p.z - self.boss_z)
                            if bdist <= BOSS_STOMP_RADIUS and p.y >= self.boss_y + BOSS_STOMP_HEIGHT_MIN and p.y <= self.boss_y + 2.85:
                                self._trigger_stomp(p, target="boss")
                    if p.y <= floor_y:
                        p.y = floor_y
                        p.vy = 0.0
                        p.grounded = True
                        if p.action_timer <= 0.0 and p.kb_timer <= 0.0:
                            p.toad.play_anim("IdleRest", loop=True, speed=1.0)
                else:
                    p.y = floor_y
                    p.vy = 0.0

            p.toad.x = p.x
            p.toad.y = p.y
            p.toad.z = p.z
            p.toad.rotation_y = p.ry
            if p.shadow is not None:
                p.shadow.x, p.shadow.y, p.shadow.z = p.x, floor_y + 0.03, p.z
                h_above = max(0.0, p.y - floor_y)
                sh_s = max(0.42, 0.84 - h_above * 0.14)
                p.shadow.scale = (sh_s, sh_s, 1.0)

        # Prevent any two grounded players from clipping inside each other
        if self.phase == "PLAY" and len(self.players) >= 2:
            separate_circle_actors(self.players, min_dist=PLAYER_MIN_SEP, clamp_fn=lambda ax, az: self._clamp_arena(ax, az))
            for p in self.players:
                fy = self._sample_floor_y(p.x, p.z, p.y)
                p.toad.x = p.x
                p.toad.y = p.y
                p.toad.z = p.z
                if p.shadow is not None:
                    p.shadow.x, p.shadow.y, p.shadow.z = p.x, fy + 0.03, p.z

    def update(self, dt: float) -> None:
        super().update(dt)
        if self.manager.current is not self:
            return
        dt = min(dt, 0.05)
        inp = self.manager.input

        # Escape / Start / Back is now handled by the global PauseMenuPreset (no instant exit).

        if net_manager.mode == "client" and self.phase == "INTRO":
            self._client_ready_acc += dt
            if self._client_ready_acc >= 0.4:
                self._client_ready_acc = 0.0
                net_manager.broadcast_or_send({"type": "bs_ready"})

        if self._punch_ring_t > 0.0 and self.punch_ring is not None:
            self._punch_ring_t = max(0.0, self._punch_ring_t - dt)
            self.punch_ring.scale = lerp(self.punch_ring.scale_x, 1.18, min(1.0, dt * 16.0))
            if self._punch_ring_t <= 0.0:
                self.punch_ring.visible = False
        self._handle_network()

        if self.boss is not None:
            self.boss.update_anim_loop(dt)
            if self.boss_hurt_timer > 0.0:
                self.boss_hurt_timer -= dt
                if self.boss_hurt_timer <= 0.0:
                    self.boss.play_anim("Idle", loop=True, speed=1.0)
        if self.mini is not None and self.mini_active:
            self.mini.update_anim_loop(dt)
            if self.mini_hurt_timer > 0.0:
                self.mini_hurt_timer = max(0.0, self.mini_hurt_timer - dt)
                if self.mini_hurt_timer <= 0.0:
                    self.mini.play_anim("Idle", loop=True, speed=1.18)

        if self.phase == "INTRO":
            self.intro_t += dt
            self._update_camera(dt)
            if self.intro_t >= INTRO_DUR and net_manager.mode != "client":
                self.phase = "COUNTDOWN"
                self.countdown = COUNTDOWN_DUR
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({
                        "type": "bs_state",
                        "phase": self.phase,
                        "intro_t": self.intro_t,
                        "countdown": self.countdown,
                        "players": [],
                    })
            return

        if self.phase == "COUNTDOWN":
            self._update_camera(dt)
            new_rem, sec_changed, finished = self.start_preset.tick_countdown(dt, self.countdown)
            self.countdown = new_rem
            if net_manager.mode != "client":
                if finished:
                    self.phase = "PLAY"
                    self.play_time = 0.0
                    self._start_music()
                    self.start_preset.play_start(hold_duration=0.72)
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "bs_state",
                            "phase": self.phase,
                            "countdown": 0.0,
                            "players": [],
                        })
                elif net_manager.mode == "host" and sec_changed:
                    net_manager.broadcast_or_send({
                        "type": "bs_state",
                        "phase": self.phase,
                        "countdown": self.countdown,
                        "players": [],
                    })
            return

        if self.phase == "PLAY":
            self.play_time += dt
            self._update_camera(dt)
            self._update_boss(dt)
            self._update_players(dt, inp)

            self._net_send_acc += dt
            if self._net_send_acc >= 0.05:
                self._net_send_acc = 0.0
                if net_manager.mode == "host":
                    bs_msg = {
                        "type": "bs_state",
                        "phase": self.phase,
                        "boss_hp": self.boss_hp,
                        "boss_x": round(self.boss_x, 3),
                        "boss_y": round(self.boss_y, 3),
                        "boss_z": round(self.boss_z, 3),
                        "boss_ry": round(self.boss_ry, 1),
                        "boss_atk_state": self.boss_atk_state,
                        "mini_active": bool(self.mini_active),
                        "players": [
                            {
                                "slot": p.slot,
                                "x": round(p.x, 3),
                                "y": round(p.y, 3),
                                "z": round(p.z, 3),
                                "ry": round(p.ry, 1),
                                "vy": round(p.vy, 3),
                                "grounded": bool(p.grounded),
                                "score": p.score,
                            }
                            for p in self.players
                        ],
                    }
                    if self.mini_active:
                        bs_msg["mini_x"] = round(self.mini_x, 3)
                        bs_msg["mini_y"] = round(self.mini_y, 3)
                        bs_msg["mini_z"] = round(self.mini_z, 3)
                        bs_msg["mini_ry"] = round(self.mini_ry, 1)
                        bs_msg["mini_atk_state"] = self.mini_atk_state
                    net_manager.broadcast_or_send(bs_msg)
                elif net_manager.mode == "client":
                    loc = next((p for p in self.players if p.role == "Human"), None)
                    if loc is not None:
                        net_manager.broadcast_or_send({
                            "type": "bs_move",
                            "slot": loc.slot,
                            "x": round(loc.x, 3),
                            "y": round(loc.y, 3),
                            "z": round(loc.z, 3),
                            "ry": round(loc.ry, 1),
                            "vy": round(loc.vy, 3),
                            "grounded": bool(loc.grounded),
                        })
            return

        if self.phase == "FINISHER":
            self.finisher_timer -= dt
            elapsed = max(0.0, FINISHER_DUR - self.finisher_timer)
            u = max(0.0, min(1.0, elapsed / FINISHER_DUR))
            # Wall-safe slow-mo orbit/zoom: clamps strictly inside arena bounds & >= 6.8 units from boss
            bx0, bx1, bz0, bz1 = self._arena_bounds
            pad = 1.6
            ang = math.radians(elapsed * 10.0)
            cam_dist = lerp(11.5, 7.6, u * u * (3.0 - 2.0 * u))
            raw_x = self.boss_x + math.sin(ang) * cam_dist
            raw_z = self.boss_z - math.cos(ang) * cam_dist
            safe_x = max(bx0 + pad, min(bx1 - pad, raw_x))
            safe_z = max(bz0 + pad, min(bz1 - pad, raw_z))
            target_pos = Vec3(safe_x, self.boss_y + 4.4, safe_z)
            target_look = Vec3(self.boss_x, self.boss_y + 1.15, self.boss_z)
            cam_pos = lerp(camera.position, target_pos, min(1.0, dt * 2.2))
            aim_camera_level(cam_pos, target_look)
            # Slow-motion gravity so players who stomped Snomba gracefully drift to the ground instead of freezing mid-air
            slow_dt = dt * 0.25
            for _pl in self.players:
                try:
                    fy = self._sample_floor_y(_pl.x, _pl.z)
                    if not _pl.grounded or _pl.y > fy + 0.02:
                        _pl.vy -= GRAVITY * slow_dt
                        _pl.y += _pl.vy * slow_dt
                        if _pl.y <= fy:
                            _pl.y = fy
                            _pl.vy = 0.0
                            _pl.grounded = True
                        _pl.toad.root.y = _pl.y
                        if _pl.shadow is not None:
                            _pl.shadow.position = (_pl.x, fy + 0.03, _pl.z)
                except Exception:
                    pass
            if self._finisher_banner is not None:
                _ps = 1.0 + math.sin(elapsed * 5.0) * 0.045
                self._finisher_banner.scale = (0.66 * _ps, (0.66 / 2.884) * _ps)
            if self.boss is not None:
                self.boss.root.rotation_y = self.boss_ry + math.sin(elapsed * 4.2) * 18.0
            if self.finisher_timer <= 0.0:
                if self._finisher_banner is not None:
                    self._finisher_banner.enabled = False
                # Restore normal animation playback rate before FINISH
                try:
                    if self.boss is not None and self.boss.actor is not None:
                        self.boss.actor.setPlayRate(1.0, self.boss.current_anim or "IdleRest")
                except Exception:
                    pass
                for _pl in self.players:
                    try:
                        if _pl.toad is not None and _pl.toad.actor is not None:
                            _pl.toad.actor.setPlayRate(1.0, _pl.toad.current_anim or "IdleRest")
                    except Exception:
                        pass
                if net_manager.mode != "client":
                    self._trigger_finish()
            return

        if self.phase == "FINISH":
            self.finish_timer -= dt
            # Synced boss death animation: spin slowly and shrink down
            elapsed = max(0.0, FINISH_PAUSE_SECONDS - self.finish_timer)
            t = max(0.0, min(1.0, elapsed / 1.85))
            shrink = max(0.0, 1.0 - t)
            self.boss_ry += 155.0 * dt
            if self.boss is not None:
                self.boss.rotation_y = self.boss_ry
                base_s = self.boss_base_scale
                if shrink <= 0.02:
                    self.boss.root.visible = False
                else:
                    self.boss.root.scale = Vec3(base_s.x * shrink, base_s.y * shrink, base_s.z * shrink)
            if self.boss_shadow is not None:
                if shrink <= 0.02:
                    self.boss_shadow.visible = False
                else:
                    sh_s = BOSS_SHADOW_SCALE * shrink
                    self.boss_shadow.scale = (sh_s, sh_s, 1.0)
            if self.mini is not None and self.mini_active:
                self.mini_ry += 220.0 * dt
                self.mini.rotation_y = self.mini_ry
                ms = self.mini_base_scale
                if shrink <= 0.02:
                    self.mini.root.visible = False
                else:
                    self.mini.root.scale = Vec3(ms.x * shrink, ms.y * shrink, ms.z * shrink)
            if self.mini_shadow is not None and self.mini_active:
                if shrink <= 0.02:
                    self.mini_shadow.visible = False
                else:
                    msh_s = MINI_SHADOW_SCALE * shrink
                    self.mini_shadow.scale = (msh_s, msh_s, 1.0)
            if self.finish_timer <= 0.0:
                self._show_results()
            return

        if self.phase == "GAME_OVER":
            clicked = self.results_preset.update(dt, inp)
            if clicked == "NEXT" and net_manager.mode != "client":
                def _do_next() -> None:
                    w_slots = list(getattr(state, "scramble_boss_winner_slots", []))
                    setattr(state, "scramble_return_mode", "boss_mg")
                    setattr(state, "scramble_return_from_duel", True)
                    state.scramble_duel_active = False
                    state.scramble_duel_participants = []
                    setattr(state, "scramble_party_mg_active", False)
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "phase",
                            "phase": "NEXT",
                            "return_mode": "boss_mg",
                            "winner_slots": w_slots,
                        })
                        import time as _t
                        _t.sleep(0.05)
                    self.manager.change_scene("ScrambledGames")
                self.results_preset.run_with_fade_out(_do_next)
                return
            if clicked == "REPLAY" and net_manager.mode != "client":
                def _do_replay() -> None:
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "phase", "phase": "REPLAY"})
                        import time as _t
                        _t.sleep(0.05)
                    self.manager.change_scene("BossStomp")
                self.results_preset.run_with_fade_out(_do_replay)
            elif clicked == "RETURN_MG" and net_manager.mode != "client":
                self.results_preset.run_with_fade_out(lambda: ResultsScreenPreset.exit_to_minigame_select(self.manager))
            elif clicked == "EXIT" and net_manager.mode != "client":
                self.results_preset.run_with_fade_out(lambda: ResultsScreenPreset.exit_to_mode_select(self.manager))
            elif clicked == "EXIT_LOBBY":
                def _do_exit_lobby() -> None:
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "phase", "phase": "EXIT_LOBBY"})
                        import time as _t; _t.sleep(0.05)
                    state.skip_title_to_lobby = False
                    net_manager.reset()
                    self.manager.change_scene("TitletoGame")
                self.results_preset.run_with_fade_out(_do_exit_lobby)
