"""Redesigned Party-Game Multiplayer Menu with Server Browser & Room Codes (no IP addresses shown)."""

from __future__ import annotations

from typing import Any

from ursina import Entity, Text, Button, InputField, window, camera, color, destroy
from ursina.shaders import unlit_shader

from scenes.base import BaseScene
from state import state
from network import net_manager, DEFAULT_PORT
from coords import gd_ui_size_to_ursina, color_rgb
from data.assets import (
    TEX_SETTINGS_PANEL,
    TEX_TITLE_BG_STRIPES,
    TEX_BACK_BUTTON,
    TEX_START_BUTTON,
    TEX_MP_CREATE_BTN,
    TEX_MP_JOIN_CODE_BTN,
    TEX_MP_REFRESH_BTN,
    TEX_MP_JOIN_ROW_BTN,
    TEX_MP_BROWSER_PANEL,
    TEX_MP_ROW_CARD,
    TEX_MP_CODE_BOX,
    TEX_MP_SLOT_CARD,
    TEX_MP_CODE_BADGE,
    TEX_CHAR_PICK,
    FONT_PARTY_CONFETTI,
)

# Matching Character Select palette (P1 Blue, P2 Red, P3 Green, P4 Yellow)
_SLOT_ACCENT = {
    1: color_rgb(90, 175, 255),
    2: color_rgb(255, 98, 98),
    3: color_rgb(92, 232, 128),
    4: color_rgb(255, 224, 82),
}
_DEFAULT_CHARS = {1: "RedToad", 2: "BlueToad", 3: "GreenToad", 4: "YellowToad"}
_PORTRAIT_KEYS = {1: "ToadR", 2: "ToadB", 3: "ToadG", 4: "ToadY"}


def _make_glossy_btn(parent_list: list[Entity], tex: str, pos: tuple[float, float], scale: tuple[float, float], on_click) -> Button:
    btn = Button(
        parent=camera.ui,
        model="quad",
        texture=tex,
        color=color.white,
        highlight_color=color.rgba(*color_rgb(255, 255, 230)),
        pressed_color=color.rgba(*color_rgb(215, 215, 215)),
        position=pos,
        scale=scale,
        shader=unlit_shader,
        z=-0.12,
    )
    btn.on_click = on_click
    btn._base_scale = (scale[0], scale[1])  # type: ignore[attr-defined]
    parent_list.append(btn)
    return btn


