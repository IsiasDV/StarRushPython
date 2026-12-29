"""Reusable intro/countdown/exit team minigame template, Desert Ruins 1v3 Relic Run, and 2v2 placeholder."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

from panda3d.core import GeomNode, GeomVertexReader, TransparencyAttrib
from ursina import Audio, Entity, Text, Vec3, camera, color, lerp, scene, window
from ursina.shaders import unlit_shader

from coords import color_rgb
from data.assets import (
    FONT_PARTY_CONFETTI,
    MODEL_CHARACTERS,
    MODEL_DESERT_RUINS,
    MODEL_HEART_CONTAIN,
    MODEL_SWIFT_ASCEND_SPIKE,
    MUSIC_DESERT_DASH,
    SFX_GAME_END,
    SFX_TOAD_HIT_POOL,
    SFX_TOAD_JUMP_POOL,
    SFX_TOAD_LOSE_POOL,
    SFX_TOAD_WIN_POOL,
    TEX_RESULTS_BLUE_GRADIENT,
    get_char_sfx_pool,
)
from external_events.character_instruction import resolve_player_model_key
from model_utils import (
    AnimatedToad,
    TOAD_FACE_YAW_OFFSET,
    aim_camera_level,
    create_blob_shadow,
    fit_glb_to_size,
    lerp_angle,
    separate_circle_actors,
    setup_scene_lighting,
)
from network import net_manager
from results_screen import ResultEntry, ResultsScreenPreset
from scenes.base import BaseScene
from start_sequence import StartSequencePreset
from settings import settings
from state import state


class TeamIntroExitTemplateScene(BaseScene):
    """Reusable synced intro -> 3-2-1-Start -> gameplay -> Finish -> ResultsScreenPreset template."""

    name = "UnnamedTeamMinigame"
    team_mode: str = "2v2"
    title_text: str = "Unnamed Minigame"
    intro_seconds: float = 2.0
    instant_finish_delay: float = 0.25

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self.lights: list[Any] = []
        self.phase: str = "INTRO"
        self.phase_t: float = 0.0
        self._countdown_rem: float = 3.0
        self._models: list[AnimatedToad] = []
        self._slots: list[dict[str, Any]] = []
        self._title_txt: Text | None = None
        self._status_txt: Text | None = None
        self._start_seq: StartSequencePreset | None = None
        self._results: ResultsScreenPreset | None = None
        self._winner_team_slots: list[int] = [1, 2]
        self._cam_pos = Vec3(0.0, 2.2, -7.8)
        self._cam_look = Vec3(0.0, 0.85, 0.0)

    def _play_sfx(self, pool: list[str], volume: float = 0.85) -> None:
        if not pool:
            return
        try:
            Audio(random.choice(pool), autoplay=True, loop=False, volume=volume)
        except Exception:
            pass

    def _build_slot_list(self) -> list[dict[str, Any]]:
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
            if role not in ("Human", "Remote", "Net"):
                role = "Computer"
            resolved.append({"slot": i + 1, "char_key": ck, "role": role})
        return resolved

    def _default_winner_slots(self) -> list[int]:
        return [1, 2] if self.team_mode == "2v2" else [1]

    def on_enter(self) -> None:
        window.color = color.rgba(*color_rgb(10, 22, 54))
        self.lights = setup_scene_lighting("default")
        aim_camera_level(self._cam_pos, self._cam_look)

        self._slots = self._build_slot_list()
        self._winner_team_slots = self._default_winner_slots()

        self.track(Entity(
            model="cube",
            position=(0.0, -0.25, 0.0),
            scale=(10.5, 0.5, 5.2),
            color=color.rgba(*color_rgb(34, 48, 86)),
            shader=unlit_shader,
        ))
        self.track(Entity(
            model="cube",
            position=(0.0, 0.02, 0.0),
            scale=(0.08, 0.04, 4.8),
            color=color.rgba(*color_rgb(255, 224, 92)),
            shader=unlit_shader,
        ))

        xs = [-3.0, -1.0, 1.0, 3.0]
        for i, sd in enumerate(self._slots):
            m_path = MODEL_CHARACTERS.get(sd["char_key"], MODEL_CHARACTERS["BaseToad"])
            toad = AnimatedToad(m_path, position=(xs[i], 0.0, 0.0), target_height=1.18)
            toad.rotation_y = 0.0
            toad.play_anim("IdleRest", loop=True, speed=1.0)
            self._models.append(toad)

        self._title_txt = self.track(Text(
            text=self.title_text,
            origin=(0, 0),
            position=(0.0, 0.36, -0.40),
            scale=1.55,
            color=color.rgba(*color_rgb(255, 228, 102)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._status_txt = self.track(Text(
            text="2 vs 2  •  Get Ready!",
            origin=(0, 0),
            position=(0.0, 0.25, -0.40),
            scale=0.92,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))

        self._start_seq = StartSequencePreset(self.tweens)
        self._results = ResultsScreenPreset(self.tweens)
        aim_camera_level(self._cam_pos, self._cam_look)

        self.phase = "INTRO"
        self.phase_t = 0.0
        self._countdown_rem = 3.0

    def _begin_countdown(self) -> None:
        self.phase = "COUNTDOWN"
        self.phase_t = 0.0
        self._countdown_rem = 3.0
        if self._start_seq is not None:
            self._start_seq.show_countdown(3, 0.0)
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({"type": "placeholder_mg_phase", "phase": "COUNTDOWN"})

    def _begin_play(self) -> None:
        self.phase = "PLAY"
        self.phase_t = 0.0
        if self._start_seq is not None:
            self._start_seq.hide_countdown()
            self._start_seq.play_start()
        if self._status_txt is not None:
            self._status_txt.text = "GO!"
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "placeholder_mg_phase",
                "phase": "PLAY",
                "winner_slots": list(self._winner_team_slots),
            })

    def _begin_results(self) -> None:
        self.phase = "RESULTS"
        self.phase_t = 0.0
        if self._title_txt is not None:
            self._title_txt.enabled = False
        if self._status_txt is not None:
            self._status_txt.enabled = False
        if self._start_seq is not None:
            self._start_seq.clear()
        self._play_sfx([SFX_GAME_END], 0.85)
        win_set = set(self._winner_team_slots)
        entries = [
            ResultEntry(
                slot=int(sd["slot"]),
                role=str(sd["role"]),
                char_key=str(sd["char_key"]),
                place=1 if int(sd["slot"]) in win_set else 2,
                is_team_winner=int(sd["slot"]) in win_set,
            )
            for sd in self._slots
        ]
        entries.sort(key=lambda e: (e.place, e.slot))
        if self._results is not None:
            self._results.show(
                entries,
                cam_pos=self._cam_pos,
                is_team_mode=True,
                on_play_sfx=self._play_sfx,
                backdrop_texture=TEX_RESULTS_BLUE_GRADIENT,
            )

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
            if mt == "exit_lobby" and net_manager.mode == "client":
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")
                return
            if mt == "mp_replay" and net_manager.mode == "client":
                self.manager.change_scene(self.name)
                return
            if mt == "placeholder_mg_phase" and net_manager.mode == "client":
                if "winner_slots" in msg:
                    self._winner_team_slots = [int(x) for x in msg["winner_slots"]]
                ph = str(msg.get("phase", ""))
                if ph == "COUNTDOWN" and self.phase == "INTRO":
                    self._begin_countdown()
                elif ph == "PLAY" and self.phase in ("INTRO", "COUNTDOWN"):
                    self._begin_play()
                elif ph == "RESULTS" and self.phase != "RESULTS":
                    self._begin_results()

    def update(self, dt: float) -> None:
        super().update(dt)
        dt = min(float(dt), 0.05)
        inp = self.manager.input
        self._poll_net()
        if self.manager.current is not self:
            return
        for m in self._models:
            m.update_anim_loop(dt)
        self.phase_t += dt
        if self.phase == "INTRO":
            if net_manager.mode != "client" and self.phase_t >= self.intro_seconds:
                self._begin_countdown()
        elif self.phase == "COUNTDOWN":
            if self._start_seq is not None:
                self._countdown_rem, _ticked, done = self._start_seq.tick_countdown(dt, self._countdown_rem)
                if done and net_manager.mode != "client":
                    self._begin_play()
        elif self.phase == "PLAY":
            if net_manager.mode != "client" and self.phase_t >= self.instant_finish_delay:
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({
                        "type": "placeholder_mg_phase",
                        "phase": "RESULTS",
                        "winner_slots": list(self._winner_team_slots),
                    })
                self._begin_results()
        elif self.phase == "RESULTS" and self._results is not None:
            action = self._results.update(dt, inp)
            if action == "REPLAY":
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "mp_replay"})
                self.manager.change_scene(self.name)
            elif action == "RETURN_MG":
                ResultsScreenPreset.exit_to_minigame_select(self.manager)
            elif action in ("EXIT", "NEXT"):
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "phase", "phase": "EXIT"})
                ResultsScreenPreset.exit_to_mode_select(self.manager)
            elif action == "EXIT_LOBBY":
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "exit_lobby"})
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")

    def on_exit(self) -> None:
        if self._start_seq is not None:
            self._start_seq.dispose()
            self._start_seq = None
        if self._results is not None:
            self._results.clear()
            self._results = None
        for m in self._models:
            try:
                m.destroy()
            except Exception:
                pass
        self._models.clear()
        try:
            from lighting import clear_scene_lighting
            clear_scene_lighting(self.lights)
        except Exception:
            pass
        self.lights = []
        super().on_exit()


def _slice_tri_at_y(a: tuple[float, float, float], b: tuple[float, float, float], c: tuple[float, float, float], y: float):
    """Intersect triangle (a, b, c) with horizontal plane Y=y; return 2D segment ((x0, z0), (x1, z1)) or None."""
    pts: list[tuple[float, float]] = []
    edges = ((a, b), (b, c), (c, a))
    for p0, p1 in edges:
        d0 = p0[1] - y
        d1 = p1[1] - y
        if (d0 <= 0.0 <= d1) or (d1 <= 0.0 <= d0):
            denom = p1[1] - p0[1]
            if abs(denom) < 1e-6:
                continue
            t = (y - p0[1]) / denom
            if 0.0 <= t <= 1.0:
                pts.append((p0[0] + t * (p1[0] - p0[0]), p0[2] + t * (p1[2] - p0[2])))
    if len(pts) < 2:
        return None
    return pts[0], pts[1]


def _closest_pt_on_seg_2d(px: float, pz: float, ax: float, az: float, bx: float, bz: float) -> tuple[float, float]:
    dx, dz = bx - ax, bz - az
    len2 = dx * dx + dz * dz
    if len2 < 1e-8:
        return ax, az
    t = max(0.0, min(1.0, ((px - ax) * dx + (pz - az) * dz) / len2))
    return ax + t * dx, az + t * dz


class _DesertMeshCollider:
    """Fast spatial-grid triangle mesh collider built directly from the loaded GLB world transform."""

    CELL = 2.0

    def __init__(self, root_entity: Entity, max_floor_y: float = 4.0) -> None:
        self._max_floor_y = float(max_floor_y)
        self._floors: dict[tuple[int, int], list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]]] = {}
        self._walls: dict[tuple[int, int], list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float], float, float]]] = {}
        self._pyramid_boxes: list[tuple[float, float, float, float]] = []
        self.mesh_bounds: dict[str, tuple[float, float, float, float, float, float]] = {}
        self.occluders: list[dict[str, Any]] = []
        self._build(root_entity)

    def _cell_range(self, x0: float, x1: float, z0: float, z1: float):
        cs = self.CELL
        cx0, cx1 = int(math.floor(x0 / cs)), int(math.floor(x1 / cs))
        cz0, cz1 = int(math.floor(z0 / cs)), int(math.floor(z1 / cs))
        for cx in range(cx0, cx1 + 1):
            for cz in range(cz0, cz1 + 1):
                yield (cx, cz)

    def _add_tri(
        self,
        a: tuple[float, float, float],
        b: tuple[float, float, float],
        c: tuple[float, float, float],
        wall_only: bool = False,
    ) -> None:
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        ln = math.sqrt(nx * nx + ny * ny + nz * nz)
        if ln < 1e-6:
            return
        x0, x1 = min(a[0], b[0], c[0]), max(a[0], b[0], c[0])
        z0, z1 = min(a[2], b[2], c[2]), max(a[2], b[2], c[2])
        y0, y1 = min(a[1], b[1], c[1]), max(a[1], b[1], c[1])
        # Scale-independent walkable floor rule: exclude rim (Plane.003) & pyramids (Cone.*), keep all sand/ledges
        if not wall_only and abs(ny / ln) >= 0.42 and y1 <= self._max_floor_y:
            tri = (a, b, c)
            for key in self._cell_range(x0, x1, z0, z1):
                self._floors.setdefault(key, []).append(tri)
        else:
            wtri = (a, b, c, y0, y1)
            for key in self._cell_range(x0, x1, z0, z1):
                self._walls.setdefault(key, []).append(wtri)

    def _build(self, root_entity: Entity) -> None:
        try:
            root_entity.update_idletasks() if hasattr(root_entity, "update_idletasks") else None
        except Exception:
            pass
        try:
            nps = list(root_entity.findAllMatches("**/+GeomNode"))
        except Exception:
            return
        for np in nps:
            gnode = np.node()
            if not isinstance(gnode, GeomNode):
                continue
            np_name = (np.getName() or "").lower()
            parent_name = ""
            try:
                p = np.getParent()
                if not p.isEmpty():
                    parent_name = (p.getName() or "").lower()
            except Exception:
                pass
            full_name = f"{np_name} {parent_name}"
            is_rim = ("plane.003" in full_name) or ("cone" in full_name)
            is_pyramid = ("cone" in full_name)
            try:
                mat = np.getTransform(scene).getMat()
            except Exception:
                continue
            for gi in range(gnode.getNumGeoms()):
                geom = gnode.getGeom(gi)
                if geom is None:
                    continue
                vdata = geom.getVertexData()
                if vdata is None or not vdata.hasColumn("vertex"):
                    continue
                reader = GeomVertexReader(vdata, "vertex")
                verts: list[tuple[float, float, float]] = []
                while not reader.isAtEnd():
                    v = reader.getData3f()
                    wp = mat.xformPoint(v)
                    verts.append((float(wp.x), float(wp.y), float(wp.z)))
                if verts:
                    bx0, bx1 = min(v[0] for v in verts), max(v[0] for v in verts)
                    by0, by1 = min(v[1] for v in verts), max(v[1] for v in verts)
                    bz0, bz1 = min(v[2] for v in verts), max(v[2] for v in verts)
                    key_nm = parent_name or np_name
                    if key_nm in self.mesh_bounds:
                        ox0, ox1, oy0, oy1, oz0, oz1 = self.mesh_bounds[key_nm]
                        self.mesh_bounds[key_nm] = (
                            min(ox0, bx0), max(ox1, bx1),
                            min(oy0, by0), max(oy1, by1),
                            min(oz0, bz0), max(oz1, bz1),
                        )
                    else:
                        self.mesh_bounds[key_nm] = (bx0, bx1, by0, by1, bz0, bz1)
                    if is_pyramid and (bx1 - bx0) > 0.2 and (bz1 - bz0) > 0.2:
                        self._pyramid_boxes.append((bx0, bx1, bz0, bz1))
                    # Track tall meshes (rim, pyramids, rocks, mounds) for smooth camera occlusion fading
                    low_kn = key_nm.lower()
                    is_flat_sand = (low_kn.strip() == "plane" or low_kn.endswith(".plane"))
                    if not is_flat_sand and (by1 - by0) > 0.4:
                        self.occluders.append({
                            "np": np,
                            "bounds": (bx0, bx1, by0, by1, bz0, bz1),
                            "alpha": 1.0,
                            "faded": False,
                        })
                for pi in range(geom.getNumPrimitives()):
                    prim = geom.getPrimitive(pi).decompose()
                    nv = prim.getNumVertices()
                    for k in range(0, nv - 2, 3):
                        i0 = prim.getVertex(k)
                        i1 = prim.getVertex(k + 1)
                        i2 = prim.getVertex(k + 2)
                        if i0 < len(verts) and i1 < len(verts) and i2 < len(verts):
                            self._add_tri(verts[i0], verts[i1], verts[i2], wall_only=is_rim)

    def ground_height(self, x: float, z: float, cur_y: float, step_up: float = 0.85, fallback: float = 0.0) -> float:
        cs = self.CELL
        cx0, cz0 = int(math.floor(x / cs)), int(math.floor(z / cs))
        max_allowed = cur_y + step_up
        best_y: float | None = None
        # Check exact cell first, then immediate neighbors to eliminate any triangle-seam drop-through
        for pass_offsets in (((0, 0),), ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1), (-1, 1), (1, -1))):
            for dx, dz in pass_offsets:
                tris = self._floors.get((cx0 + dx, cz0 + dz))
                if not tris:
                    continue
                for a, b, c in tris:
                    ax, ay, az = a
                    bx, by, bz = b
                    cx, cy, cz = c
                    v0x, v0z = cx - ax, cz - az
                    v1x, v1z = bx - ax, bz - az
                    v2x, v2z = x - ax, z - az
                    dot00 = v0x * v0x + v0z * v0z
                    dot01 = v0x * v1x + v0z * v1z
                    dot02 = v0x * v2x + v0z * v2z
                    dot11 = v1x * v1x + v1z * v1z
                    dot12 = v1x * v2x + v1z * v2z
                    denom = dot00 * dot11 - dot01 * dot01
                    if abs(denom) < 1e-8:
                        continue
                    inv = 1.0 / denom
                    u = (dot11 * dot02 - dot01 * dot12) * inv
                    v = (dot00 * dot12 - dot01 * dot02) * inv
                    if u >= -0.03 and v >= -0.03 and (u + v) <= 1.03:
                        hy = ay + u * (cy - ay) + v * (by - ay)
                        if hy <= max_allowed and (best_y is None or hy > best_y):
                            best_y = hy
            if best_y is not None:
                return best_y
        return fallback

    def resolve_walls(
        self,
        x: float,
        y: float,
        z: float,
        radius: float = 0.44,
        step_up: float = 0.52,
        char_h: float = 1.15,
    ) -> tuple[float, float]:
        cs = self.CELL
        slice_y = y + step_up + 0.14
        top_y = y + char_h
        for _ in range(2):
            cx0 = int(math.floor(x / cs))
            cz0 = int(math.floor(z / cs))
            seen: set[int] = set()
            for dx in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    tris = self._walls.get((cx0 + dx, cz0 + dz))
                    if not tris:
                        continue
                    for wtri in tris:
                        tid = id(wtri)
                        if tid in seen:
                            continue
                        seen.add(tid)
                        a, b, c, y0, y1 = wtri
                        if y1 < y + step_up or y0 > top_y:
                            continue
                        seg = _slice_tri_at_y(a, b, c, slice_y)
                        if seg is None:
                            continue
                        (sx0, sz0), (sx1, sz1) = seg
                        px, pz = _closest_pt_on_seg_2d(x, z, sx0, sz0, sx1, sz1)
                        ddx, ddz = x - px, z - pz
                        dist2 = ddx * ddx + ddz * ddz
                        if dist2 < radius * radius:
                            dist = math.sqrt(dist2)
                            if dist > 1e-5:
                                push = radius - dist
                                x += (ddx / dist) * push
                                z += (ddz / dist) * push
        return x, z


@dataclass
class _DesertRacer:
    slot: int
    char_key: str
    role: str
    is_runner: bool
    toad: AnimatedToad
    shadow: Entity | None = None
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    vz: float = 0.0
    grounded: bool = True
    attack_cd: float = 0.0
    attack_timer: float = 0.0
    attack_windup: float = 0.0
    attack_anim_timer: float = 0.0
    attack_did_hit: bool = False
    stun_t: float = 0.0
    spike_cd: float = 0.0
    ai_wp_idx: int = 0
    dash_used: bool = False
    dash_timer: float = 0.0
    dash_dx: float = 0.0
    dash_dz: float = 1.0


class Unnamed1v3Scene(BaseScene):
    """Desert Ruins 1v3 Relic Run: match image_cd6b5d.jpg (Point A bottom-right -> winding path -> Point B left ledge)."""

    name = "Unnamed1v3"
    is_2v2: bool = False
    FINISH_PAUSE_SECONDS = 2.4
    MAP_SCALE = 0.10186  # +18% larger for balanced spike lanes & maneuvering
    MAP_OFFSET_Z = -5.68
    # Inner sand-pit bounds (safely inside Plane.003's rim hole)
    MIN_X = -4.6
    MAX_X = 7.4
    MIN_Z = -10.6
    MAX_Z = 10.4
    # Point A (bottom-right sand pit corner) & Point B (left-middle Plane.002 ledge clear of Cone.003)
    POINT_A = Vec3(6.0, 0.0, -9.2)
    POINT_B = Vec3(4.9, 1.15, 7.6)
    # Winding path waypoints matching image_cd6b5d.jpg, verified clear of all 4 pyramids & rim
    RUNNER_WAYPOINTS = [
        (4.0, -6.2),
        (-0.6, -4.4),
        (-0.6, 1.2),
        (2.8, 4.4),
        (4.9, 7.6),
    ]
    INTRO_SECONDS = 2.6
    RUNNER_SPEED = 4.68  # -35% from 7.2
    CHASER_SPEED = 3.56  # -25% from 4.75
    GRAVITY = 22.0
    JUMP_VEL = 9.0

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self.lights: list[Any] = []
        self.phase: str = "INTRO"  # INTRO -> COUNTDOWN -> PLAY -> RESULTS
        self.phase_t: float = 0.0
        self._countdown_rem: float = 3.0
        self._racers: list[_DesertRacer] = []
        self._relic_ent: Entity | None = None
        self._relic_ents: dict[int, Entity] = {}
        self._runners_reached: set[int] = set()
        self._collider: _DesertMeshCollider | None = None
        self._spikes: list[tuple[float, float, float]] = []
        self._spike_ents: list[Entity] = []
        self._runner_hits: int = 0
        self._invuln_t: float = 0.0
        self._winner_slots: list[int] = [1]
        self._net_acc: float = 0.0
        self._net_tick: int = 0
        self._punch_ring: Entity | None = None
        self._punch_ring_t: float = 0.0
        self._hud_title: Text | None = None
        self._hud_hp: Text | None = None
        self._start_seq: StartSequencePreset | None = None
        self._results: ResultsScreenPreset | None = None
        self.music: Audio | None = None
        # Camera sits on the +X side looking toward -X so the map matches image_cd6b5d.jpg exactly:
        # Left = +Z (Point B / Cone.003), Right = -Z (Point A), Up/Far = -X, Down/Near = +X
        self._cam_pos = Vec3(6.0, 5.2, -13.0)
        self._cam_look = Vec3(6.0, 0.8, -9.4)

    def _play_sfx(self, pool: list[str], volume: float = 0.85) -> None:
        if not pool:
            return
        try:
            Audio(random.choice(pool), autoplay=True, loop=False, volume=volume)
        except Exception:
            pass

    def _sample_ground(self, x: float, z: float, cur_y: float = 8.0, step_up: float = 10.0) -> float:
        if self._collider is None:
            return 0.0
        return self._collider.ground_height(x, z, cur_y=cur_y, step_up=step_up, fallback=0.0)

    def _player_cam_pose(self, local_r: _DesertRacer, runner: _DesertRacer) -> tuple[Vec3, Vec3]:
        """Steady third-person camera behind local_r facing Point B / Runner (no spring-arm zoom)."""
        if local_r.is_runner:
            gx, gz = self.POINT_B.x - local_r.x, self.POINT_B.z - local_r.z
            arm_dist, arm_h, look_ahead = 6.0, 4.1, 1.9
        else:
            gx, gz = runner.x - local_r.x, runner.z - local_r.z
            arm_dist, arm_h, look_ahead = 6.2, 4.3, 1.7
        gl = math.hypot(gx, gz)
        fx, fz = (gx / gl, gz / gl) if gl > 0.2 else (0.0, 1.0)
        pos = Vec3(local_r.x - fx * arm_dist, local_r.y + arm_h, local_r.z - fz * arm_dist)
        look = Vec3(local_r.x + fx * look_ahead, local_r.y + 0.85, local_r.z + fz * look_ahead)
        return pos, look

    def _update_occlusion_fade(self, local_r: _DesertRacer, dt: float) -> None:
        """Fade any map mesh sitting between the camera and the local player so they stay visible."""
        if self._collider is None or not self._collider.occluders:
            return
        cx, cy, cz = float(camera.position.x), float(camera.position.y), float(camera.position.z)
        px, py, pz = local_r.x, local_r.y + 0.85, local_r.z
        dx, dy, dz = px - cx, py - cy, pz - cz
        steps = 8
        for occ in self._collider.occluders:
            bx0, bx1, by0, by1, bz0, bz1 = occ["bounds"]
            blocking = False
            for i in range(1, steps):
                t = i / float(steps)
                sx, sy, sz = cx + dx * t, cy + dy * t, cz + dz * t
                if bx0 <= sx <= bx1 and by0 <= sy <= by1 and bz0 <= sz <= bz1:
                    blocking = True
                    break
            target_a = 0.28 if blocking else 1.0
            cur_a = occ["alpha"]
            new_a = lerp(cur_a, target_a, min(1.0, dt * 9.0))
            if abs(new_a - cur_a) < 0.005 and (new_a >= 0.99 or new_a <= 0.29):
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

    def _clamp_arena(self, x: float, z: float) -> tuple[float, float]:
        return (
            max(self.MIN_X, min(self.MAX_X, x)),
            max(self.MIN_Z, min(self.MAX_Z, z)),
        )

    def _build_slot_list(self) -> list[dict[str, Any]]:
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
            if role not in ("Human", "Remote", "Net"):
                role = "Computer"
            resolved.append({"slot": i + 1, "char_key": ck, "role": role})
        return resolved

    def _clear_spike_ents(self) -> None:
        for se in self._spike_ents:
            try:
                se.disable()
                se.destroy() if hasattr(se, "destroy") else None
            except Exception:
                pass
        self._spike_ents.clear()

    def _spawn_spike_entities(self, coords: list[tuple[float, float, float]]) -> None:
        self._clear_spike_ents()
        self._spikes = list(coords)
        for sx, sy, sz in self._spikes:
            ent = self.track(Entity(
                model=MODEL_SWIFT_ASCEND_SPIKE,
                position=(sx, sy + 0.04, sz),
                double_sided=True,
            ))
            fit_glb_to_size(ent, (1.15, 0.72, 1.05))
            self._spike_ents.append(ent)

    def _build_spikes(self, spawns: list[tuple[float, float]]) -> None:
        """Place 5 balanced metallic spike hazards along the arena (not too crowded, not too sparse)."""
        frac_candidates = [
            (0.62, 0.24),
            (0.32, 0.34),
            (0.56, 0.50),
            (0.30, 0.66),
            (0.64, 0.78),
        ]
        chosen: list[tuple[float, float, float]] = []
        avoid_pts = list(spawns) + [(self.POINT_A.x, self.POINT_A.z), (self.POINT_B.x, self.POINT_B.z)]
        for fx, fz in frac_candidates:
            wx = self.MIN_X + (self.MAX_X - self.MIN_X) * fx
            wz = self.POINT_A.z + (self.POINT_B.z - self.POINT_A.z) * fz
            # Slight small jitter for replay variety while staying balanced
            wx += random.uniform(-0.85, 0.85)
            wz += random.uniform(-0.85, 0.85)
            if self._collider is not None:
                wx, wz = self._collider.resolve_walls(wx, 0.0, wz, radius=0.85)
            wx, wz = self._clamp_arena(wx, wz)
            if any(math.hypot(wx - ax, wz - az) < 2.3 for ax, az in avoid_pts):
                continue
            if any(math.hypot(wx - cx, wz - cz) < 4.0 for cx, _, cz in chosen):
                continue
            wy = self._sample_ground(wx, wz, cur_y=1.5, step_up=1.0)
            chosen.append((round(wx, 3), round(wy, 3), round(wz, 3)))
        self._spawn_spike_entities(chosen)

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
        self._punch_ring.position = Vec3(x + fx * 0.72, y + 0.55, z + fz * 0.72)
        self._punch_ring.scale = 0.28
        self._punch_ring_t = 0.26

    def _trigger_punch_anim(self, r: _DesertRacer) -> None:
        """Play the exact Boss Stomp 'Punch' animation + synced white punch ring FX."""
        r.attack_anim_timer = 0.38
        anim = "Punch" if r.toad.has_anim("Punch") else ("Walking" if r.toad.has_anim("Walking") else "IdleRest")
        r.toad.play_anim(anim, loop=False, speed=1.25, force_restart=True)
        self._show_punch_fx(r.x, r.y, r.z, r.toad.rotation_y)

    def _refresh_hud(self) -> None:
        if self._hud_hp is None:
            return
        if self.is_2v2:
            at_goal = len(self._runners_reached)
            self._hud_hp.text = f"RUNNERS AT GOAL: {at_goal}/2   |   1-HIT KO   |   Point A -> Point B"
        else:
            hp_left = max(0, 2 - self._runner_hits)
            self._hud_hp.text = f"RUNNER HP: {hp_left}/2   |   Point A -> Point B"

    def on_enter(self) -> None:
        window.color = color.rgba(*color_rgb(228, 178, 118))
        self.lights = setup_scene_lighting("sunny_day")
        aim_camera_level(self._cam_pos, self._cam_look)

        # Load Desert Ruins GLB uniformly scaled larger at origin, then read EXACT live Ursina bounds
        desert_map = self.track(Entity(
            model=MODEL_DESERT_RUINS,
            position=(0.0, 0.0, 0.0),
            scale=Vec3(self.MAP_SCALE, self.MAP_SCALE, self.MAP_SCALE),
        ))
        self._collider = _DesertMeshCollider(desert_map, max_floor_y=46.0 * self.MAP_SCALE)

        # Auto-detect the real sand pit direction in Panda3D/Ursina (handles any glTF Z-sign automatically!)
        mb = self._collider.mesh_bounds
        def _find_bounds(sub: str):
            for k, v in mb.items():
                if sub in k:
                    return v
            return None

        c3 = _find_bounds("cone.003")
        p2 = _find_bounds("plane.002")
        sand = None
        for k, v in mb.items():
            if k.strip() == "plane" or k.endswith(".plane") or ("plane" in k and "plane.00" not in k):
                sand = v
                break
        if sand is None:
            sand = (-8.5, 8.5, -0.2, 0.7, -14.0, 14.0)

        # Center camera/bounds around the actual live sand pit rectangle
        sx0, sx1, _, _, sz0, sz1 = sand
        # Determine which Z end holds Cone.003 / Plane.002 (Point B end) vs Point A end
        b_z_sign = -1.0
        if c3 is not None:
            c3_cz = 0.5 * (c3[4] + c3[5])
            s_cz = 0.5 * (sz0 + sz1)
            b_z_sign = -1.0 if c3_cz < s_cz else 1.0

        # Clamp inner playable bounds tightly inside the real sand pit (away from rim walls)
        self.MIN_X = sx0 + 7.0
        self.MAX_X = sx1 - 3.55
        if b_z_sign < 0:
            # Point B at low Z (near Cone.003/Plane.002), Point A at high Z
            pa_z = sz1 - 10.5
            pb_z = (c3[5] + 2.35) if c3 is not None else (sz0 + 11.3)
            self.MIN_Z = sz0 + 7.3
            self.MAX_Z = sz1 - 6.5
        else:
            # Point B at high Z (near Cone.003/Plane.002), Point A at low Z
            pa_z = sz0 + 10.5
            pb_z = (c3[4] - 2.35) if c3 is not None else (sz1 - 11.3)
            self.MIN_Z = sz0 + 6.5
            self.MAX_Z = sz1 - 7.3

        # Place Point A at bottom-right open sand corner, Point B in front of Cone.003 (clear of all pyramids)
        pa_x = max(self.MIN_X + 1.4, min(self.MAX_X - 1.4, sx1 - 5.4))
        pb_x = max(self.MIN_X + 1.4, min(self.MAX_X - 1.4, (c3[1] + 2.75) if c3 is not None else (sx1 - 6.6)))
        pa_x, pa_z = self._collider.resolve_walls(pa_x, 0.0, pa_z, radius=0.85)
        pb_x, pb_z = self._collider.resolve_walls(pb_x, 0.0, pb_z, radius=0.85)
        pa_x, pa_z = self._clamp_arena(pa_x, pa_z)
        pb_x, pb_z = self._clamp_arena(pb_x, pb_z)

        pa_y = self._sample_ground(pa_x, pa_z, cur_y=1.2, step_up=1.0)
        pb_y = self._sample_ground(pb_x, pb_z, cur_y=1.5, step_up=1.0)
        self.POINT_A = Vec3(pa_x, pa_y, pa_z)
        self.POINT_B = Vec3(pb_x, pb_y, pb_z)

        # Build clear winding waypoints from Point A -> Point B inside the live sand pit
        def _safe_wp(frac_x: float, frac_z: float) -> tuple[float, float]:
            wx = self.MIN_X + (self.MAX_X - self.MIN_X) * frac_x
            wz = pa_z + (pb_z - pa_z) * frac_z
            wx, wz = self._collider.resolve_walls(wx, 0.0, wz, radius=0.75)
            return self._clamp_arena(wx, wz)

        self.RUNNER_WAYPOINTS = [
            _safe_wp(0.72, 0.18),
            _safe_wp(0.28, 0.36),
            _safe_wp(0.28, 0.62),
            _safe_wp(0.58, 0.82),
            (pb_x, pb_z),
        ]

        # Point A (start pad - bottom-right) & Point B (goal pad + beacon arch - left ledge)
        self.track(Entity(
            model="cube",
            position=(self.POINT_A.x, pa_y + 0.04, self.POINT_A.z),
            scale=(2.4, 0.08, 2.4),
            color=color.rgba(*color_rgb(255, 212, 72)),
            shader=unlit_shader,
        ))
        self.track(Entity(
            model="cube",
            position=(self.POINT_B.x, pb_y + 0.04, self.POINT_B.z),
            scale=(2.8, 0.09, 2.8),
            color=color.rgba(*color_rgb(76, 224, 118)),
            shader=unlit_shader,
        ))
        for pz_off in (-1.05, 1.05):
            self.track(Entity(
                model="cube",
                position=(self.POINT_B.x, pb_y + 1.45, self.POINT_B.z + pz_off),
                scale=(0.22, 2.9, 0.22),
                color=color.rgba(*color_rgb(255, 236, 110)),
                shader=unlit_shader,
            ))
        self.track(Entity(
            model="cube",
            position=(self.POINT_B.x, pb_y + 2.85, self.POINT_B.z),
            scale=(0.24, 0.24, 2.35),
            color=color.rgba(*color_rgb(76, 224, 118)),
            shader=unlit_shader,
        ))

        slots = self._build_slot_list()
        if self.is_2v2:
            raw_team_a = list(getattr(state, "mg_2v2_team_a", [1, 2]) or [1, 2])
            team_a_list: list[int] = []
            for s_id in raw_team_a:
                try:
                    si = int(s_id)
                except Exception:
                    continue
                if 1 <= si <= 4 and si not in team_a_list:
                    team_a_list.append(si)
            for s_id in (1, 2, 3, 4):
                if len(team_a_list) >= 2:
                    break
                if s_id not in team_a_list:
                    team_a_list.append(s_id)
            runner_slot_set = set(team_a_list[:2])
            runner_spawns = [
                (self.POINT_A.x - 0.75, self.POINT_A.z),
                (self.POINT_A.x + 0.75, self.POINT_A.z),
            ]
            chaser_spawns = [
                self.RUNNER_WAYPOINTS[1],
                self.RUNNER_WAYPOINTS[3],
            ]
        else:
            try:
                solo_slot = int(getattr(state, "mg_1v3_solo_slot", 1))
            except Exception:
                solo_slot = 1
            solo_slot = max(1, min(4, solo_slot))
            runner_slot_set = {solo_slot}
            runner_spawns = [(self.POINT_A.x, self.POINT_A.z)]
            chaser_spawns = [
                self.RUNNER_WAYPOINTS[1],
                self.RUNNER_WAYPOINTS[2],
                self.RUNNER_WAYPOINTS[3],
            ]
        r_idx = 0
        c_idx = 0
        spawns: list[tuple[float, float]] = []
        for i, sd in enumerate(slots):
            is_run = int(sd["slot"]) in runner_slot_set
            if is_run:
                sx, sz = runner_spawns[min(r_idx, len(runner_spawns) - 1)]
                r_idx += 1
            else:
                sx, sz = chaser_spawns[min(c_idx, len(chaser_spawns) - 1)]
                c_idx += 1
            spawns.append((sx, sz))
            if self._collider is not None:
                sx, sz = self._collider.resolve_walls(sx, 0.0, sz, radius=0.55)
            sy = self._sample_ground(sx, sz, cur_y=1.4, step_up=1.2)
            m_path = MODEL_CHARACTERS.get(sd["char_key"], MODEL_CHARACTERS["BaseToad"])
            toad = AnimatedToad(m_path, position=(sx, sy, sz), target_height=1.08)
            toad.rotation_y = (0.0 if is_run else 180.0) + TOAD_FACE_YAW_OFFSET
            toad.play_anim("IdleRest", loop=True, speed=1.0)
            sh = self.track(create_blob_shadow((sx, sy + 0.02, sz), scale=0.95))
            self._racers.append(_DesertRacer(
                slot=int(sd["slot"]),
                char_key=str(sd["char_key"]),
                role=str(sd["role"]),
                is_runner=is_run,
                toad=toad,
                shadow=sh,
                x=sx, y=sy, z=sz,
            ))

        # Place balanced metallic spike hazards (host/SP generates & syncs to clients)
        if net_manager.mode != "client":
            self._build_spikes(spawns)

        # Heart container carried by each Runner
        self._relic_ents.clear()
        for r in self._racers:
            if r.is_runner:
                try:
                    rel = self.track(Entity(
                        model=MODEL_HEART_CONTAIN,
                        position=(r.x, r.y + 1.35, r.z + 0.45),
                        double_sided=True,
                    ))
                    fit_glb_to_size(rel, (0.58, 0.58, 0.58))
                except Exception:
                    rel = self.track(Entity(
                        model="cube",
                        position=(r.x, r.y + 1.35, r.z + 0.45),
                        scale=(0.36, 0.36, 0.36),
                        color=color.rgba(*color_rgb(255, 92, 118)),
                        shader=unlit_shader,
                    ))
                self._relic_ents[r.slot] = rel
                if self._relic_ent is None:
                    self._relic_ent = rel

        self._hud_title = self.track(Text(
            text=("Dual Desert Dashers  (2 vs 2)" if self.is_2v2 else "Solo Desert Dash  (1 vs 3)"),
            origin=(0, 0),
            position=(0.0, 0.43, -0.40),
            scale=1.18,
            color=color.rgba(*color_rgb(255, 232, 110)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._hud_hp = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0.0, 0.365, -0.40),
            scale=0.82,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        self._refresh_hud()

        self._start_seq = StartSequencePreset(self.tweens)
        self._results = ResultsScreenPreset(self.tweens)
        self.music = None
        self.phase = "INTRO"
        self.phase_t = 0.0
        self._countdown_rem = 3.0

    def _begin_countdown(self) -> None:
        self.phase = "COUNTDOWN"
        self.phase_t = 0.0
        self._countdown_rem = 3.0
        if self._start_seq is not None:
            self._start_seq.show_countdown(3, 0.0)
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({"type": "desert_phase", "phase": "COUNTDOWN"})

    def _begin_play(self) -> None:
        self.phase = "PLAY"
        self.phase_t = 0.0
        if self.music is None:
            try:
                self.music = Audio(MUSIC_DESERT_DASH, loop=True, autoplay=True, volume=settings.music_volume)
            except Exception:
                self.music = None
        if self._start_seq is not None:
            self._start_seq.hide_countdown()
            self._start_seq.play_start()
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({"type": "desert_phase", "phase": "PLAY"})

    def _finish_game(self, runner_won: bool) -> None:
        if self.phase in ("FINISH", "RESULTS"):
            return
        if runner_won:
            self._winner_slots = sorted(r.slot for r in self._racers if r.is_runner)
        else:
            self._winner_slots = sorted(r.slot for r in self._racers if not r.is_runner)
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "desert_phase",
                "phase": "FINISH",
                "winner_slots": list(self._winner_slots),
            })
        self.phase = "FINISH"
        self.phase_t = 0.0
        if self._hud_title is not None:
            self._hud_title.enabled = False
        if self._hud_hp is not None:
            self._hud_hp.enabled = False
        for rel in self._relic_ents.values():
            rel.visible = False
        if self._results is not None:
            def _stop_music() -> None:
                if self.music is not None:
                    try:
                        self.music.stop()
                    except Exception:
                        pass
                    self.music = None
            self._results.start_finish(on_stop_music=_stop_music)
        else:
            self._play_sfx([SFX_GAME_END], 0.85)

    def _enter_results_screen(self) -> None:
        if self.phase == "RESULTS":
            return
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "desert_phase",
                "phase": "RESULTS",
                "winner_slots": list(self._winner_slots),
            })
        self.phase = "RESULTS"
        self.phase_t = 0.0
        win_set = set(self._winner_slots)
        entries = [
            ResultEntry(
                slot=r.slot,
                role=r.role,
                char_key=r.char_key,
                place=1 if r.slot in win_set else 2,
                is_team_winner=r.slot in win_set,
            )
            for r in self._racers
        ]
        entries.sort(key=lambda e: (e.place, e.slot))
        if self._results is not None:
            self._results.show(
                entries,
                cam_pos=Vec3(camera.position.x, camera.position.y, camera.position.z),
                is_team_mode=True,
                on_play_sfx=self._play_sfx,
                backdrop_texture=TEX_RESULTS_BLUE_GRADIENT,
            )

    def _try_hit_runner(self, attacker: _DesertRacer) -> bool:
        if attacker.is_runner or self._invuln_t > 0.0 or attacker.attack_did_hit:
            return False
        hit_limit = 1 if self.is_2v2 else 2
        for runner in self._racers:
            if not runner.is_runner:
                continue
            if self.is_2v2 and runner.slot in self._runners_reached:
                continue
            if math.hypot(attacker.x - runner.x, attacker.z - runner.z) <= 0.92 and abs(attacker.y - runner.y) <= 0.85:
                attacker.attack_did_hit = True
                self._runner_hits += 1
                self._invuln_t = 1.50
                dx = runner.x - attacker.x
                dz = runner.z - attacker.z
                ln = max(0.01, math.hypot(dx, dz))
                kb_vx = (dx / ln) * 5.2
                kb_vz = (dz / ln) * 5.2
                kb_vy = 4.8
                runner.vx = kb_vx
                runner.vz = kb_vz
                runner.vy = kb_vy
                runner.grounded = False
                runner.stun_t = 0.35
                if runner.toad.has_anim("GetsAttacked"):
                    runner.toad.play_anim("GetsAttacked", loop=False, speed=1.35, force_restart=True)
                self._play_sfx(get_char_sfx_pool(runner.char_key, "hit", SFX_TOAD_HIT_POOL), 0.92)
                self._refresh_hud()
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({
                        "type": "desert_hit",
                        "slot": runner.slot,
                        "hits": self._runner_hits,
                        "kb_vx": round(kb_vx, 3),
                        "kb_vz": round(kb_vz, 3),
                        "kb_vy": round(kb_vy, 3),
                        "stun": 0.35,
                    })
                if self._runner_hits >= hit_limit:
                    self._play_sfx(get_char_sfx_pool(runner.char_key, "die", SFX_TOAD_LOSE_POOL), 0.95)
                    self._finish_game(runner_won=False)
                return True
        return False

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
            if mt == "exit_lobby" and net_manager.mode == "client":
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")
                return
            if mt == "mp_replay" and net_manager.mode == "client":
                self.manager.change_scene(self.name)
                return
            if mt == "desert_phase" and net_manager.mode == "client":
                ph = str(msg.get("phase", ""))
                if ph == "COUNTDOWN" and self.phase == "INTRO":
                    self._begin_countdown()
                elif ph == "PLAY" and self.phase in ("INTRO", "COUNTDOWN"):
                    self._begin_play()
                elif ph == "FINISH" and self.phase not in ("FINISH", "RESULTS"):
                    ws = [int(x) for x in msg.get("winner_slots", [1])]
                    runner_won = any(r.is_runner and r.slot in ws for r in self._racers)
                    self._winner_slots = ws
                    self._finish_game(runner_won=runner_won)
                elif ph == "RESULTS" and self.phase != "RESULTS":
                    ws = [int(x) for x in msg.get("winner_slots", [1])]
                    self._winner_slots = ws
                    self._enter_results_screen()
            elif mt == "desert_input" and net_manager.mode == "host":
                sl = int(msg.get("slot", 0))
                r = next((x for x in self._racers if x.slot == sl), None)
                if r is not None and r.slot != net_manager.local_slot:
                    nx, nz = self._clamp_arena(float(msg.get("x", r.x)), float(msg.get("z", r.z)))
                    r.x, r.z = nx, nz
                    r.y = float(msg.get("y", r.y))
                    r.toad.rotation_y = float(msg.get("ry", r.toad.rotation_y))
            elif mt == "desert_attack" and net_manager.mode == "host":
                sl = int(msg.get("slot", 0))
                r = next((x for x in self._racers if x.slot == sl), None)
                if r is not None and not r.is_runner:
                    self._trigger_punch_anim(r)
                    net_manager.broadcast_or_send({"type": "desert_punch", "slot": r.slot, "x": round(r.x, 3), "y": round(r.y, 3), "z": round(r.z, 3), "ry": round(r.toad.rotation_y, 1)})
                    self._try_hit_runner(r)
            elif mt == "desert_dash" and net_manager.mode == "host":
                sl = int(msg.get("slot", 0))
                r = next((x for x in self._racers if x.slot == sl), None)
                if r is not None and (not self.is_2v2) and (not r.is_runner) and (not r.dash_used):
                    ddx = float(msg.get("dx", 0.0))
                    ddz = float(msg.get("dz", 1.0))
                    dln = max(1e-4, math.hypot(ddx, ddz))
                    r.dash_used = True
                    r.dash_timer = 0.30
                    r.dash_dx, r.dash_dz = ddx / dln, ddz / dln
                    r.attack_did_hit = False
                    r.attack_timer = 0.34
                    self._trigger_punch_anim(r)
                    net_manager.broadcast_or_send({"type": "desert_punch", "slot": r.slot, "x": round(r.x, 3), "y": round(r.y, 3), "z": round(r.z, 3), "ry": round(r.toad.rotation_y, 1), "dash": True})
            elif mt == "desert_punch" and net_manager.mode == "client":
                sl = int(msg.get("slot", 0))
                r = next((x for x in self._racers if x.slot == sl), None)
                if r is not None and r.slot != net_manager.local_slot:
                    if "x" in msg:
                        r.x = float(msg["x"])
                    if "y" in msg:
                        r.y = float(msg["y"])
                    if "z" in msg:
                        r.z = float(msg["z"])
                    if "ry" in msg:
                        r.toad.rotation_y = float(msg["ry"])
                    self._trigger_punch_anim(r)
                    self._play_sfx(get_char_sfx_pool(r.char_key, "attack", SFX_TOAD_HIT_POOL), 0.72)
            elif mt == "desert_hit" and net_manager.mode == "client":
                self._runner_hits = int(msg.get("hits", self._runner_hits))
                sl = int(msg.get("slot", 0))
                runner = next((x for x in self._racers if x.slot == sl), None)
                if runner is not None:
                    runner.vx = float(msg.get("kb_vx", 0.0))
                    runner.vz = float(msg.get("kb_vz", 0.0))
                    runner.vy = float(msg.get("kb_vy", 4.8))
                    runner.grounded = False
                    runner.stun_t = float(msg.get("stun", 0.35))
                    if runner.toad.has_anim("GetsAttacked"):
                        runner.toad.play_anim("GetsAttacked", loop=False, speed=1.35, force_restart=True)
                    self._play_sfx(get_char_sfx_pool(runner.char_key, "hit", SFX_TOAD_HIT_POOL), 0.92)
                self._refresh_hud()
            elif mt == "desert_state" and net_manager.mode == "client":
                self._runner_hits = int(msg.get("hits", self._runner_hits))
                inc_rr = msg.get("reached")
                if isinstance(inc_rr, list):
                    self._runners_reached = {int(x) for x in inc_rr}
                self._refresh_hud()
                inc_spikes = msg.get("spikes")
                if isinstance(inc_spikes, list) and not self._spikes and inc_spikes:
                    self._spawn_spike_entities([(float(sp[0]), float(sp[1]), float(sp[2])) for sp in inc_spikes if len(sp) >= 3])
                for pd in msg.get("players", []):
                    sl = int(pd.get("slot", 0))
                    r = next((x for x in self._racers if x.slot == sl), None)
                    if r is not None and r.slot != net_manager.local_slot:
                        old_x, old_z = r.x, r.z
                        r.x = lerp(r.x, float(pd.get("x", r.x)), 0.45)
                        r.y = lerp(r.y, float(pd.get("y", r.y)), 0.45)
                        r.z = lerp(r.z, float(pd.get("z", r.z)), 0.45)
                        r.toad.rotation_y = float(pd.get("ry", r.toad.rotation_y))
                        if r.attack_anim_timer <= 0.0 and r.stun_t <= 0.0:
                            moved = math.hypot(r.x - old_x, r.z - old_z)
                            if moved > 0.02:
                                r.toad.play_anim("Walking" if r.toad.has_anim("Walking") else "IdleRest", loop=True, speed=1.35)
                            else:
                                r.toad.play_anim("IdleRest", loop=True, speed=1.0)

    def update(self, dt: float) -> None:
        super().update(dt)
        dt = min(float(dt), 0.05)
        inp = self.manager.input
        self._poll_net()
        if self.manager.current is not self:
            return

        if self._invuln_t > 0.0:
            self._invuln_t = max(0.0, self._invuln_t - dt)
        if self._punch_ring_t > 0.0 and self._punch_ring is not None:
            self._punch_ring_t = max(0.0, self._punch_ring_t - dt)
            self._punch_ring.scale = lerp(self._punch_ring.scale_x, 1.18, min(1.0, dt * 16.0))
            if self._punch_ring_t <= 0.0:
                self._punch_ring.visible = False

        self.phase_t += dt

        if self.phase == "INTRO":
            # Smooth overhead flyover strictly INSIDE the sand pit: Point A -> winding path -> Point B
            u = max(0.0, min(1.0, self.phase_t / max(0.1, self.INTRO_SECONDS - 0.40)))
            ease = u * u * (3.0 - 2.0 * u)
            pts = [(self.POINT_A.x, self.POINT_A.z)] + list(self.RUNNER_WAYPOINTS)
            n_seg = max(1, len(pts) - 1)
            f_idx = ease * n_seg
            i0 = min(n_seg - 1, int(f_idx))
            lt = f_idx - i0
            px0, pz0 = pts[i0]
            px1, pz1 = pts[i0 + 1]
            cx = lerp(px0, px1, lt)
            cz = lerp(pz0, pz1, lt)
            # Clamp strictly inside inner pit bounds so the camera never enters the rim wall
            cx = max(self.MIN_X + 0.8, min(self.MAX_X - 0.8, cx))
            cz = max(self.MIN_Z + 0.8, min(self.MAX_Z - 0.8, cz))
            look_u = min(1.0, ease + 0.14)
            lf = look_u * n_seg
            li0 = min(n_seg - 1, int(lf))
            llt = lf - li0
            lx = lerp(pts[li0][0], pts[li0 + 1][0], llt)
            lz = lerp(pts[li0][1], pts[li0 + 1][1], llt)
            base_y = max(self.POINT_A.y, self.POINT_B.y)
            cy = base_y + 7.2 + math.sin(ease * math.pi) * 2.0
            cur_p = Vec3(cx, cy, cz)
            cur_l = Vec3(lx, base_y + 0.85, lz)
            aim_camera_level(cur_p, cur_l)
            if self._racers:
                self._update_occlusion_fade(self._racers[0], dt)
            if net_manager.mode != "client" and self.phase_t >= self.INTRO_SECONDS:
                self._begin_countdown()
        elif self.phase == "COUNTDOWN":
            # Glide camera straight onto the local player's character during 3-2-1
            runner = next((x for x in self._racers if x.is_runner), self._racers[0])
            local_r = (
                next((x for x in self._racers if x.slot == net_manager.local_slot), None)
                if net_manager.mode in ("host", "client") else None
            ) or next((x for x in self._racers if x.role == "Human"), runner)
            target_pos, target_look = self._player_cam_pose(local_r, runner)
            kc = min(1.0, dt * 4.8)
            aim_camera_level(
                Vec3(lerp(camera.position.x, target_pos.x, kc), lerp(camera.position.y, target_pos.y, kc), lerp(camera.position.z, target_pos.z, kc)),
                target_look,
            )
            if self._start_seq is not None:
                self._countdown_rem, _ticked, done = self._start_seq.tick_countdown(dt, self._countdown_rem)
                if done and net_manager.mode != "client":
                    self._begin_play()
        elif self.phase == "PLAY":
            runner = next((x for x in self._racers if x.is_runner), self._racers[0])
            for r in self._racers:
                if r.attack_cd > 0.0:
                    r.attack_cd = max(0.0, r.attack_cd - dt)
                if r.attack_timer > 0.0:
                    r.attack_timer = max(0.0, r.attack_timer - dt)
                if r.attack_anim_timer > 0.0:
                    r.attack_anim_timer = max(0.0, r.attack_anim_timer - dt)
                if r.spike_cd > 0.0:
                    r.spike_cd = max(0.0, r.spike_cd - dt)
                if r.stun_t > 0.0:
                    r.stun_t = max(0.0, r.stun_t - dt)

                mx, mz = 0.0, 0.0
                if r.dash_timer > 0.0:
                    r.dash_timer = max(0.0, r.dash_timer - dt)
                want_jump = False
                want_atk = False
                want_dash = False

                is_local_human = (
                    (r.slot == net_manager.local_slot)
                    if net_manager.mode in ("host", "client")
                    else (r.role == "Human")
                )
                if r.stun_t > 0.0:
                    pass  # Briefly stunned after hitting a spike
                elif is_local_human:
                    # True camera-relative XZ movement so W/S/A/D always match the screen
                    sx, sy = inp.get_move_vector(1)
                    cf, cr = camera.forward, camera.right
                    cf_ln = max(1e-5, math.hypot(float(cf.x), float(cf.z)))
                    cr_ln = max(1e-5, math.hypot(float(cr.x), float(cr.z)))
                    cfx, cfz = float(cf.x) / cf_ln, float(cf.z) / cf_ln
                    crx, crz = float(cr.x) / cr_ln, float(cr.z) / cr_ln
                    mx = crx * float(sx) + cfx * float(sy)
                    mz = crz * float(sx) + cfz * float(sy)
                    want_jump = inp.button_just_pressed(1, "A")
                    want_atk = inp.button_just_pressed(1, "B")
                    want_dash = inp.button_just_pressed(1, "X")
                elif r.role == "Computer" and net_manager.mode != "client":
                    if r.is_runner:
                        wp_idx = min(r.ai_wp_idx, len(self.RUNNER_WAYPOINTS) - 1)
                        wpx, wpz = self.RUNNER_WAYPOINTS[wp_idx]
                        dx, dz = wpx - r.x, wpz - r.z
                        dist = math.hypot(dx, dz)
                        if dist < 2.1 and r.ai_wp_idx < len(self.RUNNER_WAYPOINTS) - 1:
                            r.ai_wp_idx += 1
                            wpx, wpz = self.RUNNER_WAYPOINTS[r.ai_wp_idx]
                            dx, dz = wpx - r.x, wpz - r.z
                            dist = math.hypot(dx, dz)
                        ln = max(0.01, dist)
                        gx_dir, gz_dir = dx / ln, dz / ln
                        mx, mz = gx_dir * 1.15, gz_dir * 1.15
                        # Steer around nearby metallic spikes
                        for spx, _spy, spz in self._spikes:
                            sdx, sdz = r.x - spx, r.z - spz
                            sd = math.hypot(sdx, sdz)
                            if 0.01 < sd < 2.2:
                                push = (2.2 - sd) / 2.2
                                mx += (sdx / sd) * push * 1.15
                                mz += (sdz / sd) * push * 1.15
                        # Tangential chaser dodge so the CPU sidesteps toward Point B instead of backing into a wall
                        for ch in self._racers:
                            if ch.is_runner:
                                continue
                            cdx, cdz = r.x - ch.x, r.z - ch.z
                            cd = math.hypot(cdx, cdz)
                            if 0.01 < cd < 3.0:
                                w_ev = (3.0 - cd) / 3.0
                                tx1, tz1 = -cdz / cd, cdx / cd
                                tx2, tz2 = -tx1, -tz1
                                if (tx1 * gx_dir + tz1 * gz_dir) >= (tx2 * gx_dir + tz2 * gz_dir):
                                    mx += (tx1 * 0.85 + (cdx / cd) * 0.25) * w_ev
                                    mz += (tz1 * 0.85 + (cdz / cd) * 0.25) * w_ev
                                else:
                                    mx += (tx2 * 0.85 + (cdx / cd) * 0.25) * w_ev
                                    mz += (tz2 * 0.85 + (cdz / cd) * 0.25) * w_ev
                                if cd < 1.35 and r.grounded:
                                    want_jump = True
                        # Jump cleanly onto the raised Point B ledge or hop over small edges
                        if r.ai_wp_idx == len(self.RUNNER_WAYPOINTS) - 1 and dist < 5.5 and r.y < self.POINT_B.y - 0.18 and r.grounded:
                            want_jump = True
                        elif r.grounded and math.hypot(r.vx, r.vz) < 0.75 and dist > 2.2:
                            want_jump = True
                    else:
                        active_runners = [
                            rn for rn in self._racers
                            if rn.is_runner and not (self.is_2v2 and rn.slot in self._runners_reached)
                        ]
                        tgt_r = min(active_runners, key=lambda rn: math.hypot(rn.x - r.x, rn.z - r.z)) if active_runners else runner
                        dx = tgt_r.x - r.x
                        dz = tgt_r.z - r.z
                        cd = max(0.01, math.hypot(dx, dz))
                        mx, mz = dx / cd, dz / cd
                        if cd <= 0.88 and r.attack_cd <= 0.0 and r.attack_windup <= 0.0 and r.attack_timer <= 0.0:
                            want_atk = True
                        elif (not self.is_2v2) and (not r.dash_used) and 2.0 <= cd <= 6.2 and r.stun_t <= 0.0:
                            want_dash = True
                        if tgt_r.y > r.y + 0.55 and cd < 3.8 and r.grounded:
                            want_jump = True

                mag = math.hypot(mx, mz)
                if mag > 1.0:
                    mx /= mag
                    mz /= mag
                if want_dash and (not self.is_2v2) and (not r.is_runner) and (not r.dash_used) and r.stun_t <= 0.0:
                    r.dash_used = True
                    r.dash_timer = 0.30
                    if mag > 0.1:
                        r.dash_dx, r.dash_dz = mx / mag, mz / mag
                    else:
                        rad_f = math.radians(r.toad.rotation_y - TOAD_FACE_YAW_OFFSET)
                        r.dash_dx, r.dash_dz = math.sin(rad_f), math.cos(rad_f)
                    r.attack_did_hit = False
                    r.attack_timer = 0.34
                    self._trigger_punch_anim(r)
                    self._play_sfx(get_char_sfx_pool(r.char_key, "attack", SFX_TOAD_HIT_POOL), 0.90)
                    if net_manager.mode == "client" and r.slot == net_manager.local_slot:
                        net_manager.broadcast_or_send({
                            "type": "desert_dash",
                            "slot": r.slot,
                            "dx": round(r.dash_dx, 3),
                            "dz": round(r.dash_dz, 3),
                        })
                    elif net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "desert_punch",
                            "slot": r.slot,
                            "x": round(r.x, 3),
                            "y": round(r.y, 3),
                            "z": round(r.z, 3),
                            "ry": round(r.toad.rotation_y, 1),
                            "dash": True,
                        })
                spd = self.RUNNER_SPEED if r.is_runner else self.CHASER_SPEED
                if r.dash_timer > 0.0:
                    dash_spd = self.CHASER_SPEED * 2.55
                    r.vx = r.dash_dx * dash_spd
                    r.vz = r.dash_dz * dash_spd
                else:
                    r.vx = lerp(r.vx, mx * spd, min(1.0, dt * 10.0))
                    r.vz = lerp(r.vz, mz * spd, min(1.0, dt * 10.0))
                if want_jump and r.grounded:
                    r.vy = self.JUMP_VEL
                    r.grounded = False
                    self._play_sfx(get_char_sfx_pool(r.char_key, "jump", SFX_TOAD_JUMP_POOL), 0.75)
                if want_atk and not r.is_runner and r.attack_cd <= 0.0 and r.attack_windup <= 0.0 and r.stun_t <= 0.0:
                    # Play the exact Boss Stomp 'Punch' animation + brief windup before active hit window
                    r.attack_windup = 0.14
                    r.attack_did_hit = False
                    r.attack_cd = 1.20
                    self._trigger_punch_anim(r)
                    self._play_sfx(get_char_sfx_pool(r.char_key, "attack", SFX_TOAD_HIT_POOL), 0.72)
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "desert_punch", "slot": r.slot, "x": round(r.x, 3), "y": round(r.y, 3), "z": round(r.z, 3), "ry": round(r.toad.rotation_y, 1)})
                if r.attack_windup > 0.0:
                    r.attack_windup = max(0.0, r.attack_windup - dt)
                    if r.attack_windup == 0.0:
                        r.attack_timer = 0.24
                        if net_manager.mode == "client" and r.slot == net_manager.local_slot:
                            net_manager.broadcast_or_send({"type": "desert_attack", "slot": r.slot})
                if r.attack_timer > 0.0 and not r.is_runner:
                    if net_manager.mode != "client":
                        self._try_hit_runner(r)

                r.vy -= self.GRAVITY * dt
                nx = r.x + r.vx * dt
                nz = r.z + r.vz * dt
                if self._collider is not None:
                    nx, nz = self._collider.resolve_walls(nx, r.y, nz, radius=0.46, step_up=0.72, char_h=1.20)
                r.x, r.z = self._clamp_arena(nx, nz)
                r.y += r.vy * dt
                gy = self._sample_ground(r.x, r.z, cur_y=r.y, step_up=0.92)
                if r.y <= gy:
                    r.y = gy
                    r.vy = 0.0
                    r.grounded = True
                else:
                    r.grounded = False

                if mag > 0.15:
                    target_ry = math.degrees(math.atan2(mx, mz)) + TOAD_FACE_YAW_OFFSET
                    r.toad.rotation_y = lerp_angle(r.toad.rotation_y, target_ry, min(1.0, dt * 12.0))
                if r.attack_anim_timer <= 0.0 and r.stun_t <= 0.0 and (is_local_human or (r.role == "Computer" and net_manager.mode != "client")):
                    if mag > 0.15:
                        r.toad.play_anim("Walking" if r.toad.has_anim("Walking") else "IdleRest", loop=True, speed=1.35)
                    else:
                        r.toad.play_anim("IdleRest", loop=True, speed=1.0)

                # Spike obstacle hazard check (knocks back & briefly stuns ANY player who touches it)
                if r.spike_cd <= 0.0:
                    for spx, spy, spz in self._spikes:
                        sdx, sdz = r.x - spx, r.z - spz
                        sd = math.hypot(sdx, sdz)
                        if sd <= 0.68 and abs(r.y - spy) <= 0.78:
                            nx, nz = (sdx / sd, sdz / sd) if sd > 1e-3 else (0.0, 1.0)
                            r.vx = nx * 5.8
                            r.vz = nz * 5.8
                            r.vy = 4.6
                            r.grounded = False
                            r.stun_t = 0.55
                            r.spike_cd = 1.05
                            self._play_sfx(get_char_sfx_pool(r.char_key, "hit", SFX_TOAD_HIT_POOL), 0.88)
                            break

            # Pairwise character-to-character anti-clipping collider (same helper as BossStomp)
            separate_circle_actors(self._racers, min_dist=0.92, clamp_fn=self._clamp_arena)

            # Check if Runner(s) crossed Point B
            if net_manager.mode != "client":
                for rn in self._racers:
                    if not rn.is_runner:
                        continue
                    if math.hypot(rn.x - self.POINT_B.x, rn.z - self.POINT_B.z) <= 1.85 and abs(rn.y - self.POINT_B.y) <= 1.55:
                        if rn.slot not in self._runners_reached:
                            self._runners_reached.add(rn.slot)
                            self._refresh_hud()
                needed = 2 if self.is_2v2 else 1
                if len(self._runners_reached) >= needed:
                    self._finish_game(runner_won=True)

            # Character-focused per-player camera behind local character facing toward Point B / Runner
            local_r = (
                next((x for x in self._racers if x.slot == net_manager.local_slot), None)
                if net_manager.mode in ("host", "client") else None
            ) or next((x for x in self._racers if x.role == "Human"), runner)
            target_pos, target_look = self._player_cam_pose(local_r, runner)
            k = min(1.0, dt * 6.0)
            aim_camera_level(
                Vec3(lerp(camera.position.x, target_pos.x, k), lerp(camera.position.y, target_pos.y, k), lerp(camera.position.z, target_pos.z, k)),
                target_look,
            )
            self._update_occlusion_fade(local_r, dt)

            # Broadcast synced state at ~20 Hz (host -> clients, client -> host)
            self._net_acc += dt
            if self._net_acc >= 0.05:
                self._net_acc = 0.0
                if net_manager.mode == "host":
                    self._net_tick += 1
                    ds_msg = {
                        "type": "desert_state",
                        "hits": self._runner_hits,
                        "reached": sorted(self._runners_reached),
                        "players": [
                            {"slot": r.slot, "x": round(r.x, 3), "y": round(r.y, 3), "z": round(r.z, 3), "ry": round(r.toad.rotation_y, 1)}
                            for r in self._racers
                        ],
                    }
                    if self._net_tick <= 3 or self._net_tick % 20 == 0:
                        ds_msg["spikes"] = [list(sp) for sp in self._spikes]
                    net_manager.broadcast_or_send(ds_msg)
                elif net_manager.mode == "client":
                    net_manager.broadcast_or_send({
                        "type": "desert_input",
                        "slot": local_r.slot,
                        "x": round(local_r.x, 3),
                        "y": round(local_r.y, 3),
                        "z": round(local_r.z, 3),
                        "ry": round(local_r.toad.rotation_y, 1),
                    })

        elif self.phase == "FINISH":
            if net_manager.mode != "client" and self.phase_t >= self.FINISH_PAUSE_SECONDS:
                self._enter_results_screen()
        elif self.phase == "RESULTS" and self._results is not None:
            action = self._results.update(dt, inp)
            if action == "REPLAY":
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "mp_replay"})
                self.manager.change_scene(self.name)
            elif action == "RETURN_MG":
                ResultsScreenPreset.exit_to_minigame_select(self.manager)
            elif action in ("EXIT", "NEXT"):
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "phase", "phase": "EXIT"})
                ResultsScreenPreset.exit_to_mode_select(self.manager)
            elif action == "EXIT_LOBBY":
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "exit_lobby"})
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")

        # Update actor transforms, shadows (grounded to mesh surface), relic in Runner's hand, and animations
        runner = self._racers[0] if self._racers else None
        for r in self._racers:
            r.toad.x, r.toad.y, r.toad.z = r.x, r.y, r.z
            r.toad.update_anim_loop(dt)
            if r.shadow is not None:
                gy = self._sample_ground(r.x, r.z, cur_y=r.y, step_up=0.92)
                r.shadow.position = Vec3(r.x, gy + 0.03, r.z)

        if self.phase not in ("FINISH", "RESULTS"):
            for r in self._racers:
                rel = self._relic_ents.get(r.slot)
                if rel is not None and r.is_runner:
                    yaw = math.radians(r.toad.rotation_y - TOAD_FACE_YAW_OFFSET)
                    rel.position = Vec3(
                        r.x + math.sin(yaw) * 0.55,
                        r.y + 1.05 + math.sin(self.phase_t * 6.0) * 0.06,
                        r.z + math.cos(yaw) * 0.55,
                    )
                    rel.rotation_y += 120.0 * dt

    def on_exit(self) -> None:
        if self.music is not None:
            try:
                self.music.stop()
            except Exception:
                pass
            self.music = None
        if self._start_seq is not None:
            self._start_seq.dispose()
            self._start_seq = None
        if self._results is not None:
            self._results.clear()
            self._results = None
        for r in self._racers:
            try:
                r.toad.destroy()
            except Exception:
                pass
        self._racers.clear()
        self._relic_ents.clear()
        self._runners_reached.clear()
        self._clear_spike_ents()
        self._spikes.clear()
        if self._collider is not None:
            for occ in self._collider.occluders:
                try:
                    occ["np"].clearColorScale()
                    occ["np"].setTransparency(TransparencyAttrib.MNone, 10)
                except Exception:
                    pass
        self._collider = None
        try:
            from lighting import clear_scene_lighting
            clear_scene_lighting(self.lights)
        except Exception:
            pass
        self.lights = []
        super().on_exit()


class Unnamed2v2Scene(Unnamed1v3Scene):
    """Desert Ruins 2v2 Relic Run: 2 Runners (1-hit KO, BOTH must reach Point B) vs 2 Chasers."""

    name = "Unnamed2v2"
    is_2v2: bool = True
