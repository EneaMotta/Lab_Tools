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
from matplotlib.ticker import MultipleLocator
from matplotlib.transforms import Bbox


# ---------------------------------------------------------------------------
#  Config selection
# ---------------------------------------------------------------------------

# Paste the path to the config file you want to run here (a file or a folder).
# Leave empty to use plot_config.py next to this script, or the template.
CONFIG_PATH = r"Z:/Exchange/SMeurant/Enea/Thesis/XP06 mtDNA from Medium/XP06 qPCR Plot.py"


# ---------------------------------------------------------------------------
#  Style tokens (edit here to change the look of every plot)
# ---------------------------------------------------------------------------

GRAY_LIGHT = "#D9D9D9"          # lightest xtick fill
GRAY_DARK = "#4D4D4D"           # darkest xtick fill
GRAY_SINGLE = "#8C8C8C"         # used when there is only one xtick
HATCH_PATTERNS = ("", "///", "...", "xxx", r"\\", "---", "+++", "ooo")

BAR_WIDTH = 0.3                # total group width (75% of the previous 0.6)
XTICK_GAP = 0.15                 # empty gap between neighbouring bar groups (data units)
XTICK_STEP = BAR_WIDTH + XTICK_GAP
XTICK_SCALE = 1.0               # inches per data unit on the x axis
LEFT_MARGIN = 0.9               # inches reserved for y ticks / y label
TOP_MARGIN = 0.35               # inches reserved for the title
BOTTOM_MARGIN = 0.5             # inches reserved for x ticks / x label
ROTATED_BOTTOM_MARGIN = 0.72    # same, for rotated x tick labels
LEGEND_PADDING = 0.10            # inches between axes and legend
YLABEL_PAD = 2.0                # points between y label and y tick labels
SAVE_PAD = 0.02                 # inches around the tight-cropped figure
YLABEL_LEFT_PAD = 0.04          # extra inches left of the y label
EDGE_COLOR = "black"
EDGE_LINEWIDTH = 1.0            # bar contours
AXIS_LINEWIDTH = 1.0            # spines, ticks, error bars, and brackets
HATCH_LINEWIDTH = 0.6

GRID_COLOR = "#D0D0D0"
GRID_LINEWIDTH = 0.5

FIGSIZE = (3.5, 2.8)            # inches
DPI = 300

FONT_SANS = ["Arial", "Helvetica", "DejaVu Sans"]
FONT_WEIGHT = "semibold"
BASE_FONT_SIZE = 8
LABEL_SIZE = 8
TITLE_SIZE = 10
STAT_TEXT_SIZE = 7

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
    "font.weight": FONT_WEIGHT,
    "font.size": BASE_FONT_SIZE,
    "axes.labelsize": LABEL_SIZE,
    "axes.labelweight": FONT_WEIGHT,
    "axes.titlesize": TITLE_SIZE,
    "axes.titleweight": FONT_WEIGHT,
    "xtick.labelsize": BASE_FONT_SIZE,
    "ytick.labelsize": BASE_FONT_SIZE,
    "legend.fontsize": BASE_FONT_SIZE,
    "axes.linewidth": AXIS_LINEWIDTH,
    "axes.edgecolor": "black",
    "xtick.direction": "out",
    "ytick.direction": "out",
    "xtick.major.width": AXIS_LINEWIDTH,
    "ytick.major.width": AXIS_LINEWIDTH,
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
class StatTest:
    xtick: tuple[int, int]
    series: tuple[int, int]
    level: float
    test: str
    label: str | None


@dataclass
class PlotConfig:
    values: np.ndarray
    replicates: list[list[np.ndarray]]
    xticks: list[str]
    legend_labels: list[str]
    title: str
    xaxis_label: str
    yaxis_label: str
    y_range: tuple[float, float] | None
    axis_min: float
    axis_max: float
    gap: tuple[float, float] | None
    errors: np.ndarray | None
    colors: list[str]
    patterns: list[str]
    output_base: Path
    output_formats: tuple[str, ...]
    dpi: int
    grid: bool
    grid_spacing: float | None
    grid_linewidth: float
    stat_tests: list[StatTest]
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


def _parse_replicate_values(
    raw_values, error_type: str
) -> tuple[np.ndarray, np.ndarray | None, list[list[np.ndarray]]]:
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
    samples = [
        [np.asarray(replicates, dtype=float) for replicates in row]
        for row in rows
    ]
    return means, auto_errors, samples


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


