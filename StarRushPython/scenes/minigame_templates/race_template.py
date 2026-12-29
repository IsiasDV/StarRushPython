"""Reusable template for Race minigames.

Key differences from ``EliminationTemplate``:
  - **No punching or kicking** (``ALLOW_PUNCH = False``)
  - Checkpoint / lap / finish-line progress tracking synced via ``world_state["extra"]``
  - Optional minigame-specific race action hook (``on_race_action``) bound to the action
    button (``B``), automatically synced over multiplayer via ``race_action``
  - Rankings ordered by ``finished`` (earliest ``finish_time``), then ``lap``,
    ``checkpoint``, and ``progress``

Minimal subclass example::

    class DashDerby(RaceTemplate):
        TOTAL_LAPS = 2
        def build_arena(self):
            ...
        def get_checkpoints(self):
            return [Vec3(0, 0, 10), Vec3(10, 0, 10), Vec3(10, 0, 0), Vec3(0, 0, 0)]
        def on_race_action(self, racer, from_net=False):
            # e.g. speed boost burst, hurdle dodge, vehicle horn, etc.
            racer.vx *= 1.35
            racer.vz *= 1.35
"""

from __future__ import annotations

import math
from typing import Any

from ursina import Vec3

from network import net_manager
from scenes.minigame_templates.base_template import BaseMinigameTemplate, TemplateRacer


class RaceTemplate(BaseMinigameTemplate):
    """Checkpoint & lap race template with no punching and optional custom race actions."""

    ALLOW_JUMP: bool = True
    ALLOW_PUNCH: bool = False  # Explicitly disabled in races
    ALLOW_HOLD: bool = False
    TOTAL_LAPS: int = 1
    CHECKPOINT_RADIUS: float = 2.2
    ACTION_COOLDOWN: float = 0.6
    STOP_WHEN_FIRST_FINISHES: bool = False

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self._action_cd: dict[int, float] = {}

    def get_checkpoints(self) -> list[Vec3]:
        """Override with ordered track checkpoints (the last point is the finish line)."""
        return [Vec3(0.0, 0.0, 12.0)]

    def on_race_action(self, r: TemplateRacer, from_net: bool = False) -> None:
        """Override to implement a race-specific action (e.g. boost, dash, shield, grapple)."""

    def on_match_reset(self, reset_match: bool) -> None:
        self._action_cd.clear()

    def _update_hud(self) -> None:
        if self.hud_text is None:
            return
        parts = []
        for r in self.racers:
            tag = "YOU" if r.role == "Human" else ("NET" if r.role == "Net" else "CPU")
            if r.finished:
                parts.append(f"P{r.slot} {tag}: FIN")
            else:
                parts.append(f"P{r.slot} {tag}: L{r.lap + 1}/{self.TOTAL_LAPS}")
        self.hud_text.text = "   ".join(parts)

    def _update_human_base(self, r: TemplateRacer, dt: float) -> None:
        super()._update_human_base(r, dt)
        cd = max(0.0, self._action_cd.get(r.slot, 0.0) - dt)
        self._action_cd[r.slot] = cd
        if cd <= 0.0 and not r.finished and self.manager.input.button_just_released(1, "B"):
            self._action_cd[r.slot] = self.ACTION_COOLDOWN
            self.on_race_action(r, from_net=False)
            if net_manager.mode in ("host", "client"):
                net_manager.broadcast_or_send({"type": "race_action", "slot": r.slot})

    def on_play_update(self, dt: float) -> None:
        if net_manager.mode == "client":
            return
        cps = self.get_checkpoints()
        if not cps:
            return
        n = len(cps)
        for r in self.racers:
            if not r.alive or r.finished:
                continue
            target = cps[r.checkpoint % n]
            dist = math.hypot(r.x - target.x, r.z - target.z)
            r.progress = max(0.0, 1000.0 - dist)
            if dist <= self.CHECKPOINT_RADIUS:
                r.checkpoint += 1
                if r.checkpoint >= n:
                    r.checkpoint = 0
                    r.lap += 1
                    if r.lap >= self.TOTAL_LAPS:
                        r.finished = True
                        r.finish_time = self.match_elapsed
                        r.score = max(1, 5 - sum(1 for o in self.racers if o.finished))
                        self._play_random_sfx("win", 1.0 if r.role == "Human" else 0.75)

    def check_win_condition(self) -> bool:
        if self.STOP_WHEN_FIRST_FINISHES:
            return any(r.finished for r in self.racers)
        return all(r.finished or not r.alive for r in self.racers)

    def rank_racers(self) -> list[tuple[TemplateRacer, int]]:
        ordered = sorted(
            self.racers,
            key=lambda r: (
                0 if r.finished else 1,
                r.finish_time if r.finished else 99999.0,
                -r.lap,
                -r.checkpoint,
                -r.progress,
                r.slot,
            ),
        )
        return [(r, idx + 1) for idx, r in enumerate(ordered[:4])]

    def serialize_extra_state(self) -> dict[str, Any]:
        return {
            "race": [
                {
                    "slot": r.slot,
                    "lap": r.lap,
                    "cp": r.checkpoint,
                    "prog": round(r.progress, 2),
                    "fin": r.finished,
                    "ft": round(r.finish_time, 3),
                }
                for r in self.racers
            ]
        }

    def apply_extra_state(self, data: dict[str, Any]) -> None:
        slot_map = {r.slot: r for r in self.racers}
        for rd in data.get("race", []):
            r = slot_map.get(int(rd.get("slot", 0)))
            if r is None:
                continue
            r.lap = int(rd.get("lap", r.lap))
            r.checkpoint = int(rd.get("cp", r.checkpoint))
            r.progress = float(rd.get("prog", r.progress))
            r.finished = bool(rd.get("fin", r.finished))
            r.finish_time = float(rd.get("ft", r.finish_time))

    def on_custom_network_msg(self, msg: dict[str, Any]) -> None:
        if msg.get("type") == "race_action":
            slot = int(msg.get("slot", 0))
            for r in self.racers:
                if r.slot == slot and r.role != "Human":
                    self.on_race_action(r, from_net=True)
                    break
