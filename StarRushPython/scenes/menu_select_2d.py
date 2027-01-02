"""Separated 'Game Setup' (character portraits + CPU assignment) and 'Game Selection' (minigames or party maps) menus."""

from __future__ import annotations

import random
from typing import Any

from ursina import Entity, Text, Audio, window, camera, color, lerp, mouse
from ursina.shaders import unlit_shader

from scenes.base import BaseScene
from state import state
from network import net_manager
from coords import gd_ui_to_ursina, gd_ui_size_to_ursina, color_rgb
from settings import settings
from data.assets import (
    SFX_TOAD_SELECTED_POOL,
    get_char_sfx_pool,
    SFX_MEH_SPAWN,
    MUSIC_MENU_LOBBY,
    TEX_FADE_WHITE,
    TEX_FADE_BLACK,
    TEX_CHAR_PICK,
    CHAR_BORDER_COLORS,
    TEX_SELECT_BORDER,
    TEX_MAP_SCRAMBLE_ISLAND,
    TEX_ACTION_GAME_BOX,
    TEX_RANDOM_GAME_BOX,
    TEX_STAR_RUSH_GAME_BOX,
    TEX_MG_BOSS_STOMP,
    TEX_MG_SWIFT_ASCEND,
    TEX_MINIGAME_CHANCE,
    TEX_MINIGAME_LOCKED,
    TEX_BACK_BUTTON,
    TEX_MP_EXIT_LOBBY_BTN,
    TEX_CONFIRM_BUTTON,
    FONT_PARTY_CONFETTI,
)
from data.layouts import CHARACTER_SELECT_MENU, MINIGAME_MENU


ALL_CHARS = ["RedToad", "BlueToad", "GreenToad", "YellowToad", "VoidClassic", "Meh"]
CHAR_SHORT_NAMES = {
    "RedToad": "Red",
    "BlueToad": "Blue",
    "GreenToad": "Green",
    "YellowToad": "Yellow",
    "VoidClassic": "Void",
    "Meh": "Meh",
}

PLAYER_TAG_RGB = {
    0: (55, 130, 255),   # P1 Blue
    1: (245, 65, 65),    # P2 Red
    2: (55, 215, 85),    # P3 Green
    3: (255, 225, 55),   # P4 Yellow
}
CPU_TAG_RGB = (182, 88, 255)  # Purple

PARTY_MAPS = [
    {
        "id": "ScrambleMapTest",
        "name": "Scramble Island",
        "subtitle": "Available Now  •  Press Enter / A",
        "thumbnail": TEX_MAP_SCRAMBLE_ISLAND,
        "color": (218, 148, 28),
        "hover": (244, 178, 56),
    },
]

MINIGAME_SUBMENUS = [
    {
        "id": "4p",
        "title": "4-PLAYER GAMES",
        "subtitle": "Free-for-All  •  2-3 Players launches Duel mode",
        "accent": (46, 152, 238),
        "hover": (78, 182, 255),
        "style": "FFA",
        "requires_4": False,
        "allow_duel": True,
        "games": [
            {"GameID": "You win some..", "label": "You win some..", "locked": False},
            {"GameID": "Swift Ascend", "label": "Swift Ascend", "locked": False, "thumbnail": TEX_MG_SWIFT_ASCEND},
            {"GameID": "Deh Touch!", "label": "Deh Touch!", "locked": False},
            {"GameID": "4P_Slot04", "label": "Coming Soon", "locked": True},
        ],
    },
    {
        "id": "1v3",
        "title": "1 V 3 GAMES",
        "subtitle": "One player vs. a team of three",
        "accent": (224, 96, 56),
        "hover": (246, 128, 86),
        "style": "1v3",
        "requires_4": True,
        "allow_duel": False,
        "games": [
            {"GameID": "Solo Desert Dash", "label": "Solo Desert Dash", "locked": False},
            {"GameID": "1v3_Slot02", "label": "Coming Soon", "locked": True},
            {"GameID": "1v3_Slot03", "label": "Coming Soon", "locked": True},
            {"GameID": "1v3_Slot04", "label": "Coming Soon", "locked": True},
        ],
    },
    {
        "id": "2v2",
        "title": "2 V 2 GAMES",
        "subtitle": "Two teams of two go head-to-head",
        "accent": (58, 178, 102),
        "hover": (88, 208, 132),
        "style": "2v2",
        "requires_4": True,
        "allow_duel": False,
        "games": [
            {"GameID": "Hide Choco Seek", "label": "Hide Choco Seek", "locked": False},
            {"GameID": "2v2_Slot02", "label": "Coming Soon", "locked": True},
            {"GameID": "2v2_Slot03", "label": "Coming Soon", "locked": True},
            {"GameID": "2v2_Slot04", "label": "Coming Soon", "locked": True},
        ],
    },
    {
        "id": "boss",
        "title": "BOSS MINIGAMES",
        "subtitle": "Requires 4 players (Humans + CPUs)",
        "accent": (176, 62, 168),
        "hover": (208, 92, 202),
        "style": "BOSS",
        "requires_4": True,
        "allow_duel": False,
        "games": [
            {"GameID": "Boss Stomp", "label": "Boss Stomp", "locked": False, "thumbnail": TEX_MG_BOSS_STOMP},
            {"GameID": "Silence on Beh Street", "label": "Silence on Beh Street", "locked": False},
            {"GameID": "Boss_Slot03", "label": "Coming Soon", "locked": True},
            {"GameID": "Boss_Slot04", "label": "Coming Soon", "locked": True},
        ],
    },
]



_SHARED_MENU_MUSIC: Audio | None = None


def ensure_menu_music() -> None:
    global _SHARED_MENU_MUSIC
    try:
        if _SHARED_MENU_MUSIC is not None and getattr(_SHARED_MENU_MUSIC, "playing", False):
            _SHARED_MENU_MUSIC.volume = min(1.0, settings.music_volume * 0.85)
            return
        if _SHARED_MENU_MUSIC is not None:
            try:
                _SHARED_MENU_MUSIC.stop()
            except Exception:
                pass
        _SHARED_MENU_MUSIC = Audio(
            MUSIC_MENU_LOBBY,
            loop=True,
            autoplay=True,
            volume=min(1.0, settings.music_volume * 0.85),
        )
    except Exception:
        _SHARED_MENU_MUSIC = None


def stop_menu_music() -> None:
    global _SHARED_MENU_MUSIC
    if _SHARED_MENU_MUSIC is not None:
        try:
            _SHARED_MENU_MUSIC.stop()
        except Exception:
            pass
        _SHARED_MENU_MUSIC = None