def _as_index(value, name: str) -> int:
    if isinstance(value, (bool, np.bool_)):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, str) and value.strip().lstrip("+-").isdigit():
        return int(value)
    raise ValueError(f"{name} must be an integer, got {value!r}")


def _resolve_stat_tests(
    module,
    replicates: list[list[np.ndarray]],
    n_xticks: int,
    n_series: int,
) -> list[StatTest]:
    raw = getattr(module, "stat_tests", None)
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise ValueError(
            "'stat_tests' must be a list of dicts such as "
            "[{'xticks': (0, 1), 'series': 1, 'level': 2.0}]"
        )

    supported = ("welch", "student", "mannwhitney")
    allowed_keys = {"xticks", "xtick", "series", "level", "test", "label"}
    tests: list[StatTest] = []

    for test_index, entry in enumerate(raw):
        name = f"stat_tests[{test_index}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{name} must be a dict, got {entry!r}")

        unknown = set(entry) - allowed_keys
        if unknown:
            raise ValueError(
                f"{name} has unknown key(s): {', '.join(sorted(unknown))}; "
                f"allowed keys are {', '.join(sorted(allowed_keys))}"
            )

        has_xticks = "xticks" in entry
        has_xtick = "xtick" in entry
        if has_xticks and has_xtick:
            raise ValueError(
                f"{name} cannot use both 'xtick' and 'xticks'; use 'xticks' to "
                "compare across two xticks or 'xtick' to compare two series "
                "inside one xtick"
            )
        if not has_xticks and not has_xtick:
            raise ValueError(
                f"{name} is missing 'xticks' (e.g. (0, 1)) or 'xtick' (e.g. 0)"
            )

        if has_xtick:
            # Compare two series inside the same xtick.
            tick_index = _as_index(entry["xtick"], f"{name}['xtick']")
            if not 0 <= tick_index < n_xticks:
                raise ValueError(
                    f"{name}['xtick'] index {tick_index} is outside the valid "
                    f"range 0..{n_xticks - 1}"
                )

            raw_series = entry.get("series")
            if not isinstance(raw_series, (list, tuple, np.ndarray)) or len(raw_series) != 2:
                raise ValueError(
                    f"{name}['series'] must be a pair such as (0, 1) when "
                    "comparing two series inside one xtick"
                )
            left_series = _as_index(raw_series[0], f"{name}['series'][0]")
            right_series = _as_index(raw_series[1], f"{name}['series'][1]")
            for series_index in (left_series, right_series):
                if not 0 <= series_index < n_series:
                    raise ValueError(
                        f"{name}['series'] index {series_index} is outside the "
                        f"valid range 0..{n_series - 1}"
                    )
            if left_series == right_series:
                raise ValueError(
                    f"{name}['series'] must reference two different series"
                )

            xtick_pair = (tick_index, tick_index)
            series_pair = (left_series, right_series)
        else:
            # Compare the same series across two xticks.
            raw_pair = entry["xticks"]
            if not isinstance(raw_pair, (list, tuple, np.ndarray)) or len(raw_pair) != 2:
                raise ValueError(f"{name}['xticks'] must be a pair such as (0, 1)")
            left_index = _as_index(raw_pair[0], f"{name}['xticks'][0]")
            right_index = _as_index(raw_pair[1], f"{name}['xticks'][1]")
            for tick_index in (left_index, right_index):
                if not 0 <= tick_index < n_xticks:
                    raise ValueError(
                        f"{name}['xticks'] index {tick_index} is outside the valid "
                        f"range 0..{n_xticks - 1}"
                    )
            if left_index == right_index:
                raise ValueError(
                    f"{name}['xticks'] must reference two different xticks; "
                    "use 'xtick' to compare two series inside one xtick"
                )

            series = _as_index(entry.get("series", 0), f"{name}['series']")
            if not 0 <= series < n_series:
                raise ValueError(
                    f"{name}['series'] index {series} is outside the valid range "
                    f"0..{n_series - 1}"
                )

            xtick_pair = (left_index, right_index)
            series_pair = (series, series)

        if "level" not in entry:
            raise ValueError(f"{name} is missing 'level' (the bracket height)")
        try:
            level = float(entry["level"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name}['level'] must be a number") from exc
        if not np.isfinite(level):
            raise ValueError(f"{name}['level'] must be a finite number")

        test = str(entry.get("test", "welch")).strip().lower()
        if test not in supported:
            raise ValueError(
                f"{name}['test'] must be one of {', '.join(supported)}; "
                f"got {test!r}"
            )

        left_size = replicates[xtick_pair[0]][series_pair[0]].size
        right_size = replicates[xtick_pair[1]][series_pair[1]].size
        if test in ("welch", "student") and (left_size < 2 or right_size < 2):
            raise ValueError(
                f"{name} needs at least 2 replicates per bar for the {test!r} "
                f"test; the first bar has {left_size} and the second has "
                f"{right_size}"
            )

        label = entry.get("label")
        if label is not None:
            label = str(label)

        tests.append(
            StatTest(
                xtick=xtick_pair,
                series=series_pair,
                level=level,
                test=test,
                label=label,
            )
        )

    return tests


def _validate_stat_tests(
    tests: list[StatTest],
    axis_min: float,
    axis_max: float,
    gap: tuple[float, float] | None,
) -> None:
    for index, spec in enumerate(tests):
        name = f"stat_tests[{index}]"
        if not axis_min < spec.level < axis_max:
            raise ValueError(
                f"{name}['level'] = {spec.level:g} is outside the displayed "
                f"y range ({axis_min:g}, {axis_max:g}); choose a level inside it"
            )
        if gap is not None and gap[0] <= spec.level <= gap[1]:
            raise ValueError(
                f"{name}['level'] = {spec.level:g} falls inside the gap "
                f"({gap[0]:g}, {gap[1]:g}); move it above or below the gap"
            )

        panel_lo = axis_min if gap is None or spec.level < gap[0] else gap[1]
        panel_hi = axis_max if gap is None or spec.level > gap[1] else gap[0]
        panel_span = panel_hi - panel_lo
        if panel_span > 0 and panel_hi - spec.level < 0.06 * panel_span:
            warnings.warn(
                f"{name}['level'] = {spec.level:g} is close to the top of its "
                "axis panel; the bracket label may be clipped. Lower the level "
                "or raise the axis range.",
                stacklevel=2,
            )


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

    values, auto_errors, replicates = _parse_replicate_values(raw_values, error_type)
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

    stat_tests = _resolve_stat_tests(module, replicates, n_xticks, n_series)

    y_range_raw = getattr(module, "range", None)
    if y_range_raw is None:
        y_range_raw = getattr(module, "y_range", None)
    y_range = _as_float_pair(y_range_raw, "range") if y_range_raw is not None else None

    gap_raw = getattr(module, "gap", None)
    gap = _as_float_pair(gap_raw, "gap") if gap_raw is not None else None

    auto_min, auto_max = _auto_ylim(values, errors)
    if y_range is None:
        axis_min, axis_max = auto_min, auto_max
        if stat_tests:
            # Leave room above the highest bracket so its label is not clipped.
            highest = max(spec.level for spec in stat_tests)
            axis_max = max(axis_max, highest + 0.08 * (highest - axis_min))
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

    _validate_stat_tests(stat_tests, axis_min, axis_max, gap)

    raw_grid_spacing = getattr(module, "grid_spacing", None)
    if raw_grid_spacing is None:
        grid_spacing = None
    else:
        try:
            grid_spacing = float(raw_grid_spacing)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "'grid_spacing' must be a positive number or None"
            ) from exc
        if not np.isfinite(grid_spacing) or grid_spacing <= 0:
            raise ValueError("'grid_spacing' must be a positive number or None")

    raw_grid_linewidth = getattr(module, "grid_linewidth", GRID_LINEWIDTH)
    if isinstance(raw_grid_linewidth, (bool, np.bool_)):
        raise ValueError("'grid_linewidth' must be a positive number")
    try:
        grid_linewidth = float(raw_grid_linewidth)
    except (TypeError, ValueError) as exc:
        raise ValueError("'grid_linewidth' must be a positive number") from exc
    if not np.isfinite(grid_linewidth) or grid_linewidth <= 0:
        raise ValueError("'grid_linewidth' must be a positive number")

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
        replicates=replicates,
        xticks=xticks,
        legend_labels=legend_labels,
        title=_text_attr(module, "Title"),
        xaxis_label=_text_attr(module, "xaxis_label"),
        yaxis_label=_text_attr(module, "yaxis_label"),
        y_range=y_range,
        axis_min=axis_min,
        axis_max=axis_max,
        gap=gap,
        errors=errors,
        colors=colors,
        patterns=patterns,
        output_base=output_base,
        output_formats=output_formats,
        dpi=dpi,
        grid=bool(getattr(module, "grid", True)),
        grid_spacing=grid_spacing,
        grid_linewidth=grid_linewidth,
        stat_tests=stat_tests,
        show=bool(getattr(module, "show", True)),
        figsize=figsize,
        xtick_rotation=xtick_rotation,
        legend_loc=legend_loc,
        tight_bbox=bool(getattr(module, "tight_bbox", True)),
    )


