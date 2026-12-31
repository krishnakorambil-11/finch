"""What every graph in this research shares: its colors and its look.

Drawing needs `pip install -r research/requirements.txt`.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#a3a3a3"


def clean(ax, title: str, note: str, grid: str) -> None:
    ax.set_title(title, loc="left", fontsize=12.5, fontweight="bold", color=INK, pad=26)
    ax.text(0, 1.03, note, transform=ax.transAxes, fontsize=9.5, color=MUTED)
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0, colors=MUTED, labelsize=9.5)
    ax.grid(axis=grid, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def draw(name: str, chart, folder: Path, size: tuple[float, float] = (8, 5.5)) -> None:
    """Each chart is an image of its own."""
    plt.rcParams["font.family"] = ["Segoe UI", "DejaVu Sans"]
    figure, ax = plt.subplots(figsize=size, facecolor="white")
    chart(ax)
    folder.mkdir(exist_ok=True)
    figure.savefig(folder / f"{name}.png", dpi=130, bbox_inches="tight", pad_inches=0.3)
    plt.close(figure)
    print(folder / f"{name}.png")
