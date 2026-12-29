"""Coordinate conversion helpers between GDevelop (800x480, Z-up) and Ursina."""

from data.assets import WINDOW_WIDTH, WINDOW_HEIGHT

# Scale factor bringing GDevelop's large pixel-based 3D coordinates into comfortable Ursina units
WORLD_SCALE = 0.01


def gd_ui_to_ursina(x: float, y: float) -> tuple[float, float]:
    """Convert GDevelop 800x480 top-left UI coordinates to Ursina camera.ui space.

    In Ursina, camera.ui spans y in [-0.5, 0.5] and x in [-0.5 * aspect, 0.5 * aspect].
    """
    aspect = WINDOW_WIDTH / WINDOW_HEIGHT
    ux = (x / WINDOW_WIDTH - 0.5) * aspect
    uy = 0.5 - (y / WINDOW_HEIGHT)
    return ux, uy


def gd_ui_size_to_ursina(w: float, h: float) -> tuple[float, float]:
    """Convert GDevelop pixel width/height to Ursina camera.ui scale."""
    aspect = WINDOW_WIDTH / WINDOW_HEIGHT
    return (w / WINDOW_WIDTH) * aspect, h / WINDOW_HEIGHT


def gd_3d_to_ursina(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Convert GDevelop 3D coordinates (X right, Y down, Z up) to Ursina (X right, Y up, Z forward)."""
    return x * WORLD_SCALE, z * WORLD_SCALE, -y * WORLD_SCALE


def gd_3d_size_to_ursina(w: float, h: float, d: float) -> tuple[float, float, float]:
    """Convert GDevelop 3D bounding size to Ursina scale."""
    return max(0.01, w * WORLD_SCALE), max(0.01, d * WORLD_SCALE), max(0.01, h * WORLD_SCALE)


def color_rgb(r: int, g: int, b: int, a: int = 255) -> tuple[float, float, float, float]:
    """Convert 0-255 RGBA to 0-1 normalized tuple."""
    return r / 255.0, g / 255.0, b / 255.0, a / 255.0
