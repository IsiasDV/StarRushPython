"""Reusable template for Collection / Pickup minigames.

Supports running around, optional jumping (``ALLOW_JUMP``), and optional carrying/holding
items (``ALLOW_HOLD``) with host-authoritative spawn, pickup, drop, and deposit sync.

Minimal subclass example::

    class CoinScramble(CollectionTemplate):
        ALLOW_JUMP = True
        ALLOW_HOLD = False   # False = instant score on touch; True = carry to deposit zone
        ROUND_TIME_SECONDS = 30.0

        def build_arena(self):
            ...
        def on_match_reset(self, reset_match):
            super().on_match_reset(reset_match)
            if net_manager.mode != "client":
                self.spawn_item(Vec3(-2, 0.3, 1), kind="coin", value=1)
                self.spawn_item(Vec3(2, 0.3, -1), kind="gold_coin", value=3)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from ursina import Entity, Text, Vec3, color, destroy
from ursina.shaders import unlit_shader

from data.assets import FONT_PARTY_CONFETTI
from model_utils import color_rgb
from network import net_manager
from scenes.minigame_templates.base_template import BaseMinigameTemplate, TemplateRacer


@dataclass
class CollectibleItem:
    item_id: int
    kind: str
    value: int
    x: float
    y: float
    z: float
    active: bool = True
    held_by_slot: int | None = None
    entity: Entity | None = None


class CollectionTemplate(BaseMinigameTemplate):
    """Score-based collection template with optional jump & hold/carry mechanics."""

    ALLOW_JUMP: bool = True
    ALLOW_PUNCH: bool = False
    ALLOW_HOLD: bool = True
    ROUND_TIME_SECONDS: float = 30.0
    PICKUP_RADIUS: float = 1.15
    DEPOSIT_ZONE: Vec3 | None = None
    DEPOSIT_RADIUS: float = 1.8

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self.time_left: float = self.ROUND_TIME_SECONDS
        self.items: dict[int, CollectibleItem] = {}
        self._next_item_id: int = 1
        self.timer_text: Text | None = None

    def on_enter(self) -> None:
        super().on_enter()
        self.timer_text = self.track(Text(
            text=f"{int(self.ROUND_TIME_SECONDS)}",
            origin=(0, 0.5),
            position=(0.0, 0.44),
            scale=1.35,
            color=color.rgba(*color_rgb(255, 240, 120)),
            font=FONT_PARTY_CONFETTI,
        ))

    def on_exit(self) -> None:
        self._clear_items()
        super().on_exit()

    def _clear_items(self) -> None:
        for it in self.items.values():
            if it.entity is not None:
                try:
                    destroy(it.entity)
                except Exception:
                    pass
                it.entity = None
        self.items.clear()
        self._next_item_id = 1

    def create_item_entity(self, kind: str, pos: Vec3) -> Entity:
        """Override to spawn a custom 3D model/texture per collectible ``kind``."""
        col = color.rgba(*color_rgb(255, 215, 45)) if "gold" in kind else color.rgba(*color_rgb(100, 225, 255))
        return Entity(model="sphere", color=col, position=(pos.x, pos.y, pos.z), scale=0.45, shader=unlit_shader)

    def spawn_item(self, pos: Vec3, kind: str = "coin", value: int = 1, item_id: int | None = None) -> CollectibleItem:
        iid = item_id if item_id is not None else self._next_item_id
        self._next_item_id = max(self._next_item_id, iid + 1)
        ent = self.create_item_entity(kind, pos)
        item = CollectibleItem(item_id=iid, kind=kind, value=value, x=pos.x, y=pos.y, z=pos.z, entity=ent)
        self.items[iid] = item
        return item

    def on_match_reset(self, reset_match: bool) -> None:
        self._clear_items()
        self.time_left = self.ROUND_TIME_SECONDS
        for r in self.racers:
            r.held_item_id = None

    def _update_human_base(self, r: TemplateRacer, dt: float) -> None:
        super()._update_human_base(r, dt)
        if self.ALLOW_HOLD and self.manager.input.button_just_released(1, "B"):
            if r.held_item_id is not None:
                self._request_drop_item(r)
            else:
                self._request_pickup_nearest(r)

    def _request_pickup_nearest(self, r: TemplateRacer) -> None:
        if net_manager.mode == "client":
            net_manager.broadcast_or_send({"type": "item_action", "action": "pickup", "slot": r.slot})
            return
        best: CollectibleItem | None = None
        best_d = self.PICKUP_RADIUS
        for it in self.items.values():
            if not it.active or it.held_by_slot is not None:
                continue
            d = math.hypot(r.x - it.x, r.z - it.z)
            if d <= best_d:
                best_d = d
                best = it
        if best is not None:
            if self.ALLOW_HOLD:
                best.held_by_slot = r.slot
                r.held_item_id = best.item_id
            else:
                self._score_item(r, best)

    def _request_drop_item(self, r: TemplateRacer) -> None:
        if net_manager.mode == "client":
            net_manager.broadcast_or_send({"type": "item_action", "action": "drop", "slot": r.slot})
            return
        if r.held_item_id is None:
            return
        it = self.items.get(r.held_item_id)
        if it is not None:
            it.held_by_slot = None
            it.x, it.y, it.z = r.x, r.y + 0.25, r.z
        r.held_item_id = None

    def _score_item(self, r: TemplateRacer, it: CollectibleItem) -> None:
        r.score += it.value
        it.active = False
        it.held_by_slot = None
        if r.held_item_id == it.item_id:
            r.held_item_id = None
        if it.entity is not None:
            it.entity.visible = False
        self._play_random_sfx("win", 0.65)
        self._update_hud()

    def on_play_update(self, dt: float) -> None:
        if net_manager.mode != "client":
            self.time_left = max(0.0, self.time_left - dt)
            # Instant pickup when ALLOW_HOLD is False
            if not self.ALLOW_HOLD:
                for r in self.racers:
                    if not r.alive:
                        continue
                    for it in self.items.values():
                        if it.active and it.held_by_slot is None and math.hypot(r.x - it.x, r.z - it.z) <= self.PICKUP_RADIUS:
                            self._score_item(r, it)
            # Deposit check when ALLOW_HOLD is True and DEPOSIT_ZONE is set
            elif self.DEPOSIT_ZONE is not None:
                dz = self.DEPOSIT_ZONE
                for r in self.racers:
                    if r.held_item_id is not None and math.hypot(r.x - dz.x, r.z - dz.z) <= self.DEPOSIT_RADIUS:
                        it = self.items.get(r.held_item_id)
                        if it is not None and it.active:
                            self._score_item(r, it)

        # Keep held items visually hovering above their carrier's head
        slot_map = {r.slot: r for r in self.racers}
        for it in self.items.values():
            if not it.active:
                continue
            if it.held_by_slot is not None and it.held_by_slot in slot_map:
                holder = slot_map[it.held_by_slot]
                it.x, it.y, it.z = holder.x, holder.y + 1.15, holder.z
            if it.entity is not None:
                it.entity.position = (it.x, it.y, it.z)
                it.entity.visible = it.active

        if self.timer_text is not None:
            self.timer_text.text = f"{int(math.ceil(self.time_left))}"

    def check_win_condition(self) -> bool:
        return self.time_left <= 0.0

    def rank_racers(self) -> list[tuple[TemplateRacer, int]]:
        ordered = sorted(self.racers, key=lambda r: (-r.score, r.slot))
        out: list[tuple[TemplateRacer, int]] = []
        for r in ordered[:4]:
            better = sum(1 for o in ordered[:4] if o.score > r.score)
            out.append((r, 1 + better))
        return out

    def serialize_extra_state(self) -> dict[str, Any]:
        return {
            "time_left": round(self.time_left, 2),
            "items": [
                {
                    "id": it.item_id,
                    "kind": it.kind,
                    "val": it.value,
                    "x": round(it.x, 3),
                    "y": round(it.y, 3),
                    "z": round(it.z, 3),
                    "active": it.active,
                    "held_by": it.held_by_slot,
                }
                for it in self.items.values()
            ],
        }

    def apply_extra_state(self, data: dict[str, Any]) -> None:
        if "time_left" in data:
            self.time_left = float(data["time_left"])
        for idata in data.get("items", []):
            iid = int(idata["id"])
            if iid not in self.items:
                self.spawn_item(
                    Vec3(float(idata["x"]), float(idata["y"]), float(idata["z"])),
                    kind=str(idata.get("kind", "coin")),
                    value=int(idata.get("val", 1)),
                    item_id=iid,
                )
            it = self.items[iid]
            it.x = float(idata.get("x", it.x))
            it.y = float(idata.get("y", it.y))
            it.z = float(idata.get("z", it.z))
            it.active = bool(idata.get("active", it.active))
            it.held_by_slot = idata.get("held_by")
            if it.entity is not None:
                it.entity.position = (it.x, it.y, it.z)
                it.entity.visible = it.active

    def on_custom_network_msg(self, msg: dict[str, Any]) -> None:
        if msg.get("type") == "item_action" and net_manager.mode == "host":
            slot = int(msg.get("slot", 0))
            action = str(msg.get("action", ""))
            for r in self.racers:
                if r.slot == slot:
                    if action == "pickup":
                        self._request_pickup_nearest(r)
                    elif action == "drop":
                        self._request_drop_item(r)
                    break