# ---------------------------------------------------------------------------
#  Drawing
# ---------------------------------------------------------------------------

def _style_axis(
    ax,
    grid: bool,
    grid_spacing: float | None = None,
    grid_linewidth: float = GRID_LINEWIDTH,
) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_visible(True)
        ax.spines[side].set_linewidth(AXIS_LINEWIDTH)
        ax.spines[side].set_color("black")

    ax.tick_params(
        axis="both",
        which="major",
        direction="out",
        length=3.5,
        width=AXIS_LINEWIDTH,
        colors="black",
    )
    if grid_spacing is not None:
        ax.yaxis.set_major_locator(MultipleLocator(grid_spacing))
    ax.set_axisbelow(True)
    if grid:
        ax.yaxis.grid(True, color=GRID_COLOR, linewidth=grid_linewidth)
        ax.xaxis.grid(False)
    else:
        ax.grid(False)


def _bar_offset(series: int, n_series: int) -> float:
    width = BAR_WIDTH / n_series
    return (series - (n_series - 1) / 2.0) * width


def _x_positions(n_xticks: int) -> np.ndarray:
    return np.arange(n_xticks, dtype=float) * XTICK_STEP


def _x_limits(n_xticks: int) -> tuple[float, float]:
    half_step = XTICK_STEP / 2.0
    return -half_step, (n_xticks - 1) * XTICK_STEP + half_step


