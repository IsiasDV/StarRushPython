"""Base class for all game scenes (mirrors GDevelop Layouts)."""

from __future__ import annotations

from typing import Any
from tweens import TweenManager


class BaseScene:
    name: str = "BaseScene"

    def __init__(self, manager: Any) -> None:
        self.manager = manager
        self.tweens = TweenManager()
        self.entities: list[Any] = []

    def track(self, entity: Any) -> Any:
        self.entities.append(entity)
        return entity

    def on_enter(self) -> None:
        pass

    def on_exit(self) -> None:
        self.tweens.clear()
        try:
            from ursina import destroy
            for e in self.entities:
                try:
                    destroy(e)
                except Exception:
                    pass
        except ImportError:
            pass
        self.entities.clear()

    def update(self, dt: float) -> None:
        self.tweens.update(dt)

    def handle_input(self, key: str) -> None:
        _ = key
