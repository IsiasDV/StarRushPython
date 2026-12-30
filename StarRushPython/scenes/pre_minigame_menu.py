"""PreMinigameMenu scene — Synced Controls, How To Play, and Ready-Up screen before every minigame."""

from __future__ import annotations

import math
from typing import Any
from ursina import Entity, Text, camera, color, mouse
from ursina.shaders import unlit_shader
from panda3d.core import TransparencyAttrib

from coords import color_rgb
from data.assets import (
    FONT_PARTY_CONFETTI,
    TEX_PREMG_BG,
    TEX_PREMG_CONTROLS,
    TEX_PREMG_RULES,
    TEX_PREMG_START_BTN,
)
from network import net_manager
from scenes.base import BaseScene
from state import state

# Aspect ratios verified from attached PNGs
_BG_ASPECT = 1000.0 / 750.0      # 1.333
_PANEL_ASPECT = 720.0 / 340.0    # 2.118
_START_ASPECT = 256.0 / 128.0    # 2.000

# Minigame-specific controls & rules.
# If "split": True, renders left/right columns aligned to the panel's built-in center divider!
MINIGAME_INFO: dict[str, dict[str, Any]] = {
    "MiniGames": {
        "title": "DESERT DASH",
        "split": False,
        "controls": (
            "Move: Left Stick / WASD / Arrows\n"
            "Jump: A / Space\n"
            "Punch: X / Click"
        ),
        "rules": (
            "Run onto the matching safe platform\n"
            "before the timer hits zero!\n"
            "Punch rivals off and be the last standing."
        ),
    },
    "Unnamed1v3": {
        "title": "SOLO DESERT DASH  (1 v 3)",
        "split": True,
        "controls_left": (
            "SOLO PLAYER\n"
            "Move: Stick / WASD\n"
            "Jump: A / Space\n"
            "Dash Attack: X (1 use)"
        ),
        "controls_right": (
            "TEAM OF 3\n"
            "Move: Stick / WASD\n"
            "Jump: A / Space\n"
            "Punch: X / Click"
        ),
        "rules_left": (
            "SOLO PLAYER\n"
            "Outlast all three rivals!\n"
            "Use your one-shot Dash\n"
            "wisely to knock them off."
        ),
        "rules_right": (
            "TEAM OF 3\n"
            "Work together on the\n"
            "matching safe platforms.\n"
            "Eliminate the Solo player!"
        ),
    },
    "HideChocoSeek": {
        "title": "HIDE CHOCO SEEK  (2 v 2)",
        "split": True,
        "controls_left": (
            "HIDERS\n"
            "Pick Spot: Left / Right\n"
            "Confirm Spot: A / Enter\n"
            "(Choose quickly!)"
        ),
        "controls_right": (
            "SEEKERS\n"
            "Aim Spot: Left / Right\n"
            "Guess Spot: A / Enter\n"
            "(Pick where they hid!)"
        ),
        "rules_left": (
            "HIDERS\n"
            "Hide behind one of the 3\n"
            "ruin spots while Seekers\n"
            "are turned away. Don't get caught!"
        ),
        "rules_right": (
            "SEEKERS\n"
            "Turn back after hiding and\n"
            "pick a spot to check.\n"
            "Find the Hiders to win!"
        ),
    },
    "SwiftAscend": {
        "title": "SWIFT ASCEND",
        "split": False,
        "controls": (
            "Single Hop (+1 Step): A / Space\n"
            "Double Hop (+2 Steps): X / Right-Click\n"
            "(Watch the spike steps ahead!)"
        ),
        "rules": (
            "Race up the floating staircase first!\n"
            "Avoid landing on spike steps or you'll\n"
            "get knocked back down."
        ),
    },
    "BossStomp": {
        "title": "BOSS STOMP  (SNOMBA)",
        "split": False,
        "controls": (
            "Move: Left Stick / WASD / Arrows\n"
            "Jump / Stomp: A / Space\n"
            "Punch: X / Click"
        ),
        "rules": (
            "Dodge Snomba's attacks and deal hits\n"
            "by stomping or punching!\n"
            "Dealt the killing blow? +3 Finisher Bonus!"
        ),
    },
    "SilenceBehStreet": {
        "title": "SILENCE ON BEH STREET",
        "split": False,
        "controls": (
            "Move Forward: Hold Stick Up / W / Up\n"
            "Stop Immediately: Release Input\n"
            "Attack Beh: X / A / Click (when close)"
        ),
        "rules": (
            "Listen for Beh's audio cues — move\n"
            "during green and FREEZE on red!\n"
            "Reach Beh to strike. +3 Finisher Bonus!"
        ),
    },
}

