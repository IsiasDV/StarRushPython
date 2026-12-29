"""Musical-chairs Mushroom Platform Minigame ('You win some..' / TestPointsGame01).

Includes:
  - 4 distinct Toad racers (Red, Blue, Green, Yellow — never duplicates)
  - Smart CPU bots that jump cleanly across gaps + punch knockback (B / F / Shift / X)
  - Safe GET READY countdown pinned flush on top of mushrooms
  - Mario Party 9-style translucent results podium (1st on left -> 2nd, 3rd, 4th) with
    real 3D Toad models, rank labels, and glossy REPLAY / EXIT buttons
  - TCP multiplayer sync when launched via Multiplayer Lobby
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any

from ursina import Entity, Text, Audio, window, camera, color, mouse, Vec3, lerp, destroy, scene
from ursina.shaders import unlit_shader

from scenes.base import BaseScene
from state import state
from settings import settings
from network import net_manager, mp_log
from results_screen import ResultsScreenPreset, ResultEntry
from start_sequence import StartSequencePreset
from model_utils import (
    LeaderCrownTracker,
    fit_glb_to_size,
    AnimatedToad,
    apply_scene_color_grade,
    create_blob_shadow,
    separate_circle_actors,
    setup_scene_lighting,
    scroll_model_uv,
    enable_model_uv_scroll,
    TOAD_EYE_OPEN,
    TOAD_EYE_HAPPY,
    TOAD_EYE_ANGRY,
    TOAD_EYE_SAD_CLOSED,
    TOAD_EYE_SAD_OPEN,
    TOAD_MOUTH_SMILE,
    TOAD_MOUTH_OPEN,
    TOAD_MOUTH_FROWN,
)
from coords import gd_ui_size_to_ursina, color_rgb
from data.assets import (
    TEX_FADE_BLACK,
    TEX_REPLAY_BUTTON,
    TEX_EXIT_BUTTON,
    TEX_NEXT_BUTTON,
    TEX_MP_EXIT_LOBBY_BTN,
    TEX_FINISH_TEXT,
    TEX_LAVA_SKY_GRADIENT,
    TEX_LAVA_SCROLL,
    TEX_SIGN_WAITING,
    TEX_SIGN_COLORS,
    MODEL_MUSHROOM_R,
    MODEL_MUSHROOM_G,
    MODEL_MUSHROOM_B,
    MODEL_MUSHROOM_Y,
    MODEL_CHARACTERS,
    MODEL_NPC_REFEREE,
    MODEL_CHECKERED_BOARD,
    MODEL_LAVA_KILL,
    MODEL_HEAT_GUESS_MAP,
    MODEL_FIRE_FENCE,
    MODEL_SIGNPOST,
    MINIGAME_MUSIC_TRACKS,
    SFX_TOAD_JUMP_POOL,
    SFX_TOAD_FALL_POOL,
    SFX_TOAD_LOSE_POOL,
    SFX_TOAD_HIT_POOL,
    SFX_TOAD_WIN_POOL,
    SFX_MEH_ATTACK_POOL,
    SFX_MEH_DIE_POOL,
    SFX_MEH_JUMP_POOL,
    SFX_MEH_SPAWN_POOL,
    get_char_sfx_pool,
    SFX_GAME_END,
    FONT_PARTY_CONFETTI,
)
from external_events.character_instruction import resolve_player_model_key


TOAD_FACE_YAW_OFFSET = 180.0


def _aim_camera_level(pos: Vec3, target: Vec3) -> None:
    camera.position = pos
    dx = target.x - pos.x
    dy = target.y - pos.y
    dz = target.z - pos.z
    horiz = max(0.0001, math.sqrt(dx * dx + dz * dz))
    yaw = math.degrees(math.atan2(dx, dz))
    pitch = -math.degrees(math.atan2(dy, horiz))
    camera.rotation = (pitch, yaw, 0.0)


def _lerp_angle(current: float, target: float, t: float) -> float:
    delta = (target - current + 180.0) % 360.0 - 180.0
    return current + delta * t


PLATFORM_DEFS = [
    {"color": "Red",    "model": MODEL_MUSHROOM_R, "pos": (-2.4, 0.0,  1.6)},
    {"color": "Yellow", "model": MODEL_MUSHROOM_Y, "pos": ( 2.4, 0.0,  1.6)},
    {"color": "Blue",   "model": MODEL_MUSHROOM_B, "pos": (-2.4, 0.0, -1.6)},
    {"color": "Green",  "model": MODEL_MUSHROOM_G, "pos": ( 2.4, 0.0, -1.6)},
]

# Formations as players are eliminated (matching your guide diagram):
#   4 players: 2x2 grid (Red, Yellow, Blue, Green)
#   3 players: triangle (Red top, Blue left, Yellow right; Green removed)
#   2 players: side by side (Red left, Blue right; Yellow & Green removed)
PLATFORM_FORMATIONS: dict[int, dict[str, tuple[float, float]]] = {
    4: {"Red": (-2.4, 1.6), "Yellow": (2.4, 1.6), "Blue": (-2.4, -1.6), "Green": (2.4, -1.6)},
    3: {"Red": (0.0, 1.5), "Blue": (-2.1, -1.2), "Yellow": (2.1, -1.2)},
    2: {"Red": (-1.85, 0.0), "Blue": (1.85, 0.0)},
}
PLATFORM_RADIUS = 1.55
LAVA_Y = -0.35

MOVE_SPEED = 5.2
CPU_SPEED = 4.5
JUMP_VELOCITY = 7.4
GRAVITY = 19.0
PUNCH_DURATION = 0.30
PUNCH_COOLDOWN = 0.55
PUNCH_RANGE = 1.65
PUNCH_KNOCKBACK = 7.8
HIT_STUN_DURATION = 0.50
HIT_INVINCIBLE_DURATION = 0.75

ARENA_CAM_POS = Vec3(0.0, 6.2, -9.4)
ARENA_CAM_LOOK = Vec3(0.0, 1.55, 1.35)

# Pause duration after a match ends before the results screen starts (for 'Finish!' UI & SFX)
FINISH_PAUSE_SECONDS = 3.0


@dataclass
class Racer:
    slot: int
    role: str  # "Human" | "CPU" | "Remote"
    char_key: str
    toad: AnimatedToad
    x: float
    y: float
    z: float
    vx: float = 0.0
    vz: float = 0.0
    vy: float = 0.0
    grounded: bool = True
    facing_yaw: float = 0.0
    alive: bool = True
    eliminated_reason: str = ""
    eliminated_round: int = 0
    net_has_target: bool = False
    net_tx: float = 0.0
    net_ty: float = 0.0
    net_tz: float = 0.0
    net_try: float = 0.0
    punch_timer: float = 0.0
    punch_cooldown: float = 0.0
    stun_timer: float = 0.0
    invincible_timer: float = 0.0
    ai_target_plat: int = 0
    ai_react_timer: float = 0.0
    ai_wand_timer: float = 0.0
    ai_mistakes_chance: float = 0.14
    extra: dict[str, Any] = field(default_factory=dict)


class MiniGamesScene(BaseScene):
    name = "MiniGames"

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self.lights: list[Entity] = []
        self.platforms: list[dict[str, Any]] = []
        self.platform_top_y: float = 1.25
        self.lava_entity: Entity | None = None
        self.lava_uv: list[float] = [0.0, 0.0]

        self.npc: AnimatedToad | None = None
        self.sign_pivot: Entity | None = None
        self.sign_card: Entity | None = None

        self.racers: list[Racer] = []
        self._leader_crowns = LeaderCrownTracker(scale=0.125, y_offset=1.22)
        self.elim_order: list[Racer] = []
        self.punch_ring: Entity | None = None

        # Results overlay elements
        self.results_entities: list[Any] = []
        self.results_models: list[AnimatedToad] = []
        self.results_backdrop: Entity | None = None
        self.replay_btn: Entity | None = None
        self.next_btn: Entity | None = None
        self._next_base_scale: tuple[float, float] = (0.28, 0.14)
        self._duel_winner_slot: int | None = None
        self.exit_btn: Entity | None = None
        self._replay_base_scale = (0.28, 0.16)
        self._exit_base_scale = (0.28, 0.16)
        self.exit_lobby_btn: Entity | None = None
        self._exit_lobby_base_scale = (0.28, 0.086)
        self._results_gen: int = 0
        self._results_active: bool = False
        self._results_buttons_ready: bool = False
        self.results_preset = ResultsScreenPreset(self.tweens)
        self.start_preset = StartSequencePreset(self.tweens)
        self._results_cursor_idx: int = 0
        self._net_cam_pos: Vec3 | None = None
        self._net_cam_rot: Vec3 | None = None
        self.match_mode: str = "FFA"  # "FFA" | "1v3" | "2v2"

        self.phase: str = "READY"
        self.phase_timer: float = 0.0
        self.round_num: int = 1
        self.loser_color: str = ""
        self._color_rng = random.SystemRandom()
        self._color_bag: list[str] = []
        self._net_send_acc: float = 0.0

        # Dramatic reveal camera tween state & round transition fade
        self._cam_from_pos: Vec3 = Vec3(ARENA_CAM_POS.x, ARENA_CAM_POS.y, ARENA_CAM_POS.z)
        self._cam_from_look: Vec3 = Vec3(ARENA_CAM_LOOK.x, ARENA_CAM_LOOK.y, ARENA_CAM_LOOK.z)
        self._cam_to_pos: Vec3 = Vec3(ARENA_CAM_POS.x, ARENA_CAM_POS.y, ARENA_CAM_POS.z)
        self._cam_to_look: Vec3 = Vec3(ARENA_CAM_LOOK.x, ARENA_CAM_LOOK.y, ARENA_CAM_LOOK.z)
        self._cam_tween_t: float = 0.0
        self._cam_tween_dur: float = 0.35
        self._reveal_elapsed: float = 0.0
        self._round_fade_t: float = 0.0
        self._round_fade_dur: float = 0.38
        self._start_banner_timer: float = 0.0
        self.fade_overlay: Entity | None = None

        self.music: Audio | None = None
        self.music_tracks: list[str] = []
        self.jump_sfx: list[str] = []
        self.fall_sfx_pool: list[str] = []
        self.lose_sfx_pool: list[str] = []
        self.hit_sfx_pool: list[str] = []
        self.win_sfx_pool: list[str] = []
        self.finish_sfx: Audio | None = None
        self.finish_graphic: Entity | None = None

        self.banner_text: Text | None = None
        self.round_text: Text | None = None
        self.roster_text: Text | None = None

    def on_enter(self) -> None:
        def _mark(step: str) -> None:
            try:
                with open(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))), "minigame_trace.log"), "a", encoding="utf-8") as lf:
                    lf.write(step + "\n")
                    lf.flush()
            except Exception:
                pass
        _mark("ENTER MiniGamesScene")
        if getattr(state, "scramble_party_mg_active", False):
            self.match_mode = str(getattr(state, "scramble_party_mg_style", "FFA"))
        elif getattr(state, "standalone_mg_style", ""):
            self.match_mode = str(getattr(state, "standalone_mg_style", "FFA"))
        else:
            self.match_mode = "FFA"
        window.color = color.rgba(*color_rgb(56, 14, 10))
        camera.fov = settings.camera_fov
        self.lights = setup_scene_lighting("lava_fortress")
        self.platforms.clear()
        self.racers.clear()
        self.platforms.clear()
        self.lava_entity = None
        self.elim_order.clear()
        self.results_entities.clear()
        self.results_models.clear()
        self.results_backdrop = None
        self.replay_btn = None
        self.next_btn = None
        self.exit_btn = None
        self.exit_lobby_btn = None
        if self.finish_graphic is not None:
            try:
                destroy(self.finish_graphic)
            except Exception:
                pass
            self.finish_graphic = None
        self.finish_graphic = None
        self.lava_uv = [0.0, 0.0]
        self._net_send_acc = 0.0

        self.jump_sfx = list(SFX_TOAD_JUMP_POOL)
        self.fall_sfx_pool = list(SFX_TOAD_FALL_POOL)
        self.lose_sfx_pool = list(SFX_TOAD_LOSE_POOL)
        self.hit_sfx_pool = list(SFX_TOAD_HIT_POOL)
        self.win_sfx_pool = list(SFX_TOAD_WIN_POOL)
        self.music_tracks = list(MINIGAME_MUSIC_TRACKS)
        self._music_idx: int = 0
        self._sfx_pools: dict[str, list[Any]] = {
            "jump": self.jump_sfx,
            "fall": self.fall_sfx_pool,
            "lose": self.lose_sfx_pool,
            "hit": self.hit_sfx_pool,
            "win": self.win_sfx_pool,
            "meh_attack": SFX_MEH_ATTACK_POOL,
            "meh_die": SFX_MEH_DIE_POOL,
            "meh_jump": SFX_MEH_JUMP_POOL,
            "meh_spawn": SFX_MEH_SPAWN_POOL,
        }
        try:
            self.finish_sfx = Audio(SFX_GAME_END, autoplay=False, volume=settings.sfx_volume)
        except Exception:
            self.finish_sfx = None
        self.music = None
        _mark("BEFORE _pick_random_music")
        self._pick_random_music()
        _mark("AFTER _pick_random_music")

        sw, sh = gd_ui_size_to_ursina(1440, 1220)
        blk = self.track(Entity(
            parent=camera.ui, model="quad", texture=TEX_FADE_BLACK,
            position=(0, 0, -0.95), scale=(sw, sh), shader=unlit_shader,
        ))
        self.fade_overlay = blk
        self.tweens.add(blk, "ToFadeOutBlack", 1.0, 0.0, 0.65, "linear",
                        setter=lambda v: setattr(blk, "alpha", v),
                        on_complete=lambda: setattr(blk, "enabled", False))

        # Replace old board + Bowser walls with unified HeatGuessMap.glb (front stone ledge faces -Z toward camera)
        heat_map = Entity(model=MODEL_HEAT_GUESS_MAP, position=(0, 0.0, 9.8), rotation=(0, 90, 0))
        fit_glb_to_size(heat_map, (18.5, 11.56, 14.07))
        ledge_top_y = 0.89
        try:
            b = heat_map.getTightBounds(heat_map.parent)
            if b:
                mn_w, mx_w = b
                # Lower the map model so the brick walls seat into the lava and leave room for the NPC & card
                shift_y = (LAVA_Y - 2.05) - mn_w.y
                heat_map.y += shift_y
                heat_map.z += 3.35 - mn_w.z
                new_min_y = mn_w.y + shift_y
                new_h = max(1.0, (mx_w.y - mn_w.y))
                # Material.001 stone ledge top sits at 3.56 / 12.50 of the model height
                ledge_top_y = float(new_min_y + (3.56 / 12.50) * new_h)
        except Exception:
            pass
        apply_scene_color_grade(heat_map, 'lava_fortress', (0.56, 0.34, 0.30, 1.0))
        self.track(heat_map)

        # Scaled-up volcanic lava + bright red-to-orange gradient sky backdrop positioned across visible horizon band
        # Native Ursina plane with embedded molten lava texture (guaranteed bright + smooth scrolling)
        self.lava_entity = Entity(
            model="plane",
            texture=TEX_LAVA_SCROLL,
            texture_scale=(12.0, 12.0),
            position=(0, LAVA_Y, 0),
            scale=(96.0, 1.0, 96.0),
            color=color.white,
            shader=unlit_shader,
        )
        try:
            from panda3d.core import SamplerState
            for tex in self.lava_entity.findAllTextures():
                tex.setWrapU(SamplerState.WM_repeat)
                tex.setWrapV(SamplerState.WM_repeat)
        except Exception:
            pass
        from lighting import exclude_from_shadows
        exclude_from_shadows(self.lava_entity)
        self.track(self.lava_entity)

        sky_quad = Entity(
            model="quad",
            texture=TEX_LAVA_SKY_GRADIENT,
            position=(0, 5.0, 34.0),
            scale=(140.0, 18.0),
            shader=unlit_shader,
            double_sided=True,
        )
        exclude_from_shadows(sky_quad)
        self.track(sky_quad)

        # Fire fence barriers along the outer brick walls (mid-left / mid-right)
        # and the far lava horizon corners (top-left / top-right)
        fire_fence_specs = [
            ((-10.2, 0.0,  5.2), (7.8, 2.9, 1.3), (0, 122, 0)),
            (( 10.2, 0.0,  5.2), (7.8, 2.9, 1.3), (0,  58, 0)),
            ((-14.2, 0.0, 16.8), (12.5, 4.83, 2.14), (0, 122, 0)),
            (( 14.2, 0.0, 16.8), (12.5, 4.83, 2.14), (0,  58, 0)),
        ]
        for ff_pos, ff_size, ff_rot in fire_fence_specs:
            ff = Entity(model=MODEL_FIRE_FENCE, position=ff_pos, rotation=ff_rot)
            fit_glb_to_size(ff, ff_size)
            try:
                fb = ff.getTightBounds(ff.parent)
                if fb:
                    ff.y += (LAVA_Y - 0.15) - fb[0].y
            except Exception:
                pass
            self.track(ff)

        measured_tops: list[float] = []
        for pd in PLATFORM_DEFS:
            ent = Entity(model=pd["model"], position=pd["pos"])
            fit_glb_to_size(ent, (2.7, 1.25, 2.7))
            try:
                bounds = ent.getTightBounds(ent.parent)
                if bounds:
                    mn_w, mx_w = bounds
                    shift = (LAVA_Y - 0.15) - mn_w.y
                    ent.y += shift
                    top_y = float(mx_w.y + shift)
                    measured_tops.append(top_y)
                else:
                    top_y = 1.25
            except Exception:
                top_y = 1.25
            apply_scene_color_grade(ent, 'lava_fortress', (0.82, 0.66, 0.62, 1.0))
            self.track(ent)
            self.platforms.append({
                "color": pd["color"],
                "entity": ent,
                "base_y": float(ent.y),
                "top_y": top_y,
                "base_pos": Vec3(*pd["pos"]),
                "sunk": False,
                "active": True,
                "y_offset": 0.0,
            })

        self.platform_top_y = max(measured_tops) if measured_tops else 1.25

        try:
            npc = AnimatedToad(MODEL_CHARACTERS["BaseToad"], position=(0.0, ledge_top_y, 4.85), target_height=1.45)
            npc.rotation_y = 0.0
            npc.play_anim("IdleRest", loop=True, speed=1.1)
            npc.set_expression(eye=TOAD_EYE_OPEN, mouth=TOAD_MOUTH_SMILE)
            self.npc = npc
        except Exception:
            self.npc = None

        # Attach 3D Signpost.glb to Toad's raised left hand (attach_L_hand) synced with SignHold
        hand_np = None
        if self.racers and self.phase not in ("GAME_OVER", "RESULTS"):
            self._leader_crowns.update(
                [
                    (r.slot, r.toad.root, 1.22, (1 if r.alive else 0, int(r.eliminated_round)))
                    for r in self.racers
                ],
                dt,
            )
        else:
            self._leader_crowns.hide_all()

        if self.npc is not None:
            hand_np = self.npc.expose_joint("attach_L_hand") or self.npc.expose_joint("L_hand")
        sign_parent = hand_np if hand_np is not None else (self.npc.root if self.npc is not None else None)

        self.sign_pivot = Entity(parent=sign_parent, position=(0.0, 0.0, 0.0), visible=False)
        if hand_np is None:
            self.sign_pivot.position = (0.0, 2.35, 0.0)
        # Keep signpost upright facing straight at the camera while attached to the raised hand
        sign_model = Entity(parent=self.sign_pivot, model=MODEL_SIGNPOST, position=(0.0, 0.0, 0.0))
        fit_glb_to_size(sign_model, (1.15, 1.85, 0.25))
        try:
            sb = sign_model.getTightBounds(self.sign_pivot)
            if sb:
                # Seat handle bottom near the hand grip
                sign_model.y += 0.0 - sb[0].y
        except Exception:
            pass
        # Front display PNG quad centered flush on the wooden arrow board (Signpost Plane center y=3.564)
        self.sign_card = Entity(
            parent=sign_model, model="quad", texture=TEX_SIGN_WAITING,
            position=(0.78, 3.58, -0.48), scale=(3.20, 1.42),
            double_sided=True, shader=unlit_shader,
        )
        # Also allow cleanly tracking/cleaning up if parent is root/scene
        self._sign_model = sign_model
        if sign_parent is None:
            self.track(self.sign_pivot)

        self.punch_ring = self.track(Entity(
            model="circle", color=color.rgba(255, 230, 90, 0.85),
            scale=0.1, rotation_x=90, visible=False,
        ))

        _mark("BEFORE _spawn_racers")
        self._spawn_racers()
        _mark("AFTER _spawn_racers")

        self.round_text = self.track(Text(
            text="Round 1", origin=(-0.5, 0), position=(-0.82, 0.43),
            scale=1.1, color=color.rgba(*color_rgb(255, 230, 110)), font=FONT_PARTY_CONFETTI,
        ))
        self.roster_text = self.track(Text(
            text="", origin=(0.5, 0), position=(0.84, 0.435),
            scale=0.86, color=color.rgba(*color_rgb(255, 248, 220)), font=FONT_PARTY_CONFETTI,
        ))
        self.banner_text = self.track(Text(
            text="Ready...", origin=(0, 0), position=(0, 0.04),
            scale=1.45, color=color.white, font=FONT_PARTY_CONFETTI,
        ))
        hint_txt = self.track(Text(
            text="Move: WASD / Arrows   Jump: A / Space   Punch: B / F / Shift   Quit: Esc",
            origin=(0, 0), position=(0, -0.44),
            scale=0.88, color=color.rgba(*color_rgb(255, 248, 220)), font=FONT_PARTY_CONFETTI,
        ))
        self.tweens.after(2.0, lambda h=hint_txt: self.tweens.add(
            h, "HintFadeOut", 1.0, 0.0, 0.6, "linear",
            setter=lambda v, e=h: setattr(e, "alpha", v),
            on_complete=lambda e=h: setattr(e, "enabled", False),
        ))

        _aim_camera_level(ARENA_CAM_POS, ARENA_CAM_LOOK)
        _mark("BEFORE _start_new_round")
        self._start_new_round(reset_match=True)
        self.results_preset.start_fade_in(0.55)
        _mark("AFTER _start_new_round")

    def _spawn_racers(self) -> None:
        cp = state.StoredValues.CharacterPlayers
        pid = state.PlayerIdentification
        pool = ["RedToad", "BlueToad", "GreenToad", "YellowToad", "VoidClassic", "Meh"]
        defaults = {1: "RedToad", 2: "BlueToad", 3: "GreenToad", 4: "YellowToad"}
        slot_chars: dict[int, str] = {}
        for s in (1, 2, 3, 4):
            explicit = resolve_player_model_key(getattr(cp, f"CharacterP{s}", ""))
            if explicit and explicit in pool:
                slot_chars[s] = explicit
            else:
                slot_chars[s] = defaults[s]

        duel_active = bool(getattr(state, "scramble_duel_active", False))
        standalone_duel = bool(getattr(state, "standalone_duel_active", False))
        if duel_active:
            duel_parts = [int(x) for x in getattr(state, "scramble_duel_participants", [])]
        elif standalone_duel:
            duel_parts = [int(x) for x in getattr(state, "standalone_duel_participants", [])]
        else:
            duel_parts = []
        allowed_slots = duel_parts if ((duel_active or standalone_duel) and 2 <= len(duel_parts) <= 3) else [1, 2, 3, 4]
        for idx, slot in enumerate(allowed_slots):
            plat = self.platforms[idx % len(self.platforms)]
            assign = getattr(pid, f"AssignP{slot}", "Computer")
            if net_manager.mode == "singleplayer":
                role = "Human" if str(assign or "Computer").lower() == "human" else "CPU"
            else:
                if slot == net_manager.local_slot:
                    role = "Human"
                elif assign == "Human":
                    role = "Remote"
                else:
                    role = "CPU"

            spawn_x = plat["base_pos"].x
            spawn_z = plat["base_pos"].z
            spawn_y = plat["top_y"] + 0.01
            char_key = slot_chars[slot]
            toad = AnimatedToad(MODEL_CHARACTERS[char_key], position=(spawn_x, spawn_y, spawn_z), target_height=1.15)
            toad.rotation_y = 0.0
            toad.play_anim("IdleRest", loop=True, speed=1.2)
            self.racers.append(Racer(
                slot=slot, role=role, char_key=char_key, toad=toad,
                x=spawn_x, y=spawn_y, z=spawn_z,
                ai_target_plat=idx,
                ai_mistakes_chance=0.10 + (slot * 0.04),
            ))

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
        self.next_btn = None
        self.exit_btn = None
        self.exit_lobby_btn = None

    def _safe_destroy_entity(self, ent: Any) -> None:
        if ent is None:
            return
        try:
            if ent in self.results_entities:
                self.results_entities.remove(ent)
        except Exception:
            pass
        try:
                destroy(ent)
        except Exception:
            pass

    def _safe_set_alpha(self, ent: Any, val: float) -> None:
        if not self._results_active or ent is None:
            return
        try:
            ent.alpha = val
        except Exception:
            try:
                c = ent.color
                ent.color = color.rgba(c.r, c.g, c.b, val)
            except Exception:
                pass

    def _safe_set_pos(self, toad: AnimatedToad, pos: Vec3) -> None:
        if not self._results_active:
            return
        try:
            toad.x = float(pos.x)
            toad.y = float(pos.y)
            toad.z = float(pos.z)
        except Exception:
            pass

    def _camera_basis(self) -> tuple[Vec3, Vec3, Vec3]:
        """Compute pure-math forward, right, up vectors from ARENA_CAM_POS -> ARENA_CAM_LOOK."""
        dx = ARENA_CAM_LOOK.x - ARENA_CAM_POS.x
        dy = ARENA_CAM_LOOK.y - ARENA_CAM_POS.y
        dz = ARENA_CAM_LOOK.z - ARENA_CAM_POS.z
        flen = max(1e-6, math.sqrt(dx * dx + dy * dy + dz * dz))
        fwd = Vec3(dx / flen, dy / flen, dz / flen)

        # World up = (0, 1, 0); right = fwd x world_up
        rx = fwd.y * 0.0 - fwd.z * 1.0
        ry = fwd.z * 0.0 - fwd.x * 0.0
        rz = fwd.x * 1.0 - fwd.y * 0.0
        rlen = max(1e-6, math.sqrt(rx * rx + ry * ry + rz * rz))
        right = Vec3(rx / rlen, ry / rlen, rz / rlen)

        # Make sure right points to camera's screen-right when facing +Z
        if right.x < 0:
            right = Vec3(-right.x, -right.y, -right.z)

        # up = right x fwd
        ux = right.y * fwd.z - right.z * fwd.y
        uy = right.z * fwd.x - right.x * fwd.z
        uz = right.x * fwd.y - right.y * fwd.x
        ulen = max(1e-6, math.sqrt(ux * ux + uy * uy + uz * uz))
        up = Vec3(ux / ulen, uy / ulen, uz / ulen)
        if up.y < 0:
            up = Vec3(-up.x, -up.y, -up.z)
        return fwd, right, up

    def _rank_racers(self) -> list[Racer]:
        return [r for r, _ in self._rank_racers_with_places()]

    def _rank_racers_with_places(self) -> list[tuple[Racer, int]]:
        alive = [r for r in self.racers if r.alive]
        alive.sort(key=lambda r: (0 if r.role == "Human" else 1, r.slot))
        alive_slots = {r.slot for r in alive}
        elim_list = [r for r in self.elim_order if r.slot not in alive_slots]
        # Order eliminated racers by latest eliminated_round first, then reverse elim_order, Human/slot tie-break
        elim_list.sort(key=lambda r: (-r.eliminated_round, 0 if r.role == "Human" else 1, r.slot))

        ranked = alive + elim_list
        seen = {r.slot for r in ranked}
        for r in self.racers:
            if r.slot not in seen:
                ranked.append(r)
                seen.add(r.slot)
        ranked = ranked[:4]

        no_survivor = len(alive) == 0
        max_elim_round = max((r.eliminated_round for r in ranked if not r.alive), default=0)
        final_round_ties = sum(1 for r in ranked if (not r.alive and r.eliminated_round == max_elim_round)) if no_survivor else 0

        result: list[tuple[Racer, int]] = []
        for r in ranked:
            if r.alive:
                place = 1
            elif no_survivor and r.eliminated_round == max_elim_round and final_round_ties >= 2:
                # Final-round tie (no survivor): tied players share 2ND place (no 1ST)
                place = 2
            else:
                later = sum(1 for o in ranked if o.alive or o.eliminated_round > r.eliminated_round)
                place = min(4, 1 + later)
            result.append((r, place))
        return result

    def _show_results_screen(self) -> None:
        """Show the shared preset 5-step tweened results screen with cartoony blue gradient."""
        fg_to_exit = self.finish_graphic
        self.finish_graphic = None
        self.results_preset.finish_graphic = None
        self._clear_results_screen()
        self._results_active = True
        if self.banner_text:
            self.banner_text.visible = False
        for _r in self.racers:
            _r.toad.root.visible = bool(_r.alive)

        ranked_places = self._rank_racers_with_places()
        is_team_mode = self.match_mode in ("1v3", "2v2")
        entries = [
            ResultEntry(
                slot=r.slot,
                char_key=r.char_key,
                role=r.role,
                place=place,
                is_team_winner=(bool(r.alive) if is_team_mode else (place == 1)),
            )
            for r, place in ranked_places
        ]
        self.results_preset.show(
            entries,
            finish_graphic=fg_to_exit,
            cam_pos=ARENA_CAM_POS,
            is_team_mode=is_team_mode,
            is_party_mode=None,
            backdrop_alpha=0.88,
            on_play_sfx=self._play_random_sfx,
        )
        self._duel_winner_slot = self.results_preset.duel_winner_slot

    def on_exit(self) -> None:
        self._clear_results_screen()
        if self.music is not None:
            try:
                self.music.stop()
                destroy(self.music)
            except Exception:
                pass
            self.music = None
        for r in self.racers:
            r.toad.destroy()
        self.racers.clear()
        if self.sign_pivot is not None:
            try:
                destroy(self.sign_pivot)
            except Exception:
                pass
            self.sign_pivot = None
            self.sign_card = None
        if self.npc is not None:
            self.npc.destroy()
            self.npc = None
        from lighting import clear_scene_lighting
        clear_scene_lighting(self.lights)
        self.start_preset.dispose()
        self._leader_crowns.clear()
        super().on_exit()

    def _set_sign(self, tex_path: str) -> None:
        if self.sign_card is not None:
            self.sign_card.texture = tex_path
            self.sign_card.enabled = True
            self.sign_card.visible = True

    def _show_sign_with_color(self, color_name: str, pop: bool = True) -> None:
        if color_name in TEX_SIGN_COLORS:
            self.loser_color = color_name
            self._set_sign(TEX_SIGN_COLORS[color_name])
        if self.sign_pivot is not None:
            self.sign_pivot.enabled = True
            self.sign_pivot.visible = True
            # Counter-scale against npc.actor's normalization scale so Signpost stays full world size
            try:
                p_scale = float(self.sign_pivot.getParent().getScale(scene).y)
                target_s = 1.0 / max(0.05, p_scale)
            except Exception:
                target_s = 1.0
            if pop:
                self.sign_pivot.scale = target_s * 0.05
                self.tweens.add(
                    self.sign_pivot, "SignPop", target_s * 0.05, target_s, 0.28, "bounce",
                    setter=lambda v: setattr(self.sign_pivot, "scale", v) if self.sign_pivot is not None else None,
                )
            else:
                self.sign_pivot.scale = target_s
        if self.npc is not None:
            if self.npc.has_anim("SignHold") and self.npc.current_anim != "SignHold":
                self.npc.play_anim_hold_end("SignHold", speed=1.0)
            elif not self.npc.has_anim("SignHold"):
                self.npc.play_anim("WinMinigame", loop=True, speed=1.1)
            self.npc.set_expression(eye=TOAD_EYE_HAPPY, mouth=TOAD_MOUTH_SMILE)

    def _update_roster_hud(self) -> None:
        if self.roster_text is None:
            return
        parts = []
        for r in self.racers:
            tag = "YOU" if r.role == "Human" else ("NET" if r.role == "Remote" else "CPU")
            mark = "OK" if r.alive else "OUT"
            parts.append(f"P{r.slot} {tag}: {mark}")
        self.roster_text.text = "   ".join(parts)

    def _arrange_platforms_for_count(self, alive_count: int) -> None:
        """Shrink & rearrange mushroom platforms as players are eliminated (4 -> 3 -> 2)."""
        key = 4 if alive_count >= 4 else (3 if alive_count == 3 else 2)
        layout = PLATFORM_FORMATIONS[key]
        for p in self.platforms:
            cname = p["color"]
            if cname in layout:
                tx, tz = layout[cname]
                p["active"] = True
                p["sunk"] = False
                p["y_offset"] = 0.0
                p["base_pos"] = Vec3(tx, 0.0, tz)
                p["entity"].visible = True
                p["entity"].x = tx
                p["entity"].z = tz
                p["entity"].y = p["base_y"]
            else:
                p["active"] = False
                p["sunk"] = True
                p["entity"].visible = False

    def _active_platforms(self) -> list[dict[str, Any]]:
        return [p for p in self.platforms if p.get("active", True)]

    def _start_new_round(self, reset_match: bool = False) -> None:
        if reset_match:
            self._color_bag.clear()
            self._clear_results_screen()
            self._pick_random_music()
            self.elim_order.clear()
            self.round_num = 1
            for idx, r in enumerate(self.racers):
                plat = self.platforms[idx]
                r.alive = True
                r.eliminated_reason = ""
                r.eliminated_round = 0
                r.net_has_target = False
                r.x = plat["base_pos"].x
                r.z = plat["base_pos"].z
                r.y = plat["top_y"] + 0.01
                r.vx = r.vy = r.vz = 0.0
                r.grounded = True
                r.punch_timer = r.punch_cooldown = r.stun_timer = r.invincible_timer = 0.0
                r.toad.root.visible = True
                r.toad.x, r.toad.y, r.toad.z = r.x, r.y, r.z
                r.toad.rotation_y = 0.0
                r.toad.play_anim("IdleRest", loop=True, speed=1.2)
                r.toad.set_expression(eye=TOAD_EYE_OPEN, mouth=TOAD_MOUTH_SMILE)
                r.ai_target_plat = idx
        alive_racers = [r for r in self.racers if r.alive]
        self._arrange_platforms_for_count(len(alive_racers))
        active_plats = self._active_platforms()
        if active_plats:
            for i, r in enumerate(alive_racers):
                target_plat = active_plats[i % len(active_plats)]
                r.x = target_plat["base_pos"].x
                r.z = target_plat["base_pos"].z
                r.y = target_plat["top_y"] + 0.01
                r.vx = r.vy = r.vz = 0.0
                r.grounded = True
                r.toad.x, r.toad.y, r.toad.z = r.x, r.y, r.z
                r.ai_target_plat = self.platforms.index(target_plat)
        self.loser_color = ""
        self._set_sign(TEX_SIGN_WAITING)
        if self.sign_pivot is not None:
            self.sign_pivot.visible = False
        if self.npc:
            self.npc.play_anim("IdleRest", loop=True, speed=1.1)
            self.npc.set_expression(eye=TOAD_EYE_OPEN, mouth=TOAD_MOUTH_SMILE)
        _aim_camera_level(ARENA_CAM_POS, ARENA_CAM_LOOK)
        self._cam_from_pos = Vec3(ARENA_CAM_POS.x, ARENA_CAM_POS.y, ARENA_CAM_POS.z)
        self._cam_from_look = Vec3(ARENA_CAM_LOOK.x, ARENA_CAM_LOOK.y, ARENA_CAM_LOOK.z)
        self._cam_to_pos = Vec3(ARENA_CAM_POS.x, ARENA_CAM_POS.y, ARENA_CAM_POS.z)
        self._cam_to_look = Vec3(ARENA_CAM_LOOK.x, ARENA_CAM_LOOK.y, ARENA_CAM_LOOK.z)
        self._cam_tween_t = 0.0
        self._reveal_elapsed = 0.0
        self._start_banner_timer = 0.0
        if reset_match and self.fade_overlay is not None:
            self.fade_overlay.alpha = 0.0
            self.fade_overlay.enabled = False
        self.phase = "READY"
        self.phase_timer = 1.6
        if self.round_text:
            self.round_text.text = f"Round {self.round_num}"
        if self.banner_text:
            self.banner_text.visible = True
            self.banner_text.text = "Ready..."
            self.banner_text.color = color.white
        self._update_roster_hud()

    def _play_sfx_by_idx(self, pool_name: str, idx: int, vol_scale: float = 1.0) -> None:
        pool = self._sfx_pools.get(pool_name)
        if not pool:
            return
        try:
            choice = pool[int(idx) % len(pool)]
            vol = max(0.0, min(1.0, settings.sfx_volume * vol_scale))
            if isinstance(choice, str):
                Audio(choice, autoplay=True, volume=vol)
            else:
                choice.volume = vol
                choice.play()
        except Exception:
            pass

    def _play_random_sfx(self, pool: list[Any], vol_scale: float = 1.0) -> None:
        if not pool:
            return
        pool_name = next((k for k, v in self._sfx_pools.items() if v is pool), "")
        if net_manager.mode == "client":
            # In multiplayer, the host picks and broadcasts every random Toad sound so all windows match.
            # Skip GAME_OVER staggered reactions (host already broadcasts those) and request jump/hit/fall.
            if self.phase not in ("FINISH", "GAME_OVER") and pool_name in ("jump", "hit", "fall", "meh_jump", "meh_attack", "meh_die"):
                net_manager.broadcast_or_send({"type": "mp_sfx_req", "pool": pool_name, "vol": round(float(vol_scale), 2)})
            return
        idx = random.randrange(len(pool))
        if pool_name:
            self._play_sfx_by_idx(pool_name, idx, vol_scale)
            if net_manager.mode == "host":
                net_manager.broadcast_or_send({"type": "mp_sfx", "pool": pool_name, "idx": idx, "vol": round(float(vol_scale), 2)})
        else:
            try:
                choice = pool[idx]
                vol = max(0.0, min(1.0, settings.sfx_volume * vol_scale))
                if isinstance(choice, str):
                    Audio(choice, autoplay=True, volume=vol)
                else:
                    choice.volume = vol
                    choice.play()
            except Exception:
                pass

    def _disqualify_racer(self, r: Racer, reason: str) -> None:
        if not r.alive:
            return
        r.alive = False
        r.eliminated_reason = reason
        r.eliminated_round = self.round_num
        r.toad.root.visible = False
        self.elim_order.append(r)
        # Play exactly one randomized Fall scream when a player falls into the lava
        vol_scale = 1.0 if r.role == "Human" else 0.85
        self._play_random_sfx(get_char_sfx_pool(r.char_key, "die", self.fall_sfx_pool), vol_scale)
        self._update_roster_hud()
        if net_manager.mode == "client" and r.role == "Human":
            net_manager.broadcast_or_send({
                "type": "player_elim",
                "slot": r.slot,
                "reason": reason,
                "round": self.round_num,
            })
        self._check_match_end()
        if r.role == "Human" and self.phase not in ("FINISH", "GAME_OVER") and self.banner_text:
            self._start_banner_timer = 0.0
            self.banner_text.text = ""
            self.banner_text.visible = False

    def _check_match_end(self, from_host: bool = False) -> None:
        if self.phase in ("FINISH", "GAME_OVER"):
            return
        if net_manager.mode == "client" and not from_host:
            return
        alive = [r for r in self.racers if r.alive]
        # Keep the match going even if the human player loses so they watch the rest finish!
        if from_host or len(alive) <= 1:
            if net_manager.mode == "host":
                net_manager.broadcast_or_send({
                    "type": "phase",
                    "phase": "FINISH",
                    "loser": self.loser_color,
                    "elim_order": [r.slot for r in self.elim_order],
                    "elim_rounds": {str(r.slot): int(r.eliminated_round) for r in self.racers},
                    "alive": {str(r.slot): bool(r.alive) for r in self.racers},
                })
            self.phase = "FINISH"
            self.phase_timer = FINISH_PAUSE_SECONDS
            _aim_camera_level(ARENA_CAM_POS, ARENA_CAM_LOOK)
            if self.fade_overlay is not None:
                self.fade_overlay.alpha = 0.0
                self.fade_overlay.enabled = False
            if self.banner_text:
                self.banner_text.visible = False
            self.start_preset.clear()
            self.finish_graphic = self.results_preset.start_finish(
                on_stop_music=self._stop_music,
                finish_sfx=self.finish_sfx,
            )
            for r in self.racers:
                r.vx = r.vy = r.vz = 0.0
                if r.alive:
                    if r.toad.has_anim("WinMinigame"):
                        r.toad.play_anim("WinMinigame", loop=True, speed=1.0)
                    else:
                        r.toad.play_anim("IdleRest", loop=True, speed=1.1)

    def _pick_random_music(self, track_idx: int | None = None) -> None:
        self._stop_music()
        if self.music is not None:
            try:
                destroy(self.music)
            except Exception:
                pass
            self.music = None
        if self.music_tracks:
            try:
                if track_idx is None:
                    self._music_idx = random.randrange(len(self.music_tracks))
                else:
                    self._music_idx = int(track_idx) % len(self.music_tracks)
                track_path = self.music_tracks[self._music_idx]
                self.music = Audio(track_path, loop=True, autoplay=False, volume=settings.music_volume)
            except Exception:
                self.music = None

    def _stop_music(self) -> None:
        if self.music is not None:
            try:
                self.music.stop()
            except Exception:
                pass

    def _standing_platform(self, x: float, z: float) -> dict[str, Any] | None:
        for p in self.platforms:
            if not p.get("active", True):
                continue
            bp = p["base_pos"]
            if (x - bp.x) ** 2 + (z - bp.z) ** 2 <= PLATFORM_RADIUS ** 2:
                return p
        return None

    def _show_punch_fx(self, x: float, y: float, z: float, yaw: float) -> None:
        if self.punch_ring is not None:
            rad = math.radians(yaw)
            fx, fz = math.sin(rad), math.cos(rad)
            self.punch_ring.visible = True
            self.punch_ring.position = (x + fx * 0.85, y + 0.55, z + fz * 0.85)
            self.punch_ring.scale = 0.25

    def _trigger_punch(self, attacker: Racer) -> None:
        attacker.punch_timer = PUNCH_DURATION
        attacker.punch_cooldown = PUNCH_COOLDOWN
        if (not attacker.grounded) and attacker.toad.has_anim("AirKick"):
            attacker.toad.play_anim("AirKick", loop=False, speed=1.35)
        else:
            attacker.toad.play_anim("Punch", loop=False, speed=1.5)
        rad = math.radians(attacker.facing_yaw)
        fx, fz = math.sin(rad), math.cos(rad)
        attacker.vx += fx * 2.5
        attacker.vz += fz * 2.5

        if "meh" in str(attacker.char_key or "").lower():
            self._play_random_sfx(SFX_MEH_ATTACK_POOL, 0.9 if attacker.role == "Human" else 0.72)
        self._show_punch_fx(attacker.x, attacker.y, attacker.z, attacker.facing_yaw)
        if net_manager.mode in ("host", "client"):
            net_manager.broadcast_or_send({
                "type": "punch_fx",
                "slot": attacker.slot,
                "x": round(attacker.x, 3),
                "y": round(attacker.y, 3),
                "z": round(attacker.z, 3),
                "yaw": round(attacker.facing_yaw, 1),
                "air": (not attacker.grounded),
            })

        for other in self.racers:
            if other.slot == attacker.slot or not other.alive:
                continue
            dx = other.x - attacker.x
            dz = other.z - attacker.z
            dist = math.sqrt(dx * dx + dz * dz)
            if 0.01 < dist <= PUNCH_RANGE and other.invincible_timer <= 0.0:
                kb_vx = (dx / dist) * PUNCH_KNOCKBACK
                kb_vz = (dz / dist) * PUNCH_KNOCKBACK
                kb_vy = 3.8
                other.vx += kb_vx
                other.vz += kb_vz
                other.vy = max(other.vy, kb_vy)
                self._play_random_sfx(get_char_sfx_pool(other.char_key, "hit", self.hit_sfx_pool), 1.0 if other.role == "Human" else 0.85)
                other.grounded = False
                other.stun_timer = HIT_STUN_DURATION
                other.invincible_timer = HIT_INVINCIBLE_DURATION
                if other.toad.has_anim("GetsAttacked"):
                    other.toad.play_anim("GetsAttacked", loop=False, speed=1.25)
                else:
                    other.toad.play_anim("Jump", loop=False, speed=1.3)
                if net_manager.mode in ("host", "client"):
                    net_manager.broadcast_or_send({
                        "type": "punch_hit",
                        "target_slot": other.slot,
                        "attacker_slot": attacker.slot,
                        "kb_vx": round(kb_vx, 3),
                        "kb_vz": round(kb_vz, 3),
                        "kb_vy": round(kb_vy, 3),
                        "stun": round(HIT_STUN_DURATION, 3),
                    })

    def _apply_physics(self, r: Racer, dt: float) -> None:
        r.x += r.vx * dt
        r.z += r.vz * dt
        r.vx = lerp(r.vx, 0.0, min(1.0, dt * 6.0))
        r.vz = lerp(r.vz, 0.0, min(1.0, dt * 6.0))

        r.x = max(-5.0, min(5.0, r.x))
        r.z = max(-4.0, min(3.8, r.z))

        plat = self._standing_platform(r.x, r.z)
        floor_y = (plat["top_y"] + plat["y_offset"]) if (plat is not None and not plat["sunk"]) else -10.0

        r.vy -= GRAVITY * dt
        r.y += r.vy * dt

        if plat is not None and not plat["sunk"] and r.vy <= 0 and floor_y - 0.75 <= r.y <= floor_y + 0.12:
            r.y = floor_y
            r.vy = 0.0
            r.grounded = True
        elif r.y > floor_y + 0.05:
            r.grounded = False

        r.toad.x, r.toad.y, r.toad.z = r.x, r.y, r.z
        if r.y < LAVA_Y + 0.15:
            self._disqualify_racer(r, "Fell in Lava!")

    def _tick_combat_timers(self, r: Racer, dt: float) -> None:
        if r.punch_cooldown > 0:
            r.punch_cooldown = max(0.0, r.punch_cooldown - dt)
        if r.stun_timer > 0:
            r.stun_timer = max(0.0, r.stun_timer - dt)
        if r.invincible_timer > 0:
            r.invincible_timer = max(0.0, r.invincible_timer - dt)
            # Crisp blink feedback during invincibility frames
            r.toad.root.visible = (int(r.invincible_timer * 20) % 2) == 0
        elif r.alive:
            r.toad.root.visible = True

    def _update_human(self, r: Racer, dt: float) -> None:
        inp = self.manager.input
        self._tick_combat_timers(r, dt)
        if r.punch_timer > 0:
            r.punch_timer -= dt
            if self.punch_ring is not None:
                self.punch_ring.scale = lerp(self.punch_ring.scale_x, 1.15, min(1.0, dt * 16))
            if r.punch_timer <= 0 and self.punch_ring is not None:
                self.punch_ring.visible = False

        # Cannot move, jump, or punch while hit-stunned
        if r.stun_timer > 0.0:
            return

        # After music stops & color is shown, grounded players are locked (midair keeps control!)
        ground_locked = (self.phase in ("REVEAL", "CAM_TO_CARD", "CAM_HOLD_CARD", "CAM_TO_MUSHROOM", "JUDGE", "ROUND_FADE_OUT", "ROUND_FADE_IN")) and r.grounded
        if ground_locked:
            r.vx = lerp(r.vx, 0.0, min(1.0, dt * 14.0))
            r.vz = lerp(r.vz, 0.0, min(1.0, dt * 14.0))
            if r.punch_timer <= 0:
                r.toad.play_anim("IdleRest", loop=True, speed=1.1)
            return

        mx, my = inp.get_move_vector(1)
        mag = math.sqrt(mx * mx + my * my)
        if mag > 1.0:
            mx /= mag
            my /= mag

        if inp.button_just_pressed(1, "B") and r.punch_cooldown <= 0 and self.phase == "MUSIC":
            self._trigger_punch(r)

        if mag > 0.1 and r.punch_timer <= 0:
            r.x += mx * MOVE_SPEED * dt
            r.z += my * MOVE_SPEED * dt
            r.facing_yaw = math.degrees(math.atan2(mx, my))
            r.toad.rotation_y = _lerp_angle(r.toad.rotation_y, r.facing_yaw + TOAD_FACE_YAW_OFFSET, min(1.0, dt * 14))
            if r.grounded:
                r.toad.play_anim("Walking", loop=True, speed=1.6)
        elif r.grounded and r.punch_timer <= 0:
            r.toad.play_anim("IdleRest", loop=True, speed=1.2)

        if inp.button_just_pressed(1, "A") and r.grounded and self.phase == "MUSIC":
            r.vy = JUMP_VELOCITY
            r.grounded = False
            r.toad.play_anim("Jump", loop=False, speed=1.35)
            self._play_random_sfx(get_char_sfx_pool(r.char_key, "jump", self.jump_sfx), 1.0)

    def _update_cpu(self, r: Racer, dt: float) -> None:
        self._tick_combat_timers(r, dt)
        if r.punch_timer > 0:
            r.punch_timer -= dt

        if r.stun_timer > 0.0:
            return

        # After music stops & color is shown, grounded CPUs are locked too (midair keeps control!)
        if (self.phase in ("REVEAL", "CAM_TO_CARD", "CAM_HOLD_CARD", "CAM_TO_MUSHROOM", "JUDGE", "ROUND_FADE_OUT", "ROUND_FADE_IN")) and r.grounded:
            r.vx = lerp(r.vx, 0.0, min(1.0, dt * 14.0))
            r.vz = lerp(r.vz, 0.0, min(1.0, dt * 14.0))
            if r.punch_timer <= 0:
                r.toad.play_anim("IdleRest", loop=True, speed=1.1)
            return

        if self.phase == "MUSIC":
            r.ai_wand_timer -= dt
            if r.ai_wand_timer <= 0:
                r.ai_wand_timer = random.uniform(1.0, 2.2)
                active_idxs = [i for i, p in enumerate(self.platforms) if p.get("active", True)]
                if active_idxs:
                    r.ai_target_plat = random.choice(active_idxs)
        elif self.phase == "REVEAL":
            cur_plat_cfg = self.platforms[r.ai_target_plat]
            if cur_plat_cfg["color"] == self.loser_color and r.ai_react_timer <= 0:
                if random.random() > r.ai_mistakes_chance:
                    safe_idxs = [i for i, p in enumerate(self.platforms) if p.get("active", True) and p["color"] != self.loser_color]
                    if safe_idxs:
                        r.ai_target_plat = random.choice(safe_idxs)
                r.ai_react_timer = 9.0

        target_p = self.platforms[r.ai_target_plat]["base_pos"]
        dx = target_p.x - r.x
        dz = target_p.z - r.z
        dist = math.sqrt(dx * dx + dz * dz)

        cur_plat = self._standing_platform(r.x, r.z)
        if dist > 0.45 and r.punch_timer <= 0:
            nx, nz = dx / dist, dz / dist
            if cur_plat is not None and r.grounded:
                bp = cur_plat["base_pos"]
                dist_from_center = math.sqrt((r.x - bp.x) ** 2 + (r.z - bp.z) ** 2)
                if cur_plat["color"] != self.platforms[r.ai_target_plat]["color"] and dist_from_center > PLATFORM_RADIUS - 0.55:
                    r.vy = JUMP_VELOCITY * 1.06
                    r.grounded = False
                    r.vx = nx * (CPU_SPEED * 1.05)
                    r.vz = nz * (CPU_SPEED * 1.05)
                    r.toad.play_anim("Jump", loop=False, speed=1.35)
                    self._play_random_sfx(get_char_sfx_pool(r.char_key, "jump", self.jump_sfx), 0.72)
                else:
                    r.x += nx * CPU_SPEED * dt
                    r.z += nz * CPU_SPEED * dt
                    r.toad.play_anim("Walking", loop=True, speed=1.45)
            elif not r.grounded:
                r.x += nx * CPU_SPEED * 0.92 * dt
                r.z += nz * CPU_SPEED * 0.92 * dt
            else:
                r.x += nx * CPU_SPEED * dt
                r.z += nz * CPU_SPEED * dt

            r.facing_yaw = math.degrees(math.atan2(nx, nz))
            r.toad.rotation_y = _lerp_angle(r.toad.rotation_y, r.facing_yaw + TOAD_FACE_YAW_OFFSET, min(1.0, dt * 12))
        else:
            r.vx = lerp(r.vx, 0.0, min(1.0, dt * 10.0))
            r.vz = lerp(r.vz, 0.0, min(1.0, dt * 10.0))
            if r.grounded and r.punch_timer <= 0:
                r.toad.play_anim("IdleRest", loop=True, speed=1.2)

    def _start_cam_tween(self, from_pos: Vec3, from_look: Vec3, to_pos: Vec3, to_look: Vec3, duration: float) -> None:
        self._cam_from_pos = Vec3(from_pos.x, from_pos.y, from_pos.z)
        self._cam_from_look = Vec3(from_look.x, from_look.y, from_look.z)
        self._cam_to_pos = Vec3(to_pos.x, to_pos.y, to_pos.z)
        self._cam_to_look = Vec3(to_look.x, to_look.y, to_look.z)
        self._cam_tween_t = 0.0
        self._cam_tween_dur = max(0.05, duration)

    def _step_cam_tween(self, dt: float) -> bool:
        """Advance smooth ease-out camera tween. Returns True when finished."""
        self._cam_tween_t = min(1.0, self._cam_tween_t + dt / self._cam_tween_dur)
        u = self._cam_tween_t
        e = 1.0 - (1.0 - u) ** 3  # smooth cubic ease-out
        pos = Vec3(
            lerp(self._cam_from_pos.x, self._cam_to_pos.x, e),
            lerp(self._cam_from_pos.y, self._cam_to_pos.y, e),
            lerp(self._cam_from_pos.z, self._cam_to_pos.z, e),
        )
        look = Vec3(
            lerp(self._cam_from_look.x, self._cam_to_look.x, e),
            lerp(self._cam_from_look.y, self._cam_to_look.y, e),
            lerp(self._cam_from_look.z, self._cam_to_look.z, e),
        )
        _aim_camera_level(pos, look)
        return self._cam_tween_t >= 1.0

    def _mushroom_focus_cam(self, color_name: str) -> tuple[Vec3, Vec3]:
        target_plat = next((p for p in self.platforms if p["color"] == color_name), None)
        if target_plat is None:
            return Vec3(ARENA_CAM_POS.x, ARENA_CAM_POS.y, ARENA_CAM_POS.z), Vec3(ARENA_CAM_LOOK.x, ARENA_CAM_LOOK.y, ARENA_CAM_LOOK.z)
        bp = target_plat["base_pos"]
        top_y = float(target_plat["top_y"])
        look = Vec3(bp.x, top_y + 0.10, bp.z)
        cam = Vec3(bp.x * 0.72, top_y + 2.15, bp.z - 4.45)
        return cam, look

    def _update_phase(self, dt: float) -> None:
        self.phase_timer -= dt
        # Signpost position is driven directly by Toad's exposed attach_L_hand bone

        # Handle fade-in independently of host/client
        if self.phase == "ROUND_FADE_IN":
            self._round_fade_t = min(1.0, self._round_fade_t + dt / self._round_fade_dur)
            if self.fade_overlay is not None:
                self.fade_overlay.enabled = True
                self.fade_overlay.alpha = max(0.0, 1.0 - self._round_fade_t)
            if self._round_fade_t >= 1.0:
                if self.fade_overlay is not None:
                    self.fade_overlay.alpha = 0.0
                    self.fade_overlay.enabled = False
                self.phase = "READY"
                self.phase_timer = 1.25
            return

        if net_manager.mode == "client":
            if self._start_banner_timer > 0.0:
                self._start_banner_timer -= dt
                if self._start_banner_timer <= 0.0 and self.banner_text:
                    self._start_banner_timer = 0.0
                    self.banner_text.text = ""
                    self.banner_text.visible = False
            if self.phase not in ("REVEAL", "ROUND_FADE_OUT", "ROUND_FADE_IN"):
                return

        if self.phase == "READY":
            if self.phase_timer <= 0:
                self.phase = "MUSIC"
                self.phase_timer = max(2.6, random.uniform(3.8, 6.0) - (self.round_num - 1) * 0.25)
                if self.music is not None:
                    self.music.volume = settings.music_volume
                    try:
                        self.music.play()
                    except Exception:
                        pass
                if self.banner_text:
                    self.banner_text.text = ""
                    self.banner_text.visible = False
                self._start_banner_timer = 0.0
                self.start_preset.play_start(hold_duration=0.72)
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "phase", "phase": "MUSIC", "music_idx": self._music_idx})

        elif self.phase == "MUSIC":
            if self._start_banner_timer > 0.0:
                self._start_banner_timer -= dt
                if self._start_banner_timer <= 0.0 and self.banner_text:
                    self._start_banner_timer = 0.0
                    self.banner_text.text = ""
                    self.banner_text.visible = False
            if self.phase_timer <= 0:
                self._start_banner_timer = 0.0
                self._stop_music()
                active_colors = [p["color"] for p in self._active_platforms()] or ["Red", "Blue"]
                # Keep bag strictly synced to currently active platforms (4 / 3 / 2)
                self._color_bag = [c for c in self._color_bag if c in active_colors]
                if not self._color_bag:
                    self._color_bag = list(active_colors)
                    self._color_rng.shuffle(self._color_bag)
                    # Avoid immediate back-to-back repeat across bag refill when >= 2 colors exist
                    if len(self._color_bag) >= 2 and self._color_bag[-1] == self.loser_color:
                        self._color_bag[0], self._color_bag[-1] = self._color_bag[-1], self._color_bag[0]
                self.loser_color = self._color_bag.pop()
                self._set_sign(TEX_SIGN_COLORS[self.loser_color])
                if self.sign_pivot is not None:
                    self.sign_pivot.visible = True
                    # Counter-scale against npc.actor's normalization scale so Signpost stays full world size
                    try:
                        p_scale = float(self.sign_pivot.getParent().getScale(scene).y)
                        target_s = 1.0 / max(0.05, p_scale)
                    except Exception:
                        target_s = 1.0
                    self.sign_pivot.scale = target_s * 0.05
                    self.tweens.add(
                        self.sign_pivot, "SignPop", target_s * 0.05, target_s, 0.28, "bounce",
                        setter=lambda v: setattr(self.sign_pivot, "scale", v) if self.sign_pivot is not None else None,
                    )
                self.phase = "REVEAL"
                self._reveal_elapsed = 0.0
                self.phase_timer = max(1.15, 2.2 - (self.round_num - 1) * 0.12)
                for r in self.racers:
                    r.ai_react_timer = random.uniform(0.18, 0.55)
                if self.npc:
                    if self.npc.has_anim("SignHold"):
                        self.npc.play_anim_hold_end("SignHold", speed=1.0)
                    else:
                        self.npc.play_anim("WinMinigame", loop=True, speed=1.1)
                    self.npc.set_expression(eye=TOAD_EYE_HAPPY, mouth=TOAD_MOUTH_SMILE)
                if self.banner_text:
                    self.banner_text.text = ""
                    self.banner_text.visible = False
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "phase", "phase": "REVEAL", "loser": self.loser_color})

        elif self.phase == "REVEAL":
            self._reveal_elapsed += dt
            alive = [r for r in self.racers if r.alive]
            all_landed = all(r.grounded for r in alive) if alive else True
            # Wait for every alive player to land (with a short grace beat + safety cap)
            if (self._reveal_elapsed >= 0.20 and all_landed) or self._reveal_elapsed >= 2.5:
                try:
                    cp = self.sign_card.world_position if self.sign_card is not None else Vec3(0.0, 3.25, 4.85)
                    card_look = Vec3(float(cp.x), float(cp.y) + 0.18, float(cp.z))
                    card_cam = Vec3(float(cp.x), float(cp.y) + 0.35, float(cp.z) - 4.75)
                except Exception:
                    card_cam = Vec3(0.0, 3.60, 0.10)
                    card_look = Vec3(0.0, 3.43, 4.85)
                self._start_cam_tween(ARENA_CAM_POS, ARENA_CAM_LOOK, card_cam, card_look, 0.34)
                self.phase = "CAM_TO_CARD"
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({
                        "type": "phase",
                        "phase": "CAM_TO_CARD",
                        "loser": self.loser_color,
                        "card_cam": [round(float(card_cam.x), 3), round(float(card_cam.y), 3), round(float(card_cam.z), 3)],
                        "card_look": [round(float(card_look.x), 3), round(float(card_look.y), 3), round(float(card_look.z), 3)],
                    })

        elif self.phase == "CAM_TO_CARD":
            if net_manager.mode == "client" and self._net_cam_pos is not None:
                return
            if self._step_cam_tween(dt):
                self.phase = "CAM_HOLD_CARD"
                self.phase_timer = 0.55

        elif self.phase == "CAM_HOLD_CARD":
            if self.phase_timer <= 0:
                mush_cam, mush_look = self._mushroom_focus_cam(self.loser_color)
                self._start_cam_tween(self._cam_to_pos, self._cam_to_look, mush_cam, mush_look, 0.42)
                self.phase = "CAM_TO_MUSHROOM"

        elif self.phase == "CAM_TO_MUSHROOM":
            if net_manager.mode == "client" and self._net_cam_pos is not None:
                return
            if self._step_cam_tween(dt):
                self.phase = "JUDGE"
                self.phase_timer = 1.35
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "phase", "phase": "JUDGE", "loser": self.loser_color})
                for p in self.platforms:
                    if p["color"] == self.loser_color:
                        p["sunk"] = True
                for r in self.racers:
                    if r.alive:
                        plat = self._standing_platform(r.x, r.z)
                        if plat is not None and plat["color"] == self.loser_color:
                            self._disqualify_racer(r, f"On {self.loser_color}!")
                if self.phase not in ("FINISH", "GAME_OVER") and self.banner_text:
                    self.banner_text.text = ""
                    self.banner_text.visible = False

        elif self.phase == "JUDGE":
            if self.phase_timer <= 0 and self.phase not in ("FINISH", "GAME_OVER"):
                self.phase = "ROUND_FADE_OUT"
                self._round_fade_t = 0.0
                if self.fade_overlay is not None:
                    self.fade_overlay.enabled = True
                    self.fade_overlay.alpha = 0.0

        elif self.phase == "ROUND_FADE_OUT":
            self._round_fade_t = min(1.0, self._round_fade_t + dt / self._round_fade_dur)
            if self.fade_overlay is not None:
                self.fade_overlay.enabled = True
                self.fade_overlay.alpha = self._round_fade_t
            if self._round_fade_t >= 1.0 and self.phase not in ("FINISH", "GAME_OVER"):
                self.round_num += 1
                self._start_new_round(reset_match=False)
                self._round_fade_t = 0.0
                self.phase = "ROUND_FADE_IN"
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "phase", "phase": "READY", "round": self.round_num})

    def _apply_net_racer(self, r: Racer, rd: dict[str, Any]) -> None:
        r.net_tx = float(rd.get("x", r.x))
        r.net_ty = float(rd.get("y", r.y))
        r.net_tz = float(rd.get("z", r.z))
        r.net_try = float(rd.get("ry", r.toad.rotation_y))
        if not r.net_has_target:
            r.x, r.y, r.z = r.net_tx, r.net_ty, r.net_tz
            r.toad.x, r.toad.y, r.toad.z = r.x, r.y, r.z
            r.toad.rotation_y = r.net_try
            r.net_has_target = True
        # Sync animation & facial expression (Punch, AirKick, GetsAttacked, Jump, Walking, IdleRest)
        anim = str(rd.get("anim", ""))
        if anim and anim != r.toad.current_anim:
            if anim in ("Punch", "AirKick", "GetsAttacked", "Jump"):
                spd = 1.45 if anim in ("Punch", "AirKick") else 1.35
                r.toad.play_anim(anim, loop=False, speed=spd)
                if anim in ("Punch", "AirKick"):
                    r.toad.set_expression(eye=TOAD_EYE_ANGRY, mouth=TOAD_MOUTH_OPEN)
                elif anim == "GetsAttacked":
                    r.toad.set_expression(eye=TOAD_EYE_SAD_OPEN, mouth=TOAD_MOUTH_OPEN)
            elif anim == "Walking":
                r.toad.play_anim("Walking", loop=True, speed=1.6)
                r.toad.set_expression(eye=TOAD_EYE_OPEN, mouth=TOAD_MOUTH_SMILE)
            elif anim == "IdleRest":
                r.toad.play_anim("IdleRest", loop=True, speed=1.15)
                r.toad.set_expression(eye=TOAD_EYE_OPEN, mouth=TOAD_MOUTH_SMILE)
        if "alive" in rd:
            alive_flag = bool(rd["alive"])
            if r.alive and not alive_flag:
                self._disqualify_racer(r, "Fell in Lava!")
            elif not r.alive and alive_flag and self.phase == "READY":
                r.alive = True
                r.toad.root.visible = True
                self._update_roster_hud()
        if net_manager.mode == "host" and r.alive and r.net_has_target and r.net_ty < LAVA_Y + 0.15:
            if self.phase not in ("READY", "ROUND_FADE_OUT", "ROUND_FADE_IN", "FINISH", "GAME_OVER"):
                self._disqualify_racer(r, "Fell in Lava!")

    def _smooth_net_racers(self, dt: float) -> None:
        alpha_pos = min(1.0, dt * 16.0)
        alpha_rot = min(1.0, dt * 18.0)
        for r in self.racers:
            if r.role == "Human" or not r.net_has_target:
                continue
            if net_manager.mode == "host" and r.role == "CPU":
                continue
            dist_sq = (r.net_tx - r.x) ** 2 + (r.net_ty - r.y) ** 2 + (r.net_tz - r.z) ** 2
            if dist_sq > 12.25:  # teleport (>3.5 units)
                r.x, r.y, r.z = r.net_tx, r.net_ty, r.net_tz
            else:
                r.x = lerp(r.x, r.net_tx, alpha_pos)
                r.y = lerp(r.y, r.net_ty, alpha_pos)
                r.z = lerp(r.z, r.net_tz, alpha_pos)
            r.toad.x, r.toad.y, r.toad.z = r.x, r.y, r.z
            r.toad.rotation_y = _lerp_angle(r.toad.rotation_y, r.net_try, alpha_rot)

    def _sync_network(self, dt: float) -> None:
        if net_manager.mode == "singleplayer":
            return
        for msg in net_manager.poll_messages():
            mtype = msg.get("type")
            if mtype == "mp_sfx":
                self._play_sfx_by_idx(str(msg.get("pool", "")), int(msg.get("idx", 0)), float(msg.get("vol", 1.0)))
                continue
            if mtype == "mp_sfx_req" and net_manager.mode == "host":
                pname = str(msg.get("pool", ""))
                pool = self._sfx_pools.get(pname)
                if pool:
                    pvol = float(msg.get("vol", 1.0))
                    pidx = random.randrange(len(pool))
                    self._play_sfx_by_idx(pname, pidx, pvol)
                    net_manager.broadcast_or_send({"type": "mp_sfx", "pool": pname, "idx": pidx, "vol": round(pvol, 2)})
                continue
            if mtype == "punch_fx":
                px = float(msg.get("x", 0.0))
                py = float(msg.get("y", 0.0))
                pz = float(msg.get("z", 0.0))
                pyaw = float(msg.get("yaw", 0.0))
                pslot = int(msg.get("slot", 0))
                is_air = bool(msg.get("air", False))
                self._show_punch_fx(px, py, pz, pyaw)
                for r in self.racers:
                    if r.slot == pslot and r.role != "Human":
                        an = "AirKick" if (is_air and r.toad.has_anim("AirKick")) else "Punch"
                        r.toad.play_anim(an, loop=False, speed=1.45, force_restart=True)
                        r.toad.set_expression(eye=TOAD_EYE_ANGRY, mouth=TOAD_MOUTH_OPEN)
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send(msg)
            elif mtype == "punch_hit":
                tslot = int(msg.get("target_slot", 0))
                for r in self.racers:
                    if r.slot == tslot and r.alive and r.invincible_timer <= 0.0:
                        if r.role == "Human" or net_manager.mode == "host":
                            r.vx += float(msg.get("kb_vx", 0.0))
                            r.vz += float(msg.get("kb_vz", 0.0))
                            r.vy = max(r.vy, float(msg.get("kb_vy", 3.8)))
                            r.grounded = False
                            r.stun_timer = float(msg.get("stun", HIT_STUN_DURATION))
                            r.invincible_timer = HIT_INVINCIBLE_DURATION
                        self._play_random_sfx(get_char_sfx_pool(r.char_key, "hit", self.hit_sfx_pool), 1.0 if r.role == "Human" else 0.85)
                        if r.toad.has_anim("GetsAttacked"):
                            r.toad.play_anim("GetsAttacked", loop=False, speed=1.25, force_restart=True)
                        else:
                            r.toad.play_anim("Jump", loop=False, speed=1.3, force_restart=True)
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send(msg)
            elif mtype == "player_elim" and net_manager.mode == "host":
                slot = int(msg.get("slot", 0))
                reason = str(msg.get("reason", "Fell in Lava!"))
                for r in self.racers:
                    if r.slot == slot and r.role != "Human" and r.alive:
                        self._disqualify_racer(r, reason)
            elif mtype == "player_state":
                slot = int(msg.get("slot", 0))
                for r in self.racers:
                    if r.slot == slot and r.role != "Human":
                        self._apply_net_racer(r, msg)
            elif mtype == "world_state" and net_manager.mode == "client":
                # Authoritative host snapshot for all non-local racers (CPUs + other clients) + round/phase
                rlist = msg.get("racers", [])
                for rd in rlist:
                    slot = int(rd.get("slot", 0))
                    for r in self.racers:
                        if r.slot == slot:
                            if r.role != "Human":
                                self._apply_net_racer(r, rd)
                            elif "alive" in rd:
                                alive_flag = bool(rd["alive"])
                                if r.alive and not alive_flag:
                                    r.alive = False
                                    r.toad.root.visible = False
                                    self._update_roster_hud()
                                elif not r.alive and alive_flag and self.phase == "READY":
                                    r.alive = True
                                    r.toad.root.visible = True
                                    self._update_roster_hud()
                for pd in msg.get("platforms", []):
                    cname = pd.get("color")
                    for p in self.platforms:
                        if p["color"] == cname:
                            p["active"] = bool(pd.get("active", p.get("active", True)))
                            p["sunk"] = bool(pd.get("sunk", p.get("sunk", False)))
                            p["entity"].visible = p["active"]
                            if "x" in pd and "z" in pd:
                                px, pz = float(pd["x"]), float(pd["z"])
                                p["entity"].x = px
                                p["entity"].z = pz
                                bp = p.get("base_pos")
                                if bp is not None:
                                    p["base_pos"] = Vec3(px, bp.y, pz)
                if msg.get("sign_vis"):
                    lc = str(msg.get("loser") or self.loser_color)
                    self._show_sign_with_color(lc, pop=False)
                elif self.phase in ("READY", "MUSIC") and self.sign_pivot is not None:
                    self.sign_pivot.visible = False
                h_phase = msg.get("phase")
                cam_data = msg.get("cam")
                if cam_data and h_phase in ("CAM_TO_CARD", "CAM_HOLD_CARD", "CAM_TO_MUSHROOM", "JUDGE") and self.phase not in ("FINISH", "GAME_OVER"):
                    cp = cam_data.get("pos")
                    cr = cam_data.get("rot")
                    if cp and len(cp) == 3 and cr and len(cr) == 3:
                        self._net_cam_pos = Vec3(float(cp[0]), float(cp[1]), float(cp[2]))
                        self._net_cam_rot = Vec3(float(cr[0]), float(cr[1]), float(cr[2]))
                        if self.phase != h_phase:
                            self.phase = h_phase
                elif h_phase in ("READY", "MUSIC", "REVEAL"):
                    self._net_cam_pos = None
                    self._net_cam_rot = None
                h_round = int(msg.get("round", self.round_num))
                if h_round != self.round_num:
                    self.round_num = h_round
                    if self.round_text:
                        self.round_text.text = f"Round {self.round_num}"
            elif mtype == "phase" and net_manager.mode == "client":
                ph = msg.get("phase")
                mp_log("CLIENT", f"RECV phase={ph} loser={msg.get('loser')} round={msg.get('round')}")
                if ph == "MUSIC":
                    self.phase = "MUSIC"
                    if "music_idx" in msg:
                        self._pick_random_music(int(msg["music_idx"]))
                    if self.music is not None:
                        self.music.volume = settings.music_volume
                        try:
                            self.music.play()
                        except Exception:
                            pass
                    if self.banner_text:
                        self.banner_text.text = ""
                        self.banner_text.visible = False
                    self._start_banner_timer = 0.0
                    self.start_preset.play_start(hold_duration=0.72)
                elif ph == "REVEAL":
                    self._stop_music()
                    _lc = str(msg.get("loser") or self.loser_color)
                    if _lc in TEX_SIGN_COLORS:
                        self._show_sign_with_color(_lc, pop=True)
                    self.phase = "REVEAL"
                    self._reveal_elapsed = 0.0
                    if self.banner_text:
                        self.banner_text.text = ""
                        self.banner_text.visible = False
                elif ph == "CAM_TO_CARD":
                    self._show_sign_with_color(str(msg.get("loser") or self.loser_color), pop=False)
                    h_cc = msg.get("card_cam")
                    h_cl = msg.get("card_look")
                    if h_cc and len(h_cc) == 3 and h_cl and len(h_cl) == 3:
                        card_cam = Vec3(float(h_cc[0]), float(h_cc[1]), float(h_cc[2]))
                        card_look = Vec3(float(h_cl[0]), float(h_cl[1]), float(h_cl[2]))
                    else:
                        try:
                            cp = self.sign_card.world_position if self.sign_card is not None else Vec3(0.0, 3.25, 4.85)
                            card_look = Vec3(float(cp.x), float(cp.y) + 0.18, float(cp.z))
                            card_cam = Vec3(float(cp.x), float(cp.y) + 0.35, float(cp.z) - 4.75)
                        except Exception:
                            card_cam = Vec3(0.0, 3.60, 0.10)
                            card_look = Vec3(0.0, 3.43, 4.85)
                    self._start_cam_tween(ARENA_CAM_POS, ARENA_CAM_LOOK, card_cam, card_look, 0.34)
                    self.phase = "CAM_TO_CARD"
                elif ph == "JUDGE":
                    self.loser_color = msg.get("loser", self.loser_color)
                    for p in self.platforms:
                        if p["color"] == self.loser_color:
                            p["sunk"] = True
                elif ph == "READY":
                    self._net_cam_pos = None
                    self._net_cam_rot = None
                    self.round_num = int(msg.get("round", self.round_num + 1))
                    self._start_new_round(reset_match=False)
                elif ph == "REPLAY":
                    self._net_cam_pos = None
                    self._net_cam_rot = None
                    self._start_new_round(reset_match=True)
                elif ph == "FINISH":
                    self._stop_music()
                    loser = msg.get("loser") or self.loser_color
                    if loser:
                        self._show_sign_with_color(str(loser), pop=False)
                        for p in self.platforms:
                            if p["color"] == loser:
                                p["sunk"] = True
                    er = msg.get("elim_rounds", {})
                    for r in self.racers:
                        if str(r.slot) in er:
                            r.eliminated_round = int(er[str(r.slot)])
                    eo = [int(x) for x in msg.get("elim_order", [])]
                    slot_map = {r.slot: r for r in self.racers}
                    self.elim_order = [slot_map[s] for s in eo if s in slot_map]
                    alive_map = msg.get("alive", {})
                    for r in self.racers:
                        if str(r.slot) in alive_map:
                            r.alive = bool(alive_map[str(r.slot)])
                        else:
                            r.alive = (r not in self.elim_order)
                        r.toad.root.visible = r.alive
                    self._update_roster_hud()
                    self._check_match_end(from_host=True)
                elif ph == "GAME_OVER":
                    er = msg.get("elim_rounds", {})
                    for r in self.racers:
                        if str(r.slot) in er:
                            r.eliminated_round = int(er[str(r.slot)])
                    eo = [int(x) for x in msg.get("elim_order", [])]
                    slot_map = {r.slot: r for r in self.racers}
                    self.elim_order = [slot_map[s] for s in eo if s in slot_map]
                    alive_map = msg.get("alive", {})
                    for r in self.racers:
                        if str(r.slot) in alive_map:
                            r.alive = bool(alive_map[str(r.slot)])
                        else:
                            r.alive = (r not in self.elim_order)
                        r.toad.root.visible = r.alive
                    self._update_roster_hud()
                    self.phase = "GAME_OVER"
                    self._show_results_screen()
                elif ph == "DUEL_NEXT":
                    setattr(state, "scramble_duel_winner_slot", int(msg.get("winner_slot", 0)))
                    setattr(state, "scramble_return_mode", str(msg.get("return_mode", "duel")))
                    setattr(state, "scramble_return_from_duel", True)
                    state.scramble_duel_active = False
                    state.scramble_duel_participants = []
                    setattr(state, "scramble_party_mg_active", False)
                    self.manager.change_scene("ScrambledGames")
                    return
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
                    "alive": bool(local.alive),
                })
            if net_manager.mode == "host":
                snap = [{
                    "slot": r.slot,
                    "x": round(r.x, 3),
                    "y": round(r.y, 3),
                    "z": round(r.z, 3),
                    "ry": round(r.toad.rotation_y, 1),
                    "alive": r.alive,
                    "anim": r.toad.current_anim,
                } for r in self.racers]
                plat_snap = [{
                    "color": p["color"],
                    "active": bool(p.get("active", True)),
                    "sunk": bool(p.get("sunk", False)),
                    "x": round(float(p["entity"].x), 3),
                    "y": round(float(p["entity"].y), 3),
                    "z": round(float(p["entity"].z), 3),
                } for p in self.platforms]
                net_manager.broadcast_or_send({
                    "type": "world_state",
                    "round": self.round_num,
                    "phase": self.phase,
                    "racers": snap,
                    "platforms": plat_snap,
                    "sign_vis": bool(self.sign_pivot is not None and self.sign_pivot.visible),
                    "loser": self.loser_color or "",
                    "cam": {
                        "pos": [round(camera.position.x, 2), round(camera.position.y, 2), round(camera.position.z, 2)],
                        "rot": [round(camera.rotation.x, 2), round(camera.rotation.y, 2), round(camera.rotation.z, 2)],
                    } if self.phase in ("CAM_TO_CARD", "CAM_HOLD_CARD", "CAM_TO_MUSHROOM", "JUDGE") else None,
                })
        self._smooth_net_racers(dt)
        if net_manager.mode == "client" and self._net_cam_pos is not None and self._net_cam_rot is not None:
            if self.phase in ("CAM_TO_CARD", "CAM_HOLD_CARD", "CAM_TO_MUSHROOM", "JUDGE"):
                k = min(1.0, dt * 18.0)
                camera.position = Vec3(
                    lerp(camera.position.x, self._net_cam_pos.x, k),
                    lerp(camera.position.y, self._net_cam_pos.y, k),
                    lerp(camera.position.z, self._net_cam_pos.z, k),
                )
                camera.rotation = Vec3(
                    lerp(camera.rotation.x, self._net_cam_rot.x, k),
                    _lerp_angle(camera.rotation.y, self._net_cam_rot.y, k),
                    lerp(camera.rotation.z, self._net_cam_rot.z, k),
                )

    def _update_racer_expression(self, r: Racer, dt: float) -> None:
        if not r.alive:
            return
        if self.phase == "FINISH":
            r.toad.set_expression(eye=TOAD_EYE_HAPPY, mouth=TOAD_MOUTH_SMILE)
            return
        plat = self._standing_platform(r.x, r.z)
        falling_in_lava = (not r.grounded) and (r.vy < -2.2) and (plat is None or plat.get("sunk", False) or r.y < plat["top_y"] - 0.15)
        if falling_in_lava:
            r.toad.set_expression(eye=TOAD_EYE_SAD_OPEN, mouth=TOAD_MOUTH_OPEN)
        elif r.stun_timer > 0.0:
            r.toad.set_expression(eye=TOAD_EYE_SAD_OPEN, mouth=TOAD_MOUTH_OPEN)
        elif r.punch_timer > 0.0:
            r.toad.set_expression(eye=TOAD_EYE_ANGRY, mouth=TOAD_MOUTH_OPEN)
        elif not r.grounded:
            r.toad.set_expression(eye=TOAD_EYE_OPEN, mouth=TOAD_MOUTH_OPEN)
            r.toad.update_blink(dt)
        else:
            r.toad.set_expression(eye=TOAD_EYE_OPEN, mouth=TOAD_MOUTH_SMILE)
            r.toad.update_blink(dt)

    def update(self, dt: float) -> None:
        super().update(dt)
        if self.manager.current is not self:
            return
        inp = self.manager.input
        dt = min(dt, 0.05)

        # Escape / Start / Back is now handled by the global PauseMenuPreset (no instant exit).

        if self.npc is not None:
            self.npc.update_blink(dt)
            self.npc.update_anim_loop(dt)
        if self.sign_pivot is not None and self.sign_pivot.visible:
            try:
                # Counter-rotate relative to the hand bone so the signpost stays upright facing the camera
                self.sign_pivot.setHpr(scene, 0.0, 0.0, 0.0)
            except Exception:
                pass

        if self.lava_entity is not None:
            try:
                if not self.lava_entity.isEmpty():
                    self.lava_uv[0] = (self.lava_uv[0] - 0.12 * dt) % 1.0
                    self.lava_uv[1] = (self.lava_uv[1] - 0.05 * dt) % 1.0
                    self.lava_entity.texture_offset = (self.lava_uv[0], self.lava_uv[1])
                    scroll_model_uv(self.lava_entity, self.lava_uv[0], self.lava_uv[1])
            except Exception:
                self.lava_entity = None

        for p in self.platforms:
            if not p.get("active", True):
                continue
            target_off = -1.75 if p["sunk"] else 0.0
            p["y_offset"] = lerp(p["y_offset"], target_off, min(1.0, dt * 6.0))
            p["entity"].y = p["base_y"] + p["y_offset"]

        if self.phase not in ("READY", "FINISH", "GAME_OVER") and self.racers:
            if len([r for r in self.racers if r.alive]) <= 1:
                self._check_match_end()

        if self.phase == "FINISH":
            self._sync_network(dt)
            if self.phase != "FINISH" or net_manager.mode == "client":
                return
            self.phase_timer -= dt
            if self.phase_timer <= 0:
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({
                        "type": "phase",
                        "phase": "GAME_OVER",
                        "elim_order": [r.slot for r in self.elim_order],
                        "elim_rounds": {str(r.slot): int(r.eliminated_round) for r in self.racers},
                        "alive": {str(r.slot): bool(r.alive) for r in self.racers},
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
                        import time as _t; _t.sleep(0.05)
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
                        import time as _t; _t.sleep(0.05)
                    state.scramble_duel_active = False
                    state.scramble_duel_participants = []
                    state.skip_title_to_lobby = False
                    net_manager.reset()
                    self.manager.change_scene("TitletoGame")
                self.results_preset.run_with_fade_out(_do_exit_lobby)
                return
            self._sync_network(dt)
            return

        self._sync_network(dt)
        if self.phase not in ("READY", "ROUND_FADE_OUT", "ROUND_FADE_IN"):
            for r in self.racers:
                if not r.alive:
                    continue
                if r.role == "Human":
                    self._update_human(r, dt)
                    self._apply_physics(r, dt)
                elif r.role == "CPU":
                    self._update_cpu(r, dt)
                    self._apply_physics(r, dt)
                self._update_racer_expression(r, dt)
            alive_racers = [r for r in self.racers if r.alive]
            if len(alive_racers) >= 2:
                separate_circle_actors(alive_racers, min_dist=0.88)
                for r in alive_racers:
                    r.toad.x = r.x
                    r.toad.z = r.z
                    if getattr(r, "shadow", None) is not None:
                        r.shadow.x = r.x
                        r.shadow.z = r.z
        else:
            for r in self.racers:
                self._update_racer_expression(r, dt)
            active_plats = self._active_platforms()
            if active_plats:
                alive_list = [r for r in self.racers if r.alive]
                for idx, r in enumerate(alive_list):
                    plat = active_plats[idx % len(active_plats)]
                    r.x = plat["base_pos"].x
                    r.z = plat["base_pos"].z
                    r.y = plat["top_y"] + 0.01
                    r.vx = r.vy = r.vz = 0.0
                    r.grounded = True
                    r.toad.x, r.toad.y, r.toad.z = r.x, r.y, r.z

        self._update_phase(dt)
