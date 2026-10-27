"""
qpcr_analyzer.py — qPCR Downstream Analysis  (Processing module)

Loads a qpcr_planner_384 project.json and one LightCycler export
(raw .txt or .csv) per plate, then performs:
  • Cp assignment from export position to planner well
  • Replicate grouping and quality filtering
  • Housekeeping gene selection and normalisation
  • ΔCp / raw copy-number calculation
  • CSV export of full results
  • On-screen bar-chart visualisation

Run standalone:  python qPCR_scripts/qpcr_analyzer.py
Or launch from:  qPCR_Console.py
"""

import csv
import json
import math
import re
import statistics
import sys
import tkinter as tk
import tkinter.font as tkfont
import tkinter.ttk as ttk
from pathlib import Path
from tkinter import filedialog, messagebox

try:
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill, Font, Alignment
    HAS_OPENPYXL = True
except Exception:
    Workbook = None
    PatternFill = None
    Font = None
    Alignment = None
    HAS_OPENPYXL = False

# ── path bootstrap ─────────────────────────────────────────────────────────────
_HERE = Path(__file__).parent.resolve()
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from qpcr_styles import (
    Theme, apply_theme, Header, StatusBar, StyledButton,
    flash_message, ScrollableFrame,
)

try:
    from qpcr_planner_384_db import GENE_PALETTE
except Exception:
    GENE_PALETTE = [
        "#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f",
        "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac",
        "#00b4d8", "#90e0ef", "#d62828", "#f77f00", "#fcbf49",
        "#a8dadc", "#457b9d", "#e63946", "#2a9d8f", "#e9c46a",
    ]

SCRIPT_META = {
    "id":       "qpcr-analyzer",
    "category": "processing",
    "name":     "qPCR Downstream Analysis",
    "desc":     "Load a planner project and LightCycler exports (.txt/.csv) to "
                "normalise Cp values, filter replicates, and compute ΔΔCp / "
                "copy numbers.",
    "icon":     "📊",
    "file":     "qPCR_scripts/qpcr_analyzer.py",
}

# ── constants ─────────────────────────────────────────────────────────────────
ROWS = list("ABCDEFGHIJKLMNOP")
COLS = [f"{c:02d}" for c in range(1, 25)]

STD_WARN_THRESH     = 0.3    # flag replicates whose SD exceeds this
RESCUE_FRAC         = 0.75   # if post-outlier SD still > frac*original → helpless


# =============================================================================
#  DATA HELPERS
# =============================================================================

# Column-name aliases found in LightCycler / other qPCR instrument exports.
_POS_ALIASES     = ("pos", "position", "well", "well position", "well pos")
_CP_ALIASES      = ("cp", "cq", "ct", "cp mean", "crossing point")
_NAME_ALIASES    = ("name", "sample", "sample name", "sample id")
_INCLUDE_ALIASES = ("include", "included")

_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


def _read_text(path: Path) -> str:
    """Read an instrument export, tolerating BOMs and common encodings."""
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _split_row(line: str, delim: str) -> list:
    return next(csv.reader([line], delimiter=delim))


def _find_export_header(lines: list):
    """
    Locate the real header row (raw exports start with an 'Experiment:'
    preamble) and detect the delimiter.  Returns (index, delim, columns).
    """
    for i, line in enumerate(lines[:40]):
        for delim in ("\t", ";", ","):
            cols = [c.strip().strip('"').strip("\ufeff").lower()
                    for c in _split_row(line, delim)]
            if not cols:
                continue
            has_cp  = any(c in _CP_ALIASES for c in cols)
            has_pos = any(c in _POS_ALIASES for c in cols)
            has_name = any(c in _NAME_ALIASES for c in cols)
            if has_cp and (has_pos or has_name):
                return i, delim, cols
    return None, None, None


def _col_index(cols: list, aliases: tuple):
    for alias in aliases:
        if alias in cols:
            return cols.index(alias)
    return None


def _parse_cp(raw: str):
    """
    Convert an instrument Cp/Cq/CT cell to float, or None when the well is
    undetermined/excluded.  Handles blank cells, 'N/A', 'Undetermined',
    '<25.7', and decimal commas ('25,70').
    """
    if raw is None:
        return None
    s = str(raw).strip().strip('"').strip()
    if not s:
        return None
    if s.lower() in {"na", "n/a", "nan", "none", "undetermined",
                     "no ct", "no cp", "-", "--"}:
        return None

    s = s.replace(" ", "")
    if "," in s and "." not in s:
        s = s.replace(",", ".")
    else:
        s = s.replace(",", "")

    m = _NUM_RE.search(s)
    if not m:
        return None
    val = float(m.group())
    # Cp/Cq values outside a plausible PCR range are treated as undetermined.
    if not (0.0 < val < 100.0):
        return None
    return val


def _parse_pos(raw: str, seq: int = 0, n_cols: int = 24) -> str:
    """
    Convert an instrument position (A1, A01, 1-384, …) to planner form (A01).
    Falls back to row-major sequencing when no explicit position is available.
    """
    s = str(raw or "").strip().upper().replace(" ", "")
    if s:
        m = re.fullmatch(r"([A-P])(\d{1,2})", s)
        if m:
            col = int(m.group(2))
            if 1 <= col <= n_cols:
                return f"{m.group(1)}{col:02d}"
        if s.isdigit():
            idx = int(s) - 1
            if 0 <= idx < len(ROWS) * n_cols:
                return f"{ROWS[idx // n_cols]}{idx % n_cols + 1:02d}"
    # no usable position → derive from row order (A1, A2, … P24)
    if 0 <= seq < len(ROWS) * n_cols:
        return f"{ROWS[seq // n_cols]}{seq % n_cols + 1:02d}"
    return ""


def load_lightcycler_export(path: Path) -> dict:
    """
    Parse a raw LightCycler export (.txt or .csv).

    The true raw file begins with a preamble such as:
        Experiment: 261020_EM_XP06  Selected Filter: SYBR Green I / HRM Dye
        Include  Color  Pos  Name  Cp  Concentration  Standard  Status
        True     255    A1   Sample 1  25.70        0

    The header row is located automatically, the delimiter is detected
    (tab/semicolon/comma), and empty/undetermined Cp cells become None.
    Returns dict: normalised_well_pos -> Cp (float or None).
    """
    lines = _read_text(path).splitlines()
    hdr_i, delim, cols = _find_export_header(lines)
    if hdr_i is None:
        raise ValueError(
            "Could not find a qPCR export header (expected a row with "
            "'Pos' and 'Cp' columns).")

    cp_i      = _col_index(cols, _CP_ALIASES)
    pos_i     = _col_index(cols, _POS_ALIASES)
    inc_i     = _col_index(cols, _INCLUDE_ALIASES)
    if cp_i is None:
        raise ValueError("No Cp/Cq/CT column found in the export header.")

    rows = [r for r in csv.reader(lines[hdr_i + 1:], delimiter=delim)
            if r and any(cell.strip() for cell in r)]

    def cell(row, idx):
        return row[idx].strip() if idx is not None and idx < len(row) else ""

    # Infer plate width from the highest position actually present; fall back
    # to the number of data rows when no explicit positions are exported.
    max_col = max_num = 0
    for row in rows:
        s = cell(row, pos_i).upper().replace(" ", "")
        m = re.fullmatch(r"([A-P])(\d{1,2})", s)
        if m:
            max_col = max(max_col, int(m.group(2)))
        elif s.isdigit():
            max_num = max(max_num, int(s))
    if max_col:
        n_cols = 24 if max_col > 12 else 12
    elif max_num:
        n_cols = 24 if max_num > 96 else 12
    else:
        n_cols = 12 if 0 < len(rows) <= 96 else 24

    results = {}
    for seq, row in enumerate(rows):
        pos = _parse_pos(cell(row, pos_i), seq, n_cols)
        if not pos:
            continue
        included = cell(row, inc_i).lower() not in ("false", "0", "no", "n")
        cp = _parse_cp(cell(row, cp_i)) if included else None
        # if a position appears twice keep the first determined value
        if pos in results and results[pos] is None:
            results[pos] = cp
        elif pos not in results:
            results[pos] = cp
    return results


# Backwards-compatible alias for older callers.
load_lightcycler_csv = load_lightcycler_export


def load_project_json(path: Path) -> dict:
    """Load a project.json and return the raw dict."""
    return json.loads(path.read_text(encoding="utf-8"))


def _mean(vals):
    return sum(vals) / len(vals)

def _std(vals):
    if len(vals) < 2:
        return 0.0
    return statistics.stdev(vals)