def _figure_geometry(n_xticks: int) -> tuple[float, float]:
    axes_width = n_xticks * XTICK_STEP * XTICK_SCALE
    return LEFT_MARGIN + axes_width + LEGEND_PADDING, axes_width


def _bottom_margin(cfg: PlotConfig) -> float:
    if not cfg.xtick_rotation:
        return BOTTOM_MARGIN
    longest = max((len(label) for label in cfg.xticks), default=0)
    angle = np.deg2rad(abs(cfg.xtick_rotation))
    label_height = longest * BASE_FONT_SIZE * 0.58 / 72.0 * np.sin(angle)
    return max(ROTATED_BOTTOM_MARGIN, label_height + 0.12)


def _apply_layout(fig, cfg: PlotConfig, width: float, axes_width: float) -> None:
    height = fig.get_figheight()
    bottom = _bottom_margin(cfg)
    fig.subplots_adjust(
        left=LEFT_MARGIN / width,
        right=(LEFT_MARGIN + axes_width) / width,
        bottom=bottom / height,
        top=1.0 - TOP_MARGIN / height,
    )


def _legend_outside(cfg: PlotConfig) -> tuple[str, tuple[float, float]]:
    if cfg.legend_loc.startswith("upper"):
        return "upper left", (1.02, 1.0)
    if cfg.legend_loc.startswith("lower"):
        return "lower left", (1.02, 0.0)
    return "center left", (1.02, 0.5)


def _fit_legend(fig, legend, cfg: PlotConfig, axes_width: float) -> None:
    if legend is None:
        return

    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    legend_width = legend.get_window_extent(renderer).width / fig.dpi
    anchor_gap = 0.02 * axes_width
    required = (
        LEFT_MARGIN + axes_width + anchor_gap + legend_width + LEGEND_PADDING
    )
    current = fig.get_figwidth()
    if required > current + 1e-6:
        fig.set_size_inches(required, fig.get_figheight())
        _apply_layout(fig, cfg, required, axes_width)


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
        "elinewidth": AXIS_LINEWIDTH,
        "capsize": 2.5,
        "capthick": AXIS_LINEWIDTH,
    }

    for series in range(n_series):
        offset = _bar_offset(series, n_series)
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


