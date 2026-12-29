"""Reusable template for Elimination minigames (like 'You win some..').

Includes:
  - Movement + Jump (configurable via ``ALLOW_JUMP``)
  - Punch / AirKick with knockback, stun, and synced white ``punch_fx`` streak
  - Host-authoritative elimination (``eliminate_racer``) & round tracking
  - Final-round tie-aware ranking (survivor = 1ST, final-round ties share 2ND)

Minimal subclass example::

    class BumperArena(EliminationTemplate):
        def build_arena(self):
            ...
        def get_spawn_points(self):
            return [Vec3(-2, 0, -2), Vec3(2, 0, -2), Vec3(-2, 0, 2), Vec3(2, 0, 2)]
        def on_play_update(self, dt):
            for r in self.racers:
                if r.alive and r.y < -3.0:
                    self.eliminate_racer(r, "fell")
"""

from __future__ import annotations

import math
from typing import Any

from ursina import Entity, color
from ursina.shaders import unlit_shader

from model_utils import TOAD_EYE_ANGRY, TOAD_EYE_SAD_OPEN, TOAD_MOUTH_OPEN
from network import net_manager
from scenes.minigame_templates.base_template import BaseMinigameTemplate, TemplateRacer

PUNCH_DURATION = 0.24
PUNCH_COOLDOWN = 0.48
PUNCH_RANGE = 1.45
PUNCH_KNOCKBACK = 7.8
STUN_DURATION = 0.36