class MultiplayerMenuScene(BaseScene):
    name = "MultiplayerMenu"

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self._mode_view: str = "browser"  # "browser" | "lobby"
        self._view_entities: list[Entity] = []
        self._browser_row_entities: list[Entity] = []
        self._hover_btns: list[Button] = []

        self.status_text: Text | None = None
        self.title_text: Text | None = None
        self.code_field: InputField | None = None
        self.slot_cards: dict[int, dict[str, Any]] = {}
        self.room_code_text: Text | None = None
        self.start_btn: Button | None = None
        self.back_btn: Button | None = None
        self._empty_browser_text: Text | None = None
        self._room_refresh_timer: float = 0.0
        self._last_rooms_sig: tuple[Any, ...] = ()

    def on_enter(self) -> None:
        from scenes.menu_select_2d import ensure_menu_music
        ensure_menu_music()
        window.color = color.rgba(*color_rgb(56, 148, 245))
        camera.rotation = (0, 0, 0)
        self._hover_btns.clear()
        self._view_entities.clear()
        self._browser_row_entities.clear()
        self.slot_cards.clear()

        # Striped party backdrop matching Title & Character Select
        sw, sh = gd_ui_size_to_ursina(820, 490)
        self.track(Entity(
            parent=camera.ui, model="quad", texture=TEX_TITLE_BG_STRIPES,
            position=(0, 0, 0.4), scale=(sw, sh), shader=unlit_shader,
            color=color.rgba(*color_rgb(130, 200, 255, 130)),
        ))

        # Main royal-blue & gold frame panel
        pw, ph = gd_ui_size_to_ursina(660, 428)
        self.track(Entity(
            parent=camera.ui, model="quad", texture=TEX_SETTINGS_PANEL,
            position=(0, 0, 0.1), scale=(pw, ph), shader=unlit_shader,
        ))

        # Header title with crisp dark drop shadow
        self.track(Text(
            text="MULTIPLAYER", origin=(0, 0), position=(0.004, 0.318),
            scale=1.9, color=color.rgba(*color_rgb(20, 48, 108, 190)),
            font=FONT_PARTY_CONFETTI, z=-0.05,
        ))
        self.title_text = self.track(Text(
            text="MULTIPLAYER", origin=(0, 0), position=(0, 0.324),
            scale=1.9, color=color.rgba(*color_rgb(255, 224, 72)),
            font=FONT_PARTY_CONFETTI, z=-0.06,
        ))

        self.status_text = self.track(Text(
            text="Browse nearby rooms or enter a room code",
            origin=(0, 0), position=(0, 0.246),
            scale=0.88, color=color.rgba(*color_rgb(236, 248, 255)),
            font=FONT_PARTY_CONFETTI, z=-0.06,
        ))

        # Persistent glossy BACK button (bottom-right)
        self.back_btn = _make_glossy_btn(
            self._hover_btns, TEX_BACK_BUTTON, (0.34, -0.335), (0.24, 0.088), self._on_back
        )
        self.track(self.back_btn)

        # Start LAN room discovery
        net_manager.start_browser()
        self._build_browser_view()

    def _clear_view(self) -> None:
        self._clear_browser_rows()
        for e in self._view_entities:
            if e in self._hover_btns:
                self._hover_btns.remove(e)  # type: ignore[arg-type]
            try:
                destroy(e)
            except Exception:
                pass
        self._view_entities.clear()
        self.code_field = None
        self.slot_cards.clear()
        self.room_code_text = None
        self.start_btn = None
        self._empty_browser_text = None
        self._last_rooms_sig = ()

    def _clear_browser_rows(self) -> None:
        for e in self._browser_row_entities:
            if e in self._hover_btns:
                self._hover_btns.remove(e)  # type: ignore[arg-type]
            try:
                destroy(e)
            except Exception:
                pass
        self._browser_row_entities.clear()

    def _set_status(self, msg: str, rgb: tuple[int, int, int] = (236, 248, 255)) -> None:
        if self.status_text is not None:
            self.status_text.text = msg
            self.status_text.color = color.rgba(*color_rgb(*rgb))

    # ── View 1: Server Browser & Room Code ────────────────────────────────
    def _build_browser_view(self) -> None:
        self._clear_view()
        self._mode_view = "browser"
        if self.title_text is not None:
            self.title_text.text = "MULTIPLAYER"
        self._set_status("Pick a nearby room below or enter a 5-letter room code")

        # Top action row: CREATE ROOM (left) | ROOM CODE box + JOIN (right)
        create_btn = _make_glossy_btn(
            self._hover_btns, TEX_MP_CREATE_BTN, (-0.315, 0.145), (0.37, 0.104), self._on_create_lobby
        )
        self._view_entities.append(create_btn)

        # Cream rounded pill backing for Room Code input
        code_bg = Entity(
            parent=camera.ui, model="quad", texture=TEX_MP_CODE_BOX,
            position=(0.145, 0.145, -0.02), scale=(0.30, 0.090), shader=unlit_shader,
        )
        self._view_entities.append(code_bg)

        code_lbl = Text(
            text="ROOM CODE", origin=(0, 0), position=(0.145, 0.205),
            scale=0.68, color=color.rgba(*color_rgb(255, 224, 92)),
            font=FONT_PARTY_CONFETTI, z=-0.06,
        )
        self._view_entities.append(code_lbl)

        self.code_field = InputField(
            default_value="", position=(0.145, 0.145, -0.08),
            scale=(0.24, 0.060), max_lines=1,
            color=color.rgba(255, 255, 255, 0),
        )
        try:
            self.code_field.text_field.text_entity.color = color.rgba(*color_rgb(38, 48, 86))
            self.code_field.text_field.text_entity.font = FONT_PARTY_CONFETTI
            self.code_field.text_field.text_entity.scale = 1.25
        except Exception:
            pass
        self._view_entities.append(self.code_field)

        join_btn = _make_glossy_btn(
            self._hover_btns, TEX_MP_JOIN_CODE_BTN, (0.405, 0.145), (0.195, 0.088), self._on_join_by_code
        )
        self._view_entities.append(join_btn)

        # Inset royal-blue Server Browser panel
        browser_panel = Entity(
            parent=camera.ui, model="quad", texture=TEX_MP_BROWSER_PANEL,
            position=(0, -0.095, 0.01), scale=(1.02, 0.365), shader=unlit_shader,
        )
        self._view_entities.append(browser_panel)

        hdr = Text(
            text="NEARBY ROOMS", origin=(-0.5, 0), position=(-0.455, 0.045),
            scale=0.92, color=color.rgba(*color_rgb(255, 226, 98)),
            font=FONT_PARTY_CONFETTI, z=-0.06,
        )
        self._view_entities.append(hdr)

        refresh_btn = _make_glossy_btn(
            self._hover_btns, TEX_MP_REFRESH_BTN, (0.37, 0.045), (0.185, 0.068), self._on_refresh_rooms
        )
        self._view_entities.append(refresh_btn)

        self._empty_browser_text = Text(
            text="Searching for nearby rooms...\nCreate a room or enter a room code to play!",
            origin=(0, 0), position=(0, -0.105),
            scale=0.84, color=color.rgba(*color_rgb(198, 224, 255)),
            font=FONT_PARTY_CONFETTI, z=-0.06,
        )
        self._view_entities.append(self._empty_browser_text)

        self._room_refresh_timer = 0.0
        self._refresh_browser_list(force=True)

    def _refresh_browser_list(self, force: bool = False) -> None:
        if self._mode_view != "browser":
            return
        rooms = net_manager.list_rooms()
        sig = tuple((r["code"], r["name"], r["players"], r["max"], r["status"]) for r in rooms)
        if not force and sig == self._last_rooms_sig:
            return
        self._last_rooms_sig = sig
        self._clear_browser_rows()

        if self._empty_browser_text is not None:
            self._empty_browser_text.visible = len(rooms) == 0

        for idx, room in enumerate(rooms[:3]):
            ry = -0.045 - idx * 0.088
            row_bg = Entity(
                parent=camera.ui, model="quad", texture=TEX_MP_ROW_CARD,
                position=(0, ry, -0.02), scale=(0.94, 0.078), shader=unlit_shader,
            )
            self._browser_row_entities.append(row_bg)

            code_txt = Text(
                text=room["code"], origin=(-0.5, 0), position=(-0.435, ry),
                scale=1.02, color=color.rgba(*color_rgb(255, 226, 86)),
                font=FONT_PARTY_CONFETTI, z=-0.07,
            )
            self._browser_row_entities.append(code_txt)

            name_txt = Text(
                text=room["name"], origin=(-0.5, 0), position=(-0.275, ry),
                scale=0.90, color=color.white,
                font=FONT_PARTY_CONFETTI, z=-0.07,
            )
            self._browser_row_entities.append(name_txt)

            count_txt = Text(
                text=f'{room["players"]}/{room["max"]} PLAYERS', origin=(0, 0), position=(0.095, ry),
                scale=0.80, color=color.rgba(*color_rgb(165, 255, 190)),
                font=FONT_PARTY_CONFETTI, z=-0.07,
            )
            self._browser_row_entities.append(count_txt)

            status_txt = Text(
                text=room["status"].upper(), origin=(0, 0), position=(0.255, ry),
                scale=0.72, color=color.rgba(*color_rgb(210, 232, 255)),
                font=FONT_PARTY_CONFETTI, z=-0.07,
            )
            self._browser_row_entities.append(status_txt)

            room_code = room["code"]
            row_btn = _make_glossy_btn(
                self._hover_btns, TEX_MP_JOIN_ROW_BTN, (0.39, ry), (0.14, 0.058),
                lambda rc=room_code: self._join_code(rc),
            )
            self._browser_row_entities.append(row_btn)

    # ── View 2: Inside a Lobby (Room Code Badge + 2×2 Player Slot Cards) ──
    def _build_lobby_view(self) -> None:
        self._clear_view()
        self._mode_view = "lobby"
        if self.title_text is not None:
            self.title_text.text = "PARTY LOBBY"

        is_host = (net_manager.mode == "host")
        if is_host:
            if net_manager.using_relay:
                self._set_status("ONLINE (Relay) — Share your room code to play!", (160, 255, 185))
            elif net_manager.relay_error:
                err_short = net_manager.relay_error
                if len(err_short) > 68:
                    err_short = err_short[:65] + "..."
                self._set_status(f"LAN ONLY — Relay failed: {err_short}", (255, 165, 110))
            else:
                self._set_status("LAN ONLY — Share your room code on the same network.", (255, 224, 120))
        else:
            self._set_status("Connected! Waiting for host to start the match...", (160, 255, 185))

        # Big celebratory gold Room Code badge (NO IP address!)
        badge = Entity(
            parent=camera.ui, model="quad", texture=TEX_MP_CODE_BADGE,
            position=(0, 0.165, -0.02), scale=(0.48, 0.095), shader=unlit_shader,
        )
        self._view_entities.append(badge)

        code_val = net_manager.room_code or "-----"
        self.room_code_text = Text(
            text=f"ROOM CODE:  {code_val}", origin=(0, 0), position=(0, 0.166),
            scale=1.18, color=color.rgba(*color_rgb(64, 30, 6)),
            font=FONT_PARTY_CONFETTI, z=-0.07,
        )
        self._view_entities.append(self.room_code_text)

        # 2×2 glossy Player Slot Cards
        positions = [(-0.245, 0.015), (0.245, 0.015), (-0.245, -0.170), (0.245, -0.170)]
        for slot, (cx, cy) in enumerate(positions, start=1):
            card = Entity(
                parent=camera.ui, model="quad", texture=TEX_MP_SLOT_CARD,
                position=(cx, cy, -0.02), scale=(0.45, 0.165), shader=unlit_shader,
            )
            self._view_entities.append(card)

            char_key = _DEFAULT_CHARS[slot]
            portrait_tex = TEX_CHAR_PICK.get(_PORTRAIT_KEYS[slot])
            portrait = Entity(
                parent=camera.ui, model="quad", texture=portrait_tex,
                position=(cx - 0.145, cy, -0.06), scale=(0.115, 0.115), shader=unlit_shader,
            )
            self._view_entities.append(portrait)

            accent = _SLOT_ACCENT[slot]
            slot_lbl = Text(
                text=f"P{slot}", origin=(-0.5, 0), position=(cx - 0.070, cy + 0.036),
                scale=1.22, color=color.rgba(*accent),
                font=FONT_PARTY_CONFETTI, z=-0.07,
            )
            self._view_entities.append(slot_lbl)

            name_lbl = Text(
                text="CPU (Auto-fill)", origin=(-0.5, 0), position=(cx - 0.070, cy - 0.008),
                scale=0.86, color=color.white,
                font=FONT_PARTY_CONFETTI, z=-0.07,
            )
            self._view_entities.append(name_lbl)

            role_lbl = Text(
                text="OPEN SPOT", origin=(-0.5, 0), position=(cx - 0.070, cy - 0.044),
                scale=0.70, color=color.rgba(*color_rgb(180, 212, 255)),
                font=FONT_PARTY_CONFETTI, z=-0.07,
            )
            self._view_entities.append(role_lbl)

            self.slot_cards[slot] = {
                "portrait": portrait,
                "name": name_lbl,
                "role": role_lbl,
            }

        # Host gets the glossy green START button
        if is_host:
            self.start_btn = _make_glossy_btn(
                self._hover_btns, TEX_START_BUTTON, (-0.22, -0.335), (0.31, 0.100), self._on_start_match
            )
            self._view_entities.append(self.start_btn)

        self._refresh_slots()

    # ── Actions ───────────────────────────────────────────────────────────
    def _on_refresh_rooms(self) -> None:
        net_manager.refresh_rooms()
        self._set_status("Refreshing nearby rooms...", (190, 232, 255))
        self._refresh_browser_list(force=True)

    def _on_create_lobby(self) -> None:
        try:
            net_manager.start_host(DEFAULT_PORT)
            self._build_lobby_view()
        except Exception:
            self._set_status("Could not create room right now. Please try again.", (255, 130, 130))

    def _on_join_by_code(self) -> None:
        raw = self.code_field.text if self.code_field is not None else ""
        self._join_code(raw)

    def _join_code(self, code: str) -> None:
        clean = code.strip().upper()
        if not clean:
            self._set_status("Enter a 5-letter room code first.", (255, 224, 120))
            return
        try:
            net_manager.join_by_code(clean)
            self._build_lobby_view()
        except Exception as exc:
            self._set_status(str(exc), (255, 130, 130))

    def _human_count(self) -> int:
        return sum(1 for v in net_manager.slots.values() if v.get("type") == "Human")

    def _enter_3d_lobby(self) -> None:
        cp = state.StoredValues.CharacterPlayers
        pid = state.PlayerIdentification
        for s in (1, 2, 3, 4):
            info = net_manager.slots.get(s, {"type": "CPU", "char": _DEFAULT_CHARS[s]})
            setattr(pid, f"AssignP{s}", "Human" if info.get("type") == "Human" else "Computer")
            setattr(cp, f"CharacterP{s}", info.get("char", _DEFAULT_CHARS[s]))
        state.skip_title_to_lobby = True
        self.manager.change_scene("TitletoGame")

    def _on_start_match(self) -> None:
        if self._human_count() < 2:
            self._set_status("Need at least 2 human players to start a multiplayer game!", (255, 210, 96))
            return
        if net_manager.mode == "host" and net_manager.server is not None:
            net_manager.server.status = "In Lobby"
            net_manager.server.broadcast({"type": "goto_lobby"})
        self._enter_3d_lobby()

    def _on_back(self) -> None:
        if self._mode_view == "lobby":
            net_manager.reset()
            self._build_browser_view()
        else:
            net_manager.stop_browser()
            net_manager.reset()
            self.manager.change_scene("TitletoGame")

    def _refresh_slots(self) -> None:
        if self._mode_view != "lobby":
            return
        if self.room_code_text is not None and net_manager.room_code:
            self.room_code_text.text = f"ROOM CODE:  {net_manager.room_code}"
        for slot, widgets in self.slot_cards.items():
            info = net_manager.slots.get(slot)
            is_human = bool(info and info.get("type") == "Human")
            is_you = (net_manager.mode in ("host", "client") and net_manager.local_slot == slot)
            if is_human:
                name = str(info.get("name", f"Player {slot}"))
                widgets["name"].text = f"{name}  [YOU]" if is_you else name
                widgets["name"].color = color.rgba(*color_rgb(255, 255, 255))
                widgets["role"].text = "HOST" if slot == 1 else "READY"
                widgets["role"].color = color.rgba(*color_rgb(142, 255, 168))
                widgets["portrait"].color = color.white
            else:
                widgets["name"].text = "CPU (Auto-fill)"
                widgets["name"].color = color.rgba(*color_rgb(200, 218, 245))
                widgets["role"].text = "OPEN SPOT"
                widgets["role"].color = color.rgba(*color_rgb(165, 200, 245))
                widgets["portrait"].color = color.rgba(*color_rgb(165, 180, 205))
        if net_manager.mode == "host" and self.start_btn is not None:
            hc = self._human_count()
            if hc >= 2:
                self.start_btn.color = color.white
                self._set_status(f"{hc}/4 players ready — Press START to enter the 3D Lobby!", (160, 255, 185))
            else:
                self.start_btn.color = color.rgba(*color_rgb(130, 145, 160))
                self._set_status("Waiting for at least 1 more player (need 2+ to start)...", (255, 224, 120))

    def on_exit(self) -> None:
        self._clear_view()
        self._hover_btns.clear()
        self.status_text = None
        self.title_text = None
        self.back_btn = None
        if self.manager.current is not self:
            net_manager.stop_browser()
        super().on_exit()

    def update(self, dt: float) -> None:
        super().update(dt)
        if self.manager.current is not self:
            return
        if self.manager.input.button_just_released(1, "BACK"):
            self._on_back()
            return

        # Smooth hover pop on glossy buttons
        for btn in list(self._hover_btns):
            try:
                bx, by = btn._base_scale  # type: ignore[attr-defined]
                mult = 1.06 if btn.hovered else 1.0
                tx, ty = bx * mult, by * mult
                btn.scale_x += (tx - btn.scale_x) * min(1.0, dt * 14.0)
                btn.scale_y += (ty - btn.scale_y) * min(1.0, dt * 14.0)
            except Exception:
                pass

        if self._mode_view == "browser":
            self._room_refresh_timer += dt
            if self._room_refresh_timer >= 1.2:
                self._room_refresh_timer = 0.0
                net_manager.refresh_rooms()
                self._refresh_browser_list()
            return

        # Lobby mode message pump
        msgs = net_manager.poll_messages()
        for m in msgs:
            mtype = m.get("type")
            if mtype in ("goto_lobby", "start_match"):
                self._enter_3d_lobby()
                return
            elif mtype == "error":
                self._set_status(str(m.get("msg", "Connection error")), (255, 130, 130))
        self._refresh_slots()