def _furthest(vals, avg):
    return max(range(len(vals)), key=lambda i: abs(vals[i] - avg))


def process_replicates(cp_values: list) -> dict:
    """
    Given a list of Cp floats (NaN/None already removed), compute:
    {
      "avg1": float, "std1": float,
      "avg2": float | None, "std2": float | None,
      "used": [cp, ...],          # the Cps contributing to the final average
      "excluded": float | None,   # outlier excluded, or None
      "status": "ok" | "bad" | "rescued" | "helpless" | "single",
    }
    """
    n = len(cp_values)
    if n == 0:
        return {"avg1": None, "std1": None, "avg2": None, "std2": None,
                "used": [], "excluded": None, "status": "missing"}
    if n == 1:
        return {"avg1": cp_values[0], "std1": 0.0,
                "avg2": None, "std2": None,
                "used": cp_values[:], "excluded": None, "status": "single"}

    avg1 = _mean(cp_values)
    std1 = _std(cp_values)

    if n == 2:
        status = "bad" if std1 > STD_WARN_THRESH else "ok"
        return {"avg1": avg1, "std1": std1,
                "avg2": None, "std2": None,
                "used": cp_values[:], "excluded": None, "status": status}

    # n >= 3 → try outlier removal
    if std1 <= STD_WARN_THRESH:
        return {"avg1": avg1, "std1": std1,
                "avg2": None, "std2": None,
                "used": cp_values[:], "excluded": None, "status": "ok"}

    out_idx  = _furthest(cp_values, avg1)
    excluded = cp_values[out_idx]
    kept     = [v for i, v in enumerate(cp_values) if i != out_idx]
    avg2     = _mean(kept)
    std2     = _std(kept)

    if std2 <= STD_WARN_THRESH:
        status = "rescued"
    elif std2 < RESCUE_FRAC * std1:
        status = "bad"          # improved but still noisy
    else:
        status = "helpless"     # removal didn't help; revert to original

    if status == "helpless":
        return {"avg1": avg1, "std1": std1,
                "avg2": avg2, "std2": std2,
                "used": cp_values[:], "excluded": excluded, "status": status}
    else:
        return {"avg1": avg1, "std1": std1,
                "avg2": avg2, "std2": std2,
                "used": kept, "excluded": excluded, "status": status}


def build_replicate_table(plate: dict, cp_map: dict) -> list:
    """
    Cross-reference plate wells with LightCycler export Cp values.
    Returns list of dicts, one per (gene, condition) group:
    {
      plate_name, gene, condition,
      wells: [str], cps: [float|None],
      valid_cps: [float],
      avg1, std1, avg2, std2, used, excluded, status,
      final_avg,   # the cp to use downstream
    }
    """
    groups = {}   # (gene, condition) -> {wells, cps}
    for well_id, wdata in plate["wells"].items():
        if not wdata or wdata.get("blank"):
            continue
        gene = wdata.get("gene", "").strip()
        cond = wdata.get("condition", "").strip()
        if not gene:
            continue
        key = (gene, cond)
        if key not in groups:
            groups[key] = {"wells": [], "cps": []}
        groups[key]["wells"].append(well_id)
        cp = cp_map.get(well_id)
        groups[key]["cps"].append(cp)

    rows = []
    for (gene, cond), g in sorted(groups.items()):
        valid = [c for c in g["cps"] if c is not None and not math.isnan(c)]
        rep   = process_replicates(valid)
        final = rep["avg2"] if rep["avg2"] is not None and rep["status"] != "helpless" \
                else rep["avg1"]
        rows.append({
            "gene":      gene,
            "condition": cond,
            "wells":     g["wells"],
            "cps":       g["cps"],
            "valid_cps": valid,
            **rep,
            "final_avg": final,
        })
    return rows


def normalise(rep_rows: list, hk_genes: list) -> list:
    """
    For each condition, compute:
      hk_cp   = mean of all housekeeping gene final_avg for that condition
      delta_cp = gene.final_avg - hk_cp
      copy_raw = 2^(-gene.final_avg)
      copy_norm= 2^(-delta_cp)
    Appends hk_cp, delta_cp, copy_raw, copy_norm to each row (non-HK genes).
    """
    hk_set = set(hk_genes)

    # hk_cp per condition = mean of all HK final_avgs for that condition
    hk_by_cond = {}
    for r in rep_rows:
        if r["gene"] in hk_set and r["final_avg"] is not None:
            hk_by_cond.setdefault(r["condition"], []).append(r["final_avg"])

    hk_avg_by_cond = {}
    for cond, vals in hk_by_cond.items():
        hk_avg_by_cond[cond] = _mean(vals)

    out = []
    for r in rep_rows:
        row = dict(r)
        fa  = r["final_avg"]
        if fa is not None:
            row["copy_raw"] = 2 ** (-fa)
        else:
            row["copy_raw"] = None

        if r["gene"] in hk_set:
            row["hk_cp"]    = None
            row["delta_cp"] = None
            row["copy_norm"]= None
            row["is_hk"]    = True
        else:
            hk = hk_avg_by_cond.get(r["condition"])
            row["hk_cp"]    = hk
            row["is_hk"]    = False
            if fa is not None and hk is not None:
                dcp = fa - hk
                row["delta_cp"]  = dcp
                row["copy_norm"] = 2 ** (-dcp)
            else:
                row["delta_cp"]  = None
                row["copy_norm"] = None
        out.append(row)
    return out


def export_results_csv(all_results: list, out_path: Path):
    """Write the full analysis table to CSV."""
    fieldnames = [
        "plate", "gene", "condition", "is_hk",
        "wells", "all_cps",
        "n_valid", "excluded_cp",
        "avg1", "std1", "avg2", "std2",
        "status", "final_avg",
        "copy_raw",
        "hk_cp", "delta_cp", "copy_norm",
    ]
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for r in all_results:
            w.writerow({
                "plate":      r.get("plate_name", ""),
                "gene":       r["gene"],
                "condition":  r["condition"],
                "is_hk":      "YES" if r.get("is_hk") else "",
                "wells":      "|".join(r["wells"]),
                "all_cps":    "|".join(
                    str(round(c, 4)) if c is not None else "NA"
                    for c in r["cps"]),
                "n_valid":    len(r["valid_cps"]),
                "excluded_cp": (round(r["excluded"], 4)
                                if r["excluded"] is not None else ""),
                "avg1":       _fmt(r.get("avg1")),
                "std1":       _fmt(r.get("std1")),
                "avg2":       _fmt(r.get("avg2")),
                "std2":       _fmt(r.get("std2")),
                "status":     r.get("status", ""),
                "final_avg":  _fmt(r.get("final_avg")),
                "copy_raw":   _fmt(r.get("copy_raw"), 6),
                "hk_cp":      _fmt(r.get("hk_cp")),
                "delta_cp":   _fmt(r.get("delta_cp")),
                "copy_norm":  _fmt(r.get("copy_norm"), 6),
            })


def _fmt(v, ndigits=4):
    if v is None:
        return ""
    try:
        return str(round(float(v), ndigits))
    except (TypeError, ValueError):
        return str(v)


def _hex_to_argb(hex_color: str) -> str:
    if not hex_color:
        return "FFFFFFFF"
    h = hex_color.lstrip("#")
    if len(h) == 6:
        return "FF" + h.upper()
    if len(h) == 8:
        return h.upper()
    return "FFFFFFFF"


def _get_gene_color(project: dict, gene: str, color_map: dict) -> str:
    if not gene:
        return "#cccccc"
    if project:
        pcolors = project.get("gene_colors") or {}
        if gene in pcolors and pcolors[gene]:
            return pcolors[gene]
    if gene in color_map:
        return color_map[gene]
    idx = len(color_map) % len(GENE_PALETTE)
    c = GENE_PALETTE[idx]
    color_map[gene] = c
    return c


def _parse_well_pos(well: str):
    if not well:
        return None, None
    s = str(well).strip().upper()
    m = re.fullmatch(r"([A-P])(\d{1,2})", s)
    if not m:
        return None, None
    r = m.group(1)
    c = int(m.group(2))
    try:
        ri = ROWS.index(r)
    except ValueError:
        return None, None
    return ri, c - 1  # 0-based row, 0-based col