_DEFAULT_INFO: dict[str, Any] = {
    "title": "MINIGAME READY CHECK",
    "split": False,
    "controls": "Move: Stick / WASD / Arrows\nAction: A / Space / X / Click",
    "rules": "Every player must press START to ready up!\nCPUs ready up automatically.",
}


def _set_alpha_blend(ent: Entity) -> None:
    try:
        ent.setTransparency(TransparencyAttrib.MAlpha)
    except Exception:
        pass


class PreMinigameMenuScene(BaseScene):
    """Synced rules, controls, and ready-up lobby shown before every minigame."""

    name = "PreMinigameMenu"

    def __init__(self, manager) -> None:
        super().__init__(manager)
        self.target_scene: str = "MiniGames"
        self._slots: list[dict[str, Any]] = []  # [{"slot": 1, "role": "Human"/"CPU"}]
        self._ready_slots: set[int] = set()
        self._cpu_timers: dict[int, float] = {}
        self._slot_labels: dict[int, Text] = {}
        self._start_btn: Entity | None = None
        self._start_base_scale: tuple[float, float] = (0.28, 0.28 / _START_ASPECT)
        self._status_txt: Text | None = None
        self._guard: float = 0.0
        self._launching: bool = False
        self._launch_timer: float = 0.0
        self._t: float = 0.0

    def _build_slots(self) -> list[dict[str, Any]]:
        is_mp = net_manager.mode in ("host", "client")
        pid = state.PlayerIdentification
        active_mp = {
            int(s) for s, info in (net_manager.slots or {}).items()
            if isinstance(info, dict) and info.get("type") == "Human"
        } if is_mp else set()
        out: list[dict[str, Any]] = []
        for slot in range(1, 5):
            raw = str(getattr(pid, f"AssignP{slot}", "Computer") or "Computer")
            if is_mp:
                role = "Human" if (slot == 1 or slot in active_mp) else "CPU"
            else:
                role = "Human" if raw == "Human" else "CPU"
            out.append({"slot": slot, "role": role})
        return out

    def on_enter(self) -> None:
        self.target_scene = str(getattr(state, "_pending_pre_mg_scene", "MiniGames") or "MiniGames")
        info = MINIGAME_INFO.get(self.target_scene, _DEFAULT_INFO)
        self._slots = self._build_slots()
        self._ready_slots.clear()
        self._cpu_timers.clear()
        self._slot_labels.clear()
        self._launching = False
        self._launch_timer = 0.0
        self._guard = 0.35
        self._t = 0.0

        # Staggered CPU auto-ready timers
        for idx, s in enumerate(self._slots):
            if s["role"] == "CPU":
                self._cpu_timers[int(s["slot"])] = 0.45 + idx * 0.16

        # Fullscreen background graphic
        bg = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_PREMG_BG,
            position=(0.0, 0.0, 0.10),
            scale=(max(1.85, camera.aspect_ratio * 1.05), max(1.06, 1.06)),
            shader=unlit_shader,
        ))
        _set_alpha_blend(bg)

        # Title
        self.track(Text(
            text=str(info.get("title", "MINIGAME")),
            origin=(0, 0),
            position=(0.0, 0.43, -0.50),
            scale=1.65,
            color=color.rgba(*color_rgb(255, 232, 118)),
            font=FONT_PARTY_CONFETTI,
        ))

        pw = 0.80
        ph = pw / _PANEL_ASPECT  # ~0.378

        # Controls Panel (left side slightly higher or top-left)
        ctrl_y = 0.16
        ctrl_panel = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_PREMG_CONTROLS,
            position=(-0.43, ctrl_y, -0.10),
            scale=(pw * 0.94, ph * 0.94),
            shader=unlit_shader,
        ))
        _set_alpha_blend(ctrl_panel)

        # How To Play / Rules Panel (right side)
        rules_panel = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_PREMG_RULES,
            position=(0.43, ctrl_y, -0.10),
            scale=(pw * 0.94, ph * 0.94),
            shader=unlit_shader,
        ))
        _set_alpha_blend(rules_panel)

        dark_txt = color.rgba(*color_rgb(24, 28, 42))
        if info.get("split", False):
            # Left/Right text aligned neatly on either side of each panel's center divider
            for px, l_key, r_key in (
                (-0.43, "controls_left", "controls_right"),
                (0.43, "rules_left", "rules_right"),
            ):
                self.track(Text(
                    text=str(info.get(l_key, "")),
                    origin=(0, 0),
                    position=(px - 0.185, ctrl_y - 0.025, -0.35),
                    scale=0.72,
                    color=dark_txt,
                ))
                self.track(Text(
                    text=str(info.get(r_key, "")),
                    origin=(0, 0),
                    position=(px + 0.185, ctrl_y - 0.025, -0.35),
                    scale=0.72,
                    color=dark_txt,
                ))
        else:
            # Centered clean text across each panel
            self.track(Text(
                text=str(info.get("controls", "")),
                origin=(0, 0),
                position=(-0.43, ctrl_y - 0.025, -0.35),
                scale=0.82,
                color=dark_txt,
            ))
            self.track(Text(
                text=str(info.get("rules", "")),
                origin=(0, 0),
                position=(0.43, ctrl_y - 0.025, -0.35),
                scale=0.82,
                color=dark_txt,
            ))

        # Ready status row for P1..P4
        xs = (-0.48, -0.16, 0.16, 0.48)
        for i, s in enumerate(self._slots):
            sl = int(s["slot"])
            lbl = self.track(Text(
                text=f"P{sl} ({s['role']}): WAIT",
                origin=(0, 0),
                position=(xs[i], -0.13, -0.45),
                scale=0.95,
                color=color.rgba(*color_rgb(225, 230, 245)),
            ))
            self._slot_labels[sl] = lbl

        # START ready button
        bw, bh = 0.30, 0.30 / _START_ASPECT
        self._start_base_scale = (bw, bh)
        self._start_btn = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_PREMG_START_BTN,
            collider="box",
            position=(0.0, -0.28, -0.40),
            scale=(bw, bh),
            shader=unlit_shader,
        ))
        _set_alpha_blend(self._start_btn)

        self._status_txt = self.track(Text(
            text="Press [A / Enter / Click START] when ready!",
            origin=(0, 0),
            position=(0.0, -0.41, -0.45),
            scale=0.90,
            color=color.rgba(*color_rgb(255, 244, 190)),
        ))

    def _refresh_labels(self) -> None:
        for s in self._slots:
            sl = int(s["slot"])
            lbl = self._slot_labels.get(sl)
            if lbl is None:
                continue
            rdy = sl in self._ready_slots
            tag = "READY!" if rdy else "WAIT..."
            lbl.text = f"P{sl} ({s['role']}): {tag}"
            lbl.color = (
                color.rgba(*color_rgb(120, 255, 145))
                if rdy else color.rgba(*color_rgb(225, 230, 245))
            )

    def _launch_now(self) -> None:
        setattr(state, "_skip_pre_mg_once", True)
        self.manager.change_scene(self.target_scene)

    def _poll_net(self) -> None:
        if net_manager.mode not in ("host", "client"):
            return
        for msg in net_manager.poll_messages():
            mt = msg.get("type")
            if mt == "pre_mg_ready":
                sl = int(msg.get("slot", 0) or 0)
                if 1 <= sl <= 4:
                    if bool(msg.get("ready", True)):
                        self._ready_slots.add(sl)
                    else:
                        self._ready_slots.discard(sl)
                    self._refresh_labels()
            elif mt == "pre_mg_go" and net_manager.mode == "client":
                tgt = str(msg.get("scene", self.target_scene) or self.target_scene)
                self.target_scene = tgt
                self._launch_now()
                return

    def update(self, dt: float) -> None:
        super().update(dt)
        if self.manager.current is not self:
            return
        dt = min(float(dt), 0.05)
        self._t += dt
        if self._guard > 0.0:
            self._guard = max(0.0, self._guard - dt)

        self._poll_net()
        if self.manager.current is not self:
            return

        if self._launching:
            self._launch_timer -= dt
            if self._launch_timer <= 0.0:
                self._launch_now()
            return

        # Auto-ready CPUs
        if net_manager.mode != "client":
            for sl, rem in list(self._cpu_timers.items()):
                if sl in self._ready_slots:
                    continue
                rem -= dt
                self._cpu_timers[sl] = rem
                if rem <= 0.0:
                    self._ready_slots.add(sl)
                    if net_manager.mode == "host":
                        net_manager.broadcast_or_send({
                            "type": "pre_mg_ready",
                            "slot": sl,
                            "ready": True,
                        })
            self._refresh_labels()

        # Local player ready toggle
        inp = self.manager.input
        local_slot = int(getattr(net_manager, "local_slot", 1) or 1) if net_manager.mode in ("host", "client") else 1
        btn_hov = bool(self._start_btn is not None and self._start_btn.hovered)
        clicked_start = (
            self._guard <= 0.0
            and (inp.button_just_pressed(1, "A") or (btn_hov and mouse.left))
        )
        if clicked_start:
            self._guard = 0.22
            if local_slot not in self._ready_slots:
                self._ready_slots.add(local_slot)
                if net_manager.mode in ("host", "client"):
                    net_manager.broadcast_or_send({
                        "type": "pre_mg_ready",
                        "slot": local_slot,
                        "ready": True,
                    })
                self._refresh_labels()
                if self._status_txt is not None:
                    self._status_txt.text = "Ready! Waiting for other players..."

        # Gentle pulse on START button
        if self._start_btn is not None:
            is_rdy = local_slot in self._ready_slots
            pulse = 1.0 + math.sin(self._t * 5.0) * (0.02 if is_rdy else 0.05)
            hov_mul = 1.08 if btn_hov else 1.0
            bw, bh = self._start_base_scale
            self._start_btn.scale = (bw * pulse * hov_mul, bh * pulse * hov_mul)
            self._start_btn.color = (
                color.rgba(0.65, 1.0, 0.72, 0.92) if is_rdy else color.white
            )

        # Singleplayer quick cancel (only if not mid-Scramble Party)
        in_party = bool(getattr(state, "scramble_party_mg_active", False) or getattr(state, "scramble_duel_active", False))
        if (not in_party) and net_manager.mode == "singleplayer" and self._guard <= 0.0 and inp.button_just_pressed(1, "B"):
            from results_screen import ResultsScreenPreset
            ResultsScreenPreset.exit_to_minigame_select(self.manager)
            return

        # Check all players ready -> host launches everyone together!
        all_slots = {int(s["slot"]) for s in self._slots}
        if net_manager.mode != "client" and all_slots and all_slots.issubset(self._ready_slots):
            self._launching = True
            self._launch_timer = 0.25
            if self._status_txt is not None:
                self._status_txt.text = "ALL READY! Starting..."
            if net_manager.mode == "host":
                net_manager.broadcast_or_send({
                    "type": "pre_mg_go",
                    "scene": self.target_scene,
                })