def _stat_test_pvalue(cfg: PlotConfig, spec: StatTest) -> float:
    try:
        from scipy import stats as scipy_stats
    except ImportError as exc:
        raise ValueError(
            "'stat_tests' requires scipy; install it with: pip install scipy"
        ) from exc

    left = cfg.replicates[spec.xtick[0]][spec.series[0]]
    right = cfg.replicates[spec.xtick[1]][spec.series[1]]

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if spec.test == "welch":
            result = scipy_stats.ttest_ind(left, right, equal_var=False)
        elif spec.test == "student":
            result = scipy_stats.ttest_ind(left, right, equal_var=True)
        else:
            result = scipy_stats.mannwhitneyu(left, right, alternative="two-sided")

    p_value = float(result.pvalue)
    if not np.isfinite(p_value):
        raise ValueError(
            "could not compute a p-value for stat test between "
            f"(xtick {spec.xtick[0]}, series {spec.series[0]}) and "
            f"(xtick {spec.xtick[1]}, series {spec.series[1]}); check the "
            "replicates or use a different 'test'"
        )
    return p_value


def _significance_label(p_value: float) -> str:
    if p_value < 0.001:
        return "***"
    if p_value < 0.01:
        return "**"
    if p_value < 0.05:
        return "*"
    return "ns"