def _detect_triplet_orientation(wells_list):
    """Return 'horizontal', 'vertical', or None."""
    if not wells_list or len(wells_list) != 3:
        return None
    parsed = []
    for w in wells_list:
        ri, ci = _parse_well_pos(w)
        if ri is None or ci is None:
            return None
        parsed.append((ri, ci, w))
    # horizontal: same row, consecutive columns
    rows = {p[0] for p in parsed}
    if len(rows) == 1:
        cols = sorted([p[1] for p in parsed])
        if cols == [cols[0], cols[0] + 1, cols[0] + 2]:
            return "horizontal"
    # vertical: same column, consecutive rows
    cols_set = {p[1] for p in parsed}
    if len(cols_set) == 1:
        row_indices = sorted([p[0] for p in parsed])
        if row_indices == [row_indices[0], row_indices[0] + 1, row_indices[0] + 2]:
            return "vertical"
    return None


def _natural_sort_key(text):
    parts = re.split(r"(\d+(?:\.\d+)?)", str(text).casefold())
    key = []
    for part in parts:
        if not part:
            continue
        if re.fullmatch(r"\d+(?:\.\d+)?", part):
            key.append((0, float(part)))
        else:
            key.append((1, part))
    return tuple(key)


def _auto_chart_label(condition, cap):
    condition = str(condition)
    if len(condition) <= cap:
        return condition
    return condition[:max(1, cap - 1)] + "…"


# =============================================================================
#  STATUS BADGE COLOUR
# =============================================================================

STATUS_COLORS = {
    "ok":        "#59a14f",
    "single":    "#76b7b2",
    "bad":       "#f28e2b",
    "rescued":   "#4e79a7",
    "helpless":  "#e15759",
    "missing":   "#888888",
}


# =============================================================================
#  MAIN APPLICATION
# =============================================================================

