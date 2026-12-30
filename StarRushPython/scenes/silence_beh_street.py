"""Silence on Beh Street boss minigame ('SilenceBehStreet') on EerieHallway.glb.

Red Light / Green Light boss minigame:
- Intro starts zoomed in on the Beh's face, then pulls back to the fixed hallway camera.
- 3-2-1 countdown -> Start! graphic (StartSequencePreset, synced across host & clients).
- Players move slowly down the hallway toward the Beh during GREEN LIGHT and must stop during RED LIGHT.
- Caught moving during RED LIGHT: stunned for 1.5s and loses 3 points.
- Reaching the Beh shows the [A / B] attack prompt; arrival order grants 5, 3, 2, 1 points & damage.
- Beh has 50 HP. When HP reaches 0, runs the standard FINISH -> ResultsScreenPreset end sequence.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import random
from typing import Any

from ursina import Audio, Entity, Text, Vec3, camera, color, destroy, lerp, raycast, window
from ursina.shaders import unlit_shader

from coords import color_rgb
from data.assets import (
    TEX_FINISH_BONUS,
    FONT_PARTY_CONFETTI,
    MODEL_CHARACTERS,
    MODEL_EERIE_HALLWAY,
    MODEL_NPC_REFEREE,
    MUSIC_SILENCE_BEH_STREET,
    SFX_BEH_DEHD,
    SFX_BEH_INTRO,
    SFX_BEH_KILLED,
    SFX_BEH_LAUGH,
    SFX_TOAD_HIT_POOL,
    SFX_TOAD_JUMP_POOL,
    SFX_TOAD_WIN_POOL,
    TEX_RESULTS_BLUE_GRADIENT,
    get_char_sfx_pool,
)
from lighting import clear_scene_lighting
from model_utils import (
    separate_circle_actors,
    LeaderCrownTracker,
    AnimatedToad,
    TOAD_FACE_YAW_OFFSET,
    aim_camera_level,
    create_blob_shadow,
    lerp_angle,
    setup_scene_lighting,
)
from network import net_manager
from results_screen import ResultEntry, ResultsScreenPreset
from scenes.base import BaseScene
from settings import settings
from start_sequence import StartSequencePreset
from state import state


HALLWAY_SCALE = 0.043
BEH_MAX_HP = 50
BEH_TARGET_HEIGHT = 2.85
BEH_FACE_YAW_OFFSET = TOAD_FACE_YAW_OFFSET + 90.0  # Flipped 180 deg so Beh faces away on GREEN and toward players on RED
BEH_FACE_AWAY_RY = 0.0
BEH_FACE_PLAYERS_RY = 180.0

INTRO_DUR = 3.2
COUNTDOWN_DUR = 3.0
FINISHER_DUR = 5.0
FINISHER_BONUS = 3
FINISH_PAUSE_SECONDS = 2.2

MOVE_SPEED = 2.71  # +35% from 2.01
STRAFE_SPEED = 2.15
CAUGHT_STUN_DUR = 1.5
CAUGHT_POINT_PENALTY = 3
ATTACK_COOLDOWN = 0.55

ORDER_REWARDS = (5, 3, 2, 1)  # 1st, 2nd, 3rd, 4th player to reach the Beh


@dataclass
class _BehPlayer:
    slot: int
    char_key: str
    role: str
    toad: AnimatedToad
    shadow: Entity | None = None
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    ry: float = TOAD_FACE_YAW_OFFSET
    score: int = 0
    spawn_x: float = 0.0
    reached: bool = False
    order_rank: int = 0  # 1..4 once reached
    attacked_this_round: bool = False
    stun_t: float = 0.0
    attack_cd: float = 0.0
    attack_anim_t: float = 0.0
    moving: bool = False
    ai_stop_delay: float = 0.32
    ai_start_delay: float = 0.26
    ai_red_t: float = 0.0
    ai_green_t: float = 0.0
    ai_mistake_t: float = 0.0
    net_tx: float = 0.0
    net_tz: float = 0.0
    net_try: float = TOAD_FACE_YAW_OFFSET


class SilenceBehStreetScene(BaseScene):
    name = "SilenceBehStreet"

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self.phase: str = "INTRO"  # INTRO -> COUNTDOWN -> PLAY -> FINISH -> RESULTS
        self.intro_t: float = 0.0
        self.countdown: float = COUNTDOWN_DUR
        self.finish_timer: float = 0.0
        self.finisher_timer: float = 0.0
        self.finisher_slot: int = 0
        self._finisher_banner: Entity | None = None
        self._leader_crowns = LeaderCrownTracker(scale=0.13, y_offset=1.22)

        self.light_state: str = "GREEN"  # GREEN | WARNING | RED
        self.light_timer: float = 2.8
        self.round_num: int = 1
        self.round_reset_t: float = 0.0
        self.laugh_timer: float = 1.6
        self.beh_hp: int = BEH_MAX_HP
        self.beh_ry: float = BEH_FACE_AWAY_RY
        self.beh_target_ry: float = BEH_FACE_AWAY_RY
        self.beh_hurt_t: float = 0.0
        self.beh_base_scale: Vec3 = Vec3(1.0, 1.0, 1.0)

        # Exact interior bounds of EerieHallway.glb (HALLWAY_SCALE=0.043, rotation_y=270)
        self.hall_min_x: float = -2.35
        self.hall_max_x: float = 2.35
        self.hall_floor_y: float = 0.0
        self.spawn_z: float = -6.2
        self.beh_z: float = 11.6
        self.reach_z: float = 8.8

        self.cam_rest_pos: Vec3 = Vec3(0.0, 3.35, -15.65)
        self.cam_rest_look: Vec3 = Vec3(0.0, 2.05, 11.6)
        self.cam_intro_face_pos: Vec3 = Vec3(0.0, 4.16, 7.8)
        self.cam_intro_face_look: Vec3 = Vec3(0.0, 4.06, 11.6)

        self.map_entity: Entity | None = None
        self.beh: AnimatedToad | None = None
        self.beh_shadow: Entity | None = None
        self.players: list[_BehPlayer] = []
        self._finish_order: list[int] = []
        self.lights: list[Any] = []

        self.title_text: Text | None = None
        self.light_text: Text | None = None
        self.score_text: Text | None = None
        self.prompt_text: Text | None = None
        self.hp_bg: Entity | None = None
        self.hp_fill: Entity | None = None
        self.hp_label: Text | None = None
        self._hp_bar_w: float = 0.62

        self._punch_ring: Entity | None = None
        self._punch_ring_t: float = 0.0
        self._net_acc: float = 0.0

        self.start_preset = StartSequencePreset(self.tweens)
        self.results_preset = ResultsScreenPreset(self.tweens)
        self.finish_graphic: Entity | None = None
        self.music: Audio | None = None

    def _play_sfx(self, pool: list[str], volume: float = 0.8) -> None:
        if not pool:
            return
        try:
            Audio(random.choice(pool), autoplay=True, volume=min(1.0, settings.sfx_volume * volume))
        except Exception:
            pass

    def _play_beh_sfx(self, path: str, volume: float = 0.92, *, broadcast_kind: str | None = None) -> None:
        try:
            Audio(path, autoplay=True, volume=min(1.0, settings.sfx_volume * volume))
        except Exception:
            pass
        if broadcast_kind and net_manager.mode == "host":
            net_manager.broadcast_or_send({"type": "beh_sfx", "kind": broadcast_kind})

    def _floor_y_at(self, x: float, z: float, fallback: float | None = None) -> float:
        # Exact floor profile of EerieHallway.glb at HALLWAY_SCALE=0.043, rotation=(0, 270, 0):
        # Plane scale = 69.90554 -> effective S = 3.00594
        # Flat y=0.00 from z=-16.03 to z=3.01, linear ramp up to y=2.53 at z=13.29.
        _ = x, fallback
        if z <= 3.01:
            return 0.0
        t = max(0.0, min(1.0, (float(z) - 3.01) / (13.29 - 3.01)))
        return 2.53 * t

    def _is_local_player(self, p: _BehPlayer) -> bool:
        if net_manager.mode in ("host", "client"):
            return p.slot == int(net_manager.local_slot or 1)
        return p.role == "Human"

    def _reward_for_rank(self, rank: int) -> int:
        idx = max(0, min(len(ORDER_REWARDS) - 1, int(rank) - 1))
        return ORDER_REWARDS[idx]

    def _build_slot_list(self) -> list[dict[str, Any]]:
        cp = state.StoredValues.CharacterPlayers
        pi = state.PlayerIdentification
        raw_chars = [cp.CharacterP1, cp.CharacterP2, cp.CharacterP3, cp.CharacterP4]
        raw_roles = [pi.AssignP1, pi.AssignP2, pi.AssignP3, pi.AssignP4]
        pool = ["RedToad", "BlueToad", "GreenToad", "YellowToad", "VoidClassic", "Meh"]
        is_mp = net_manager.mode in ("host", "client")
        local_slot = int(net_manager.local_slot or 1) if is_mp else 1
        human_slots = {
            int(s) for s, info in (net_manager.slots or {}).items()
            if str(info.get("type", "")).lower() == "human"
        } or ({1, 2} if is_mp else {1})
        used: set[str] = set()
        resolved: list[dict[str, Any]] = []
        for i in range(4):
            slot = i + 1
            ck = str(raw_chars[i] or "").strip()
            if ck not in MODEL_CHARACTERS:
                ck = next((c for c in pool if c not in used), pool[i % len(pool)])
            used.add(ck)
            if is_mp:
                if slot == local_slot:
                    role = "Human"
                elif slot in human_slots:
                    role = "Remote"
                else:
                    role = "Computer"
            else:
                role = str(raw_roles[i] or ("Human" if i == 0 else "Computer"))
                if role not in ("Human", "Remote", "Net"):
                    role = "Computer"
            resolved.append({"slot": slot, "char_key": ck, "role": role})
        return resolved

    def _spawn_arena(self) -> None:
        window.color = color.rgba(*color_rgb(16, 14, 22))
        self.lights = setup_scene_lighting("lava_fortress")

        mp = self.track(Entity(
            model=MODEL_EERIE_HALLWAY,
            position=(0.0, 0.0, 0.0),
            rotation=(0.0, 270.0, 0.0),
            scale=(HALLWAY_SCALE, HALLWAY_SCALE, HALLWAY_SCALE),
            collider="mesh",
            double_sided=True,
        ))
        self.map_entity = mp

        # Exact interior bounds of EerieHallway.glb (HALLWAY_SCALE=0.043, rotation_y=270).
        # Avoids getTightBounds() because Plane.001/002/003 extend below y=0 and pollute min_y.
        cx = 0.0
        self.hall_min_x = -2.35
        self.hall_max_x = 2.35
        self.hall_floor_y = 0.0
        self.spawn_z = -6.2
        self.beh_z = 11.6
        self.reach_z = 8.8
        beh_fy = self._floor_y_at(cx, self.beh_z)
        self.cam_rest_pos = Vec3(cx, 3.35, -15.65)
        self.cam_rest_look = Vec3(cx, beh_fy - 0.05, self.beh_z)
        self.cam_intro_face_pos = Vec3(cx, beh_fy + 2.05, self.beh_z - 3.8)
        self.cam_intro_face_look = Vec3(cx, beh_fy + 1.95, self.beh_z)

        # Spawn Beh boss at the far end of the hallway (facing away on Green Light)
        beh_x = 0.5 * (self.hall_min_x + self.hall_max_x)
        beh_y = self._floor_y_at(beh_x, self.beh_z, self.hall_floor_y)
        try:
            beh = AnimatedToad(
                MODEL_NPC_REFEREE,
                position=(beh_x, beh_y, self.beh_z),
                target_height=BEH_TARGET_HEIGHT,
            )
            beh.rotation_y = BEH_FACE_AWAY_RY + BEH_FACE_YAW_OFFSET
            beh.play_anim("IdleRest", loop=True, speed=1.0)
            self.beh = beh
            self.beh_base_scale = Vec3(beh.root.scale_x, beh.root.scale_y, beh.root.scale_z)
            self.beh_shadow = self.track(create_blob_shadow((beh_x, beh_y + 0.03, self.beh_z), scale=1.75))
        except Exception:
            self.beh = None
            self.beh_shadow = None

    def _spawn_players(self) -> None:
        for p in self.players:
            try:
                p.toad.destroy()
            except Exception:
                pass
        self.players.clear()
        self._finish_order.clear()

        slots = self._build_slot_list()
        xs = [-1.65 + (3.30 * i / 3.0) for i in range(4)]
        for i, sd in enumerate(slots):
            px, pz = xs[i], self.spawn_z
            py = self._floor_y_at(px, pz, self.hall_floor_y)
            m_path = MODEL_CHARACTERS.get(sd["char_key"], MODEL_CHARACTERS["BaseToad"])
            toad = AnimatedToad(m_path, position=(px, py, pz), target_height=1.08)
            toad.rotation_y = TOAD_FACE_YAW_OFFSET
            toad.play_anim("IdleRest", loop=True, speed=1.0)
            sh = self.track(create_blob_shadow((px, py + 0.03, pz), scale=0.88))
            self.players.append(_BehPlayer(
                slot=int(sd["slot"]),
                char_key=str(sd["char_key"]),
                role=str(sd["role"]),
                toad=toad,
                shadow=sh,
                x=px,
                y=py,
                z=pz,
                spawn_x=px,
                ry=TOAD_FACE_YAW_OFFSET,
                ai_stop_delay=random.uniform(0.06, 0.24),
                net_tx=px,
                net_tz=pz,
                net_try=TOAD_FACE_YAW_OFFSET,
            ))

    def _build_hud(self) -> None:
        self.title_text = self.track(Text(
            text="SILENCE ON BEH STREET",
            origin=(0, 0),
            position=(0.0, 0.44, -0.45),
            scale=1.18,
            color=color.rgba(*color_rgb(255, 224, 102)),
            font=FONT_PARTY_CONFETTI,
        ))
        self.hp_bg = self.track(Entity(
            parent=camera.ui,
            model="quad",
            color=color.rgba(*color_rgb(28, 22, 34, 220)),
            position=(0.0, 0.375, -0.42),
            scale=(self._hp_bar_w, 0.038),
            shader=unlit_shader,
        ))
        self.hp_fill = self.track(Entity(
            parent=camera.ui,
            model="quad",
            color=color.rgba(*color_rgb(218, 66, 202, 255)),
            position=(0.0, 0.375, -0.43),
            scale=(self._hp_bar_w - 0.012, 0.026),
            shader=unlit_shader,
        ))
        self.hp_label = self.track(Text(
            text=f"BEH HP: {BEH_MAX_HP}/{BEH_MAX_HP}",
            origin=(0, 0),
            position=(0.0, 0.375, -0.45),
            scale=0.68,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        self.light_text = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0.0, 0.295, -0.45),
            scale=1.35,
            color=color.rgba(*color_rgb(80, 255, 110)),
            font=FONT_PARTY_CONFETTI,
        ))
        self.score_text = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0.0, -0.41, -0.45),
            scale=0.82,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        self.prompt_text = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0.0, -0.31, -0.45),
            scale=1.25,
            color=color.rgba(*color_rgb(255, 232, 86)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._refresh_hud()

    def _set_hud_visible(self, visible: bool) -> None:
        vis = bool(visible)
        for elem in (
            self.title_text,
            self.hp_bg,
            self.hp_fill,
            self.hp_label,
            self.light_text,
            self.score_text,
            self.prompt_text,
        ):
            if elem is not None:
                try:
                    elem.visible = vis
                except Exception:
                    pass

    def _refresh_hud(self) -> None:
        hp = max(0, min(BEH_MAX_HP, int(self.beh_hp)))
        frac = hp / float(BEH_MAX_HP)
        if self.hp_fill is not None:
            inner_w = self._hp_bar_w - 0.012
            cur_w = max(0.001, inner_w * frac)
            self.hp_fill.scale_x = cur_w
            self.hp_fill.x = -inner_w * 0.5 + cur_w * 0.5
            self.hp_fill.visible = (hp > 0 and self.phase not in ("FINISH", "RESULTS"))
        if self.hp_label is not None:
            self.hp_label.text = f"BEH HP: {hp}/{BEH_MAX_HP}"
        if self.light_text is not None:
            # Hidden intentionally so players rely strictly on the audio cue
            self.light_text.text = ""
            self.light_text.enabled = False
        if self.score_text is not None and self.players:
            self.score_text.text = "   ".join(
                f"P{p.slot}: {p.score}" + (f" (#{p.order_rank})" if p.reached else "")
                for p in self.players
            )
        if self.prompt_text is not None:
            local_p = next((p for p in self.players if self._is_local_player(p)), None)
            if self.round_reset_t > 0.0 and self.beh_hp > 0:
                self.prompt_text.text = f"ROUND {self.round_num} COMPLETE! RESETTING..."
                self.prompt_text.color = color.rgba(*color_rgb(130, 225, 255))
            elif self.phase == "PLAY" and local_p is not None and local_p.reached and self.beh_hp > 0:
                if local_p.attacked_this_round:
                    self.prompt_text.text = "ATTACKED! WAITING FOR OTHERS..."
                    self.prompt_text.color = color.rgba(*color_rgb(180, 220, 255))
                else:
                    dmg = self._reward_for_rank(local_p.order_rank)
                    self.prompt_text.text = f"[A / B] ATTACK BEH!  (+{dmg} PTS / DMG)"
                    self.prompt_text.color = color.rgba(*color_rgb(255, 232, 86))
            elif self.phase == "PLAY" and local_p is not None and local_p.stun_t > 0.0:
                self.prompt_text.text = "CAUGHT! STUNNED! (-3 PTS)"
                self.prompt_text.color = color.rgba(*color_rgb(255, 86, 86))
            else:
                self.prompt_text.text = ""
                self.prompt_text.color = color.rgba(*color_rgb(255, 232, 86))

    def _show_punch_fx(self, x: float, y: float, z: float, ry: float) -> None:
        if self._punch_ring is None:
            self._punch_ring = self.track(Entity(
                model="circle",
                color=color.rgba(255, 255, 255, 0.90),
                scale=0.1,
                rotation_x=90,
                visible=False,
                shader=unlit_shader,
            ))
        rad = math.radians(ry - TOAD_FACE_YAW_OFFSET)
        fx, fz = math.sin(rad), math.cos(rad)
        self._punch_ring.visible = True
        self._punch_ring.position = Vec3(x + fx * 0.78, y + 0.55, z + fz * 0.78)
        self._punch_ring.scale = 0.28
        self._punch_ring_t = 0.26

    def on_enter(self) -> None:
        self.phase = "INTRO"
        self.intro_t = 0.0
        self.countdown = COUNTDOWN_DUR
        self.finish_timer = 0.0
        self.light_state = "GREEN"
        self.light_timer = 3.0
        self.beh_hp = BEH_MAX_HP
        self.beh_ry = BEH_FACE_AWAY_RY
        self.beh_target_ry = BEH_FACE_AWAY_RY
        self.beh_hurt_t = 0.0
        self._punch_ring = None
        self._punch_ring_t = 0.0
        self._net_acc = 0.0

        self.round_num = 1
        self.round_reset_t = 0.0
        self.laugh_timer = random.uniform(1.1, 2.2)
        self._spawn_arena()
        self._spawn_players()
        self._build_hud()
        aim_camera_level(self.cam_intro_face_pos, self.cam_intro_face_look)
        self._play_beh_sfx(SFX_BEH_INTRO, 0.95)
        self.results_preset.start_fade_in(0.50)

    def _begin_countdown(self) -> None:
        self.phase = "COUNTDOWN"
        self.countdown = COUNTDOWN_DUR
        self.start_preset.show_countdown(3, 0.0)
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({"type": "beh_phase", "phase": "COUNTDOWN"})

    def _begin_play(self) -> None:
        self.phase = "PLAY"
        self.light_state = "GREEN"
        self.light_timer = random.uniform(2.6, 4.0)
        self.beh_target_ry = BEH_FACE_AWAY_RY
        self.start_preset.hide_countdown()
        self.start_preset.play_start(hold_duration=0.72)
        if self.music is None:
            try:
                self.music = Audio(
                    MUSIC_SILENCE_BEH_STREET,
                    loop=True,
                    autoplay=True,
                    volume=min(1.0, settings.music_volume * 0.85),
                )
            except Exception:
                self.music = None
        self._refresh_hud()
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({"type": "beh_phase", "phase": "PLAY"})

    def _reset_round(self, *, from_net: bool = False) -> None:
        self.round_num += 1
        self.round_reset_t = 0.0
        self.light_state = "GREEN"
        self.light_timer = random.uniform(2.6, 4.0)
        self.laugh_timer = random.uniform(1.0, 2.2)
        self.beh_target_ry = BEH_FACE_AWAY_RY
        self._finish_order.clear()
        for p in self.players:
            p.x = p.net_tx = p.spawn_x
            p.z = p.net_tz = self.spawn_z
            p.y = self._floor_y_at(p.x, p.z, self.hall_floor_y)
            p.ry = p.net_try = TOAD_FACE_YAW_OFFSET
            p.moving = False
            p.reached = False
            p.order_rank = 0
            p.attacked_this_round = False
            p.ai_red_t = 0.0
            p.ai_green_t = 0.0
            p.ai_start_delay = random.uniform(0.18, 0.52)
            p.stun_t = 0.0
            p.attack_cd = 0.0
            p.attack_anim_t = 0.0
            p.toad.play_anim("IdleRest", loop=True, speed=1.0)
        self._refresh_hud()
        if not from_net and net_manager.mode == "host":
            net_manager.broadcast_or_send({"type": "beh_phase", "phase": "ROUND_RESET"})

    def _perform_attack(self, p: _BehPlayer, *, from_net: bool = False) -> None:
        if not p.reached or self.beh_hp <= 0 or (p.attacked_this_round and not from_net) or (p.attack_cd > 0.0 and not from_net):
            return
        p.attacked_this_round = True
        p.attack_cd = ATTACK_COOLDOWN
        p.attack_anim_t = 0.36
        p.toad.play_anim("Punch" if p.toad.has_anim("Punch") else "Walking", loop=False, speed=1.35, force_restart=True)
        self._show_punch_fx(p.x, p.y, p.z, p.ry)
        self.beh_hurt_t = 0.32
        if self.beh is not None and self.beh.has_anim("GetsAttacked"):
            self.beh.play_anim("GetsAttacked", loop=False, speed=1.25, force_restart=True)
        self._play_beh_sfx(SFX_BEH_KILLED, 0.92)
        self._refresh_hud()

        if from_net:
            return
        if net_manager.mode == "client":
            net_manager.broadcast_or_send({"type": "beh_attack", "slot": p.slot})
            return

        dmg = self._reward_for_rank(p.order_rank)
        p.score += dmg
        self.beh_hp = max(0, self.beh_hp - dmg)
        self._refresh_hud()
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "beh_attack_fx",
                "slot": p.slot,
                "score": int(p.score),
                "hp": int(self.beh_hp),
                "attacked": True,
            })
        if self.beh_hp <= 0:
            self._trigger_finisher(p.slot)
        elif self.players and all(pl.attacked_this_round for pl in self.players):
            self.round_reset_t = 1.2
            self._refresh_hud()

    def _catch_moving(self, p: _BehPlayer, *, from_net: bool = False) -> None:
        if p.stun_t > 0.0 or p.reached:
            return
        p.stun_t = CAUGHT_STUN_DUR
        p.moving = False
        p.score = max(0, p.score - CAUGHT_POINT_PENALTY)
        p.z = max(self.spawn_z, p.z - 0.65)
        if p.toad.has_anim("GetsAttacked"):
            p.toad.play_anim("GetsAttacked", loop=False, speed=1.25, force_restart=True)
        self._play_beh_sfx(SFX_BEH_DEHD, 0.95)
        self._refresh_hud()
        if not from_net and net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "beh_caught",
                "slot": p.slot,
                "score": int(p.score),
                "z": round(p.z, 3),
            })

    def _trigger_finisher(self, killer_slot: int, *, from_net: bool = False) -> None:
        if self.phase in ("FINISHER", "FINISH", "RESULTS"):
            return
        self.beh_hp = 0
        self.finisher_slot = int(killer_slot)
        self.finisher_timer = FINISHER_DUR
        self.phase = "FINISHER"
        if not from_net:
            kp = next((x for x in self.players if x.slot == self.finisher_slot), None)
            if kp is not None:
                kp.score += FINISHER_BONUS
        self._refresh_hud()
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
        # True slow-motion playback on Beh and all player actors
        try:
            if self.beh is not None and self.beh.actor is not None:
                self.beh.actor.setPlayRate(0.22, self.beh.current_anim or "IdleRest")
        except Exception:
            pass
        for _pl in self.players:
            try:
                if _pl.toad is not None and _pl.toad.actor is not None:
                    _pl.toad.actor.setPlayRate(0.25, _pl.toad.current_anim or "IdleRest")
            except Exception:
                pass
        self._play_sfx([SFX_BEH_DEHD], 0.95)
        if not from_net and net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "beh_phase",
                "phase": "FINISHER",
                "finisher_slot": self.finisher_slot,
                "scores": {str(pl.slot): int(pl.score) for pl in self.players},
            })

    def _trigger_finish(self, *, from_net: bool = False) -> None:
        if self.phase in ("FINISH", "RESULTS"):
            return
        if self._finisher_banner is not None:
            self._finisher_banner.enabled = False
        try:
            if self.beh is not None and self.beh.actor is not None:
                self.beh.actor.setPlayRate(1.0, self.beh.current_anim or "IdleRest")
        except Exception:
            pass
        for _pl in self.players:
            try:
                if _pl.toad is not None and _pl.toad.actor is not None:
                    _pl.toad.actor.setPlayRate(1.0, _pl.toad.current_anim or "IdleRest")
            except Exception:
                pass
        self.beh_hp = 0
        self.phase = "FINISH"
        self.finish_timer = FINISH_PAUSE_SECONDS
        if self.music is not None:
            try:
                self.music.stop()
            except Exception:
                pass
            self.music = None
        self.start_preset.clear()
        self._set_hud_visible(False)
        self.finish_graphic = self.results_preset.start_finish()
        if net_manager.mode == "host" and not from_net:
            net_manager.broadcast_or_send({
                "type": "beh_phase",
                "phase": "FINISH",
                "scores": {str(p.slot): int(p.score) for p in self.players},
            })

    def _enter_results(self) -> None:
        if self.phase == "RESULTS":
            return
        self.phase = "RESULTS"
        self._set_hud_visible(False)
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "beh_phase",
                "phase": "RESULTS",
                "scores": {str(p.slot): int(p.score) for p in self.players},
            })
        ordered = sorted(self.players, key=lambda x: (-x.score, x.order_rank or 9, x.slot))
        entries: list[ResultEntry] = []
        last_score = None
        cur_place = 0
        for idx, p in enumerate(ordered):
            if p.score != last_score:
                cur_place = idx + 1
                last_score = p.score
            entries.append(ResultEntry(
                slot=p.slot,
                role=p.role,
                char_key=p.char_key,
                place=cur_place,
            ))
        max_sc = max((p.score for p in self.players), default=0)
        setattr(state, "scramble_boss_winner_slots", [int(p.slot) for p in self.players if p.score == max_sc])
        is_party = bool(getattr(state, "scramble_party_mg_active", False) or getattr(state, "scramble_duel_active", False))
        self.results_preset.show(
            entries,
            finish_graphic=self.finish_graphic,
            cam_pos=Vec3(camera.position.x, camera.position.y, camera.position.z),
            is_team_mode=False,
            is_party_mode=is_party,
            on_play_sfx=self._play_sfx,
            backdrop_texture=TEX_RESULTS_BLUE_GRADIENT,
        )
        self.finish_graphic = None

    def _poll_net(self) -> None:
        if net_manager.mode not in ("host", "client"):
            return
        for msg in net_manager.poll_messages():
            mt = msg.get("type")
            if mt == "phase" and msg.get("phase") == "EXIT" and net_manager.mode == "client":
                ResultsScreenPreset.handle_client_exit(self.manager, msg)
                return
            if mt == "phase" and msg.get("phase") == "EXIT_MG_SELECT" and net_manager.mode == "client":
                ResultsScreenPreset.handle_client_exit_to_mg_select(self.manager, msg)
                return
            if mt == "phase" and msg.get("phase") == "EXIT_LOBBY" and net_manager.mode == "client":
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")
                return
            if mt == "phase" and msg.get("phase") == "REPLAY" and net_manager.mode == "client":
                self.manager.change_scene(self.name)
                return
            if mt == "phase" and msg.get("phase") == "NEXT" and net_manager.mode == "client":
                setattr(state, "scramble_boss_winner_slots", [int(s) for s in (msg.get("winner_slots") or [])])
                setattr(state, "scramble_return_mode", "boss_mg")
                setattr(state, "scramble_return_from_duel", True)
                state.scramble_duel_active = False
                state.scramble_duel_participants = []
                setattr(state, "scramble_party_mg_active", False)
                self.manager.change_scene("ScrambledGames")
                return
            if mt == "exit_lobby" and net_manager.mode == "client":
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")
                return
            if mt == "mp_replay" and net_manager.mode == "client":
                self.manager.change_scene(self.name)
                return
            if mt == "beh_phase" and net_manager.mode == "client":
                ph = str(msg.get("phase", ""))
                if isinstance(msg.get("scores"), dict):
                    for p in self.players:
                        if str(p.slot) in msg["scores"]:
                            p.score = int(msg["scores"][str(p.slot)])
                if ph == "COUNTDOWN" and self.phase == "INTRO":
                    self._begin_countdown()
                elif ph == "PLAY" and self.phase in ("INTRO", "COUNTDOWN"):
                    self._begin_play()
                elif ph == "FINISHER" and self.phase not in ("FINISHER", "FINISH", "RESULTS"):
                    self._trigger_finisher(int(msg.get("finisher_slot", 1)), from_net=True)
                elif ph == "FINISH" and self.phase not in ("FINISH", "RESULTS"):
                    self._trigger_finish(from_net=True)
                elif ph == "RESULTS" and self.phase != "RESULTS":
                    self._enter_results()
                elif ph == "ROUND_RESET":
                    self._reset_round(from_net=True)
            elif mt == "beh_input" and net_manager.mode == "host":
                sl = int(msg.get("slot", 0))
                p = next((x for x in self.players if x.slot == sl), None)
                if p is not None and not self._is_local_player(p):
                    if p.stun_t <= 0.0 and not p.reached:
                        p.x = p.net_tx = max(self.hall_min_x, min(self.hall_max_x, float(msg.get("x", p.x))))
                        p.z = p.net_tz = max(self.spawn_z - 0.5, min(self.reach_z, float(msg.get("z", p.z))))
                        p.ry = p.net_try = float(msg.get("ry", p.ry))
                        p.moving = bool(msg.get("moving", False))
                        if self.light_state == "RED" and p.moving:
                            self._catch_moving(p)
                        elif p.z >= self.reach_z - 0.05 and not p.reached:
                            p.reached = True
                            self._finish_order.append(p.slot)
                            p.order_rank = len(self._finish_order)
                            p.moving = False
                            self._refresh_hud()
            elif mt == "beh_attack" and net_manager.mode == "host":
                sl = int(msg.get("slot", 0))
                p = next((x for x in self.players if x.slot == sl), None)
                if p is not None and p.reached and self.beh_hp > 0:
                    self._perform_attack(p)
            elif mt == "beh_attack_fx" and net_manager.mode == "client":
                sl = int(msg.get("slot", 0))
                self.beh_hp = max(0, int(msg.get("hp", self.beh_hp)))
                p = next((x for x in self.players if x.slot == sl), None)
                if p is not None:
                    p.score = int(msg.get("score", p.score))
                    p.attacked_this_round = bool(msg.get("attacked", True))
                    if not self._is_local_player(p):
                        self._perform_attack(p, from_net=True)
                self._refresh_hud()
            elif mt == "beh_sfx" and net_manager.mode == "client":
                kind = str(msg.get("kind", ""))
                if kind == "laugh":
                    self._play_beh_sfx(SFX_BEH_LAUGH, 0.90)
                elif kind == "dehd":
                    self._play_beh_sfx(SFX_BEH_DEHD, 0.95)
                elif kind == "killed":
                    self._play_beh_sfx(SFX_BEH_KILLED, 0.92)
            elif mt == "beh_caught" and net_manager.mode == "client":
                sl = int(msg.get("slot", 0))
                p = next((x for x in self.players if x.slot == sl), None)
                if p is not None:
                    p.score = int(msg.get("score", max(0, p.score - CAUGHT_POINT_PENALTY)))
                    if "z" in msg:
                        p.z = p.net_tz = float(msg["z"])
                    self._catch_moving(p, from_net=True)
                self._refresh_hud()
            elif mt == "beh_state" and net_manager.mode == "client":
                self.beh_hp = max(0, int(msg.get("hp", self.beh_hp)))
                self.light_state = str(msg.get("light", self.light_state))
                self.beh_target_ry = float(msg.get("beh_ry", self.beh_target_ry))
                h_phase = str(msg.get("phase", "") or "")
                if h_phase == "PLAY" and self.phase in ("INTRO", "COUNTDOWN"):
                    self._begin_play()
                elif h_phase == "COUNTDOWN" and self.phase == "INTRO":
                    self._begin_countdown()
                if isinstance(msg.get("order"), list):
                    self._finish_order = [int(x) for x in msg["order"]]
                for pd in msg.get("players", []):
                    sl = int(pd.get("slot", 0))
                    p = next((x for x in self.players if x.slot == sl), None)
                    if p is None:
                        continue
                    hx = float(pd.get("x", p.x))
                    hz = float(pd.get("z", p.z))
                    hry = float(pd.get("ry", p.ry))
                    h_reached = bool(pd.get("reached", p.reached))
                    p.score = int(pd.get("score", p.score))
                    p.reached = h_reached
                    p.order_rank = int(pd.get("rank", p.order_rank))
                    p.attacked_this_round = bool(pd.get("attacked", p.attacked_this_round))
                    if "stun_t" in pd:
                        h_stun = float(pd.get("stun_t", 0.0))
                        if h_stun > 0.05 or p.stun_t <= 0.05:
                            p.stun_t = h_stun
                    if not self._is_local_player(p):
                        p.net_tx = hx
                        p.net_tz = hz
                        p.net_try = hry
                        p.moving = bool(pd.get("moving", False))
                    else:
                        # Reconcile local client if reached or significantly drifted from host
                        if (h_reached and abs(p.z - hz) > 0.65) or abs(p.z - hz) > 2.2 or abs(p.x - hx) > 1.8:
                            p.x = p.net_tx = hx
                            p.z = p.net_tz = hz
                            p.ry = p.net_try = hry
                self._refresh_hud()

    def update(self, dt: float) -> None:
        super().update(dt)
        if self.manager.current is not self:
            return
        dt = min(float(dt), 0.05)
        inp = self.manager.input
        self._poll_net()
        if self.manager.current is not self:
            return

        if self._punch_ring_t > 0.0 and self._punch_ring is not None:
            self._punch_ring_t = max(0.0, self._punch_ring_t - dt)
            self._punch_ring.scale = lerp(self._punch_ring.scale_x, 1.18, min(1.0, dt * 16.0))
            if self._punch_ring_t <= 0.0:
                self._punch_ring.visible = False

        # Smooth Beh rotation toward target (facing away on GREEN, facing players on RED)
        self.beh_ry = lerp_angle(self.beh_ry, self.beh_target_ry, min(1.0, dt * 9.5))
        if self.beh is not None:
            self.beh.rotation_y = self.beh_ry + BEH_FACE_YAW_OFFSET
            self.beh.update_anim_loop(dt)
            if self.beh_hurt_t > 0.0:
                self.beh_hurt_t = max(0.0, self.beh_hurt_t - dt)
                if self.beh_hurt_t <= 0.0:
                    self.beh.play_anim("IdleRest", loop=True, speed=1.0)

        if self.phase == "INTRO":
            self.intro_t += dt
            if self.intro_t < 1.25:
                aim_camera_level(self.cam_intro_face_pos, self.cam_intro_face_look)
            else:
                u = max(0.0, min(1.0, (self.intro_t - 1.25) / max(0.1, INTRO_DUR - 1.25)))
                ease = u * u * (3.0 - 2.0 * u)
                pos = Vec3(
                    lerp(self.cam_intro_face_pos.x, self.cam_rest_pos.x, ease),
                    lerp(self.cam_intro_face_pos.y, self.cam_rest_pos.y, ease),
                    lerp(self.cam_intro_face_pos.z, self.cam_rest_pos.z, ease),
                )
                look = Vec3(
                    lerp(self.cam_intro_face_look.x, self.cam_rest_look.x, ease),
                    lerp(self.cam_intro_face_look.y, self.cam_rest_look.y, ease),
                    lerp(self.cam_intro_face_look.z, self.cam_rest_look.z, ease),
                )
                aim_camera_level(pos, look)
            if net_manager.mode != "client" and self.intro_t >= INTRO_DUR:
                self._begin_countdown()

        elif self.phase == "FINISHER":
            self.finisher_timer -= dt
            elapsed = max(0.0, FINISHER_DUR - self.finisher_timer)
            u = max(0.0, min(1.0, elapsed / FINISHER_DUR))
            ease = u * u * (3.0 - 2.0 * u)
            # Safe hallway slow-mo zoom: stays centered inside walls (x=0) & well back from players/Beh (z <= 1.2)
            beh_fy = self._floor_y_at(0.0, 11.6)
            safe_end_pos = Vec3(0.0, beh_fy + 1.85, 1.2)
            safe_end_look = Vec3(0.0, beh_fy + 1.25, 11.6)
            zoom_pos = Vec3(
                lerp(self.cam_rest_pos.x, safe_end_pos.x, ease),
                lerp(self.cam_rest_pos.y, safe_end_pos.y, ease),
                lerp(self.cam_rest_pos.z, safe_end_pos.z, ease),
            )
            zoom_look = Vec3(
                lerp(self.cam_rest_look.x, safe_end_look.x, ease),
                lerp(self.cam_rest_look.y, safe_end_look.y, ease),
                lerp(self.cam_rest_look.z, safe_end_look.z, ease),
            )
            aim_camera_level(zoom_pos, zoom_look)
            if self._finisher_banner is not None:
                _ps = 1.0 + math.sin(elapsed * 5.0) * 0.045
                self._finisher_banner.scale = (0.66 * _ps, (0.66 / 2.884) * _ps)
            if self.beh is not None:
                self.beh.root.rotation_y = self.beh_ry + math.sin(elapsed * 4.2) * 16.0
            if self.finisher_timer <= 0.0:
                if self._finisher_banner is not None:
                    self._finisher_banner.enabled = False
                # Restore normal animation playback rate before FINISH
                try:
                    if self.beh is not None and self.beh.actor is not None:
                        self.beh.actor.setPlayRate(1.0, self.beh.current_anim or "IdleRest")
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

        elif self.phase == "COUNTDOWN":
            aim_camera_level(self.cam_rest_pos, self.cam_rest_look)
            self.countdown, _sec, done = self.start_preset.tick_countdown(dt, self.countdown)
            if done and net_manager.mode != "client":
                self._begin_play()

        elif self.phase == "PLAY":
            aim_camera_level(self.cam_rest_pos, self.cam_rest_look)
            if self.round_reset_t > 0.0:
                self.round_reset_t = max(0.0, self.round_reset_t - dt)
                if self.round_reset_t <= 0.0 and net_manager.mode != "client":
                    self._reset_round()
            elif net_manager.mode != "client":
                if self.light_state in ("GREEN", "WARNING"):
                    self.laugh_timer -= dt
                    if self.laugh_timer <= 0.0:
                        self.laugh_timer = random.uniform(2.4, 5.2)
                        if random.random() < 0.58:
                            self._play_beh_sfx(SFX_BEH_LAUGH, 0.90, broadcast_kind="laugh")
                self.light_timer -= dt
                if self.light_timer <= 0.0:
                    if self.light_state == "GREEN":
                        self.light_state = "WARNING"
                        self.light_timer = 0.48
                    elif self.light_state == "WARNING":
                        self.light_state = "RED"
                        self.beh_target_ry = BEH_FACE_PLAYERS_RY
                        self.light_timer = random.uniform(1.8, 2.9)
                        for pl in self.players:
                            pl.ai_red_t = 0.0
                            # Realistic human-like stop reaction delay (sometimes slips past the turn)
                            pl.ai_stop_delay = random.uniform(0.08, 0.56) if random.random() < 0.65 else random.uniform(0.02, 0.14)
                    else:
                        self.light_state = "GREEN"
                        self.beh_target_ry = BEH_FACE_AWAY_RY
                        self.light_timer = random.uniform(2.5, 4.0)
                        self.laugh_timer = random.uniform(1.0, 2.6)
                        for pl in self.players:
                            pl.ai_green_t = 0.0
                            pl.ai_start_delay = random.uniform(0.18, 0.52)
                    self._refresh_hud()

            for p in self.players:
                if p.stun_t > 0.0:
                    p.stun_t = max(0.0, p.stun_t - dt)
                if p.attack_cd > 0.0:
                    p.attack_cd = max(0.0, p.attack_cd - dt)
                if p.attack_anim_t > 0.0:
                    p.attack_anim_t = max(0.0, p.attack_anim_t - dt)

                if self._is_local_player(p):
                    if p.reached:
                        p.moving = False
                        if not p.attacked_this_round and self.round_reset_t <= 0.0 and (inp.button_just_pressed(1, "A") or inp.button_just_pressed(1, "B")):
                            self._perform_attack(p)
                    elif p.stun_t <= 0.0:
                        sx, sy = inp.get_move_vector(1)
                        moving = (abs(float(sx)) > 0.12 or abs(float(sy)) > 0.12)
                        p.moving = moving
                        if moving:
                            p.x = max(self.hall_min_x, min(self.hall_max_x, p.x + float(sx) * STRAFE_SPEED * dt))
                            p.z = max(self.spawn_z - 0.5, min(self.reach_z, p.z + float(sy) * MOVE_SPEED * dt))
                            p.ry = math.degrees(math.atan2(float(sx), float(sy))) + TOAD_FACE_YAW_OFFSET
                            if net_manager.mode != "client" and self.light_state == "RED":
                                self._catch_moving(p)
                        if p.z >= self.reach_z - 0.05 and not p.reached and net_manager.mode != "client":
                            p.reached = True
                            self._finish_order.append(p.slot)
                            p.order_rank = len(self._finish_order)
                            p.moving = False
                            self._refresh_hud()
                elif p.role == "Computer" and net_manager.mode != "client":
                    if p.reached:
                        p.moving = False
                        if not p.attacked_this_round and self.round_reset_t <= 0.0 and p.attack_cd <= 0.0 and self.beh_hp > 0:
                            self._perform_attack(p)
                    elif p.stun_t <= 0.0:
                        if self.light_state == "GREEN":
                            p.ai_green_t += dt
                            want_move = (p.ai_green_t >= p.ai_start_delay)
                        elif self.light_state == "WARNING":
                            # CPUs often keep pushing slightly into WARNING instead of freezing instantly
                            want_move = (random.random() < 0.72)
                        else:
                            p.ai_red_t += dt
                            # Realistic overshoot reaction delay + occasional nervous twitch
                            want_move = (p.ai_red_t < p.ai_stop_delay) or (random.random() < 0.012)
                        p.moving = want_move
                        if want_move:
                            p.z = min(self.reach_z, p.z + MOVE_SPEED * random.uniform(0.82, 1.02) * dt)
                            p.ry = TOAD_FACE_YAW_OFFSET
                            if self.light_state == "RED":
                                self._catch_moving(p)
                        if p.z >= self.reach_z - 0.05 and not p.reached:
                            p.reached = True
                            self._finish_order.append(p.slot)
                            p.order_rank = len(self._finish_order)
                            p.moving = False
                            self._refresh_hud()
                else:
                    p.x = lerp(p.x, p.net_tx, min(1.0, dt * 14.0))
                    p.z = lerp(p.z, p.net_tz, min(1.0, dt * 14.0))
                    p.ry = lerp_angle(p.ry, p.net_try, min(1.0, dt * 14.0))

                if p.attack_anim_t <= 0.0 and p.stun_t <= 0.0:
                    if p.moving:
                        p.toad.play_anim("Walking" if p.toad.has_anim("Walking") else "IdleRest", loop=True, speed=1.25)
                    else:
                        p.toad.play_anim("IdleRest", loop=True, speed=1.0)

            self._net_acc += dt
            if self._net_acc >= 0.05:
                self._net_acc = 0.0
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({
                        "type": "beh_state",
                        "phase": self.phase,
                        "hp": int(self.beh_hp),
                        "light": self.light_state,
                        "beh_ry": round(self.beh_target_ry, 1),
                        "order": list(self._finish_order),
                        "players": [
                            {
                                "slot": p.slot,
                                "x": round(p.x, 3),
                                "z": round(p.z, 3),
                                "ry": round(p.ry, 1),
                                "moving": bool(p.moving),
                                "reached": bool(p.reached),
                                "rank": int(p.order_rank),
                                "attacked": bool(p.attacked_this_round),
                                "stun_t": round(float(p.stun_t), 2),
                                "score": int(p.score),
                            }
                            for p in self.players
                        ],
                    })
                elif net_manager.mode == "client":
                    lp = next((p for p in self.players if self._is_local_player(p)), None)
                    if lp is not None and not lp.reached:
                        net_manager.broadcast_or_send({
                            "type": "beh_input",
                            "slot": lp.slot,
                            "x": round(lp.x, 3),
                            "z": round(lp.z, 3),
                            "ry": round(lp.ry, 1),
                            "moving": bool(lp.moving),
                        })

        elif self.phase == "FINISH":
            self.finish_timer -= dt
            elapsed = max(0.0, FINISH_PAUSE_SECONDS - self.finish_timer)
            t = max(0.0, min(1.0, elapsed / 1.8))
            shrink = max(0.0, 1.0 - t)
            self.beh_ry += 170.0 * dt
            if self.beh is not None:
                self.beh.rotation_y = self.beh_ry + BEH_FACE_YAW_OFFSET
                bs = self.beh_base_scale
                if shrink <= 0.02:
                    self.beh.root.visible = False
                else:
                    self.beh.root.scale = Vec3(bs.x * shrink, bs.y * shrink, bs.z * shrink)
            if self.beh_shadow is not None:
                if shrink <= 0.02:
                    self.beh_shadow.visible = False
                else:
                    self.beh_shadow.scale = (1.75 * shrink, 1.75 * shrink, 1.0)
            if self.finish_timer <= 0.0 and net_manager.mode != "client":
                self._enter_results()

        elif self.phase == "RESULTS":
            action = self.results_preset.update(dt, inp)
            if action == "REPLAY":
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "mp_replay"})
                self.manager.change_scene(self.name)
            elif action == "RETURN_MG":
                ResultsScreenPreset.exit_to_minigame_select(self.manager)
            elif action == "NEXT":
                is_party = bool(getattr(state, "scramble_party_mg_active", False) or getattr(state, "scramble_duel_active", False))
                if is_party:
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
                    self.manager.change_scene("ScrambledGames")
                else:
                    ResultsScreenPreset.exit_to_mode_select(self.manager)
            elif action == "EXIT":
                ResultsScreenPreset.exit_to_mode_select(self.manager)
            elif action == "EXIT_LOBBY":
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "exit_lobby"})
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")

        if len(self.players) >= 2 and self.phase in ("PLAY", "FINISHER", "FINISH"):
            separate_circle_actors(
                self.players,
                min_dist=0.88,
                clamp_fn=lambda ax, az: (
                    max(self.hall_min_x, min(self.hall_max_x, ax)),
                    max(self.spawn_z - 0.5, min(self.reach_z, az)),
                ),
            )
        for p in self.players:
            p.y = self._floor_y_at(p.x, p.z, p.y)
            p.toad.x = p.x
            p.toad.y = p.y
            p.toad.z = p.z
            p.toad.rotation_y = p.ry
            p.toad.update_anim_loop(dt)
            if p.shadow is not None:
                p.shadow.position = Vec3(p.x, p.y + 0.03, p.z)
        self._leader_crowns.update(
            [(p.slot, p.toad.root, 1.22, int(p.score)) for p in self.players],
            dt,
        )

    def on_exit(self) -> None:
        if self.music is not None:
            try:
                self.music.stop()
            except Exception:
                pass
            self.music = None
        self.start_preset.dispose()
        self.results_preset.clear()
        for p in self.players:
            try:
                p.toad.destroy()
            except Exception:
                pass
        self.players.clear()
        if self.beh is not None:
            try:
                self.beh.destroy()
            except Exception:
                pass
            self.beh = None
        clear_scene_lighting(self.lights)
        self.lights = []
        self._leader_crowns.clear()
        super().on_exit()
