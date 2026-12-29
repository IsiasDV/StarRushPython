"""Persistent user settings and audio output device helpers for Project Cubed Party."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict

SETTINGS_FILE = "settings.json"


def list_audio_output_devices() -> list[str]:
    """Return available audio output device names, always starting with 'Default'."""
    devices = ["Default"]
    try:
        import pygame
        if not pygame.get_init():
            pygame.init()
        if not pygame.mixer.get_init():
            pygame.mixer.init()
        from pygame._sdl2 import audio as sdl2_audio
        found = list(sdl2_audio.get_audio_device_names(False) or [])
        for name in found:
            s = str(name).strip()
            if s and s not in devices:
                devices.append(s)
    except Exception:
        pass
    return devices


def apply_audio_device_prc(device_name: str) -> None:
    """Configure Panda3D's audio-device-name before Ursina initializes the audio manager."""
    if not device_name or device_name == "Default":
        return
    try:
        from panda3d.core import loadPrcFileData
        loadPrcFileData("", f"audio-device-name {device_name}")
    except Exception:
        pass


def short_device_label(device_name: str, max_len: int = 20) -> str:
    """Shorten long OS audio device names so they fit cleanly inside UI buttons."""
    if not device_name:
        return "Default"
    if len(device_name) <= max_len:
        return device_name
    return device_name[: max_len - 3].rstrip() + "..."


@dataclass
class GameSettings:
    sfx_volume: float = 0.75
    music_volume: float = 0.50
    fullscreen: bool = False
    camera_fov: int = 65
    show_leader_crown: bool = True
    show_debug_markers: bool = False
    audio_device: str = "Default"

    def save(self, path: str = SETTINGS_FILE) -> None:
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(asdict(self), f, indent=2)
        except OSError:
            pass

    @classmethod
    def load(cls, path: str = SETTINGS_FILE) -> "GameSettings":
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return cls(
                    sfx_volume=float(data.get("sfx_volume", 0.75)),
                    music_volume=float(data.get("music_volume", 0.50)),
                    fullscreen=bool(data.get("fullscreen", False)),
                    camera_fov=int(data.get("camera_fov", 65)),
                    show_leader_crown=bool(data.get("show_leader_crown", True)),
                    show_debug_markers=bool(data.get("show_debug_markers", False)),
                    audio_device=str(data.get("audio_device", "Default")),
                )
            except Exception:
                pass
        return cls()


settings = GameSettings.load()
