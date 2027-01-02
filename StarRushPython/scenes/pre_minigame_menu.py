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

# Transition timings (seconds)
_FADE_UI_DUR = 0.28
_ZOOM_OUT_DUR = 0.26
_LAUNCH_TOTAL_DUR = 0.92

# Minigame-specific controls & rules.
# If "split": True, renders left/right columns aligned to the panel's built-in center divider!
MINIGAME_INFO: dict[str, dict[str, Any]] = {
    "DehTouch": {
        "title": "DEH TOUCH!",
        "split": False,
        "controls": (
            "Move: Left Stick / WASD / Arrows\n"
            "Jump: A / Space\n"
            "Sink in Water (Runners): Hold X / Shift / Click\n"
            "Turn Camera: Right Stick / Q & E"
        ),
        "rules": (
            "Classic tag! One random player starts as DEH\n"
            "(Snomba). Tag runners to pass DEH to them!\n"
            "Runners can briefly sink underwater to dodge.\n"
            "Longest time NOT being DEH wins!"
        ),
    },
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
        self._slot_bgs: dict[int, Entity] = {}
        self._fade_items: list[tuple[Any, Any, tuple[float, float] | None]] = []
        self._bg: Entity | None = None
        self._bg_base_scale: tuple[float, float] = (1.85, 1.06)
        self._flash: Entity | None = None
        self._start_btn: Entity | None = None
        self._start_base_scale: tuple[float, float] = (0.28, 0.28 / _START_ASPECT)
        self._status_txt: Text | None = None
        self._guard: float = 0.0
        self._launching: bool = False
        self._launch_t: float = 0.0
        self._t: float = 0.0

    def _register_fade(self, ent: Any, base_scale: tuple[float, float] | None = None) -> Any:
        self._fade_items.append((ent, ent.color, base_scale))
        return ent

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
        self._slot_bgs.clear()
        self._fade_items.clear()
        self._launching = False
        self._launch_t = 0.0
        self._guard = 0.35
        self._t = 0.0

        # Staggered CPU auto-ready timers
        for idx, s in enumerate(self._slots):
            if s["role"] == "CPU":
                self._cpu_timers[int(s["slot"])] = 0.45 + idx * 0.16

        # Fullscreen background graphic
        bg_w = max(1.85, camera.aspect_ratio * 1.06)
        bg_h = 1.08
        self._bg_base_scale = (bg_w, bg_h)
        self._bg = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_PREMG_BG,
            position=(0.0, 0.0, 0.10),
            scale=(bg_w, bg_h),
            shader=unlit_shader,
        ))
        _set_alpha_blend(self._bg)

        # Subtle white flash overlay used at the end of the center-zoom transition
        self._flash = self.track(Entity(
            parent=camera.ui,
            model="quad",
            position=(0.0, 0.0, -0.85),
            scale=(bg_w * 1.5, bg_h * 1.5),
            color=color.rgba(1.0, 1.0, 0.96, 0.0),
            shader=unlit_shader,
        ))
        _set_alpha_blend(self._flash)

        # Title
        title_txt = self.track(Text(
            text=str(info.get("title", "MINIGAME")),
            origin=(0, 0),
            position=(0.0, 0.43, -0.50),
            scale=1.70,
            color=color.rgba(*color_rgb(255, 232, 118)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._register_fade(title_txt)

        pw = 0.80
        ph = pw / _PANEL_ASPECT  # ~0.378
        panel_s = (pw * 0.94, ph * 0.94)

        # Controls Panel (left side)
        ctrl_y = 0.16
        ctrl_panel = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_PREMG_CONTROLS,
            position=(-0.43, ctrl_y, -0.10),
            scale=panel_s,
            shader=unlit_shader,
        ))
        _set_alpha_blend(ctrl_panel)
        self._register_fade(ctrl_panel, panel_s)

        # How To Play / Rules Panel (right side)
        rules_panel = self.track(Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_PREMG_RULES,
            position=(0.43, ctrl_y, -0.10),
            scale=panel_s,
            shader=unlit_shader,
        ))
        _set_alpha_blend(rules_panel)
        self._register_fade(rules_panel, panel_s)

        # High-contrast dark ink + rounded Party Confetti font for readability over bright panels
        dark_txt = color.rgba(*color_rgb(18, 22, 36))
        if info.get("split", False):
            for px, l_key, r_key in (
                (-0.43, "controls_left", "controls_right"),
                (0.43, "rules_left", "rules_right"),
            ):
                lt = self.track(Text(
                    text=str(info.get(l_key, "")),
                    origin=(0, 0),
                    position=(px - 0.185, ctrl_y - 0.025, -0.35),
                    scale=0.80,
                    color=dark_txt,
                    font=FONT_PARTY_CONFETTI,
                ))
                rt = self.track(Text(
                    text=str(info.get(r_key, "")),
                    origin=(0, 0),
                    position=(px + 0.185, ctrl_y - 0.025, -0.35),
                    scale=0.80,
                    color=dark_txt,
                    font=FONT_PARTY_CONFETTI,
                ))
                self._register_fade(lt)
                self._register_fade(rt)
        else:
            ct = self.track(Text(
                text=str(info.get("controls", "")),
                origin=(0, 0),
                position=(-0.43, ctrl_y - 0.025, -0.35),
                scale=0.92,
                color=dark_txt,
                font=FONT_PARTY_CONFETTI,
            ))
            rt = self.track(Text(
                text=str(info.get("rules", "")),
                origin=(0, 0),
                position=(0.43, ctrl_y - 0.025, -0.35),
                scale=0.92,
                color=dark_txt,
                font=FONT_PARTY_CONFETTI,
            ))
            self._register_fade(ct)
            self._register_fade(rt)

        # Ready status row for P1..P4 with crisp backing pills + dark text so bright glow never washes them out
        xs = (-0.50, -0.17, 0.17, 0.50)
        pill_scale = (0.30, 0.056)
        for i, s in enumerate(self._slots):
            sl = int(s["slot"])
            pill = self.track(Entity(
                parent=camera.ui,
                model="quad",
                position=(xs[i], -0.13, -0.38),
                scale=pill_scale,
                color=color.rgba(0.95, 0.96, 1.0, 0.86),
                shader=unlit_shader,
            ))
            _set_alpha_blend(pill)
            self._slot_bgs[sl] = pill
            self._register_fade(pill, pill_scale)

            lbl = self.track(Text(
                text=f"P{sl} ({s['role']}): WAIT",
                origin=(0, 0),
                position=(xs[i], -0.13, -0.45),
                scale=0.92,
                color=color.rgba(*color_rgb(28, 30, 44)),
                font=FONT_PARTY_CONFETTI,
            ))
            self._slot_labels[sl] = lbl
            self._register_fade(lbl)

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

        # Bottom prompt pill + dark readable text
        prompt_scale = (0.64, 0.048)
        prompt_bg = self.track(Entity(
            parent=camera.ui,
            model="quad",
            position=(0.0, -0.41, -0.38),
            scale=prompt_scale,
            color=color.rgba(0.08, 0.06, 0.04, 0.72),
            shader=unlit_shader,
        ))
        _set_alpha_blend(prompt_bg)
        self._register_fade(prompt_bg, prompt_scale)

        self._status_txt = self.track(Text(
            text="Press [A / Enter / Click START] when ready!",
            origin=(0, 0),
            position=(0.0, -0.41, -0.45),
            scale=0.92,
            color=color.rgba(*color_rgb(255, 240, 175)),
            font=FONT_PARTY_CONFETTI,
        ))
        self._register_fade(self._status_txt)

    def _refresh_labels(self) -> None:
        if self._launching:
            return
        for s in self._slots:
            sl = int(s["slot"])
            lbl = self._slot_labels.get(sl)
            pill = self._slot_bgs.get(sl)
            if lbl is None:
                continue
            rdy = sl in self._ready_slots
            tag = "READY!" if rdy else "WAIT..."
            lbl.text = f"P{sl} ({s['role']}): {tag}"
            lbl.color = (
                color.rgba(*color_rgb(10, 118, 42))
                if rdy else color.rgba(*color_rgb(30, 32, 46))
            )
            if pill is not None:
                pill.color = (
                    color.rgba(0.84, 1.0, 0.87, 0.90)
                    if rdy else color.rgba(0.95, 0.96, 1.0, 0.84)
                )

    def _begin_launch(self) -> None:
        if self._launching:
            return
        self._launching = True
        self._launch_t = 0.0
        # Snapshot current colors right before fade-out so alpha ramps smoothly from current state
        fresh: list[tuple[Any, Any, tuple[float, float] | None]] = []
        for ent, _old_c, base_s in self._fade_items:
            try:
                fresh.append((ent, ent.color, base_s))
            except Exception:
                pass
        self._fade_items = fresh
        if self._status_txt is not None:
            self._status_txt.text = "ALL READY! Starting..."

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
                self._begin_launch()
                return

    def _update_launch_anim(self, dt: float) -> None:
        self._launch_t += dt
        t = self._launch_t

        # 1. Fade out all menu panels, texts, pills, and START button
        ui_p = min(1.0, max(0.0, t / _FADE_UI_DUR))
        ui_alpha = 1.0 - (ui_p * ui_p)
        panel_s_mul = 1.0 - 0.06 * ui_p
        for ent, base_c, base_s in self._fade_items:
            try:
                ent.color = color.rgba(base_c.r, base_c.g, base_c.b, base_c.a * ui_alpha)
                if base_s is not None:
                    ent.scale = (base_s[0] * panel_s_mul, base_s[1] * panel_s_mul)
            except Exception:
                pass
        if self._start_btn is not None:
            try:
                bc = self._start_btn.color
                self._start_btn.color = color.rgba(bc.r, bc.g, bc.b, ui_alpha)
                bw, bh = self._start_base_scale
                self._start_btn.scale = (bw * panel_s_mul, bh * panel_s_mul)
            except Exception:
                pass

        # 2. Background smooth zoom-out anticipation -> smooth zoom into center square
        if self._bg is not None:
            bw, bh = self._bg_base_scale
            if t < _ZOOM_OUT_DUR:
                u = t / _ZOOM_OUT_DUR
                # Smooth ease-out pullback: 1.00 -> 0.88
                e = 1.0 - (1.0 - u) * (1.0 - u)
                zm = 1.0 - 0.12 * e
            else:
                v = min(1.0, (t - _ZOOM_OUT_DUR) / max(0.01, _LAUNCH_TOTAL_DUR - _ZOOM_OUT_DUR))
                # Smooth ease-in cubic dive into the glowing center: 0.88 -> 4.60
                e = v * v * v
                zm = 0.88 + (4.60 - 0.88) * e
            self._bg.scale = (bw * zm, bh * zm)

        # 3. Soft warm-white flash over final 0.28s into the minigame
        if self._flash is not None:
            f_start = _LAUNCH_TOTAL_DUR - 0.28
            fp = min(1.0, max(0.0, (t - f_start) / 0.28))
            self._flash.color = color.rgba(1.0, 1.0, 0.96, fp * fp)

        if self._launch_t >= _LAUNCH_TOTAL_DUR:
            self._launch_now()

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
            self._update_launch_anim(dt)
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
            self._begin_launch()
            if net_manager.mode == "host":
                net_manager.broadcast_or_send({
                    "type": "pre_mg_go",
                    "scene": self.target_scene,
                })
