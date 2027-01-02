"""Project Cubed Party — Python (Ursina) remake of the GDevelop StarRushProject."""

from __future__ import annotations
import faulthandler
import os
import traceback

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_CRASH_LOG = os.path.join(_BASE_DIR, "crash.log")
try:
    _fault_f = open(_CRASH_LOG, "a", encoding="utf-8", buffering=1)
    faulthandler.enable(file=_fault_f, all_threads=True)
except Exception:
    pass

from ursina import Ursina, window, time, held_keys

from data.assets import WINDOW_WIDTH, WINDOW_HEIGHT
from settings import settings, apply_audio_device_prc, apply_resolution_mode, sync_ui_scale
from state import state
from input_handler import InputHandler
from pause_menu import PauseMenuPreset
from quick_chat import QuickChatPreset
from scenes.base import BaseScene
from scenes.title_to_game import TitleToGameScene
from scenes.menu_select_2d import MenuSelect2DScene
from scenes.multiplayer_menu import MultiplayerMenuScene
from scenes.scrambled_games import ScrambledGamesScene
from scenes.linear_games import LinearGamesScene
from scenes.mini_games import MiniGamesScene
from scenes.swift_ascend import SwiftAscendScene
from scenes.boss_stomp import BossStompScene
from scenes.silence_beh_street import SilenceBehStreetScene
from scenes.winner_star_results import WinnerStarResultsScene
from scenes.placeholder_minigames import Unnamed1v3Scene
from scenes.hide_choco_seek import HideChocoSeekScene
from scenes.deh_touch import DehTouchScene
from scenes.pre_minigame_menu import PreMinigameMenuScene


SCENE_REGISTRY: dict[str, type[BaseScene]] = {
    "TitletoGame": TitleToGameScene,
    "MenuSelect2D": MenuSelect2DScene,
    "MultiplayerMenu": MultiplayerMenuScene,
    "ScrambledGames": ScrambledGamesScene,
    "LinearGames": LinearGamesScene,
    "MiniGames": MiniGamesScene,
    "SwiftAscend": SwiftAscendScene,
    "BossStomp": BossStompScene,
    "SilenceBehStreet": SilenceBehStreetScene,
    "WinnerStarResults": WinnerStarResultsScene,
    "Unnamed1v3": Unnamed1v3Scene,
    "HideChocoSeek": HideChocoSeekScene,
    "DehTouch": DehTouchScene,
    "PreMinigameMenu": PreMinigameMenuScene,
}


class SceneManager:
    def __init__(self, input_handler: InputHandler) -> None:
        self.input = input_handler
        self._stack: list[BaseScene] = []

    @property
    def current(self) -> BaseScene | None:
        return self._stack[-1] if self._stack else None

    _MINIGAME_SCENES = frozenset({
        "MiniGames", "Unnamed1v3", "SwiftAscend", "BossStomp", "SilenceBehStreet", "HideChocoSeek", "DehTouch",
    })

    def change_scene(self, scene_name: str) -> None:
        # Route every minigame launch through the synced Pre-Minigame Rules & Controls screen
        if scene_name in self._MINIGAME_SCENES:
            if getattr(state, "_skip_pre_mg_once", False):
                setattr(state, "_skip_pre_mg_once", False)
            else:
                prev_name = self._stack[-1].name if self._stack else ""
                if prev_name != scene_name and prev_name != "PreMinigameMenu":
                    setattr(state, "_pending_pre_mg_scene", scene_name)
                    scene_name = "PreMinigameMenu"
        if self._stack:
            prev = self._stack.pop()
            try:
                prev.on_exit()
            except Exception:
                err = traceback.format_exc()
                print(err)
                with open(_CRASH_LOG, "a", encoding="utf-8") as cf:
                    cf.write(f"\n--- on_exit({prev.name}) ---\n{err}\n")
        if scene_name not in ("MultiplayerMenu", "MenuSelect2D"):
            try:
                from scenes.menu_select_2d import stop_menu_music
                stop_menu_music()
            except Exception:
                pass
        cls = SCENE_REGISTRY[scene_name]
        scene = cls(self)
        self._stack.append(scene)
        try:
            scene.on_enter()
        except Exception:
            err = traceback.format_exc()
            print(err)
            with open(_CRASH_LOG, "a", encoding="utf-8") as cf:
                cf.write(f"\n--- on_enter({scene_name}) ---\n{err}\n")

    def push_scene(self, scene_name: str) -> None:
        if self._stack:
            self._stack[-1].on_exit()
        cls = SCENE_REGISTRY[scene_name]
        scene = cls(self)
        self._stack.append(scene)
        scene.on_enter()

    def pop_scene(self) -> None:
        if self._stack:
            self._stack.pop().on_exit()
        if self._stack:
            self._stack[-1].on_enter()


def main() -> None:
    apply_audio_device_prc(settings.audio_device)
    try:
        from panda3d.core import loadPrcFileData as _load_prc
        _load_prc("", "clock-mode limited\nclock-frame-rate 60")
    except Exception:
        pass
    app = Ursina(
        title="Project Cubed Party",
        size=(WINDOW_WIDTH, WINDOW_HEIGHT),
        borderless=False,
        fullscreen=False,
        vsync=False,
    )
    for attr in ("fps_counter", "entity_counter", "collider_counter", "cog_button", "cog_menu", "exit_button"):
        elem = getattr(window, attr, None)
        if elem is not None:
            try:
                elem.enabled = False
                elem.visible = False
            except Exception:
                pass

    inp = InputHandler()
    manager = SceneManager(inp)
    pause_menu = PauseMenuPreset()
    quick_chat = QuickChatPreset()
    if settings.resolution_mode in ("16:9", "4:3"):
        apply_resolution_mode(settings.resolution_mode, resize_window=True)
    else:
        sync_ui_scale()
    manager.change_scene("TitletoGame")

    def update() -> None:
        sync_ui_scale()
        inp.begin_frame(held_keys)
        try:
            if quick_chat.update(time.dt, manager, inp):
                return
            if pause_menu.update(time.dt, manager, inp):
                return
        except Exception:
            err = traceback.format_exc()
            print(err)
            with open(_CRASH_LOG, "a", encoding="utf-8") as cf:
                cf.write(f"\n--- pause_menu ---\n{err}\n")
        if manager.current is not None:
            try:
                manager.current.update(time.dt)
            except Exception:
                err = traceback.format_exc()
                print(err)
                with open(_CRASH_LOG, "a", encoding="utf-8") as cf:
                    cf.write(f"\n--- update({manager.current.name}) ---\n{err}\n")

    import __main__
    __main__.update = update  # type: ignore[attr-defined]
    app.run()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        err = traceback.format_exc()
        print(err)
        with open(_CRASH_LOG, "a", encoding="utf-8") as cf:
            cf.write(f"\n--- FATAL ---\n{err}\n")
        try:
            input("Press Enter to close...")
        except Exception:
            pass
