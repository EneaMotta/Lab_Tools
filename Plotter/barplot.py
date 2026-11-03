"""
Publication-ready grouped bar plots from a small Python config file.

Usage
-----
Paste the config file (or folder) path into ``CONFIG_PATH`` below and run:

    python Plotter/barplot.py

Or pass the path directly:

    python Plotter/barplot.py Path/To/plot_config.py

The config defines ``values`` (replicate measurements per bar), ``Xticks``,
``Title``, etc.; see ``plot_config_template.py`` for the full reference.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import is_color_like, to_hex, to_rgb
from matplotlib.patches import Patch


# ---------------------------------------------------------------------------
#  Config selection
# ---------------------------------------------------------------------------

# Paste the path to the config file you want to run here (a file or a folder).
# Leave empty to use plot_config.py next to this script, or the template.
CONFIG_PATH = r""


# ---------------------------------------------------------------------------
#  Style tokens (edit here to change the look of every plot)
# ---------------------------------------------------------------------------

GRAY_LIGHT = "#D9D9D9"          # lightest xtick fill
GRAY_DARK = "#4D4D4D"           # darkest xtick fill
GRAY_SINGLE = "#8C8C8C"         # used when there is only one xtick
HATCH_PATTERNS = ("", "///", "...", "xxx", r"\\", "---", "+++", "ooo")

BAR_WIDTH = 0.8                 # total group width, as a fraction of one xtick
EDGE_COLOR = "black"
EDGE_LINEWIDTH = 0.8
HATCH_LINEWIDTH = 0.5

GRID_COLOR = "#D0D0D0"
GRID_LINEWIDTH = 0.5

FIGSIZE = (3.5, 2.8)            # inches
DPI = 300

FONT_SANS = ["Arial", "Helvetica", "DejaVu Sans"]
BASE_FONT_SIZE = 8
LABEL_SIZE = 9
TITLE_SIZE = 10

OUTPUT_FORMATS = ("png", "pdf", "svg")

LEGEND_LOCATIONS = (
    "best",
    "upper right",
    "upper left",
    "lower left",
    "lower right",
    "right",
    "center left",
    "center right",
    "lower center",
    "upper center",
    "center",
)

STYLE = {
    "font.family": "sans-serif",
    "font.sans-serif": FONT_SANS,
    "font.size": BASE_FONT_SIZE,
    "axes.labelsize": LABEL_SIZE,
    "axes.titlesize": TITLE_SIZE,
    "xtick.labelsize": BASE_FONT_SIZE,
    "ytick.labelsize": BASE_FONT_SIZE,
    "legend.fontsize": BASE_FONT_SIZE,
    "axes.linewidth": 0.8,
    "axes.edgecolor": "black",
    "xtick.direction": "out",
    "ytick.direction": "out",
    "xtick.major.width": 0.8,
    "ytick.major.width": 0.8,
    "xtick.major.size": 3.5,
    "ytick.major.size": 3.5,
    "legend.frameon": False,
    "figure.facecolor": "white",
    "axes.facecolor": "white",
    "savefig.facecolor": "white",
    "hatch.linewidth": HATCH_LINEWIDTH,
}


# ---------------------------------------------------------------------------
#  Config handling
# ---------------------------------------------------------------------------

@dataclass
class PlotConfig:
    values: np.ndarray
    xticks: list[str]
    legend_labels: list[str]
    title: str
    xaxis_label: str
    yaxis_label: str
    y_range: tuple[float, float] | None
    gap: tuple[float, float] | None
    errors: np.ndarray | None
    colors: list[str]
    patterns: list[str]
    output_base: Path
    output_formats: tuple[str, ...]
    dpi: int
    grid: bool
    show: bool
    figsize: tuple[float, float]
    xtick_rotation: float
    legend_loc: str
    tight_bbox: bool


def _resolve_config_path(raw) -> Path:
    """Accept a config file path, or a folder containing one."""
    path = Path(str(raw)).expanduser()
    if not path.is_dir():
        return path

    for name in ("plot_config.py", "config.py"):
        candidate = path / name
        if candidate.is_file():
            return candidate

    candidates = sorted(
        candidate
        for candidate in path.glob("*.py")
        if candidate.is_file() and candidate.name != "__init__.py"
    )
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise FileNotFoundError(f"no Python config file found in folder: {path}")

    names = ", ".join(candidate.name for candidate in candidates)
    raise ValueError(
        f"multiple Python config files found in folder '{path}': {names}; "
        "paste the path to the exact file instead"
    )


def _load_config(path: Path):
    if not path.is_file():
        raise FileNotFoundError(f"config file not found: {path}")

    spec = importlib.util.spec_from_file_location("barplot_user_config", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"could not load config file: {path}")

    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # give the user the real reason, without a traceback
        raise ValueError(f"could not execute config file '{path}': {exc}") from exc
    return module


def _as_float_pair(value, name: str) -> tuple[float, float]:
    if not isinstance(value, (list, tuple, np.ndarray)) or len(value) != 2:
        raise ValueError(f"'{name}' must be a pair of numbers, e.g. (0, 1); got {value!r}")
    try:
        lo, hi = float(value[0]), float(value[1])
    except (TypeError, ValueError) as exc:
        raise ValueError(f"'{name}' must contain numbers; got {value!r}") from exc
    if not np.isfinite(lo) or not np.isfinite(hi):
        raise ValueError(f"'{name}' must contain finite numbers; got {value!r}")
    if lo >= hi:
        raise ValueError(f"'{name}' needs lower < upper; got ({lo}, {hi})")
    return lo, hi


def _as_sequence(value, name: str) -> list:
    if not isinstance(value, (list, tuple, np.ndarray)) or len(value) == 0:
        raise ValueError(f"'{name}' must be a non-empty list; got {value!r}")
    return list(value)


def _text_attr(module, name: str, default: str = "") -> str:
    value = getattr(module, name, default)
    return default if value is None else str(value)


def _auto_ylim(values: np.ndarray, errors: np.ndarray | None) -> tuple[float, float]:
    data_min = float(values.min())
    data_max = float(values.max())
    if errors is not None:
        data_min = min(data_min, float((values - errors).min()))
        data_max = max(data_max, float((values + errors).max()))

    lo = min(0.0, data_min)
    hi = max(0.0, data_max)
    if hi - lo < 1e-12:
        hi = lo + 1.0

    span = hi - lo
    if lo < 0:
        lo -= 0.06 * span
    if hi > 0:
        hi += 0.10 * span
    return lo, hi


def _parse_replicate_values(raw_values, error_type: str) -> tuple[np.ndarray, np.ndarray | None]:
    """Turn per-xtick replicate lists into bar means and automatic errors."""
    if not isinstance(raw_values, (list, tuple, np.ndarray)) or len(raw_values) == 0:
        raise ValueError(
            "'values' must be a non-empty list with one entry per xtick; "
            "each entry contains one list of replicates per legend label"
        )

    rows: list[list[list[float]]] = []
    for xtick_index, row in enumerate(raw_values):
        if not isinstance(row, (list, tuple, np.ndarray)) or len(row) == 0:
            raise ValueError(
                f"'values[{xtick_index}]' must be a non-empty list/tuple "
                "with one entry per legend label"
            )

        series_entries: list[list[float]] = []
        for series_index, entry in enumerate(row):
            if isinstance(entry, (bool, np.bool_)):
                raise ValueError(
                    f"'values[{xtick_index}][{series_index}]' must be a number "
                    "or a list/tuple of replicate numbers"
                )

            if isinstance(entry, (int, float, np.integer, np.floating)):
                replicates = [float(entry)]
            elif isinstance(entry, (list, tuple, np.ndarray)):
                if len(entry) == 0:
                    raise ValueError(
                        f"'values[{xtick_index}][{series_index}]' contains no "
                        "replicates"
                    )
                try:
                    replicates = [float(value) for value in entry]
                except (TypeError, ValueError) as exc:
                    raise ValueError(
                        f"'values[{xtick_index}][{series_index}]' must contain "
                        "only numbers"
                    ) from exc
            else:
                raise ValueError(
                    f"'values[{xtick_index}][{series_index}]' must be a number "
                    "or a list/tuple of replicate numbers"
                )

            if not np.all(np.isfinite(replicates)):
                raise ValueError(
                    f"'values[{xtick_index}][{series_index}]' must not contain "
                    "NaN or infinite numbers"
                )
            series_entries.append(replicates)

        rows.append(series_entries)

    n_xticks = len(rows)
    n_series = len(rows[0])
    for xtick_index, row in enumerate(rows):
        if len(row) != n_series:
            raise ValueError(
                f"'values[{xtick_index}]' has {len(row)} bars but the first "
                f"xtick has {n_series}; every xtick needs one entry per "
                "legend label"
            )

    means = np.empty((n_xticks, n_series), dtype=float)
    errors = np.zeros((n_xticks, n_series), dtype=float)
    has_replicates = False

    for xtick_index, row in enumerate(rows):
        for series_index, replicates in enumerate(row):
            samples = np.asarray(replicates, dtype=float)
            means[xtick_index, series_index] = samples.mean()

            if samples.size > 1:
                has_replicates = True
                if error_type == "sd":
                    errors[xtick_index, series_index] = samples.std(ddof=1)
                elif error_type == "sem":
                    errors[xtick_index, series_index] = (
                        samples.std(ddof=1) / np.sqrt(samples.size)
                    )

    auto_errors = errors if error_type != "none" and has_replicates else None
    return means, auto_errors


def _build_colors(n_xticks: int, overrides: dict[int, str]) -> list[str]:
    if n_xticks == 1:
        colors = [GRAY_SINGLE]
    else:
        start = np.asarray(to_rgb(GRAY_LIGHT))
        end = np.asarray(to_rgb(GRAY_DARK))
        colors = [
            to_hex(start + (end - start) * t)
            for t in np.linspace(0.0, 1.0, n_xticks)
        ]

    for index, color in overrides.items():
        colors[index] = color
    return colors


def _resolve_color_overrides(module, n_xticks: int) -> dict[int, str]:
    raw = getattr(module, "color_overrides", None)
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(
            "'color_overrides' must be a dict such as {1: '#C0504D'} "
            "(0-based xtick index -> HEX colour)"
        )

    overrides: dict[int, str] = {}
    for key, value in raw.items():
        if isinstance(key, bool):
            raise ValueError(f"color override index must be an integer, got {key!r}")
        if isinstance(key, (int, np.integer)):
            index = int(key)
        elif isinstance(key, str) and key.strip().lstrip("+-").isdigit():
            index = int(key)
        else:
            raise ValueError(f"color override index must be an integer, got {key!r}")

        if not 0 <= index < n_xticks:
            raise ValueError(
                f"color override index {index} is outside the valid range "
                f"0..{n_xticks - 1}"
            )
        if not isinstance(value, str) or not is_color_like(value):
            raise ValueError(
                f"color override for xtick {index} must be a HEX colour "
                f"(e.g. '#C0504D'), got {value!r}"
            )
        overrides[index] = to_hex(value)
    return overrides


def _resolve_output(module, config_dir: Path) -> tuple[Path, tuple[str, ...]]:
    raw_path = getattr(module, "output_path", "barplot")
    if raw_path is None or str(raw_path).strip() == "":
        raw_path = "barplot"

    base = Path(str(raw_path)).expanduser()
    if base.suffix.lower().lstrip(".") in OUTPUT_FORMATS:
        base = base.with_suffix("")
    if not base.is_absolute():
        base = config_dir / base

    raw_formats = getattr(module, "output_formats", OUTPUT_FORMATS)
    if isinstance(raw_formats, str):
        raw_formats = [raw_formats]
    raw_formats = _as_sequence(raw_formats, "output_formats")

    formats: list[str] = []
    for fmt in raw_formats:
        fmt = str(fmt).lower().lstrip(".")
        if fmt not in OUTPUT_FORMATS:
            raise ValueError(
                f"unsupported output format '{fmt}'; choose from "
                f"{', '.join(OUTPUT_FORMATS)}"
            )
        if fmt not in formats:
            formats.append(fmt)
    return base, tuple(formats)


def _resolve_config(module, config_dir: Path) -> PlotConfig:
    raw_values = getattr(module, "values", None)
    if raw_values is None:
        raise ValueError("'values' is missing from the config file")

    error_type = str(getattr(module, "error_type", "sd")).strip().lower()
    if error_type not in ("sd", "sem", "none"):
        raise ValueError(
            "'error_type' must be 'sd', 'sem' or 'none'; "
            f"got {error_type!r}"
        )

    values, auto_errors = _parse_replicate_values(raw_values, error_type)
    n_xticks, n_series = values.shape

    xticks_raw = _as_sequence(getattr(module, "Xticks", None), "Xticks")
    xticks = [str(label) for label in xticks_raw]
    if len(xticks) != n_xticks:
        raise ValueError(
            f"'Xticks' has {len(xticks)} labels but 'values' has {n_xticks} "
            "entries (one per xtick)"
        )

    legend_raw = _as_sequence(getattr(module, "legend_label", None), "legend_label")
    legend_labels = [str(label) for label in legend_raw]
    if len(legend_labels) != n_series:
        raise ValueError(
            f"'legend_label' has {len(legend_labels)} entries but each xtick in "
            f"'values' has {n_series} bars"
        )

    raw_errors = getattr(module, "error", None)
    if raw_errors is None:
        errors = auto_errors
    else:
        try:
            errors = np.asarray(raw_errors, dtype=float)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "'error' must have one value per bar (one tuple per xtick)"
            ) from exc
        if errors.shape != values.shape:
            raise ValueError(
                f"'error' has shape {errors.shape} but the bar values have shape "
                f"{values.shape}; they must match"
            )
        if not np.all(np.isfinite(errors)):
            raise ValueError("'error' must not contain NaN or infinite numbers")
        if np.any(errors < 0):
            raise ValueError("'error' values must be non-negative")

    y_range_raw = getattr(module, "range", None)
    if y_range_raw is None:
        y_range_raw = getattr(module, "y_range", None)
    y_range = _as_float_pair(y_range_raw, "range") if y_range_raw is not None else None

    gap_raw = getattr(module, "gap", None)
    gap = _as_float_pair(gap_raw, "gap") if gap_raw is not None else None

    auto_min, auto_max = _auto_ylim(values, errors)
    if y_range is None:
        axis_min, axis_max = auto_min, auto_max
    else:
        axis_min, axis_max = y_range
        data_min = float(values.min())
        data_max = float(values.max())
        if errors is not None:
            data_min = min(data_min, float((values - errors).min()))
            data_max = max(data_max, float((values + errors).max()))
        if data_min < axis_min or data_max > axis_max:
            warnings.warn(
                "'range' clips part of the data; increase it or set it to None",
                stacklevel=2,
            )

    if gap is not None:
        gap_lo, gap_hi = gap
        if not (axis_min < gap_lo < gap_hi < axis_max):
            raise ValueError(
                f"gap ({gap_lo:g}, {gap_hi:g}) must satisfy "
                f"axis min < gap[0] < gap[1] < axis max; the axis range is "
                f"({axis_min:g}, {axis_max:g})"
            )
        inside_gap = (values > gap_lo) & (values < gap_hi)
        if np.any(inside_gap):
            warnings.warn(
                f"{int(inside_gap.sum())} bar(s) have heights inside the gap "
                f"({gap_lo:g}, {gap_hi:g}) and will not be visible",
                stacklevel=2,
            )

    overrides = _resolve_color_overrides(module, n_xticks)
    colors = _build_colors(n_xticks, overrides)
    patterns = [
        HATCH_PATTERNS[index % len(HATCH_PATTERNS)]
        for index in range(n_series)
    ]

    output_base, output_formats = _resolve_output(module, config_dir)

    try:
        dpi = int(getattr(module, "dpi", DPI))
    except (TypeError, ValueError) as exc:
        raise ValueError("'dpi' must be a positive integer") from exc
    if dpi <= 0:
        raise ValueError("'dpi' must be a positive integer")

    raw_figsize = getattr(module, "figsize", None)
    if raw_figsize is None:
        figsize = FIGSIZE
    else:
        if not isinstance(raw_figsize, (list, tuple, np.ndarray)) or len(raw_figsize) != 2:
            raise ValueError("'figsize' must be a pair such as (3.5, 2.8)")
        try:
            figsize = (float(raw_figsize[0]), float(raw_figsize[1]))
        except (TypeError, ValueError) as exc:
            raise ValueError("'figsize' must be a pair of numbers") from exc
        if figsize[0] <= 0 or figsize[1] <= 0:
            raise ValueError("'figsize' values must be positive")

    try:
        xtick_rotation = float(getattr(module, "xtick_rotation", 0))
    except (TypeError, ValueError) as exc:
        raise ValueError("'xtick_rotation' must be a number of degrees") from exc
    if not np.isfinite(xtick_rotation):
        raise ValueError("'xtick_rotation' must be a finite number of degrees")

    legend_loc = str(getattr(module, "legend_loc", "best")).strip().lower()
    if legend_loc not in LEGEND_LOCATIONS:
        raise ValueError(
            f"unsupported legend_loc '{legend_loc}'; choose from "
            + ", ".join(repr(loc) for loc in LEGEND_LOCATIONS)
        )

    return PlotConfig(
        values=values,
        xticks=xticks,
        legend_labels=legend_labels,
        title=_text_attr(module, "Title"),
        xaxis_label=_text_attr(module, "xaxis_label"),
        yaxis_label=_text_attr(module, "yaxis_label"),
        y_range=y_range,
        gap=gap,
        errors=errors,
        colors=colors,
        patterns=patterns,
        output_base=output_base,
        output_formats=output_formats,
        dpi=dpi,
        grid=bool(getattr(module, "grid", True)),
        show=bool(getattr(module, "show", True)),
        figsize=figsize,
        xtick_rotation=xtick_rotation,
        legend_loc=legend_loc,
        tight_bbox=bool(getattr(module, "tight_bbox", True)),
    )


# ---------------------------------------------------------------------------
#  Drawing
# ---------------------------------------------------------------------------

def _style_axis(ax, grid: bool) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_visible(True)
        ax.spines[side].set_linewidth(0.8)
        ax.spines[side].set_color("black")

    ax.tick_params(
        axis="both",
        which="major",
        direction="out",
        length=3.5,
        width=0.8,
        colors="black",
    )
    ax.set_axisbelow(True)
    if grid:
        ax.yaxis.grid(True, color=GRID_COLOR, linewidth=GRID_LINEWIDTH)
        ax.xaxis.grid(False)
    else:
        ax.grid(False)


def _draw_bars(
    ax,
    x: np.ndarray,
    values: np.ndarray,
    errors: np.ndarray | None,
    colors: list[str],
    patterns: list[str],
) -> None:
    n_xticks, n_series = values.shape
    width = BAR_WIDTH / n_series
    error_kw = {
        "ecolor": "black",
        "elinewidth": 0.8,
        "capsize": 2.5,
        "capthick": 0.8,
    }

    for series in range(n_series):
        offset = (series - (n_series - 1) / 2.0) * width
        kwargs = {}
        if errors is not None:
            kwargs["yerr"] = errors[:, series]
            kwargs["error_kw"] = error_kw

        ax.bar(
            x + offset,
            values[:, series],
            width=width,
            color=colors,
            edgecolor=EDGE_COLOR,
            linewidth=EDGE_LINEWIDTH,
            hatch=patterns[series],
            zorder=3,
            **kwargs,
        )


def _legend_handles(cfg: PlotConfig) -> list[Patch]:
    return [
        Patch(
            facecolor=GRAY_LIGHT,
            edgecolor=EDGE_COLOR,
            linewidth=EDGE_LINEWIDTH,
            hatch=pattern,
            label=label,
        )
        for pattern, label in zip(cfg.patterns, cfg.legend_labels)
    ]


def _apply_xticks(ax, x: np.ndarray, labels: list[str], rotation: float) -> None:
    ax.set_xticks(x)
    if rotation:
        ax.set_xticklabels(
            labels,
            rotation=rotation,
            ha="right",
            rotation_mode="anchor",
        )
    else:
        ax.set_xticklabels(labels)


def _add_legend(ax, cfg: PlotConfig) -> None:
    ax.legend(
        handles=_legend_handles(cfg),
        loc=cfg.legend_loc,
        frameon=False,
        handlelength=1.6,
        borderaxespad=0.6,
        labelspacing=0.4,
    )


def _draw_break_marks(ax_top, ax_bottom, d: float = 0.015) -> None:
    kwargs = {
        "color": "black",
        "clip_on": False,
        "linewidth": 0.8,
        "solid_capstyle": "butt",
    }
    for ax, y_start, y_end in ((ax_top, -d, d), (ax_bottom, 1 - d, 1 + d)):
        ax.plot((-d, d), (y_start, y_end), transform=ax.transAxes, **kwargs)
        ax.plot((1 - d, 1 + d), (y_start, y_end), transform=ax.transAxes, **kwargs)


def _render_single(cfg: PlotConfig):
    n_xticks = len(cfg.xticks)
    x = np.arange(n_xticks)

    fig, ax = plt.subplots(figsize=cfg.figsize)
    _style_axis(ax, cfg.grid)
    _draw_bars(ax, x, cfg.values, cfg.errors, cfg.colors, cfg.patterns)

    if cfg.y_range is None:
        axis_min, axis_max = _auto_ylim(cfg.values, cfg.errors)
    else:
        axis_min, axis_max = cfg.y_range
    ax.set_xlim(-0.5, n_xticks - 0.5)
    ax.set_ylim(axis_min, axis_max)

    _apply_xticks(ax, x, cfg.xticks, cfg.xtick_rotation)
    if cfg.xaxis_label:
        ax.set_xlabel(cfg.xaxis_label)
    if cfg.yaxis_label:
        ax.set_ylabel(cfg.yaxis_label)
    if cfg.title:
        ax.set_title(cfg.title, pad=8)
    _add_legend(ax, cfg)

    fig.tight_layout(pad=0.5)
    return fig


def _render_broken(cfg: PlotConfig):
    n_xticks = len(cfg.xticks)
    x = np.arange(n_xticks)
    gap_lo, gap_hi = cfg.gap

    if cfg.y_range is None:
        axis_min, axis_max = _auto_ylim(cfg.values, cfg.errors)
    else:
        axis_min, axis_max = cfg.y_range

    bottom_span = gap_lo - axis_min
    top_span = axis_max - gap_hi

    # Keep both panels readable even when one span is very small.
    weights = np.array([max(top_span, 1e-9), max(bottom_span, 1e-9)])
    weights = weights / weights.sum()
    weights = np.maximum(weights, 0.18)
    weights = weights / weights.sum()

    fig, (ax_top, ax_bottom) = plt.subplots(
        2,
        1,
        sharex=True,
        figsize=cfg.figsize,
        gridspec_kw={
            "height_ratios": [float(weights[0]), float(weights[1])],
            "hspace": 0.06,
        },
    )

    bottom_margin = 0.18 if cfg.xtick_rotation == 0 else 0.24
    fig.subplots_adjust(
        left=0.17,
        right=0.97,
        bottom=bottom_margin,
        top=0.88,
        hspace=0.06,
    )

    for ax in (ax_top, ax_bottom):
        _style_axis(ax, cfg.grid)
        _draw_bars(ax, x, cfg.values, cfg.errors, cfg.colors, cfg.patterns)

    ax_top.set_ylim(gap_hi, axis_max)
    ax_bottom.set_ylim(axis_min, gap_lo)

    ax_top.spines["bottom"].set_visible(False)
    ax_bottom.spines["top"].set_visible(False)
    ax_top.tick_params(axis="x", which="both", bottom=False, labelbottom=False)
    ax_bottom.tick_params(axis="x", which="both", top=False, labeltop=False)

    ax_bottom.set_xlim(-0.5, n_xticks - 0.5)
    _apply_xticks(ax_bottom, x, cfg.xticks, cfg.xtick_rotation)

    if cfg.xaxis_label:
        ax_bottom.set_xlabel(cfg.xaxis_label)
    if cfg.yaxis_label:
        y_center = (ax_top.get_position().y1 + ax_bottom.get_position().y0) / 2
        label_x = min(0.16 / cfg.figsize[0], 0.08)
        fig.text(
            label_x,
            y_center,
            cfg.yaxis_label,
            rotation=90,
            ha="center",
            va="center",
            fontsize=LABEL_SIZE,
        )
    if cfg.title:
        ax_top.set_title(cfg.title, pad=8)

    _add_legend(ax_top, cfg)
    _draw_break_marks(ax_top, ax_bottom)
    return fig


# ---------------------------------------------------------------------------
#  Entry points
# ---------------------------------------------------------------------------

def plot_from_config(config_path, show: bool | None = None) -> list[Path]:
    """Render the plot described by ``config_path`` and return written files."""
    path = _resolve_config_path(config_path).resolve()
    module = _load_config(path)
    cfg = _resolve_config(module, path.parent)

    do_show = cfg.show if show is None else show
    written: list[Path] = []

    with mpl.rc_context(STYLE):
        figure = _render_broken(cfg) if cfg.gap is not None else _render_single(cfg)
        cfg.output_base.parent.mkdir(parents=True, exist_ok=True)

        for fmt in cfg.output_formats:
            target = cfg.output_base.parent / f"{cfg.output_base.name}.{fmt}"
            save_kwargs = {"dpi": cfg.dpi, "facecolor": "white"}
            if cfg.tight_bbox:
                save_kwargs["bbox_inches"] = "tight"
                save_kwargs["pad_inches"] = 0.02
            figure.savefig(target, **save_kwargs)
            written.append(target)

        if do_show:
            plt.show()
        else:
            plt.close(figure)

    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create a publication-ready grouped bar plot from a Python config file."
    )
    parser.add_argument(
        "config",
        nargs="?",
        default=None,
        help=(
            "path to the config file or its folder (overrides CONFIG_PATH; "
            "default: plot_config.py or the template)"
        ),
    )
    parser.add_argument(
        "--no-show",
        action="store_true",
        help="do not open the preview window (still writes the output files)",
    )
    args = parser.parse_args(argv)

    if args.config:
        raw_config = args.config
    elif CONFIG_PATH.strip():
        raw_config = CONFIG_PATH
    else:
        raw_config = None

    if raw_config is not None:
        config_path = _resolve_config_path(raw_config)
    else:
        config_path = Path(__file__).with_name("plot_config.py")
        if not config_path.is_file():
            config_path = Path(__file__).with_name("plot_config_template.py")

    try:
        written = plot_from_config(
            config_path,
            show=False if args.no_show else None,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"barplot: error: {exc}", file=sys.stderr)
        return 2

    print(f"config: {config_path}")
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
