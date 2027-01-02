"""Scramble Party board mode ('ScrambledGames' + 'ScrambleMapTest.glb').

Features:
- 7-second 3-angle intro camera flyover (synced across multiplayer host & clients).
- H-shaped grid board mapped from reference layout:
    * 4 corner player spawns (Red dots)
    * BlankNoSpace.glb regular spaces
    * QuestionItemSpace.glb item spaces (random Mushroom / Double Dice)
    * ShopBuySpace.glb shop spaces
    * Coin.glb coin spawn points (respawn at start of every other round)
    * AbDestination.glb boss podium (blocked — players cannot walk over it)
    * Boss panel (BlankNoSpace.glb textured with blue '!!' BossPanelSpace.png)
    * Ally spawn markers (active starting round 2; Beh & Base Toad data stubs)
- Simultaneous dice roll with real KinopioDice.glb floating above every player.
- Step-by-step grid movement equal to the rolled dice value with bouncy hop arcs
  and glowing valid-neighbor highlights.
- Full host-authoritative multiplayer sync (intro timer, dice rolls, grid moves,
  coins, items, rounds, exit / exit lobby).
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field
from typing import Any

from panda3d.core import GeomVertexReader, LPoint3f, TextureStage
from ursina import (
    Audio,
    Entity,
    Text,
    Vec3,
    camera,
    color,
    destroy,
    lerp,
    load_texture,
    mouse,
    scene,
    window,
)
from ursina.shaders import unlit_shader

from coords import color_rgb
from data.assets import (
    FONT_PARTY_CONFETTI,
    MODEL_CHARACTERS,
    MODEL_DICE,
    MODEL_NPC_REFEREE,
    SFX_BEH_LAUGH,
    MODEL_SCRAMBLE_COIN,
    MODEL_SCRAMBLE_PODIUM,
    MODEL_SNOMBA,
    MODEL_SCRAMBLE_SPACE_BLANK,
    MODEL_SCRAMBLE_SPACE_ITEM,
    MODEL_SCRAMBLE_SPACE_SHOP,
    MODEL_SCRAMBLE_MAP_TEST,
    MODEL_SCRAMBLE_SKYBOX,
    MUSIC_SCRAMBLE_ISLAND,
    TEX_MP_EXIT_LOBBY_BTN,
    TEX_SCRAMBLE_BLANK_PANEL,
    TEX_SCRAMBLE_BOSS_PANEL,
    TEX_SCRAMBLE_WATER,
    TEX_SCRAMBLE_WATER_FOG,
    TEX_SCRAMBLE_PLAYER_HUD,
    TEX_SCRAMBLE_TEXTBOX,
    TEX_SCRAMBLE_ROLL_BTN,
    TEX_SCRAMBLE_ITEM_BTN,
    TEX_ALLY_DIE_FACES,
    TEX_BASE_TOAD_DIE_FACES,
    TEX_BEH_DIE_FACES,
    TEX_DIE_FACES,
    TEX_FADE_BLACK,
    TEX_MINIGAME_CHANCE,
    TEX_SELECT_BORDER,
)
from external_events.character_instruction import resolve_player_model_key
from model_utils import (
    LeaderCrownTracker,
    AnimatedToad,
    TOAD_FACE_YAW_OFFSET,
    aim_camera_level,
    apply_scene_color_grade,
    create_blob_shadow,
    fit_glb_to_size,
    lerp_angle,
    setup_scene_lighting,
)
from network import net_manager
from scenes.base import BaseScene
from state import state


BOARD_TARGET_SIZE = (20.0, 3.2, 13.5)
INTRO_DURATION = 7.0
ROLL_REVEAL_DELAY = 0.70
HOP_DURATION = 0.24
MOVE_STEP_RADIUS = 2.45
MAX_ROUNDS = 10
MAX_ITEMS = 3
ALLY_MODEL_MAP = {
    "Beh": MODEL_NPC_REFEREE,
    "Base Toad": MODEL_CHARACTERS["BaseToad"],
}
ALLY_YAW_OFFSET = {
    "Beh": 90.0,        # Rotated 180 deg from -90 so Beh faces the same forward direction as Toad
    "Base Toad": 0.0,
}
CHARACTER_DICE_FACES: dict[str, tuple[int, ...]] = {
    "Standard": (1, 2, 3, 4, 5, 6),
    "Beh": (0, 1, 2, 2, 5, 6),
    "Base Toad": (2, 2, 3, 3, 3, 6),
}
CHARACTER_DICE_DESC: dict[str, str] = {
    "Standard": "1 - 2 - 3 - 4 - 5 - 6  (Balanced)",
    "Beh": "0 - 1 - 2 - 2 - 5 - 6  (Risk / High)",
    "Base Toad": "2 - 2 - 3 - 3 - 3 - 6  (Steady)",
}

BOSS_ROSTER = [
    {
        "id": "BossStomp",
        "name": "Snomba",
        "model": MODEL_SNOMBA,
        "target_height": 2.35,
        "idle_anim": "Idle",
        "yaw_offset": -90.0,
        "y_offset": 0.72,
    },
    {
        "id": "SilenceBehStreet",
        "name": "Beh",
        "model": MODEL_NPC_REFEREE,
        "target_height": 2.35,
        "idle_anim": "IdleRest",
        "yaw_offset": 90.0,
        "y_offset": 0.24,
    },
]
# Shared Ally Duel roulette pool (kept unchanged)
ROULETTE_GAMES = [
    ("You win some...", "TestPointsGame01", "MiniGames"),
    ("Swift Ascend", "SwiftAscend", "SwiftAscend"),
    ("Deh Touch!", "DehTouch", "DehTouch"),
]
# Uncategorized pool when Scramble Minigame Shuffle is set to "all" (excludes bosses)
ALL_NON_BOSS_MINIGAMES = [
    ("You win some...", "TestPointsGame01", "MiniGames"),
    ("Swift Ascend", "SwiftAscend", "SwiftAscend"),
    ("Deh Touch!", "DehTouch", "DehTouch"),
    ("Solo Desert Dash", "Unnamed1v3", "Unnamed1v3"),
    ("Hide Choco Seek", "HideChocoSeek", "HideChocoSeek"),
]
# 5-round Scramble Party minigame roulette pools by style
PARTY_MG_POOLS = {
    "FFA": ROULETTE_GAMES,
    "1v3": [
        ("Solo Desert Dash", "Unnamed1v3", "Unnamed1v3"),
        ("You win some...", "TestPointsGame01", "MiniGames"),
        ("Swift Ascend", "SwiftAscend", "SwiftAscend"),
    ],
    "2v2": [
        ("Hide Choco Seek", "HideChocoSeek", "HideChocoSeek"),
        ("You win some...", "TestPointsGame01", "MiniGames"),
        ("Swift Ascend", "SwiftAscend", "SwiftAscend"),
    ],
}


@dataclass
class GridNode:
    idx: int
    x: float
    y: float
    z: float
    kind: str  # "blank", "spawn", "coin", "item", "shop", "boss_panel", "podium", "ally"
    blocked: bool = False
    spawn_slot: int | None = None
    neighbors: list[int] = field(default_factory=list)
    tile_entity: Entity | None = None
    coin_entity: Entity | None = None
    coin_shadow: Entity | None = None
    has_coin: bool = False
    marker_entity: Entity | None = None
    ally_name: str | None = None
    ally_collected: bool = False
    ally_model: AnimatedToad | None = None
    ally_jump_active: bool = False
    ally_jump_t: float = 0.0


@dataclass
class ScramblePlayer:
    slot: int  # 1..4
    char_key: str
    role: str  # "Human", "CPU", "Remote"
    node_idx: int
    toad: AnimatedToad
    dice_entity: Entity
    dice_label: Text
    coins: int = 0
    items: list[str] = field(default_factory=list)
    allies: list[str] = field(default_factory=list)
    active_dice: str = "Standard"
    rolled: bool = False
    roll_value: int = 0
    roll_display: int = 1
    roll_spin_timer: float = 0.0
    cpu_roll_delay: float = 0.6
    moves_left: int = 0
    hop_active: bool = False
    hop_t: float = 0.0
    hop_start: Vec3 = field(default_factory=lambda: Vec3(0, 0, 0))
    hop_end: Vec3 = field(default_factory=lambda: Vec3(0, 0, 0))
    hop_arc_h: float = 0.85
    cpu_step_timer: float = 0.25
    finished_move: bool = False
    bonus_steps: int = 0
    double_dice_active: bool = False
    menu_ready_to_roll: bool = False
    spawn_jump_active: bool = False
    spawn_jump_t: float = 0.0
    spawn_jump_delay: float = 0.0
    spawn_land_pos: Vec3 = field(default_factory=lambda: Vec3(0, 0, 0))
    dice_tossing: bool = False
    dice_charging: bool = False
    dice_spin_speed: float = 180.0
    dice_vel_y: float = 0.0
    dice_y_off: float = 1.95
    dice_ang_vel: Vec3 = field(default_factory=lambda: Vec3(210.0, 290.0, 95.0))
    dice_bounces: int = 0
    dice_settle_timer: float = 0.0
    planned_path: list[int] = field(default_factory=list)
    path_confirmed: bool = False
    walk_queue: list[int] = field(default_factory=list)
    walking: bool = False
    walk_t: float = 0.0
    walk_dur: float = 0.34
    walk_is_jump: bool = False
    walk_start: Vec3 = field(default_factory=lambda: Vec3(0, 0, 0))
    walk_end: Vec3 = field(default_factory=lambda: Vec3(0, 0, 0))
    ally_dice_entities: list[Entity] = field(default_factory=list)


class ScrambledGamesScene(BaseScene):
    name = "ScrambledGames"

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self.round_num: int = 1
        self.phase: str = "INTRO"  # "INTRO", "ROLL", "ROLL_REVEAL", "MOVE", "GAME_OVER"
        self.intro_elapsed: float = 0.0
        self.phase_timer: float = 0.0
        self._sync_accum: float = 0.0
        self._coin_spin: float = 0.0
        self._ally_active: bool = False
        self.lights: list[Entity] = []
        self._player_ally_models: dict[tuple[int, str], AnimatedToad] = {}
        self.water_entity: Entity | None = None
        self._water_uv: list[float] = [0.0, 0.0]
        self._scramble_skybox: Entity | None = None
        self._sky_rot_t: float = 0.0

        self.board_entity: Entity | None = None
        self.podium_entity: Entity | None = None
        self.nodes: list[GridNode] = []
        self.players: list[ScramblePlayer] = []
        self._leader_crowns = LeaderCrownTracker(scale=0.155, y_offset=1.28)
        self.neighbor_highlights: list[Entity] = []
        self._board_verts: list[tuple[float, float, float]] = []
        self._board_y_grid: dict[tuple[int, int], float] = {}
        self._board_top_y: float = 1.6

        # HUD
        self.round_text: Text | None = None
        self.phase_text: Text | None = None
        self.hud_hint: Text | None = None
        self.notice_text: Text | None = None
        self._notice_timer: float = 0.0
        self.player_cards: list[Text] = []
        self.exit_lobby_btn: Entity | None = None
        self._exit_lobby_base_scale = (0.24, 0.24 / (340.0 / 104.0))
        self.welcome_box: Entity | None = None
        self.welcome_title: Text | None = None
        self.welcome_sub: Text | None = None
        self.player_menu_panel: Entity | None = None
        self.player_menu_title: Text | None = None
        self.menu_roll_btn: Entity | None = None
        self.menu_item_btn: Entity | None = None
        self.menu_dice_btn: Entity | None = None
        self.menu_dice_label: Text | None = None
        self._menu_dice_base_scale: tuple[float, float] = (0.215, 0.215 / 4.0)
        self._dice_menu_open: bool = False
        self._dice_menu_cursor: int = 0
        self._dice_menu_guard: float = 0.0
        self._menu_input_guard: float = 0.0
        self._dice_menu_slot: int = 1
        self._dice_menu_options: list[str] = []
        self._dice_menu_resume_menu: bool = False
        self._dice_panel: Entity | None = None
        self._dice_title: Text | None = None
        self._dice_sub: Text | None = None
        self._dice_row_bgs: list[Entity] = []
        self._dice_rows: list[Text] = []
        self._menu_roll_base_scale = (0.21, 0.21 / 4.0)
        self._menu_item_base_scale = (0.21, 0.21 / 4.0)
        self._menu_cursor_idx: int = 0
        self._menu_open: bool = False
        self._focus_cam_active: bool = False
        self._welcome_tween_t: float = 0.0
        self._welcome_tween_active: bool = False
        self._spawn_drop_timer: float = 0.0
        self._spawn_drop_started: bool = False
        self._global_cam_mode: str | None = None  # None | 'boss' | 'minigame'
        self._duel_timer: float = 0.0
        self._duel_participants: list[int] = []
        self._boss_cam_timer: float = 0.0
        self._used_boss_ids: list[str] = []
        self._chosen_boss_id: str = str(random.choice(BOSS_ROSTER)['id']) if net_manager.mode != 'client' else BOSS_ROSTER[0]['id']
        self._pedestal_boss_model: AnimatedToad | None = None
        self._boss_space_cleared: bool = bool(getattr(state, "scramble_boss_space_cleared", False))
        self.bosses_total: int = max(1, int(getattr(state, "scramble_bosses_total", 3)))
        self.bosses_defeated: int = int(getattr(state, "scramble_bosses_defeated", 0))
        self._game_over_bg: Entity | None = None
        self._game_over_txt: Text | None = None
        self._game_over_hint: Text | None = None
        self._game_over_cam_t: float = 0.0
        self._roll_btn_held_prev: bool = False
        self._own_roll_text: Text | None = None
        self._duel_node_idx: int = 0
        self._duel_roulette_elapsed: float = 0.0
        self._duel_roulette_dur: float = 5.8
        self._duel_step_accum: float = 0.0
        self._duel_cursor_idx: int = 0
        self._duel_target_idx: int = 0
        self._duel_cards: list[Entity] = []
        self._duel_card_labels: list[Text] = []
        self._duel_hl: Entity | None = None
        self._duel_fade: Entity | None = None
        self._duel_fade_t: float = 0.0
        self._duel_confirmed_slots: set[int] = set()
        self._steal_winner_slot: int = 1
        self._steal_options: list[tuple[int, str]] = []  # (owner_slot, ally_name)
        self._steal_cursor_idx: int = 0
        self._steal_panel: Entity | None = None
        self._steal_title: Text | None = None
        self._steal_rows: list[Text] = []
        self._steal_row_bgs: list[Entity] = []
        self._steal_sub: Text | None = None
        self._steal_done_timer: float = 0.0
        self._shop_queue: list[int] = []
        self._shop_active_slot: int = 1
        self._shop_cursor_idx: int = 0
        self._shop_panel: Entity | None = None
        self._shop_title: Text | None = None
        self._shop_info: Text | None = None
        self._shop_row_bgs: list[Entity] = []
        self._shop_rows: list[Text] = []
        self._shop_sub: Text | None = None
        self._mg_style: str = "FFA"
        self._mg_style_label: str = "FFA"
        self._mg_roulette_elapsed: float = 0.0
        self._mg_roulette_dur: float = 5.8
        self._mg_step_accum: float = 0.0
        self._mg_cursor_idx: int = 0
        self._mg_target_idx: int = 0
        self._mg_fade_t: float = 0.0
        self._path_cursor: Entity | None = None
        self._path_crumbs: list[Entity] = []
        self._resolve_timer: float = 0.0
        self._resolve_step: int = 0

    # ------------------------------------------------------------------
    # Board surface sampling
    # ------------------------------------------------------------------
    def _cache_board_vertices(self, board: Entity) -> None:
        self._board_verts.clear()
        self._board_y_grid.clear()
        try:
            min_pt = LPoint3f()
            max_pt = LPoint3f()
            if board.calcTightBounds(min_pt, max_pt):
                self._board_top_y = float(max_pt.y)
            for np in board.findAllMatches("**/+GeomNode"):
                geom_node = np.node()
                mat = np.getMat(scene)
                for gi in range(geom_node.getNumGeoms()):
                    geom = geom_node.getGeom(gi)
                    vdata = geom.getVertexData()
                    if not vdata.hasColumn("vertex"):
                        continue
                    reader = GeomVertexReader(vdata, "vertex")
                    while not reader.isAtEnd():
                        v = reader.getData3()
                        wv = mat.xformPoint(v)
                        fx, fy, fz = float(wv.x), float(wv.y), float(wv.z)
                        self._board_verts.append((fx, fy, fz))
                        key = (int(math.floor(fx)), int(math.floor(fz)))
                        prev = self._board_y_grid.get(key)
                        if prev is None or fy > prev:
                            self._board_y_grid[key] = fy
        except Exception:
            pass

    def _sample_board_y(self, x: float, z: float, radius: float = 1.15) -> float:
        if not self._board_y_grid:
            return self._board_top_y
        cx = int(math.floor(x))
        cz = int(math.floor(z))
        r_cells = max(1, int(math.ceil(radius)))
        best_y = None
        for gx in range(cx - r_cells, cx + r_cells + 1):
            for gz in range(cz - r_cells, cz + r_cells + 1):
                vy = self._board_y_grid.get((gx, gz))
                if vy is not None and (best_y is None or vy > best_y):
                    best_y = vy
        return best_y if best_y is not None else self._board_top_y

    # ------------------------------------------------------------------
    # Grid & Scene Construction
    # ------------------------------------------------------------------
    def _build_grid_definition(self) -> list[tuple[float, float, str, int | None]]:
        """Return (x, z, kind, spawn_slot) matching image_1a18c8.jpg H-shaped board."""
        lx, rx = -8.4, 8.4
        # Left vertical arm (centered on outer left grass strip, top Z=+4.8 down to Z=-4.8)
        defs: list[tuple[float, float, str, int | None]] = [
            (lx, 4.8, "spawn", 1),       # Red dot top-left (P1)
            (lx, 3.2, "coin", None),     # Purple dot
            (lx, 1.6, "item", None),     # Yellow dot (Item space)
            (lx, 0.0, "coin", None),     # Purple dot (junction)
            (lx, -1.6, "ally", None),    # Orange dot (Ally / Shop visual)
            (lx, -3.2, "coin", None),    # Purple dot
            (lx, -4.8, "spawn", 3),      # Red dot bottom-left (P3)
            # Right vertical arm (centered on outer right grass strip, top Z=+4.8 down to Z=-4.8)
            (rx, 4.8, "spawn", 2),       # Red dot top-right (P2)
            (rx, 3.2, "coin", None),     # Purple dot
            (rx, 1.6, "ally", None),     # Orange dot (Ally / Shop visual)
            (rx, 0.0, "coin", None),     # Purple dot (junction)
            (rx, -1.6, "coin", None),    # Purple dot
            (rx, -3.2, "item", None),    # Yellow dot (Item space)
            (rx, -4.8, "spawn", 4),      # Red dot bottom-right (P4)
            # Horizontal center bridge (connecting left arm -> boss panel -> right arm)
            (-6.0, 0.0, "coin", None),
            (-4.0, 0.0, "coin", None),
            (-2.0, 0.0, "coin", None),
            (0.0, 0.0, "boss_panel", None),  # Center boss space with '!!' texture
            (2.0, 0.0, "coin", None),
            (4.0, 0.0, "coin", None),
            (6.0, 0.0, "coin", None),
            # Upper central shop space + side base panels + corner jump targets (B) on top platform
            (-3.95, 4.8, "blank", None),
            (-1.65, 4.8, "blank", None),
            (0.0, 4.8, "shop", None),
            (1.65, 4.8, "blank", None),
            (3.95, 4.8, "blank", None),
            # Lower central shop space + side base panels + corner jump targets (B) on bottom platform
            (-3.95, -4.8, "blank", None),
            (-1.65, -4.8, "blank", None),
            (0.0, -4.8, "shop", None),
            (1.65, -4.8, "blank", None),
            (3.95, -4.8, "blank", None),
            # Boss podium (brown X — blocked, players cannot pass over it)
            (0.0, 1.85, "podium", None),
        ]
        return defs

    def _chosen_boss_cfg(self) -> dict[str, Any]:
        for b in BOSS_ROSTER:
            if b["id"] == self._chosen_boss_id:
                return b
        return BOSS_ROSTER[0]

    def _apply_boss_space_visual(self, cleared: bool) -> None:
        self._boss_space_cleared = bool(cleared)
        setattr(state, "scramble_boss_space_cleared", self._boss_space_cleared)
        for nd in self.nodes:
            if nd.kind != "boss_panel":
                continue
            if nd.tile_entity is not None:
                nd.tile_entity.color = color.rgba(*color_rgb(138, 144, 156)) if self._boss_space_cleared else color.rgba(*color_rgb(92, 62, 138))
            if nd.marker_entity is not None:
                nd.marker_entity.texture = TEX_SCRAMBLE_BLANK_PANEL if self._boss_space_cleared else TEX_SCRAMBLE_BOSS_PANEL
                nd.marker_entity.visible = True
        if self._pedestal_boss_model is not None:
            self._pedestal_boss_model.root.visible = not self._boss_space_cleared

    def _get_active_mg_pool(self, style: str | None = None) -> list[tuple[str, str, str]]:
        if str(getattr(state, "scramble_mg_shuffle", "structured") or "structured").lower() == "all":
            return list(ALL_NON_BOSS_MINIGAMES)
        return list(PARTY_MG_POOLS.get(style or self._mg_style, ROULETTE_GAMES))

    def _get_active_mg_style_label(self) -> str:
        if str(getattr(state, "scramble_mg_shuffle", "structured") or "structured").lower() == "all":
            return "ALL"
        return self._mg_style_label

    def _pick_random_unused_boss(self) -> str:
        remaining = [str(b["id"]) for b in BOSS_ROSTER if str(b["id"]) not in self._used_boss_ids]
        if not remaining:
            # All bosses defeated once; keep pool safe if bosses_total > len(BOSS_ROSTER)
            self._used_boss_ids.clear()
            remaining = [str(b["id"]) for b in BOSS_ROSTER]
        return random.choice(remaining)

    def _refresh_pedestal_boss(self) -> None:
        pod = next((n for n in self.nodes if n.kind == "podium"), None)
        if pod is not None:
            self._spawn_pedestal_boss(pod)

    def _spawn_pedestal_boss(self, node: GridNode) -> None:
        if self._pedestal_boss_model is not None:
            try:
                self._pedestal_boss_model.destroy()
            except Exception:
                pass
            self._pedestal_boss_model = None
        cfg = self._chosen_boss_cfg()
        try:
            bm = AnimatedToad(
                cfg["model"],
                position=(node.x, node.y + float(cfg.get("y_offset", 0.72)), node.z),
                target_height=float(cfg.get("map_target_height", 1.55)),
            )
            bm.rotation_y = float(cfg.get("yaw_offset", -90.0))
            idle_anim = str(cfg.get("idle_anim", "Idle"))
            if bm.has_anim(idle_anim):
                bm.play_anim(idle_anim, loop=True, speed=1.0)
            bm.root.visible = not self._boss_space_cleared
            self._pedestal_boss_model = bm
        except Exception:
            self._pedestal_boss_model = None

    def _spawn_space_tile(self, node: GridNode) -> None:
        if node.kind == "podium":
            pod = self.track(Entity(
                model=MODEL_SCRAMBLE_PODIUM,
                position=(node.x, node.y + 0.04, node.z),
            ))
            fit_glb_to_size(pod, (1.55, 0.72, 1.55))
            apply_scene_color_grade(pod, 'coast_sunset', (1.06, 0.84, 0.72, 1.0))
            self.podium_entity = pod
            node.tile_entity = pod
            self._spawn_pedestal_boss(node)
            return

        if node.kind == "item":
            tile = self.track(Entity(
                model=MODEL_SCRAMBLE_SPACE_ITEM,
                position=(node.x, node.y + 0.025, node.z),
            ))
            fit_glb_to_size(tile, (1.36, 0.07, 1.36))
        elif node.kind in ("shop", "ally"):
            tile = self.track(Entity(
                model=MODEL_SCRAMBLE_SPACE_SHOP,
                position=(node.x, node.y + 0.025, node.z),
            ))
            fit_glb_to_size(tile, (1.36, 0.07, 1.36))
        elif node.kind == "boss_panel":
            # Purple slab with BossPanelSpace.png directly on top (no BlankBasePanel underneath, zero z-fighting!)
            tile = self.track(Entity(
                model="cube",
                position=(node.x, node.y + 0.14, node.z),
                scale=(1.34, 0.24, 1.34),
                color=color.rgba(*color_rgb(138, 144, 156)) if self._boss_space_cleared else color.rgba(*color_rgb(92, 62, 138)),
            ))
            node.marker_entity = self.track(Entity(
                parent=tile,
                model="quad",
                texture=TEX_SCRAMBLE_BLANK_PANEL if self._boss_space_cleared else TEX_SCRAMBLE_BOSS_PANEL,
                position=(0.0, 0.52, 0.0),
                rotation_x=90,
                scale=(1.0, 1.0, 1.0),
                double_sided=True,
                shader=unlit_shader,
            ))
            node.marker_entity.visible = True
        else:
            # Grey slab base raised cleanly so sloped grass steps never bury the tile
            tile = self.track(Entity(
                model="cube",
                position=(node.x, node.y + 0.14, node.z),
                scale=(1.34, 0.24, 1.34),
                color=color.rgba(*color_rgb(138, 144, 156)),
            ))
            self.track(Entity(
                parent=tile,
                model="quad",
                texture=TEX_SCRAMBLE_BLANK_PANEL,
                position=(0.0, 0.52, 0.0),
                rotation_x=90,
                scale=(1.0, 1.0, 1.0),
                double_sided=True,
                shader=unlit_shader,
            ))

        if node.kind == "spawn":
            # Subtle player-colored rim marker for the 4 spawn corners
            spawn_colors = {
                1: (255, 92, 92),
                2: (92, 148, 255),
                3: (92, 224, 118),
                4: (255, 228, 72),
            }
            rgb = spawn_colors.get(node.spawn_slot or 1, (255, 255, 255))
            node.marker_entity = self.track(Entity(
                model="quad",
                position=(node.x, node.y + 0.262, node.z),
                rotation_x=90,
                scale=(1.42, 1.42, 1.0),
                color=color.rgba(*color_rgb(*rgb, 90)),
                shader=unlit_shader,
            ))
        elif node.kind == "ally":
            # Glowing orange ring indicating Ally spawn (lights up after Round 1)
            node.marker_entity = self.track(Entity(
                model="quad",
                position=(node.x, node.y + 0.05, node.z),
                rotation_x=90,
                scale=(1.46, 1.46, 1.0),
                color=color.rgba(*color_rgb(255, 145, 32, 65)),
                shader=unlit_shader,
            ))
        elif node.kind == "coin":
            coin = self.track(Entity(
                model=MODEL_SCRAMBLE_COIN,
                position=(node.x, node.y + 0.68, node.z),
            ))
            fit_glb_to_size(coin, (0.58, 0.58, 0.22))
            apply_scene_color_grade(coin, 'coast_sunset', (1.12, 0.96, 0.70, 1.0))
            node.coin_entity = coin
            try:
                coin_sh = self.track(create_blob_shadow(position=(node.x, node.y + 0.268, node.z), scale=0.62, alpha=0.68))
                node.coin_shadow = coin_sh
            except Exception:
                node.coin_shadow = None
            node.has_coin = True

        node.tile_entity = tile

    def _build_neighbors(self) -> None:
        for a in self.nodes:
            a.neighbors.clear()
            if a.blocked:
                continue
            for b in self.nodes:
                if b.idx == a.idx or b.blocked:
                    continue
                dx = b.x - a.x
                dz = b.z - a.z
                dist = math.hypot(dx, dz)
                # Connect orthogonal H-grid neighbors (including top/bottom shop ledges to center boss panel)
                if dist <= MOVE_STEP_RADIUS:
                    a.neighbors.append(b.idx)
                elif a.kind == "shop" and b.kind == "boss_panel":
                    a.neighbors.append(b.idx)
                elif a.kind == "boss_panel" and b.kind == "shop":
                    a.neighbors.append(b.idx)
        # Allow jumping across the trench between Point A (corner spawn) and Point B on all 4 corners
        corner_jumps = [
            ((-8.4, 4.8), (-3.95, 4.8)),
            ((8.4, 4.8), (3.95, 4.8)),
            ((-8.4, -4.8), (-3.95, -4.8)),
            ((8.4, -4.8), (3.95, -4.8)),
        ]
        def _find_node(tx: float, tz: float) -> GridNode | None:
            return min(
                (n for n in self.nodes if not n.blocked),
                key=lambda n: (n.x - tx) ** 2 + (n.z - tz) ** 2,
                default=None,
            )
        for (ax, az), (bx, bz) in corner_jumps:
            na = _find_node(ax, az)
            nb = _find_node(bx, bz)
            if na is not None and nb is not None and na.idx != nb.idx:
                if nb.idx not in na.neighbors:
                    na.neighbors.append(nb.idx)
                if na.idx not in nb.neighbors:
                    nb.neighbors.append(na.idx)

    def _create_sliced_dice(self, pos: tuple[float, float, float]) -> Entity:
        root = self.track(Entity(
            position=pos,
            scale=0.68,
            visible=False,
        ))
        # Solid inner cube body so edges never show gaps (tinted per dice variant)
        body = Entity(
            parent=root,
            model="cube",
            scale=0.98,
            color=color.white,
            shader=unlit_shader,
        )
        # 6 individually sliced face textures mapped directly to exact Ursina local axes:
        # (value, local_pos, local_rot) -> outward normal matches local_pos direction!
        faces = [
            (1, (-0.505, 0.0, 0.0), (0, 90, 0)),
            (2, (0.0, 0.505, 0.0), (90, 0, 0)),
            (3, (0.0, 0.0, 0.505), (0, 180, 0)),
            (4, (0.0, 0.0, -0.505), (0, 0, 0)),
            (5, (0.0, -0.505, 0.0), (-90, 0, 0)),
            (6, (0.505, 0.0, 0.0), (0, -90, 0)),
        ]
        face_ents = []
        for val, fpos, frot in faces:
            fe = Entity(
                parent=root,
                model="quad",
                texture=TEX_DIE_FACES[val - 1],
                position=fpos,
                rotation=frot,
                double_sided=True,
                shader=unlit_shader,
            )
            fe._die_value = val
            face_ents.append(fe)
        root._die_body = body
        root._face_ents = face_ents
        root._dice_variant = "Standard"
        return root

    def _apply_dice_variant(self, dice_entity: Entity | None, dice_name: str) -> None:
        if dice_entity is None:
            return
        variant = dice_name if dice_name in ("Beh", "Base Toad") else "Standard"
        if getattr(dice_entity, "_dice_variant", None) == variant:
            return
        if variant == "Beh":
            tex_list = TEX_BEH_DIE_FACES
            body_col = color.rgba(*color_rgb(38, 16, 46))
        elif variant == "Base Toad":
            tex_list = TEX_BASE_TOAD_DIE_FACES
            body_col = color.rgba(*color_rgb(245, 240, 224))
        else:
            tex_list = TEX_DIE_FACES
            body_col = color.white
        body = getattr(dice_entity, "_die_body", None)
        if body is not None:
            body.color = body_col
        for fe in getattr(dice_entity, "_face_ents", []):
            v = int(getattr(fe, "_die_value", 1))
            idx = max(0, min(len(tex_list) - 1, v - 1))
            fe.texture = tex_list[idx]
        dice_entity._dice_variant = variant

    def _spawn_players(self) -> None:
        self.players.clear()
        cp = state.StoredValues.CharacterPlayers
        pool = ["RedToad", "BlueToad", "GreenToad", "YellowToad", "VoidClassic", "Meh"]
        chosen_p1 = resolve_player_model_key(cp.CharacterP1)
        if chosen_p1 not in pool:
            chosen_p1 = "RedToad"
        used = {chosen_p1}
        slot_chars: dict[int, str] = {1: chosen_p1}
        for sl in (2, 3, 4):
            explicit = resolve_player_model_key(getattr(cp, f"CharacterP{sl}", ""))
            if explicit and explicit in pool and explicit not in used:
                slot_chars[sl] = explicit
                used.add(explicit)
            else:
                pick = next((c for c in pool if c not in used), "BlueToad")
                slot_chars[sl] = pick
                used.add(pick)

        is_mp = net_manager.mode in ("host", "client")
        local_slot = net_manager.local_slot if is_mp else 1
        connected = set(getattr(net_manager, "connected_slots", set())) | (
            {1} if is_mp else set()
        )
        if is_mp and net_manager.mode == "host" and hasattr(net_manager, "server") and net_manager.server is not None:
            connected |= set(getattr(net_manager.server, "clients", {}).keys())

        spawn_node_by_slot: dict[int, int] = {}
        for n in self.nodes:
            if n.kind == "spawn" and n.spawn_slot is not None:
                spawn_node_by_slot[n.spawn_slot] = n.idx

        for s in range(1, 5):
            ckey = slot_chars[s]
            node_idx = spawn_node_by_slot.get(s, 0)
            nd = self.nodes[node_idx]

            if is_mp:
                if s == local_slot:
                    role = "Human"
                elif s in connected or getattr(state.PlayerIdentification, f"AssignP{s}", "Computer") == "Human":
                    role = "Remote"
                else:
                    role = "CPU"
            else:
                role = "Human" if s == 1 else "CPU"

            land_pos = Vec3(nd.x, nd.y + 0.26, nd.z)
            toad = AnimatedToad(
                MODEL_CHARACTERS.get(ckey, MODEL_CHARACTERS["BaseToad"]),
                position=(nd.x, nd.y + 3.8, nd.z),
                target_height=0.95,
            )
            toad.rotation_y = TOAD_FACE_YAW_OFFSET
            toad.root.visible = False
            toad.play_anim("IdleRest", loop=True, speed=1.0)

            dice = self._create_sliced_dice((nd.x, nd.y + 1.95, nd.z))
            dlbl = self.track(Text(
                text="",
                origin=(0, 0),
                position=(0, 0, -0.5),
                scale=1.1,
                color=color.rgba(*color_rgb(255, 240, 120)),
                font=FONT_PARTY_CONFETTI,
                enabled=False,
            ))

            self.players.append(ScramblePlayer(
                slot=s,
                char_key=ckey,
                role=role,
                node_idx=node_idx,
                toad=toad,
                dice_entity=dice,
                dice_label=dlbl,
                cpu_roll_delay=random.uniform(0.45, 1.15),
                spawn_jump_delay=(s - 1) * 0.14,
                spawn_land_pos=land_pos,
            ))

    def _build_hud(self) -> None:
        is_mp = net_manager.mode in ("host", "client")
        self.round_text = self.track(Text(
            text=f"Round {self.round_num}",
            origin=(-0.5, 0.5),
            position=(-0.76, 0.45),
            scale=1.15,
            color=color.rgba(*color_rgb(255, 232, 120)),
            font=FONT_PARTY_CONFETTI,
        ))
        self.phase_text = self.track(Text(
            text="Scramble Party",
            origin=(0, 0.5),
            position=(0.0, 0.45),
            scale=1.0,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        self.notice_text = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0.0, 0.28),
            scale=1.0,
            color=color.rgba(*color_rgb(130, 255, 175)),
            font=FONT_PARTY_CONFETTI,
            enabled=False,
        ))
        self.hud_hint = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0.0, -0.36),
            scale=0.80,
            color=color.rgba(*color_rgb(235, 242, 255)),
        ))

        self.player_cards.clear()
        xs = [-0.62, -0.21, 0.21, 0.62]
        for i in range(4):
            t = self.track(Text(
                text="",
                origin=(0, 0),
                position=(xs[i], -0.44),
                scale=0.72,
                color=color.white,
                font=FONT_PARTY_CONFETTI,
            ))
            self.player_cards.append(t)

        # Ally Duel 3-card roulette overlay (hidden until ALLY_DUEL_ROULETTE)
        self._duel_cards.clear()
        self._duel_card_labels.clear()
        dxs = [-0.46, 0.0, 0.46]
        for i in range(3):
            card = self.track(Entity(
                parent=camera.ui,
                model="quad",
                texture=TEX_MINIGAME_CHANCE,
                position=(dxs[i], 0.04, -0.70),
                scale=(0.34, 0.25),
                shader=unlit_shader,
                visible=False,
            ))
            lbl = self.track(Text(
                text=f"{ROULETTE_GAMES[i % len(ROULETTE_GAMES)][0]}\n(Duel)",
                origin=(0, 0),
                position=(dxs[i], -0.14, -0.72),
                scale=0.78,
                color=color.white,
                font=FONT_PARTY_CONFETTI,
                enabled=False,
            ))
            self._duel_cards.append(card)
            self._duel_card_labels.append(lbl)
        self._duel_hl = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_SELECT_BORDER,
            position=(dxs[0], 0.04, -0.68),
            scale=(0.39, 0.29),
            color=color.rgba(*color_rgb(255, 224, 92)),
            shader=unlit_shader,
            visible=False,
        ))
        self._duel_fade = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_FADE_BLACK,
            position=(0.0, 0.0, -0.95),
            scale=(2.2, 1.4),
            shader=unlit_shader,
            visible=False,
        ))

        self._path_cursor = self.track(Entity(
            model="quad",
            texture=TEX_SELECT_BORDER,
            position=(0.0, 1.0, 0.0),
            rotation_x=90,
            scale=(1.62, 1.62, 1.0),
            color=color.rgba(*color_rgb(95, 255, 165)),
            shader=unlit_shader,
            visible=False,
        ))

        self._own_roll_text = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0.0, 0.34, -0.55),
            scale=1.35,
            color=color.rgba(*color_rgb(255, 238, 96)),
            font=FONT_PARTY_CONFETTI,
            enabled=False,
        ))

        # Exit Lobby button is only shown in the 3D lobby (title_to_game.py)
        self.exit_lobby_btn = None

        # Welcome textbox at bottom-middle of screen (shown after 7s intro)
        self.welcome_box = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_SCRAMBLE_TEXTBOX,
            position=(0.0, -0.30, -0.60),
            scale=(0.94, 0.94 / (428.0 / 128.0)),
            shader=unlit_shader,
            visible=False,
        ))
        self.welcome_title = self.track(Text(
            text="Welcome to Scramble Party!",
            origin=(0, 0),
            position=(0.0, -0.265, -0.65),
            scale=1.12,
            color=color.rgba(*color_rgb(255, 240, 145)),
            font=FONT_PARTY_CONFETTI,
            enabled=False,
        ))
        self.welcome_sub = self.track(Text(
            text="Waiting for Host to start..." if net_manager.mode == "client" else "Press A to start the game!",
            origin=(0, 0),
            position=(0.0, -0.335, -0.65),
            scale=0.86,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
            enabled=False,
        ))

        # Per-player compact Roll / Item menu panel (PlayerScrambleHud.png)
        pw = 0.29
        ph = pw * (568.0 / 372.0)
        self.player_menu_panel = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_SCRAMBLE_PLAYER_HUD,
            position=(-0.64, -0.02, -0.58),
            scale=(pw, ph),
            shader=unlit_shader,
            visible=False,
        ))
        self.player_menu_title = self.track(Text(
            text="YOUR TURN",
            origin=(0, 0),
            position=(-0.64, 0.145, -0.63),
            scale=0.92,
            color=color.rgba(*color_rgb(255, 240, 145)),
            font=FONT_PARTY_CONFETTI,
            enabled=False,
        ))
        self._menu_roll_base_scale = (0.215, 0.215 / 4.0)
        self._menu_item_base_scale = (0.215, 0.215 / 4.0)
        self.menu_roll_btn = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_SCRAMBLE_ROLL_BTN,
            position=(-0.64, 0.025, -0.63),
            scale=self._menu_roll_base_scale,
            shader=unlit_shader,
            collider="box",
            visible=False,
        ))
        self.menu_item_btn = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_SCRAMBLE_ITEM_BTN,
            position=(-0.64, -0.065, -0.63),
            scale=self._menu_item_base_scale,
            shader=unlit_shader,
            collider="box",
            visible=False,
        ))
        self._menu_dice_base_scale = (0.215, 0.215 / 4.0)
        self.menu_dice_btn = self.track(Entity(
            parent=camera.ui,
            model="quad",
            position=(-0.64, -0.155, -0.63),
            scale=self._menu_dice_base_scale,
            color=color.rgba(*color_rgb(138, 66, 204, 240)),
            shader=unlit_shader,
            collider="box",
            visible=False,
        ))
        self.menu_dice_label = self.track(Text(
            text="SWITCH DICE",
            origin=(0, 0),
            position=(-0.64, -0.155, -0.65),
            scale=0.92,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
            enabled=False,
        ))

    def on_enter(self) -> None:
        try:
            from settings import settings as _settings
            self.music = Audio(MUSIC_SCRAMBLE_ISLAND, loop=True, autoplay=True, volume=_settings.music_volume)
        except Exception:
            self.music = None
        window.color = color.rgba(*color_rgb(255, 142, 88))
        # Exponential sunset fog to hide the distant edge of the water model
        try:
            from panda3d.core import Fog
            from ursina import scene as _ursina_scene
            _fog = Fog("ScrambleSunsetFog")
            _fog.setColor(255 / 255.0, 142 / 255.0, 88 / 255.0)
            _fog.setExpDensity(0.016)
            _ursina_scene.setFog(_fog)
        except Exception:
            pass
        camera.fov = 56
        self.lights = setup_scene_lighting("coast_sunset")
        state.StoredValues.GameValues.IsScrambleGamestyle = True

        self._actor_shadows = {}
        self.round_num = 1
        self.phase = "INTRO"
        self.intro_elapsed = 0.0
        self.phase_timer = 0.0
        self._sync_accum = 0.0
        self._ally_active = False

        # Scrolling anime water plane below the floating H-shaped island
        self.water_entity = self.track(Entity(
            model="plane",
            texture=TEX_SCRAMBLE_WATER,
            texture_scale=(18, 18),
            position=(0.0, -0.95, 0.0),
            scale=(240.0, 1.0, 240.0),
            color=color.rgba(*color_rgb(255, 174, 128)),
            shader=unlit_shader,
        ))
        # Stationary radial exponential sunset fog overlay (guaranteed to work on every GPU/shader)
        fog_overlay = self.track(Entity(
            model="plane",
            texture=TEX_SCRAMBLE_WATER_FOG,
            position=(0.0, -0.88, 0.0),
            scale=(242.0, 1.0, 242.0),
            double_sided=True,
            shader=unlit_shader,
        ))
        try:
            fog_overlay.setTransparency(True)
            fog_overlay.setDepthWrite(False)
        except Exception:
            pass
        from lighting import exclude_from_shadows
        exclude_from_shadows(self.water_entity)
        exclude_from_shadows(fog_overlay)
        self._water_uv = [0.0, 0.0]

        # Rotating 3D skybox (bg-2.glb) wrapping the entire Scramble Isles board
        try:
            camera.clip_plane_far = max(float(getattr(camera, "clip_plane_far", 1000.0)), 1200.0)
        except Exception:
            pass
        try:
            from ursina.shaders import unlit_shader as _sky_unlit
            _sky = Entity(
                model=MODEL_SCRAMBLE_SKYBOX,
                position=(0.0, 0.0, 0.0),
                scale=3.8,
                double_sided=True,
                shader=_sky_unlit,
            )
            try:
                _sky.setFogOff()
            except Exception:
                pass
            exclude_from_shadows(_sky)
            self._scramble_skybox = self.track(_sky)
        except Exception as _sky_exc:
            print(f"[SCRAMBLE SKYBOX] Failed to load {MODEL_SCRAMBLE_SKYBOX}: {_sky_exc}")

        # Main ScrambleMapTest.glb board
        board = self.track(Entity(model=MODEL_SCRAMBLE_MAP_TEST, position=(0.0, 0.0, 0.0)))
        fit_glb_to_size(board, BOARD_TARGET_SIZE)
        apply_scene_color_grade(board, 'coast_sunset', (1.06, 0.76, 0.58, 1.0))
        self.board_entity = board
        self._cache_board_vertices(board)

        # Build grid nodes from reference image
        self.nodes.clear()
        ally_pool = ["Beh", "Base Toad"]
        ally_i = 0
        for idx, (gx, gz, kind, slot_num) in enumerate(self._build_grid_definition()):
            gy = self._sample_board_y(gx, gz)
            a_name = None
            if kind == "ally":
                a_name = ally_pool[ally_i % len(ally_pool)]
                ally_i += 1
            nd = GridNode(
                idx=idx,
                x=gx,
                y=gy,
                z=gz,
                kind=kind,
                blocked=(kind == "podium"),
                spawn_slot=slot_num,
                ally_name=a_name,
            )
            self.nodes.append(nd)
            self._spawn_space_tile(nd)

        self._build_neighbors()
        if not getattr(state, "scramble_return_from_duel", False):
            self._used_boss_ids = []
            if net_manager.mode != "client":
                self._chosen_boss_id = self._pick_random_unused_boss()
            setattr(state, "scramble_used_boss_ids", list(self._used_boss_ids))
            setattr(state, "scramble_chosen_boss_id", str(self._chosen_boss_id))
            self._refresh_pedestal_boss()
            if net_manager.mode == "host":
                self._broadcast_state()
        self._spawn_players()
        self._build_hud()
        self._update_hud_cards()
        if getattr(state, "scramble_return_from_duel", False):
            setattr(state, "scramble_return_from_duel", False)
            r_mode = str(getattr(state, "scramble_return_mode", "duel"))
            setattr(state, "scramble_return_mode", "duel")
            self._restore_board_snapshot(getattr(state, "scramble_board_snapshot", None))
            if r_mode == "boss_mg":
                self._global_cam_mode = None
                self._focus_cam_active = True
                # Start camera at a clean high overview overlooking the board so it zooms smoothly in
                aim_camera_level(Vec3(0.0, 9.2, -13.5), Vec3(0.0, 1.0, 0.5))
                self._apply_boss_space_visual(True)
                if self._chosen_boss_id and self._chosen_boss_id not in self._used_boss_ids:
                    self._used_boss_ids.append(self._chosen_boss_id)
                setattr(state, "scramble_used_boss_ids", list(self._used_boss_ids))
                if net_manager.mode != "client":
                    self._chosen_boss_id = self._pick_random_unused_boss()
                    setattr(state, "scramble_chosen_boss_id", str(self._chosen_boss_id))
                    self._refresh_pedestal_boss()
                self.bosses_defeated += 1
                state.scramble_bosses_defeated = self.bosses_defeated
                w_slots = [int(x) for x in (getattr(state, "scramble_boss_winner_slots", []) or [])]
                for pl in self.players:
                    if pl.slot in w_slots:
                        pl.stars = getattr(pl, "stars", 0) + 1
                if w_slots:
                    w_txt = ", ".join(f"P{s}" for s in w_slots)
                    self._show_notice(f"Boss Winner: {w_txt} (+1 Star!)  [{self.bosses_defeated}/{self.bosses_total}]", 2.8, (255, 224, 92))
                self._update_hud_cards()
                if self.bosses_defeated >= self.bosses_total:
                    self._enter_game_over_msg()
                    if net_manager.mode == "host":
                        self._broadcast_state()
                elif net_manager.mode != "client":
                    self._advance_next_round()
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "scramble_phase", "phase": "ROLL"})
                        self._broadcast_state()
                else:
                    self._enter_roll_phase()
            elif r_mode == "party_mg":
                if self._boss_space_cleared:
                    self._apply_boss_space_visual(False)
                if net_manager.mode != "client":
                    self._advance_next_round()
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "scramble_phase", "phase": "ROLL"})
                        self._broadcast_state()
                else:
                    self._enter_roll_phase()
            else:
                winner_slot = int(getattr(state, "scramble_duel_winner_slot", 0))
                self._enter_ally_steal_phase(winner_slot)
                if net_manager.mode == "host":
                    self._broadcast_state()
        else:
            self._apply_intro_camera(0.0)

    def on_exit(self) -> None:
        if getattr(self, 'music', None) is not None:
            try:
                self.music.stop()
            except Exception:
                pass
            self.music = None
        try:
            from ursina import scene as _ursina_scene
            _ursina_scene.clearFog()
        except Exception:
            pass
        self._clear_neighbor_highlights()
        for p in self.players:
            try:
                p.toad.destroy()
            except Exception:
                pass
        for p in self.players:
            for d_ent in p.ally_dice_entities:
                try:
                    destroy(d_ent)
                except Exception:
                    pass
            p.ally_dice_entities.clear()
        self._clear_dice_menu_ui()
        for am in self._player_ally_models.values():
            try:
                am.destroy()
            except Exception:
                pass
        self._player_ally_models.clear()
        if self._pedestal_boss_model is not None:
            try:
                self._pedestal_boss_model.destroy()
            except Exception:
                pass
            self._pedestal_boss_model = None
        for nd in self.nodes:
            if nd.ally_model is not None:
                try:
                    nd.ally_model.destroy()
                except Exception:
                    pass
                nd.ally_model = None
        self.players.clear()
        self.nodes.clear()
        self.player_cards.clear()
        self.exit_lobby_btn = None
        self._steal_panel = None
        self._steal_title = None
        self._steal_sub = None
        self._steal_rows.clear()
        self._steal_row_bgs.clear()
        self._shop_panel = None
        self._shop_title = None
        self._shop_info = None
        self._shop_sub = None
        self._shop_row_bgs.clear()
        self._shop_rows.clear()
        from lighting import clear_scene_lighting
        clear_scene_lighting(self.lights)
        self._leader_crowns.clear()
        super().on_exit()

    # ------------------------------------------------------------------
    # Camera Helpers (3-angle 7s Intro + Gameplay Board Overview)
    # ------------------------------------------------------------------
    def _apply_intro_camera(self, t: float) -> None:
        t = max(0.0, min(INTRO_DURATION, t))
        if t < 2.35:
            # Angle 1: Wide hero sweep from south-west corner across the H-board
            u = t / 2.35
            pos = Vec3(lerp(-14.5, -3.5, u), lerp(6.8, 8.2, u), lerp(-14.0, -13.2, u))
            look = Vec3(lerp(1.5, 0.0, u), 1.4, lerp(0.5, 0.2, u))
        elif t < 4.70:
            # Angle 2: Low side glide showcasing boss podium, '!!' panel & coin bridge
            u = (t - 2.35) / 2.35
            pos = Vec3(lerp(13.2, 6.2, u), lerp(4.8, 5.4, u), lerp(-7.5, 8.2, u))
            look = Vec3(lerp(-1.2, 0.0, u), 1.7, lerp(0.4, 0.8, u))
        else:
            # Angle 3: Elevated pull-back settling into the main board camera
            u = (t - 4.70) / (INTRO_DURATION - 4.70)
            s = u * u * (3.0 - 2.0 * u)
            pos = Vec3(lerp(4.0, 0.0, s), lerp(11.5, 13.8, s), lerp(12.0, -14.8, s))
            look = Vec3(0.0, lerp(1.0, 0.6, s), lerp(0.0, -0.4, s))
        aim_camera_level(pos, look)

    def _update_play_camera(self, dt: float) -> None:
        target_pos = Vec3(0.0, 13.8, -14.8)
        target_look = Vec3(0.0, 0.6, -0.4)
        k = min(1.0, dt * 4.0)
        cur = Vec3(
            lerp(camera.position.x, target_pos.x, k),
            lerp(camera.position.y, target_pos.y, k),
            lerp(camera.position.z, target_pos.z, k),
        )
        aim_camera_level(cur, target_look)

    # ------------------------------------------------------------------
    # HUD & Feedback Helpers
    # ------------------------------------------------------------------
    def _show_notice(self, msg: str, dur: float = 2.0, rgb: tuple[int, int, int] = (130, 255, 175)) -> None:
        if self.notice_text is None:
            return
        self.notice_text.text = msg
        self.notice_text.color = color.rgba(*color_rgb(*rgb))
        self.notice_text.enabled = True
        self._notice_timer = dur

    def _node_spread_offset(self, slot: int, node_idx: int) -> tuple[float, float]:
        occupants = [p.slot for p in self.players if p.node_idx == node_idx]
        if len(occupants) <= 1 or slot not in occupants:
            return (0.0, 0.0)
        idx = occupants.index(slot)
        n = len(occupants)
        if n == 2:
            return (-0.48, 0.0) if idx == 0 else (0.48, 0.0)
        if n == 3:
            pts = [(-0.46, -0.28), (0.46, -0.28), (0.0, 0.38)]
            return pts[idx % 3]
        pts = [(-0.44, 0.34), (0.44, 0.34), (-0.44, -0.34), (0.44, -0.34)]
        return pts[idx % 4]

    def _apply_node_spread(self) -> None:
        for p in self.players:
            if p.hop_active or p.spawn_jump_active:
                continue
            nd = self.nodes[p.node_idx]
            ox, oz = self._node_spread_offset(p.slot, p.node_idx)
            p.toad.x = nd.x + ox
            p.toad.y = nd.y + 0.26
            p.toad.z = nd.z + oz

    def _separate_board_players(self, min_dist: float = 0.92) -> None:
        """Keep board players strictly separated on X-Z even while hopping or crossing paths."""
        active = [p for p in self.players if not p.spawn_jump_active and getattr(p.toad.root, "visible", True)]
        n = len(active)
        if n < 2:
            return
        min_d2 = min_dist * min_dist
        for _ in range(3):
            moved = False
            for i in range(n):
                a = active[i]
                for j in range(i + 1, n):
                    b = active[j]
                    if abs(a.toad.y - b.toad.y) > 1.25:
                        continue
                    dx = b.toad.x - a.toad.x
                    dz = b.toad.z - a.toad.z
                    d2 = dx * dx + dz * dz
                    if d2 >= min_d2:
                        continue
                    if d2 < 1e-6:
                        ang = (a.slot * 1.5707963) + (b.slot * 0.7853981)
                        nx, nz = math.cos(ang), math.sin(ang)
                        push = min_dist * 0.5
                    else:
                        d = math.sqrt(d2)
                        nx, nz = dx / d, dz / d
                        push = (min_dist - d) * 0.5
                    # Never shove a standing player out of the way when another player is jumping over them
                    if a.hop_active and not b.hop_active:
                        if a.toad.y > b.toad.y + 0.55:
                            continue
                        wa, wb = 1.0, 0.0
                    elif b.hop_active and not a.hop_active:
                        if b.toad.y > a.toad.y + 0.55:
                            continue
                        wa, wb = 0.0, 1.0
                    elif a.hop_active and b.hop_active:
                        if abs(a.toad.y - b.toad.y) > 0.45:
                            continue
                        wa, wb = 0.5, 0.5
                    else:
                        wa, wb = 0.5, 0.5
                    a.toad.x -= nx * push * 2.0 * wa
                    a.toad.z -= nz * push * 2.0 * wa
                    b.toad.x += nx * push * 2.0 * wb
                    b.toad.z += nz * push * 2.0 * wb
                    moved = True
            if not moved:
                break

    def _dice_top_face_value(self, dice_ent: Entity) -> int:
        # Directly compare real world Y height of every sliced face quad on the cube!
        face_ents = getattr(dice_ent, "_face_ents", [])
        if not face_ents:
            return 1
        center_y = float(dice_ent.world_y)
        best_val = 1
        best_dy = -999.0
        for fe in face_ents:
            dy = float(fe.world_y) - center_y
            if dy > best_dy:
                best_dy = dy
                best_val = int(getattr(fe, "_die_value", 1))
        return best_val

    def _snap_dice_face_up(self, dice_ent: Entity, val: int) -> None:
        # Exact cardinal rotations placing the winning face flat on top (+Y up)
        snap_rots = {
            1: (0.0, 0.0, 90.0),
            2: (0.0, 0.0, 0.0),
            3: (-90.0, 0.0, 0.0),
            4: (90.0, 0.0, 0.0),
            5: (180.0, 0.0, 0.0),
            6: (0.0, 0.0, -90.0),
        }
        dice_ent.rotation = snap_rots.get(int(val), (0.0, 0.0, 0.0))

    def _update_hud_cards(self) -> None:
        if self.round_text:
            rt = f"Round {self.round_num}"
            if self.round_text.text != rt:
                self.round_text.text = rt
        for i, p in enumerate(self.players):
            if i >= len(self.player_cards):
                break
            stars = p.coins // 10
            tag = "YOU" if p.role == "Human" else ("NET" if p.role == "Remote" else "CPU")
            stat = (
                f"Roll:{p.roll_value}" if self.phase in ("ROLL_REVEAL", "MOVE") and p.rolled
                else ("..." if self.phase == "ROLL" else "")
            )
            if self.phase == "MOVE" and p.moves_left > 0:
                stat = f"Steps:{p.moves_left}"
            dice_tag = f" [{p.active_dice}]" if p.allies and p.active_dice != "Standard" else ""
            ally_str = f" A:{len(p.allies)}{dice_tag}" if p.allies else ""
            item_str = f" [{p.items[0]}]" if p.items else ""
            new_txt = f"P{p.slot}({tag}) C:{p.coins} S:{stars}{ally_str} {stat}{item_str}"
            if self.player_cards[i].text != new_txt:
                self.player_cards[i].text = new_txt

    def _clear_neighbor_highlights(self) -> None:
        for h in self.neighbor_highlights:
            try:
                destroy(h)
            except Exception:
                pass
        self.neighbor_highlights.clear()

    def _refresh_neighbor_highlights(self) -> None:
        self._clear_neighbor_highlights()
        if self.phase != "MOVE":
            return
        local_p = next((p for p in self.players if p.role == "Human"), None)
        if local_p is None or local_p.moves_left <= 0 or local_p.hop_active:
            return
        cur = self.nodes[local_p.node_idx]
        for nidx in cur.neighbors:
            nb = self.nodes[nidx]
            h = Entity(
                model="quad",
                position=(nb.x, nb.y + 0.08, nb.z),
                rotation_x=90,
                scale=(1.22, 1.22, 1.0),
                color=color.rgba(*color_rgb(95, 255, 165, 140)),
                shader=unlit_shader,
            )
            self.neighbor_highlights.append(h)

    # ------------------------------------------------------------------
    # Phase Transitions & Game Logic
    # ------------------------------------------------------------------
    def _set_welcome_visible(self, show: bool) -> None:
        if self.welcome_box is not None:
            self.welcome_box.visible = show
        if self.welcome_title is not None:
            self.welcome_title.enabled = show
        if self.welcome_sub is not None:
            self.welcome_sub.enabled = show

    def _set_duel_cards_visible(self, show: bool) -> None:
        for c in self._duel_cards:
            c.visible = show
        for lbl in self._duel_card_labels:
            lbl.enabled = show
        if self._duel_hl is not None:
            self._duel_hl.visible = show

    def _duel_human_slots(self) -> list[int]:
        return [
            pl.slot for pl in self.players
            if pl.slot in self._duel_participants and pl.role in ("Human", "Remote")
        ]

    def _can_confirm_duel(self) -> bool:
        if net_manager.mode not in ("host", "client"):
            return True
        host_in_duel = (1 in self._duel_participants)
        if host_in_duel:
            return net_manager.mode == "host"
        # CPU vs CPU duel (no human participants): host can confirm immediately (also auto-advances)
        if not self._duel_human_slots():
            return net_manager.mode == "host"
        # Client-only duel (no P1): every human duelist must confirm (CPUs auto-confirm)
        return (
            net_manager.mode == "client"
            and net_manager.local_slot in self._duel_participants
            and net_manager.local_slot not in self._duel_confirmed_slots
        )

    def _enter_boss_intro(self) -> None:
        self._clear_shop_ui()
        self.phase = "BOSS_INTRO"
        self._global_cam_mode = "boss"
        if self.welcome_box is not None:
            self.welcome_box.visible = True
        if self.welcome_title is not None:
            self.welcome_title.text = "Get ready to fight the boss!"
            self.welcome_title.enabled = True
        if self.welcome_sub is not None:
            self.welcome_sub.text = (
                "Waiting for Host..."
                if net_manager.mode == "client"
                else "Press A / Enter / Click to continue"
            )
            self.welcome_sub.enabled = True

    def _start_boss_fade(self) -> None:
        if self.welcome_box is not None:
            self.welcome_box.visible = False
        if self.welcome_title is not None:
            self.welcome_title.enabled = False
        if self.welcome_sub is not None:
            self.welcome_sub.enabled = False
        self.phase = "BOSS_FADE_OUT"
        self._duel_fade_t = 0.0
        if self._duel_fade is not None:
            self._duel_fade.visible = True
            self._duel_fade.alpha = 0.0

    def _enter_ally_duel_intro(self, participants: list[int], node_idx: int) -> None:
        self.phase = "ALLY_DUEL_INTRO"
        self._duel_participants = list(participants)
        self._duel_node_idx = int(node_idx)
        self._duel_confirmed_slots = {pl.slot for pl in self.players if pl.slot in self._duel_participants and pl.role == 'CPU'}
        self._duel_auto_timer = 0.0
        self._set_player_menu_visible(False)
        self._set_duel_cards_visible(False)
        self._global_cam_mode = "duel"
        self._set_welcome_visible(True)
        if self.welcome_box is not None:
            self.welcome_box.y = -0.30
        if self.welcome_title is not None:
            self.welcome_title.y = -0.265
            self.welcome_title.text = "Get ready!"
        if self.welcome_sub is not None:
            self.welcome_sub.y = -0.335
            names = " vs ".join(f"P{s}" for s in self._duel_participants)
            if not self._duel_human_slots():
                if self._can_confirm_duel():
                    self.welcome_sub.text = f"Ally Duel ({names}) — Press A! (CPU vs CPU)"
                else:
                    self.welcome_sub.text = f"Ally Duel ({names}) — Starting CPU Duel..."
            elif self._can_confirm_duel():
                self.welcome_sub.text = f"Ally Duel ({names}) — Press A!"
            else:
                self.welcome_sub.text = f"Ally Duel ({names}) — Waiting..."
        self._update_hud_cards()

    def _enter_ally_duel_roulette(self, target_idx: int, participants: list[int]) -> None:
        self.phase = "ALLY_DUEL_ROULETTE"
        self._duel_participants = list(participants)
        self._duel_target_idx = int(target_idx) % 3
        self._duel_cursor_idx = 0
        self._duel_roulette_elapsed = 0.0
        self._duel_step_accum = 0.0
        for i, lbl in enumerate(self._duel_card_labels):
            lbl.text = f"{ROULETTE_GAMES[i % len(ROULETTE_GAMES)][0]}\n(Duel)"
        self._set_welcome_visible(False)
        self._set_player_menu_visible(False)
        self._set_duel_cards_visible(True)
        if self.phase_text:
            self.phase_text.text = "Selecting Duel Minigame..."
        if self.hud_hint:
            self.hud_hint.text = ""

    def _enter_ally_duel_highlight(self, target_idx: int | None = None) -> None:
        if target_idx is not None:
            self._duel_target_idx = int(target_idx) % 3
        self._duel_cursor_idx = self._duel_target_idx
        self._set_duel_cards_visible(True)
        if self._duel_hl is not None and self._duel_cards:
            tgt = self._duel_cards[self._duel_cursor_idx]
            self._duel_hl.x = tgt.x
            self._duel_hl.y = tgt.y
        self.phase = "ALLY_DUEL_HIGHLIGHT"
        self.phase_timer = 3.0
        if self.phase_text:
            duel_title = ROULETTE_GAMES[self._duel_target_idx % len(ROULETTE_GAMES)][0]
            txt = f"{duel_title} (Duel)!"
            if self.phase_text.text != txt:
                self.phase_text.text = txt

    def _enter_mg_highlight(self, target_idx: int | None = None, style: str | None = None) -> None:
        if style in ("FFA", "1v3", "2v2"):
            self._mg_style = str(style)
            self._mg_style_label = "3v1" if self._mg_style == "1v3" else self._mg_style
        if target_idx is not None:
            self._mg_target_idx = int(target_idx) % 3
        self._mg_cursor_idx = self._mg_target_idx
        self._set_duel_cards_visible(True)
        if self._duel_hl is not None and self._duel_cards:
            tgt = self._duel_cards[self._mg_cursor_idx]
            self._duel_hl.x = tgt.x
            self._duel_hl.y = tgt.y
        self.phase = "MG_HIGHLIGHT"
        self.phase_timer = 3.0
        if self.phase_text:
            _pool = self._get_active_mg_pool(self._mg_style)
            mg_title = _pool[self._mg_target_idx % len(_pool)][0]
            txt = f"{mg_title} ({self._get_active_mg_style_label()})!"
            if self.phase_text.text != txt:
                self.phase_text.text = txt

    def _local_has_ally(self) -> bool:
        lp = next((p for p in self.players if p.role == "Human"), None)
        return bool(lp is not None and lp.allies)

    def _set_player_menu_visible(self, show: bool) -> None:
        self._menu_open = show
        if self.player_menu_panel is not None:
            self.player_menu_panel.visible = show
        if self.player_menu_title is not None:
            self.player_menu_title.enabled = show
        if self.menu_roll_btn is not None:
            self.menu_roll_btn.visible = show
        if self.menu_item_btn is not None:
            self.menu_item_btn.visible = show
        show_dice = show and self._local_has_ally()
        if self.menu_dice_btn is not None:
            self.menu_dice_btn.visible = show_dice
        if self.menu_dice_label is not None:
            self.menu_dice_label.enabled = show_dice

    def _enter_pre_welcome_phase(self) -> None:
        self.phase = "PRE_WELCOME"
        self.phase_timer = 1.5
        self._focus_cam_active = False
        self._set_player_menu_visible(False)
        self._set_welcome_visible(False)
        if self.phase_text:
            self.phase_text.text = "Scramble Party"
        if self.hud_hint:
            self.hud_hint.text = ""
        self._update_hud_cards()

    def _enter_welcome_phase(self) -> None:
        self.phase = "WELCOME"
        self._focus_cam_active = False
        self._set_player_menu_visible(False)
        self._set_welcome_visible(True)
        self._welcome_tween_t = 0.0
        self._welcome_tween_active = True
        if self.welcome_box is not None:
            self.welcome_box.y = -0.78
        if self.welcome_title is not None:
            self.welcome_title.y = -0.745
            self.welcome_title.text = "Welcome to Scramble Party!"
        if self.welcome_sub is not None:
            self.welcome_sub.y = -0.815
        if self.phase_text:
            self.phase_text.text = "Scramble Party"
        if self.hud_hint:
            self.hud_hint.text = ""
        self._update_hud_cards()

    def _enter_spawn_drop_phase(self) -> None:
        self.phase = "SPAWN_DROP"
        self._set_welcome_visible(False)
        self._set_player_menu_visible(False)
        self._focus_cam_active = False
        self._spawn_drop_timer = 0.0
        self._spawn_drop_started = False
        if self.phase_text:
            self.phase_text.text = "Scramble Party"
        if self.hud_hint:
            self.hud_hint.text = ""
        self._update_hud_cards()

    def _update_focus_camera(self, dt: float) -> None:
        if self._global_cam_mode == "boss":
            # Centered camera on the boss podium / '!!' boss panel
            target_look = Vec3(0.0, 1.9, 1.2)
            target_pos = Vec3(0.0, 5.8, -5.8)
            k = min(1.0, dt * 4.0)
            cur = Vec3(
                lerp(camera.position.x, target_pos.x, k),
                lerp(camera.position.y, target_pos.y, k),
                lerp(camera.position.z, target_pos.z, k),
            )
            aim_camera_level(cur, target_look)
            return
        if self._global_cam_mode == "duel" and self._duel_node_idx < len(self.nodes):
            dn = self.nodes[self._duel_node_idx]
            target_look = Vec3(dn.x, dn.y + 0.85, dn.z)
            target_pos = Vec3(dn.x, dn.y + 3.1, dn.z - 4.4)
            k = min(1.0, dt * 4.5)
            cur = Vec3(
                lerp(camera.position.x, target_pos.x, k),
                lerp(camera.position.y, target_pos.y, k),
                lerp(camera.position.z, target_pos.z, k),
            )
            aim_camera_level(cur, target_look)
            return
        if self._global_cam_mode == "minigame":
            self._update_play_camera(dt)
            return
        local_p = next((p for p in self.players if p.role == "Human"), None)
        if local_p is None:
            self._update_play_camera(dt)
            return
        if self.phase == "PLAN" and local_p.planned_path and not local_p.path_confirmed:
            tip = self.nodes[local_p.planned_path[-1]]
            fx, fy, fz = tip.x, tip.y, tip.z
        else:
            fx, fy, fz = local_p.toad.x, local_p.toad.y, local_p.toad.z
        target_look = Vec3(fx, fy + 0.85, fz)
        side_sign = -1.0 if fx < 0 else 1.0
        target_pos = Vec3(fx + side_sign * 0.8, fy + 4.3, fz - 6.2)
        k = min(1.0, dt * 4.5)
        cur = Vec3(
            lerp(camera.position.x, target_pos.x, k),
            lerp(camera.position.y, target_pos.y, k),
            lerp(camera.position.z, target_pos.z, k),
        )
        aim_camera_level(cur, target_look)

    def _enter_roll_phase(self) -> None:
        self.phase = "ROLL"
        self._set_welcome_visible(False)
        self._clear_shop_ui()
        self._focus_cam_active = True
        self._menu_cursor_idx = 0
        self._clear_neighbor_highlights()
        if self.phase_text:
            self.phase_text.text = "Choose Roll or Item!"
        if self.hud_hint:
            self.hud_hint.text = "[Up/Down] Select  [A / Enter / Click] Confirm"
        for p in self.players:
            p.toad.root.visible = True
            if p.spawn_jump_active:
                p.spawn_jump_active = False
                p.toad.x, p.toad.y, p.toad.z = p.spawn_land_pos.x, p.spawn_land_pos.y, p.spawn_land_pos.z
                p.toad.play_anim("IdleRest", loop=True, speed=1.0)
            p.rolled = False
            p.roll_value = 0
            p.moves_left = 0
            p.bonus_steps = 0
            p.double_dice_active = False
            p.menu_ready_to_roll = (p.role != "Human")
            p.dice_tossing = False
            p.dice_charging = False
            p.dice_spin_speed = 180.0
            p.dice_vel_y = 0.0
            p.dice_y_off = 1.95
            p.dice_ang_vel = Vec3(210.0, 290.0, 95.0)
            p.dice_bounces = 0
            p.dice_settle_timer = 0.0
            p.finished_move = False
            p.hop_active = False
            p.cpu_roll_delay = random.uniform(0.55, 1.35)
            p.dice_entity.visible = False
            for d_ent in p.ally_dice_entities:
                d_ent.visible = False
            p.dice_label.enabled = False
            p.dice_label.text = "?"
        self._set_player_menu_visible(True)
        local_p = next((p for p in self.players if p.role == "Human"), None)
        if local_p and self.player_menu_title is not None:
            self.player_menu_title.text = f"P{local_p.slot} MENU"
        self._update_hud_cards()

    def _lock_player_roll(self, p: ScramblePlayer, value: int, from_net: bool = False) -> None:
        if p.rolled:
            return
        p.rolled = True
        p.roll_value = max(0, int(value))
        p.moves_left = p.roll_value
        p.dice_label.text = str(p.roll_value)
        p.toad.play_anim("Jump", loop=False, speed=1.4, force_restart=True)
        self._update_hud_cards()
        if not from_net and net_manager.mode == "client":
            net_manager.broadcast_or_send({
                "type": "scramble_roll",
                "slot": p.slot,
                "value": p.roll_value,
            })

    def _clear_path_visuals(self) -> None:
        if self._path_cursor is not None:
            self._path_cursor.visible = False
        for c in self._path_crumbs:
            try:
                destroy(c)
            except Exception:
                pass
        self._path_crumbs.clear()

    def _refresh_path_visuals(self) -> None:
        self._clear_path_visuals()
        if self.phase != "PLAN":
            return
        local_p = next((p for p in self.players if p.role == "Human"), None)
        if local_p is None or local_p.path_confirmed or not local_p.planned_path:
            return
        tip_idx = local_p.planned_path[-1]
        tip = self.nodes[tip_idx]
        if self._path_cursor is not None:
            self._path_cursor.position = Vec3(tip.x, tip.y + 0.11, tip.z)
            self._path_cursor.visible = True
            left = max(0, local_p.roll_value - (len(local_p.planned_path) - 1))
            self._path_cursor.color = (
                color.rgba(*color_rgb(255, 228, 84)) if left == 0
                else color.rgba(*color_rgb(95, 255, 165))
            )
        # Breadcrumb pads along ONLY the local player's planned path
        for nidx in local_p.planned_path[1:]:
            nd = self.nodes[nidx]
            cr = Entity(
                model="quad",
                position=(nd.x, nd.y + 0.09, nd.z),
                rotation_x=90,
                scale=(0.82, 0.82, 1.0),
                color=color.rgba(*color_rgb(255, 232, 92, 175)),
                shader=unlit_shader,
            )
            self._path_crumbs.append(cr)

    def _plan_cpu_path(self, p: ScramblePlayer) -> list[int]:
        path = [p.node_idx]
        steps = max(0, int(p.roll_value))
        for _ in range(steps):
            cur = self.nodes[path[-1]]
            cands = [i for i in cur.neighbors if len(path) < 2 or i != path[-2]]
            if not cands:
                cands = list(cur.neighbors)
            if not cands:
                break
            coin_c = [i for i in cands if self.nodes[i].has_coin and i not in path]
            if coin_c:
                path.append(random.choice(coin_c))
                continue
            spec_c = [i for i in cands if self.nodes[i].kind in ("item", "shop", "boss_panel", "ally")]
            if spec_c:
                path.append(random.choice(spec_c))
                continue
            path.append(random.choice(cands))
        return path

    def _create_ally_dice(self, pos: tuple[float, float, float]) -> Entity:
        root = self.track(Entity(
            position=pos,
            scale=0.29,
            visible=False,
        ))
        # Core cube backing
        Entity(
            parent=root,
            model="cube",
            scale=0.96,
            color=color.rgba(*color_rgb(245, 245, 245)),
            shader=unlit_shader,
        )
        # Smaller 1-and-2-only dice block: 3 faces show 1, 3 faces show 2
        faces_spec = [
            (1, (0.0, 0.0, 0.51), (0.0, 180.0, 0.0)),
            (2, (0.0, 0.0, -0.51), (0.0, 0.0, 0.0)),
            (1, (0.51, 0.0, 0.0), (0.0, -90.0, 0.0)),
            (2, (-0.51, 0.0, 0.0), (0.0, 90.0, 0.0)),
            (1, (0.0, 0.51, 0.0), (90.0, 0.0, 0.0)),
            (2, (0.0, -0.51, 0.0), (-90.0, 0.0, 0.0)),
        ]
        face_ents = []
        for val, fpos, frot in faces_spec:
            fe = Entity(
                parent=root,
                model="quad",
                texture=TEX_ALLY_DIE_FACES[val - 1],
                position=fpos,
                rotation=frot,
                scale=(0.94, 0.94, 1.0),
                shader=unlit_shader,
                double_sided=True,
            )
            fe._face_val = val
            face_ents.append(fe)
        root._face_ents = face_ents
        return root

    def _ensure_player_ally_dice(self, p: ScramblePlayer) -> None:
        while len(p.ally_dice_entities) > len(p.allies):
            d_ent = p.ally_dice_entities.pop()
            try:
                destroy(d_ent)
            except Exception:
                pass
        while len(p.ally_dice_entities) < len(p.allies):
            p.ally_dice_entities.append(self._create_ally_dice((p.toad.x, p.toad.y + 1.5, p.toad.z)))

    def _activate_ally_spaces(self, animate_jump: bool = True) -> None:
        self._ally_active = True
        for nd in self.nodes:
            if nd.kind != "ally":
                continue
            if nd.ally_collected:
                if nd.marker_entity is not None:
                    nd.marker_entity.visible = False
                if nd.tile_entity is not None:
                    nd.tile_entity.visible = True
                if nd.ally_model is not None:
                    try:
                        nd.ally_model.destroy()
                    except Exception:
                        pass
                    nd.ally_model = None
                continue
            if nd.marker_entity is not None:
                nd.marker_entity.visible = True
                nd.marker_entity.color = color.rgba(*color_rgb(255, 145, 32, 185))
            if nd.tile_entity is not None:
                nd.tile_entity.visible = True
            if nd.ally_model is None and nd.ally_name:
                m_path = ALLY_MODEL_MAP.get(nd.ally_name, MODEL_CHARACTERS["BaseToad"])
                start_y = (nd.y + 3.6) if animate_jump else (nd.y + 0.04)
                am = AnimatedToad(
                    m_path,
                    position=(nd.x, start_y, nd.z),
                    target_height=0.92,
                )
                am.rotation_y = TOAD_FACE_YAW_OFFSET + ALLY_YAW_OFFSET.get(nd.ally_name, 0.0)
                if animate_jump:
                    am.play_anim("Jump", loop=False, speed=1.2)
                    nd.ally_jump_active = True
                    nd.ally_jump_t = 0.0
                else:
                    am.play_anim("IdleRest", loop=True, speed=1.0)
                    nd.ally_jump_active = False
                nd.ally_model = am

    def _mark_ally_node_collected(self, nd: GridNode, *, play_sfx: bool = True) -> None:
        was_collected = bool(nd.ally_collected)
        nd.ally_collected = True
        if play_sfx and not was_collected and str(nd.ally_name or "") == "Beh":
            try:
                from ursina import Audio as _UrsinaAudio
                from settings import settings as _settings
                _UrsinaAudio(SFX_BEH_LAUGH, autoplay=True, volume=min(1.0, _settings.sfx_volume * 0.92))
            except Exception:
                pass
        nd.ally_jump_active = False
        if nd.ally_model is not None:
            try:
                nd.ally_model.destroy()
            except Exception:
                pass
            nd.ally_model = None
        if nd.marker_entity is not None:
            nd.marker_entity.visible = False
        if nd.tile_entity is not None:
            nd.tile_entity.visible = True

    def _sync_player_ally_models(self, dt: float) -> None:
        active_keys: set[tuple[int, str]] = set()
        for p in self.players:
            yaw_rad = math.radians(p.toad.rotation_y - TOAD_FACE_YAW_OFFSET)
            back_x = -math.sin(yaw_rad)
            back_z = -math.cos(yaw_rad)
            right_x = math.cos(yaw_rad)
            right_z = -math.sin(yaw_rad)
            equipped_ally = p.active_dice if (p.active_dice != "Standard" and p.active_dice in p.allies) else None
            # Visually offset the base character actor to the trailing ally spot when an ally's dice is equipped,
            # keeping p.toad.x/y/z logical board coordinates unchanged.
            actor = getattr(p.toad, "actor", None)
            if actor is not None and hasattr(actor, "setX") and hasattr(actor, "setZ"):
                if equipped_ally is not None:
                    eq_idx = p.allies.index(equipped_ally)
                    eq_row = (eq_idx // 2) + 1
                    eq_side = -0.52 if (eq_idx % 2 == 0) else 0.52
                    wx_off = back_x * (0.72 * eq_row) + right_x * eq_side
                    wz_off = back_z * (0.72 * eq_row) + right_z * eq_side
                    local_off = p.toad.root.getRelativeVector(scene, Vec3(wx_off, 0.0, wz_off))
                    t_ax, t_az = float(local_off.x), float(local_off.z)
                else:
                    t_ax, t_az = 0.0, 0.0
                swap_spd = min(1.0, dt * 8.0)
                actor.setX(lerp(float(actor.getX()), t_ax, swap_spd))
                actor.setZ(lerp(float(actor.getZ()), t_az, swap_spd))

            for idx, a_name in enumerate(p.allies):
                key = (p.slot, a_name)
                active_keys.add(key)
                if equipped_ally == a_name:
                    tx = p.toad.x
                    tz = p.toad.z
                else:
                    row = (idx // 2) + 1
                    side = -0.52 if (idx % 2 == 0) else 0.52
                    tx = p.toad.x + back_x * (0.72 * row) + right_x * side
                    tz = p.toad.z + back_z * (0.72 * row) + right_z * side
                ty = p.toad.y
                am = self._player_ally_models.get(key)
                if am is None:
                    m_path = ALLY_MODEL_MAP.get(a_name, MODEL_CHARACTERS["BaseToad"])
                    am = AnimatedToad(
                        m_path,
                        position=(tx, ty, tz),
                        target_height=0.84,
                    )
                    am.rotation_y = p.toad.rotation_y + ALLY_YAW_OFFSET.get(a_name, 0.0)
                    am.play_anim("IdleRest", loop=True, speed=1.0)
                    self._player_ally_models[key] = am
                else:
                    dx = tx - am.x
                    dz = tz - am.z
                    dist = math.hypot(dx, dz)
                    spd = min(1.0, dt * 8.0)
                    am.x = lerp(am.x, tx, spd)
                    am.y = lerp(am.y, ty, min(1.0, dt * 10.0))
                    am.z = lerp(am.z, tz, spd)
                    a_yaw_off = ALLY_YAW_OFFSET.get(a_name, 0.0)
                    if p.walking and p.walk_is_jump and am.has_anim("Jump"):
                        am.rotation_y = lerp_angle(am.rotation_y, p.toad.rotation_y + a_yaw_off, min(1.0, dt * 10.0))
                        if am.current_anim != "Jump":
                            am.play_anim("Jump", loop=False, speed=1.18, force_restart=True)
                    elif dist > 0.14:
                        am.rotation_y = lerp_angle(am.rotation_y, math.degrees(math.atan2(dx, dz)) + TOAD_FACE_YAW_OFFSET + a_yaw_off, min(1.0, dt * 10.0))
                        if am.has_anim("Walking"):
                            am.play_anim("Walking", loop=True, speed=1.35)
                        elif am.has_anim("Moving"):
                            am.play_anim("Moving", loop=True, speed=1.25)
                    else:
                        am.rotation_y = lerp_angle(am.rotation_y, p.toad.rotation_y + a_yaw_off, min(1.0, dt * 8.0))
                        if am.has_anim("IdleRest"):
                            am.play_anim("IdleRest", loop=True, speed=1.0)
                        elif am.has_anim("Beh"):
                            am.play_anim("Beh", loop=True, speed=1.0)
                am.update_anim_loop(dt)
        stale = [k for k in self._player_ally_models if k not in active_keys]
        for k in stale:
            try:
                self._player_ally_models[k].destroy()
            except Exception:
                pass
            del self._player_ally_models[k]

    def _clear_dice_menu_ui(self) -> None:
        self._dice_menu_open = False
        for e in ([self._dice_panel, self._dice_title, self._dice_sub] + list(self._dice_row_bgs) + list(self._dice_rows)):
            if e is not None:
                try:
                    destroy(e)
                except Exception:
                    pass
        self._dice_panel = None
        self._dice_title = None
        self._dice_sub = None
        self._dice_row_bgs = []
        self._dice_rows = []
        self._dice_menu_options = []

    def _open_dice_menu(self, p: ScramblePlayer, resume_roll_menu: bool = False) -> None:
        if p is None or not p.allies:
            return
        self._clear_dice_menu_ui()
        self._set_player_menu_visible(False)
        self._dice_menu_open = True
        self._dice_menu_slot = int(p.slot)
        self._dice_menu_resume_menu = bool(resume_roll_menu)
        opts = ["Standard"] + [a for a in p.allies if a in CHARACTER_DICE_FACES]
        for a in p.allies:
            if a not in opts:
                opts.append(a)
        self._dice_menu_options = opts
        self._dice_menu_cursor = opts.index(p.active_dice) if p.active_dice in opts else 0
        self._dice_menu_guard = 0.24

        self._dice_panel = Entity(
            parent=camera.ui, model="quad",
            position=(0.0, 0.02, -0.78),
            scale=(0.74, 0.18 + 0.095 * len(opts)),
            color=color.rgba(*color_rgb(20, 14, 34, 240)),
            shader=unlit_shader,
        )
        top_y = 0.02 + (0.18 + 0.095 * len(opts)) * 0.5 - 0.06
        self._dice_title = Text(
            text="SWITCH CHARACTER / DICE",
            origin=(0, 0), position=(0.0, top_y, -0.80),
            scale=1.22, color=color.rgba(*color_rgb(255, 224, 92)),
            font=FONT_PARTY_CONFETTI,
        )
        self._dice_sub = Text(
            text=f"P{p.slot} — Choose which character's dice block to use",
            origin=(0, 0), position=(0.0, top_y - 0.055, -0.80),
            scale=0.82, color=color.rgba(*color_rgb(220, 220, 240)),
        )
        self._dice_row_bgs = []
        self._dice_rows = []
        start_y = top_y - 0.135
        for i, opt in enumerate(opts):
            ry = start_y - i * 0.095
            is_foc = (i == self._dice_menu_cursor)
            bg = Entity(
                parent=camera.ui, model="quad",
                position=(0.0, ry, -0.79),
                scale=(0.64, 0.075),
                color=color.rgba(*color_rgb(138, 72, 210, 245)) if is_foc else color.rgba(*color_rgb(56, 42, 84, 220)),
                shader=unlit_shader,
                collider="box",
            )
            desc = CHARACTER_DICE_DESC.get(opt, "1 - 2 - 3 - 4 - 5 - 6")
            lbl = "Standard (You)" if opt == "Standard" else opt
            active_mark = "  [EQUIPPED]" if opt == p.active_dice else ""
            txt = Text(
                text=f"{lbl}{active_mark}  |  {desc}",
                origin=(0, 0), position=(0.0, ry, -0.81),
                scale=0.80, color=color.rgba(*color_rgb(255, 240, 140)) if is_foc else color.white,
            )
            self._dice_row_bgs.append(bg)
            self._dice_rows.append(txt)

    def _apply_switch_dice(self, slot: int, dice_name: str, from_net: bool = False) -> None:
        pl = next((x for x in self.players if x.slot == int(slot)), None)
        if pl is None:
            return
        valid = ["Standard"] + list(pl.allies)
        chosen = dice_name if dice_name in valid else "Standard"
        pl.active_dice = chosen
        self._apply_dice_variant(pl.dice_entity, chosen)
        self._update_hud_cards()
        if not from_net:
            if net_manager.mode == "client":
                net_manager.broadcast_or_send({
                    "type": "scramble_switch_dice",
                    "slot": int(slot),
                    "dice": chosen,
                })
            elif net_manager.mode == "host":
                self._broadcast_state()

    def _update_dice_menu_input(self, dt: float) -> bool:
        if not self._dice_menu_open:
            return False
        inp = self.manager.input
        n = len(self._dice_menu_options)
        if n <= 0:
            self._clear_dice_menu_ui()
            return False
        if self._dice_menu_guard > 0.0:
            self._dice_menu_guard = max(0.0, self._dice_menu_guard - dt)
        if inp.axis_pushed_once(1, "Up") or inp.axis_pushed_once(1, "Left"):
            self._dice_menu_cursor = (self._dice_menu_cursor - 1) % n
        elif inp.axis_pushed_once(1, "Down") or inp.axis_pushed_once(1, "Right"):
            self._dice_menu_cursor = (self._dice_menu_cursor + 1) % n

        clicked = None
        mouse_moved = False
        try:
            mv = mouse.velocity
            mouse_moved = (abs(mv[0]) + abs(mv[1])) > 1e-4
        except Exception:
            mouse_moved = False
        for i, bg in enumerate(self._dice_row_bgs):
            if bg.hovered:
                if mouse_moved:
                    self._dice_menu_cursor = i
                if mouse.left and self._dice_menu_guard <= 0.0:
                    self._dice_menu_cursor = i
                    clicked = i
            foc = (i == self._dice_menu_cursor)
            bg.color = color.rgba(*color_rgb(138, 72, 210, 245)) if foc else color.rgba(*color_rgb(56, 42, 84, 220))
            if i < len(self._dice_rows):
                self._dice_rows[i].color = color.rgba(*color_rgb(255, 240, 140)) if foc else color.white

        if self._dice_menu_guard <= 0.0 and inp.button_just_pressed(1, "B"):
            resume = self._dice_menu_resume_menu
            self._clear_dice_menu_ui()
            self._menu_input_guard = 0.30
            if resume and self.phase == "ROLL":
                self._set_player_menu_visible(True)
            return True

        if clicked is None and self._dice_menu_guard <= 0.0 and inp.button_just_pressed(1, "A"):
            clicked = self._dice_menu_cursor

        if clicked is not None:
            chosen = self._dice_menu_options[clicked]
            slot = self._dice_menu_slot
            resume = self._dice_menu_resume_menu
            self._clear_dice_menu_ui()
            self._menu_input_guard = 0.30
            self._apply_switch_dice(slot, chosen, from_net=False)
            disp = "Standard" if chosen == "Standard" else chosen
            self._show_notice(f"P{slot} equipped {disp} Dice!", 1.8, (215, 165, 255))
            if resume and self.phase == "ROLL":
                self._set_player_menu_visible(True)
            return True
        return True

    def _save_board_snapshot(self) -> None:
        setattr(state, "scramble_board_snapshot", {
            "round_num": int(self.round_num),
            "ally_active": bool(self._ally_active),
            "boss_space_cleared": bool(self._boss_space_cleared),
            "chosen_boss_id": str(self._chosen_boss_id),
            "used_boss_ids": list(self._used_boss_ids),
            "collected_allies": [int(n.idx) for n in self.nodes if n.kind == "ally" and n.ally_collected],
            "coins": [int(n.idx) for n in self.nodes if n.kind == "coin" and n.has_coin],
            "players": [
                {
                    "slot": p.slot,
                    "node_idx": p.node_idx,
                    "coins": p.coins,
                    "items": list(p.items),
                    "allies": list(p.allies),
                    "active_dice": str(p.active_dice),
                }
                for p in self.players
            ],
        })

    def _restore_board_snapshot(self, snap: dict[str, Any] | None) -> None:
        if not isinstance(snap, dict):
            return
        self.round_num = int(snap.get("round_num", self.round_num))
        collected_set = set(int(i) for i in snap.get("collected_allies", []))
        for nd in self.nodes:
            if nd.kind == "ally" and nd.idx in collected_set:
                self._mark_ally_node_collected(nd, play_sfx=False)
        self._ally_active = bool(snap.get("ally_active", self._ally_active))
        if isinstance(snap.get("used_boss_ids"), list):
            self._used_boss_ids = [str(x) for x in snap["used_boss_ids"]]
            setattr(state, "scramble_used_boss_ids", list(self._used_boss_ids))
        if snap.get("chosen_boss_id"):
            self._chosen_boss_id = str(snap["chosen_boss_id"])
            setattr(state, "scramble_chosen_boss_id", str(self._chosen_boss_id))
        self._apply_boss_space_visual(bool(snap.get("boss_space_cleared", self._boss_space_cleared)))
        self._refresh_pedestal_boss()
        if self._ally_active:
            self._activate_ally_spaces(animate_jump=False)
        alive_coins = set(int(i) for i in snap.get("coins", []))
        for nd in self.nodes:
            if nd.kind == "coin" and nd.coin_entity is not None:
                has = nd.idx in alive_coins
                nd.has_coin = has
                nd.coin_entity.visible = has
                if nd.coin_shadow is not None:
                    nd.coin_shadow.visible = has
        for pd in snap.get("players", []):
            slot = int(pd.get("slot", 0))
            pl = next((x for x in self.players if x.slot == slot), None)
            if pl is None:
                continue
            pl.node_idx = int(pd.get("node_idx", pl.node_idx))
            pl.coins = int(pd.get("coins", pl.coins))
            pl.items = list(pd.get("items", pl.items))
            pl.allies = list(pd.get("allies", pl.allies))
            ad = str(pd.get("active_dice", pl.active_dice))
            pl.active_dice = ad if (ad == "Standard" or ad in pl.allies) else "Standard"
            self._apply_dice_variant(pl.dice_entity, pl.active_dice)
            pl.spawn_jump_active = False
            pl.toad.root.visible = True
            pl.toad.play_anim("IdleRest", loop=True, speed=1.0)
        self._apply_node_spread()
        self._update_hud_cards()

    def _clear_ally_steal_ui(self) -> None:
        for e in ([self._steal_panel, self._steal_title, self._steal_sub] + list(self._steal_row_bgs) + list(self._steal_rows)):
            if e is not None:
                try:
                    destroy(e)
                except Exception:
                    pass
        self._steal_panel = None
        self._steal_title = None
        self._steal_sub = None
        self._steal_row_bgs.clear()
        self._steal_rows.clear()

    def _enter_ally_steal_phase(self, winner_slot: int) -> None:
        self._clear_ally_steal_ui()
        self.phase = "ALLY_STEAL"
        self._steal_winner_slot = int(winner_slot)
        self._steal_cursor_idx = 0
        self._steal_done_timer = 0.0
        self._global_cam_mode = None
        self._focus_cam_active = True
        self._set_player_menu_visible(False)
        self._set_welcome_visible(False)

        if self._steal_winner_slot <= 0:
            self._show_notice("Ally Duel tied! No ally stolen.", 2.2, (255, 224, 92))
            if self.phase_text:
                self.phase_text.text = "Ally Duel — Tie!"
            self.phase = "ALLY_STEAL_DONE"
            self._steal_done_timer = 2.0
            return
        winner = next((p for p in self.players if p.slot == self._steal_winner_slot), None)
        if winner is not None:
            nd = self.nodes[winner.node_idx]
            camera.position = Vec3(nd.x, nd.y + 4.4, nd.z - 6.6)
            camera.look_at(Vec3(nd.x, nd.y + 0.8, nd.z))

        # Gather all allies owned by players other than the winner
        self._steal_options = []
        for pl in self.players:
            if pl.slot == self._steal_winner_slot:
                continue
            for ally_name in pl.allies:
                self._steal_options.append((pl.slot, ally_name))

        if not self._steal_options:
            self._show_notice(f"P{self._steal_winner_slot} won the duel, but no allies to steal!", 2.0, (255, 224, 92))
            self.phase = "ALLY_STEAL_DONE"
            self._steal_done_timer = 1.9
            return

        if self.phase_text:
            self.phase_text.text = f"P{self._steal_winner_slot} Steals an Ally!"

        is_local_winner = (winner is not None and winner.role == "Human")
        if self.hud_hint:
            self.hud_hint.text = "[Up/Down] Select  [A / Enter / Click] Steal" if is_local_winner else f"Waiting for P{self._steal_winner_slot}..."

        panel_h = max(0.32, 0.18 + 0.095 * len(self._steal_options))
        self._steal_panel = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_SCRAMBLE_TEXTBOX,
            position=(0.0, 0.0, -0.5),
            scale=(0.86, panel_h),
            shader=unlit_shader,
        ))
        self._steal_title = self.track(Text(
            text=f"P{self._steal_winner_slot} WON! PICK AN ALLY TO STEAL",
            origin=(0, 0),
            position=(0.0, panel_h * 0.5 - 0.055, -0.55),
            scale=1.08,
            color=color.rgba(*color_rgb(255, 226, 86)),
            font=FONT_PARTY_CONFETTI,
        ))
        top_y = panel_h * 0.5 - 0.135
        for i, (owner_slot, ally_name) in enumerate(self._steal_options):
            owner_p = next((p for p in self.players if p.slot == owner_slot), None)
            tag = "YOU" if (owner_p and owner_p.role == "Human") else ("NET" if (owner_p and owner_p.role == "Remote") else "CPU")
            ry = top_y - i * 0.088
            bg = self.track(Entity(
                parent=camera.ui,
                model="quad",
                position=(0.0, ry, -0.52),
                scale=(0.74, 0.072),
                color=color.rgba(*color_rgb(255, 165, 45, 210)) if i == 0 else color.rgba(*color_rgb(30, 36, 52, 190)),
                shader=unlit_shader,
                collider="box",
            ))
            lbl = self.track(Text(
                text=f"P{owner_slot} ({tag})   —   {ally_name}",
                origin=(0, 0),
                position=(0.0, ry, -0.56),
                scale=1.0,
                color=color.rgba(*color_rgb(255, 255, 255)),
                font=FONT_PARTY_CONFETTI,
            ))
            self._steal_row_bgs.append(bg)
            self._steal_rows.append(lbl)
        self._steal_sub = self.track(Text(
            text="Choose an ally above!" if is_local_winner else f"P{self._steal_winner_slot} is choosing...",
            origin=(0, 0),
            position=(0.0, -panel_h * 0.5 + 0.045, -0.55),
            scale=0.82,
            color=color.rgba(*color_rgb(225, 232, 245)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._steal_done_timer = 1.6  # Used as CPU think timer when winner is CPU

    def _clear_shop_ui(self) -> None:
        for e in ([self._shop_panel, self._shop_title, self._shop_info, self._shop_sub] + list(self._shop_row_bgs) + list(self._shop_rows)):
            if e is not None:
                try:
                    destroy(e)
                except Exception:
                    pass
        self._shop_panel = None
        self._shop_title = None
        self._shop_info = None
        self._shop_sub = None
        self._shop_row_bgs.clear()
        self._shop_rows.clear()

    def _enter_shop_menu(self, slot: int) -> None:
        self._clear_shop_ui()
        self.phase = "SHOP_MENU"
        self._shop_active_slot = int(slot)
        self._shop_cursor_idx = 0
        self._set_player_menu_visible(False)
        self._set_welcome_visible(False)

        shopper = next((p for p in self.players if p.slot == self._shop_active_slot), None)
        if shopper is not None:
            nd = self.nodes[shopper.node_idx]
            camera.position = Vec3(nd.x, nd.y + 4.0, nd.z - 6.0)
            camera.look_at(Vec3(nd.x, nd.y + 0.85, nd.z))

        is_local = (shopper is not None and shopper.role == "Human")
        coins = shopper.coins if shopper else 0
        n_items = len(shopper.items) if shopper else 0
        if self.phase_text:
            self.phase_text.text = f"P{self._shop_active_slot} Item Shop"
        if self.hud_hint:
            self.hud_hint.text = "[Up/Down] Select  [A / Enter / Click] Confirm" if is_local else f"P{self._shop_active_slot} is shopping..."

        # Positioned to the RIGHT of the player so the character stays clearly visible
        px = 0.42
        panel_w, panel_h = 0.50, 0.48
        self._shop_panel = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_SCRAMBLE_TEXTBOX,
            position=(px, 0.0, -0.5),
            scale=(panel_w, panel_h),
            shader=unlit_shader,
        ))
        self._shop_title = self.track(Text(
            text="ITEM SHOP",
            origin=(0, 0),
            position=(px, 0.165, -0.55),
            scale=1.18,
            color=color.rgba(*color_rgb(255, 226, 86)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._shop_info = self.track(Text(
            text=f"Coins: {coins}   Items: {n_items}/{MAX_ITEMS}",
            origin=(0, 0),
            position=(px, 0.105, -0.55),
            scale=0.80,
            color=color.rgba(*color_rgb(215, 232, 255)),
            font=FONT_PARTY_CONFETTI,
        ))
        options = [
            "Mushroom   —   3C",
            "Double Dice   —   5C",
            "Leave Shop",
        ]
        for i, txt in enumerate(options):
            ry = 0.025 - i * 0.095
            bg = self.track(Entity(
                parent=camera.ui,
                model="quad",
                position=(px, ry, -0.52),
                scale=(0.42, 0.074),
                color=color.rgba(*color_rgb(255, 165, 45, 220)) if i == 0 else color.rgba(*color_rgb(30, 36, 52, 195)),
                shader=unlit_shader,
                collider="box",
            ))
            lbl = self.track(Text(
                text=txt,
                origin=(0, 0),
                position=(px, ry, -0.56),
                scale=0.92,
                color=color.rgba(*color_rgb(255, 255, 255)),
                font=FONT_PARTY_CONFETTI,
            ))
            self._shop_row_bgs.append(bg)
            self._shop_rows.append(lbl)
        self._shop_sub = self.track(Text(
            text="Pick an item!" if is_local else f"Waiting for P{self._shop_active_slot}...",
            origin=(0, 0),
            position=(px, -0.20, -0.55),
            scale=0.72,
            color=color.rgba(*color_rgb(225, 232, 245)),
            font=FONT_PARTY_CONFETTI,
        ))

    def _finish_shop_player(self) -> None:
        self._clear_shop_ui()
        if self._shop_queue and net_manager.mode != "client":
            nxt_slot = self._shop_queue.pop(0)
            self._enter_shop_menu(nxt_slot)
            if net_manager.mode == "host":
                net_manager.broadcast_or_send({
                    "type": "scramble_phase",
                    "phase": "SHOP_MENU",
                    "slot": nxt_slot,
                })
                self._broadcast_state()
        elif net_manager.mode != "client":
            self.phase = "RESOLVE_SPACES"
            self._resolve_step = 1
            self._resolve_timer = 0.25
            if net_manager.mode == "host":
                self._broadcast_state()

    def _process_shop_action(self, slot: int, action: str, from_net: bool = False) -> None:
        shopper = next((p for p in self.players if p.slot == int(slot)), None)
        if shopper is None:
            self._finish_shop_player()
            return
        if action == "leave":
            self._show_notice(f"P{slot} left the shop.", 1.2, (220, 230, 245))
            self._finish_shop_player()
            return
        cost = 3 if action == "mushroom" else (5 if action == "double_dice" else 0)
        item_name = "Mushroom" if action == "mushroom" else "Double Dice"
        if len(shopper.items) >= MAX_ITEMS:
            if not from_net:
                self._show_notice(f"Items full! ({MAX_ITEMS}/{MAX_ITEMS})", 1.3, (255, 165, 100))
            if self._shop_sub is not None:
                self._shop_sub.text = f"Items full ({MAX_ITEMS}/{MAX_ITEMS})!"
            return
        if shopper.coins < cost:
            if not from_net:
                self._show_notice("Not enough coins!", 1.3, (255, 145, 110))
            if self._shop_sub is not None:
                self._shop_sub.text = "Not enough coins!"
            return
        shopper.coins -= cost
        shopper.items.append(item_name)
        self._update_hud_cards()
        self._show_notice(f"P{slot} bought {item_name}! (-{cost}C)", 1.6, (130, 225, 255))
        if net_manager.mode == "host":
            self._broadcast_state()
        self._finish_shop_player()

    def _enter_mg_roulette(self, target_idx: int, style: str) -> None:
        self.phase = "MG_ROULETTE"
        self._mg_style = str(style) if style in ("FFA", "1v3", "2v2") else "FFA"
        self._mg_style_label = "3v1" if self._mg_style == "1v3" else self._mg_style
        self._mg_target_idx = int(target_idx) % 3
        self._mg_cursor_idx = 0
        self._mg_roulette_elapsed = 0.0
        self._mg_step_accum = 0.0
        self._set_welcome_visible(False)
        self._set_player_menu_visible(False)
        self._clear_shop_ui()
        self._set_duel_cards_visible(True)
        _pool = self._get_active_mg_pool(self._mg_style)
        for i, lbl in enumerate(self._duel_card_labels):
            lbl.text = f"{_pool[i % len(_pool)][0]}\n({self._get_active_mg_style_label()})"
        if self.phase_text:
            self.phase_text.text = f"Round {self.round_num} Minigame! ({self._mg_style_label})"
        if self.hud_hint:
            self.hud_hint.text = ""

    def _execute_ally_steal(self, winner_slot: int, victim_slot: int, ally_name: str, from_net: bool = False) -> None:
        winner = next((p for p in self.players if p.slot == int(winner_slot)), None)
        victim = next((p for p in self.players if p.slot == int(victim_slot)), None)
        if victim is not None and ally_name in victim.allies:
            victim.allies.remove(ally_name)
            if victim.active_dice == ally_name:
                victim.active_dice = "Standard"
        if winner is not None and ally_name not in winner.allies:
            winner.allies.append(ally_name)
        self._clear_ally_steal_ui()
        self._update_hud_cards()
        self._show_notice(f"P{winner_slot} stole {ally_name} from P{victim_slot}!", 2.2, (255, 200, 72))
        self.phase = "ALLY_STEAL_DONE"
        self._steal_done_timer = 2.0
        if not from_net and net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "scramble_phase",
                "phase": "ALLY_STEAL_DONE",
                "winner_slot": int(winner_slot),
                "victim_slot": int(victim_slot),
                "ally": str(ally_name),
            })
            self._broadcast_state()

    def _enter_plan_phase(self) -> None:
        self.phase = "PLAN"
        self._set_player_menu_visible(False)
        self._set_welcome_visible(False)
        self._clear_neighbor_highlights()
        self._global_cam_mode = None
        self._focus_cam_active = True
        if self._own_roll_text is not None:
            self._own_roll_text.enabled = False
        for p in self.players:
            p.dice_entity.visible = False
            for d_ent in p.ally_dice_entities:
                d_ent.visible = False
            p.dice_label.enabled = False
            p.planned_path = [p.node_idx]
            p.path_confirmed = False
            p.walk_queue.clear()
            p.walking = False
            p.finished_move = False
            p.toad.play_anim("IdleRest", loop=True, speed=1.0)
            if p.role == "CPU" and net_manager.mode != "client":
                p.planned_path = self._plan_cpu_path(p)
                p.path_confirmed = True
        if self.phase_text:
            local_p = next((p for p in self.players if p.role == "Human"), None)
            rem = local_p.roll_value if local_p else 0
            self.phase_text.text = "Rolled 0! Press A to Stay" if rem == 0 else f"Plan Your Path ({rem} left)"
        if self.hud_hint:
            self.hud_hint.text = "[WASD/Arrows] Move Cursor (back to undo)  [A] Confirm when 0 left"
        self._refresh_path_visuals()
        self._update_hud_cards()

    def _enter_walk_phase(self, paths_by_slot: dict[int, list[int]] | None = None) -> None:
        self.phase = "WALK"
        self._clear_path_visuals()
        self._clear_neighbor_highlights()
        if self.phase_text:
            self.phase_text.text = "Moving!"
        if self.hud_hint:
            self.hud_hint.text = ""
        for p in self.players:
            if paths_by_slot and p.slot in paths_by_slot:
                p.planned_path = [int(x) for x in paths_by_slot[p.slot]]
            p.walk_queue = list(p.planned_path[1:]) if len(p.planned_path) > 1 else []
            p.walking = False
            p.finished_move = (len(p.walk_queue) == 0)
            if p.walk_queue:
                self._start_next_walk_step(p)
        self._update_hud_cards()

    def _start_next_walk_step(self, p: ScramblePlayer) -> None:
        if not p.walk_queue:
            p.walking = False
            p.finished_move = True
            p.toad.play_anim("IdleRest", loop=True, speed=1.0)
            return
        cur = self.nodes[p.node_idx]
        nxt_idx = p.walk_queue.pop(0)
        nxt = self.nodes[nxt_idx]
        p.walk_start = Vec3(p.toad.x, p.toad.y, p.toad.z)
        p.walk_end = Vec3(nxt.x, nxt.y + 0.14, nxt.z)
        wide_jump = math.hypot(nxt.x - cur.x, nxt.z - cur.z) > 2.8
        p.walk_is_jump = (abs(nxt.y - cur.y) > 0.22) or wide_jump
        p.walk_dur = 0.46 if wide_jump else (0.36 if p.walk_is_jump else 0.30)
        p.walk_t = 0.0
        p.walking = True
        p.node_idx = nxt_idx
        dx = nxt.x - cur.x
        dz = nxt.z - cur.z
        if abs(dx) + abs(dz) > 0.01:
            p.toad.rotation_y = math.degrees(math.atan2(dx, dz)) + TOAD_FACE_YAW_OFFSET
        if p.walk_is_jump:
            p.toad.play_anim("Jump", loop=False, speed=1.18, force_restart=True)
        else:
            p.toad.play_anim("Walking", loop=True, speed=1.35)

    def _enter_move_phase(self) -> None:
        self._enter_plan_phase()

    def _step_player_to_node(self, p: ScramblePlayer, target_idx: int, from_net: bool = False) -> None:
        if p.hop_active or p.moves_left <= 0:
            return
        cur = self.nodes[p.node_idx]
        if target_idx not in cur.neighbors:
            return
        nxt = self.nodes[target_idx]
        if nxt.blocked:
            return
        prev_idx = p.node_idx
        p.node_idx = target_idx
        ox, oz = self._node_spread_offset(p.slot, target_idx)
        sx, sz = p.toad.x, p.toad.z
        ex, ez = nxt.x + ox, nxt.z + oz
        # Lock hop height ONCE at takeoff so the jump curve is 100% smooth (never jitters mid-air)
        arc_h = 0.85
        seg_x, seg_z = ex - sx, ez - sz
        seg_len2 = seg_x * seg_x + seg_z * seg_z
        for other in self.players:
            if other.slot == p.slot or other.spawn_jump_active:
                continue
            if not getattr(other.toad.root, "visible", True):
                continue
            same_tile = other.node_idx in (target_idx, prev_idx)
            if seg_len2 > 1e-4:
                u = max(0.0, min(1.0, ((other.toad.x - sx) * seg_x + (other.toad.z - sz) * seg_z) / seg_len2))
                cx_p = sx + seg_x * u
                cz_p = sz + seg_z * u
                near_path = math.hypot(other.toad.x - cx_p, other.toad.z - cz_p) < 1.10
            else:
                near_path = False
            if same_tile or near_path:
                # Deterministic clearance when two players hop across each other at the same time
                if other.hop_active and p.slot < other.slot:
                    arc_h = max(arc_h, 1.40)
                else:
                    arc_h = max(arc_h, 2.35)
                break
        p.hop_active = True
        p.hop_t = 0.0
        p.hop_arc_h = arc_h
        p.hop_start = Vec3(sx, cur.y + 0.26, sz)
        p.hop_end = Vec3(ex, nxt.y + 0.26, ez)
        p.moves_left = max(0, p.moves_left - 1)
        dx = nxt.x - cur.x
        dz = nxt.z - cur.z
        if abs(dx) + abs(dz) > 0.01:
            p.toad.rotation_y = math.degrees(math.atan2(dx, dz)) + TOAD_FACE_YAW_OFFSET
        p.toad.play_anim("Jump", loop=False, speed=1.6)
        self._clear_neighbor_highlights()
        self._update_hud_cards()
        if not from_net and net_manager.mode == "client":
            net_manager.broadcast_or_send({
                "type": "scramble_move",
                "slot": p.slot,
                "node_idx": target_idx,
                "moves_left": p.moves_left,
            })

    def _on_player_landed(self, p: ScramblePlayer) -> None:
        nd = self.nodes[p.node_idx]
        # Collect coin whenever passing or landing on a coin space
        if nd.has_coin and nd.coin_entity is not None:
            nd.has_coin = False
            nd.coin_entity.visible = False
            if nd.coin_shadow is not None:
                nd.coin_shadow.visible = False
            p.coins += 1
            if p.role == "Human":
                self._show_notice("+1 Coin!", 1.1, (255, 224, 92))
        # Collect active ally immediately when passing or landing on an ally space
        if nd.kind == "ally" and self._ally_active and not nd.ally_collected:
            got = nd.ally_name or "Beh"
            if got not in p.allies:
                p.allies.append(got)
            self._mark_ally_node_collected(nd)
            self._show_notice(f"P{p.slot} recruited {got}!", 1.8, (255, 185, 92))
            self._update_hud_cards()
            if p.role == "Human":
                self._open_dice_menu(p, resume_roll_menu=False)
            if net_manager.mode == "host":
                self._broadcast_state()
        if p.moves_left == 0 and not p.finished_move:
            p.finished_move = True
            p.toad.play_anim("IdleRest", loop=True, speed=1.0)
            if nd.kind == "item":
                if len(p.items) < MAX_ITEMS:
                    picked = random.choice(["Mushroom", "Double Dice"])
                    p.items.append(picked)
                    self._show_notice(f"P{p.slot} got {picked}!", 1.8, (255, 232, 110))
                else:
                    self._show_notice(f"P{p.slot}'s items are full ({MAX_ITEMS}/{MAX_ITEMS})!", 1.6, (255, 190, 110))
            elif nd.kind == "shop" and p.role == "CPU":
                if len(p.items) < MAX_ITEMS:
                    if p.coins >= 5:
                        p.coins -= 5
                        p.items.append("Double Dice")
                        self._show_notice(f"P{p.slot} bought Double Dice! (-5C)", 1.8, (130, 225, 255))
                    elif p.coins >= 3:
                        p.coins -= 3
                        p.items.append("Mushroom")
                        self._show_notice(f"P{p.slot} bought Mushroom! (-3C)", 1.8, (130, 225, 255))
            elif nd.kind == "ally" and self._ally_active and not nd.ally_collected:
                got = nd.ally_name or "Beh"
                if got not in p.allies:
                    p.allies.append(got)
                self._mark_ally_node_collected(nd)
                self._show_notice(f"P{p.slot} recruited {got}!", 2.2, (255, 185, 92))
            elif nd.kind == "boss_panel" and not self._boss_space_cleared:
                self._global_cam_mode = "boss"
                self._boss_cam_timer = 2.8
                self._show_notice("Time to fight the boss!", 2.8, (255, 200, 82))
        self._apply_node_spread()
        self._update_hud_cards()

    def _advance_next_round(self) -> None:
        self.round_num += 1
        # Activate ally markers & jump allies onto their spawns after Round 1
        if self.round_num >= 2 and not self._ally_active:
            self._activate_ally_spaces(animate_jump=True)
            self._show_notice("Ally spaces are now active!", 2.2, (255, 178, 84))
        # Respawn coins at the start of every other round
        if self.round_num % 2 == 1:
            for nd in self.nodes:
                if nd.kind == "coin" and nd.coin_entity is not None:
                    nd.has_coin = True
                    nd.coin_entity.visible = True
                    if nd.coin_shadow is not None:
                        nd.coin_shadow.visible = True
            self._show_notice("Coins respawned!", 1.8, (255, 224, 92))
        self._enter_roll_phase()

    def _broadcast_state(self) -> None:
        if net_manager.mode != "host":
            return
        net_manager.broadcast_or_send({
            "type": "scramble_state",
            "phase": self.phase,
            "round": self.round_num,
            "intro_elapsed": round(self.intro_elapsed, 3),
            "ally_active": self._ally_active,
            "boss_space_cleared": bool(self._boss_space_cleared),
            "chosen_boss_id": str(self._chosen_boss_id),
            "used_boss_ids": list(self._used_boss_ids),
            "bosses_total": int(self.bosses_total),
            "bosses_defeated": int(self.bosses_defeated),
            "lighting_preset": "coast_sunset",
            "duel_target_idx": int(self._duel_target_idx),
            "mg_target_idx": int(self._mg_target_idx),
            "mg_style": str(self._mg_style),
            "mg_1v3_solo_slot": int(getattr(state, "mg_1v3_solo_slot", 1)),
            "mg_2v2_team_a": list(getattr(state, "mg_2v2_team_a", [1, 2])),
            "collected_allies": [int(n.idx) for n in self.nodes if n.kind == "ally" and n.ally_collected],
            "coins": [int(n.idx) for n in self.nodes if n.kind == "coin" and n.has_coin],
            "players": [
                {
                    "slot": p.slot,
                    "node_idx": p.node_idx,
                    "coins": p.coins,
                    "items": p.items,
                    "allies": p.allies,
                    "active_dice": str(p.active_dice),
                    "rolled": p.rolled,
                    "roll_value": p.roll_value,
                    "moves_left": p.moves_left,
                    "finished_move": p.finished_move,
                }
                for p in self.players
            ],
        })

    def _set_hud_cards_visible(self, visible: bool) -> None:
        for t in getattr(self, "hud_cards", []):
            if t is not None:
                try:
                    t.enabled = bool(visible)
                except Exception:
                    pass

    def _show_game_over_textbox(self) -> None:
        self.phase = "GAME_OVER_MSG"
        self._set_hud_cards_visible(True)
        for e in (self._game_over_bg, self._game_over_txt, self._game_over_hint):
            if e is not None:
                try:
                    destroy(e)
                except Exception:
                    pass
        self._game_over_bg = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_SCRAMBLE_TEXTBOX,
            position=(0.0, -0.30, -0.78),
            scale=(1.28, 0.25),
            shader=unlit_shader,
        ))
        self._game_over_txt = self.track(Text(
            text="The game is over! Let's check the results!",
            origin=(0, 0),
            position=(0.0, -0.275, -0.80),
            scale=1.08,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        hint = "[A / Enter / Click] Continue" if net_manager.mode != "client" else "Waiting for host..."
        self._game_over_hint = self.track(Text(
            text=hint,
            origin=(0, 0),
            position=(0.0, -0.365, -0.80),
            scale=0.72,
            color=color.rgba(*color_rgb(255, 224, 120)),
        ))

    def _enter_game_over_msg(self) -> None:
        # Zoom the camera smoothly back onto the player/board BEFORE showing per-player HUD and the textbox
        self.phase = "GAME_OVER_CAM"
        self._game_over_cam_t = 0.0
        self._global_cam_mode = None
        self._focus_cam_active = True
        self._set_player_menu_visible(False)
        self._clear_dice_menu_ui()
        self._set_hud_cards_visible(False)

    def _finish_to_winner_results(self) -> None:
        final_players = [
            {
                "slot": int(p.slot),
                "char_key": str(p.char_key),
                "role": str(p.role),
                "coins": int(p.coins),
                "stars": int(getattr(p, "stars", 0)),
                "allies": list(p.allies),
            }
            for p in self.players
        ]
        timers = [
            round(random.uniform(2.0, 5.0), 2),
            round(random.uniform(2.0, 5.0), 2),
            round(random.uniform(3.0, 6.0), 2),
        ]
        state.scramble_final_results = final_players
        state.scramble_result_timers = timers
        if net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "scramble_game_over",
                "players": final_players,
                "timers": timers,
            })
        self.manager.change_scene("WinnerStarResults")

    def _apply_net_state(self, msg: dict[str, Any]) -> None:
        h_phase = msg.get("phase")
        self.round_num = int(msg.get("round", self.round_num))
        if h_phase == "INTRO":
            self.intro_elapsed = float(msg.get("intro_elapsed", self.intro_elapsed))
        if "collected_allies" in msg:
            collected_set = set(int(i) for i in msg["collected_allies"])
            for nd in self.nodes:
                if nd.kind == "ally" and nd.idx in collected_set and not nd.ally_collected:
                    self._mark_ally_node_collected(nd)
        if isinstance(msg.get("used_boss_ids"), list):
            self._used_boss_ids = [str(x) for x in msg["used_boss_ids"]]
            setattr(state, "scramble_used_boss_ids", list(self._used_boss_ids))
        if msg.get("chosen_boss_id"):
            new_bid = str(msg["chosen_boss_id"])
            if new_bid != self._chosen_boss_id or self._pedestal_boss_model is None:
                self._chosen_boss_id = new_bid
                setattr(state, "scramble_chosen_boss_id", new_bid)
                self._refresh_pedestal_boss()
        if "boss_space_cleared" in msg:
            self._apply_boss_space_visual(bool(msg.get("boss_space_cleared")))
        if "bosses_total" in msg:
            self.bosses_total = max(1, int(msg["bosses_total"]))
            state.scramble_bosses_total = self.bosses_total
        if "bosses_defeated" in msg:
            self.bosses_defeated = int(msg["bosses_defeated"])
            state.scramble_bosses_defeated = self.bosses_defeated
        if "lighting_preset" in msg:
            lp = str(msg["lighting_preset"])
            if getattr(self, "_lighting_preset", "coast_sunset") != lp:
                from lighting import clear_scene_lighting
                clear_scene_lighting(self.lights)
                self._lighting_preset = lp
                self.lights = setup_scene_lighting(lp)
        if msg.get("ally_active") and not self._ally_active:
            self._activate_ally_spaces(animate_jump=True)
        if "coins" in msg:
            alive_coins = set(int(i) for i in msg["coins"])
            for nd in self.nodes:
                if nd.kind == "coin" and nd.coin_entity is not None:
                    has = nd.idx in alive_coins
                    nd.has_coin = has
                    nd.coin_entity.visible = has
        if h_phase and h_phase != self.phase:
            if h_phase == "PRE_WELCOME":
                self._enter_pre_welcome_phase()
            elif h_phase == "WELCOME":
                self._enter_welcome_phase()
            elif h_phase == "SPAWN_DROP":
                self._enter_spawn_drop_phase()
            elif h_phase == "ROLL":
                self._enter_roll_phase()
            elif h_phase == "PLAN" and self.phase not in ("PLAN", "WALK"):
                self._enter_plan_phase()
            elif h_phase == "ALLY_DUEL_HIGHLIGHT":
                self._enter_ally_duel_highlight(msg.get("duel_target_idx"))
            elif h_phase == "MG_HIGHLIGHT":
                if "mg_1v3_solo_slot" in msg:
                    state.mg_1v3_solo_slot = max(1, min(4, int(msg.get("mg_1v3_solo_slot", 1))))
                if isinstance(msg.get("mg_2v2_team_a"), list) and len(msg.get("mg_2v2_team_a")) == 2:
                    state.mg_2v2_team_a = [int(x) for x in msg.get("mg_2v2_team_a")]
                self._enter_mg_highlight(msg.get("mg_target_idx"), msg.get("mg_style"))
            elif h_phase == "ALLY_DUEL_FADE_OUT":
                self.phase = "ALLY_DUEL_FADE_OUT"
                self._duel_fade_t = 0.0
                if self._duel_fade is not None:
                    self._duel_fade.visible = True
                    self._duel_fade.alpha = 0.0
            elif h_phase == "MG_FADE_OUT":
                if "mg_1v3_solo_slot" in msg:
                    state.mg_1v3_solo_slot = max(1, min(4, int(msg.get("mg_1v3_solo_slot", 1))))
                if isinstance(msg.get("mg_2v2_team_a"), list) and len(msg.get("mg_2v2_team_a")) == 2:
                    state.mg_2v2_team_a = [int(x) for x in msg.get("mg_2v2_team_a")]
                self.phase = "MG_FADE_OUT"
                self._mg_fade_t = 0.0
                if self._duel_fade is not None:
                    self._duel_fade.visible = True
                    self._duel_fade.alpha = 0.0
            elif h_phase in ("GAME_OVER_CAM", "GAME_OVER_MSG"):
                if self.phase not in ("GAME_OVER_CAM", "GAME_OVER_MSG"):
                    self._enter_game_over_msg()
            else:
                self.phase = h_phase

        for pd in msg.get("players", []):
            slot = int(pd.get("slot", 0))
            pl = next((x for x in self.players if x.slot == slot), None)
            if pl is None:
                continue
            pl.coins = int(pd.get("coins", pl.coins))
            pl.items = list(pd.get("items", pl.items))
            pl.allies = list(pd.get("allies", pl.allies))
            ad = str(pd.get("active_dice", pl.active_dice))
            pl.active_dice = ad if (ad == "Standard" or ad in pl.allies) else "Standard"
            self._apply_dice_variant(pl.dice_entity, pl.active_dice)
            if pl.role != "Human":
                if pd.get("rolled") and not pl.rolled:
                    self._lock_player_roll(pl, int(pd.get("roll_value", 1)), from_net=True)
                if self.phase not in ("PLAN", "WALK", "SHOP_MENU", "ALLY_DUEL_INTRO", "ALLY_DUEL_ROULETTE", "ALLY_DUEL_HIGHLIGHT", "ALLY_STEAL", "ALLY_STEAL_DONE", "MG_ROULETTE", "MG_HIGHLIGHT", "MG_FADE_OUT"):
                    target_idx = int(pd.get("node_idx", pl.node_idx))
                    if target_idx != pl.node_idx and not pl.walking:
                        pl.node_idx = target_idx
                        self._apply_node_spread()
                pl.moves_left = int(pd.get("moves_left", pl.moves_left))
                pl.finished_move = bool(pd.get("finished_move", pl.finished_move))
        self._update_hud_cards()

    # ------------------------------------------------------------------
    # Update Loop
    # ------------------------------------------------------------------
    def _poll_network(self) -> bool:
        if net_manager.mode not in ("host", "client"):
            return False
        for m in net_manager.poll_messages():
            mt = m.get("type")
            if mt == "exit_lobby" or (mt == "phase" and m.get("phase") == "EXIT_LOBBY"):
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")
                return True
            if mt == "phase" and m.get("phase") == "EXIT":
                state.skip_title_to_lobby = True
                self.manager.change_scene("TitletoGame")
                return True
            if mt == "scramble_phase" and net_manager.mode == "client":
                ph = m.get("phase")
                if ph == "PRE_WELCOME":
                    self._enter_pre_welcome_phase()
                elif ph == "WELCOME":
                    self._enter_welcome_phase()
                elif ph == "SPAWN_DROP":
                    self._enter_spawn_drop_phase()
                elif ph == "ROLL":
                    self._enter_roll_phase()
                elif ph == "MOVE" or ph == "PLAN":
                    self._enter_plan_phase()
                elif ph == "WALK":
                    pm = {int(k): v for k, v in m.get("paths", {}).items()}
                    self._enter_walk_phase(pm)
                elif ph == "BOSS_CAM":
                    self._clear_shop_ui()
                    self._global_cam_mode = "boss"
                    self._boss_cam_timer = 2.8
                    self._show_notice("Time to fight the boss!", 2.8, (255, 200, 82))
                elif ph == "ALLY_DUEL_INTRO":
                    self._clear_shop_ui()
                    self._enter_ally_duel_intro(
                        [int(x) for x in m.get("participants", [])],
                        int(m.get("node_idx", 0)),
                    )
                elif ph == "ALLY_DUEL_ROULETTE":
                    self._enter_ally_duel_roulette(
                        int(m.get("target_idx", 0)),
                        [int(x) for x in m.get("participants", [])],
                    )
                elif ph == "SHOP_MENU":
                    self._enter_shop_menu(int(m.get("slot", 1)))
                elif ph == "BOSS_INTRO":
                    if m.get("boss_id"):
                        self._chosen_boss_id = str(m["boss_id"])
                    self._enter_boss_intro()
                elif ph == "BOSS_FADE_OUT":
                    if m.get("boss_id"):
                        self._chosen_boss_id = str(m["boss_id"])
                    self._start_boss_fade()
                elif ph == "MG_ROULETTE":
                    self._clear_shop_ui()
                    self._enter_mg_roulette(
                        int(m.get("target_idx", 0)),
                        str(m.get("style", "FFA")),
                    )
                elif ph == "ALLY_DUEL_HIGHLIGHT":
                    self._enter_ally_duel_highlight(int(m.get("target_idx", self._duel_target_idx)))
                elif ph == "MG_HIGHLIGHT":
                    self._enter_mg_highlight(
                        int(m.get("target_idx", self._mg_target_idx)),
                        str(m.get("style", self._mg_style)),
                    )
                elif ph == "ALLY_DUEL_FADE_OUT":
                    self.phase = "ALLY_DUEL_FADE_OUT"
                    self._duel_fade_t = 0.0
                    if self._duel_fade is not None:
                        self._duel_fade.visible = True
                        self._duel_fade.alpha = 0.0
                elif ph == "MG_FADE_OUT":
                    self.phase = "MG_FADE_OUT"
                    self._mg_fade_t = 0.0
                    if self._duel_fade is not None:
                        self._duel_fade.visible = True
                        self._duel_fade.alpha = 0.0
                elif ph == "ALLY_STEAL_DONE":
                    self._execute_ally_steal(
                        int(m.get("winner_slot", 1)),
                        int(m.get("victim_slot", 1)),
                        str(m.get("ally", "")),
                        from_net=True,
                    )
            elif mt == "scramble_game_over" and net_manager.mode == "client":
                state.scramble_final_results = list(m.get("players", []) or [])
                state.scramble_result_timers = list(m.get("timers", []) or [])
                self.manager.change_scene("WinnerStarResults")
                return
            elif mt == "scramble_state" and net_manager.mode == "client":
                self._apply_net_state(m)
            elif mt == "scramble_phase" and m.get("phase") == "ALLY_DUEL_ROULETTE" and net_manager.mode == "host":
                self._enter_ally_duel_roulette(
                    int(m.get("target_idx", 0)),
                    [int(x) for x in m.get("participants", [])],
                )
            elif mt == "scramble_roll" and net_manager.mode == "host":
                slot = int(m.get("slot", 0))
                val = int(m.get("value", 1))
                pl = next((x for x in self.players if x.slot == slot), None)
                if pl is not None and not pl.rolled:
                    self._lock_player_roll(pl, val, from_net=True)
            elif mt == "scramble_phase" and m.get("phase") == "ALLY_DUEL_CONFIRM" and net_manager.mode == "host":
                self._duel_confirmed_slots.add(int(m.get("slot", 0)))
                needed = set(self._duel_human_slots())
                if needed and needed.issubset(self._duel_confirmed_slots):
                    chosen = random.randint(0, 2)
                    self._enter_ally_duel_roulette(chosen, self._duel_participants)
                    net_manager.broadcast_or_send({
                        "type": "scramble_phase",
                        "phase": "ALLY_DUEL_ROULETTE",
                        "target_idx": chosen,
                        "participants": self._duel_participants,
                    })
            elif mt == "scramble_phase" and m.get("phase") == "SHOP_ACTION" and net_manager.mode == "host":
                self._process_shop_action(
                    int(m.get("slot", 1)),
                    str(m.get("action", "leave")),
                    from_net=True,
                )
            elif mt == "scramble_phase" and m.get("phase") == "ALLY_STEAL_REQ" and net_manager.mode == "host":
                self._execute_ally_steal(
                    int(m.get("winner_slot", 1)),
                    int(m.get("victim_slot", 1)),
                    str(m.get("ally", "")),
                    from_net=False,
                )
            elif mt == "scramble_switch_dice" and net_manager.mode == "host":
                self._apply_switch_dice(
                    int(m.get("slot", 1)),
                    str(m.get("dice", "Standard")),
                    from_net=False,
                )
            elif mt == "scramble_move" and net_manager.mode == "host":
                slot = int(m.get("slot", 0))
                pl = next((x for x in self.players if x.slot == slot), None)
                if pl is not None and "path" in m:
                    pl.planned_path = [int(x) for x in m["path"]]
                    pl.path_confirmed = True
        return False

    def _pick_cpu_neighbor(self, p: ScramblePlayer) -> int | None:
        cur = self.nodes[p.node_idx]
        if not cur.neighbors:
            return None
        coin_n = [i for i in cur.neighbors if self.nodes[i].has_coin]
        if coin_n:
            return random.choice(coin_n)
        item_n = [i for i in cur.neighbors if self.nodes[i].kind in ("item", "shop", "boss_panel")]
        if item_n:
            return random.choice(item_n)
        return random.choice(cur.neighbors)

    def _handle_human_move_input(self, p: ScramblePlayer) -> None:
        if p.hop_active or p.moves_left <= 0:
            return
        inp = self.manager.input
        dx = 0.0
        dz = 0.0
        if inp.axis_pushed_once(1, "Left"):
            dx = -1.0
        elif inp.axis_pushed_once(1, "Right"):
            dx = 1.0
        elif inp.axis_pushed_once(1, "Up"):
            dz = 1.0
        elif inp.axis_pushed_once(1, "Down"):
            dz = -1.0
        if dx == 0.0 and dz == 0.0:
            return
        cur = self.nodes[p.node_idx]
        best_idx = None
        best_dot = 0.25
        for nidx in cur.neighbors:
            nb = self.nodes[nidx]
            vx = nb.x - cur.x
            vz = nb.z - cur.z
            mag = math.hypot(vx, vz)
            if mag < 0.01:
                continue
            dot = (vx / mag) * dx + (vz / mag) * dz
            if dot > best_dot:
                best_dot = dot
                best_idx = nidx
        if best_idx is not None:
            self._step_player_to_node(p, best_idx)

    def _ally_dice_anchor(self, p: ScramblePlayer, ai: int, nd: BoardNode) -> tuple[float, float, float]:
        # When an ally's dice is equipped, that ally stands at the front/center under the main dice block
        # and the base character actor is offset to the trailing slot — place the small 1-2 dice over the
        # non-active character standing in that trailing slot so the two dice blocks never overlap.
        a_name = p.allies[ai]
        if p.active_dice != "Standard" and p.active_dice == a_name:
            actor = getattr(p.toad, "actor", None)
            if actor is not None and hasattr(actor, "getPos"):
                wp = actor.getPos(scene)
                return float(wp.x), nd.y, float(wp.z)
            yaw_rad = math.radians(p.toad.rotation_y - TOAD_FACE_YAW_OFFSET)
            back_x, back_z = -math.sin(yaw_rad), -math.cos(yaw_rad)
            right_x, right_z = math.cos(yaw_rad), -math.sin(yaw_rad)
            row = (ai // 2) + 1
            side = -0.52 if (ai % 2 == 0) else 0.52
            return (
                p.toad.x + back_x * (0.72 * row) + right_x * side,
                nd.y,
                p.toad.z + back_z * (0.72 * row) + right_z * side,
            )
        am = self._player_ally_models.get((p.slot, a_name))
        if am is not None:
            return am.x, am.y, am.z
        return (p.toad.x + (0.65 if ai % 2 == 0 else -0.65)), nd.y, (p.toad.z - 0.55)

    def _update_dice_positions(self, dt: float) -> None:
        for p in self.players:
            # Visual dice rolling is strictly local so other players can't see your roll
            if p.role != "Human" or not p.dice_entity.visible:
                continue
            nd = self.nodes[p.node_idx]
            if not p.rolled and not p.dice_tossing:
                # Idle float + spin (faster while holding A / Space / Enter / Mouse)
                bob = math.sin(time.time() * 4.5) * 0.10
                p.dice_entity.position = Vec3(p.toad.x, nd.y + 2.05 + bob, p.toad.z)
                p.dice_entity.rotation_y += p.dice_spin_speed * 1.15 * dt
                p.dice_entity.rotation_x += p.dice_spin_speed * 0.72 * dt
                p.dice_entity.rotation_z += p.dice_spin_speed * 0.35 * dt
                for ai, d_ent in enumerate(p.ally_dice_entities):
                    if ai < len(p.allies):
                        ax, base_y, az = self._ally_dice_anchor(p, ai, nd)
                        ay = base_y + 1.48 + math.sin(time.time() * 5.2 + ai) * 0.08
                        d_ent.position = Vec3(ax, ay, az)
                        d_ent.rotation_y += p.dice_spin_speed * 1.35 * dt
                        d_ent.rotation_x += p.dice_spin_speed * 0.85 * dt
            elif p.dice_tossing and not p.rolled:
                # Physics toss: gravity, bounce above player, angular damping until settled
                p.dice_vel_y -= 18.0 * dt
                p.dice_y_off += p.dice_vel_y * dt
                floor_off = 1.65
                if p.dice_y_off <= floor_off:
                    p.dice_y_off = floor_off
                    if abs(p.dice_vel_y) > 2.0 and p.dice_bounces < 2:
                        p.dice_vel_y = -p.dice_vel_y * 0.48
                        p.dice_bounces += 1
                        p.dice_ang_vel *= 0.55
                    else:
                        p.dice_vel_y = 0.0
                        p.dice_ang_vel *= max(0.0, 1.0 - dt * 5.0)
                        p.dice_settle_timer += dt
                else:
                    p.dice_ang_vel *= max(0.0, 1.0 - dt * 0.85)
                p.dice_entity.position = Vec3(p.toad.x, nd.y + p.dice_y_off, p.toad.z)
                p.dice_entity.rotation_x += p.dice_ang_vel.x * dt
                p.dice_entity.rotation_y += p.dice_ang_vel.y * dt
                p.dice_entity.rotation_z += p.dice_ang_vel.z * dt
                for ai, d_ent in enumerate(p.ally_dice_entities):
                    if ai < len(p.allies):
                        ax, base_y, az = self._ally_dice_anchor(p, ai, nd)
                        d_ent.position = Vec3(ax, base_y + max(1.30, p.dice_y_off - 0.42), az)
                        d_ent.rotation_x += p.dice_ang_vel.x * 1.12 * dt
                        d_ent.rotation_y += p.dice_ang_vel.y * 1.12 * dt
                if p.dice_settle_timer >= 0.35:
                    p.dice_tossing = False
                    # Detect exact face pointing highest in world Y and snap it cleanly flat on top
                    main_val = self._dice_top_face_value(p.dice_entity)
                    self._snap_dice_face_up(p.dice_entity, main_val)
                    faces = CHARACTER_DICE_FACES.get(p.active_dice, (1, 2, 3, 4, 5, 6))
                    base_val = faces[max(0, min(len(faces) - 1, int(main_val) - 1))]
                    if p.double_dice_active:
                        base_val += random.choice(faces)
                    ally_rolls = []
                    for ai, d_ent in enumerate(p.ally_dice_entities):
                        if ai < len(p.allies):
                            av = self._dice_top_face_value(d_ent)
                            av = 1 if av <= 1 else 2
                            self._snap_dice_face_up(d_ent, av)
                            ally_rolls.append(av)
                    val = base_val + sum(ally_rolls) + p.bonus_steps
                    self._lock_player_roll(p, val)
                    if self._own_roll_text is not None:
                        if ally_rolls:
                            bonus_str = "+".join(str(a) for a in ally_rolls)
                            self._own_roll_text.text = f"Rolled {base_val} + {bonus_str} = {val}!"
                        else:
                            self._own_roll_text.text = f"Rolled {val}!"
                        self._own_roll_text.enabled = True
                    if self.phase_text:
                        self.phase_text.text = "Waiting for other players..."
                    if self.hud_hint:
                        self.hud_hint.text = "Hold tight while everyone finishes rolling!"
            else:
                p.dice_entity.position = Vec3(p.toad.x, nd.y + 1.85, p.toad.z)

    def update(self, dt: float) -> None:
        super().update(dt)
        if self.manager.current is not self:
            return
        dt = min(dt, 0.05)

        if self._poll_network():
            return

        if self.phase == "GAME_OVER_CAM":
            self._game_over_cam_t += dt
            self._update_focus_camera(dt)
            if self._game_over_cam_t >= 1.25:
                self._show_game_over_textbox()
            return
        if self.phase == "GAME_OVER_MSG":
            self._update_focus_camera(dt)
            if net_manager.mode != "client" and (
                self.manager.input.button_just_pressed(1, "A")
                or mouse.left
            ):
                self._finish_to_winner_results()
            return
        if self._menu_input_guard > 0.0:
            self._menu_input_guard = max(0.0, self._menu_input_guard - dt)
        dice_menu_handled = False
        if self._dice_menu_open:
            dice_menu_handled = self._update_dice_menu_input(dt)

        # Scroll anime water smoothly
        if self.water_entity is not None:
            try:
                if not self.water_entity.isEmpty():
                    self._water_uv[0] = (self._water_uv[0] + 0.055 * dt) % 1.0
                    self._water_uv[1] = (self._water_uv[1] + 0.025 * dt) % 1.0
                    self.water_entity.texture_offset = (self._water_uv[0], self._water_uv[1])
            except Exception:
                self.water_entity = None

        if self._scramble_skybox is not None:
            self._sky_rot_t += dt
            self._scramble_skybox.rotation_y = (self._sky_rot_t * 3.0) % 360.0

        if self.players and self.phase not in ("GAME_OVER",):
            self._leader_crowns.update(
                [
                    (
                        pl.slot,
                        pl.toad.root,
                        1.28,
                        (int(getattr(pl, "stars", 0)) + pl.coins // 10, int(pl.coins)),
                    )
                    for pl in self.players
                ],
                dt,
            )
        else:
            self._leader_crowns.hide_all()

        # Spin floating coins smoothly & animate active ally spawn jump-ins
        if self._pedestal_boss_model is not None:
            self._pedestal_boss_model.update_anim_loop(dt)
        self._coin_spin += dt * 135.0
        for nd in self.nodes:
            if nd.has_coin and nd.coin_entity is not None:
                nd.coin_entity.rotation_y = self._coin_spin
            if nd.ally_model is not None and not nd.ally_collected:
                if nd.ally_jump_active:
                    nd.ally_jump_t += dt
                    u = min(1.0, nd.ally_jump_t / 0.55)
                    nd.ally_model.x = nd.x
                    nd.ally_model.z = nd.z
                    nd.ally_model.y = lerp(nd.y + 3.6, nd.y + 0.04, u * u)
                    if u >= 1.0:
                        nd.ally_jump_active = False
                        nd.ally_model.y = nd.y + 0.04
                        nd.ally_model.play_anim("IdleRest", loop=True, speed=1.0)
                nd.ally_model.update_anim_loop(dt)

        # Follow-player ally models
        self._sync_player_ally_models(dt)

        # Sync grounded blob shadows under players & following allies
        if not hasattr(self, '_actor_shadows'):
            self._actor_shadows = {}
        for p in self.players:
            sh = self._actor_shadows.get(('p', p.slot))
            if sh is None:
                sh = self.track(create_blob_shadow(position=(p.toad.x, p.toad.y + 0.03, p.toad.z), scale=0.88, alpha=0.72))
                self._actor_shadows[('p', p.slot)] = sh
            gy = self._sample_board_y(p.toad.x, p.toad.z)
            sh.x = p.toad.x
            sh.z = p.toad.z
            sh.y = gy + 0.272
            h = max(0.0, p.toad.y - (gy + 0.14))
            s = max(0.32, 0.88 - h * 0.16)
            sh.scale = (s, s, 1.0)
        for key, am in self._player_ally_models.items():
            sh = self._actor_shadows.get(('a', key))
            if sh is None:
                sh = self.track(create_blob_shadow(position=(am.x, am.y + 0.03, am.z), scale=0.68, alpha=0.62))
                self._actor_shadows[('a', key)] = sh
            gy = self._sample_board_y(am.x, am.z)
            sh.x = am.x
            sh.z = am.z
            sh.y = gy + 0.270
            sh.visible = True

        # Notice timer
        if self._notice_timer > 0.0:
            self._notice_timer -= dt
            if self._notice_timer <= 0.0 and self.notice_text is not None:
                self.notice_text.enabled = False

        # Idle/hop/spawn-jump animations for all players
        for p in self.players:
            p.toad.update_anim_loop(dt)
            if p.spawn_jump_active:
                p.spawn_jump_t += dt
                if p.spawn_jump_t >= 0.0:
                    dur = 0.52
                    u = min(1.0, p.spawn_jump_t / dur)
                    # Bouncy drop from high above onto the corner spawn pad
                    y_drop = lerp(p.spawn_land_pos.y + 3.8, p.spawn_land_pos.y, u * u)
                    p.toad.x, p.toad.y, p.toad.z = p.spawn_land_pos.x, y_drop, p.spawn_land_pos.z
                    if u >= 1.0:
                        p.spawn_jump_active = False
                        p.toad.x, p.toad.y, p.toad.z = p.spawn_land_pos.x, p.spawn_land_pos.y, p.spawn_land_pos.z
                        p.toad.play_anim("IdleRest", loop=True, speed=1.0)
            if p.walking:
                p.walk_t = min(1.0, p.walk_t + dt / p.walk_dur)
                t = p.walk_t
                arc = math.sin(t * math.pi) * (0.95 if p.walk_is_jump else 0.0)
                p.toad.x = lerp(p.walk_start.x, p.walk_end.x, t)
                p.toad.y = lerp(p.walk_start.y, p.walk_end.y, t) + arc
                p.toad.z = lerp(p.walk_start.z, p.walk_end.z, t)
                if p.walk_t >= 1.0:
                    p.toad.x, p.toad.y, p.toad.z = p.walk_end.x, p.walk_end.y, p.walk_end.z
                    # Collect coin along the walked path immediately
                    nd_cur = self.nodes[p.node_idx]
                    if nd_cur.has_coin and nd_cur.coin_entity is not None:
                        nd_cur.has_coin = False
                        nd_cur.coin_entity.visible = False
                        if nd_cur.coin_shadow is not None:
                            nd_cur.coin_shadow.visible = False
                        p.coins += 1
                        if p.role == "Human":
                            self._show_notice("+1 Coin!", 0.9, (255, 224, 92))
                        self._update_hud_cards()
                    # Collect active ally immediately when passing by an ally space
                    if nd_cur.kind == "ally" and self._ally_active and not nd_cur.ally_collected:
                        got = nd_cur.ally_name or "Beh"
                        if got not in p.allies:
                            p.allies.append(got)
                        self._mark_ally_node_collected(nd_cur)
                        self._show_notice(f"P{p.slot} recruited {got}!", 1.8, (255, 185, 92))
                        self._update_hud_cards()
                        if p.role == "Human":
                            self._open_dice_menu(p, resume_roll_menu=False)
                        if net_manager.mode == "host":
                            self._broadcast_state()
                    self._start_next_walk_step(p)
            if p.hop_active:
                p.hop_t = min(1.0, p.hop_t + dt / HOP_DURATION)
                t = p.hop_t
                # Smooth, locked parabolic hop — zero jitter, zero shoving!
                arc = math.sin(t * math.pi) * p.hop_arc_h
                p.toad.x = lerp(p.hop_start.x, p.hop_end.x, t)
                p.toad.y = lerp(p.hop_start.y, p.hop_end.y, t) + arc
                p.toad.z = lerp(p.hop_start.z, p.hop_end.z, t)
                if p.hop_t >= 1.0:
                    p.hop_active = False
                    p.toad.x, p.toad.y, p.toad.z = p.hop_end.x, p.hop_end.y, p.hop_end.z
                    self._on_player_landed(p)
                    if p.role == "Human" and p.moves_left > 0:
                        self._refresh_neighbor_highlights()
        # Gently glide standing players toward their clean tile spread offset (never shoves or jitters)
        spread_blend = min(1.0, dt * 8.5)
        for p in self.players:
            if p.hop_active or p.spawn_jump_active:
                continue
            nd = self.nodes[p.node_idx]
            ox, oz = self._node_spread_offset(p.slot, p.node_idx)
            tx, ty, tz = nd.x + ox, nd.y + 0.26, nd.z + oz
            p.toad.x = lerp(p.toad.x, tx, spread_blend)
            p.toad.y = lerp(p.toad.y, ty, spread_blend)
            p.toad.z = lerp(p.toad.z, tz, spread_blend)

        # Exit Lobby button (multiplayer)
        if self.exit_lobby_btn is not None:
            mul = 1.08 if self.exit_lobby_btn.hovered else 1.0
            self.exit_lobby_btn.scale_x = lerp(self.exit_lobby_btn.scale_x, self._exit_lobby_base_scale[0] * mul, min(1.0, dt * 14))
            self.exit_lobby_btn.scale_y = lerp(self.exit_lobby_btn.scale_y, self._exit_lobby_base_scale[1] * mul, min(1.0, dt * 14))
            if self.exit_lobby_btn.hovered and mouse.left:
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "exit_lobby"})
                    time.sleep(0.05)
                state.skip_title_to_lobby = False
                net_manager.reset()
                self.manager.change_scene("TitletoGame")
                return

        # Escape / Start / Back is now handled by the global PauseMenuPreset (no instant exit).

        # Phase state machine
        inp = self.manager.input
        if self.phase == "INTRO":
            self.intro_elapsed += dt
            self._apply_intro_camera(self.intro_elapsed)
            if self.phase_text:
                self.phase_text.text = "Scramble Party — Board Flyover"
            if self.hud_hint:
                self.hud_hint.text = "[Space / Enter / A] Skip Intro" if net_manager.mode != "client" else "Watching Board Intro..."
            skip = (
                net_manager.mode != "client"
                and (inp.button_just_released(1, "A") or (mouse.left and (self.exit_lobby_btn is None or not self.exit_lobby_btn.hovered)))
            )
            if (self.intro_elapsed >= INTRO_DURATION or skip) and net_manager.mode != "client":
                self._enter_pre_welcome_phase()
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "scramble_phase", "phase": "PRE_WELCOME"})
                    self._broadcast_state()

        elif self.phase == "PRE_WELCOME":
            self._update_play_camera(dt)
            if net_manager.mode != "client":
                self.phase_timer -= dt
                if self.phase_timer <= 0.0:
                    self._enter_welcome_phase()
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "scramble_phase", "phase": "WELCOME"})
                        self._broadcast_state()

        elif self.phase == "WELCOME":
            self._update_play_camera(dt)
            if self._welcome_tween_active:
                self._welcome_tween_t = min(1.0, self._welcome_tween_t + dt / 0.45)
                u = self._welcome_tween_t
                # Smooth ease-out cubic slide up
                e = 1.0 - (1.0 - u) ** 3
                if self.welcome_box is not None:
                    self.welcome_box.y = lerp(-0.78, -0.30, e)
                if self.welcome_title is not None:
                    self.welcome_title.y = lerp(-0.745, -0.265, e)
                if self.welcome_sub is not None:
                    self.welcome_sub.y = lerp(-0.815, -0.335, e)
                if u >= 1.0:
                    self._welcome_tween_active = False
            start_pressed = (
                not self._welcome_tween_active
                and net_manager.mode != "client"
                and (inp.button_just_released(1, "A") or (mouse.left and (self.exit_lobby_btn is None or not self.exit_lobby_btn.hovered)))
            )
            if start_pressed:
                self._enter_spawn_drop_phase()
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({"type": "scramble_phase", "phase": "SPAWN_DROP"})
                    self._broadcast_state()

        elif self.phase == "SPAWN_DROP":
            self._spawn_drop_timer += dt
            if self._spawn_drop_started:
                self._update_focus_camera(dt)
            else:
                self._update_play_camera(dt)
            if not self._spawn_drop_started and self._spawn_drop_timer >= 1.0:
                self._spawn_drop_started = True
                for p in self.players:
                    p.toad.root.visible = True
                    p.spawn_jump_active = True
                    p.spawn_jump_t = -p.spawn_jump_delay
                    p.toad.x, p.toad.y, p.toad.z = p.spawn_land_pos.x, p.spawn_land_pos.y + 3.8, p.spawn_land_pos.z
                    p.toad.play_anim("Jump", loop=False, speed=1.2)
            # After all players have jumped in and landed cleanly, assign camera & open ROLL/ITEM menu
            if self._spawn_drop_started and net_manager.mode != "client":
                if all(not p.spawn_jump_active for p in self.players) and self._spawn_drop_timer >= 2.05:
                    self._enter_roll_phase()
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "scramble_phase", "phase": "ROLL"})
                        self._broadcast_state()

        elif self.phase == "ROLL":
            if self._focus_cam_active:
                self._update_focus_camera(dt)
            else:
                self._update_play_camera(dt)
            self._update_dice_positions(dt)
            local_p = next((p for p in self.players if p.role == "Human"), None)
            if (not self._dice_menu_open) and local_p is not None and not local_p.rolled and self._menu_open:
                has_dice_opt = bool(local_p.allies)
                n_opts = 3 if has_dice_opt else 2
                if self._menu_cursor_idx >= n_opts:
                    self._menu_cursor_idx = n_opts - 1
                if inp.axis_pushed_once(1, "Up") or inp.axis_pushed_once(1, "Left"):
                    self._menu_cursor_idx = (self._menu_cursor_idx - 1) % n_opts
                elif inp.axis_pushed_once(1, "Down") or inp.axis_pushed_once(1, "Right"):
                    self._menu_cursor_idx = (self._menu_cursor_idx + 1) % n_opts

                clicked_opt = None
                if self.menu_roll_btn is not None and self.menu_roll_btn.hovered:
                    self._menu_cursor_idx = 0
                    if mouse.left:
                        clicked_opt = 0
                elif self.menu_item_btn is not None and self.menu_item_btn.hovered:
                    self._menu_cursor_idx = 1
                    if mouse.left:
                        clicked_opt = 1
                elif has_dice_opt and self.menu_dice_btn is not None and self.menu_dice_btn.hovered:
                    self._menu_cursor_idx = 2
                    if mouse.left and self._menu_input_guard <= 0.0 and not dice_menu_handled:
                        clicked_opt = 2

                btn_list = [
                    (self.menu_roll_btn, self._menu_roll_base_scale),
                    (self.menu_item_btn, self._menu_item_base_scale),
                ]
                if has_dice_opt:
                    btn_list.append((self.menu_dice_btn, self._menu_dice_base_scale))
                for idx_b, (btn, base_s) in enumerate(btn_list):
                    if btn is None:
                        continue
                    foc = (idx_b == self._menu_cursor_idx)
                    mul = 1.10 if foc else 0.94
                    btn.scale_x = lerp(btn.scale_x, base_s[0] * mul, min(1.0, dt * 14))
                    btn.scale_y = lerp(btn.scale_y, base_s[1] * mul, min(1.0, dt * 14))
                    shade = 1.0 if foc else 0.72
                    btn.color = color.rgba(shade, shade, shade, 1.0)
                if self.menu_dice_label is not None and has_dice_opt:
                    self.menu_dice_label.color = color.rgba(*color_rgb(255, 240, 140)) if self._menu_cursor_idx == 2 else color.white

                if self._menu_input_guard > 0.0 or dice_menu_handled:
                    clicked_opt = None
                elif clicked_opt is None and inp.button_just_released(1, "A"):
                    clicked_opt = self._menu_cursor_idx

                if clicked_opt == 0:
                    # Select ROLL -> close mini menu, pop out floating dice block
                    self._set_player_menu_visible(False)
                    local_p.menu_ready_to_roll = True
                    self._apply_dice_variant(local_p.dice_entity, local_p.active_dice)
                    local_p.dice_entity.visible = True
                    self._ensure_player_ally_dice(local_p)
                    for d_ent in local_p.ally_dice_entities:
                        d_ent.visible = True
                    local_p.dice_label.enabled = False
                    local_p.dice_label.text = "?"
                    if self.phase_text:
                        self.phase_text.text = "Hold to Spin, Release to Roll!"
                    if self.hud_hint:
                        self.hud_hint.text = "Hold [A / Space / Click] to spin faster!"
                elif clicked_opt == 1:
                    # Select ITEM -> use held item if available
                    if not local_p.items:
                        self._show_notice("No items yet!", 1.4, (255, 200, 120))
                    else:
                        item = local_p.items.pop(0)
                        if item == "Double Dice":
                            local_p.double_dice_active = True
                            self._show_notice("Double Dice active! (1-12)", 1.8, (130, 255, 175))
                        elif item == "Mushroom":
                            local_p.bonus_steps += 3
                            self._show_notice("Mushroom active! (+3 steps)", 1.8, (130, 255, 175))
                        else:
                            self._show_notice(f"Used {item}!", 1.6, (130, 255, 175))
                        self._update_hud_cards()
                elif clicked_opt == 2 and has_dice_opt:
                    self._open_dice_menu(local_p, resume_roll_menu=True)
            else:
                for p in self.players:
                    if p.rolled:
                        continue
                    if p.role == "Human" and p.menu_ready_to_roll and not p.dice_tossing:
                        holding = (
                            inp.button_pressed(1, "A")
                            or (mouse.left and (self.exit_lobby_btn is None or not self.exit_lobby_btn.hovered))
                        )
                        if holding:
                            p.dice_charging = True
                            p.dice_spin_speed = min(980.0, p.dice_spin_speed + 680.0 * dt)
                            if self.hud_hint:
                                self.hud_hint.text = "Release [A / Space / Click] to toss the dice!"
                        elif p.dice_charging and not holding:
                            p.dice_charging = False
                            p.dice_tossing = True
                            p.dice_y_off = 2.05
                            p.dice_vel_y = 6.2 + (p.dice_spin_speed / 980.0) * 2.2
                            p.dice_bounces = 0
                            p.dice_settle_timer = 0.0
                            spd = p.dice_spin_speed
                            p.dice_ang_vel = Vec3(spd * 0.95, spd * 1.15, spd * 0.65)
                            p.toad.play_anim("Jump", loop=False, speed=1.4, force_restart=True)
                            if self.hud_hint:
                                self.hud_hint.text = "Rolling..."
                    elif p.role == "CPU" and net_manager.mode != "client":
                        p.cpu_roll_delay -= dt
                        if p.cpu_roll_delay <= 0.0:
                            self._lock_player_roll(p, random.choice(CHARACTER_DICE_FACES.get(p.active_dice, (1, 2, 3, 4, 5, 6))) + sum(random.randint(1, 2) for _ in p.allies))
            # Also let CPUs roll while local player is still browsing their menu
            if self._menu_open and net_manager.mode != "client":
                for p in self.players:
                    if not p.rolled and p.role == "CPU":
                        p.cpu_roll_delay -= dt
                        if p.cpu_roll_delay <= 0.0:
                            self._lock_player_roll(p, random.choice(CHARACTER_DICE_FACES.get(p.active_dice, (1, 2, 3, 4, 5, 6))) + sum(random.randint(1, 2) for _ in p.allies))
            if net_manager.mode != "client" and all(p.rolled for p in self.players):
                self.phase = "ROLL_REVEAL"
                self.phase_timer = ROLL_REVEAL_DELAY

        elif self.phase == "ROLL_REVEAL":
            self._update_focus_camera(dt)
            self._update_dice_positions(dt)
            if net_manager.mode != "client":
                self.phase_timer -= dt
                if self.phase_timer <= 0.0:
                    self._enter_move_phase()
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "scramble_phase", "phase": "MOVE"})
                        self._broadcast_state()

        elif self.phase == "PLAN":
            self._update_focus_camera(dt)
            local_p = next((p for p in self.players if p.role == "Human"), None)
            if local_p is not None and not local_p.path_confirmed:
                dx, dz = 0.0, 0.0
                if inp.axis_pushed_once(1, "Left"):
                    dx = -1.0
                elif inp.axis_pushed_once(1, "Right"):
                    dx = 1.0
                elif inp.axis_pushed_once(1, "Up"):
                    dz = 1.0
                elif inp.axis_pushed_once(1, "Down"):
                    dz = -1.0
                if dx != 0.0 or dz != 0.0:
                    cur_idx = local_p.planned_path[-1]
                    cur_nd = self.nodes[cur_idx]
                    best_idx, best_dot = None, 0.25
                    for nidx in cur_nd.neighbors:
                        nb = self.nodes[nidx]
                        vx, vz = nb.x - cur_nd.x, nb.z - cur_nd.z
                        mag = math.hypot(vx, vz)
                        if mag < 0.01:
                            continue
                        dot = (vx / mag) * dx + (vz / mag) * dz
                        if dot > best_dot:
                            best_dot = dot
                            best_idx = nidx
                    if best_idx is not None:
                        # Stepping back onto previous node undoes the last step!
                        if len(local_p.planned_path) >= 2 and best_idx == local_p.planned_path[-2]:
                            local_p.planned_path.pop()
                            self._refresh_path_visuals()
                        elif (len(local_p.planned_path) - 1) < local_p.roll_value:
                            local_p.planned_path.append(best_idx)
                            self._refresh_path_visuals()
                        left = max(0, local_p.roll_value - (len(local_p.planned_path) - 1))
                        if self.phase_text:
                            self.phase_text.text = (
                                "Path Complete! Press A to Confirm!" if left == 0
                                else f"Plan Your Path ({left} left)"
                            )
                left = max(0, local_p.roll_value - (len(local_p.planned_path) - 1))
                if left == 0 and (
                    inp.button_just_released(1, "A")
                    or (mouse.left and (self.exit_lobby_btn is None or not self.exit_lobby_btn.hovered))
                ):
                    local_p.path_confirmed = True
                    self._clear_path_visuals()
                    if self.phase_text:
                        self.phase_text.text = "Waiting for other players..."
                    if self.hud_hint:
                        self.hud_hint.text = ""
                    if net_manager.mode == "client":
                        net_manager.broadcast_or_send({
                            "type": "scramble_move",
                            "slot": local_p.slot,
                            "path": list(local_p.planned_path),
                        })
            if net_manager.mode != "client" and all(p.path_confirmed for p in self.players):
                paths_map = {p.slot: list(p.planned_path) for p in self.players}
                self._enter_walk_phase(paths_map)
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({
                        "type": "scramble_phase",
                        "phase": "WALK",
                        "paths": {str(k): v for k, v in paths_map.items()},
                    })
                    self._broadcast_state()

        elif self.phase == "WALK":
            self._update_focus_camera(dt)
            if (not self._dice_menu_open) and all(p.finished_move and not p.walking for p in self.players):
                self._apply_node_spread()
                if net_manager.mode != "client":
                    self.phase = "RESOLVE_SPACES"
                    self._resolve_step = 0
                    self._resolve_timer = 0.0

        elif self.phase == "RESOLVE_SPACES":
            if self._boss_cam_timer > 0.0:
                self._boss_cam_timer -= dt
                if self._boss_cam_timer <= 0.0 and self._global_cam_mode == "boss":
                    self._global_cam_mode = None
            self._update_focus_camera(dt)
            if net_manager.mode != "client" and not self._dice_menu_open:
                self._resolve_timer -= dt
                if self._resolve_timer <= 0.0:
                    if self._resolve_step == 0:
                        # 1. Resolve Shop / Item spaces FIRST (max 3 items per player!)
                        any_ev = False
                        self._shop_queue = []
                        for pl in self.players:
                            nd = self.nodes[pl.node_idx]
                            if nd.kind == "item":
                                if len(pl.items) < MAX_ITEMS:
                                    got = random.choice(["Mushroom", "Double Dice"])
                                    pl.items.append(got)
                                    self._show_notice(f"P{pl.slot} got {got}!", 1.4, (255, 232, 110))
                                    any_ev = True
                                else:
                                    self._show_notice(f"P{pl.slot}'s items are full ({MAX_ITEMS}/{MAX_ITEMS})!", 1.3, (255, 190, 110))
                                    any_ev = True
                            elif nd.kind == "shop" or (nd.kind == "ally" and (not self._ally_active or nd.ally_collected)):
                                if pl.role in ("Human", "Remote"):
                                    self._shop_queue.append(pl.slot)
                                elif len(pl.items) < MAX_ITEMS:
                                    if pl.coins >= 5:
                                        pl.coins -= 5
                                        pl.items.append("Double Dice")
                                        self._show_notice(f"P{pl.slot} bought Double Dice!", 1.4, (130, 225, 255))
                                        any_ev = True
                                    elif pl.coins >= 3:
                                        pl.coins -= 3
                                        pl.items.append("Mushroom")
                                        self._show_notice(f"P{pl.slot} bought Mushroom!", 1.4, (130, 225, 255))
                                        any_ev = True
                        self._update_hud_cards()
                        if self._shop_queue:
                            nxt_slot = self._shop_queue.pop(0)
                            self._enter_shop_menu(nxt_slot)
                            if net_manager.mode == "host":
                                net_manager.broadcast_or_send({
                                    "type": "scramble_phase",
                                    "phase": "SHOP_MENU",
                                    "slot": nxt_slot,
                                })
                                self._broadcast_state()
                        else:
                            self._resolve_step = 1
                            self._resolve_timer = 1.4 if any_ev else 0.1
                    elif self._resolve_step == 1:
                        # 2. Resolve Ally recruit & Ally Duel SECOND
                        any_ally = False
                        if self._ally_active:
                            for pl in self.players:
                                nd = self.nodes[pl.node_idx]
                                if nd.kind == "ally" and not nd.ally_collected:
                                    got = nd.ally_name or "Beh"
                                    if got not in pl.allies:
                                        pl.allies.append(got)
                                    self._mark_ally_node_collected(nd)
                                    self._show_notice(f"P{pl.slot} recruited {got}!", 1.6, (255, 185, 92))
                                    if pl.role == "Human":
                                        self._open_dice_menu(pl, resume_roll_menu=False)
                                    any_ally = True
                        self._update_hud_cards()
                        # Check for same-space Ally Duel
                        duel_group = None
                        by_node: dict[int, list[ScramblePlayer]] = {}
                        for pl in self.players:
                            by_node.setdefault(pl.node_idx, []).append(pl)
                        for grp in by_node.values():
                            if len(grp) >= 2 and any(pl.allies for pl in grp):
                                duel_group = grp
                                break
                        if duel_group is not None:
                            parts = [pl.slot for pl in duel_group]
                            d_nidx = duel_group[0].node_idx
                            self._enter_ally_duel_intro(parts, d_nidx)
                            if net_manager.mode == "host":
                                net_manager.broadcast_or_send({
                                    "type": "scramble_phase",
                                    "phase": "ALLY_DUEL_INTRO",
                                    "participants": parts,
                                    "node_idx": d_nidx,
                                })
                                self._broadcast_state()
                        else:
                            self._resolve_step = 2
                            self._resolve_timer = 1.3 if any_ally else 0.1
                    elif self._resolve_step == 2:
                        # 3. Resolve Boss space THIRD -> show textbox, then fade to boss minigame!
                        boss_hits = [] if self._boss_space_cleared else [pl for pl in self.players if self.nodes[pl.node_idx].kind == "boss_panel"]
                        if boss_hits:
                            self._enter_boss_intro()
                            if net_manager.mode == "host":
                                net_manager.broadcast_or_send({
                                    "type": "scramble_phase",
                                    "phase": "BOSS_INTRO",
                                    "boss_id": self._chosen_boss_id,
                                })
                                self._broadcast_state()
                        elif self.round_num % 5 == 0:
                            self._global_cam_mode = None
                            style = random.choice(["FFA", "1v3", "2v2"])
                            chosen = random.randint(0, 2)
                            self._enter_mg_roulette(chosen, style)
                            if net_manager.mode == "host":
                                net_manager.broadcast_or_send({
                                    "type": "scramble_phase",
                                    "phase": "MG_ROULETTE",
                                    "target_idx": chosen,
                                    "style": style,
                                })
                                self._broadcast_state()
                        else:
                            self._global_cam_mode = None
                            self._advance_next_round()
                            if net_manager.mode == "host":
                                net_manager.broadcast_or_send({"type": "scramble_phase", "phase": "ROLL"})
                                self._broadcast_state()
                    elif self.round_num % 5 == 0:
                        self._global_cam_mode = None
                        style = random.choice(["FFA", "1v3", "2v2"])
                        chosen = random.randint(0, 2)
                        self._enter_mg_roulette(chosen, style)
                        if net_manager.mode == "host":
                            net_manager.broadcast_or_send({
                                "type": "scramble_phase",
                                "phase": "MG_ROULETTE",
                                "target_idx": chosen,
                                "style": style,
                            })
                            self._broadcast_state()
                    else:
                        self._global_cam_mode = None
                        self._advance_next_round()
                        if net_manager.mode == "host":
                            net_manager.broadcast_or_send({"type": "scramble_phase", "phase": "ROLL"})
                            self._broadcast_state()

        elif self.phase == "SHOP_MENU":
            self._update_focus_camera(dt)
            shopper = next((p for p in self.players if p.slot == self._shop_active_slot), None)
            if shopper is not None and shopper.role == "Human":
                if inp.axis_pushed_once(1, "Up"):
                    self._shop_cursor_idx = (self._shop_cursor_idx - 1) % 3
                elif inp.axis_pushed_once(1, "Down"):
                    self._shop_cursor_idx = (self._shop_cursor_idx + 1) % 3
                clicked = False
                for i, bg in enumerate(self._shop_row_bgs):
                    if bg.hovered:
                        self._shop_cursor_idx = i
                        if mouse.left:
                            clicked = True
                    if i == self._shop_cursor_idx:
                        bg.color = color.rgba(*color_rgb(255, 165, 45, 225))
                    else:
                        bg.color = color.rgba(*color_rgb(30, 36, 52, 195))
                if clicked or inp.button_just_released(1, "A"):
                    act_map = {0: "mushroom", 1: "double_dice", 2: "leave"}
                    act = act_map[self._shop_cursor_idx]
                    if net_manager.mode == "client":
                        net_manager.broadcast_or_send({
                            "type": "scramble_phase",
                            "phase": "SHOP_ACTION",
                            "slot": self._shop_active_slot,
                            "action": act,
                        })
                        if self._shop_sub is not None:
                            self._shop_sub.text = "Confirming..."
                    else:
                        self._process_shop_action(self._shop_active_slot, act)

        elif self.phase == "MG_ROULETTE":
            self._update_focus_camera(dt)
            self._mg_roulette_elapsed += dt
            progress = min(1.0, self._mg_roulette_elapsed / self._mg_roulette_dur)
            step_interval = lerp(0.085, 0.42, progress * progress)
            self._mg_step_accum += dt
            if self._mg_step_accum >= step_interval:
                self._mg_step_accum = 0.0
                self._mg_cursor_idx = (self._mg_cursor_idx + 1) % 3
            if self._duel_hl is not None and self._duel_cards:
                tgt = self._duel_cards[self._mg_cursor_idx]
                self._duel_hl.x = tgt.x
                self._duel_hl.y = tgt.y
            if self._mg_roulette_elapsed >= self._mg_roulette_dur and net_manager.mode != "client":
                self._enter_mg_highlight(self._mg_target_idx, self._mg_style)
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({
                        "type": "scramble_phase",
                        "phase": "MG_HIGHLIGHT",
                        "target_idx": int(self._mg_target_idx),
                        "style": str(self._mg_style),
                    })
                    self._broadcast_state()

        elif self.phase == "MG_HIGHLIGHT":
            self._update_focus_camera(dt)
            self.phase_timer -= dt
            bounce = 1.0 + 0.14 * abs(math.sin(self.phase_timer * 7.5))
            for i, card in enumerate(self._duel_cards):
                sc = bounce if i == self._mg_target_idx else 0.92
                card.scale_x = 0.34 * sc
                card.scale_y = 0.25 * sc
            if self._duel_hl is not None:
                self._duel_hl.scale_x = 0.39 * bounce
                self._duel_hl.scale_y = 0.29 * bounce
            if self.phase_timer <= 0.0 and net_manager.mode != "client":
                self.phase = "MG_FADE_OUT"
                self._mg_fade_t = 0.0
                if self._duel_fade is not None:
                    self._duel_fade.visible = True
                    self._duel_fade.alpha = 0.0
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({
                        "type": "scramble_phase",
                        "phase": "MG_FADE_OUT",
                    })
                    self._broadcast_state()

        elif self.phase == "MG_FADE_OUT":
            self._mg_fade_t = min(1.0, self._mg_fade_t + dt / 0.65)
            if self._duel_fade is not None:
                self._duel_fade.visible = True
                self._duel_fade.alpha = self._mg_fade_t
            if self._mg_fade_t >= 1.0:
                self._save_board_snapshot()
                _pool = self._get_active_mg_pool(self._mg_style)
                _, mg_id, mg_scene = _pool[self._mg_target_idx % len(_pool)]
                state.StoredValues.MinigameSelect = mg_id
                setattr(state, "scramble_duel_active", False)
                setattr(state, "scramble_duel_participants", [])
                setattr(state, "scramble_party_mg_active", True)
                setattr(state, "scramble_party_mg_style", self._mg_style)
                self.manager.change_scene(mg_scene)
                return

        elif self.phase == "ALLY_DUEL_INTRO":
            self._update_focus_camera(dt)
            is_cpu_duel = not self._duel_human_slots()
            if is_cpu_duel and net_manager.mode != "client":
                self._duel_auto_timer = getattr(self, "_duel_auto_timer", 0.0) + dt
            confirm = (self._can_confirm_duel() and (
                inp.button_just_released(1, "A")
                or (mouse.left and (self.exit_lobby_btn is None or not self.exit_lobby_btn.hovered))
            )) or (is_cpu_duel and net_manager.mode != "client" and getattr(self, "_duel_auto_timer", 0.0) >= 2.2)
            if confirm:
                if net_manager.mode not in ("host", "client") or (1 in self._duel_participants) or is_cpu_duel:
                    chosen = random.randint(0, 2)
                    self._enter_ally_duel_roulette(chosen, self._duel_participants)
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "scramble_phase",
                            "phase": "ALLY_DUEL_ROULETTE",
                            "target_idx": chosen,
                            "participants": self._duel_participants,
                        })
                else:
                    # Client-only duel: mark this client confirmed & notify host
                    self._duel_confirmed_slots.add(net_manager.local_slot)
                    if self.welcome_sub is not None:
                        self.welcome_sub.text = "Ready! Waiting for opponent..."
                    net_manager.broadcast_or_send({
                        "type": "scramble_phase",
                        "phase": "ALLY_DUEL_CONFIRM",
                        "slot": net_manager.local_slot,
                    })

        elif self.phase == "ALLY_DUEL_ROULETTE":
            self._update_focus_camera(dt)
            self._duel_roulette_elapsed += dt
            progress = min(1.0, self._duel_roulette_elapsed / self._duel_roulette_dur)
            step_interval = lerp(0.085, 0.42, progress * progress)
            self._duel_step_accum += dt
            if self._duel_step_accum >= step_interval:
                self._duel_step_accum = 0.0
                self._duel_cursor_idx = (self._duel_cursor_idx + 1) % 3
            if self._duel_hl is not None and self._duel_cards:
                tgt = self._duel_cards[self._duel_cursor_idx]
                self._duel_hl.x = tgt.x
                self._duel_hl.y = tgt.y
            if self._duel_roulette_elapsed >= self._duel_roulette_dur and net_manager.mode != "client":
                self._enter_ally_duel_highlight(self._duel_target_idx)
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({
                        "type": "scramble_phase",
                        "phase": "ALLY_DUEL_HIGHLIGHT",
                        "target_idx": int(self._duel_target_idx),
                    })
                    self._broadcast_state()

        elif self.phase == "ALLY_DUEL_HIGHLIGHT":
            self._update_focus_camera(dt)
            self.phase_timer -= dt
            bounce = 1.0 + 0.14 * abs(math.sin(self.phase_timer * 7.5))
            for i, card in enumerate(self._duel_cards):
                sc = bounce if i == self._duel_target_idx else 0.92
                card.scale_x = 0.34 * sc
                card.scale_y = 0.25 * sc
            if self._duel_hl is not None:
                self._duel_hl.scale_x = 0.39 * bounce
                self._duel_hl.scale_y = 0.29 * bounce
            if self.phase_timer <= 0.0 and net_manager.mode != "client":
                self.phase = "ALLY_DUEL_FADE_OUT"
                self._duel_fade_t = 0.0
                if self._duel_fade is not None:
                    self._duel_fade.visible = True
                    self._duel_fade.alpha = 0.0
                if net_manager.mode == "host":
                    net_manager.broadcast_or_send({
                        "type": "scramble_phase",
                        "phase": "ALLY_DUEL_FADE_OUT",
                    })
                    self._broadcast_state()

        elif self.phase == "BOSS_INTRO":
            self._update_focus_camera(dt)
            if net_manager.mode != "client":
                pressed_ok = (
                    inp.button_just_released(1, "A")
                    or (mouse.left and (self.exit_lobby_btn is None or not self.exit_lobby_btn.hovered))
                )
                if pressed_ok:
                    self._start_boss_fade()
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "scramble_phase",
                            "phase": "BOSS_FADE_OUT",
                            "boss_id": self._chosen_boss_id,
                        })

        elif self.phase == "BOSS_FADE_OUT":
            self._duel_fade_t = min(1.0, self._duel_fade_t + dt / 0.65)
            if self._duel_fade is not None:
                self._duel_fade.visible = True
                self._duel_fade.alpha = self._duel_fade_t
            if self._duel_fade_t >= 1.0:
                self._save_board_snapshot()
                boss_id = self._chosen_boss_cfg()["id"]
                state.StoredValues.MinigameSelect = boss_id
                setattr(state, "scramble_party_mg_active", True)
                setattr(state, "scramble_duel_active", False)
                setattr(state, "scramble_duel_participants", [])
                self.manager.change_scene(boss_id)
                return

        elif self.phase == "ALLY_DUEL_FADE_OUT":
            self._duel_fade_t = min(1.0, self._duel_fade_t + dt / 0.65)
            if self._duel_fade is not None:
                self._duel_fade.visible = True
                self._duel_fade.alpha = self._duel_fade_t
            if self._duel_fade_t >= 1.0:
                self._save_board_snapshot()
                _, mg_id, mg_scene = ROULETTE_GAMES[self._duel_target_idx % len(ROULETTE_GAMES)]
                state.StoredValues.MinigameSelect = mg_id
                setattr(state, "scramble_duel_active", True)
                setattr(state, "scramble_duel_participants", list(self._duel_participants))
                setattr(state, "scramble_party_mg_active", False)
                self.manager.change_scene(mg_scene)
                return

        elif self.phase == "ALLY_STEAL":
            self._update_focus_camera(dt)
            winner = next((p for p in self.players if p.slot == self._steal_winner_slot), None)
            if not self._steal_options:
                self.phase = "ALLY_STEAL_DONE"
                self._steal_done_timer = 1.6
            elif winner is not None and winner.role == "Human":
                n_opt = len(self._steal_options)
                if inp.axis_pushed_once(1, "Up"):
                    self._steal_cursor_idx = (self._steal_cursor_idx - 1) % n_opt
                elif inp.axis_pushed_once(1, "Down"):
                    self._steal_cursor_idx = (self._steal_cursor_idx + 1) % n_opt
                clicked = False
                for i, bg in enumerate(self._steal_row_bgs):
                    if bg.hovered:
                        self._steal_cursor_idx = i
                        if mouse.left:
                            clicked = True
                    if i == self._steal_cursor_idx:
                        bg.color = color.rgba(*color_rgb(255, 165, 45, 225))
                    else:
                        bg.color = color.rgba(*color_rgb(30, 36, 52, 190))
                if clicked or inp.button_just_released(1, "A"):
                    victim_slot, ally_name = self._steal_options[self._steal_cursor_idx]
                    if net_manager.mode == "client":
                        net_manager.broadcast_or_send({
                            "type": "scramble_phase",
                            "phase": "ALLY_STEAL_REQ",
                            "winner_slot": self._steal_winner_slot,
                            "victim_slot": victim_slot,
                            "ally": ally_name,
                        })
                        if self._steal_sub is not None:
                            self._steal_sub.text = "Stealing..."
                    else:
                        self._execute_ally_steal(self._steal_winner_slot, victim_slot, ally_name)
            elif winner is not None and winner.role == "CPU" and net_manager.mode != "client":
                self._steal_done_timer -= dt
                if self._steal_done_timer <= 0.0:
                    victim_slot, ally_name = random.choice(self._steal_options)
                    self._execute_ally_steal(self._steal_winner_slot, victim_slot, ally_name)

        elif self.phase == "ALLY_STEAL_DONE":
            self._update_focus_camera(dt)
            self._steal_done_timer -= dt
            if self._steal_done_timer <= 0.0 and net_manager.mode != "client":
                boss_hits = [] if self._boss_space_cleared else [
                    pl for pl in self.players if self.nodes[pl.node_idx].kind == "boss_panel"
                ]
                if boss_hits:
                    self._enter_boss_intro()
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "scramble_phase",
                            "phase": "BOSS_INTRO",
                            "boss_id": self._chosen_boss_id,
                        })
                        self._broadcast_state()
                elif self.round_num % 5 == 0:
                    if self._boss_space_cleared:
                        self._apply_boss_space_visual(False)
                        self._refresh_pedestal_boss()
                    self._global_cam_mode = None
                    style = random.choice(["FFA", "1v3", "2v2"])
                    chosen = random.randint(0, 2)
                    self._enter_mg_roulette(chosen, style)
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "scramble_phase",
                            "phase": "MG_ROULETTE",
                            "target_idx": chosen,
                            "style": style,
                        })
                        self._broadcast_state()
                else:
                    if self._boss_space_cleared:
                        self._apply_boss_space_visual(False)
                    self._advance_next_round()
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "scramble_phase", "phase": "ROLL"})
                        self._broadcast_state()

        # Host periodic state sync
        if net_manager.mode == "host":
            self._sync_accum += dt
            if self._sync_accum >= 0.08:
                self._sync_accum = 0.0
                self._broadcast_state()