def _draw_stat_tests(
    ax,
    cfg: PlotConfig,
    x: np.ndarray,
    y_lo: float,
    y_hi: float,
) -> None:
    n_series = cfg.values.shape[1]
    span = y_hi - y_lo
    tick_depth = 0.03 * span if span > 0 else 0.0

    for spec in cfg.stat_tests:
        if not y_lo <= spec.level <= y_hi:
            continue

        offset_left = _bar_offset(spec.series[0], n_series)
        offset_right = _bar_offset(spec.series[1], n_series)
        x_left = x[spec.xtick[0]] + offset_left
        x_right = x[spec.xtick[1]] + offset_right
        xa, xb = sorted((x_left, x_right))

        text = spec.label
        if text is None:
            text = _significance_label(_stat_test_pvalue(cfg, spec))

        ax.plot(
            [xa, xa, xb, xb],
            [spec.level - tick_depth, spec.level, spec.level, spec.level - tick_depth],
            color="black",
            linewidth=AXIS_LINEWIDTH,
            solid_capstyle="butt",
            clip_on=False,
            zorder=5,
        )
        if text:
            ax.annotate(
                text,
                xy=((xa + xb) / 2.0, spec.level),
                xytext=(0, 2),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=STAT_TEXT_SIZE,
                color="black",
                clip_on=False,
                zorder=6,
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


def _add_legend(ax, cfg: PlotConfig):
    loc, anchor = _legend_outside(cfg)
    return ax.legend(
        handles=_legend_handles(cfg),
        loc=loc,
        bbox_to_anchor=anchor,
        frameon=False,
        handlelength=1.6,
        borderaxespad=0.0,
        labelspacing=0.4,
    )


def _draw_break_marks(ax_top, ax_bottom, d: float = 0.015) -> None:
    kwargs = {
        "color": "black",
        "clip_on": False,
        "linewidth": AXIS_LINEWIDTH,
        "solid_capstyle": "butt",
    }
    for ax, y_start, y_end in ((ax_top, -d, d), (ax_bottom, 1 - d, 1 + d)):
        ax.plot((-d, d), (y_start, y_end), transform=ax.transAxes, **kwargs)
        ax.plot((1 - d, 1 + d), (y_start, y_end), transform=ax.transAxes, **kwargs)


def _add_broken_ylabel(fig, axes, cfg: PlotConfig) -> None:
    """Place one y label next to the tick labels of a broken-axis plot."""
    if not cfg.yaxis_label:
        return

    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    tick_boxes = [
        label.get_window_extent(renderer)
        for ax in axes
        for label in ax.get_yticklabels()
        if label.get_text().strip()
    ]

    y_center = (axes[0].get_position().y1 + axes[-1].get_position().y0) / 2.0
    label = fig.text(
        0.0,
        y_center,
        cfg.yaxis_label,
        rotation=90,
        ha="center",
        va="center",
        fontsize=LABEL_SIZE,
    )

    tick_left = min((box.x0 for box in tick_boxes), default=0.0) / fig.dpi
    label_width = label.get_window_extent(renderer).width / fig.dpi
    label_x = tick_left - YLABEL_PAD / 72.0 - label_width / 2.0
    label.set_x(max(label_x / fig.get_figwidth(), 0.01))


def _render_single(cfg: PlotConfig):
    n_xticks = len(cfg.xticks)
    x = _x_positions(n_xticks)
    width, axes_width = _figure_geometry(n_xticks)

    fig, ax = plt.subplots(figsize=(width, cfg.figsize[1]))
    _apply_layout(fig, cfg, width, axes_width)
    _style_axis(ax, cfg.grid, cfg.grid_spacing, cfg.grid_linewidth)
    _draw_bars(ax, x, cfg.values, cfg.errors, cfg.colors, cfg.patterns)

    ax.set_xlim(*_x_limits(n_xticks))
    ax.set_ylim(cfg.axis_min, cfg.axis_max)
    _draw_stat_tests(ax, cfg, x, cfg.axis_min, cfg.axis_max)

    _apply_xticks(ax, x, cfg.xticks, cfg.xtick_rotation)
    if cfg.xaxis_label:
        ax.set_xlabel(cfg.xaxis_label)
    if cfg.yaxis_label:
        ax.set_ylabel(cfg.yaxis_label, labelpad=YLABEL_PAD)
    if cfg.title:
        ax.set_title(cfg.title, pad=8)

    legend = _add_legend(ax, cfg)
    _fit_legend(fig, legend, cfg, axes_width)
    return fig


def _render_broken(cfg: PlotConfig):
    n_xticks = len(cfg.xticks)
    x = _x_positions(n_xticks)
    width, axes_width = _figure_geometry(n_xticks)
    gap_lo, gap_hi = cfg.gap
    axis_min, axis_max = cfg.axis_min, cfg.axis_max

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
        figsize=(width, cfg.figsize[1]),
        gridspec_kw={
            "height_ratios": [float(weights[0]), float(weights[1])],
            "hspace": 0.06,
        },
    )
    _apply_layout(fig, cfg, width, axes_width)

    for ax in (ax_top, ax_bottom):
        _style_axis(ax, cfg.grid, cfg.grid_spacing, cfg.grid_linewidth)
        _draw_bars(ax, x, cfg.values, cfg.errors, cfg.colors, cfg.patterns)

    ax_top.set_ylim(gap_hi, axis_max)
    ax_bottom.set_ylim(axis_min, gap_lo)
    _draw_stat_tests(ax_top, cfg, x, gap_hi, axis_max)
    _draw_stat_tests(ax_bottom, cfg, x, axis_min, gap_lo)

    ax_top.spines["bottom"].set_visible(False)
    ax_bottom.spines["top"].set_visible(False)
    ax_top.tick_params(axis="x", which="both", bottom=False, labelbottom=False)
    ax_bottom.tick_params(axis="x", which="both", top=False, labeltop=False)

    ax_bottom.set_xlim(*_x_limits(n_xticks))
    _apply_xticks(ax_bottom, x, cfg.xticks, cfg.xtick_rotation)

    if cfg.xaxis_label:
        ax_bottom.set_xlabel(cfg.xaxis_label)
    if cfg.title:
        ax_top.set_title(cfg.title, pad=8)

    legend = _add_legend(ax_top, cfg)
    _fit_legend(fig, legend, cfg, axes_width)

    _add_broken_ylabel(fig, (ax_top, ax_bottom), cfg)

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

        save_kwargs = {"dpi": cfg.dpi, "facecolor": "white"}
        if cfg.tight_bbox:
            figure.canvas.draw()
            bbox = figure.get_tightbbox(figure.canvas.get_renderer())
            left_extra = YLABEL_LEFT_PAD if cfg.yaxis_label else 0.0
            bbox = Bbox.from_extents(
                bbox.x0 - SAVE_PAD - left_extra,
                bbox.y0 - SAVE_PAD,
                bbox.x1 + SAVE_PAD,
                bbox.y1 + SAVE_PAD,
            )
            save_kwargs["bbox_inches"] = bbox

        for fmt in cfg.output_formats:
            target = cfg.output_base.parent / f"{cfg.output_base.name}.{fmt}"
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
