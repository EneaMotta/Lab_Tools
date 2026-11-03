# Plotter — publication-ready grouped bar plots

A small matplotlib wrapper that produces consistent bar plots from a separate
Python input file.

## Requirements

`matplotlib` and `numpy`. Both are already installed in this repository's
`.venv`; on another machine use `pip install matplotlib numpy`.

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
| `error_type` | Compute error bars from replicates: `"sd"` (default), `"sem"`, or `"none"`. |
| `error` | Optional explicit error values with one value per bar, or `None` to use the automatic replicate-based errors. |
| `output_path` | Output basename; relative paths resolve next to the config file. |
| `output_formats` | Any of `"png"`, `"pdf"`, `"svg"`. |
| `dpi` | Raster resolution (PNG). Default `300`. |
| `grid` | Show horizontal grid lines. |
| `show` | Open the interactive preview after saving. |
| `figsize` | Figure size in inches. |
| `tight_bbox` | Crop surrounding whitespace (`True`) or keep exact `figsize` (`False`). |
| `xtick_rotation` | Rotate x tick labels (degrees) for long labels. |
| `legend_loc` | Matplotlib legend location, e.g. `"best"`, `"upper right"`. |

## Visual rules

- Bars in the same xtick share a fill colour. Colours form a light-gray to
  dark-gray ramp with one step per xtick (first xtick lightest).
- Individual xticks can be overridden with `color_overrides`.
- Bars in the same xtick are distinguished by hatch pattern, not colour:
  solid, diagonal stripes, dots, crosses, opposite stripes, dashes, plus signs,
  circles (then the cycle repeats).
- All bars have a thin black contour; hatch lines are thin and black.
- Bar heights are the means of their replicate values. Error bars are computed
  from the replicates according to `error_type`, unless explicit `error`
  values are supplied.
- The legend shows a neutral light swatch for each pattern, since patterns
  identify the series.
- Top and right spines are removed; ticks point outward; grid lines are light
  and horizontal only.

## Notes on `gap`

With `gap = (a, b)`, the plot is split into two stacked panels sharing the same
x axis: the lower panel shows up to `a`, the upper panel starts at `b`, and
diagonal break marks indicate the cut. Bars crossing the gap are drawn in both
panels so they remain visually continuous.

A bar whose value falls *inside* the gap cannot be displayed and triggers a
warning. Choose the gap below or above the bulk of the data.
