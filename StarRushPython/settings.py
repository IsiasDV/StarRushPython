"""Persistent user settings and audio output device helpers for Project Cubed Party."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict

SETTINGS_FILE = "settings.json"
RESOLUTION_MODES = ("AUTO", "16:9", "4:3")
RESOLUTION_SIZES: dict[str, tuple[int, int]] = {
    "16:9": (1280, 720),
    "4:3": (800, 600),
}
_UI_REF_ASPECT = 1.667  # Reference 800x480 design span
_UI_BASE_SCALE: tuple[float, float, float] | None = None


def sync_ui_scale(forced_aspect: float | None = None) -> None:
    """Auto-fit camera.ui uniformly on narrower displays (e.g. FlipX 4:3) so nothing clips."""
    global _UI_BASE_SCALE
    try:
        from ursina import camera
        if getattr(camera, "ui", None) is None:
            return
        if _UI_BASE_SCALE is None:
            sx, sy, sz = (
                float(camera.ui.scale_x),
                float(camera.ui.scale_y),
                float(camera.ui.scale_z),
            )
            if sx <= 1e-4 or sy <= 1e-4:
                return
            _UI_BASE_SCALE = (sx, sy, sz if abs(sz) > 1e-4 else 1.0)
        ar = float(forced_aspect) if forced_aspect is not None else float(camera.aspect_ratio)
        if ar <= 0.1:
            return
        fit = min(1.0, ar / _UI_REF_ASPECT)
        target_x = _UI_BASE_SCALE[0] * fit
        target_y = _UI_BASE_SCALE[1] * fit
        target_z = _UI_BASE_SCALE[2]
        if abs(camera.ui.scale_x - target_x) > 1e-4 or abs(camera.ui.scale_y - target_y) > 1e-4:
            camera.ui.scale = (target_x, target_y, target_z)
    except Exception:
        pass


def apply_resolution_mode(mode: str, resize_window: bool = True) -> None:
    """Apply AUTO / 16:9 / 4:3 resolution mode and keep camera.ui auto-fitted."""
    m = str(mode or "AUTO").upper()
    if m not in RESOLUTION_MODES:
        m = "AUTO"
    if resize_window and m in RESOLUTION_SIZES:
        try:
            from ursina import window
            if not getattr(window, "fullscreen", False):
                tw, th = RESOLUTION_SIZES[m]
                window.size = (tw, th)
        except Exception:
            pass
    if m == "4:3":
        sync_ui_scale(4.0 / 3.0)
    elif m == "16:9":
        sync_ui_scale(16.0 / 9.0)
    else:
        sync_ui_scale(None)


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
    resolution_mode: str = "AUTO"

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
                    resolution_mode=str(data.get("resolution_mode", "AUTO")).upper() if str(data.get("resolution_mode", "AUTO")).upper() in RESOLUTION_MODES else "AUTO",
                )
            except Exception:
                pass
        return cls()


settings = GameSettings.load()
