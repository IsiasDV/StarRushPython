"""Hide Choco Seek — 2v2 hide-and-seek minigame on the Desert Ruins map.

Guided layout & mechanics (image_290760.jpg):
  - 3 hiding spots lined up left-to-right: 1 (left rounded rock), 2 (middle pyramid), 3 (right rock).
  - 2 Seeking team spawns in foreground (green), 2 Hiding team spawns mid-ground (pink).
  - Intro: Overhead shot smoothly tweens to the static minigame camera.
  - HIDE phase: Seeker camera turns 180° away until both active hiders finish walking to their
    chosen spot and fading to opacity 0.0. Hider camera keeps facing the rocks to watch them walk.
  - SEEK phase: Seeker camera turns 180° back. Seekers pick spot 1/2/3, walk in front of it,
    hop a few times, and play one of their voice lines.
  - REVEAL phase: If a hider is at a chosen spot, wait ~0.75s, then emerge (opacity -> 1.0) and
    play their death sound effect.
  - 2 rounds max: Seekers win immediately when both hiders are found; Hiders win after Round 2.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

from panda3d.core import TransparencyAttrib
from ursina import Audio, Entity, Mesh, Text, Vec3, camera, color, lerp, scene, window
from ursina.shaders import unlit_shader

from coords import color_rgb
from external_events.character_instruction import resolve_player_model_key
from data.assets import (
    FONT_PARTY_CONFETTI,
    MODEL_CHARACTERS,
    MODEL_DESERT_RUINS,
    MUSIC_HCS_HIDE,
    MUSIC_HCS_SEEK,
    SFX_TOAD_LOSE_POOL,
    SFX_GAME_END,
    SFX_TOAD_SELECTED_POOL,
    TEX_RESULTS_BLUE_GRADIENT,
    get_char_sfx_pool,
)
from model_utils import (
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
from scenes.placeholder_minigames import _DesertMeshCollider
from settings import settings
from start_sequence import StartSequencePreset
from state import state


@dataclass
class _HcsPlayer:
    slot: int
    char_key: str
    role: str  # "Human", "CPU", "Remote", "Net"
    is_hider: bool
    team_idx: int  # 0 or 1 within team
    toad: AnimatedToad
    shadow: Entity
    spawn_x: float
    spawn_y: float
    spawn_z: float
    x: float
    y: float
    z: float
    yaw: float = 0.0
    alpha: float = 1.0
    found: bool = False
    cursor_spot: int = 1  # 0, 1, or 2
    locked_spot: int | None = None
    walk_progress: float = 0.0
    walk_done: bool = False
    fade_done: bool = False
    hop_timer: float = 0.0
    hop_done: bool = False
    voice_played: bool = False
    ai_decide_t: float = 0.0
    ai_target_spot: int = 1
    waypoints: list[tuple[float, float]] | None = None
    is_faded_mode: bool = False


class HideChocoSeekScene(BaseScene):
    """2v2 Desert Ruins hide-and-seek minigame replacing Dual Desert Dashers."""

    name = "HideChocoSeek"
    MAP_SCALE = 0.10186
    MAX_ROUNDS = 2
    INTRO_SECONDS = 2.6
    COUNTDOWN_SECONDS = 3.0
    HIDE_PICK_TIMEOUT = 10.0
    SEEK_PICK_TIMEOUT = 12.0
    REVEAL_DELAY_SECONDS = 0.75
    REVEAL_HOLD_SECONDS = 1.75
    FINISH_PAUSE_SECONDS = 2.2
    CAM_TURN_DURATION = 0.75

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self.lights: list[Any] = []
        self._collider: _DesertMeshCollider | None = None
        self._players: list[_HcsPlayer] = []
        self._spot_positions: list[Vec3] = [Vec3(-4.2, 0.0, 2.0), Vec3(0.0, 0.0, 2.0), Vec3(4.2, 0.0, 2.0)]
        self._spot_props: list[Entity] = []
        self._spot_labels: list[Text] = []
        self._spot_markers: list[Entity] = []

        self._stage_cx: float = -5.46
        self._stage_cz: float = 19.15
        self._stage_y: float = 0.0
        # Orthonormal horizontal basis aligned to the REAL Desert Ruins rocks (1 -> 2 -> 3)
        self._basis_right: Vec3 = Vec3(1.0, 0.0, 0.0)
        self._basis_fwd: Vec3 = Vec3(0.0, 0.0, 1.0)
        self._base_face_yaw: float = 0.0

        # Camera anchors (computed dynamically in on_enter around the open sand pit)
        self._cam_intro_pos = Vec3(1.0, 18.0, -14.0)
        self._cam_intro_look = Vec3(1.0, 0.6, 1.5)
        self._cam_static_pos = Vec3(1.0, 3.2, -9.8)
        self._cam_static_look = Vec3(1.0, 1.15, 2.2)
        self._cam_yaw_offset: float = 0.0  # 0 = facing rocks, 180 = turned completely around

        # State machine
        self.phase: str = "INTRO"  # INTRO -> COUNTDOWN -> HIDE -> TURN_BACK -> SEEK -> REVEAL -> FINISH -> RESULTS
        self.phase_t: float = 0.0
        self.round_num: int = 1
        self._countdown_rem: float = 3.0
        self._reveal_emerged: bool = False
        self._reveal_caught_slots: list[int] = []
        self._reveal_done_t: float = 0.0
        self._winner_slots: list[int] = [1, 2]
        self._hiders_won: bool = True

        # Local player / UI
        self._local_slot: int = 1
        self._local_is_hider: bool = True
        self._input_cd: float = 0.0
        self._net_acc: float = 0.0
        self._hud_title: Text | None = None
        self._hud_round: Text | None = None
        self._hud_prompt: Text | None = None
        self._hud_status: Text | None = None
        self._start_seq: StartSequencePreset | None = None
        self._results: ResultsScreenPreset | None = None
        self.music: Audio | None = None
        self._music_track: str = ""

    def _play_sfx(self, pool: list[str], volume: float = 0.85) -> None:
        if not pool:
            return
        try:
            Audio(random.choice(pool), autoplay=True, loop=False, volume=volume)
        except Exception:
            pass

    def _build_slot_list(self) -> list[dict[str, Any]]:
        """Read actual selected characters & roles from state (matches Unnamed1v3Scene)."""
        cp = state.StoredValues.CharacterPlayers
        pi = state.PlayerIdentification
        raw_chars = [cp.CharacterP1, cp.CharacterP2, cp.CharacterP3, cp.CharacterP4]
        raw_roles = [pi.AssignP1, pi.AssignP2, pi.AssignP3, pi.AssignP4]
        pool = ["RedToad", "BlueToad", "GreenToad", "YellowToad", "VoidClassic", "Meh"]
        used: set[str] = set()
        resolved: list[dict[str, Any]] = []
        for i in range(4):
            ck = resolve_player_model_key(raw_chars[i])
            if ck not in pool:
                ck = next((c for c in pool if c not in used), pool[i % len(pool)])
            used.add(ck)
            role = str(raw_roles[i] or ("Human" if i == 0 else "Computer"))
            if role.lower() in ("cpu", "computer", "bot", "ai"):
                role = "CPU"
            elif role.lower() in ("human", "local", "player"):
                role = "Human" if (net_manager.mode == "solo" or (i + 1) == int(getattr(net_manager, "local_slot", 1) or 1)) else "Remote"
            elif role not in ("Human", "Remote", "Net"):
                role = "CPU"
            resolved.append({"slot": i + 1, "char_key": ck, "role": role})
        return resolved

    def _get_hider_slot_set(self) -> set[int]:
        raw_team_a = list(getattr(state, "mg_2v2_team_a", [1, 2]) or [1, 2])
        team_a: list[int] = []
        for s_id in raw_team_a:
            try:
                si = int(s_id)
            except Exception:
                continue
            if 1 <= si <= 4 and si not in team_a:
                team_a.append(si)
        for s_id in (1, 2, 3, 4):
            if len(team_a) >= 2:
                break
            if s_id not in team_a:
                team_a.append(s_id)
        return set(team_a[:2])

    def _sample_ground(self, x: float, z: float) -> float:
        if self._collider is None:
            return self._stage_y
        return self._collider.ground_height(x, z, cur_y=self._stage_y + 1.5, step_up=1.2, fallback=self._stage_y)

    def _set_player_alpha(self, p: _HcsPlayer, alpha: float) -> None:
        a = max(0.0, min(1.0, float(alpha)))
        p.alpha = a
        try:
            np = p.toad.root
            if a < 0.99:
                if not p.is_faded_mode:
                    np.setTransparency(TransparencyAttrib.MAlpha, 10)
                    p.is_faded_mode = True
                np.setColorScale(1.0, 1.0, 1.0, a)
                p.shadow.alpha = max(0.0, a * 0.55)
            else:
                if p.is_faded_mode:
                    np.clearColorScale()
                    np.setTransparency(TransparencyAttrib.MNone, 10)
                    p.is_faded_mode = False
                p.shadow.alpha = 0.55
        except Exception:
            pass

    def _is_local_controlled(self, p: _HcsPlayer) -> bool:
        if net_manager.mode in ("host", "client"):
            return p.slot == int(getattr(net_manager, "local_slot", 1) or 1) and p.role != "CPU"
        return p.role == "Human"

    def _get_local_picker(self) -> _HcsPlayer | None:
        """Return the active local human player allowed to pick in the current phase."""
        if self.phase == "HIDE":
            for p in self._players:
                if p.is_hider and not p.found and p.locked_spot is None and self._is_local_controlled(p):
                    return p
        elif self.phase == "SEEK":
            for p in self._players:
                if not p.is_hider and p.locked_spot is None and self._is_local_controlled(p):
                    return p
        return None

    def _build_stage_props(self) -> None:
        """Create ONLY floating spot numbers (1, 2, 3) & downward Seeker cursor arrows (no floor circles)."""
        self._spot_props.clear()
        self._spot_labels.clear()
        self._spot_markers.clear()

        heights = (2.15, 3.05, 1.95)
        for idx, sp in enumerate(self._spot_positions):
            lbl = self.track(Text(
                text=str(idx + 1),
                parent=scene,
                position=(sp.x, self._stage_y + heights[idx], sp.z),
                origin=(0, 0),
                scale=14.0,
                billboard=True,
                color=color.rgba(*color_rgb(255, 238, 68)),
                font=FONT_PARTY_CONFETTI,
            ))
            self._spot_labels.append(lbl)

            # Give EACH spot its own distinct Mesh instance so Ursina doesn't reparent one Mesh to spot 3!
            arrow_mesh = Mesh(
                vertices=[(-0.58, 0.72, 0.0), (0.58, 0.72, 0.0), (0.0, 0.0, 0.0)],
                triangles=[(0, 1, 2), (0, 2, 1)],
            )
            cursor = self.track(Entity(
                model=arrow_mesh,
                parent=scene,
                position=(sp.x, self._stage_y + heights[idx] + 0.72, sp.z),
                billboard=True,
                double_sided=True,
                color=color.rgba(*color_rgb(255, 238, 68)),
                shader=unlit_shader,
            ))
            cursor.enabled = False
            self._spot_markers.append(cursor)

    def _compute_hider_waypoints(self, p: _HcsPlayer, spot_idx: int) -> list[tuple[float, float]]:
        """Curved walking route around the real map rocks matching the blue arrows in image_0d507c.jpg."""
        sp = self._spot_positions[spot_idx]
        r = self._basis_right
        f = self._basis_fwd
        if spot_idx == 0:
            w1 = sp - r * 2.55 - f * 1.15
            w2 = sp - r * 2.35 + f * 0.45
            w3 = sp + f * 1.35
            return [(w1.x, w1.z), (w2.x, w2.z), (w3.x, w3.z)]
        if spot_idx == 1:
            side = -1.55 if p.team_idx == 0 else 1.55
            w1 = sp + r * side - f * 0.85
            w2 = sp + f * 1.45
            return [(w1.x, w1.z), (w2.x, w2.z)]
        w1 = sp + r * 2.05 - f * 1.05
        w2 = sp + r * 1.85 + f * 0.35
        w3 = sp + f * 1.25
        return [(w1.x, w1.z), (w2.x, w2.z), (w3.x, w3.z)]

    def _reset_round_positions(self) -> None:
        """Return active players to their team spawn blobs for a new round."""
        for p in self._players:
            p.locked_spot = None
            p.walk_progress = 0.0
            p.walk_done = False
            p.fade_done = False
            p.hop_timer = 0.0
            p.hop_done = False
            p.voice_played = False
            p.waypoints = None
            p.ai_decide_t = random.uniform(0.75, 1.65)
            p.ai_target_spot = random.randint(0, 2)
            p.cursor_spot = 1
            p.x, p.y, p.z = p.spawn_x, p.spawn_y, p.spawn_z
            p.yaw = self._base_face_yaw
            p.toad.root.position = (p.x, p.y, p.z)
            p.toad.root.rotation_y = p.yaw + TOAD_FACE_YAW_OFFSET
            p.shadow.position = (p.x, p.y + 0.03, p.z)
            if p.is_hider and p.found:
                # Found hiders sit off to the side visible & sad
                side_off = -6.2 if p.team_idx == 0 else 6.2
                sp_side = self._spot_positions[1] + self._basis_right * side_off - self._basis_fwd * 3.2
                p.x, p.z = sp_side.x, sp_side.z
                p.y = self._sample_ground(p.x, p.z)
                p.toad.root.position = (p.x, p.y, p.z)
                p.shadow.position = (p.x, p.y + 0.03, p.z)
                p.toad.root.rotation_y = self._base_face_yaw + 180.0 + TOAD_FACE_YAW_OFFSET
                p.toad.play_anim("IdleRest", loop=True, speed=0.8)
                self._set_player_alpha(p, 1.0)
            else:
                p.toad.play_anim("IdleRest", loop=True, speed=1.0)
                self._set_player_alpha(p, 1.0)

        # Spread CPU hiders slightly on default choice so they don't always stack
        cpu_hiders = [p for p in self._players if p.is_hider and not p.found and p.role == "CPU"]
        if len(cpu_hiders) == 2:
            chosen = random.sample([0, 1, 2], 2)
            cpu_hiders[0].ai_target_spot = chosen[0]
            cpu_hiders[1].ai_target_spot = chosen[1]

        # Spread CPU seekers on distinct spots so both spots get checked cleanly
        cpu_seekers = [p for p in self._players if not p.is_hider and p.role == "CPU"]
        if len(cpu_seekers) == 2:
            chosen = random.sample([0, 1, 2], 2)
            cpu_seekers[0].ai_target_spot = chosen[0]
            cpu_seekers[1].ai_target_spot = chosen[1]

    def _update_occlusion_fade(self, dt: float) -> None:
        """Fade any map mesh sitting between the camera and any player down to 25% opacity."""
        if self._collider is None or not self._collider.occluders or not self._players:
            return
        cx, cy, cz = float(camera.position.x), float(camera.position.y), float(camera.position.z)
        steps = 8
        for occ in self._collider.occluders:
            bx0, bx1, by0, by1, bz0, bz1 = occ["bounds"]
            blocking = False
            for p in self._players:
                if p.alpha < 0.05:
                    continue
                px, py, pz = p.x, p.y + 0.75, p.z
                dx, dy, dz = px - cx, py - cy, pz - cz
                for i in range(1, steps):
                    t = i / float(steps)
                    sx, sy, sz = cx + dx * t, cy + dy * t, cz + dz * t
                    if bx0 <= sx <= bx1 and by0 <= sy <= by1 and bz0 <= sz <= bz1:
                        blocking = True
                        break
                if blocking:
                    break
            target_a = 0.25 if blocking else 1.0
            cur_a = occ["alpha"]
            new_a = lerp(cur_a, target_a, min(1.0, dt * 10.0))
            if abs(new_a - cur_a) < 0.005 and (new_a >= 0.99 or new_a <= 0.26):
                continue
            occ["alpha"] = new_a
            np = occ["np"]
            try:
                if new_a < 0.985:
                    if not occ["faded"]:
                        np.setTransparency(TransparencyAttrib.MAlpha, 10)
                        occ["faded"] = True
                    np.setColorScale(1.0, 1.0, 1.0, new_a)
                elif occ["faded"]:
                    np.clearColorScale()
                    np.setTransparency(TransparencyAttrib.MNone, 10)
                    occ["faded"] = False
            except Exception:
                pass

    def _apply_camera(self, yaw_offset_deg: float) -> None:
        """Rotate static minigame camera around its position (0° = rocks, 180° = turned away)."""
        base_pos = self._cam_static_pos
        base_dir = self._cam_static_look - self._cam_static_pos
        dist = math.hypot(base_dir.x, base_dir.z)
        base_yaw = math.atan2(base_dir.x, base_dir.z)
        rad = base_yaw + math.radians(yaw_offset_deg)
        look = Vec3(
            base_pos.x + math.sin(rad) * dist,
            self._cam_static_look.y,
            base_pos.z + math.cos(rad) * dist,
        )
        aim_camera_level(base_pos, look)

    def _set_hud_visible(self, visible: bool) -> None:
        for t in (self._hud_title, self._hud_round, self._hud_prompt, self._hud_status):
            if t is not None:
                t.enabled = visible

    def _refresh_hud(self) -> None:
        if self._hud_round is not None:
            alive = sum(1 for p in self._players if p.is_hider and not p.found)
            self._hud_round.text = f"ROUND {self.round_num}/{self.MAX_ROUNDS}   |   HIDERS LEFT: {alive}/2"

        if self._hud_prompt is None:
            return
        picker = self._get_local_picker()
        if self.phase == "HIDE":
            if picker is not None:
                self._hud_prompt.text = f"HIDE! Pick spot [1 / 2 / 3] or Left/Right + A  (Spot {picker.cursor_spot + 1})"
            elif self._local_is_hider:
                self._hud_prompt.text = "Waiting for hiders to hide..."
            else:
                self._hud_prompt.text = "NO PEEKING! Hiders are choosing their spots..."
        elif self.phase == "TURN_BACK":
            self._hud_prompt.text = "Ready or not, here they come!"
        elif self.phase == "SEEK":
            if picker is not None:
                self._hud_prompt.text = f"SEEK! Pick spot [1 / 2 / 3] or Left/Right + A  (Spot {picker.cursor_spot + 1})"
            elif not self._local_is_hider:
                self._hud_prompt.text = "Waiting for teammate to pick..."
            else:
                self._hud_prompt.text = "Seekers are choosing where to check..."
        elif self.phase == "REVEAL":
            if self._reveal_caught_slots and self._reveal_emerged:
                self._hud_prompt.text = "FOUND!"
            elif self._reveal_caught_slots:
                self._hud_prompt.text = "Checking the rocks..."
            else:
                self._hud_prompt.text = "Safe! Nobody was there!"
        else:
            self._hud_prompt.text = ""

    def _update_spot_markers(self) -> None:
        show_labels = self.phase in ("HIDE", "SEEK") and (self._local_is_hider or self.phase == "SEEK")
        for lbl in self._spot_labels:
            lbl.enabled = show_labels
        picker = self._get_local_picker()
        heights = (2.15, 3.05, 1.95)
        bob = math.sin(self.phase_t * 6.0) * 0.16
        for i, cursor in enumerate(self._spot_markers):
            is_active = (self.phase in ("HIDE", "SEEK") and picker is not None and picker.cursor_spot == i)
            cursor.enabled = is_active
            if is_active:
                sp = self._spot_positions[i]
                cursor.position = (sp.x, self._stage_y + heights[i] + 0.72 + bob, sp.z)

    def _lock_pick(self, p: _HcsPlayer, spot_idx: int, from_net: bool = False) -> None:
        spot_idx = max(0, min(2, int(spot_idx)))
        if p.locked_spot is not None:
            return
        p.locked_spot = spot_idx
        p.cursor_spot = spot_idx
        p.walk_progress = 0.0
        p.walk_done = False
        p.fade_done = False
        p.hop_timer = 0.0
        p.hop_done = False
        p.voice_played = False
        if p.is_hider:
            p.waypoints = self._compute_hider_waypoints(p, spot_idx)
        else:
            sp = self._spot_positions[spot_idx]
            side_off = -0.60 if p.team_idx == 0 else 0.60
            dest = sp - self._basis_fwd * 2.25 + self._basis_right * side_off
            p.waypoints = [(dest.x, dest.z)]
        p.toad.play_anim("Walking", loop=True, speed=1.35)

        if not from_net:
            if net_manager.mode == "client":
                net_manager.broadcast_or_send({
                    "type": "hcs_pick",
                    "slot": p.slot,
                    "role_phase": self.phase,
                    "spot": spot_idx,
                })
            elif net_manager.mode == "host":
                net_manager.broadcast_or_send({
                    "type": "hcs_pick",
                    "slot": p.slot,
                    "role_phase": self.phase,
                    "spot": spot_idx,
                })

    def _step_walk(self, p: _HcsPlayer, dt: float, speed: float = 4.6) -> bool:
        """Advance player along their waypoint list. Returns True when arrived."""
        if not p.waypoints:
            return True
        tx, tz = p.waypoints[0]
        dx, dz = tx - p.x, tz - p.z
        dist = math.hypot(dx, dz)
        if dist <= 0.14:
            p.x, p.z = tx, tz
            p.waypoints.pop(0)
            if not p.waypoints:
                p.y = self._sample_ground(p.x, p.z)
                p.toad.root.position = (p.x, p.y, p.z)
                p.shadow.position = (p.x, p.y + 0.03, p.z)
                return True
            return False
        step = min(dist, speed * dt)
        p.x += (dx / dist) * step
        p.z += (dz / dist) * step
        p.y = self._sample_ground(p.x, p.z)
        target_yaw = math.degrees(math.atan2(dx, dz))
        p.yaw = lerp_angle(p.yaw, target_yaw, min(1.0, dt * 12.0))
        p.toad.root.position = (p.x, p.y, p.z)
        p.toad.root.rotation_y = p.yaw + TOAD_FACE_YAW_OFFSET
        p.shadow.position = (p.x, p.y + 0.03, p.z)
        return False

    def _broadcast_phase(self, phase: str, **extra: Any) -> None:
        if net_manager.mode == "host":
            payload: dict[str, Any] = {"type": "hcs_phase", "phase": phase, "round": self.round_num}
            payload.update(extra)
            net_manager.broadcast_or_send(payload)

    def _enter_countdown(self) -> None:
        self.phase = "COUNTDOWN"
        self.phase_t = 0.0
        self._countdown_rem = self.COUNTDOWN_SECONDS
        if self._start_seq is not None:
            self._start_seq.show_countdown(3, 0.0)
        self._broadcast_phase("COUNTDOWN")

    def _enter_hide(self) -> None:
        self.phase = "HIDE"
        self.phase_t = 0.0
        self._reset_round_positions()
        self._play_music(MUSIC_HCS_HIDE)
        self._refresh_hud()
        self._broadcast_phase("HIDE")

    def _enter_turn_back(self) -> None:
        self.phase = "TURN_BACK"
        self.phase_t = 0.0
        self._refresh_hud()
        self._broadcast_phase("TURN_BACK")

    def _enter_seek(self) -> None:
        self.phase = "SEEK"
        self.phase_t = 0.0
        self._cam_yaw_offset = 0.0
        self._apply_camera(0.0)
        self._play_music(MUSIC_HCS_SEEK)
        self._refresh_hud()
        self._broadcast_phase("SEEK")

    def _enter_reveal(self, caught_slots: list[int] | None = None) -> None:
        self.phase = "REVEAL"
        self.phase_t = 0.0
        self._reveal_emerged = False
        self._reveal_done_t = 0.0
        if caught_slots is None:
            seeker_spots = {p.locked_spot for p in self._players if not p.is_hider and p.locked_spot is not None}
            caught_slots = [
                p.slot for p in self._players
                if p.is_hider and not p.found and p.locked_spot in seeker_spots
            ]
        self._reveal_caught_slots = list(caught_slots)
        self._refresh_hud()
        self._broadcast_phase("REVEAL", caught=self._reveal_caught_slots)

    def _play_music(self, track_path: str) -> None:
        if self._music_track == track_path and self.music is not None:
            return
        self._stop_music()
        self._music_track = track_path
        try:
            self.music = Audio(track_path, loop=True, autoplay=True, volume=settings.music_volume)
        except Exception:
            self.music = None

    def _stop_music(self) -> None:
        if self.music is not None:
            try:
                self.music.stop()
            except Exception:
                pass
            self.music = None
        self._music_track = ""

    def _trigger_finish(self, hiders_won: bool | None = None) -> None:
        if self.phase in ("FINISH", "RESULTS"):
            return
        self.phase = "FINISH"
        self.phase_t = 0.0
        self._stop_music()
        if hiders_won is None:
            alive = sum(1 for p in self._players if p.is_hider and not p.found)
            hiders_won = alive > 0
        self._hiders_won = bool(hiders_won)
        self._winner_slots = [p.slot for p in self._players if (p.is_hider == self._hiders_won)]
        self._set_hud_visible(False)
        for lbl in self._spot_labels:
            lbl.enabled = False
        for ring in self._spot_markers:
            ring.enabled = False
        if self._start_seq is not None:
            self._start_seq.hide_countdown()
        if self._results is not None:
            self._results.start_finish(on_stop_music=self._stop_music)
        self._broadcast_phase("FINISH", hiders_won=self._hiders_won, winners=self._winner_slots)

    def _show_results(self) -> None:
        if self.phase == "RESULTS":
            return
        self.phase = "RESULTS"
        self._set_hud_visible(False)
        if self._start_seq is not None:
            self._start_seq.clear()
        if self._results is None:
            self._results = ResultsScreenPreset(self.tweens)

        win_set = set(self._winner_slots)
        entries: list[ResultEntry] = [
            ResultEntry(
                slot=p.slot,
                char_key=p.char_key,
                role=p.role,
                place=1 if p.slot in win_set else 2,
                is_team_winner=p.slot in win_set,
            )
            for p in self._players
        ]
        entries.sort(key=lambda e: (e.place, e.slot))
        is_party = bool(getattr(state, "IsScrambleGamestyle", False))
        self._results.show(
            entries,
            cam_pos=self._cam_static_pos,
            is_team_mode=True,
            is_party_mode=is_party,
            on_play_sfx=self._play_sfx,
            backdrop_texture=TEX_RESULTS_BLUE_GRADIENT,
        )

    def _poll_network(self) -> None:
        msgs = net_manager.poll_messages()
        for msg in msgs:
            if not isinstance(msg, dict):
                continue
            mtype = msg.get("type")
            if mtype == "hcs_pick":
                try:
                    slot = int(msg.get("slot", 0))
                    spot = int(msg.get("spot", 0))
                except Exception:
                    continue
                for p in self._players:
                    if p.slot == slot and p.locked_spot is None:
                        self._lock_pick(p, spot, from_net=True)
                        break
            elif mtype == "hcs_phase" and net_manager.mode == "client":
                ph = str(msg.get("phase", ""))
                if "round" in msg:
                    try:
                        self.round_num = max(1, int(msg["round"]))
                    except Exception:
                        pass
                if ph == "COUNTDOWN":
                    self._enter_countdown()
                elif ph == "HIDE":
                    self._enter_hide()
                elif ph == "TURN_BACK":
                    self._enter_turn_back()
                elif ph == "SEEK":
                    self._enter_seek()
                elif ph == "REVEAL":
                    caught = [int(x) for x in (msg.get("caught") or [])]
                    self._enter_reveal(caught_slots=caught)
                elif ph == "FINISH":
                    ws = msg.get("winners")
                    if isinstance(ws, list) and ws:
                        self._winner_slots = [int(x) for x in ws]
                    self._trigger_finish(hiders_won=bool(msg.get("hiders_won", True)))
            elif mtype == "mp_replay" and net_manager.mode == "client":
                self.manager.change_scene(self.name)
                return
            elif mtype == "phase" and net_manager.mode == "client":
                _ph = str(msg.get("phase", ""))
                if _ph == "EXIT":
                    ResultsScreenPreset.handle_client_exit(self.manager, msg)
                    return
                elif _ph == "EXIT_MG_SELECT":
                    ResultsScreenPreset.handle_client_exit_to_mg_select(self.manager, msg)
                    return
                elif _ph == "REPLAY":
                    self.manager.change_scene(self.name)
                    return
                elif _ph == "NEXT":
                    ws = [int(x) for x in (msg.get("winners") or self._winner_slots or [])]
                    setattr(state, "scramble_last_winners", list(ws))
                    setattr(state, "scramble_duel_winner_slot", int(ws[0]) if ws else 1)
                    setattr(state, "scramble_return_mode", "party_mg")
                    setattr(state, "scramble_return_from_duel", True)
                    state.scramble_duel_active = False
                    state.scramble_duel_participants = []
                    setattr(state, "scramble_party_mg_active", False)
                    self.manager.change_scene("ScrambledGames")
                    return
                elif _ph == "EXIT_LOBBY":
                    state.skip_title_to_lobby = False
                    net_manager.reset()
                    self.manager.change_scene("TitletoGame")
                    return
            elif mtype in ("exit_to_mg_select", "return_mg") and net_manager.mode == "client":
                ResultsScreenPreset.handle_client_exit_to_mg_select(self.manager, msg)
                return
            elif mtype == "exit_lobby" and net_manager.mode == "client":
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")
                return

    def on_enter(self) -> None:
        window.color = color.rgba(*color_rgb(228, 178, 118))
        self.lights = setup_scene_lighting("sunny_day")

        desert_map = self.track(Entity(
            model=MODEL_DESERT_RUINS,
            position=(0.0, 0.0, 0.0),
            scale=Vec3(self.MAP_SCALE, self.MAP_SCALE, self.MAP_SCALE),
        ))
        self._collider = _DesertMeshCollider(desert_map, max_floor_y=46.0 * self.MAP_SCALE)

        # Locate the REAL Desert Ruins meshes from image_0d507c.jpg:
        #   Spot 1 (Left)   : Plane.006 Cluster A (-8.41, 23.27 * z_sign)
        #   Spot 2 (Center) : Cone.001            (-5.46, 19.15 * z_sign)
        #   Spot 3 (Right)  : Plane.006 Cluster B (-3.27, 14.06 * z_sign)
        mb = self._collider.mesh_bounds
        c1 = None
        for k, v in mb.items():
            if "cone.001" in k:
                c1 = v
                break
        z_sign = -1.0 if (c1 is not None and 0.5 * (c1[4] + c1[5]) < 0.0) else 1.0
        s1_xz = (-8.41, 23.27 * z_sign)
        if c1 is not None:
            s2_xz = (0.5 * (c1[0] + c1[1]), 0.5 * (c1[4] + c1[5]))
        else:
            s2_xz = (-5.46, 19.15 * z_sign)
        s3_xz = (-3.27, 14.06 * z_sign)

        self._stage_cx, self._stage_cz = s2_xz[0], s2_xz[1]
        self._stage_y = self._sample_ground(s2_xz[0], s2_xz[1])

        # Compute orthonormal horizontal basis (Ursina left-handed Y-up: right = up x fwd => fwd = right x up)
        rx = s3_xz[0] - s1_xz[0]
        rz = s3_xz[1] - s1_xz[1]
        rl = math.hypot(rx, rz) or 1.0
        rx, rz = rx / rl, rz / rl
        # (rx, 0, rz) x (0, 1, 0) = (-rz, 0, rx)
        fx, fz = -rz, rx
        self._basis_right = Vec3(rx, 0.0, rz)
        self._basis_fwd = Vec3(fx, 0.0, fz)
        self._base_face_yaw = math.degrees(math.atan2(fx, fz))

        self._spot_positions = [
            Vec3(s1_xz[0], self._sample_ground(s1_xz[0], s1_xz[1]), s1_xz[1]),
            Vec3(s2_xz[0], self._sample_ground(s2_xz[0], s2_xz[1]), s2_xz[1]),
            Vec3(s3_xz[0], self._sample_ground(s3_xz[0], s3_xz[1]), s3_xz[1]),
        ]
        self._build_stage_props()

        # Camera poses matching image_0d507c.jpg:
        #   Intro: high overhead shot looking down across all 3 real rocks & spawns
        #   Static: low frame showing Seekers (foreground), Hiders (mid), real Rocks 1-2-3 (back)
        center = self._spot_positions[1]
        self._cam_intro_pos = center - self._basis_fwd * 15.8 + Vec3(0.0, 14.8, 0.0)
        self._cam_intro_look = center + Vec3(0.0, 0.55, 0.0)
        # Centered (moved back & left) so ALL 4 players + ALL 3 real rocks stay in frame for both Hider & Seeker POV
        self._cam_static_pos = center - self._basis_fwd * 12.4 - self._basis_right * 0.25 + Vec3(0.0, 3.15, 0.0)
        self._cam_static_look = center + Vec3(0.0, 0.95, 0.0)
        aim_camera_level(self._cam_intro_pos, self._cam_intro_look)

        # Spawn 2 Hiders (pink blobs mid-ground) & 2 Seekers (green blobs foreground)
        hider_slots = self._get_hider_slot_set()
        slots = self._build_slot_list()
        h0 = center - self._basis_fwd * 3.65 - self._basis_right * 1.45
        h1 = center - self._basis_fwd * 3.65 + self._basis_right * 1.45
        sk0 = center - self._basis_fwd * 6.85 - self._basis_right * 1.95
        sk1 = center - self._basis_fwd * 6.85 + self._basis_right * 1.95
        hider_spawns = [(h0.x, h0.z), (h1.x, h1.z)]
        seeker_spawns = [(sk0.x, sk0.z), (sk1.x, sk1.z)]

        self._players.clear()
        h_idx = 0
        s_idx = 0
        self._local_slot = int(getattr(net_manager, "local_slot", 1) or 1)
        self._local_is_hider = self._local_slot in hider_slots

        for sd in slots:
            sl = int(sd["slot"])
            is_h = sl in hider_slots
            if is_h:
                sx, sz = hider_spawns[min(h_idx, 1)]
                t_idx = h_idx
                h_idx += 1
            else:
                sx, sz = seeker_spawns[min(s_idx, 1)]
                t_idx = s_idx
                s_idx += 1
            sy = self._sample_ground(sx, sz)
            m_path = MODEL_CHARACTERS.get(sd["char_key"], MODEL_CHARACTERS["BaseToad"])
            toad = AnimatedToad(m_path, position=(sx, sy, sz), target_height=1.08)
            toad.root.rotation_y = self._base_face_yaw + TOAD_FACE_YAW_OFFSET
            toad.play_anim("IdleRest", loop=True, speed=1.0)
            sh = self.track(create_blob_shadow((sx, sy + 0.03, sz), scale=0.95))
            p = _HcsPlayer(
                slot=sl,
                char_key=str(sd["char_key"]),
                role=str(sd["role"]),
                is_hider=is_h,
                team_idx=t_idx,
                toad=toad,
                shadow=sh,
                spawn_x=sx, spawn_y=sy, spawn_z=sz,
                x=sx, y=sy, z=sz,
            )
            self._players.append(p)
            if self._is_local_controlled(p):
                self._local_slot = sl
                self._local_is_hider = is_h

        # HUD
        self._hud_title = self.track(Text(
            text="Hide Choco Seek  (2 vs 2)",
            origin=(0, 0),
            position=(0.0, 0.43, -0.40),
            scale=1.18,
            color=color.rgba(*color_rgb(255, 232, 110)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._hud_round = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0.0, 0.365, -0.40),
            scale=0.82,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        self._hud_prompt = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0.0, -0.40, -0.40),
            scale=0.90,
            color=color.rgba(*color_rgb(255, 244, 160)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._hud_status = self.track(Text(
            text=("YOU: HIDER" if self._local_is_hider else "YOU: SEEKER"),
            origin=(-0.5, 0),
            position=(-0.78, 0.43, -0.40),
            scale=0.78,
            color=color.rgba(*color_rgb(235, 168, 255)) if self._local_is_hider else color.rgba(*color_rgb(122, 245, 132)),
            font=FONT_PARTY_CONFETTI,
        ))

        self._start_seq = StartSequencePreset(self.tweens)
        self._results = ResultsScreenPreset(self.tweens)
        self.round_num = 1
        self.phase = "INTRO"
        self.phase_t = 0.0
        self._cam_yaw_offset = 0.0
        self._refresh_hud()
        self._update_spot_markers()

    def _handle_picker_input(self, dt: float) -> None:
        self._input_cd = max(0.0, self._input_cd - dt)
        picker = self._get_local_picker()
        if picker is None:
            return
        from ursina import held_keys
        if held_keys["1"]:
            self._lock_pick(picker, 0)
            return
        if held_keys["2"]:
            self._lock_pick(picker, 1)
            return
        if held_keys["3"]:
            self._lock_pick(picker, 2)
            return
        inp = self.manager.input
        if self._input_cd <= 0.0:
            dx = 0
            mx = inp.get_move_vector(1)[0] if inp is not None else 0.0
            if (inp is not None and (inp.axis_held(1, "Left") or mx < -0.45)) or held_keys["left arrow"] or held_keys["a"]:
                dx = -1
            elif (inp is not None and (inp.axis_held(1, "Right") or mx > 0.45)) or held_keys["right arrow"] or held_keys["d"]:
                dx = 1
            if dx != 0:
                picker.cursor_spot = (picker.cursor_spot + dx) % 3
                self._input_cd = 0.22
                self._refresh_hud()
        confirm = (inp is not None and inp.button_just_pressed(1, "A")) or held_keys["enter"] or held_keys["space"]
        if confirm:
            self._lock_pick(picker, picker.cursor_spot)

    def update(self, dt: float) -> None:
        super().update(dt)
        if self.manager.current is not self:
            return
        dt = min(float(dt), 0.05)
        self.phase_t += dt
        self._poll_network()
        if self.manager.current is not self:
            return

        if self.phase in ("INTRO", "COUNTDOWN", "HIDE", "TURN_BACK", "SEEK", "REVEAL"):
            self._update_occlusion_fade(dt)

        if self.phase == "INTRO":
            t = min(1.0, self.phase_t / self.INTRO_SECONDS)
            e = t * t * (3.0 - 2.0 * t)
            aim_camera_level(
                lerp(self._cam_intro_pos, self._cam_static_pos, e),
                lerp(self._cam_intro_look, self._cam_static_look, e),
            )
            if self.phase_t >= self.INTRO_SECONDS and net_manager.mode != "client":
                self._enter_countdown()
            return

        if self.phase == "COUNTDOWN":
            if self._start_seq is not None:
                self._countdown_rem, _ticked, done = self._start_seq.tick_countdown(dt, self._countdown_rem)
                if done and net_manager.mode != "client":
                    self._start_seq.hide_countdown()
                    self._start_seq.play_start()
                    self._enter_hide()
            return

        if self.phase == "HIDE":
            # Seeker camera turns 180° completely around while hiders choose & hide
            target_yaw = 0.0 if self._local_is_hider else 180.0
            self._cam_yaw_offset = lerp(self._cam_yaw_offset, target_yaw, min(1.0, dt * 4.2))
            self._apply_camera(self._cam_yaw_offset)

            self._handle_picker_input(dt)
            self._update_spot_markers()

            active_hiders = [p for p in self._players if p.is_hider and not p.found]
            for p in active_hiders:
                if p.locked_spot is None:
                    if p.role == "CPU" and net_manager.mode != "client" and self.phase_t >= p.ai_decide_t:
                        self._lock_pick(p, p.ai_target_spot)
                    elif net_manager.mode != "client" and self.phase_t >= self.HIDE_PICK_TIMEOUT:
                        self._lock_pick(p, random.randint(0, 2))
                else:
                    if not p.walk_done:
                        if self._step_walk(p, dt, speed=4.8):
                            p.walk_done = True
                            p.toad.play_anim("IdleRest", loop=True, speed=1.0)
                    elif not p.fade_done:
                        new_a = max(0.0, p.alpha - dt / 0.45)
                        self._set_player_alpha(p, new_a)
                        if new_a <= 0.005:
                            p.fade_done = True

            # Wait until ALL active hiders are hidden (opacity == 0) before turning seeker camera back
            if active_hiders and all(p.fade_done for p in active_hiders) and net_manager.mode != "client":
                self._enter_turn_back()
            return

        if self.phase == "TURN_BACK":
            t = min(1.0, self.phase_t / self.CAM_TURN_DURATION)
            e = t * t * (3.0 - 2.0 * t)
            if not self._local_is_hider:
                self._cam_yaw_offset = lerp(180.0, 0.0, e)
                self._apply_camera(self._cam_yaw_offset)
            self._update_spot_markers()
            if t >= 1.0 and net_manager.mode != "client":
                self._enter_seek()
            return

        if self.phase == "SEEK":
            self._handle_picker_input(dt)
            self._update_spot_markers()

            seekers = [p for p in self._players if not p.is_hider]
            for p in seekers:
                if p.locked_spot is None:
                    if p.role == "CPU" and net_manager.mode != "client" and self.phase_t >= p.ai_decide_t:
                        self._lock_pick(p, p.ai_target_spot)
                    elif net_manager.mode != "client" and self.phase_t >= self.SEEK_PICK_TIMEOUT:
                        self._lock_pick(p, random.randint(0, 2))
                else:
                    if not p.walk_done:
                        if self._step_walk(p, dt, speed=5.2):
                            p.walk_done = True
                            p.yaw = self._base_face_yaw
                            p.toad.root.rotation_y = self._base_face_yaw + TOAD_FACE_YAW_OFFSET
                            p.toad.play_anim("IdleRest", loop=True, speed=1.0)
                    elif not p.hop_done:
                        # Play voice line once on arrival + 3 celebratory hops
                        if not p.voice_played:
                            p.voice_played = True
                            pool = get_char_sfx_pool(p.char_key, "select", SFX_TOAD_SELECTED_POOL)
                            self._play_sfx(pool, volume=0.85)
                        p.hop_timer += dt
                        hop_dur = 0.96  # 3 hops x 0.32s
                        if p.hop_timer < hop_dur:
                            sub = (p.hop_timer % 0.32) / 0.32
                            p.toad.root.y = p.y + math.sin(sub * math.pi) * 0.62
                        else:
                            p.toad.root.y = p.y
                            p.hop_done = True

            if seekers and all(p.hop_done for p in seekers) and net_manager.mode != "client":
                self._enter_reveal()
            return

        if self.phase == "REVEAL":
            self._update_spot_markers()
            if not self._reveal_emerged and self.phase_t >= self.REVEAL_DELAY_SECONDS:
                self._reveal_emerged = True
                self._reveal_done_t = self.phase_t
                if self._reveal_caught_slots:
                    for p in self._players:
                        if p.slot in self._reveal_caught_slots and not p.found:
                            p.found = True
                            self._set_player_alpha(p, 1.0)
                            # Face the camera when popping out
                            p.toad.root.rotation_y = self._base_face_yaw + 180.0 + TOAD_FACE_YAW_OFFSET
                            pool = get_char_sfx_pool(p.char_key, "die", SFX_TOAD_LOSE_POOL)
                            self._play_sfx(pool, volume=0.92)
                self._refresh_hud()

            if self._reveal_emerged and (self.phase_t - self._reveal_done_t) >= self.REVEAL_HOLD_SECONDS:
                if net_manager.mode != "client":
                    alive = sum(1 for p in self._players if p.is_hider and not p.found)
                    if alive <= 0:
                        self._trigger_finish(hiders_won=False)
                    elif self.round_num >= self.MAX_ROUNDS:
                        self._trigger_finish(hiders_won=True)
                    else:
                        self.round_num += 1
                        self._enter_hide()
            return

        if self.phase == "FINISH":
            if self.phase_t >= self.FINISH_PAUSE_SECONDS:
                self._show_results()
            return

        if self.phase == "RESULTS" and self._results is not None:
            action = self._results.update(dt, self.manager.input)
            if action == "REPLAY":
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "mp_replay"})
                self.manager.change_scene(self.name)
            elif action == "RETURN_MG":
                ResultsScreenPreset.exit_to_minigame_select(self.manager)
            elif action == "NEXT":
                ws = [int(x) for x in (self._winner_slots or [])]
                setattr(state, "scramble_last_winners", list(ws))
                setattr(state, "scramble_duel_winner_slot", int(ws[0]) if ws else 1)
                setattr(state, "scramble_return_mode", "party_mg")
                setattr(state, "scramble_return_from_duel", True)
                state.scramble_duel_active = False
                state.scramble_duel_participants = []
                setattr(state, "scramble_party_mg_active", False)
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "phase", "phase": "NEXT", "winners": list(ws)})
                self.manager.change_scene("ScrambledGames")
            elif action == "EXIT":
                ResultsScreenPreset.exit_to_mode_select(self.manager)
            elif action == "EXIT_LOBBY":
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "exit_lobby"})
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")

    def on_exit(self) -> None:
        self._stop_music()
        for p in self._players:
            try:
                self._set_player_alpha(p, 1.0)
                p.toad.destroy()
            except Exception:
                pass
        self._players.clear()
        if self._start_seq is not None:
            try:
                self._start_seq.dispose()
            except Exception:
                pass
            self._start_seq = None
        if self._results is not None:
            try:
                self._results.clear()
            except Exception:
                pass
            self._results = None
        try:
            from lighting import clear_scene_lighting
            clear_scene_lighting(self.lights)
        except Exception:
            pass
        self.lights = []
        super().on_exit()
