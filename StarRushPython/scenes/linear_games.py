"""Mirrors GDevelop layout 'LinearGames' (currently empty placeholder in source project)."""

from ursina import window, color
from scenes.base import BaseScene
from coords import color_rgb


class LinearGamesScene(BaseScene):
    name = "LinearGames"

    def on_enter(self) -> None:
        window.color = color.rgba(*color_rgb(247, 0, 255))