class AnalyzerApp:

    def __init__(self, root):
        self.root = root
        apply_theme(root, title="qPCR Downstream Analysis",
                    width=1440, height=900)

        Header(root,
               subtitle="Processing Module — qPCR Downstream Analysis",
               badge="Processing", badge_color=Theme.ACCENT2,
               on_back=lambda: root.destroy()).pack(fill="x")

        self.status = StatusBar(
            root, left_text="QPCR_ANALYZER.PY  //  PROCESSING MODULE")
        self.status.pack(fill="x", side="bottom")

        # state
        self._project      = None    # raw project dict
        self._project_path = None
        self._plate_csv    = {}      # plate_id -> Path
        self._cp_maps      = {}      # plate_id -> {well: cp}
        self._rep_tables   = {}      # plate_id -> [rep_row]
        self._hk_vars      = {}      # plate_id -> {gene: BooleanVar}
        self._results      = []      # final normalised rows

        self._chart_order       = []
        self._chart_labels      = {}
        self._chart_label_cap   = 10
        self._chart_label_vars  = {}
        self._chart_key_rows    = {}
        self._selected_cond     = None
        self._chart_item_cond   = {}
        self._chart_view_frac   = 0.0
        self._chart_label_after = None

        self._build_toolbar(root)

        paned = tk.PanedWindow(root, orient="horizontal",
                                bg=Theme.BG, sashwidth=6,
                                sashrelief="flat")
        paned.pack(fill="both", expand=True, padx=8, pady=(0, 4))

        self._left  = self._make_left_panel(paned)
        self._right = self._make_right_panel(paned)
        paned.add(self._left,  minsize=340)
        paned.add(self._right, minsize=700)
        paned.paneconfigure(self._left,  width=380)

    # ── toolbar ───────────────────────────────────────────────────────────────

    def _build_toolbar(self, parent):
        bar = tk.Frame(parent, bg=Theme.PANEL_ALT)
        bar.pack(fill="x")
        tk.Frame(bar, bg=Theme.BORDER, height=1).pack(fill="x", side="bottom")

        def btn(text, cmd, accent=Theme.ACCENT):
            tk.Button(bar, text=text, command=cmd,
                       font=Theme.mono(8, "bold"),
                       fg=accent, bg=Theme.PANEL_ALT,
                       activeforeground=Theme.BG, activebackground=accent,
                       relief="flat", bd=1,
                       highlightbackground=accent, highlightthickness=1,
                       cursor="hand2", padx=10, pady=4
                       ).pack(side="left", padx=4, pady=6)

        def sep():
            tk.Frame(bar, bg=Theme.BORDER, width=1,
                      height=24).pack(side="left", padx=6, pady=6)

        btn("LOAD PROJECT",   self._on_load_project)
        sep()
        btn("ANALYSE",        self._on_analyse,   Theme.ACCENT2)
        btn("EXPORT CSV",     self._on_export,    Theme.ACCENT2)
        btn("EXPORT PLATE MAP", self._on_export_plate_map, Theme.ACCENT2)
        sep()
        btn("CLEAR",          self._on_clear,     Theme.WARN)

    # ── left panel (load + HK selection) ─────────────────────────────────────

    def _make_left_panel(self, parent):
        outer = tk.Frame(parent, bg=Theme.PANEL,
                          highlightbackground=Theme.BORDER,
                          highlightthickness=1)
        vsb = ttk.Scrollbar(outer, orient="vertical")
        vsb.pack(side="right", fill="y")
        cv = tk.Canvas(outer, bg=Theme.PANEL, bd=0,
                        highlightthickness=0,
                        yscrollcommand=vsb.set)
        cv.pack(side="left", fill="both", expand=True)
        vsb.config(command=cv.yview)

        inner = tk.Frame(cv, bg=Theme.PANEL)
        win   = cv.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>",
                   lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>",
                lambda e: cv.itemconfig(win, width=e.width))

        # scroll only when pointer is inside this canvas
        def _wheel(ev):
            delta = -1 * (ev.delta // 120) if ev.delta else (
                1 if ev.num == 5 else -1)
            cv.yview_scroll(delta, "units")

        cv.bind("<Enter>",      lambda e: (cv.bind_all("<MouseWheel>", _wheel),
                                            cv.bind_all("<Button-4>",  _wheel),
                                            cv.bind_all("<Button-5>",  _wheel)))
        cv.bind("<Leave>",      lambda e: (cv.unbind_all("<MouseWheel>"),
                                            cv.unbind_all("<Button-4>"),
                                            cv.unbind_all("<Button-5>")))

        self._left_inner = inner
        self._rebuild_left()
        return outer

    def _rebuild_left(self):
        for w in self._left_inner.winfo_children():
            w.destroy()
        sb = self._left_inner

        def shdr(text, color=Theme.ACCENT):
            f = tk.Frame(sb, bg=Theme.PANEL_ALT)
            f.pack(fill="x", pady=(6, 2))
            tk.Label(f, text=text, font=Theme.mono(7, "bold"),
                      fg=color, bg=Theme.PANEL_ALT,
                      pady=3, padx=8, anchor="w").pack(fill="x")

        # ── project ───────────────────────────────────────────────────────────
        shdr("PROJECT")
        pf = tk.Frame(sb, bg=Theme.PANEL)
        pf.pack(fill="x", padx=8, pady=(2, 6))
        if self._project:
            name = self._project.get("name", "Untitled")
            n    = len(self._project.get("plates", []))
            tk.Label(pf, text=f"{name}  ({n} plate{'s' if n != 1 else ''})",
                      font=Theme.mono(8, "bold"), fg=Theme.ACCENT,
                      bg=Theme.PANEL, anchor="w").pack(fill="x")
            tk.Label(pf,
                      text=str(self._project_path),
                      font=Theme.mono(6), fg=Theme.TEXT_DIM,
                      bg=Theme.PANEL, anchor="w",
                      wraplength=320).pack(fill="x")
        else:
            tk.Label(pf, text="No project loaded",
                      font=Theme.mono(8), fg=Theme.TEXT_DIM,
                      bg=Theme.PANEL, anchor="w").pack(fill="x")
            return

        # ── per-plate export upload ────────────────────────────────────────────
        shdr("LIGHTCYCLER EXPORT  (.txt / .csv, one per plate)")
        for plate in self._project.get("plates", []):
            pid  = plate["id"]
            pname= plate["name"]
            pf2  = tk.Frame(sb, bg=Theme.PANEL)
            pf2.pack(fill="x", padx=8, pady=3)
            tk.Label(pf2, text=pname,
                      font=Theme.mono(8, "bold"), fg=Theme.TEXT,
                      bg=Theme.PANEL, anchor="w").pack(fill="x")
            row = tk.Frame(pf2, bg=Theme.PANEL)
            row.pack(fill="x")
            csv_path = self._plate_csv.get(pid)
            lbl_text = (csv_path.name if csv_path else "— not loaded —")
            lbl_color= (Theme.ACCENT2 if csv_path else Theme.TEXT_DIM)
            lbl = tk.Label(row, text=lbl_text,
                            font=Theme.mono(7), fg=lbl_color,
                            bg=Theme.PANEL, anchor="w")
            lbl.pack(side="left", fill="x", expand=True)
            tk.Button(row, text="Browse",
                       font=Theme.mono(7, "bold"),
                       fg=Theme.ACCENT, bg=Theme.PANEL,
                       activeforeground=Theme.BG, activebackground=Theme.ACCENT,
                       relief="flat", bd=1,
                       highlightbackground=Theme.ACCENT, highlightthickness=1,
                       cursor="hand2", padx=5, pady=2,
                       command=lambda p=pid, l=lbl: self._browse_export(p, l)
                       ).pack(side="right")

        # ── housekeeping gene selection ───────────────────────────────────────
        if any(self._rep_tables.values()):
            shdr("HOUSEKEEPING GENES", Theme.ACCENT2)
            for plate in self._project.get("plates", []):
                pid   = plate["id"]
                rows  = self._rep_tables.get(pid, [])
                genes = sorted({r["gene"] for r in rows})
                if not genes:
                    continue
                tk.Label(sb, text=plate["name"],
                          font=Theme.mono(7, "bold"), fg=Theme.TEXT,
                          bg=Theme.PANEL, padx=8, anchor="w").pack(
                              fill="x", pady=(4, 1))
                if pid not in self._hk_vars:
                    self._hk_vars[pid] = {}
                for gene in genes:
                    if gene not in self._hk_vars[pid]:
                        self._hk_vars[pid][gene] = tk.BooleanVar(value=False)
                    row = tk.Frame(sb, bg=Theme.PANEL)
                    row.pack(fill="x", padx=16, pady=1)
                    tk.Checkbutton(
                        row, text=gene,
                        variable=self._hk_vars[pid][gene],
                        font=Theme.mono(8),
                        fg=Theme.TEXT, bg=Theme.PANEL,
                        activeforeground=Theme.ACCENT,
                        activebackground=Theme.PANEL,
                        selectcolor=Theme.PANEL_ALT,
                        relief="flat", cursor="hand2"
                    ).pack(side="left")

    # ── right panel (tabs: replicate table / results / chart) ─────────────────

    def _make_right_panel(self, parent):
        outer = tk.Frame(parent, bg=Theme.BG)

        style = ttk.Style()
        style.configure("A.TNotebook", background=Theme.BG, borderwidth=0)
        style.configure("A.TNotebook.Tab",
                         background=Theme.PANEL_ALT, foreground=Theme.TEXT_DIM,
                         font=Theme.mono(8, "bold"), padding=(12, 6))
        style.map("A.TNotebook.Tab",
                   background=[("selected", Theme.PANEL)],
                   foreground=[("selected", Theme.ACCENT)])

        nb = ttk.Notebook(outer, style="A.TNotebook")
        nb.pack(fill="both", expand=True)
        self._nb = nb

        # tab 1: replicate summary
        t1 = tk.Frame(nb, bg=Theme.PANEL)
        nb.add(t1, text="  REPLICATES  ")
        self._rep_tab = t1
        self._rep_tree = self._make_tree(t1, [
            ("Plate",      14),
            ("Gene",       14),
            ("Condition",  16),
            ("Wells",      16),
            ("Cps",        28),
            ("N",           3),
            ("Avg1",        7),
            ("Std1",        6),
            ("Excl",        6),
            ("Avg2",        7),
            ("Std2",        6),
            ("Status",      8),
            ("Final Avg",   8),
        ])

        # tab 2: normalised results
        t2 = tk.Frame(nb, bg=Theme.PANEL)
        nb.add(t2, text="  RESULTS  ")
        self._res_tab = t2
        self._res_tree = self._make_tree(t2, [
            ("Plate",      12),
            ("Gene",       12),
            ("Condition",  14),
            ("HK?",         4),
            ("Final Avg",   8),
            ("Copy Raw",    9),
            ("HK Cp",       8),
            ("ΔCp",         7),
            ("Copy Norm",  10),
            ("Status",      8),
        ])

        # tab 3: chart  (canvas + horizontal slider for panning)
        t3 = tk.Frame(nb, bg=Theme.PANEL)
        nb.add(t3, text="  CHART  ")
        self._chart_tab = t3

        chart_body = tk.Frame(t3, bg=Theme.PANEL)
        chart_body.pack(fill="both", expand=True)
        chart_body.grid_rowconfigure(0, weight=1)
        chart_body.grid_columnconfigure(0, weight=1)

        # placeholder shown before first analyse
        self._chart_placeholder = tk.Label(
            t3, text="Run ANALYSE to generate the chart",
            font=Theme.mono(9), fg=Theme.TEXT_DIM, bg=Theme.PANEL)
        self._chart_placeholder.place(relx=0.5, rely=0.5, anchor="center")

        # canvas inside a frame so we can set a large scrollregion
        cv_frame = tk.Frame(chart_body, bg=Theme.PANEL)
        cv_frame.grid(row=0, column=0, sticky="nsew", padx=4, pady=(4, 0))

        self._chart_canvas = tk.Canvas(cv_frame, bg=Theme.PANEL,
                                        highlightthickness=0)
        self._chart_canvas.pack(fill="both", expand=True)
        self._chart_canvas.bind("<Button-1>", self._on_chart_click)

        # horizontal slider (Scale) for panning — hidden until chart drawn
        self._chart_slider_var = tk.DoubleVar(value=0.0)
        self._chart_slider = ttk.Scale(
            chart_body, orient="horizontal",
            from_=0.0, to=1.0,
            variable=self._chart_slider_var,
            command=self._on_chart_slide)
        self._chart_slider.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 4))
        self._chart_slider.grid_remove()

        # tab 4: condition key / order
        t4 = tk.Frame(nb, bg=Theme.PANEL)
        nb.add(t4, text="  CONDITION ORDER  ")
        self._order_tab = t4
        self._build_chart_key_panel(t4)

        self.root.bind("<Prior>", self._on_chart_page_up)
        self.root.bind("<Next>", self._on_chart_page_down)

        return outer

    def _build_chart_key_panel(self, parent):
        head = tk.Frame(parent, bg=Theme.PANEL_ALT)
        head.pack(fill="x", side="top")

        tk.Label(
            head, text="CONDITION KEY / ORDER", font=Theme.mono(8, "bold"),
            fg=Theme.ACCENT, bg=Theme.PANEL_ALT, padx=8, pady=5
        ).pack(side="left")

        tk.Label(
            head, text="LABEL CAP", font=Theme.mono(7),
            fg=Theme.TEXT_DIM, bg=Theme.PANEL_ALT
        ).pack(side="left", padx=(12, 4))

        self._chart_cap_var = tk.IntVar(value=self._chart_label_cap)
        self._chart_cap_spin = tk.Spinbox(
            head, from_=4, to=16, width=4, justify="center",
            textvariable=self._chart_cap_var, command=self._on_chart_label_cap,
            font=Theme.mono(8), bg=Theme.PANEL, fg=Theme.TEXT,
            buttonbackground=Theme.PANEL_ALT, insertbackground=Theme.ACCENT,
            relief="flat", highlightthickness=1,
            highlightbackground=Theme.BORDER)
        self._chart_cap_spin.pack(side="left")
        self._chart_cap_spin.bind("<Return>", lambda e: self._on_chart_label_cap())
        self._chart_cap_spin.bind("<FocusOut>", lambda e: self._on_chart_label_cap())

        self._chart_move_up_btn = self._make_key_btn(
            head, "MOVE UP", lambda: self._move_selected_condition(-1))
        self._chart_move_down_btn = self._make_key_btn(
            head, "MOVE DOWN", lambda: self._move_selected_condition(1))
        self._chart_reset_btn = self._make_key_btn(
            head, "RESET ORDER", self._reset_chart_order_clicked,
            accent=Theme.WARN)

        tk.Label(
            head, text="Select a row or chart bar; use PgUp/PgDn.",
            font=Theme.mono(6), fg=Theme.TEXT_DIM,
            bg=Theme.PANEL_ALT
        ).pack(side="right", padx=8)

        col_head = tk.Frame(parent, bg=Theme.PANEL_ALT)
        col_head.pack(fill="x", padx=(4, 18))
        tk.Label(
            col_head, text="#", width=5, anchor="w", font=Theme.mono(6, "bold"),
            fg=Theme.TEXT_DIM, bg=Theme.PANEL_ALT
        ).pack(side="left", padx=(4, 6))
        tk.Label(
            col_head, text="BARS", width=6, anchor="e",
            font=Theme.mono(6, "bold"), fg=Theme.TEXT_DIM, bg=Theme.PANEL_ALT
        ).pack(side="right", padx=(0, 6))
        tk.Label(
            col_head, text="CHART LABEL", width=14, anchor="w",
            font=Theme.mono(6, "bold"), fg=Theme.TEXT_DIM, bg=Theme.PANEL_ALT
        ).pack(side="right", padx=6)
        tk.Label(
            col_head, text="FULL CONDITION", anchor="w",
            font=Theme.mono(6, "bold"), fg=Theme.TEXT_DIM, bg=Theme.PANEL_ALT
        ).pack(side="left", fill="x", expand=True)

        body = tk.Frame(parent, bg=Theme.PANEL)
        body.pack(fill="both", expand=True)
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)

        key_canvas = tk.Canvas(body, bg=Theme.PANEL, bd=0,
                                highlightthickness=0)
        vsb = ttk.Scrollbar(body, orient="vertical", command=key_canvas.yview)
        key_canvas.configure(yscrollcommand=vsb.set)
        key_canvas.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")

        inner = tk.Frame(key_canvas, bg=Theme.PANEL)
        win = key_canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>",
                   lambda e: key_canvas.configure(
                       scrollregion=key_canvas.bbox("all")))
        key_canvas.bind("<Configure>",
                        lambda e: key_canvas.itemconfig(win, width=e.width))

        key_canvas.bind("<MouseWheel>", self._on_chart_key_wheel)
        key_canvas.bind("<Button-4>", self._on_chart_key_wheel)
        key_canvas.bind("<Button-5>", self._on_chart_key_wheel)

        self._chart_key_canvas = key_canvas
        self._chart_key_inner = inner

    def _on_chart_key_wheel(self, event):
        delta = -1 * (event.delta // 120) if event.delta else (
            1 if event.num == 5 else -1)
        self._chart_key_canvas.yview_scroll(delta, "units")

    def _chart_shortcut_active(self):
        """True while the chart or condition-order tab is showing."""
        try:
            current = self._nb.index(self._nb.select())
            return current in (self._nb.index(self._order_tab),
                               self._nb.index(self._chart_tab))
        except tk.TclError:
            return False

    def _on_chart_page_up(self, _event=None):
        if not self._chart_shortcut_active():
            return None
        if self.root.focus_get() is self._chart_cap_spin:
            return None
        if self._selected_cond not in self._chart_order:
            return None
        self._move_selected_condition(-1)
        return "break"

    def _on_chart_page_down(self, _event=None):
        if not self._chart_shortcut_active():
            return None
        if self.root.focus_get() is self._chart_cap_spin:
            return None
        if self._selected_cond not in self._chart_order:
            return None
        self._move_selected_condition(1)
        return "break"

    def _make_key_btn(self, parent, text, command, accent=Theme.ACCENT):
        btn = tk.Button(
            parent, text=text, command=command,
            font=Theme.mono(7, "bold"),
            fg=accent, bg=Theme.PANEL_ALT,
            activeforeground=Theme.BG, activebackground=accent,
            disabledforeground=Theme.TEXT_DIM,
            relief="flat", bd=1, highlightbackground=accent,
            highlightthickness=1, padx=7, pady=2,
            cursor="hand2", state=tk.DISABLED)
        btn.pack(side="left", padx=(8, 0))
        return btn

    def _make_tree(self, parent, cols):
        style = ttk.Style()
        tag   = "Anal.Treeview"
        style.configure(tag,
            background=Theme.PANEL, fieldbackground=Theme.PANEL,
            foreground=Theme.TEXT, rowheight=22, font=Theme.mono(8))
        style.configure(f"{tag}.Heading",
            background=Theme.PANEL_ALT, foreground=Theme.TEXT_DIM,
            font=Theme.mono(7, "bold"), relief="flat")
        style.map(tag,
            background=[("selected", "#2a4a7a")],
            foreground=[("selected", Theme.ACCENT2)])

        frame = tk.Frame(parent, bg=Theme.PANEL)
        frame.pack(fill="both", expand=True, padx=2, pady=2)

        col_ids = [c[0] for c in cols]
        vsb = ttk.Scrollbar(frame, orient="vertical")
        hsb = ttk.Scrollbar(frame, orient="horizontal")
        vsb.pack(side="right",  fill="y")
        hsb.pack(side="bottom", fill="x")

        tree = ttk.Treeview(frame, columns=col_ids, show="headings",
                             style=tag, height=28,
                             yscrollcommand=vsb.set,
                             xscrollcommand=hsb.set)
        for cid, w in cols:
            tree.heading(cid, text=cid)
            tree.column(cid, width=w * 9, minwidth=30, anchor="w")
        tree.pack(side="left", fill="both", expand=True)
        vsb.config(command=tree.yview)
        hsb.config(command=tree.xview)

        tree.tag_configure("ok",       foreground="#59a14f")
        tree.tag_configure("single",   foreground="#76b7b2")
        tree.tag_configure("bad",      foreground="#f28e2b")
        tree.tag_configure("rescued",  foreground="#4e79a7")
        tree.tag_configure("helpless", foreground="#e15759")
        tree.tag_configure("missing",  foreground="#888888")
        tree.tag_configure("hk",       foreground=Theme.ACCENT2)
        return tree

    # ── actions ───────────────────────────────────────────────────────────────

    def _on_load_project(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="Open project.json",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            self._project = load_project_json(Path(path))
            self._project_path = Path(path)
        except Exception as e:
            messagebox.showerror("Load Error", str(e), parent=self.root)
            return
        self._plate_csv.clear()
        self._cp_maps.clear()
        self._rep_tables.clear()
        self._hk_vars.clear()
        self._results.clear()
        self._clear_chart_display()
        self._rebuild_left()
        n = len(self._project.get("plates", []))
        self.status.set_right(
            f"Loaded: {self._project.get('name','?')}  ({n} plates)",
            Theme.ACCENT)

    def _browse_export(self, plate_id, label_widget):
        path = filedialog.askopenfilename(
            parent=self.root, title="Select LightCycler export",
            filetypes=[("LightCycler export", "*.txt *.csv"),
                        ("Text files", "*.txt"),
                        ("CSV files", "*.csv"),
                        ("All files", "*.*")])
        if not path:
            return
        try:
            cp_map = load_lightcycler_export(Path(path))
        except Exception as e:
            messagebox.showerror("Export Error", str(e), parent=self.root)
            return
        self._plate_csv[plate_id] = Path(path)
        self._cp_maps[plate_id]   = cp_map
        label_widget.config(text=Path(path).name, fg=Theme.ACCENT2)
        n_det = sum(1 for c in cp_map.values() if c is not None)
        self.status.set_right(
            f"Loaded export: {Path(path).name}  "
            f"({n_det}/{len(cp_map)} wells with Cp)", Theme.ACCENT2)

    def _on_analyse(self):
        if not self._project:
            messagebox.showinfo("No project", "Load a project first.",
                                parent=self.root)
            return

        # build replicate tables for every plate that has a CSV
        self._rep_tables.clear()
        for plate in self._project.get("plates", []):
            pid = plate["id"]
            cp_map = self._cp_maps.get(pid, {})
            self._rep_tables[pid] = build_replicate_table(plate, cp_map)

        self._rebuild_left()       # show HK checkboxes

        # collect HK selections (may be empty on first run — still show replicates)
        all_results = []
        for plate in self._project.get("plates", []):
            pid  = plate["id"]
            rows = self._rep_tables.get(pid, [])
            if not rows:
                continue

            hk_genes = [g for g, var in self._hk_vars.get(pid, {}).items()
                        if var.get()]

            normed = normalise(rows, hk_genes)
            for r in normed:
                r["plate_name"] = plate["name"]
            all_results.extend(normed)

        self._results = all_results
        self._selected_cond = None
        self._reset_chart_order(reset_labels=True)
        self._populate_rep_tree()
        self._populate_res_tree()
        self._refresh_chart_key()
        self._draw_chart(reset_view=True)
        self._nb.select(1 if any(r.get("copy_norm") for r in all_results) else 0)
        self.status.set_right(
            f"Analysis complete — {len(all_results)} gene×condition groups",
            Theme.ACCENT2)

    def _on_export(self):
        if not self._results:
            messagebox.showinfo("Nothing to export",
                                "Run Analyse first.", parent=self.root)
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Save results CSV",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        try:
            export_results_csv(self._results, Path(path))
        except Exception as e:
            messagebox.showerror("Export Error", str(e), parent=self.root)
            return
        flash_message(self.root, f"Exported: {Path(path).name}",
                      color=Theme.ACCENT2)

    def _on_export_plate_map(self):
        if not self._results:
            messagebox.showinfo("Nothing to export",
                                "Run Analyse first.", parent=self.root)
            return

        # Determine orientation from first triplet
        orientation = None
        for r in self._results:
            wells = r.get("wells") or []
            if len(wells) == 3:
                orientation = _detect_triplet_orientation(wells)
                if orientation:
                    break
        if not orientation:
            messagebox.showerror("Export Error",
                                 "Could not detect triplicate orientation (need 3 adjacent wells per sample, horizontal or vertical).",
                                 parent=self.root)
            return

        # Determine plate dimensions
        all_wells = []
        for r in self._results:
            all_wells.extend(r.get("wells") or [])
        max_r = -1
        max_c = -1
        min_r = 10**9
        min_c = 10**9
        for w in all_wells:
            ri, ci = _parse_well_pos(w)
            if ri is None or ci is None:
                continue
            max_r = max(max_r, ri)
            min_r = min(min_r, ri)
            max_c = max(max_c, ci)
            min_c = min(min_c, ci)

        # Fallback to full 384-well if undetected
        if max_r < 0 or max_c < 0:
            max_r = 15  # P
            max_c = 23  # 24

        # Build reduced grid
        if orientation == "horizontal":
            n_rows = max_r - min_r + 1
            n_cols_orig = max_c - min_c + 1
            n_cols_red = n_cols_orig // 3 if n_cols_orig % 3 == 0 else (max_c // 3 + 1)
            # better: use max_c+1 total columns
            n_cols_red = (max_c + 1) // 3
            grid = {}
            for r in self._results:
                wells = r.get("wells") or []
                if len(wells) != 3:
                    continue
                # find representative (leftmost for horizontal)
                parsed = []
                for w in wells:
                    ri, ci = _parse_well_pos(w)
                    if ri is not None and ci is not None:
                        parsed.append((ri, ci))
                if not parsed:
                    continue
                # representative is min column in that triplet
                rep_ri = parsed[0][0]
                rep_ci = min(p[1] for p in parsed)
                red_r = rep_ri
                red_c = rep_ci // 3
                gene = r.get("gene", "")
                val = r.get("final_avg")
                grid[(red_r, red_c)] = {
                    "gene": gene,
                    "value": val,
                    "condition": r.get("condition", ""),
                }
            out_rows_total = max_r + 1
            out_cols_total = (max_c + 1) // 3
        else:  # vertical
            out_rows_total = (max_r + 1) // 3
            out_cols_total = max_c + 1
            grid = {}
            for r in self._results:
                wells = r.get("wells") or []
                if len(wells) != 3:
                    continue
                parsed = []
                for w in wells:
                    ri, ci = _parse_well_pos(w)
                    if ri is not None and ci is not None:
                        parsed.append((ri, ci))
                if not parsed:
                    continue
                rep_ri = min(p[0] for p in parsed)
                rep_ci = parsed[0][1]
                red_r = rep_ri // 3
                red_c = rep_ci
                gene = r.get("gene", "")
                val = r.get("final_avg")
                grid[(red_r, red_c)] = {
                    "gene": gene,
                    "value": val,
                    "condition": r.get("condition", ""),
                }

        # Choose file format
        if HAS_OPENPYXL:
            path = filedialog.asksaveasfilename(
                parent=self.root, title="Save plate map (Excel)",
                defaultextension=".xlsx",
                filetypes=[("Excel files", "*.xlsx"), ("All files", "*.*")])
        else:
            path = filedialog.asksaveasfilename(
                parent=self.root, title="Save plate map (CSV)",
                defaultextension=".csv",
                filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if not path:
            return

        try:
            if HAS_OPENPYXL and path.lower().endswith('.xlsx'):
                wb = Workbook()
                ws = wb.active
                ws.title = "Plate Map"
                color_map = dict(self._project.get("gene_colors", {}) or {}) if self._project else {}
                # header row with column numbers
                ws.cell(row=1, column=1, value="")
                for c in range(out_cols_total):
                    ws.cell(row=1, column=c + 2, value=f"{c+1:02d}" if False else str(c + 1))  # simple
                    ws.cell(row=1, column=c + 2, value=c + 1)
                # fill grid
                for r in range(out_rows_total):
                    ws.cell(row=r + 2, column=1, value=ROWS[r] if r < len(ROWS) else str(r))
                    for c in range(out_cols_total):
                        cell = ws.cell(row=r + 2, column=c + 2)
                        key = (r, c)
                        if key in grid:
                            ginfo = grid[key]
                            val = ginfo.get("value")
                            gene = ginfo.get("gene", "")
                            if val is None:
                                cell.value = ""
                            else:
                                try:
                                    # format reasonably
                                    cell.value = round(float(val), 4)
                                except Exception:
                                    cell.value = val
                            gene_col = _get_gene_color(self._project, gene, color_map)
                            fill = PatternFill(start_color=_hex_to_argb(gene_col)[2:], end_color=_hex_to_argb(gene_col)[2:], fill_type="solid")
                            cell.fill = fill
                            cell.alignment = Alignment(horizontal="center", vertical="center")
                wb.save(path)
            else:
                # CSV export
                color_map = dict(self._project.get("gene_colors", {}) or {}) if self._project else {}
                with open(path, "w", newline="", encoding="utf-8") as fh:
                    w = csv.writer(fh)
                    # header
                    header = [""] + [str(c + 1) for c in range(out_cols_total)]
                    w.writerow(header)
                    for r in range(out_rows_total):
                        row = [ROWS[r] if r < len(ROWS) else str(r)]
                        for c in range(out_cols_total):
                            key = (r, c)
                            if key in grid:
                                ginfo = grid[key]
                                val = ginfo.get("value")
                                if val is None:
                                    row.append("")
                                else:
                                    try:
                                        row.append(f"{float(val):.4f}")
                                    except Exception:
                                        row.append(str(val))
                            else:
                                row.append("")
                        w.writerow(row)
        except Exception as e:
            messagebox.showerror("Export Error", str(e), parent=self.root)
            return
        flash_message(self.root, f"Exported plate map: {Path(path).name}",
                      color=Theme.ACCENT2)

    def _on_clear(self):
        self._project = None
        self._project_path = None
        self._plate_csv.clear()
        self._cp_maps.clear()
        self._rep_tables.clear()
        self._hk_vars.clear()
        self._results.clear()
        self._rep_tree.delete(*self._rep_tree.get_children())
        self._res_tree.delete(*self._res_tree.get_children())
        self._clear_chart_display()
        self._rebuild_left()
        self.status.set_right("Cleared", Theme.TEXT_DIM)

    # ── populate trees ────────────────────────────────────────────────────────

    def _populate_rep_tree(self):
        self._rep_tree.delete(*self._rep_tree.get_children())
        for plate in self._project.get("plates", []):
            pid  = plate["id"]
            rows = self._rep_tables.get(pid, [])
            for r in rows:
                cps_str = "  ".join(
                    str(round(c, 3)) if c is not None else "NA"
                    for c in r["cps"])
                wells_str = " ".join(r["wells"])
                status = r.get("status", "")
                self._rep_tree.insert("", "end",
                    tags=(status,),
                    values=(
                        plate["name"],
                        r["gene"],
                        r["condition"],
                        wells_str,
                        cps_str,
                        len(r["valid_cps"]),
                        _fmt(r.get("avg1")),
                        _fmt(r.get("std1")),
                        _fmt(r.get("excluded")) if r.get("excluded") is not None else "",
                        _fmt(r.get("avg2")),
                        _fmt(r.get("std2")),
                        status,
                        _fmt(r.get("final_avg")),
                    ))

    def _populate_res_tree(self):
        self._res_tree.delete(*self._res_tree.get_children())
        for r in self._results:
            is_hk  = r.get("is_hk", False)
            status = r.get("status", "")
            tag    = "hk" if is_hk else status
            self._res_tree.insert("", "end",
                tags=(tag,),
                values=(
                    r.get("plate_name", ""),
                    r["gene"],
                    r["condition"],
                    "HK" if is_hk else "",
                    _fmt(r.get("final_avg")),
                    _fmt(r.get("copy_raw"), 6),
                    _fmt(r.get("hk_cp")),
                    _fmt(r.get("delta_cp")),
                    _fmt(r.get("copy_norm"), 6),
                    status,
                ))

    # ── chart ─────────────────────────────────────────────────────────────────

    def _clear_chart_display(self):
        self._chart_canvas.delete("all")
        self._chart_order.clear()
        self._chart_labels.clear()
        self._chart_label_vars.clear()
        self._chart_key_rows.clear()
        self._chart_item_cond.clear()
        self._selected_cond = None
        self._chart_view_frac = 0.0
        if self._chart_label_after:
            try:
                self.root.after_cancel(self._chart_label_after)
            except tk.TclError:
                pass
            self._chart_label_after = None
        for w in self._chart_key_inner.winfo_children():
            w.destroy()
        self._chart_slider.grid_remove()
        self._chart_slider_var.set(0.0)
        self._chart_placeholder.place(relx=0.5, rely=0.5, anchor="center")
        self._chart_placeholder.lift()
        self._update_move_buttons()

    def _on_chart_slide(self, _=None):
        """Pan the chart canvas when the slider moves."""
        frac = self._chart_slider_var.get()
        self._chart_view_frac = frac
        self._chart_canvas.xview_moveto(frac)

    def _chart_plot_rows(self):
        plot_rows = [r for r in self._results
                     if not r.get("is_hk") and r.get("copy_norm") is not None]
        if plot_rows:
            return (plot_rows, "copy_norm",
                    "Normalised copy number  (2^-ΔCp)")
        plot_rows = [r for r in self._results
                     if r.get("copy_raw") is not None]
        return plot_rows, "copy_raw", "Raw copy number  (2^-Cp)"

    def _ensure_chart_order(self, conds):
        present = set(conds)
        self._chart_order = [c for c in self._chart_order if c in present]
        for cond in sorted(present, key=_natural_sort_key):
            if cond not in self._chart_order:
                self._chart_order.append(cond)
        self._chart_labels = {
            c: self._chart_labels.get(
                c, _auto_chart_label(c, self._chart_label_cap))
            for c in self._chart_order
        }
        if self._selected_cond not in present:
            self._selected_cond = None

    def _reset_chart_order(self, reset_labels=False):
        rows, _, _ = self._chart_plot_rows()
        conds = sorted({r["condition"] for r in rows}, key=_natural_sort_key)
        self._chart_order = conds
        if reset_labels:
            self._chart_labels = {
                c: _auto_chart_label(c, self._chart_label_cap) for c in conds
            }
        else:
            self._chart_labels = {
                c: self._chart_labels.get(
                    c, _auto_chart_label(c, self._chart_label_cap))
                for c in conds
            }
        if self._selected_cond not in conds:
            self._selected_cond = None

    def _refresh_chart_key(self):
        if not hasattr(self, "_chart_key_inner"):
            return
        for w in self._chart_key_inner.winfo_children():
            w.destroy()
        self._chart_label_vars.clear()
        self._chart_key_rows.clear()

        rows, _, _ = self._chart_plot_rows()
        counts = {}
        for r in rows:
            counts[r["condition"]] = counts.get(r["condition"], 0) + 1

        for i, cond in enumerate(self._chart_order):
            if cond not in self._chart_labels:
                self._chart_labels[cond] = _auto_chart_label(
                    cond, self._chart_label_cap)
            selected = cond == self._selected_cond
            if selected:
                bg = Theme.BORDER_LT
            elif i % 2:
                bg = Theme.PANEL_ALT
            else:
                bg = Theme.PANEL

            row = tk.Frame(self._chart_key_inner, bg=bg)
            row.pack(fill="x", padx=4, pady=1)
            row.grid_columnconfigure(1, weight=1)

            num = tk.Label(
                row, text=f"#{i + 1:02d}", width=5, anchor="w",
                font=Theme.mono(8, "bold"),
                fg=Theme.ACCENT2 if selected else Theme.ACCENT, bg=bg)
            num.grid(row=0, column=0, padx=(4, 6), sticky="w")

            full = tk.Label(
                row, text=cond or "(no condition)", anchor="w", justify="left",
                wraplength=360, font=Theme.mono(8),
                fg=Theme.TEXT_WHITE if selected else Theme.TEXT, bg=bg)
            full.grid(row=0, column=1, sticky="w")

            var = tk.StringVar(value=self._chart_labels.get(cond, ""))
            self._chart_label_vars[cond] = var
            var.trace_add(
                "write",
                lambda *_args, c=cond, v=var: self._on_chart_label_changed(c, v))

            entry = tk.Entry(
                row, textvariable=var,
                width=max(8, self._chart_label_cap + 2), justify="left",
                font=Theme.mono(8), bg=Theme.PANEL, fg=Theme.TEXT,
                insertbackground=Theme.ACCENT, relief="flat",
                highlightthickness=1,
                highlightbackground=Theme.ACCENT if selected else Theme.BORDER,
                highlightcolor=Theme.ACCENT)
            entry.grid(row=0, column=2, padx=6, pady=3)

            count = tk.Label(
                row, text=f"{counts.get(cond, 0)} bars", width=6, anchor="e",
                font=Theme.mono(7), fg=Theme.TEXT_DIM, bg=bg)
            count.grid(row=0, column=3, padx=(0, 6), sticky="e")

            for widget in (row, num, full, count):
                widget.bind(
                    "<Button-1>",
                    lambda _e, c=cond: self._select_condition(c))
            entry.bind(
                "<FocusIn>",
                lambda _e, c=cond: self._select_condition(c))
            for widget in (row, num, full, entry, count):
                widget.bind("<MouseWheel>", self._on_chart_key_wheel)
                widget.bind("<Button-4>", self._on_chart_key_wheel)
                widget.bind("<Button-5>", self._on_chart_key_wheel)

            self._chart_key_rows[cond] = {
                "frame": row, "num": num, "full": full,
                "entry": entry, "count": count, "var": var,
            }

        self._update_move_buttons()

    def _refresh_key_selection(self):
        for i, cond in enumerate(self._chart_order):
            info = self._chart_key_rows.get(cond)
            if not info:
                continue
            selected = cond == self._selected_cond
            if selected:
                bg = Theme.BORDER_LT
            elif i % 2:
                bg = Theme.PANEL_ALT
            else:
                bg = Theme.PANEL
            info["frame"].configure(bg=bg)
            info["num"].configure(
                bg=bg, fg=Theme.ACCENT2 if selected else Theme.ACCENT)
            info["full"].configure(
                bg=bg, fg=Theme.TEXT_WHITE if selected else Theme.TEXT)
            info["count"].configure(bg=bg)
            info["entry"].configure(
                highlightbackground=Theme.ACCENT if selected else Theme.BORDER)

    def _update_move_buttons(self):
        if not hasattr(self, "_chart_move_up_btn"):
            return
        self._chart_reset_btn.configure(
            state=tk.NORMAL if self._chart_order else tk.DISABLED)
        cond = self._selected_cond
        if cond not in self._chart_order:
            self._chart_move_up_btn.configure(state=tk.DISABLED)
            self._chart_move_down_btn.configure(state=tk.DISABLED)
            return
        i = self._chart_order.index(cond)
        self._chart_move_up_btn.configure(
            state=tk.NORMAL if i > 0 else tk.DISABLED)
        self._chart_move_down_btn.configure(
            state=tk.NORMAL if i < len(self._chart_order) - 1 else tk.DISABLED)

    def _select_condition(self, cond, scroll_key=False):
        if cond not in self._chart_order:
            return
        self._selected_cond = cond
        self._refresh_key_selection()
        self._update_move_buttons()
        self._draw_chart()
        if scroll_key:
            self._scroll_key_to_condition(cond)

    def _scroll_key_to_condition(self, cond):
        info = self._chart_key_rows.get(cond)
        if not info:
            return
        self._chart_key_canvas.update_idletasks()
        total = self._chart_key_inner.winfo_height()
        if total <= 0:
            return
        y = info["frame"].winfo_y()
        self._chart_key_canvas.yview_moveto(max(0.0, (y - 8) / total))

    def _move_selected_condition(self, delta):
        cond = self._selected_cond
        if cond not in self._chart_order:
            return
        i = self._chart_order.index(cond)
        j = i + delta
        if j < 0 or j >= len(self._chart_order):
            return
        self._chart_order[i], self._chart_order[j] = (
            self._chart_order[j], self._chart_order[i])
        self._refresh_chart_key()
        self._draw_chart()

    def _reset_chart_order_clicked(self):
        self._reset_chart_order()
        self._refresh_chart_key()
        self._draw_chart()

    def _on_chart_label_changed(self, cond, var):
        value = var.get()
        cap = self._chart_label_cap
        if len(value) > cap:
            var.set(value[:cap])
            return
        self._chart_labels[cond] = value
        if self._chart_label_after:
            try:
                self.root.after_cancel(self._chart_label_after)
            except tk.TclError:
                pass
        self._chart_label_after = self.root.after(
            90, self._redraw_chart_after_label)

    def _redraw_chart_after_label(self):
        self._chart_label_after = None
        if self._results:
            self._draw_chart()

    def _on_chart_label_cap(self):
        try:
            cap = int(self._chart_cap_var.get())
        except (tk.TclError, ValueError):
            cap = self._chart_label_cap
        cap = max(4, min(16, cap))
        self._chart_cap_var.set(cap)
        self._chart_label_cap = cap
        for var in list(self._chart_label_vars.values()):
            value = var.get()
            if len(value) > cap:
                var.set(value[:cap])
        for info in self._chart_key_rows.values():
            info["entry"].configure(width=max(8, cap + 2))
        self._draw_chart()

    def _on_chart_click(self, _event=None):
        items = self._chart_canvas.find_withtag("current")
        if not items or items[0] not in self._chart_item_cond:
            return
        self._chart_canvas.focus_set()
        self._select_condition(
            self._chart_item_cond[items[0]], scroll_key=True)

    def _draw_chart(self, reset_view=False):
        cv = self._chart_canvas
        view_frac = 0.0 if reset_view else self._chart_view_frac
        if not reset_view:
            try:
                view_frac = cv.xview()[0]
            except tk.TclError:
                pass
        cv.delete("all")
        self._chart_item_cond.clear()

        plot_rows, y_key, y_label = self._chart_plot_rows()

        if not plot_rows:
            cv.create_text(400, 200, text="No data to plot",
                            fill=Theme.TEXT_DIM, font=Theme.mono(10))
            self._chart_slider.grid_remove()
            self._chart_view_frac = 0.0
            self._chart_placeholder.place(
                relx=0.5, rely=0.5, anchor="center")
            self._chart_placeholder.lift()
            return

        cv.update_idletasks()
        VIEW_W = cv.winfo_width()  or 900
        H      = cv.winfo_height() or 500

        MARG_L, MARG_R, MARG_T, MARG_B = 80, 30, 30, 78

        genes = sorted({r["gene"] for r in plot_rows}, key=_natural_sort_key)
        conds = {r["condition"] for r in plot_rows}
        self._ensure_chart_order(conds)

        bars = []
        lookup = {(r["gene"], r["condition"]): r for r in plot_rows}
        for gene in genes:
            for cond in self._chart_order:
                r = lookup.get((gene, cond))
                if r:
                    bars.append((gene, cond, r[y_key], r["status"],
                                  r.get("plate_name", "")))
            bars.append(None)

        bars = bars[:-1]
        n_bars = sum(1 for b in bars if b is not None)
        if n_bars == 0:
            return

        label_font = tkfont.Font(font=Theme.mono(8))
        num_font = tkfont.Font(font=Theme.mono(8, "bold"))
        cap = self._chart_label_cap
        shown = {}
        for cond in self._chart_order:
            value = self._chart_labels.get(
                cond, _auto_chart_label(cond, cap))
            if len(value) > cap:
                value = value[:max(1, cap - 1)] + "…"
            shown[cond] = value

        max_label_w = max(
            [num_font.measure(f"#{i + 1:02d}")
             for i in range(len(self._chart_order))]
            + [label_font.measure(text) for text in shown.values()]
            + [0])
        has_short = any(shown.values())

        n_gaps  = sum(1 for b in bars if b is None)
        BAR_W   = 36
        GAP_W   = 12
        GENE_GAP = 28
        group_w = max(BAR_W + GAP_W, max_label_w + 14)
        span    = n_bars * group_w + n_gaps * GENE_GAP
        CONTENT_W = max(VIEW_W, MARG_L + span + MARG_R)
        W       = CONTENT_W
        bar_w   = BAR_W

        plot_h  = H - MARG_T - MARG_B

        cv.configure(scrollregion=(0, 0, W, H))

        max_val = max(b[2] for b in bars if b is not None) or 1
        y_scale = plot_h / (max_val * 1.15)

        def px_y(val):
            return MARG_T + plot_h - val * y_scale

        cv.create_line(MARG_L, MARG_T, MARG_L, MARG_T + plot_h,
                        fill=Theme.BORDER, width=1)
        cv.create_line(MARG_L, MARG_T + plot_h,
                        MARG_L + span, MARG_T + plot_h,
                        fill=Theme.BORDER, width=1)

        n_ticks = 5
        for ti in range(n_ticks + 1):
            val = max_val * ti / n_ticks
            y   = px_y(val)
            cv.create_line(MARG_L - 4, y, MARG_L, y, fill=Theme.BORDER)
            cv.create_text(MARG_L - 6, y, text=f"{val:.2g}",
                            font=Theme.mono(6), fill=Theme.TEXT_DIM,
                            anchor="e")
            if ti > 0:
                cv.create_line(MARG_L, y, MARG_L + span, y,
                                fill=Theme.BORDER, dash=(2, 6))

        cv.create_text(12, MARG_T + plot_h // 2, text=y_label,
                        font=Theme.mono(7), fill=Theme.TEXT_DIM,
                        angle=90, anchor="center")

        cur_x = MARG_L
        gene_bounds = {}
        cond_index = {c: i for i, c in enumerate(self._chart_order)}

        for b in bars:
            if b is None:
                cur_x += GENE_GAP
                continue
            gene, cond, val, status, _ = b
            x  = cur_x + bar_w // 2
            y0 = MARG_T + plot_h
            y1 = px_y(val)
            color = STATUS_COLORS.get(status, "#888888")
            selected = cond == self._selected_cond

            item = cv.create_rectangle(
                x - bar_w // 2, y1, x + bar_w // 2, y0,
                fill=color,
                outline=Theme.ACCENT if selected else "",
                width=2 if selected else 0)
            self._chart_item_cond[item] = cond

            idx = cond_index[cond]
            num_item = cv.create_text(
                x, y0 + 6, text=f"#{idx + 1:02d}",
                font=Theme.mono(8, "bold"), fill=Theme.ACCENT, anchor="n")
            self._chart_item_cond[num_item] = cond
            if shown[cond]:
                label_item = cv.create_text(
                    x, y0 + 20, text=shown[cond],
                    font=Theme.mono(8), fill=Theme.TEXT, anchor="n")
                self._chart_item_cond[label_item] = cond

            lo, hi = gene_bounds.get(gene, (x, x))
            gene_bounds[gene] = (min(lo, x), max(hi, x))
            cur_x += group_w

        gene_y = MARG_T + plot_h + (40 if has_short else 26)
        for gene, (lo, hi) in gene_bounds.items():
            cv.create_text(
                (lo + hi) // 2, gene_y, text=gene,
                font=Theme.mono(8, "bold"), fill=Theme.ACCENT, anchor="n")

        lx, ly = MARG_L + 8, MARG_T + 8
        cv.create_text(lx, ly, text="Status:", font=Theme.mono(7, "bold"),
                        fill=Theme.TEXT_DIM, anchor="nw")
        ly += 16
        for status, color in STATUS_COLORS.items():
            cv.create_rectangle(lx, ly, lx + 12, ly + 12,
                                  fill=color, outline="")
            cv.create_text(lx + 16, ly + 6, text=status,
                            font=Theme.mono(7), fill=Theme.TEXT,
                            anchor="w")
            ly += 16

        self._chart_placeholder.place_forget()

        if CONTENT_W > VIEW_W:
            self._chart_slider.grid()
            self._chart_slider_var.set(view_frac)
            cv.xview_moveto(view_frac)
        else:
            self._chart_slider.grid_remove()
            self._chart_slider_var.set(0.0)
            view_frac = 0.0
            cv.xview_moveto(0.0)
        self._chart_view_frac = view_frac

        def _on_resize(e, _cv=cv):
            if getattr(self, "_chart_resize_id", None):
                self.root.after_cancel(self._chart_resize_id)
            self._chart_resize_id = self.root.after(
                120, lambda: self._draw_chart() if self._results else None)
        cv.bind("<Configure>", _on_resize)


def _desaturate(hex_color: str, factor: float) -> str:
    """Reduce saturation of a hex colour by factor (0=grey, 1=unchanged)."""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    grey = int(0.299 * r + 0.587 * g + 0.114 * b)
    r2 = int(grey + (r - grey) * factor)
    g2 = int(grey + (g - grey) * factor)
    b2 = int(grey + (b - grey) * factor)
    return f"#{r2:02x}{g2:02x}{b2:02x}"


# =============================================================================
#  ENTRY POINT
# =============================================================================

def main():
    root = tk.Tk()
    AnalyzerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
