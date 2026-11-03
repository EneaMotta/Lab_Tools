# Plotter — publication-ready grouped bar plots

A small matplotlib wrapper that produces consistent bar plots from a separate
Python input file.

## Requirements

`matplotlib` and `numpy`. `scipy` is only needed for `stat_tests`. All three are
already installed in this repository's `.venv`; on another machine use
`pip install matplotlib numpy scipy`.

## Usage

1. Copy `plot_config_template.py` to a new file, e.g. `my_experiment.py`.
2. Edit the variables in that copy.
3. Paste the copy's file path (or its folder) into `CONFIG_PATH` at the top of
   `barplot.py`:

```python
CONFIG_PATH = r"C:\path\to\my_experiment.py"
```

4. Run:

```powershell
.venv\Scripts\python.exe Plotter\barplot.py
```

You can also pass the path on the command line, which overrides `CONFIG_PATH`:

```powershell
.venv\Scripts\python.exe Plotter\barplot.py "C:\path\to\my_experiment.py"
```

If the path is a folder, `barplot.py` uses `plot_config.py`, then `config.py`,
then the only `.py` file in that folder. With no path and an empty
`CONFIG_PATH`, it looks for `plot_config.py` next to itself and falls back to
`plot_config_template.py`. Add `--no-show` to skip the preview window.

## Input variables

| Variable | Meaning |
| --- | --- |
| `values` | One entry per xtick. Each entry has one element per legend label; each element is a list/tuple of replicate measurements. The bar height is their mean. A plain number counts as one replicate. |
| `Xticks` | X tick labels, in the same order as the entries in `values`. |
| `Title` | Plot title. |
| `xaxis_label`, `yaxis_label` | Axis labels. |
| `legend_label` | One label per bar inside an xtick (also one per hatch pattern). |
| `range` | `(min, max)` to force the displayed y range, or `None` for auto. |
| `gap` | `(a, b)` to cut the y axis between `a` and `b` (broken axis), or `None`. |
| `color_overrides` | `{xtick_index: "#HEX"}`, 0-based, to replace individual fills. |
| `stat_tests` | List of pairwise statistical brackets; see below. |
| `error_type` | Compute error bars from replicates: `"sd"` (default), `"sem"`, or `"none"`. |
| `error` | Optional explicit error values with one value per bar, or `None` to use the automatic replicate-based errors. |
| `output_path` | Output basename; relative paths resolve next to the config file. |
| `output_formats` | Any of `"png"`, `"pdf"`, `"svg"`. |
| `dpi` | Raster resolution (PNG). Default `300`. |
| `grid` | Show horizontal grid lines. |
| `grid_spacing` | Spacing between y-axis major ticks/grid lines, e.g. `0.5`; `None` lets matplotlib choose. |
| `grid_linewidth` | Width of the horizontal grid lines in points. Default `0.5`. |
| `show` | Open the interactive preview after saving. |
| `figsize` | Figure height in inches; the width is computed from the number of xticks so the inter-group gap stays constant. |
| `tight_bbox` | Crop surrounding whitespace (`True`) or keep the exact computed dimensions (`False`). |
| `xtick_rotation` | Rotate x tick labels (degrees) for long labels. |
| `legend_loc` | Vertical alignment of the legend outside the plot on the right: `"upper ..."`, `"lower ..."`, or centre for `"best"`/`"center"`. |

## Statistical annotations

`stat_tests` is a list of dicts. Each dict draws a bracket at the requested
height and compares either the same series across two xticks, or two series
inside one xtick:

```python
stat_tests = [
    # Same series (legend entry) in two different xticks.
    {"xticks": (0, 1), "series": 1, "level": 3.6, "test": "welch"},
    {"xticks": (1, 2), "series": 0, "level": 4.2, "test": "mannwhitney",
     "label": "p = 0.03"},
    # Two different series inside the same xtick.
    {"xtick": 0, "series": (0, 1), "level": 1.2, "test": "welch"},
]
```

| Key | Meaning |
| --- | --- |
| `xticks` | Pair of 0-based xtick indices to compare, e.g. `(0, 1)`; uses one series. |
| `xtick` | Single 0-based xtick index; use together with a `series` pair. |
| `series` | With `xticks`: one 0-based bar/legend index (default `0`). With `xtick`: a pair such as `(0, 1)` naming the two bars to compare. |
| `level` | y-axis value where the bracket is drawn. |
| `test` | `"welch"` (default), `"student"`, or `"mannwhitney"`. |
| `label` | Optional text override. `None` uses significance stars. |

Do not combine `xtick` and `xticks` in the same dict. The p-value is computed
from the replicate measurements of the two selected bars. Without a `label`,
the bracket shows stars: `***` for p < 0.001, `**` for p < 0.01, `*` for
p < 0.05, and `ns` otherwise. Set `label=""` to draw only the bracket. The
`welch` and `student` tests need at least two replicates per bar.

`level` must lie inside the displayed y range and outside any `gap`. When
`range` is `None`, the axis is extended automatically to leave room above the
highest bracket. With a broken axis, each bracket is drawn in the panel that
contains its level.

## Visual rules

- Bars in the same xtick share a fill colour. Colours form a light-gray to
  dark-gray ramp with one step per xtick (first xtick lightest).
- Individual xticks can be overridden with `color_overrides`.
- Bars in the same xtick are distinguished by hatch pattern, not colour:
  solid, diagonal stripes, dots, crosses, opposite stripes, dashes, plus signs,
  circles (then the cycle repeats).
- All bars have a black contour, and hatch lines are black. Axis spines, tick
  marks, bar contours, error bars, and brackets use a slightly heavier 1 pt
  line.
- Text uses a semibold weight so the small publication fonts read a little
  heavier.
- Bar heights are the means of their replicate values. Error bars are computed
  from the replicates according to `error_type`, unless explicit `error`
  values are supplied.
- The legend shows a neutral light swatch for each pattern, since patterns
  identify the series, and is placed outside the plot on the right.
- Bar groups are narrower than before, with a fixed empty gap between xticks.
  The figure width grows with the number of xticks instead of compressing the
  bars; only the `figsize` height is used.
- The y-axis label sits close to the y tick labels, with a small fixed gap, and
  the tight-cropped output keeps a little extra whitespace to its left.
- Top and right spines are removed; ticks point outward; grid lines are light
  and horizontal only. Set `grid_spacing` to force a fixed y-tick interval.

## Notes on `gap`

With `gap = (a, b)`, the plot is split into two stacked panels sharing the same
x axis: the lower panel shows up to `a`, the upper panel starts at `b`, and
diagonal break marks indicate the cut. Bars crossing the gap are drawn in both
panels so they remain visually continuous.

A bar whose value falls *inside* the gap cannot be displayed and triggers a
warning. Choose the gap below or above the bulk of the data.
