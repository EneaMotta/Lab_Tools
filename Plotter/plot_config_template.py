"""
Input template for Plotter/barplot.py.

Copy this file (for example to ``my_experiment.py``), edit the variables below,
then run it either by:

  1. pasting the copied file's path (or folder) into CONFIG_PATH at the top of
     barplot.py and running:  python Plotter/barplot.py
  2. or passing the path directly:  python Plotter/barplot.py path\\to\\my_experiment.py

``values`` has one entry per xtick. Each xtick entry contains one element per
legend label. Each element is a list/tuple of replicate measurements; the bar
height is their mean, and the error bar is computed from ``error_type``.
A plain number is treated as a single replicate (and gets no error bar).
"""

# ---------------------------------------------------------------------------
#  Required variables
# ---------------------------------------------------------------------------

# One list per xtick; one tuple of replicates per legend entry.
values = [
    [(1.10, 1.22, 1.18), (0.90, 0.98, 0.94)],
    [(2.30, 2.40, 2.35), (1.80, 1.90, 1.85)],
    [(3.05, 3.15, 3.10), (2.65, 2.72, 2.68)],
]

# X tick labels, in the same order as the entries in ``values``.
Xticks = ["Condition A", "Condition B", "Condition C"]

Title = "Example bar plot"
xaxis_label = "Condition"
yaxis_label = "Value"

# One label per bar inside an xtick (i.e. per pattern).
legend_label = ["Series 1", "Series 2"]


# ---------------------------------------------------------------------------
#  Special controls
# ---------------------------------------------------------------------------

# Force the displayed y range, e.g. (0, 1). Use None for automatic limits.
range = None

# Hide the y interval from a to b with a broken axis, e.g. (0.8, 2.5).
# Use None to disable. gap[0] < gap[1] must lie inside the axis range.
gap = None

# Recolour individual xticks (0-based index -> HEX). Example: {1: "#C0504D"}
# Leave empty to use the automatic light-gray -> dark-gray ramp.
color_overrides = {}

# Pairwise statistical tests, drawn as brackets above the bars. Each entry:
#   "xticks": (0, 1)   0-based xtick indices to compare (same series)
#   "series": 1        0-based bar/legend index to compare (default 0)
#   "level": 3.6       y-axis height at which the bracket is drawn
#   "test": "welch"    "welch" (default), "student", or "mannwhitney"
#   "label": None      optional text override, e.g. "**" or "p = 0.03"
# Without a label the stars are chosen automatically:
# *** p < 0.001, ** p < 0.01, * p < 0.05, ns otherwise.
#
# To compare two bars inside the same xtick, use "xtick" with a series pair:
#   {"xtick": 0, "series": (0, 1), "level": 1.2, "test": "welch"}
stat_tests = [
    {"xticks": (0, 1), "series": 1, "level": 3.6, "test": "welch"},
]


# ---------------------------------------------------------------------------
#  Error bars
# ---------------------------------------------------------------------------

# How to compute error bars from the replicates:
#   "sd"   = standard deviation (default)
#   "sem"  = standard error of the mean (SD / sqrt(n))
#   "none" = no error bars
error_type = "sd"

# Optional explicit error values, overriding the automatic calculation.
# One tuple per xtick, one value per legend label. Set to None to use the
# automatic error bars from the replicates above.
error = None


# ---------------------------------------------------------------------------
#  Optional variables
# ---------------------------------------------------------------------------

# Output location (relative paths are resolved next to this config file),
# without an extension or with .png/.pdf/.svg. The formats below are written.
output_path = "barplot"
output_formats = ("png", "pdf", "svg")
dpi = 300

# Horizontal-only grid lines behind the bars.
grid = True

# Spacing between y-axis ticks/grid lines, e.g. 0.5. None lets matplotlib
# choose a spacing automatically.
grid_spacing = None

# Width of the horizontal grid lines, in points.
grid_linewidth = 0.5

# Open an interactive preview window after saving.
show = True

# Figure height in inches. The width is computed automatically from the number
# of xticks so the empty gap between groups stays constant.
figsize = (3.5, 2.8)

# Crop surrounding whitespace when saving. Set to False to keep the exact
# computed dimensions (useful when a journal requires an exact column width).
tight_bbox = True

# Rotate xtick labels if they are long (degrees).
xtick_rotation = 0

# The legend is always placed outside the plot on the right. This controls its
# vertical alignment: "upper ...", "lower ...", or centre for "best"/"center".
legend_loc = "best"