class EliminationTemplate(BaseMinigameTemplate):
    """Last-standing / round-based elimination template with synced combat."""

    ALLOW_JUMP: bool = True
    ALLOW_PUNCH: bool = True
    ALLOW_HOLD: bool = False

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self.punch_ring: Entity | None = None
        self._punch_fx_timer: float = 0.0

    def on_enter(self) -> None:
        super().on_enter()
        self.punch_ring = self.track(Entity(
            model="sphere",
            color=color.rgba(255, 255, 255, 220),
            scale=0.25,
            visible=False,
            shader=unlit_shader,
        ))

    def eliminate_racer(self, r: TemplateRacer, reason: str = "out") -> None:
        """Host/singleplayer authoritative elimination."""
        if not r.alive or net_manager.mode == "client":
            return
        r.alive = False
        r.eliminated_round = self.round_num
        r.eliminated_reason = reason
        r.toad.root.visible = False
        if r not in self.elim_order:
            self.elim_order.append(r)
        self._play_random_sfx("fall", 1.0 if r.role == "Human" else 0.85)
        self._update_hud()
        if self.check_win_condition():
            self._trigger_finish()

    def advance_round(self) -> None:
        """Host/singleplayer helper to start the next round keeping survivors alive."""
        if net_manager.mode == "client":
            return
        self.round_num += 1
        net_manager.broadcast_or_send({"type": "phase", "phase": "READY", "round": self.round_num})
        self._start_new_round(reset_match=False)

    def check_win_condition(self) -> bool:
        return sum(1 for r in self.racers if r.alive) <= 1

    def rank_racers(self) -> list[tuple[TemplateRacer, int]]:
        alive = sorted([r for r in self.racers if r.alive], key=lambda r: (0 if r.role == "Human" else 1, r.slot))
        elim = sorted(
            [r for r in self.racers if not r.alive],
            key=lambda r: (-r.eliminated_round, 0 if r.role == "Human" else 1, r.slot),
        )
        ranked = (alive + elim)[:4]
        no_survivor = len(alive) == 0
        max_elim = max((r.eliminated_round for r in ranked if not r.alive), default=0)
        ties = sum(1 for r in ranked if not r.alive and r.eliminated_round == max_elim) if no_survivor else 0
        out: list[tuple[TemplateRacer, int]] = []
        for r in ranked:
            if r.alive:
                place = 1
            elif no_survivor and r.eliminated_round == max_elim and ties >= 2:
                place = 2
            else:
                later = sum(1 for o in ranked if o.alive or o.eliminated_round > r.eliminated_round)
                place = min(4, 1 + later)
            out.append((r, place))
        return out

    def _show_punch_fx(self, x: float, y: float, z: float, yaw: float) -> None:
        if self.punch_ring is None:
            return
        rad = math.radians(yaw)
        fx, fz = math.sin(rad), math.cos(rad)
        self.punch_ring.position = (x + fx * 0.85, y + 0.55, z + fz * 0.85)
        self.punch_ring.scale = 0.35
        self.punch_ring.visible = True
        self._punch_fx_timer = 0.16

    def trigger_punch(self, attacker: TemplateRacer) -> None:
        if not self.ALLOW_PUNCH or not attacker.alive or attacker.punch_cooldown > 0.0:
            return
        attacker.punch_timer = PUNCH_DURATION
        attacker.punch_cooldown = PUNCH_COOLDOWN
        is_air = not attacker.grounded
        anim = "AirKick" if (is_air and attacker.toad.has_anim("AirKick")) else "Punch"
        attacker.toad.play_anim(anim, loop=False, speed=1.45)
        attacker.toad.set_expression(eye=TOAD_EYE_ANGRY, mouth=TOAD_MOUTH_OPEN)
        self._show_punch_fx(attacker.x, attacker.y, attacker.z, attacker.toad.rotation_y)

        if net_manager.mode in ("host", "client"):
            net_manager.broadcast_or_send({
                "type": "punch_fx",
                "slot": attacker.slot,
                "x": round(attacker.x, 3),
                "y": round(attacker.y, 3),
                "z": round(attacker.z, 3),
                "yaw": round(attacker.toad.rotation_y, 1),
                "air": is_air,
            })

        rad = math.radians(attacker.toad.rotation_y)
        fx, fz = math.sin(rad), math.cos(rad)
        for other in self.racers:
            if other.slot == attacker.slot or not other.alive:
                continue
            dx, dz = other.x - attacker.x, other.z - attacker.z
            dist = math.hypot(dx, dz)
            if dist <= PUNCH_RANGE:
                nx, nz = (dx / dist, dz / dist) if dist > 0.01 else (fx, fz)
                other.vx = nx * PUNCH_KNOCKBACK
                other.vz = nz * PUNCH_KNOCKBACK
                other.vy = 3.2
                other.grounded = False
                other.stun_timer = STUN_DURATION
                other.toad.play_anim("GetsAttacked", loop=False, speed=1.2)
                other.toad.set_expression(eye=TOAD_EYE_SAD_OPEN, mouth=TOAD_MOUTH_OPEN)
                self._play_random_sfx("hit", 1.0 if other.role == "Human" else 0.85)

    def _update_human_base(self, r: TemplateRacer, dt: float) -> None:
        r.punch_timer = max(0.0, r.punch_timer - dt)
        r.punch_cooldown = max(0.0, r.punch_cooldown - dt)
        r.stun_timer = max(0.0, r.stun_timer - dt)
        super()._update_human_base(r, dt)
        if self.ALLOW_PUNCH and r.alive and r.stun_timer <= 0.0 and self.manager.input.button_just_released(1, "B"):
            self.trigger_punch(r)

    def on_custom_network_msg(self, msg: dict[str, Any]) -> None:
        if msg.get("type") == "punch_fx":
            self._show_punch_fx(
                float(msg.get("x", 0.0)),
                float(msg.get("y", 0.0)),
                float(msg.get("z", 0.0)),
                float(msg.get("yaw", 0.0)),
            )
            pslot = int(msg.get("slot", 0))
            is_air = bool(msg.get("air", False))
            for r in self.racers:
                if r.slot == pslot and r.role != "Human":
                    an = "AirKick" if (is_air and r.toad.has_anim("AirKick")) else "Punch"
                    r.toad.play_anim(an, loop=False, speed=1.45)
                    r.toad.set_expression(eye=TOAD_EYE_ANGRY, mouth=TOAD_MOUTH_OPEN)

    def update(self, dt: float) -> None:
        if self._punch_fx_timer > 0.0 and self.punch_ring is not None:
            self._punch_fx_timer -= min(dt, 0.05)
            self.punch_ring.scale = float(self.punch_ring.scale_x) + dt * 2.2
            if self._punch_fx_timer <= 0.0:
                self.punch_ring.visible = False
        super().update(dt)
