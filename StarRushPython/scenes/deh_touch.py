"""Deh Touch! — FFA tag minigame on the CerebralSectionA arena.

Rules:
  - 4 players (humans + CPUs) spawn around the arena.
  - One randomly selected player starts as 'Deh' and has their model swapped to Snomba.
  - When Deh tags a runner, that runner becomes the new Deh (model swaps to Snomba) and
    the previous Deh becomes a runner again.
  - Runners standing/swimming in the liquid (CerebralSectionA-Liquid.glb) can hold
    X / Shift / Click to briefly sink underwater and dodge surface tags.
  - Each player accumulates safe time whenever they are NOT Deh.
  - After 60 seconds, whoever avoided being Deh the longest wins!
  - Individual third-person spring-arm camera with wall/floor occlusion raycasting.
  - Synced intro (StartSequencePreset) and exit (ResultsScreenPreset, Scramble NEXT ready).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

from panda3d.core import TransparencyAttrib
from ursina import (
    Audio,
    Entity,
    Text,
    Vec3,
    camera,
    color,
    held_keys,
    lerp,
    mouse,
    raycast,
    scene,
    window,
)
from ursina.shaders import unlit_shader

from coords import color_rgb
from data.assets import (
    FONT_PARTY_CONFETTI,
    MODEL_CEREBRAL_SECTION_A,
    MODEL_CEREBRAL_SECTION_A_LIQUID,
    MODEL_CHARACTERS,
    MODEL_SNOMBA,
    MUSIC_SWIFT_ASCEND,
    SFX_SNOMBA_ATTACK,
    SFX_SNOMBA_HURT,
    SFX_TOAD_JUMP_POOL,
    get_char_sfx_pool,
)
from external_events.character_instruction import resolve_player_model_key
from model_utils import (
    AnimatedToad,
    TOAD_FACE_YAW_OFFSET,
    aim_camera_level,
    apply_scene_color_grade,
    setup_scene_lighting,
)
from network import net_manager
from results_screen import ResultEntry, ResultsScreenPreset
from scenes.base import BaseScene
from settings import settings
from start_sequence import StartSequencePreset
from state import state


# Arena & liquid geometry constants (matched to Blender world coords of CerebralSectionA GLBs)
MAP_SCALE = 1.0
WATER_Y = 2.07
ARENA_BOUND = 23.0
GRAVITY = 30.0
JUMP_VEL = 11.8
RUNNER_SPEED = 10.6
DEH_SPEED = 11.5
WATER_SPEED_MULT = 0.84
DIVE_SPEED_MULT = 0.72
DIVE_MAX_TIME = 1.0
DIVE_RECHARGE_RATE = 1.0 / 3.0  # 3.0s full refresh
DIVE_LOCKOUT = 3.0
DIVE_SINK_DEPTH = 1.35
TAG_RADIUS = 2.15
TAG_COOLDOWN = 1.45
MATCH_DURATION = 60.0
NET_SEND_HZ = 20.0

SPAWN_POINTS = [
    Vec3(-14.0, 6.5, -14.0),
    Vec3(14.0, 6.5, -14.0),
    Vec3(-14.0, 6.5, 14.0),
    Vec3(14.0, 6.5, 14.0),
]

SLOT_COLORS = [
    (66, 148, 255),   # P1 Blue
    (245, 72, 72),    # P2 Red
    (66, 218, 96),    # P3 Green
    (255, 224, 62),   # P4 Yellow
]


@dataclass
class DTPlayer:
    slot: int
    char_key: str
    role: str
    root: Entity
    toad: AnimatedToad
    snomba: AnimatedToad
    deh_ring: Entity
    tag_txt: Text
    pos: Vec3
    vel_y: float = 0.0
    yaw: float = 0.0
    grounded: bool = True
    in_water: bool = False
    diving: bool = False
    dive_energy: float = DIVE_MAX_TIME
    dive_lockout: float = 0.0
    is_deh: bool = False
    safe_time: float = 0.0
    tag_immune: float = 0.0
    anim_state: str = "idle"
    bob_t: float = 0.0
    cam_yaw: float = 0.0
    # Network input buffer on host for remote human clients
    net_move_x: float = 0.0
    net_move_z: float = 0.0
    net_jump_req: bool = False
    net_dive: bool = False
    # CPU steering state
    cpu_dir_timer: float = 0.0
    cpu_wander_angle: float = 0.0
    cpu_jump_cd: float = 0.0


class DehTouchScene(BaseScene):
    name = "DehTouch"

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self._mp_active: bool = False
        self._local_slot: int = 0
        self._phase: str = "INTRO"  # INTRO -> COUNTDOWN -> PLAY -> RESULTS
        self._match_time: float = MATCH_DURATION
        self._deh_slot: int = 0
        self._tag_global_cd: float = 0.0
        self._net_accum: float = 0.0
        self._countdown_rem: float = 3.0
        self._cam_yaw: float = 0.0
        self._cam_cur_pos: Vec3 = Vec3(0.0, 26.0, -34.0)
        self._cam_cur_look: Vec3 = Vec3(0.0, 2.5, 0.0)
        self._intro_t: float = 0.0
        self._map_ent: Entity | None = None
        self._tri_grid: dict[tuple[int, int], list[tuple[tuple[float,float,float], tuple[float,float,float], tuple[float,float,float]]]] = {}
        self._tri_cell: float = 2.5
        self._liquid_ent: Entity | None = None
        self._players: list[DTPlayer] = []
        self._music: Audio | None = None
        self._start_seq: StartSequencePreset | None = None
        self._results: ResultsScreenPreset | None = None
        self._finished_sent: bool = False
        self._exiting: bool = False
        self._prev_space: bool = False
        # HUD
        self._timer_txt: Text | None = None
        self._deh_banner: Text | None = None
        self._score_txts: list[Text] = []
        self._dive_bg: Entity | None = None
        self._dive_fill: Entity | None = None
        self._dive_lbl: Text | None = None
        self._hint_txt: Text | None = None

    def _is_host_or_offline(self) -> bool:
        return (not self._mp_active) or net_manager.mode == "host"

    def _play_sfx(self, path: str | list[str], volume: float = 0.72) -> None:
        if not path:
            return
        sfx_path = random.choice(path) if isinstance(path, list) else path
        vol = float(volume) * float(getattr(settings, "sfx_volume", 0.8))
        if vol <= 0.01:
            return
        try:
            a = Audio(sfx_path, autoplay=True, loop=False, volume=vol)
            self.track(a)
        except Exception:
            pass

    def _build_height_sampler(self) -> None:
        """Extract exact world-space triangles from CerebralSectionA GeomNodes into a 2D XZ grid."""
        self._tri_grid.clear()
        if self._map_ent is None:
            return
        try:
            from panda3d.core import GeomVertexReader
            cell = self._tri_cell
            tri_count = 0
            for gnp in self._map_ent.findAllMatches("**/+GeomNode"):
                mat = gnp.getMat(self._map_ent)
                gnode = gnp.node()
                for gi in range(gnode.getNumGeoms()):
                    geom = gnode.getGeom(gi)
                    vdata = geom.getVertexData()
                    if not vdata.hasColumn("vertex"):
                        continue
                    reader = GeomVertexReader(vdata, "vertex")
                    verts: list[tuple[float, float, float]] = []
                    while not reader.isAtEnd():
                        pt = mat.xformPoint(reader.getData3f())
                        verts.append((float(pt.x), float(pt.y), float(pt.z)))
                    for pi in range(geom.getNumPrimitives()):
                        prim = geom.getPrimitive(pi).decompose()
                        for k in range(prim.getNumPrimitives()):
                            s = prim.getPrimitiveStart(k)
                            e = prim.getPrimitiveEnd(k)
                            if e - s < 3:
                                continue
                            i0 = prim.getVertex(s)
                            i1 = prim.getVertex(s + 1)
                            i2 = prim.getVertex(s + 2)
                            if i0 >= len(verts) or i1 >= len(verts) or i2 >= len(verts):
                                continue
                            a, b, c = verts[i0], verts[i1], verts[i2]
                            min_x = min(a[0], b[0], c[0])
                            max_x = max(a[0], b[0], c[0])
                            min_z = min(a[2], b[2], c[2])
                            max_z = max(a[2], b[2], c[2])
                            if abs(min_x) > 80.0 or abs(max_x) > 80.0 or abs(min_z) > 80.0 or abs(max_z) > 80.0:
                                continue
                            # Skip near-vertical walls when building walkable surface grid
                            ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
                            vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
                            nx = uy * vz - uz * vy
                            ny = uz * vx - ux * vz
                            nz = ux * vy - uy * vx
                            nl = math.sqrt(nx * nx + ny * ny + nz * nz)
                            if nl < 1e-6 or abs(ny) / nl < 0.25:
                                continue
                            tri = (a, b, c)
                            cx0, cx1 = int(math.floor(min_x / cell)), int(math.floor(max_x / cell))
                            cz0, cz1 = int(math.floor(min_z / cell)), int(math.floor(max_z / cell))
                            for cx in range(cx0, cx1 + 1):
                                for cz in range(cz0, cz1 + 1):
                                    self._tri_grid.setdefault((cx, cz), []).append(tri)
                            tri_count += 1
            print(f"[DehTouch] Height grid ready: {tri_count} walkable tris, {len(self._tri_grid)} cells", flush=True)
        except Exception as exc:
            print(f"[DehTouch] Height grid error: {exc}", flush=True)

    @staticmethod
    def _tri_height_xz(
        x: float,
        z: float,
        a: tuple[float, float, float],
        b: tuple[float, float, float],
        c: tuple[float, float, float],
    ) -> float | None:
        v0x, v0z = c[0] - a[0], c[2] - a[2]
        v1x, v1z = b[0] - a[0], b[2] - a[2]
        v2x, v2z = x - a[0], z - a[2]
        denom = v0x * v1z - v1x * v0z
        if abs(denom) < 1e-7:
            return None
        inv = 1.0 / denom
        u = (v2x * v1z - v1x * v2z) * inv
        v = (v0x * v2z - v2x * v0z) * inv
        if u >= -0.02 and v >= -0.02 and (u + v) <= 1.02:
            w = 1.0 - u - v
            return w * a[1] + v * b[1] + u * c[1]
        return None

    def _sample_ground_y(self, x: float, z: float, ref_y: float = 12.0) -> float:
        """Exact triangle-grid ground height at (x, z); falls back to raycast or water level."""
        if self._tri_grid:
            cx = int(math.floor(x / self._tri_cell))
            cz = int(math.floor(z / self._tri_cell))
            tris = self._tri_grid.get((cx, cz))
            if tris:
                best_y: float | None = None
                highest_any: float | None = None
                for a, b, c in tris:
                    hy = self._tri_height_xz(x, z, a, b, c)
                    if hy is None:
                        continue
                    if highest_any is None or hy > highest_any:
                        highest_any = hy
                    if hy <= ref_y + 4.0 and (best_y is None or hy > best_y):
                        best_y = hy
                if best_y is not None:
                    return best_y
                if highest_any is not None:
                    return highest_any
        if self._map_ent is not None:
            try:
                hit = raycast(
                    origin=Vec3(x, max(ref_y + 6.0, 18.0), z),
                    direction=Vec3(0.0, -1.0, 0.0),
                    distance=42.0,
                    ignore=tuple(p.root for p in self._players),
                    traverse_target=self._map_ent,
                )
                if hit.hit and hit.world_point is not None:
                    return float(hit.world_point.y)
            except Exception:
                pass
        return WATER_Y - 0.15

    def _build_arena(self) -> None:
        window.color = color.rgba(*color_rgb(92, 168, 224))
        for ent in setup_scene_lighting("sunny_day"):
            self.track(ent)

        # Solid terrain (CerebralSectionA.glb)
        self._map_ent = self.track(Entity(
            parent=scene,
            model=MODEL_CEREBRAL_SECTION_A,
            position=(0.0, 0.0, 0.0),
            scale=MAP_SCALE,
            double_sided=True,
        ))
        # Walkable ground collision is handled by _build_height_sampler() (no degenerate Panda3D CollisionPolygon errors).
        apply_scene_color_grade(self._map_ent, "default")
        self._build_height_sampler()

        # Matching liquid mesh (CerebralSectionA-Liquid.glb) at identical origin/scale
        self._liquid_ent = self.track(Entity(
            parent=scene,
            model=MODEL_CEREBRAL_SECTION_A_LIQUID,
            position=(0.0, 0.0, 0.0),
            scale=MAP_SCALE,
            double_sided=True,
        ))
        try:
            self._liquid_ent.setTransparency(TransparencyAttrib.MAlpha)
            self._liquid_ent.setColorScale(0.75, 0.94, 1.0, 0.72)
        except Exception:
            pass

    def _build_players(self) -> None:
        pid = state.PlayerIdentification
        assigns = [pid.AssignP1, pid.AssignP2, pid.AssignP3, pid.AssignP4]
        chars = [
            state.StoredValues.CharacterPlayers.CharacterP1,
            state.StoredValues.CharacterPlayers.CharacterP2,
            state.StoredValues.CharacterPlayers.CharacterP3,
            state.StoredValues.CharacterPlayers.CharacterP4,
        ]
        default_chars = ["RedToad", "BlueToad", "GreenToad", "YellowToad"]
        self._players.clear()
        for slot in range(4):
            raw_role = str(assigns[slot] or "Computer")
            role = "CPU" if raw_role.lower() in ("cpu", "computer") else raw_role
            raw_char = str(chars[slot] or default_chars[slot])
            char_key = resolve_player_model_key(raw_char) or default_chars[slot]
            model_path = MODEL_CHARACTERS.get(char_key, MODEL_CHARACTERS["RedToad"])
            sp = SPAWN_POINTS[slot % len(SPAWN_POINTS)]
            gy = self._sample_ground_y(sp.x, sp.z, 25.0)
            pos = Vec3(sp.x, max(gy, WATER_Y - 0.1), sp.z)

            root = self.track(Entity(parent=scene, position=pos))
            toad = AnimatedToad(
                model_path,
                position=(0.0, 0.0, 0.0),
                target_height=2.25,
                parent=root,
            )
            toad.play_anim("idle", loop=True)

            # Pre-attach hidden animated Snomba model for instant Deh swap
            snomba = AnimatedToad(
                MODEL_SNOMBA,
                position=(0.0, 0.0, 0.0),
                target_height=2.45,
                parent=root,
            )
            snomba.root.rotation_y = TOAD_FACE_YAW_OFFSET
            snomba.root.visible = False

            # Ground indicator ring for Deh
            ring = self.track(Entity(
                parent=root,
                model="circle",
                rotation_x=90,
                position=(0.0, 0.12, 0.0),
                scale=2.85,
                color=color.rgba(*color_rgb(255, 68, 42, 185)),
                shader=unlit_shader,
            ))
            ring.visible = False

            # Overhead name / DEH tag
            lbl_col = SLOT_COLORS[slot % len(SLOT_COLORS)]
            tag = self.track(Text(
                text=f"P{slot + 1}",
                parent=root,
                position=(0.0, 3.15, 0.0),
                origin=(0, 0),
                scale=7.2,
                color=color.rgba(*color_rgb(*lbl_col)),
                billboard=True,
                font=FONT_PARTY_CONFETTI,
            ))

            yaw_to_center = math.degrees(math.atan2(-pos.x, -pos.z))
            p = DTPlayer(
                slot=slot,
                char_key=char_key,
                role=role,
                root=root,
                toad=toad,
                snomba=snomba,
                deh_ring=ring,
                tag_txt=tag,
                pos=pos,
                yaw=yaw_to_center,
                cam_yaw=yaw_to_center,
                cpu_wander_angle=random.uniform(0.0, math.tau),
            )
            self._players.append(p)

    def _build_hud(self) -> None:
        # Top center timer pill
        self.track(Entity(
            parent=camera.ui,
            model="quad",
            position=(0.0, 0.435, -0.10),
            scale=(0.24, 0.092),
            color=color.rgba(*color_rgb(22, 26, 44, 215)),
            shader=unlit_shader,
        ))
        self._timer_txt = self.track(Text(
            text=f"{int(MATCH_DURATION)}",
            origin=(0, 0),
            position=(0.0, 0.435, -0.14),
            scale=1.65,
            color=color.rgba(*color_rgb(255, 232, 92)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._deh_banner = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0.0, 0.355, -0.14),
            scale=1.05,
            color=color.rgba(*color_rgb(255, 112, 72)),
            font=FONT_PARTY_CONFETTI,
        ))

        # Safe-time score strip (top corners: P1/P2 left, P3/P4 right)
        self._score_txts = []
        xs = [-0.66, -0.40, 0.40, 0.66]
        for slot in range(4):
            sc = SLOT_COLORS[slot % len(SLOT_COLORS)]
            self.track(Entity(
                parent=camera.ui,
                model="quad",
                position=(xs[slot], 0.435, -0.10),
                scale=(0.22, 0.072),
                color=color.rgba(*color_rgb(18, 22, 38, 198)),
                shader=unlit_shader,
            ))
            t = self.track(Text(
                text=f"P{slot + 1}: 0.0s",
                origin=(0, 0),
                position=(xs[slot], 0.435, -0.14),
                scale=0.86,
                color=color.rgba(*color_rgb(*sc)),
                font=FONT_PARTY_CONFETTI,
            ))
            self._score_txts.append(t)

        # Runner dive / breath meter (shown only when local runner is in liquid)
        self._dive_bg = self.track(Entity(
            parent=camera.ui,
            model="quad",
            position=(0.0, -0.34, -0.10),
            scale=(0.34, 0.036),
            color=color.rgba(*color_rgb(14, 24, 38, 215)),
            shader=unlit_shader,
        ))
        self._dive_fill = self.track(Entity(
            parent=camera.ui,
            model="quad",
            origin=(-0.5, 0.0),
            position=(-0.16, -0.34, -0.12),
            scale=(0.32, 0.022),
            color=color.rgba(*color_rgb(68, 214, 255)),
            shader=unlit_shader,
        ))
        self._dive_lbl = self.track(Text(
            text="BREATH  [Hold X / Shift to Sink]",
            origin=(0, 0),
            position=(0.0, -0.30, -0.14),
            scale=0.72,
            color=color.rgba(*color_rgb(168, 238, 255)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._dive_bg.visible = False
        self._dive_fill.visible = False
        self._dive_lbl.visible = False

        self._hint_txt = self.track(Text(
            text="Move: Stick/WASD  |  Jump: A/Space  |  Sink (1s): X/Shift  |  Cam: Q/E",
            origin=(0, 0),
            position=(0.0, -0.445, -0.14),
            scale=0.68,
            color=color.rgba(*color_rgb(240, 246, 255, 220)),
            font=FONT_PARTY_CONFETTI,
        ))

    def _apply_deh_visuals(self, deh_slot: int, play_fx: bool = False) -> None:
        if not self._players:
            return
        self._deh_slot = int(deh_slot) % len(self._players)
        for p in self._players:
            now_deh = (p.slot == self._deh_slot)
            p.is_deh = now_deh
            if now_deh:
                p.diving = False
                p.toad.root.visible = False
                p.snomba.root.visible = True
                p.deh_ring.visible = True
                p.tag_txt.text = f"P{p.slot + 1} [DEH]"
                p.tag_txt.color = color.rgba(*color_rgb(255, 86, 56))
                p.tag_txt.scale = 8.4
                if play_fx:
                    p.tag_immune = TAG_COOLDOWN
            else:
                p.snomba.root.visible = False
                p.toad.root.visible = True
                p.deh_ring.visible = False
                sc = SLOT_COLORS[p.slot % len(SLOT_COLORS)]
                p.tag_txt.text = f"P{p.slot + 1}"
                p.tag_txt.color = color.rgba(*color_rgb(*sc))
                p.tag_txt.scale = 7.2
        if self._deh_banner is not None:
            self._deh_banner.text = f"P{self._deh_slot + 1} IS DEH!"
        if play_fx:
            self._play_sfx(SFX_SNOMBA_ATTACK, 0.78)
            self._play_sfx(SFX_SNOMBA_HURT, 0.55)

    def on_enter(self) -> None:
        super().on_enter()
        self._mp_active = (net_manager.mode in ("host", "client"))
        self._local_slot = int(net_manager.local_slot) if self._mp_active else 0
        self._phase = "INTRO"
        self._intro_t = 0.0
        self._match_time = MATCH_DURATION
        self._countdown_rem = 3.0
        self._tag_global_cd = 0.0
        self._net_accum = 0.0
        self._finished_sent = False
        self._exiting = False
        self._prev_space = False

        self._build_arena()
        self._build_players()
        self._build_hud()

        self._start_seq = StartSequencePreset(self.tweens)
        self._results = ResultsScreenPreset(self.tweens)
        self._results.start_fade_in(0.45)

        if self._is_host_or_offline():
            start_deh = random.randint(0, 3)
            self._apply_deh_visuals(start_deh, play_fx=False)
            if self._mp_active:
                net_manager.broadcast_or_send({
                    "type": "dt_init",
                    "deh_slot": int(start_deh),
                    "duration": float(MATCH_DURATION),
                })
        else:
            self._apply_deh_visuals(0, play_fx=False)

        local_p = self._players[self._local_slot % len(self._players)] if self._players else None
        self._cam_yaw = local_p.cam_yaw if local_p is not None else 0.0
        self._cam_cur_pos = Vec3(0.0, 26.0, -34.0)
        self._cam_cur_look = Vec3(0.0, 2.5, 0.0)
        aim_camera_level(self._cam_cur_pos, self._cam_cur_look)

        try:
            mv = float(getattr(settings, "music_volume", 0.55))
            if mv > 0.01:
                self._music = self.track(Audio(MUSIC_SWIFT_ASCEND, autoplay=True, loop=True, volume=mv * 0.72))
        except Exception:
            self._music = None

    def _update_spring_arm_camera(self, dt: float) -> None:
        if not self._players:
            return
        if not self._players:
            return
        lp = self._players[self._local_slot % len(self._players)]
        if self._phase == "INTRO":
            ang = self._intro_t * 0.65
            orbit_pos = Vec3(math.sin(ang) * (ARENA_BOUND - 1.8), 21.0, math.cos(ang) * (ARENA_BOUND - 1.8))
            orbit_look = Vec3(0.0, 2.2, 0.0)
            t = min(1.0, self._intro_t / 1.8)
            ease = t * t * (3.0 - 2.0 * t)
            arm_rad = math.radians(self._cam_yaw)
            target_pos = lp.pos + Vec3(-math.sin(arm_rad) * 11.5, 5.4, -math.cos(arm_rad) * 11.5)
            target_look = lp.pos + Vec3(0.0, 1.8, 0.0)
            cam_p = lerp(orbit_pos, target_pos, ease)
            cam_l = lerp(orbit_look, target_look, ease)
            cam_bound = ARENA_BOUND - 1.8
            cam_p.x = max(-cam_bound, min(cam_bound, cam_p.x))
            cam_p.z = max(-cam_bound, min(cam_bound, cam_p.z))
            cgy = self._sample_ground_y(cam_p.x, cam_p.z, cam_p.y + 8.0)
            if cam_p.y < max(cgy + 2.5, WATER_Y + 1.8):
                cam_p.y = max(cgy + 2.5, WATER_Y + 1.8)
            self._cam_cur_pos = cam_p
            self._cam_cur_look = cam_l
            aim_camera_level(cam_p, cam_l)
            return

        arm_len = 11.5
        cam_bound = ARENA_BOUND - 1.6
        pivot = lp.pos + Vec3(0.0, 2.25, 0.0)
        rad = math.radians(self._cam_yaw)
        back_dir = Vec3(-math.sin(rad), 0.38, -math.cos(rad)).normalized()
        safe_d = arm_len

        # Spring-arm terrain clearance march so camera never clips under pink hills
        for frac in (0.25, 0.42, 0.58, 0.74, 0.88, 1.0):
            test_p = pivot + back_dir * (arm_len * frac)
            tx = max(-cam_bound, min(cam_bound, test_p.x))
            tz = max(-cam_bound, min(cam_bound, test_p.z))
            tgy = self._sample_ground_y(tx, tz, test_p.y + 6.0)
            if test_p.y < tgy + 1.6:
                safe_d = max(3.6, arm_len * max(0.28, frac - 0.14))
                break

        ideal_pos = pivot + back_dir * safe_d
        ideal_pos.x = max(-cam_bound, min(cam_bound, ideal_pos.x))
        ideal_pos.z = max(-cam_bound, min(cam_bound, ideal_pos.z))
        cam_gy = self._sample_ground_y(ideal_pos.x, ideal_pos.z, ideal_pos.y + 8.0)
        min_cam_y = max(cam_gy + 2.35, WATER_Y + 1.75)
        if ideal_pos.y < min_cam_y:
            ideal_pos.y = min_cam_y

        k_pos = min(1.0, dt * 8.5)
        k_look = min(1.0, dt * 11.0)
        self._cam_cur_pos = lerp(self._cam_cur_pos, ideal_pos, k_pos)
        self._cam_cur_pos.x = max(-cam_bound, min(cam_bound, self._cam_cur_pos.x))
        self._cam_cur_pos.z = max(-cam_bound, min(cam_bound, self._cam_cur_pos.z))
        cur_cgy = self._sample_ground_y(self._cam_cur_pos.x, self._cam_cur_pos.z, self._cam_cur_pos.y + 8.0)
        cur_min_y = max(cur_cgy + 2.35, WATER_Y + 1.75)
        if self._cam_cur_pos.y < cur_min_y:
            self._cam_cur_pos.y = cur_min_y
        target_look = lp.pos + Vec3(0.0, 1.65, 0.0)
        self._cam_cur_look = lerp(self._cam_cur_look, target_look, k_look)
        aim_camera_level(self._cam_cur_pos, self._cam_cur_look)

    def _read_local_input(self, inp: Any) -> tuple[float, float, bool, bool, float]:
        # Camera yaw turn (Q/E)
        turn = 0.0
        if held_keys.get("q", 0):
            turn -= 1.0
        if held_keys.get("e", 0):
            turn += 1.0

        # Movement from InputHandler (supports controller stick + d-pad + WASD/Arrows)
        mx, mz = 0.0, 0.0
        try:
            mv = inp.get_move_vector(1)
            mx, mz = float(mv[0]), float(mv[1])
        except Exception:
            pass
        mag = math.hypot(mx, mz)
        if mag > 1.0:
            mx /= mag
            mz /= mag

        # Jump (A / Space edge)
        space_now = bool(held_keys.get("space", 0))
        space_just = space_now and (not self._prev_space)
        self._prev_space = space_now
        jump = False
        try:
            jump = bool(inp.button_just_pressed(1, "A") or space_just)
        except Exception:
            jump = space_just

        # Dive / sink underwater (hold X / Shift / Click)
        dive = False
        try:
            dive = bool(
                inp.button_pressed(1, "X")
                or held_keys.get("shift", 0)
                or held_keys.get("left shift", 0)
                or held_keys.get("right shift", 0)
                or mouse.left
            )
        except Exception:
            pass

        # Convert stick/WASD relative to local camera yaw into world XZ
        rad = math.radians(self._cam_yaw)
        fwd_x, fwd_z = math.sin(rad), math.cos(rad)
        rgt_x, rgt_z = math.cos(rad), -math.sin(rad)
        wx = fwd_x * mz + rgt_x * mx
        wz = fwd_z * mz + rgt_z * mx
        return wx, wz, jump, dive, turn

    def _compute_cpu_input(self, p: DTPlayer, dt: float) -> tuple[float, float, bool, bool]:
        p.cpu_dir_timer -= dt
        p.cpu_jump_cd = max(0.0, p.cpu_jump_cd - dt)
        deh_p = self._players[self._deh_slot % len(self._players)]

        wx = 0.0
        wz = 0.0
        jump = False
        dive = False

        if p.is_deh:
            best = None
            best_d = 9999.0
            for other in self._players:
                if other.slot == p.slot or other.diving:
                    continue
                d = math.hypot(other.pos.x - p.pos.x, other.pos.z - p.pos.z)
                if d < best_d:
                    best_d = d
                    best = other
            if best is None:
                best = next((o for o in self._players if o.slot != p.slot), None)
            if best is not None:
                dx = best.pos.x - p.pos.x
                dz = best.pos.z - p.pos.z
                d = max(1e-4, math.hypot(dx, dz))
                wx, wz = dx / d, dz / d
                if p.grounded and p.cpu_jump_cd <= 0.0 and random.random() < dt * 0.6:
                    jump = True
                    p.cpu_jump_cd = 1.6
        else:
            dx = p.pos.x - deh_p.pos.x
            dz = p.pos.z - deh_p.pos.z
            d = math.hypot(dx, dz)
            if d < 14.0 and d > 1e-3:
                wx, wz = dx / d, dz / d
                if p.in_water and d < 5.5 and p.dive_energy > 0.35 and p.dive_lockout <= 0.0:
                    dive = True
                if p.grounded and p.cpu_jump_cd <= 0.0 and d < 6.0 and random.random() < dt * 1.1:
                    jump = True
                    p.cpu_jump_cd = 1.4
            else:
                if p.cpu_dir_timer <= 0.0:
                    p.cpu_wander_angle = random.uniform(0.0, math.tau)
                    p.cpu_dir_timer = random.uniform(0.9, 2.0)
                wx = math.sin(p.cpu_wander_angle)
                wz = math.cos(p.cpu_wander_angle)

            if abs(p.pos.x) > ARENA_BOUND - 4.0:
                wx += -math.copysign(1.2, p.pos.x)
            if abs(p.pos.z) > ARENA_BOUND - 4.0:
                wz += -math.copysign(1.2, p.pos.z)

        mag = math.hypot(wx, wz)
        if mag > 1.0:
            wx /= mag
            wz /= mag
        return wx, wz, jump, dive

    def _step_player_physics(
        self, p: DTPlayer, wx: float, wz: float, jump: bool, dive_req: bool, dt: float
    ) -> None:
        if p.tag_immune > 0.0:
            p.tag_immune = max(0.0, p.tag_immune - dt)

        gy = self._sample_ground_y(p.pos.x, p.pos.z, p.pos.y)
        in_liquid = (gy <= WATER_Y + 0.15) or (p.pos.y <= WATER_Y + 0.25)
        p.in_water = in_liquid

        if p.dive_lockout > 0.0:
            p.dive_lockout = max(0.0, p.dive_lockout - dt)

        can_dive = (not p.is_deh) and p.in_water and (p.dive_lockout <= 0.0) and (p.dive_energy > 0.02)
        if can_dive and dive_req:
            p.diving = True
            p.dive_energy = max(0.0, p.dive_energy - dt)
            if p.dive_energy <= 0.0:
                p.diving = False
                p.dive_lockout = DIVE_LOCKOUT
        else:
            p.diving = False
            p.dive_energy = min(DIVE_MAX_TIME, p.dive_energy + dt * DIVE_RECHARGE_RATE)

        speed = DEH_SPEED if p.is_deh else RUNNER_SPEED
        if p.diving:
            speed *= DIVE_SPEED_MULT
        elif p.in_water:
            speed *= WATER_SPEED_MULT

        p.pos.x = max(-ARENA_BOUND, min(ARENA_BOUND, p.pos.x + wx * speed * dt))
        p.pos.z = max(-ARENA_BOUND, min(ARENA_BOUND, p.pos.z + wz * speed * dt))

        moving = math.hypot(wx, wz) > 0.12
        if moving:
            target_yaw = math.degrees(math.atan2(wx, wz))
            diff = (target_yaw - p.yaw + 180.0) % 360.0 - 180.0
            p.yaw += diff * min(1.0, dt * 12.0)

        target_floor = max(gy, WATER_Y - (DIVE_SINK_DEPTH if p.diving else 0.05))
        if p.diving:
            p.vel_y = 0.0
            p.pos.y = lerp(p.pos.y, WATER_Y - DIVE_SINK_DEPTH, min(1.0, dt * 9.0))
            p.grounded = False
        else:
            if jump and p.grounded:
                p.vel_y = JUMP_VEL
                p.grounded = False
                if not p.is_deh:
                    self._play_sfx(get_char_sfx_pool(p.char_key, "jump", SFX_TOAD_JUMP_POOL), 0.55)
            p.vel_y -= GRAVITY * dt
            p.pos.y += p.vel_y * dt
            if p.pos.y <= target_floor:
                p.pos.y = target_floor
                p.vel_y = 0.0
                p.grounded = True

        self._apply_player_visuals(p, moving, dt)

    def _apply_player_visuals(self, p: DTPlayer, moving: bool, dt: float) -> None:
        p.root.position = p.pos
        p.root.rotation_y = p.yaw

        if p.is_deh:
            p.bob_t += dt * 7.5
            p.deh_ring.scale = 2.65 + math.sin(p.bob_t) * 0.25
            p.snomba.root.y = abs(math.sin(p.bob_t * 1.15)) * (0.28 if moving else 0.08)
            sn_anim = "walk" if moving else "idle"
            try:
                p.snomba.play_anim(sn_anim, loop=True)
                p.snomba.update_anim_loop(dt)
            except Exception:
                pass
        else:
            try:
                p.toad.root.setTransparency(TransparencyAttrib.MAlpha)
                p.toad.root.setColorScale(
                    0.55 if p.diving else 1.0,
                    0.82 if p.diving else 1.0,
                    1.0,
                    0.48 if p.diving else 1.0,
                )
            except Exception:
                pass

        desired = "jump" if (not p.grounded and not p.diving) else ("walk" if moving else "idle")
        if desired != p.anim_state:
            p.anim_state = desired
            try:
                p.toad.play_anim(desired, loop=(desired != "jump"))
            except Exception:
                pass
        try:
            p.toad.update_anim_loop(dt)
        except Exception:
            pass

    def _check_tags(self) -> None:
        if self._tag_global_cd > 0.0:
            return
        deh_p = self._players[self._deh_slot % len(self._players)]
        if deh_p.tag_immune > 0.0:
            return
        for other in self._players:
            if other.slot == deh_p.slot or other.diving or other.tag_immune > 0.0:
                continue
            dx = other.pos.x - deh_p.pos.x
            dz = other.pos.z - deh_p.pos.z
            dy = abs(other.pos.y - deh_p.pos.y)
            if math.hypot(dx, dz) <= TAG_RADIUS and dy <= 2.4:
                old_deh = deh_p.slot
                new_deh = other.slot
                self._tag_global_cd = 0.45
                self._apply_deh_visuals(new_deh, play_fx=True)
                self._players[old_deh].tag_immune = TAG_COOLDOWN
                if self._mp_active:
                    net_manager.broadcast_or_send({
                        "type": "dt_tag",
                        "deh_slot": int(new_deh),
                        "old_deh": int(old_deh),
                    })
                break

    def _update_hud(self) -> None:
        if self._timer_txt is not None:
            t_disp = max(0, int(math.ceil(self._match_time)))
            self._timer_txt.text = str(t_disp)
            self._timer_txt.color = (
                color.rgba(*color_rgb(255, 86, 68))
                if t_disp <= 10
                else color.rgba(*color_rgb(255, 232, 92))
            )
        for p in self._players:
            if p.slot < len(self._score_txts):
                mark = " [DEH]" if p.is_deh else ""
                self._score_txts[p.slot].text = f"P{p.slot + 1}: {p.safe_time:0.1f}s{mark}"

        lp = self._players[self._local_slot % len(self._players)]
        show_dive = (self._phase == "PLAY") and (not lp.is_deh) and lp.in_water
        if self._dive_bg is not None:
            self._dive_bg.visible = show_dive
        if self._dive_fill is not None:
            self._dive_fill.visible = show_dive
            frac = max(0.0, min(1.0, lp.dive_energy / DIVE_MAX_TIME))
            self._dive_fill.scale_x = 0.32 * frac
            self._dive_fill.color = (
                color.rgba(*color_rgb(255, 118, 86))
                if lp.dive_lockout > 0.0
                else color.rgba(*color_rgb(68, 214, 255))
            )
        if self._dive_lbl is not None:
            self._dive_lbl.visible = show_dive
            if show_dive:
                if lp.dive_lockout > 0.0:
                    self._dive_lbl.text = f"REFRESHING  ({lp.dive_lockout:0.1f}s)"
                else:
                    self._dive_lbl.text = "HIDE UNDERWATER  [Hold X / Shift - 1s]"

    def _trigger_finish(self) -> None:
        if self._finished_sent:
            return
        self._finished_sent = True
        self._phase = "RESULTS"
        scores = [round(p.safe_time, 2) for p in self._players]
        best = max(scores) if scores else 0.0
        winners = [i for i, s in enumerate(scores) if abs(s - best) < 0.05]
        if self._mp_active and net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "dt_finish",
                "scores": scores,
                "winners": winners,
            })
        self._show_results(scores, winners)

    def _show_results(self, scores: list[float], winners: list[int]) -> None:
        if self._hint_txt is not None:
            self._hint_txt.visible = False
        if self._dive_bg is not None:
            self._dive_bg.visible = False
        if self._dive_fill is not None:
            self._dive_fill.visible = False
        if self._dive_lbl is not None:
            self._dive_lbl.visible = False

        order = sorted(range(len(self._players)), key=lambda i: (-scores[i], i))
        entries: list[ResultEntry] = []
        last_score = None
        cur_place = 1
        for rank_idx, slot in enumerate(order):
            p = self._players[slot]
            sc = scores[slot]
            if last_score is None or abs(sc - last_score) >= 0.05:
                cur_place = rank_idx + 1
                last_score = sc
            entries.append(ResultEntry(
                slot=slot,
                char_key=p.char_key,
                role=p.role,
                place=cur_place,
                is_team_winner=(slot in winners),
            ))

        is_party = bool(getattr(state, "scramble_party_mg_active", False))
        if self._results is not None:
            self._results.show(
                entries,
                cam_pos=Vec3(camera.position),
                is_team_mode=False,
                is_party_mode=is_party,
            )

    def _poll_network(self) -> None:
        if not self._mp_active:
            return
        for msg in net_manager.poll_messages():
            mtype = str(msg.get("type", ""))
            if mtype == "dt_init" and net_manager.mode == "client":
                self._apply_deh_visuals(int(msg.get("deh_slot", 0)), play_fx=False)
                self._match_time = float(msg.get("duration", MATCH_DURATION))
            elif mtype == "dt_input" and net_manager.mode == "host":
                slot = int(msg.get("slot", -1))
                if 0 <= slot < len(self._players):
                    pl = self._players[slot]
                    pl.net_move_x = float(msg.get("mx", 0.0))
                    pl.net_move_z = float(msg.get("mz", 0.0))
                    if msg.get("jump"):
                        pl.net_jump_req = True
                    pl.net_dive = bool(msg.get("dive", False))
            elif mtype == "dt_tag" and net_manager.mode == "client":
                self._apply_deh_visuals(int(msg.get("deh_slot", 0)), play_fx=True)
            elif mtype == "dt_phase" and net_manager.mode == "client":
                ph = str(msg.get("phase", ""))
                if ph == "COUNTDOWN" and self._phase == "INTRO":
                    self._phase = "COUNTDOWN"
                    self._countdown_rem = 3.0
                elif ph == "PLAY" and self._phase != "PLAY":
                    self._phase = "PLAY"
                    if self._start_seq is not None:
                        self._start_seq.hide_countdown()
                        self._start_seq.play_start()
            elif mtype == "dt_state" and net_manager.mode == "client":
                self._match_time = float(msg.get("t", self._match_time))
                deh_s = int(msg.get("deh", self._deh_slot))
                if deh_s != self._deh_slot:
                    self._apply_deh_visuals(deh_s, play_fx=True)
                pstates = msg.get("p", [])
                for ps in pstates:
                    s = int(ps.get("s", -1))
                    if 0 <= s < len(self._players):
                        pl = self._players[s]
                        pl.pos = Vec3(float(ps["x"]), float(ps["y"]), float(ps["z"]))
                        pl.yaw = float(ps["yaw"])
                        pl.safe_time = float(ps["st"])
                        pl.diving = bool(ps.get("dv", False))
                        pl.in_water = bool(ps.get("iw", False))
                        pl.dive_energy = float(ps.get("de", DIVE_MAX_TIME))
                        pl.grounded = bool(ps.get("gr", True))
                        self._apply_player_visuals(pl, bool(ps.get("mv", False)), 0.05)
            elif mtype == "dt_finish" and net_manager.mode == "client":
                self._phase = "RESULTS"
                scores = [float(x) for x in msg.get("scores", [0.0] * 4)]
                winners = [int(x) for x in msg.get("winners", [])]
                self._show_results(scores, winners)
            elif mtype == "mp_replay" and net_manager.mode == "client":
                setattr(state, "_skip_pre_mg_once", True)
                self.manager.change_scene("DehTouch")
            elif mtype == "phase" and net_manager.mode == "client":
                ph = str(msg.get("phase", ""))
                if ph == "EXIT":
                    ResultsScreenPreset.handle_client_exit(self.manager, msg)
                elif ph == "EXIT_MG":
                    ResultsScreenPreset.handle_client_exit_to_mg_select(self.manager, msg)
                elif ph == "NEXT":
                    setattr(state, "scramble_return_mode", "party_mg")
                    setattr(state, "scramble_return_from_duel", True)
                    w_list = [int(x) for x in msg.get("winners", [])]
                    setattr(state, "scramble_last_winners", w_list)
                    if w_list:
                        setattr(state, "scramble_duel_winner_slot", w_list[0])
                    self.manager.change_scene("ScrambledGames")

    def update(self, dt: float) -> None:
        dt = min(dt, 0.05)
        inp = self.manager.input
        super().update(dt)
        self._poll_network()

        if self._phase == "RESULTS":
            if self._results is not None and not self._exiting:
                action = self._results.update(dt, inp)
                if action == "RETURN_MG":
                    self._exiting = True
                    ResultsScreenPreset.exit_to_minigame_select(self.manager)
                elif action == "REPLAY":
                    self._exiting = True
                    setattr(state, "_skip_pre_mg_once", True)
                    if self._mp_active and net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "mp_replay"})
                    self.manager.change_scene("DehTouch")
                elif action == "NEXT":
                    self._exiting = True
                    scores = [round(p.safe_time, 2) for p in self._players]
                    best = max(scores) if scores else 0.0
                    winners = [i for i, s in enumerate(scores) if abs(s - best) < 0.05]
                    setattr(state, "scramble_return_mode", "party_mg")
                    setattr(state, "scramble_return_from_duel", True)
                    setattr(state, "scramble_last_winners", winners)
                    if winners:
                        setattr(state, "scramble_duel_winner_slot", winners[0])
                    if self._mp_active and net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "phase",
                            "phase": "NEXT",
                            "winners": winners,
                        })
                    self.manager.change_scene("ScrambledGames")
                elif action == "EXIT":
                    self._exiting = True
                    ResultsScreenPreset.exit_to_mode_select(self.manager)
                elif action == "EXIT_LOBBY":
                    self._exiting = True
                    if self._mp_active:
                        net_manager.broadcast_or_send({"type": "exit_lobby"})
                    ResultsScreenPreset.exit_to_mode_select(self.manager)
            return

        wx, wz, jump, dive, cam_turn = self._read_local_input(inp)
        if abs(cam_turn) > 0.01:
            self._cam_yaw = (self._cam_yaw + cam_turn * 115.0 * dt) % 360.0
        elif self._phase == "PLAY" and self._players and math.hypot(wx, wz) > 0.15:
            lp_f = self._players[self._local_slot % len(self._players)]
            diff_y = (lp_f.yaw - self._cam_yaw + 180.0) % 360.0 - 180.0
            self._cam_yaw = (self._cam_yaw + diff_y * min(1.0, dt * 1.4)) % 360.0

        if self._phase == "INTRO":
            self._intro_t += dt
            if self._intro_t >= 1.85 and self._is_host_or_offline():
                self._phase = "COUNTDOWN"
                self._countdown_rem = 3.0
                if self._mp_active:
                    net_manager.broadcast_or_send({"type": "dt_phase", "phase": "COUNTDOWN"})

        elif self._phase == "COUNTDOWN":
            if self._start_seq is not None:
                self._countdown_rem, _tick, done = self._start_seq.tick_countdown(dt, self._countdown_rem)
                if done and self._is_host_or_offline():
                    self._phase = "PLAY"
                    self._start_seq.hide_countdown()
                    self._start_seq.play_start()
                    if self._mp_active:
                        net_manager.broadcast_or_send({"type": "dt_phase", "phase": "PLAY"})

        elif self._phase == "PLAY":
            if self._is_host_or_offline():
                self._tag_global_cd = max(0.0, self._tag_global_cd - dt)
                self._match_time = max(0.0, self._match_time - dt)

                for p in self._players:
                    if p.slot == self._local_slot:
                        pmx, pmz, pj, pd = wx, wz, jump, dive
                    elif str(p.role).lower() in ("cpu", "computer"):
                        pmx, pmz, pj, pd = self._compute_cpu_input(p, dt)
                    else:
                        pmx, pmz, pj, pd = p.net_move_x, p.net_move_z, p.net_jump_req, p.net_dive
                        p.net_jump_req = False
                    self._step_player_physics(p, pmx, pmz, pj, pd, dt)
                    if not p.is_deh:
                        p.safe_time += dt

                self._check_tags()

                if self._mp_active:
                    self._net_accum += dt
                    if self._net_accum >= (1.0 / NET_SEND_HZ):
                        self._net_accum = 0.0
                        net_manager.broadcast_or_send({
                            "type": "dt_state",
                            "t": round(self._match_time, 2),
                            "deh": int(self._deh_slot),
                            "p": [
                                {
                                    "s": p.slot,
                                    "x": round(p.pos.x, 2),
                                    "y": round(p.pos.y, 2),
                                    "z": round(p.pos.z, 2),
                                    "yaw": round(p.yaw, 1),
                                    "st": round(p.safe_time, 2),
                                    "dv": bool(p.diving),
                                    "iw": bool(p.in_water),
                                    "de": round(p.dive_energy, 2),
                                    "gr": bool(p.grounded),
                                    "mv": (p.anim_state == "walk"),
                                }
                                for p in self._players
                            ],
                        })

                if self._match_time <= 0.0:
                    self._trigger_finish()
            else:
                self._net_accum += dt
                if self._net_accum >= (1.0 / NET_SEND_HZ) or jump:
                    self._net_accum = 0.0
                    net_manager.broadcast_or_send({
                        "type": "dt_input",
                        "slot": int(self._local_slot),
                        "mx": round(wx, 3),
                        "mz": round(wz, 3),
                        "jump": bool(jump),
                        "dive": bool(dive),
                    })

        self._update_spring_arm_camera(dt)
        self._update_hud()

    def on_exit(self) -> None:
        if self._start_seq is not None:
            self._start_seq.dispose()
            self._start_seq = None
        if self._results is not None:
            self._results.clear()
            self._results = None
        super().on_exit()