class MenuSelect2DScene(BaseScene):
    name = "MenuSelect2D"

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self.players_count: int = 1
        self.computers_count: int = 3
        self.menu_phase: str = "SETUP"  # "SETUP" | "TRANSITION" | "SELECT"
        self.selected_sfx: list[Audio] = []

        # Per-slot chosen character ("" if unassigned)
        self.slot_chars: list[str] = ["", "", "", ""]
        # Track setup sub-state:
        #   "PICK_HUMAN" -> picking P1..P{players_count}
        #   "PICK_CPU"   -> manually picking CPU slots after clicking Assign CPU
        #   "READY"      -> all 4 slots assigned (Assign CPU & CONFIRM visible)
        self.setup_submode: str = "PICK_HUMAN"
        self.next_slot_to_pick: int = 0

        # Game Setup UI
        self.setup_header: Text | None = None
        self.char_hint: Text | None = None
        self.char_buttons: list[dict[str, Any]] = []
        self.select_border: Entity | None = None
        self.setup_back_btn: dict[str, Any] | None = None
        self.cpu_count_btn: dict[str, Any] | None = None
        self.assign_cpu_btn: dict[str, Any] | None = None
        self.setup_confirm_btn: dict[str, Any] | None = None
        self.setup_entities: list[Any] = []

        # Controller state: row 0 = portraits, row 1 = bottom buttons (BACK / CPU Count / Assign CPU / CONFIRM)
        self.setup_row: int = 0
        self.char_cursor_idx: int = 0
        self.action_cursor_idx: int = 0  # index into visible bottom buttons list

        # Game Selection UI
        self.header_text: Text | None = None
        self.mg_submenu_subtitle: Text | None = None
        self.mg_page_text: Text | None = None
        self.mg_prev_btn: dict[str, Any] | None = None
        self.mg_next_btn: dict[str, Any] | None = None
        self.mg_submenu_idx: int = 0
        self.select_back_btn: dict[str, Any] | None = None
        self._select_back_focused: bool = False
        self.exit_lobby_btn: Entity | None = None
        self._exit_lobby_base_scale = (0.28, 0.086)
        self.minigame_buttons: list[dict[str, Any]] = []
        self.mg_cursor_idx: int = 0
        self.mg_highlight: Entity | None = None
        self._mg_submenu_dir: int = 0
        self.map_buttons: list[dict[str, Any]] = []
        self._boss_count: int = max(1, min(5, int(getattr(state, 'scramble_bosses_total', 3))))
        self._boss_minus_btn: Entity | None = None
        self._boss_plus_btn: Entity | None = None
        self._boss_val_txt: Text | None = None
        self._mg_shuffle_mode: str = str(getattr(state, 'scramble_mg_shuffle', 'structured') or 'structured').lower()
        self._shuffle_toggle_btn: Entity | None = None
        self._shuffle_val_txt: Text | None = None
        self._boss_lbl_txt: Text | None = None
        self._team_setter_ents: list[Any] = []
        self._team_pills: list[dict[str, Any]] = []
        self._team_focus: bool = False
        self._team_cursor: int = 0
        self._team_swap_pick: int | None = None
        self._team_setter_style: str = ""
        self.map_cursor_idx: int = 0
        self.select_status_text: Text | None = None

        self._last_mouse_pos: tuple[float, float] = (0.0, 0.0)
        self._mouse_was_down: bool = False
        self._minigame_menu_spawned = False
        self._maps_spawned = False
        self._entering_minigame = False
        self._mp_active: bool = False
        self._mp_human_slots: list[int] = []
        self._mp_cursors: dict[int, int] = {}
        self._mp_cursor_badges: dict[int, Entity] = {}
        self._mp_cursor_texts: dict[int, Text] = {}
        self._mp_picked_slots: set[int] = set()
        self.debug_text: Text | None = None

    def _sanitize_team_state(self) -> tuple[int, list[int]]:
        try:
            solo = int(getattr(state, "mg_1v3_solo_slot", 1))
        except Exception:
            solo = 1
        solo = max(1, min(4, solo))
        state.mg_1v3_solo_slot = solo
        raw_a = list(getattr(state, "mg_2v2_team_a", [1, 2]) or [1, 2])
        team_a: list[int] = []
        for x in raw_a:
            try:
                si = int(x)
            except Exception:
                continue
            if 1 <= si <= 4 and si not in team_a:
                team_a.append(si)
        for si in (1, 2, 3, 4):
            if len(team_a) >= 2:
                break
            if si not in team_a:
                team_a.append(si)
        team_a = sorted(team_a[:2])
        state.mg_2v2_team_a = team_a
        return solo, team_a

    def _broadcast_mg_teams(self) -> None:
        solo, team_a = self._sanitize_team_state()
        if self._mp_active and net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "mp_mg_teams",
                "solo_slot": solo,
                "team_a": list(team_a),
            })

    def _clear_team_setter(self) -> None:
        from ursina import destroy
        for ent in self._team_setter_ents:
            try:
                destroy(ent)
            except Exception:
                pass
        self._team_setter_ents.clear()
        self._team_pills.clear()
        self._team_focus = False
        self._team_cursor = 0
        self._team_swap_pick = None
        self._team_setter_style = ""

    def _short_char_label(self, slot: int) -> str:
        cp = state.StoredValues.CharacterPlayers
        raw = (self.slot_chars[slot - 1] if 0 <= slot - 1 < len(self.slot_chars) else "") or getattr(cp, f"CharacterP{slot}", "")
        short = str(raw).replace("Toad", "").replace("Classic", "").strip()
        return short if short else f"P{slot}"

    def _build_team_setter(self, style: str) -> None:
        self._clear_team_setter()
        if style not in ("1v3", "2v2"):
            return
        self._sanitize_team_state()
        self._team_setter_style = style
        is_client = self._mp_active and net_manager.mode == "client"

        panel_y = -0.355
        panel_x = -0.04
        panel_bg = self.track(Entity(
            parent=camera.ui,
            model="quad",
            position=(panel_x, panel_y, -0.14),
            scale=(1.18, 0.19),
            color=color.rgba(*color_rgb(20, 36, 72, 232)),
            shader=unlit_shader,
        ))
        self._team_setter_ents.append(panel_bg)

        if style == "1v3":
            title_str = "TEAM SETTER  •  CLICK A PLAYER TO BE THE SOLO (1)" if not is_client else "TEAM SETTER  •  1 VS 3 (HOST PICKS)"
        else:
            title_str = "TEAM SETTER  •  CLICK 2 PLAYERS TO SWAP TEAMS  (GREEN = RUNNERS)" if not is_client else "TEAM SETTER  •  2 VS 2 (HOST PICKS)"
        title_txt = self.track(Text(
            text=title_str,
            origin=(0, 0),
            position=(panel_x, panel_y + 0.056, -0.22),
            scale=0.66,
            color=color.rgba(*color_rgb(255, 224, 92)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._team_setter_ents.append(title_txt)

        xs = [panel_x - 0.42, panel_x - 0.14, panel_x + 0.14, panel_x + 0.42]
        for slot in range(1, 5):
            px = xs[slot - 1]
            py = panel_y - 0.022
            hl = self.track(Entity(
                parent=camera.ui,
                model="quad",
                position=(px, py, -0.17),
                scale=(0.258, 0.098),
                color=color.rgba(*color_rgb(255, 224, 92)),
                shader=unlit_shader,
                enabled=False,
            ))
            bg = self.track(Entity(
                parent=camera.ui,
                model="quad",
                position=(px, py, -0.19),
                scale=(0.242, 0.084),
                color=color.rgba(*color_rgb(62, 86, 128, 245)),
                shader=unlit_shader,
                collider="box",
            ))
            name_txt = self.track(Text(
                text="",
                origin=(0, 0),
                position=(px, py + 0.014, -0.24),
                scale=0.66,
                color=color.white,
                font=FONT_PARTY_CONFETTI,
            ))
            role_txt = self.track(Text(
                text="",
                origin=(0, 0),
                position=(px, py - 0.020, -0.24),
                scale=0.58,
                color=color.rgba(*color_rgb(255, 232, 110)),
                font=FONT_PARTY_CONFETTI,
            ))
            self._team_setter_ents.extend([hl, bg, name_txt, role_txt])
            self._team_pills.append({
                "slot": slot,
                "hl": hl,
                "bg": bg,
                "base_scale": (float(bg.scale_x), float(bg.scale_y)),
                "name_txt": name_txt,
                "role_txt": role_txt,
            })
        self._refresh_team_setter()

    def _refresh_team_setter(self) -> None:
        if not self._team_pills:
            return
        solo, team_a = self._sanitize_team_state()
        style = self._team_setter_style
        for pill in self._team_pills:
            slot = int(pill["slot"])
            cname = self._short_char_label(slot)
            pill["name_txt"].text = f"P{slot} • {cname}"
            is_picked = (style == "2v2" and self._team_swap_pick == slot)
            pill["hl"].enabled = is_picked
            if style == "1v3":
                if slot == solo:
                    pill["bg"].color = color.rgba(*color_rgb(224, 96, 56, 250))
                    pill["role_txt"].text = "SOLO (1)"
                    pill["role_txt"].color = color.rgba(*color_rgb(255, 238, 128))
                else:
                    pill["bg"].color = color.rgba(*color_rgb(56, 92, 152, 240))
                    pill["role_txt"].text = "TEAM OF 3"
                    pill["role_txt"].color = color.rgba(*color_rgb(210, 228, 255))
            else:
                if slot in team_a:
                    pill["bg"].color = color.rgba(*color_rgb(52, 168, 96, 250))
                    pill["role_txt"].text = "SWAP?" if is_picked else "RUNNERS"
                    pill["role_txt"].color = color.rgba(*color_rgb(230, 255, 235))
                else:
                    pill["bg"].color = color.rgba(*color_rgb(214, 102, 54, 248))
                    pill["role_txt"].text = "SWAP?" if is_picked else "CHASERS"
                    pill["role_txt"].color = color.rgba(*color_rgb(255, 232, 198))

    def _on_team_pill_clicked(self, slot: int) -> None:
        if self._mp_active and net_manager.mode == "client":
            return
        solo, team_a = self._sanitize_team_state()
        style = self._team_setter_style
        if style == "1v3":
            if state.mg_1v3_solo_slot != slot:
                state.mg_1v3_solo_slot = slot
                self._play_select_sfx()
                self._broadcast_mg_teams()
            self._refresh_team_setter()
        elif style == "2v2":
            if self._team_swap_pick is None:
                self._team_swap_pick = slot
                self._play_select_sfx()
            elif self._team_swap_pick == slot:
                self._team_swap_pick = None
            else:
                a = self._team_swap_pick
                b = slot
                a_in = a in team_a
                b_in = b in team_a
                if a_in != b_in:
                    new_a = [s for s in team_a if s != a and s != b]
                    new_a.append(b if a_in else a)
                    state.mg_2v2_team_a = sorted(new_a[:2])
                    self._play_select_sfx()
                    self._broadcast_mg_teams()
                self._team_swap_pick = None
            self._refresh_team_setter()

    def _make_ui_sprite(
        self, tex: str, x: float, y: float, w: float, h: float, z: float = 0.0, collider: str | None = None
    ) -> Entity:
        ux, uy = gd_ui_to_ursina(x, y)
        sw, sh = gd_ui_size_to_ursina(w, h)
        e = Entity(
            parent=camera.ui,
            model="quad",
            texture=tex,
            position=(ux, uy, z),
            scale=(sw, sh),
            shader=unlit_shader,
            collider=collider,
        )
        return self.track(e)

    def _make_panel_btn(
        self,
        label: str,
        x: float,
        y: float,
        sx: float,
        sy: float,
        bg_rgb: tuple[int, int, int],
        hover_rgb: tuple[int, int, int],
        text_scale: float = 0.95,
        z: float = -0.35,
    ) -> dict[str, Any]:
        frame = self.track(Entity(
            parent=camera.ui,
            model="quad",
            color=color.rgba(*color_rgb(12, 34, 78)),
            position=(x, y, z),
            scale=(sx + 0.014, sy + 0.014),
            shader=unlit_shader,
        ))
        bg = self.track(Entity(
            parent=camera.ui,
            model="quad",
            color=color.rgba(*color_rgb(*bg_rgb)),
            position=(x, y, z - 0.01),
            scale=(sx, sy),
            shader=unlit_shader,
            collider="box",
        ))
        txt = self.track(Text(
            text=label,
            origin=(0, 0),
            position=(x, y, z - 0.03),
            scale=text_scale,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        return {
            "frame": frame,
            "bg": bg,
            "txt": txt,
            "bg_rgb": bg_rgb,
            "hover_rgb": hover_rgb,
            "base_x": x,
            "base_y": y,
        }

    def _make_square_img_btn(
        self, tex: str, x: float, y: float, size: float = 0.145, z: float = -0.35
    ) -> dict[str, Any]:
        frame = self.track(Entity(
            parent=camera.ui,
            model="quad",
            color=color.rgba(*color_rgb(255, 232, 92)),
            position=(x, y, z + 0.01),
            scale=(size + 0.018, size + 0.018),
            shader=unlit_shader,
            enabled=False,
        ))
        bg = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=tex,
            position=(x, y, z),
            scale=(size, size),
            shader=unlit_shader,
            collider="box",
        ))
        return {
            "frame": frame,
            "bg": bg,
            "txt": None,
            "is_img": True,
            "base_size": size,
            "bg_rgb": (255, 255, 255),
            "hover_rgb": (255, 255, 255),
        }

    def _set_btn_enabled(self, btn: dict[str, Any] | None, enabled: bool) -> None:
        if btn is None:
            return
        btn["bg"].enabled = enabled
        if btn.get("is_img"):
            btn["frame"].enabled = False
        else:
            btn["frame"].enabled = enabled
        if btn.get("txt") is not None:
            btn["txt"].enabled = enabled

    def _set_btn_focus(self, btn: dict[str, Any] | None, focused: bool) -> None:
        if not btn:
            return
        bg = btn.get("bg")
        frame = btn.get("frame")
        if bg is None:
            return
        try:
            if btn.get("is_img"):
                bs = btn["base_size"]
                mul = 1.12 if focused else 1.0
                bg.scale = (bs * mul, bs * mul)
                if frame is not None:
                    frame.enabled = False
                bg.color = color.white if focused else color.rgba(*color_rgb(240, 240, 240))
                return
            if btn.get("has_tex"):
                bg.color = color.white if focused else color.rgba(*color_rgb(225, 225, 225))
            else:
                rgb = btn["hover_rgb"] if focused else btn["bg_rgb"]
                bg.color = color.rgba(*color_rgb(*rgb))
            if frame is not None:
                frame.color = (
                    color.rgba(*color_rgb(255, 224, 92)) if focused else color.rgba(*color_rgb(12, 34, 78))
                )
        except Exception:
            pass

    def _play_select_sfx(self, idx: int | None = None, from_net: bool = False, char_key: str = "") -> None:
        try:
            pool_paths = get_char_sfx_pool(char_key, "selected", SFX_TOAD_SELECTED_POOL) if char_key else SFX_TOAD_SELECTED_POOL
            is_custom = bool(char_key) and (pool_paths is not SFX_TOAD_SELECTED_POOL)
            if not is_custom and not self.selected_sfx:
                return
            # Stop any currently playing character-select sound so voices don't overlap
            for s in self.selected_sfx:
                try:
                    s.stop()
                except Exception:
                    pass
            if idx is None:
                if self._mp_active and net_manager.mode == "client" and not from_net:
                    net_manager.broadcast_or_send({
                        "type": "mp_sfx_req",
                        "pool": "selected",
                        "slot": net_manager.local_slot,
                        "char_key": str(char_key or ""),
                    })
                    return
                pool_len = len(pool_paths) if is_custom else len(self.selected_sfx)
                idx = random.randrange(max(1, pool_len))
                if self._mp_active and net_manager.mode == "host" and not from_net:
                    net_manager.broadcast_or_send({
                        "type": "mp_sfx",
                        "pool": "selected",
                        "idx": idx,
                        "char_key": str(char_key or ""),
                    })
            if is_custom and pool_paths:
                Audio(pool_paths[idx % len(pool_paths)], autoplay=True, loop=False, volume=settings.sfx_volume)
            else:
                snd = self.selected_sfx[idx % len(self.selected_sfx)]
                snd.volume = settings.sfx_volume
                snd.play()
        except Exception:
            pass

    def _set_bg_by_location(self) -> None:
        loc = state.StoredValues.GameValues.Location
        if loc == "ScrambleGameSelect":
            window.color = color.rgba(*color_rgb(231, 173, 15))
        elif loc == "ClassicGameSelect":
            window.color = color.rgba(*color_rgb(48, 128, 224))
        else:
            window.color = color.rgba(*color_rgb(30, 165, 228))

    def _sync_slots_to_state(self) -> None:
        cp = state.StoredValues.CharacterPlayers
        pid = state.PlayerIdentification
        total = self._total_participants()
        defaults = ("RedToad", "BlueToad", "GreenToad", "YellowToad")
        for i in range(4):
            slot_num = i + 1
            setattr(cp, f"CharacterP{slot_num}", self.slot_chars[i] or defaults[i])
            if i < self.players_count:
                setattr(pid, f"AssignP{slot_num}", "Human")
            elif i < total:
                setattr(pid, f"AssignP{slot_num}", "Computer")
            else:
                setattr(pid, f"AssignP{slot_num}", "")

    def _refresh_portrait_overlays(self) -> None:
        """Grey out selected portraits and display colored P1/P2/P3/P4 or purple CPU text over them."""
        char_to_slot = {cname: slot for slot, cname in enumerate(self.slot_chars) if cname}
        for item in self.char_buttons:
            ent = item["entity"]
            tag_txt: Text = item["tag_txt"]
            cname = item["cfg"]["full_name"]
            slot = char_to_slot.get(cname)
            if slot is None:
                ent.color = color.white
                tag_txt.enabled = False
            else:
                ent.color = color.rgba(*color_rgb(108, 108, 108, 235))
                if self.menu_phase == "SETUP":
                    tag_txt.enabled = True
                    is_human_slot = ((slot + 1) in self._mp_human_slots) if self._mp_active else (slot < self.players_count)
                    if is_human_slot:
                        tag_txt.text = f"P{slot + 1}"
                        tag_txt.color = color.rgba(*color_rgb(*PLAYER_TAG_RGB.get(slot, (255, 255, 255))))
                        tag_txt.scale = 1.65
                    else:
                        tag_txt.text = "CPU"
                        tag_txt.color = color.rgba(*color_rgb(*CPU_TAG_RGB))
                        tag_txt.scale = 1.38
                else:
                    tag_txt.enabled = False

    def _total_participants(self) -> int:
        return max(1, min(4, self.players_count + self.computers_count))

    def _is_minigame_mode(self) -> bool:
        return state.StoredValues.GameValues.Location == "MiniGameSelect"

    def _cpu_count_bounds(self) -> tuple[int, int]:
        if not self._is_minigame_mode():
            fixed = max(0, 4 - self.players_count)
            return fixed, fixed
        min_cpu = max(0, 2 - self.players_count)
        max_cpu = max(0, 4 - self.players_count)
        return min_cpu, max_cpu

    def _update_cpu_count_btn_label(self) -> None:
        if self.cpu_count_btn is not None and self.cpu_count_btn.get("txt") is not None:
            self.cpu_count_btn["txt"].text = f"CPU Count: {self.computers_count}"

    def _cycle_cpu_count(self) -> None:
        if not self._is_minigame_mode():
            return
        min_cpu, max_cpu = self._cpu_count_bounds()
        if min_cpu >= max_cpu:
            return
        new_cpu = self.computers_count + 1
        if new_cpu > max_cpu:
            new_cpu = min_cpu
        self._apply_cpu_count(new_cpu, broadcast=True)
        self._play_select_sfx()

    def _apply_cpu_count(self, new_cpu: int, broadcast: bool = False) -> None:
        min_cpu, max_cpu = self._cpu_count_bounds()
        self.computers_count = max(min_cpu, min(max_cpu, int(new_cpu)))
        total = self._total_participants()
        # Clear any slots beyond active total
        for s in range(total, 4):
            self.slot_chars[s] = ""

        if self.setup_submode == "READY":
            if any(not self.slot_chars[s] for s in range(self.players_count, total)):
                self._randomize_remaining_cpus()
        elif self.setup_submode == "PICK_CPU":
            if self.next_slot_to_pick >= total:
                self._sync_slots_to_state()
                self.setup_submode = "READY"
        elif self.setup_submode == "PICK_HUMAN":
            humans_done = (
                all(s in self._mp_picked_slots for s in self._mp_human_slots)
                if self._mp_active
                else (self.next_slot_to_pick >= self.players_count)
            )
            if humans_done and total == self.players_count:
                self._sync_slots_to_state()
                self.setup_submode = "READY"

        self._update_cpu_count_btn_label()
        self._refresh_portrait_overlays()
        self._update_setup_hint_and_buttons()
        if broadcast and self._mp_active and net_manager.mode == "host":
            net_manager.broadcast_or_send({
                "type": "mp_cpu_count",
                "cpu_count": self.computers_count,
                "slots": list(self.slot_chars),
                "picked": sorted(self._mp_picked_slots),
            })

    def _update_setup_hint_and_buttons(self) -> None:
        is_client = self._mp_active and net_manager.mode == "client"
        total = self._total_participants()
        if self.char_hint is not None:
            if is_client:
                if net_manager.local_slot in self._mp_picked_slots or self.setup_submode == "READY":
                    self.char_hint.text = f"Waiting for Host...  ({total}P total, {self.computers_count} CPU)"
                else:
                    self.char_hint.text = f"Race to pick your character (P{net_manager.local_slot})!  ({total}P total)"
            elif self.setup_submode == "PICK_HUMAN":
                self.char_hint.text = f"Pick a character for P{self.next_slot_to_pick + 1}!  ({total}P total)"
            elif self.setup_submode == "PICK_CPU":
                cpu_num = (self.next_slot_to_pick - self.players_count) + 1
                self.char_hint.text = f"Select a character for CPU {cpu_num} ({cpu_num}/{self.computers_count})"
            else:
                if self._is_minigame_mode():
                    mode_tag = "Duel Mode Ready!" if total < 4 else "4P Ready!"
                    self.char_hint.text = f"{mode_tag}  Press CONFIRM or adjust CPUs ({self.computers_count})"
                else:
                    self.char_hint.text = "4P Ready!  Press CONFIRM to continue"

        self._update_cpu_count_btn_label()
        is_ready = (self.setup_submode == "READY")
        show_cpu_count = (not is_client) and (self.menu_phase == "SETUP") and self._is_minigame_mode()
        show_assign = (not is_client) and is_ready and self.computers_count > 0
        self._set_btn_enabled(self.setup_back_btn, not is_client)
        self._set_btn_enabled(self.cpu_count_btn, show_cpu_count)
        self._set_btn_enabled(self.assign_cpu_btn, show_assign)
        self._set_btn_enabled(self.setup_confirm_btn, (not is_client) and is_ready)

    def _visible_setup_actions(self) -> list[tuple[str, dict[str, Any]]]:
        if self._mp_active and net_manager.mode == "client":
            return []
        acts: list[tuple[str, dict[str, Any]]] = []
        if self.setup_back_btn is not None:
            acts.append(("BACK", self.setup_back_btn))
        if self._is_minigame_mode() and self.cpu_count_btn is not None:
            acts.append(("CPU_COUNT", self.cpu_count_btn))
        if self.setup_submode == "READY" and self.computers_count > 0 and self.assign_cpu_btn is not None:
            acts.append(("ASSIGN_CPU", self.assign_cpu_btn))
        if self.setup_submode == "READY" and self.setup_confirm_btn is not None:
            acts.append(("CONFIRM", self.setup_confirm_btn))
        return acts

    def on_enter(self) -> None:
        ensure_menu_music()
        self._set_bg_by_location()
        camera.rotation = (0, 0, 0)
        self.menu_phase = "SETUP"
        self.setup_submode = "PICK_HUMAN"
        self.next_slot_to_pick = 0
        self.setup_row = 0
        self.char_cursor_idx = 0
        self.action_cursor_idx = 0
        self.mg_cursor_idx = 0
        self.map_cursor_idx = 0
        self._last_mouse_pos = (float(mouse.x), float(mouse.y))
        self._mouse_was_down = bool(mouse.left)
        self._minigame_menu_spawned = False
        self._maps_spawned = False
        self._entering_minigame = False
        self.char_buttons.clear()
        self.setup_entities.clear()
        self._clear_team_setter()
        self.minigame_buttons.clear()
        self.map_buttons.clear()

        try:
            self.selected_sfx = [Audio(p, autoplay=False, volume=settings.sfx_volume) for p in SFX_TOAD_SELECTED_POOL]
        except Exception:
            self.selected_sfx = []

        connected = self.manager.input.connected_count()
        self.players_count = min(4, max(1, connected))
        self.computers_count = 4 - self.players_count
        self.slot_chars = ["", "", "", ""]

        white_fade = self._make_ui_sprite(TEX_FADE_WHITE, 400, 240, 1280, 720, z=-0.9)
        self.tweens.add(
            white_fade, "FadeOutWhite", 1.0, 0.0, 0.65, "linear",
            setter=lambda v: setattr(white_fade, "alpha", v),
            on_complete=lambda: setattr(white_fade, "enabled", False),
        )

        # --- GAME SETUP UI (no large colored boxes!) ---
        self.setup_header = self.track(Text(
            text="GAME SETUP",
            origin=(0, 0),
            position=(0, 0.40, -0.4),
            scale=1.65,
            color=color.rgba(*color_rgb(255, 232, 110)),
            font=FONT_PARTY_CONFETTI,
        ))
        self.char_hint = self.track(Text(
            text="Pick a character for P1!",
            origin=(0, 0),
            position=(0, 0.30, -0.4),
            scale=0.92,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        self.setup_entities.extend([self.setup_header, self.char_hint])

        per_row = 6
        spacing = 122
        row_spacing = 122
        card_sz = 102
        border_sz = 118
        total_chars = len(CHARACTER_SELECT_MENU)
        total_rows = max(1, (total_chars + per_row - 1) // per_row)
        base_cy = 225 - ((total_rows - 1) * row_spacing * 0.5)
        first_cx = 400 - spacing * ((min(per_row, total_chars) - 1) * 0.5)
        for idx, cfg in enumerate(CHARACTER_SELECT_MENU):
            cid = cfg["CharacterID"]
            row = idx // per_row
            col = idx % per_row
            n_in_row = min(per_row, total_chars - row * per_row)
            row_start_x = 400 - spacing * ((n_in_row - 1) * 0.5)
            target_cx = row_start_x + col * spacing
            target_cy = base_cy + row * row_spacing
            e = self._make_ui_sprite(TEX_CHAR_PICK[cid], -96, target_cy, card_sz, card_sz, z=-0.1 - idx * 0.01, collider="box")
            ux_t, uy_t = gd_ui_to_ursina(target_cx, target_cy)
            tag_txt = self.track(Text(
                text="",
                origin=(0, 0),
                position=(ux_t, uy_t, -0.25),
                scale=1.45,
                color=color.white,
                font=FONT_PARTY_CONFETTI,
                enabled=False,
            ))
            self.char_buttons.append({
                "cfg": {**cfg, "target_cx": target_cx, "target_cy": target_cy},
                "entity": e,
                "tag_txt": tag_txt,
            })
            self.setup_entities.extend([e, tag_txt])
            self.tweens.add(
                e, f"TweenIn_{cid}", -96, target_cx, 0.45, "swingFrom",
                setter=lambda v, ent=e, tt=tag_txt: (
                    setattr(ent, "x", gd_ui_to_ursina(v, 0)[0]),
                    setattr(tt, "x", gd_ui_to_ursina(v, 0)[0]),
                ),
            )

        self.select_border = self._make_ui_sprite(TEX_SELECT_BORDER, first_cx, base_cy, border_sz, border_sz, z=-0.05)
        self.setup_entities.append(self.select_border)

        # Bottom buttons: BACK (left), CPU Count, Assign CPU (when ready & CPUs > 0), CONFIRM (right)
        self.setup_back_btn = self._make_square_img_btn(TEX_BACK_BUTTON, -0.74, -0.365, size=0.155, z=-0.35)
        self.cpu_count_btn = self._make_panel_btn(
            f"CPU Count: {self.computers_count}", -0.20, -0.365, 0.31, 0.088, (36, 122, 198), (64, 152, 232), text_scale=0.92, z=-0.35
        )
        self.assign_cpu_btn = self._make_panel_btn(
            "Assign CPU", 0.20, -0.365, 0.31, 0.088, (132, 64, 212), (164, 96, 240), text_scale=0.92, z=-0.35
        )
        self.setup_confirm_btn = self._make_square_img_btn(TEX_CONFIRM_BUTTON, 0.74, -0.365, size=0.155, z=-0.35)
        self._mp_active = net_manager.mode in ("host", "client")
        # Exit Lobby button is only shown in the 3D lobby (title_to_game.py)
        self.exit_lobby_btn = None
        self._mp_cursor_badges.clear()
        self._mp_cursor_texts.clear()
        self._mp_cursors.clear()
        self._mp_picked_slots.clear()
        if self._mp_active:
            self.slot_chars = ["", "", "", ""]
            self.setup_submode = "PICK_HUMAN"
            self._mp_human_slots = sorted([
                s for s in (1, 2, 3, 4)
                if net_manager.slots.get(s, {}).get("type") == "Human"
            ]) or [1, 2]
            self.players_count = len(self._mp_human_slots)
            min_cpu, max_cpu = self._cpu_count_bounds()
            self.computers_count = max(min_cpu, min(max_cpu, 4 - self.players_count))
            mp_colors = {
                1: (90, 175, 255),
                2: (255, 92, 92),
                3: (86, 232, 124),
                4: (255, 224, 72),
            }
            for i, s in enumerate(self._mp_human_slots):
                self._mp_cursors[s] = i % max(1, len(self.char_buttons))
                r, g, b = mp_colors.get(s, (255, 255, 255))
                badge = self.track(Entity(
                    parent=camera.ui, model="quad",
                    color=color.rgba(*color_rgb(r, g, b, 255)),
                    scale=(0.082, 0.046), z=-0.85,
                ))
                lbl = self.track(Text(
                    parent=camera.ui,
                    text=f"P{s}", origin=(0, 0), scale=1.05,
                    color=color.rgba(*color_rgb(16, 20, 32, 255)),
                    font=FONT_PARTY_CONFETTI, z=-0.88,
                ))
                self._mp_cursor_badges[s] = badge
                self._mp_cursor_texts[s] = lbl
            self.char_cursor_idx = self._mp_cursors.get(net_manager.local_slot, 0)
            if self.select_border is not None:
                sr, sg, sb = mp_colors.get(net_manager.local_slot, (255, 255, 255))
                self.select_border.color = color.rgba(*color_rgb(sr, sg, sb))
            self._refresh_portrait_overlays()
            self._refresh_mp_cursors()
        self._update_setup_hint_and_buttons()

        # --- GAME SELECTION SHARED UI (hidden until CONFIRM) ---
        self.header_text = self.track(Text(
            text="Minigame Select",
            origin=(0, 0),
            position=(0, 0.40, -0.4),
            scale=1.55,
            color=color.rgba(*color_rgb(255, 232, 110)),
            font=FONT_PARTY_CONFETTI,
            enabled=False,
        ))
        self.mg_submenu_subtitle = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0, 0.31, -0.4),
            scale=0.86,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
            enabled=False,
        ))
        self.mg_page_text = self.track(Text(
            text="",
            origin=(0, 0),
            position=(0, -0.20, -0.4),
            scale=0.90,
            color=color.rgba(*color_rgb(230, 240, 255)),
            font=FONT_PARTY_CONFETTI,
            enabled=False,
        ))
        self.mg_prev_btn = self._make_panel_btn(
            "‹", -0.76, 0.04, 0.11, 0.24, (24, 58, 118), (52, 108, 198), text_scale=2.6, z=-0.35
        )
        self.mg_next_btn = self._make_panel_btn(
            "›", 0.76, 0.04, 0.11, 0.24, (24, 58, 118), (52, 108, 198), text_scale=2.6, z=-0.35
        )
        self._set_btn_enabled(self.mg_prev_btn, False)
        self._set_btn_enabled(self.mg_next_btn, False)
        self.mg_submenu_idx = 0
        self.select_back_btn = self._make_square_img_btn(TEX_BACK_BUTTON, 0.74, -0.365, size=0.145, z=-0.35)
        self._set_btn_enabled(self.select_back_btn, False)

        if getattr(state, "skip_setup_to_mg_select", False) and state.StoredValues.GameValues.Location == "MiniGameSelect":
            setattr(state, "skip_setup_to_mg_select", False)
            pid = state.PlayerIdentification
            cp = state.StoredValues.CharacterPlayers
            assigns = [getattr(pid, f"AssignP{i}", "") for i in range(1, 5)]
            saved_chars = [getattr(cp, f"CharacterP{i}", "") for i in range(1, 5)]
            humans = sum(1 for a in assigns if a == "Human")
            cpus = sum(1 for a in assigns if a == "Computer")
            if humans + cpus > 0:
                self.players_count = humans
                self.computers_count = cpus
                self.slot_chars = [
                    saved_chars[i] if assigns[i] in ("Human", "Computer") else ""
                    for i in range(4)
                ]
                self.setup_submode = "READY"
                self._refresh_portrait_overlays()
                self._update_setup_hint_and_buttons()
            self._enter_game_selection()

    def _set_setup_visible(self, visible: bool) -> None:
        if not visible:
            for _b in self._mp_cursor_badges.values():
                _b.visible = False
            for _l in self._mp_cursor_texts.values():
                _l.visible = False
        for e in self.setup_entities:
            e.enabled = visible
        self._set_btn_enabled(self.setup_back_btn, visible and not (self._mp_active and net_manager.mode == 'client'))
        if not visible:
            self._set_btn_enabled(self.cpu_count_btn, False)
            self._set_btn_enabled(self.assign_cpu_btn, False)
            self._set_btn_enabled(self.setup_confirm_btn, False)
        else:
            self._refresh_portrait_overlays()
            self._update_setup_hint_and_buttons()

    def _set_select_visible(self, visible: bool) -> None:
        is_mg = (state.StoredValues.GameValues.Location == "MiniGameSelect")
        is_client = self._mp_active and net_manager.mode == "client"
        if self.header_text:
            self.header_text.enabled = visible
        if self.mg_submenu_subtitle:
            self.mg_submenu_subtitle.enabled = visible and is_mg
        if self.mg_page_text:
            self.mg_page_text.enabled = visible and is_mg
        self._set_btn_enabled(self.mg_prev_btn, visible and is_mg and not is_client)
        self._set_btn_enabled(self.mg_next_btn, visible and is_mg and not is_client)
        self._set_btn_enabled(self.select_back_btn, visible and not is_client)
        if self.select_status_text:
            self.select_status_text.enabled = visible
        if self.mg_highlight:
            self.mg_highlight.enabled = visible and is_mg
        for b in self.minigame_buttons:
            b["entity"].enabled = visible and is_mg
            if b.get("card_frame") is not None:
                b["card_frame"].enabled = visible and is_mg
            if b.get("label_txt") is not None:
                b["label_txt"].enabled = visible and is_mg
            if b.get("badge_txt") is not None:
                b["badge_txt"].enabled = visible and is_mg
        for mb in self.map_buttons:
            self._set_btn_enabled(mb["btn"], visible and not is_mg)

    def _randomize_remaining_cpus(self) -> None:
        total = self._total_participants()
        used = {c for c in self.slot_chars[:self.players_count] if c}
        avail = [c for c in ALL_CHARS if c not in used]
        random.shuffle(avail)
        for slot in range(self.players_count, total):
            self.slot_chars[slot] = avail.pop(0) if avail else random.choice(ALL_CHARS)
        for slot in range(total, 4):
            self.slot_chars[slot] = ""
        self._sync_slots_to_state()
        self.setup_submode = "READY"
        self._refresh_portrait_overlays()
        self._update_setup_hint_and_buttons()
        # Focus CONFIRM right away for quick controller play
        acts = self._visible_setup_actions()
        self.setup_row = 1
        self.action_cursor_idx = max(0, len(acts) - 1)

    def _start_assign_cpu_mode(self) -> None:
        if self.computers_count <= 0:
            return
        # Clear active CPU selections & un-grey their icons
        total = self._total_participants()
        for slot in range(self.players_count, total):
            self.slot_chars[slot] = ""
        for slot in range(total, 4):
            self.slot_chars[slot] = ""
        self.setup_submode = "PICK_CPU"
        self.next_slot_to_pick = self.players_count
        self.setup_row = 0
        self._refresh_portrait_overlays()
        self._update_setup_hint_and_buttons()
        # Move selection cursor to first still-available portrait
        taken = {c for c in self.slot_chars if c}
        first_free = next((i for i, b in enumerate(self.char_buttons) if b["cfg"]["full_name"] not in taken), 0)
        self.char_cursor_idx = first_free
        self._move_select_border_to_cursor()
        self._play_select_sfx()

    def _refresh_mp_cursors(self) -> None:
        if not self._mp_active or not self.char_buttons:
            return
        per_idx: dict[int, list[int]] = {}
        for s in self._mp_human_slots:
            idx = self._mp_cursors.get(s, 0) % len(self.char_buttons)
            per_idx.setdefault(idx, []).append(s)
        for idx, slots in per_idx.items():
            ent = self.char_buttons[idx]["entity"]
            for k, s in enumerate(slots):
                badge = self._mp_cursor_badges.get(s)
                lbl = self._mp_cursor_texts.get(s)
                ox = (k - (len(slots) - 1) * 0.5) * 0.072
                oy = 0.145
                if badge is not None:
                    badge.visible = (self.menu_phase == "SETUP")
                    badge.position = (ent.x + ox, ent.y + oy, -0.85)
                if lbl is not None:
                    lbl.visible = (self.menu_phase == "SETUP")
                    lbl.position = (ent.x + ox, ent.y + oy, -0.88)

    def _apply_mp_pick(self, slot: int, cname: str) -> None:
        if slot in self._mp_picked_slots or cname in self.slot_chars:
            return
        if 1 <= slot <= 4:
            self.slot_chars[slot - 1] = cname
            self._mp_picked_slots.add(slot)
            if not self._mp_active or net_manager.mode == "host":
                self._play_select_sfx(char_key=str(cname))
            if all(s in self._mp_picked_slots for s in self._mp_human_slots):
                all_names = [b["cfg"]["full_name"] for b in self.char_buttons]
                taken = {c for c in self.slot_chars if c}
                pool = [n for n in all_names if n not in taken]
                import random as _rnd
                _rnd.shuffle(pool)
                total = self._total_participants()
                for idx in range(total):
                    if not self.slot_chars[idx] and pool:
                        self.slot_chars[idx] = pool.pop(0)
                for idx in range(total, 4):
                    self.slot_chars[idx] = ""
                self._sync_slots_to_state()
                self.setup_submode = "READY"
                self._refresh_portrait_overlays()
                self._update_setup_hint_and_buttons()
                acts = self._visible_setup_actions()
                self.setup_row = 1
                self.action_cursor_idx = max(0, len(acts) - 1)
            else:
                self._refresh_portrait_overlays()
                self._update_setup_hint_and_buttons()

    def _pick_portrait(self, item: dict[str, Any]) -> None:
        if self.setup_submode == "READY":
            return
        cname = item["cfg"]["full_name"]
        if cname in self.slot_chars:
            return  # Already taken / greyed out!

        if self._mp_active:
            local_slot = net_manager.local_slot
            if local_slot in self._mp_picked_slots:
                return
            self._apply_mp_pick(local_slot, cname)
            net_manager.broadcast_or_send({"type": "mp_pick", "slot": local_slot, "char": cname})
            if net_manager.mode == "host":
                net_manager.broadcast_or_send({"type": "mp_slots", "slots": list(self.slot_chars), "picked": sorted(self._mp_picked_slots)})
            self._refresh_mp_cursors()
            return

        ent = item["entity"]
        cid = item["cfg"]["CharacterID"]
        r, g, b = CHAR_BORDER_COLORS[cid]
        if self.select_border is not None:
            self.select_border.x = ent.x
            self.select_border.y = ent.y
            self.select_border.color = color.rgba(*color_rgb(r, g, b))
            self.tweens.add(
                self.select_border, "TweenRotation", 0, 180, 0.45, "swingFromTo",
                setter=lambda v: setattr(self.select_border, "rotation_z", v),
            )
        base_sx, base_sy = gd_ui_size_to_ursina(114, 114)
        self.tweens.add(ent, "IsPressedInX", base_sx, base_sx * 0.85, 0.12, "easeTo",
                        setter=lambda v, o=ent: setattr(o, "scale_x", v))
        self.tweens.add(ent, "IsPressedInY", base_sy, base_sy * 0.85, 0.12, "easeTo",
                        setter=lambda v, o=ent: setattr(o, "scale_y", v))
        self.tweens.after(0.16, lambda o=ent, bx=base_sx, by=base_sy: (
            setattr(o, "scale_x", bx),
            setattr(o, "scale_y", by),
        ))

        if self.next_slot_to_pick < 0 or self.next_slot_to_pick >= len(self.slot_chars):
            return
        self.slot_chars[self.next_slot_to_pick] = cname
        self.next_slot_to_pick += 1
        if "meh" in str(cname or "").lower():
            try:
                Audio(SFX_MEH_SPAWN, autoplay=True, volume=settings.sfx_volume)
            except Exception:
                pass
        else:
            self._play_select_sfx(char_key=str(cname or ""))

        if self.setup_submode == "PICK_HUMAN":
            if self.next_slot_to_pick >= self.players_count:
                self._randomize_remaining_cpus()
                return
        elif self.setup_submode == "PICK_CPU":
            if self.next_slot_to_pick >= self._total_participants():
                self._sync_slots_to_state()
                self.setup_submode = "READY"
                self._refresh_portrait_overlays()
                self._update_setup_hint_and_buttons()
                acts = self._visible_setup_actions()
                self.setup_row = 1
                self.action_cursor_idx = max(0, len(acts) - 1)
                return

        self._refresh_portrait_overlays()
        self._update_setup_hint_and_buttons()
        # Advance cursor to next unpicked icon automatically
        taken = {c for c in self.slot_chars if c}
        for i, b in enumerate(self.char_buttons):
            if b["cfg"]["full_name"] not in taken:
                self.char_cursor_idx = i
                self._move_select_border_to_cursor()
                break

    def _confirm_game_setup(self) -> None:
        if self.menu_phase != "SETUP" or self.setup_submode != "READY":
            return
        if self._mp_active and net_manager.mode == "host":
            net_manager.broadcast_or_send({"type": "mp_phase", "phase": "select"})
        self.menu_phase = "TRANSITION"
        self._sync_slots_to_state()

        for item in self.char_buttons:
            cfg = item["cfg"]
            e = item["entity"]
            tt = item["tag_txt"]
            tt.enabled = False
            self.tweens.add(
                e, f"TweenOut_{cfg['CharacterID']}", cfg["target_cx"], cfg["exit_x"], 0.42, "swingFrom",
                setter=lambda v, ent=e: setattr(ent, "x", gd_ui_to_ursina(v, 0)[0]),
            )
        if self.select_border is not None:
            self.tweens.add(
                self.select_border, "TweenBorderOut", self.select_border.x, gd_ui_to_ursina(-500, 0)[0], 0.25, "swingTo",
                setter=lambda v: setattr(self.select_border, "x", v),
            )
        self._set_btn_enabled(self.setup_back_btn, False)
        self._set_btn_enabled(self.cpu_count_btn, False)
        self._set_btn_enabled(self.assign_cpu_btn, False)
        self._set_btn_enabled(self.setup_confirm_btn, False)
        if self.setup_header:
            self.setup_header.enabled = False
        if self.char_hint:
            self.char_hint.enabled = False

        self.tweens.after(0.46, self._enter_game_selection)

    def _return_to_game_setup(self) -> None:
        if self.menu_phase != "SELECT" or self._entering_minigame:
            return
        self.menu_phase = "SETUP"
        self.setup_row = 0
        self._set_select_visible(False)

        self._clear_minigame_cards()

        self._set_setup_visible(True)
        for item in self.char_buttons:
            cfg = item["cfg"]
            e = item["entity"]
            tt = item["tag_txt"]
            self.tweens.add(
                e, f"TweenBack_{cfg['CharacterID']}", cfg["exit_x"], cfg["target_cx"], 0.42, "swingFrom",
                setter=lambda v, ent=e, t=tt: (
                    setattr(ent, "x", gd_ui_to_ursina(v, 0)[0]),
                    setattr(t, "x", gd_ui_to_ursina(v, 0)[0]),
                ),
            )
        if self.select_border is not None and self.char_buttons:
            self.select_border.x = gd_ui_to_ursina(self.char_buttons[self.char_cursor_idx]["cfg"]["target_cx"], 0)[0]

    def _enter_game_selection(self) -> None:
        self._set_setup_visible(False)
        for _b in self._mp_cursor_badges.values():
            _b.visible = False
        for _l in self._mp_cursor_texts.values():
            _l.visible = False
        self.menu_phase = "SELECT"
        loc = state.StoredValues.GameValues.Location
        self._select_back_focused = False
        self._set_btn_enabled(self.select_back_btn, not (self._mp_active and net_manager.mode == 'client'))
        if self.header_text:
            self.header_text.enabled = True

        if loc == "MiniGameSelect":
            self._build_mg_submenu(direction=1)
        else:
            if self.mg_submenu_subtitle:
                self.mg_submenu_subtitle.enabled = False
            if self.mg_page_text:
                self.mg_page_text.enabled = False
            self._set_btn_enabled(self.mg_prev_btn, False)
            self._set_btn_enabled(self.mg_next_btn, False)
            mode_label = "Scramble Party" if loc == "ScrambleGameSelect" else "Classic Party"
            if self.header_text:
                self.header_text.text = f"{mode_label}  •  Select Map"
            self._show_party_maps()

    def _clear_minigame_cards(self) -> None:
        from ursina import destroy
        # Cancel any in-flight card/highlight slide tweens before destroying entities.
        self.tweens.cancel_prefix("MgCardIn_")
        self.tweens.cancel_prefix("MgHl")
        for b in self.minigame_buttons:
            for key in ("entity", "card_frame", "label_txt", "badge_txt"):
                obj = b.get(key)
                if obj is not None:
                    self.tweens.cancel(obj)
                    try:
                        destroy(obj)
                    except Exception:
                        pass
        self.minigame_buttons.clear()
        if self.mg_highlight is not None:
            self.tweens.cancel(self.mg_highlight)
            try:
                destroy(self.mg_highlight)
            except Exception:
                pass
            self.mg_highlight = None
        self._clear_team_setter()
        self._minigame_menu_spawned = False

    def _switch_mg_submenu(self, delta: int, from_net: bool = False) -> None:
        if self._entering_minigame or self.menu_phase != "SELECT":
            return
        if state.StoredValues.GameValues.Location != "MiniGameSelect":
            return
        n = len(MINIGAME_SUBMENUS)
        self.mg_submenu_idx = (self.mg_submenu_idx + delta) % n
        direction = 1 if delta >= 0 else -1
        if not from_net:
            if self._mp_active and net_manager.mode == "host":
                net_manager.broadcast_or_send({
                    "type": "mp_mg_submenu",
                    "submenu": self.mg_submenu_idx,
                    "dir": direction,
                })
        self._build_mg_submenu(direction=direction)

    def _build_mg_submenu(self, direction: int = 1) -> None:
        self._clear_minigame_cards()
        self._minigame_menu_spawned = True
        sub = MINIGAME_SUBMENUS[self.mg_submenu_idx % len(MINIGAME_SUBMENUS)]
        total = self._total_participants()
        req4_met = (total == 4)
        is_client = self._mp_active and net_manager.mode == "client"

        # Update header, subtitle, page dots, arrow visibility
        if self.header_text is not None:
            self.header_text.enabled = True
            self.header_text.text = sub["title"]
            self.header_text.color = color.rgba(*color_rgb(255, 232, 110))
        if self.mg_submenu_subtitle is not None:
            self.mg_submenu_subtitle.enabled = True
            if sub["requires_4"] and not req4_met:
                self.mg_submenu_subtitle.text = f"Requires 4 Players!  Currently {total}P (adjust CPU Count in Setup)"
                self.mg_submenu_subtitle.color = color.rgba(*color_rgb(255, 138, 138))
            elif sub["allow_duel"] and total < 4:
                self.mg_submenu_subtitle.text = f"Duel Mode ({total}P)  •  No party game required!"
                self.mg_submenu_subtitle.color = color.rgba(*color_rgb(138, 255, 182))
            else:
                self.mg_submenu_subtitle.text = f"{sub['subtitle']}  •  {total}P Ready"
                self.mg_submenu_subtitle.color = color.white
        if self.mg_page_text is not None:
            self.mg_page_text.enabled = True
            dots = "  ".join("●" if i == self.mg_submenu_idx else "○" for i in range(len(MINIGAME_SUBMENUS)))
            self.mg_page_text.text = f"{dots}   ({self.mg_submenu_idx + 1} / {len(MINIGAME_SUBMENUS)})"
        self._set_btn_enabled(self.mg_prev_btn, not is_client)
        self._set_btn_enabled(self.mg_next_btn, not is_client)

        xs = [-0.45, -0.15, 0.15, 0.45]
        card_y = 0.04
        card_w, card_h = 0.255, 0.34
        icon_size = 0.165
        slide_offset = 0.95 * (1 if direction >= 0 else -1)
        ar, ag, ab = sub["accent"]

        for idx, gcfg in enumerate(sub["games"]):
            gid = gcfg["GameID"]
            base_locked = bool(gcfg["locked"])
            locked_by_count = (not base_locked) and bool(sub["requires_4"]) and (not req4_met)
            is_locked = base_locked or locked_by_count
            is_duel = (not is_locked) and bool(sub["allow_duel"]) and (total < 4)

            target_x = xs[idx]
            start_x = target_x + slide_offset

            frame_rgb = (68, 72, 92) if is_locked else (ar, ag, ab)
            card_frame = self.track(Entity(
                parent=camera.ui,
                model="quad",
                color=color.rgba(*color_rgb(*frame_rgb)),
                position=(start_x, card_y, -0.10),
                scale=(card_w, card_h),
                shader=unlit_shader,
                collider="box",
            ))
            tex = TEX_MINIGAME_LOCKED if is_locked else gcfg.get("thumbnail", TEX_MINIGAME_CHANCE)
            icon_ent = self.track(Entity(
                parent=camera.ui,
                model="quad",
                texture=tex,
                position=(start_x, card_y + 0.045, -0.16),
                scale=(icon_size, icon_size),
                color=color.rgba(190, 190, 200, 230) if locked_by_count else color.white,
                shader=unlit_shader,
                collider="box",
            ))
            lbl_text = gcfg["label"]
            label_txt = self.track(Text(
                text=lbl_text,
                origin=(0, 0),
                position=(start_x, card_y - 0.095, -0.22),
                scale=0.78,
                color=color.rgba(*color_rgb(200, 200, 215)) if is_locked else color.white,
                font=FONT_PARTY_CONFETTI,
            ))
            if locked_by_count:
                badge_str = "NEEDS 4P"
                badge_col = color.rgba(*color_rgb(255, 138, 138))
            elif base_locked:
                badge_str = "LOCKED"
                badge_col = color.rgba(*color_rgb(190, 190, 205))
            elif is_duel:
                badge_str = f"{total}P DUEL"
                badge_col = color.rgba(*color_rgb(138, 255, 182))
            else:
                badge_str = sub["style"]
                badge_col = color.rgba(*color_rgb(255, 232, 110))

            badge_txt = self.track(Text(
                text=badge_str,
                origin=(0, 0),
                position=(start_x, card_y - 0.14, -0.22),
                scale=0.66,
                color=badge_col,
                font=FONT_PARTY_CONFETTI,
            ))

            self.minigame_buttons.append({
                "cfg": {**gcfg, "style": sub["style"], "is_duel": is_duel},
                "entity": icon_ent,
                "card_frame": card_frame,
                "label_txt": label_txt,
                "badge_txt": badge_txt,
                "locked": is_locked,
                "locked_by_count": locked_by_count,
                "target_x": target_x,
                "card_y": card_y,
                "card_w": card_w,
                "card_h": card_h,
            })

            dur = 0.28 + idx * 0.03
            def _set_card_x(v: float, f=card_frame, e=icon_ent, l=label_txt, b=badge_txt) -> None:
                for obj in (f, e, l, b):
                    if obj is not None and not getattr(obj, "is_empty", lambda: False)():
                        try:
                            obj.x = v
                        except Exception:
                            pass

            self.tweens.add(
                card_frame, f"MgCardIn_{idx}", start_x, target_x, dur, "swingTo",
                setter=_set_card_x,
            )

        self.mg_cursor_idx = next((i for i, b in enumerate(self.minigame_buttons) if not b["locked"]), 0)
        if self.minigame_buttons:
            cur = self.minigame_buttons[self.mg_cursor_idx]
            hl_start_x = cur["target_x"] + slide_offset
            self.mg_highlight = self.track(Entity(
                parent=camera.ui,
                model="quad",
                color=color.rgba(*color_rgb(255, 224, 92)),
                position=(hl_start_x, cur["card_y"], -0.08),
                scale=(cur["card_w"] + 0.022, cur["card_h"] + 0.022),
                shader=unlit_shader,
            ))
            hl = self.mg_highlight
            def _set_hl_x(v: float, h=hl) -> None:
                if h is not None and h is self.mg_highlight:
                    try:
                        h.x = v
                    except Exception:
                        pass

            self.tweens.add(
                hl, "MgHlSlideIn", hl_start_x, cur["target_x"], 0.28, "swingTo",
                setter=_set_hl_x,
            )
        if sub["style"] in ("1v3", "2v2") and req4_met:
            self._build_team_setter(sub["style"])
            if self._mp_active and net_manager.mode == "host":
                self._broadcast_mg_teams()

    def _tween_party_map_cards_in(self) -> None:
        for idx, mb in enumerate(self.map_buttons):
            btn = mb["btn"]
            target_y = btn["base_y"]
            start_y = target_y - 0.72
            for part_key in ("frame", "bg", "txt"):
                ent = btn.get(part_key)
                if ent is not None:
                    ent.y = start_y
                    def _run(e=ent, name=f"MapCardIn_{idx}_{part_key}", sy=start_y, ty=target_y):
                        self.tweens.add(
                            e, name, sy, ty, 0.45, "swingTo",
                            setter=lambda v, obj=e: setattr(obj, "y", v),
                        )
                    if idx == 0:
                        _run()
                    else:
                        self.tweens.after(idx * 0.08, _run)
        if self.select_status_text is not None:
            st = self.select_status_text
            st.enabled = True
            st.y = -0.36
            self.tweens.add(
                st, "MapStatusIn", -0.36, -0.24, 0.45, "swingTo",
                setter=lambda v, s=st: setattr(s, "y", v),
            )

    def _show_party_maps(self) -> None:
        if self._maps_spawned:
            for mb in self.map_buttons:
                self._set_btn_enabled(mb["btn"], True)
            self._tween_party_map_cards_in()
            return
        self._maps_spawned = True
        xs = [0.0] if len(PARTY_MAPS) == 1 else [-0.46, 0.0, 0.46]
        for idx, m in enumerate(PARTY_MAPS):
            thumb = m.get("thumbnail")
            if thumb:
                sz = 0.38
                frame = self.track(Entity(
                    parent=camera.ui,
                    model="quad",
                    color=color.rgba(*color_rgb(12, 34, 78)),
                    position=(xs[idx], 0.04, -0.25),
                    scale=(sz + 0.02, sz + 0.02),
                    shader=unlit_shader,
                ))
                bg = self.track(Entity(
                    parent=camera.ui,
                    model="quad",
                    texture=thumb,
                    color=color.white,
                    position=(xs[idx], 0.04, -0.26),
                    scale=(sz, sz),
                    shader=unlit_shader,
                    collider="box",
                ))
                btn = {
                    "frame": frame,
                    "bg": bg,
                    "txt": None,
                    "has_tex": True,
                    "bg_rgb": m["color"],
                    "hover_rgb": m["hover"],
                    "base_x": xs[idx],
                    "base_y": 0.04,
                }
            else:
                btn = self._make_panel_btn(
                    f"{m['name']}\n\n{m['subtitle']}",
                    xs[idx], 0.04, 0.39, 0.36, m["color"], m["hover"], text_scale=0.95, z=-0.25
                )
            self.map_buttons.append({"cfg": m, "btn": btn})

        self.select_status_text = self.track(Text(
            text="Select Scramble Island with Click or A / Enter",
            origin=(0, 0),
            position=(0, -0.24, -0.4),
            scale=0.82,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        # Boss counter (bottom-left) + Minigame Shuffle toggle (bottom-right) on Scramble Map Select
        self._boss_count = max(1, min(5, int(getattr(state, "scramble_bosses_total", 3))))
        bx = -0.255
        self.track(Entity(
            parent=camera.ui,
            model="quad",
            position=(bx, -0.37, -0.34),
            scale=(0.44, 0.125),
            color=color.rgba(*color_rgb(38, 22, 66, 232)),
            shader=unlit_shader,
        ))
        self._boss_lbl_txt = self.track(Text(
            text="BOSSES TO DEFEAT",
            origin=(0, 0),
            position=(bx, -0.335, -0.38),
            scale=0.66,
            color=color.rgba(*color_rgb(255, 224, 92)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._boss_minus_btn = self.track(Entity(
            parent=camera.ui,
            model="quad",
            position=(bx - 0.14, -0.392, -0.38),
            scale=(0.072, 0.062),
            color=color.rgba(*color_rgb(186, 72, 54, 245)),
            shader=unlit_shader,
            collider="box",
        ))
        self.track(Text(
            text="-",
            origin=(0, 0),
            position=(bx - 0.14, -0.392, -0.40),
            scale=1.25,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        self._boss_val_txt = self.track(Text(
            text=str(self._boss_count),
            origin=(0, 0),
            position=(bx, -0.392, -0.40),
            scale=1.22,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        self._boss_plus_btn = self.track(Entity(
            parent=camera.ui,
            model="quad",
            position=(bx + 0.14, -0.392, -0.38),
            scale=(0.072, 0.062),
            color=color.rgba(*color_rgb(56, 168, 76, 245)),
            shader=unlit_shader,
            collider="box",
        ))
        self.track(Text(
            text="+",
            origin=(0, 0),
            position=(bx + 0.14, -0.392, -0.40),
            scale=1.25,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))

        # Minigame Shuffle setting: Structured (FFA/2v2/1v3) vs All (any non-boss minigame)
        sx = 0.255
        cur_shuf = str(getattr(state, "scramble_mg_shuffle", "structured") or "structured").lower()
        if cur_shuf not in ("structured", "all"):
            cur_shuf = "structured"
        self._mg_shuffle_mode = cur_shuf
        self.track(Entity(
            parent=camera.ui,
            model="quad",
            position=(sx, -0.37, -0.34),
            scale=(0.44, 0.125),
            color=color.rgba(*color_rgb(38, 22, 66, 232)),
            shader=unlit_shader,
        ))
        self.track(Text(
            text="MINIGAME SHUFFLE  [X]",
            origin=(0, 0),
            position=(sx, -0.335, -0.38),
            scale=0.64,
            color=color.rgba(*color_rgb(138, 228, 255)),
            font=FONT_PARTY_CONFETTI,
        ))
        btn_rgb = (56, 168, 76, 245) if self._mg_shuffle_mode == "all" else (62, 114, 198, 245)
        self._shuffle_toggle_btn = self.track(Entity(
            parent=camera.ui,
            model="quad",
            position=(sx, -0.392, -0.38),
            scale=(0.33, 0.062),
            color=color.rgba(*color_rgb(*btn_rgb)),
            shader=unlit_shader,
            collider="box",
        ))
        self._shuffle_val_txt = self.track(Text(
            text="ALL (NO BOSSES)" if self._mg_shuffle_mode == "all" else "STRUCTURED",
            origin=(0, 0),
            position=(sx, -0.392, -0.40),
            scale=0.80,
            color=color.white,
            font=FONT_PARTY_CONFETTI,
        ))
        self._tween_party_map_cards_in()

    def _launch_minigame(
        self,
        game_id: str,
        style: str = "FFA",
        standalone_duel: bool = False,
        participants: list[int] | None = None,
    ) -> None:
        if self._entering_minigame:
            return
        # Always clear party-mode flags when launching from MenuSelect2D
        state.scramble_duel_active = False
        state.scramble_duel_participants = []
        setattr(state, "scramble_party_mg_active", False)
        state.StoredValues.GameValues.IsScrambleGamestyle = (game_id == "ScrambleMapTest")
        if game_id == "ScrambleMapTest":
            setattr(state, "standalone_duel_active", False)
            setattr(state, "standalone_duel_participants", [])
            setattr(state, "standalone_mg_style", "")
            self._entering_minigame = True
            state.scramble_bosses_total = max(1, min(5, int(self._boss_count)))
            state.scramble_bosses_defeated = 0
            if self._mp_active and net_manager.mode == "host":
                net_manager.broadcast_or_send({
                    "type": "mp_launch",
                    "game_id": "ScrambleMapTest",
                    "boss_count": int(state.scramble_bosses_total),
                    "mg_shuffle": str(getattr(state, "scramble_mg_shuffle", "structured")),
                })
            setattr(state.StoredValues.GameValues, "SelectedMap", "ScrambleMapTest")
            setattr(state.StoredValues.GameValues, "SelectedMapName", "Scramble Island")
            blk = self._make_ui_sprite(TEX_FADE_BLACK, 400, 240, 1440, 1220, z=-0.95)
            blk.alpha = 0.0
            self.tweens.add(blk, "FadeInBlack", 0.0, 1.0, 0.75, "linear",
                            setter=lambda v: setattr(blk, "alpha", v))
            self.tweens.after(0.75, lambda: self.manager.change_scene("ScrambledGames"))
            return

        total = self._total_participants()
        parts = list(participants) if participants else list(range(1, total + 1))
        self._sync_slots_to_state()
        setattr(state, "standalone_mg_style", str(style))
        setattr(state, "standalone_duel_active", bool(standalone_duel and 2 <= len(parts) <= 3))
        setattr(state, "standalone_duel_participants", parts if standalone_duel else [])

        solo_s, team_a_s = self._sanitize_team_state()
        payload = {
            "type": "mp_launch",
            "game_id": game_id,
            "style": str(style),
            "standalone_duel": bool(standalone_duel),
            "participants": parts,
            "solo_slot": solo_s,
            "team_a": list(team_a_s),
        }

        if "Silence on Beh Street" in game_id or game_id == "SilenceBehStreet":
            if not standalone_duel and len(parts) < 4:
                return
            self._entering_minigame = True
            if self._mp_active and net_manager.mode == "host":
                net_manager.broadcast_or_send(payload)
            state.StoredValues.MinigameSelect = "SilenceBehStreet"
            blk = self._make_ui_sprite(TEX_FADE_BLACK, 400, 240, 1440, 1220, z=-0.95)
            blk.alpha = 0.0
            self.tweens.add(blk, "FadeInBlack", 0.0, 1.0, 0.75, "linear",
                            setter=lambda v: setattr(blk, "alpha", v))
            self.tweens.after(0.75, lambda: self.manager.change_scene("SilenceBehStreet"))
            return
        if "Boss Stomp" in game_id:
            if not standalone_duel and len(parts) < 4:
                return
            self._entering_minigame = True
            if self._mp_active and net_manager.mode == "host":
                net_manager.broadcast_or_send(payload)
            state.StoredValues.MinigameSelect = "BossStomp"
            blk = self._make_ui_sprite(TEX_FADE_BLACK, 400, 240, 1440, 1220, z=-0.95)
            blk.alpha = 0.0
            self.tweens.add(blk, "FadeInBlack", 0.0, 1.0, 0.75, "linear",
                            setter=lambda v: setattr(blk, "alpha", v))
            self.tweens.after(0.75, lambda: self.manager.change_scene("BossStomp"))
            return
        if "Swift Ascend" in game_id:
            self._entering_minigame = True
            if self._mp_active and net_manager.mode == "host":
                net_manager.broadcast_or_send(payload)
            state.StoredValues.MinigameSelect = "SwiftAscend"
            blk = self._make_ui_sprite(TEX_FADE_BLACK, 400, 240, 1440, 1220, z=-0.95)
            blk.alpha = 0.0
            self.tweens.add(blk, "FadeInBlack", 0.0, 1.0, 0.75, "linear",
                            setter=lambda v: setattr(blk, "alpha", v))
            self.tweens.after(0.75, lambda: self.manager.change_scene("SwiftAscend"))
            return
        if game_id in ("Deh Touch!", "DehTouch"):
            self._entering_minigame = True
            if self._mp_active and net_manager.mode == "host":
                net_manager.broadcast_or_send(payload)
            state.StoredValues.MinigameSelect = "DehTouch"
            blk = self._make_ui_sprite(TEX_FADE_BLACK, 400, 240, 1440, 1220, z=-0.95)
            blk.alpha = 0.0
            self.tweens.add(blk, "FadeInBlack", 0.0, 1.0, 0.75, "linear",
                            setter=lambda v: setattr(blk, "alpha", v))
            self.tweens.after(0.75, lambda: self.manager.change_scene("DehTouch"))
            return
        if game_id in ("Solo Desert Dash", "Unnamed 1v3", "Unnamed1v3"):
            self._entering_minigame = True
            if self._mp_active and net_manager.mode == "host":
                net_manager.broadcast_or_send(payload)
            state.StoredValues.MinigameSelect = "Unnamed1v3"
            blk = self._make_ui_sprite(TEX_FADE_BLACK, 400, 240, 1440, 1220, z=-0.95)
            blk.alpha = 0.0
            self.tweens.add(blk, "FadeInBlack", 0.0, 1.0, 0.75, "linear",
                            setter=lambda v: setattr(blk, "alpha", v))
            self.tweens.after(0.75, lambda: self.manager.change_scene("Unnamed1v3"))
            return
        if game_id in ("Hide Choco Seek", "HideChocoSeek", "Dual Desert Dashers", "Unnamed 2v2", "Unnamed2v2"):
            self._entering_minigame = True
            if self._mp_active and net_manager.mode == "host":
                net_manager.broadcast_or_send(payload)
            state.StoredValues.MinigameSelect = "HideChocoSeek"
            blk = self._make_ui_sprite(TEX_FADE_BLACK, 400, 240, 1440, 1220, z=-0.95)
            blk.alpha = 0.0
            self.tweens.add(blk, "FadeInBlack", 0.0, 1.0, 0.75, "linear",
                            setter=lambda v: setattr(blk, "alpha", v))
            self.tweens.after(0.75, lambda: self.manager.change_scene("HideChocoSeek"))
            return
        if "You win some.." not in game_id:
            return
        self._entering_minigame = True
        if self._mp_active and net_manager.mode == "host":
            net_manager.broadcast_or_send(payload)
        state.StoredValues.MinigameSelect = "TestPointsGame01"
        blk = self._make_ui_sprite(TEX_FADE_BLACK, 400, 240, 1440, 1220, z=-0.95)
        blk.alpha = 0.0
        self.tweens.add(blk, "FadeInBlack", 0.0, 1.0, 0.75, "linear",
                        setter=lambda v: setattr(blk, "alpha", v))
        self.tweens.after(0.75, lambda: self.manager.change_scene("MiniGames"))

    def _show_debug_overlay(self) -> None:
        cp = state.StoredValues.CharacterPlayers
        msg = f"{cp.CharacterP1} | {cp.CharacterP2} | {cp.CharacterP3} | {cp.CharacterP4}"
        if self.debug_text is None:
            ux, uy = gd_ui_to_ursina(400, 445)
            self.debug_text = self.track(Text(text=msg, origin=(0, 0), position=(ux, uy), scale=0.8, color=color.yellow))
        else:
            self.debug_text.text = msg

    def _move_select_border_to_cursor(self) -> None:
        if self._mp_active and self.char_buttons:
            ls = net_manager.local_slot
            if self._mp_cursors.get(ls) != self.char_cursor_idx:
                self._mp_cursors[ls] = self.char_cursor_idx
                net_manager.broadcast_or_send({"type": "mp_cursor", "slot": ls, "idx": self.char_cursor_idx})
            self._refresh_mp_cursors()
        if not self.char_buttons or self.select_border is None:
            return
        target = self.char_buttons[self.char_cursor_idx]["entity"]
        self.tweens.add(
            self.select_border, "TweenToSelectedX", self.select_border.x, target.x, 0.14, "swingTo",
            setter=lambda v: setattr(self.select_border, "x", v),
        )
        self.tweens.add(
            self.select_border, "TweenToSelectedY", self.select_border.y, target.y, 0.14, "swingTo",
            setter=lambda v: setattr(self.select_border, "y", v),
        )

    def _move_mg_highlight_to_cursor(self) -> None:
        if not self.minigame_buttons or self.mg_highlight is None:
            return
        cur = self.minigame_buttons[self.mg_cursor_idx]
        tx = cur.get("target_x", cur["entity"].x)
        ty = cur.get("card_y", cur["entity"].y)
        hl = self.mg_highlight
        def _set_hl_attr(attr: str, v: float, h=hl) -> None:
            if h is not None and h is self.mg_highlight:
                try:
                    setattr(h, attr, v)
                except Exception:
                    pass

        self.tweens.add(
            hl, "MgHlX", hl.x, tx, 0.14, "swingTo",
            setter=lambda v, h=hl: _set_hl_attr("x", v, h),
        )
        self.tweens.add(
            hl, "MgHlY", hl.y, ty, 0.14, "swingTo",
            setter=lambda v, h=hl: _set_hl_attr("y", v, h),
        )
        self.mg_highlight.scale = (cur["card_w"] + 0.022, cur["card_h"] + 0.022)

    def update(self, dt: float) -> None:
        super().update(dt)
        if self.manager.current is not self:
            return
        if self._mp_active:
            for m in net_manager.poll_messages():
                mtype = m.get("type")
                if mtype == "mp_cursor":
                    s = int(m.get("slot", 0))
                    if s and s != net_manager.local_slot:
                        self._mp_cursors[s] = int(m.get("idx", 0))
                        self._refresh_mp_cursors()
                elif mtype == "mp_pick":
                    s = int(m.get("slot", 0))
                    ch = str(m.get("char", ""))
                    if s and ch:
                        self._apply_mp_pick(s, ch)
                        if net_manager.mode == "host":
                            net_manager.broadcast_or_send({"type": "mp_slots", "slots": list(self.slot_chars), "picked": sorted(self._mp_picked_slots)})
                elif mtype == "mp_slots":
                    incoming_slots = m.get("slots", [])
                    if isinstance(incoming_slots, list) and len(incoming_slots) == 4:
                        self.slot_chars = [str(x) for x in incoming_slots]
                    self._mp_picked_slots = {int(x) for x in m.get("picked", [])}
                    if all(s in self._mp_picked_slots for s in self._mp_human_slots):
                        self._sync_slots_to_state()
                        self.setup_submode = "READY"
                    self._refresh_portrait_overlays()
                    self._update_setup_hint_and_buttons()
                elif mtype == "mp_phase" and m.get("phase") == "select" and net_manager.mode == "client":
                    self._enter_game_selection()
                    self._refresh_mp_cursors()
                elif mtype == "mp_phase" and m.get("phase") == "setup" and net_manager.mode == "client":
                    self._return_to_game_setup()
                    self._refresh_mp_cursors()
                elif mtype == "mp_phase" and m.get("phase") == "lobby" and net_manager.mode == "client":
                    state.skip_title_to_lobby = True
                    self.manager.change_scene("TitletoGame")
                    return
                elif mtype == "exit_lobby":
                    state.skip_title_to_lobby = False
                    net_manager.reset()
                    self.manager.change_scene("TitletoGame")
                    return
                elif mtype == "mp_sfx" and m.get("pool") == "selected":
                    self._play_select_sfx(idx=int(m.get("idx", 0)), from_net=True, char_key=str(m.get("char_key", "")))
                elif mtype == "mp_sfx_req" and m.get("pool") == "selected" and net_manager.mode == "host":
                    ck = str(m.get("char_key", ""))
                    pool_p = get_char_sfx_pool(ck, "selected", SFX_TOAD_SELECTED_POOL) if ck else SFX_TOAD_SELECTED_POOL
                    idx = random.randrange(max(1, len(pool_p)))
                    self._play_select_sfx(idx=idx, from_net=True, char_key=ck)
                    net_manager.broadcast_or_send({"type": "mp_sfx", "pool": "selected", "idx": idx, "char_key": ck})
                elif mtype == "mp_cpu_count" and net_manager.mode == "client" and self._is_minigame_mode():
                    incoming_slots = m.get("slots", [])
                    if isinstance(incoming_slots, list) and len(incoming_slots) == 4:
                        self.slot_chars = [str(x) for x in incoming_slots]
                    self._mp_picked_slots = {int(x) for x in m.get("picked", [])}
                    self._apply_cpu_count(int(m.get("cpu_count", self.computers_count)), broadcast=False)
                elif mtype == "mp_mg_submenu" and net_manager.mode == "client":
                    self.mg_submenu_idx = int(m.get("submenu", 0)) % len(MINIGAME_SUBMENUS)
                    if self.menu_phase == "SELECT" and state.StoredValues.GameValues.Location == "MiniGameSelect":
                        self._build_mg_submenu(direction=int(m.get("dir", 1)))
                elif mtype == "mp_mg_teams" and net_manager.mode == "client":
                    if "solo_slot" in m:
                        state.mg_1v3_solo_slot = max(1, min(4, int(m.get("solo_slot", 1))))
                    if isinstance(m.get("team_a"), list):
                        state.mg_2v2_team_a = [int(x) for x in m.get("team_a", [1, 2])[:2]]
                    self._sanitize_team_state()
                    self._refresh_team_setter()
                elif mtype == "mp_boss_count" and net_manager.mode == "client":
                    self._boss_count = max(1, min(5, int(m.get("count", self._boss_count))))
                    state.scramble_bosses_total = self._boss_count
                    if self._boss_val_txt is not None:
                        self._boss_val_txt.text = str(self._boss_count)
                elif mtype == "mp_mg_shuffle" and net_manager.mode == "client":
                    mode_s = str(m.get("mode", "structured") or "structured").lower()
                    if mode_s not in ("structured", "all"):
                        mode_s = "structured"
                    self._mg_shuffle_mode = mode_s
                    state.scramble_mg_shuffle = mode_s
                    if self._shuffle_val_txt is not None:
                        self._shuffle_val_txt.text = "ALL (NO BOSSES)" if mode_s == "all" else "STRUCTURED"
                    if self._shuffle_toggle_btn is not None:
                        btn_rgb = (56, 168, 76, 245) if mode_s == "all" else (62, 114, 198, 245)
                        self._shuffle_toggle_btn.color = color.rgba(*color_rgb(*btn_rgb))
                elif mtype == "mp_launch" and net_manager.mode == "client":
                    if "solo_slot" in m:
                        state.mg_1v3_solo_slot = max(1, min(4, int(m.get("solo_slot", 1))))
                    if isinstance(m.get("team_a"), list):
                        state.mg_2v2_team_a = [int(x) for x in m.get("team_a", [1, 2])[:2]]
                    self._sanitize_team_state()
                    if "boss_count" in m:
                        self._boss_count = max(1, min(5, int(m.get("boss_count", 3))))
                        state.scramble_bosses_total = self._boss_count
                        state.scramble_bosses_defeated = 0
                    if "mg_shuffle" in m:
                        mode_s = str(m.get("mg_shuffle", "structured") or "structured").lower()
                        self._mg_shuffle_mode = mode_s if mode_s in ("structured", "all") else "structured"
                        state.scramble_mg_shuffle = self._mg_shuffle_mode
                    self._launch_minigame(
                        str(m.get("game_id", "You win some..")),
                        style=str(m.get("style", "FFA")),
                        standalone_duel=bool(m.get("standalone_duel", False)),
                        participants=m.get("participants"),
                    )
                    return
            # Re-disable P2/P3/P4 controls once Character Select ends (during Minigame/Map Select)
            if self.menu_phase == "SETUP":
                self._refresh_mp_cursors()
            if self.exit_lobby_btn is not None and self.menu_phase != "TRANSITION":
                mul = 1.08 if self.exit_lobby_btn.hovered else 1.0
                self.exit_lobby_btn.scale_x = lerp(self.exit_lobby_btn.scale_x, self._exit_lobby_base_scale[0] * mul, min(1.0, dt * 14))
                self.exit_lobby_btn.scale_y = lerp(self.exit_lobby_btn.scale_y, self._exit_lobby_base_scale[1] * mul, min(1.0, dt * 14))
                if self.exit_lobby_btn.hovered and mouse.left:
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "exit_lobby"})
                        import time as _t; _t.sleep(0.05)
                    state.skip_title_to_lobby = False
                    net_manager.reset()
                    self.manager.change_scene("TitletoGame")
                    return
            if net_manager.mode == "client" and self.menu_phase == "SELECT":
                if self.header_text is not None and "Waiting for Host" not in self.header_text.text:
                    loc = state.StoredValues.GameValues.Location
                    if loc in ("ScrambleGameSelect", "ClassicGameSelect"):
                        self.header_text.text = "Waiting for Host to pick a map..."
                    else:
                        sub_title = MINIGAME_SUBMENUS[self.mg_submenu_idx % len(MINIGAME_SUBMENUS)]["title"]
                        self.header_text.text = f"Waiting for Host...  •  {sub_title}"
                return
        self._set_bg_by_location()
        inp = self.manager.input

        if inp.button_pressed(1, "Click_Stick_Right"):
            self._show_debug_overlay()

        pressed_now = bool(mouse.left)
        just_clicked = pressed_now and not self._mouse_was_down
        self._mouse_was_down = pressed_now
        mx, my = float(mouse.x), float(mouse.y)
        mouse_moved = abs(mx - self._last_mouse_pos[0]) > 0.002 or abs(my - self._last_mouse_pos[1]) > 0.002
        self._last_mouse_pos = (mx, my)

        if self.menu_phase == "TRANSITION":
            return

        if self.menu_phase == "SETUP":
            if inp.button_just_released(1, "BACK"):
                if self._mp_active and net_manager.mode in ("host", "client"):
                    return  # Use the Back / Exit Lobby buttons in multiplayer so Esc never kicks the room
                self.manager.change_scene("TitletoGame")
                return

            acts = self._visible_setup_actions()
            if acts:
                self.action_cursor_idx = max(0, min(self.action_cursor_idx, len(acts) - 1))

            # Row 0 = portraits, Row 1 = bottom buttons
            if inp.axis_pushed_once(1, "Up"):
                self.setup_row = 0
            elif inp.axis_pushed_once(1, "Down") and acts:
                self.setup_row = 1

            if self.setup_row == 0 and self.char_buttons:
                if inp.axis_pushed_once(1, "Left"):
                    self.char_cursor_idx = (self.char_cursor_idx - 1) % len(self.char_buttons)
                    self._move_select_border_to_cursor()
                elif inp.axis_pushed_once(1, "Right"):
                    self.char_cursor_idx = (self.char_cursor_idx + 1) % len(self.char_buttons)
                    self._move_select_border_to_cursor()
            elif self.setup_row == 1 and acts:
                if inp.axis_pushed_once(1, "Left"):
                    self.action_cursor_idx = (self.action_cursor_idx - 1) % len(acts)
                elif inp.axis_pushed_once(1, "Right"):
                    self.action_cursor_idx = (self.action_cursor_idx + 1) % len(acts)

            # Mouse hover & click on portraits
            for idx, item in enumerate(self.char_buttons):
                if item["entity"].hovered:
                    if mouse_moved:
                        self.setup_row = 0
                        if self.char_cursor_idx != idx:
                            self.char_cursor_idx = idx
                            self._move_select_border_to_cursor()
                    if just_clicked:
                        self._pick_portrait(item)
                        break

            # Mouse hover & click on bottom buttons
            for a_idx, (act_id, btn) in enumerate(acts):
                hov = bool(btn["bg"].hovered)
                if mouse_moved and hov:
                    self.setup_row = 1
                    self.action_cursor_idx = a_idx
                is_focus = (self.setup_row == 1 and self.action_cursor_idx == a_idx) or hov
                self._set_btn_focus(btn, is_focus)
                if hov and just_clicked:
                    if act_id == "BACK":
                        if self._mp_active and net_manager.mode == "host":
                            net_manager.broadcast_or_send({"type": "mp_phase", "phase": "lobby"})
                            state.skip_title_to_lobby = True
                        self.manager.change_scene("TitletoGame")
                    elif act_id == "CPU_COUNT":
                        self._cycle_cpu_count()
                    elif act_id == "ASSIGN_CPU":
                        self._start_assign_cpu_mode()
                    elif act_id == "CONFIRM":
                        self._confirm_game_setup()
                    return

            # A / Enter action
            if inp.button_just_released(1, "A"):
                if self.setup_row == 0 and self.char_buttons:
                    self._pick_portrait(self.char_buttons[self.char_cursor_idx])
                elif self.setup_row == 1 and acts:
                    act_id = acts[self.action_cursor_idx][0]
                    if act_id == "BACK":
                        if self._mp_active and net_manager.mode == "host":
                            net_manager.broadcast_or_send({"type": "mp_phase", "phase": "lobby"})
                            state.skip_title_to_lobby = True
                        self.manager.change_scene("TitletoGame")
                    elif act_id == "CPU_COUNT":
                        self._cycle_cpu_count()
                    elif act_id == "ASSIGN_CPU":
                        self._start_assign_cpu_mode()
                    elif act_id == "CONFIRM":
                        self._confirm_game_setup()
            return

        # --- GAME SELECTION PHASE ---
        if inp.button_just_released(1, "BACK"):
            if self._mp_active and net_manager.mode == "client":
                return
            if self._mp_active and net_manager.mode == "host":
                net_manager.broadcast_or_send({"type": "mp_phase", "phase": "setup"})
            self._return_to_game_setup()
            return

        loc = state.StoredValues.GameValues.Location
        can_use_back = not (self._mp_active and net_manager.mode == "client")
        can_edit_teams = (
            loc == "MiniGameSelect"
            and self._minigame_menu_spawned
            and not self._entering_minigame
            and bool(self._team_pills)
            and can_use_back
        )

        # Read directional presses ONCE per frame so cards -> team setter -> back button never fight!
        pressed_down = inp.axis_pushed_once(1, "Down")
        pressed_up = inp.axis_pushed_once(1, "Up")
        pressed_left = inp.axis_pushed_once(1, "Left") if self._team_focus else False
        pressed_right = inp.axis_pushed_once(1, "Right") if self._team_focus else False

        if not can_edit_teams and self._team_focus:
            self._team_focus = False

        if can_use_back:
            if self._select_back_focused:
                if pressed_up:
                    self._select_back_focused = False
                    if can_edit_teams:
                        self._team_focus = True
                        self._team_cursor = max(0, min(len(self._team_pills) - 1, self._team_cursor))
            elif self._team_focus:
                if pressed_down:
                    self._team_focus = False
                    self._select_back_focused = True
            else:
                if pressed_down:
                    if can_edit_teams:
                        self._team_focus = True
                        self._team_cursor = max(0, min(len(self._team_pills) - 1, self._team_cursor))
                    else:
                        self._select_back_focused = True
        else:
            self._select_back_focused = False

        back_hov = False
        if self.select_back_btn and self.select_back_btn.get("bg") is not None:
            try:
                back_hov = bool(self.select_back_btn["bg"].hovered)
            except Exception:
                back_hov = False
        if mouse_moved and back_hov and can_use_back:
            self._select_back_focused = True
            self._team_focus = False
        self._set_btn_focus(self.select_back_btn, back_hov or self._select_back_focused)
        if can_use_back and (
            (back_hov and just_clicked)
            or (self._select_back_focused and inp.button_just_released(1, "A"))
        ):
            self._select_back_focused = False
            if self._mp_active and net_manager.mode == "host":
                net_manager.broadcast_or_send({"type": "mp_phase", "phase": "setup"})
            self._return_to_game_setup()
            return

        # Keep team pill highlight visuals synced even while Back button is focused
        if can_edit_teams:
            n_pills = len(self._team_pills)
            self._team_cursor = max(0, min(n_pills - 1, self._team_cursor))
            for pi, pill in enumerate(self._team_pills):
                pbg = pill.get("bg")
                phl = pill.get("hl")
                if pbg is None:
                    continue
                foc = self._team_focus and (pi == self._team_cursor)
                bs = pill.get("base_scale")
                if bs is not None:
                    mul = 1.10 if foc else 1.0
                    pbg.scale_x = bs[0] * mul
                    pbg.scale_y = bs[1] * mul
                if phl is not None:
                    phl.enabled = bool(foc)

        if self._select_back_focused:
            if mouse_moved and not back_hov:
                self._select_back_focused = False
            else:
                return

        if loc == "MiniGameSelect":
            if self._minigame_menu_spawned and not self._entering_minigame:
                # Arrow button hover & click (also Q/E or LB/RB)
                prev_hov = bool(self.mg_prev_btn and self.mg_prev_btn["bg"].hovered)
                next_hov = bool(self.mg_next_btn and self.mg_next_btn["bg"].hovered)
                self._set_btn_focus(self.mg_prev_btn, prev_hov)
                self._set_btn_focus(self.mg_next_btn, next_hov)
                if can_edit_teams:
                    n_pills = len(self._team_pills)
                    if just_clicked:
                        for pi, pill in enumerate(self._team_pills):
                            if pill["bg"] is not None and pill["bg"].hovered:
                                self._team_cursor = pi
                                self._on_team_pill_clicked(int(pill["slot"]))
                                return
                    if self._team_focus:
                        if pressed_left:
                            self._team_cursor = (self._team_cursor - 1) % n_pills
                            return
                        if pressed_right:
                            self._team_cursor = (self._team_cursor + 1) % n_pills
                            return
                        if pressed_up or inp.button_just_released(1, "B"):
                            self._team_focus = False
                            return
                        if inp.button_just_released(1, "A"):
                            self._on_team_pill_clicked(int(self._team_pills[self._team_cursor]["slot"]))
                            return
                        return
                if prev_hov and just_clicked:
                    self._switch_mg_submenu(-1)
                    return
                if next_hov and just_clicked:
                    self._switch_mg_submenu(1)
                    return
                if inp.button_just_released(1, "LB") or inp.button_just_released(1, "L1"):
                    self._switch_mg_submenu(-1)
                    return
                if inp.button_just_released(1, "RB") or inp.button_just_released(1, "R1"):
                    self._switch_mg_submenu(1)
                    return

                if self.minigame_buttons:
                    hovered_mg = None
                    for idx, item in enumerate(self.minigame_buttons):
                        if item["entity"].hovered or (item.get("card_frame") and item["card_frame"].hovered):
                            hovered_mg = item
                            if mouse_moved and self.mg_cursor_idx != idx:
                                self.mg_cursor_idx = idx
                                self._move_mg_highlight_to_cursor()
                            break

                    if inp.axis_pushed_once(1, "Left"):
                        if self.mg_cursor_idx == 0:
                            self._switch_mg_submenu(-1)
                            return
                        self.mg_cursor_idx -= 1
                        self._move_mg_highlight_to_cursor()
                    elif inp.axis_pushed_once(1, "Right"):
                        if self.mg_cursor_idx >= len(self.minigame_buttons) - 1:
                            self._switch_mg_submenu(1)
                            return
                        self.mg_cursor_idx += 1
                        self._move_mg_highlight_to_cursor()

                    active_mg = self.minigame_buttons[self.mg_cursor_idx]
                    chosen = hovered_mg if (hovered_mg is not None and just_clicked) else None
                    if chosen is not None and not chosen["locked"]:
                        cfg = chosen["cfg"]
                        self._launch_minigame(
                            cfg["GameID"],
                            style=cfg.get("style", "FFA"),
                            standalone_duel=bool(cfg.get("is_duel", False)),
                        )
                    elif inp.button_just_released(1, "A") and not active_mg["locked"]:
                        cfg = active_mg["cfg"]
                        self._launch_minigame(
                            cfg["GameID"],
                            style=cfg.get("style", "FFA"),
                            standalone_duel=bool(cfg.get("is_duel", False)),
                        )
        else:
            if self._maps_spawned and self.map_buttons:
                # Host/local boss counter adjustment (- / + buttons, or Left/Right when only 1 map)
                can_edit_boss = (net_manager.mode != "client")
                delta_boss = 0
                if can_edit_boss:
                    if self._boss_minus_btn is not None and self._boss_minus_btn.hovered and just_clicked:
                        delta_boss = -1
                    elif self._boss_plus_btn is not None and self._boss_plus_btn.hovered and just_clicked:
                        delta_boss = 1
                    elif inp.button_just_pressed(1, "Click_Stick_Left"):
                        delta_boss = -1
                    elif inp.button_just_pressed(1, "Click_Stick_Right"):
                        delta_boss = 1
                    elif len(self.map_buttons) == 1:
                        if inp.axis_pushed_once(1, "Left"):
                            delta_boss = -1
                        elif inp.axis_pushed_once(1, "Right"):
                            delta_boss = 1
                if delta_boss != 0:
                    new_bc = max(1, min(5, int(self._boss_count) + delta_boss))
                    if new_bc != self._boss_count:
                        self._boss_count = new_bc
                        state.scramble_bosses_total = new_bc
                        if self._boss_val_txt is not None:
                            self._boss_val_txt.text = str(new_bc)
                        if self._mp_active and net_manager.mode == "host":
                            net_manager.broadcast_or_send({"type": "mp_boss_count", "count": new_bc})
                # Minigame Shuffle toggle (click button or press X)
                toggle_shuffle = False
                if can_edit_boss:
                    if self._shuffle_toggle_btn is not None and self._shuffle_toggle_btn.hovered and just_clicked:
                        toggle_shuffle = True
                    elif inp.button_just_pressed(1, "X"):
                        toggle_shuffle = True
                if toggle_shuffle:
                    new_mode = "all" if self._mg_shuffle_mode != "all" else "structured"
                    self._mg_shuffle_mode = new_mode
                    state.scramble_mg_shuffle = new_mode
                    if self._shuffle_val_txt is not None:
                        self._shuffle_val_txt.text = "ALL (NO BOSSES)" if new_mode == "all" else "STRUCTURED"
                    if self._shuffle_toggle_btn is not None:
                        btn_rgb = (56, 168, 76, 245) if new_mode == "all" else (62, 114, 198, 245)
                        self._shuffle_toggle_btn.color = color.rgba(*color_rgb(*btn_rgb))
                    if self._mp_active and net_manager.mode == "host":
                        net_manager.broadcast_or_send({"type": "mp_mg_shuffle", "mode": new_mode})
                if len(self.map_buttons) > 1:
                    if inp.axis_pushed_once(1, "Left"):
                        self.map_cursor_idx = (self.map_cursor_idx - 1) % len(self.map_buttons)
                    elif inp.axis_pushed_once(1, "Right"):
                        self.map_cursor_idx = (self.map_cursor_idx + 1) % len(self.map_buttons)

                for idx, mb in enumerate(self.map_buttons):
                    hov = bool(mb["btn"]["bg"].hovered)
                    if mouse_moved and hov:
                        self.map_cursor_idx = idx
                    self._set_btn_focus(mb["btn"], idx == self.map_cursor_idx)
                    if hov and just_clicked:
                        chosen = mb["cfg"]
                        self._launch_minigame(chosen["id"])
                        break

                if inp.button_just_released(1, "A"):
                    chosen = self.map_buttons[self.map_cursor_idx]["cfg"]
                    self._launch_minigame(chosen["id"])

    def on_exit(self) -> None:
        self._mp_cursor_badges.clear()
        self._mp_cursor_texts.clear()
        for s in self.selected_sfx:
            try:
                s.stop()
            except Exception:
                pass
        self.selected_sfx.clear()
        self.select_back_btn = None
        self.mg_prev_btn = None
        self.mg_next_btn = None
        self.exit_lobby_btn = None
        self.setup_back_btn = None
        self.cpu_count_btn = None
        self.assign_cpu_btn = None
        self.setup_confirm_btn = None
        self.char_buttons.clear()
        self._clear_team_setter()
        self.minigame_buttons.clear()
        self.map_buttons.clear()
        super().on_exit()
