"""Der Visualizer in der Groesse, die gerade da ist."""

from __future__ import annotations

from .visualizer import Visualizer


class FullscreenVisualizer(Visualizer):
    """Zeichnet dieselben Modi, aber so gross, wie der Platz es hergibt."""

    DEFAULT_CSS = """
    FullscreenVisualizer {
        height: 1fr;
        width: 100%;
        padding: 0;
        border: none;
    }
    """

    @property
    def rows(self) -> int:
        return max(super().rows, self.content_size.height)

    @property
    def cell(self) -> int:
        return max(1, (self.content_size.width - 4) // self.NUM_BARS)

    @property
    def columns(self) -> int:
        return max(super().columns, self.content_size.width)

    def indent(self, width: int) -> str:
        return " " * max(0, (self.content_size.width - width) // 2)
