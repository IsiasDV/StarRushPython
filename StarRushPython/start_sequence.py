"""Shared preset 3-2-1 countdown and Start! graphic sequence for all minigames."""

from __future__ import annotations

from typing import Callable

from ursina import Entity, Text, camera, color, destroy
from ursina.shaders import unlit_shader

from coords import color_rgb
from data.assets import FONT_PARTY_CONFETTI, TEX_START_TEXT, VO_AP_START
from tweens import TweenManager

START_TEX_ASPECT = 428.0 / 128.0


class StartSequencePreset:
    """Reusable host/client-synced minigame start sequence (countdown + Start! graphic)."""

    def __init__(self, tweens: TweenManager) -> None:
        self.tweens = tweens
        self.gen: int = 0
        self.countdown_text: Text | None = None
        self.start_graphic: Entity | None = None
        self._start_active: bool = False

    def _ensure_countdown_text(self) -> Text:
        if self.countdown_text is None:
            self.countdown_text = Text(
                text="",
                origin=(0, 0),
                position=(0.0, 0.08, -0.72),
                scale=1.6,
                color=color.rgba(*color_rgb(255, 240, 120)),
                font=FONT_PARTY_CONFETTI,
                enabled=False,
            )
        return self.countdown_text

    def show_countdown(self, value: int, frac: float = 0.0) -> None:
        """Display the centered 3-2-1 countdown number with pulsing scale."""
        txt = self._ensure_countdown_text()
        n = max(1, int(value))
        txt.text = str(n)
        txt.enabled = True
        txt.visible = True
        txt.scale = 1.55 + 0.55 * max(0.0, min(1.0, float(frac)))


    def tick_countdown(self, dt: float, remaining: float) -> tuple[float, bool, bool]:
        """Advance a countdown by dt, display 3-2-1 pulse, and return (new_remaining, sec_changed, finished).

        Safe to call on both host and clients: clients decrement locally between host
        integer-second sync packets so the display never hangs on 3.
        """
        import math
        prev_sec = int(math.ceil(max(0.0, remaining)))
        new_rem = max(0.0, float(remaining) - float(dt))
        if new_rem <= 0.0:
            self.hide_countdown()
            return 0.0, (prev_sec != 0), True
        cur_sec = max(1, int(math.ceil(new_rem)))
        frac = new_rem - math.floor(max(0.0, new_rem))
        self.show_countdown(cur_sec, frac)
        return new_rem, (cur_sec != prev_sec), False

    def hide_countdown(self) -> None:
        """Immediately hide and clear the 3-2-1 countdown text."""
        if self.countdown_text is not None:
            try:
                self.countdown_text.text = ""
                self.countdown_text.visible = False
                self.countdown_text.enabled = False
                self.countdown_text.scale = 1.0
            except Exception:
                pass

    def play_start(
        self,
        *,
        hold_duration: float = 0.72,
        width: float = 0.56,
        y: float = 0.08,
        on_start: Callable[[], None] | None = None,
        on_done: Callable[[], None] | None = None,
    ) -> Entity:
        """Hide countdown, bounce in the Start! graphic, hold briefly, then fade out."""
        self.hide_countdown()
        self.gen += 1
        my_gen = self.gen
        self._destroy_start_graphic()

        if on_start is not None:
            try:
                on_start()
            except Exception:
                pass

        fw = float(width)
        fh = fw / START_TEX_ASPECT
        ent = Entity(
            parent=camera.ui,
            model="quad",
            texture=TEX_START_TEXT,
            position=(0.0, y, -0.72),
            scale=(0.01, 0.01, 1.0),
            shader=unlit_shader,
        )
        self.start_graphic = ent
        try:
            from ursina import Audio as _Audio
            from settings import settings as _settings
            _Audio(VO_AP_START, autoplay=True, loop=False, volume=min(1.0, float(getattr(_settings, "sfx_volume", 0.9)) * 1.05))
        except Exception:
            pass
        self._start_active = True

        self.tweens.add(
            ent, "StartPopX", 0.01, fw, 0.36, "bounce",
            setter=lambda v, e=ent, g=my_gen: setattr(e, "scale_x", v) if g == self.gen else None,
        )
        self.tweens.add(
            ent, "StartPopY", 0.01, fh, 0.36, "bounce",
            setter=lambda v, e=ent, g=my_gen: setattr(e, "scale_y", v) if g == self.gen else None,
        )

        def _fade_out() -> None:
            if my_gen != self.gen or self.start_graphic is None:
                return
            g_ent = self.start_graphic

            def _set_alpha(v: float, e=g_ent, g=my_gen) -> None:
                if g != self.gen:
                    return
                try:
                    e.alpha = max(0.0, min(1.0, float(v)))
                except Exception:
                    pass

            def _finish() -> None:
                if my_gen != self.gen:
                    return
                self._destroy_start_graphic()
                if on_done is not None:
                    try:
                        on_done()
                    except Exception:
                        pass

            self.tweens.add(
                g_ent, "StartFade", 1.0, 0.0, 0.28, "linear",
                setter=_set_alpha,
                on_complete=_finish,
            )

        self.tweens.after(max(0.25, float(hold_duration)), _fade_out)
        return ent

    def _destroy_start_graphic(self) -> None:
        self._start_active = False
        if self.start_graphic is not None:
            try:
                destroy(self.start_graphic)
            except Exception:
                pass
            self.start_graphic = None

    def clear(self) -> None:
        """Destroy all countdown and Start! graphic entities and invalidate pending callbacks."""
        self.gen += 1
        self.hide_countdown()
        self._destroy_start_graphic()

    def dispose(self) -> None:
        """Fully tear down countdown text and Start! graphic on scene exit."""
        self.clear()
        if self.countdown_text is not None:
            try:
                destroy(self.countdown_text)
            except Exception:
                pass
            self.countdown_text = None
