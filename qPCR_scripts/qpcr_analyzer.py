"""
qpcr_analyzer.py — qPCR Downstream Analysis  (Processing module)

Loads a qpcr_planner_384 project.json and one LightCycler CSV per plate,
then performs:
  • Cp assignment from CSV position to planner well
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
import statistics
import sys
import tkinter as tk
import tkinter.ttk as ttk
from pathlib import Path
from tkinter import filedialog, messagebox

# ── path bootstrap ─────────────────────────────────────────────────────────────
_HERE = Path(__file__).parent.resolve()
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from qpcr_styles import (
    Theme, apply_theme, Header, StatusBar, StyledButton,
    flash_message, ScrollableFrame,
)

SCRIPT_META = {
    "id":       "qpcr-analyzer",
    "category": "processing",
    "name":     "qPCR Downstream Analysis",
    "desc":     "Load a planner project and LightCycler CSVs to normalise Cp "
                "values, filter replicates, and compute ΔΔCp / copy numbers.",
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

def _normalise_pos(pos: str) -> str:
    """Convert any well format (A1, A01) to two-digit column form (A01)."""
    pos = pos.strip()
    if not pos:
        return ""
    row  = pos[0].upper()
    col  = pos[1:].lstrip("0") or "0"
    return f"{row}{int(col):02d}"


def load_project_json(path: Path) -> dict:
    """Load a project.json and return the raw dict."""
    return json.loads(path.read_text(encoding="utf-8"))


def load_lightcycler_csv(path: Path) -> dict:
    """
    Parse a LightCycler CSV with header:
        Include  Color  Pos  Name  Cp  Concentration  Standard  Status
    Returns dict: normalised_well_pos -> Cp (float or None).
    """
    results = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        # try tab then comma
        sample = fh.read(4096)
        fh.seek(0)
        dialect = "excel-tab" if "\t" in sample else "excel"
        reader = csv.DictReader(fh, dialect=dialect)
        for row in reader:
            pos = row.get("Pos", "").strip()
            if not pos:
                continue
            pos = _normalise_pos(pos)
            cp_raw = row.get("Cp", "").strip()
            try:
                cp = float(cp_raw)
            except (ValueError, TypeError):
                cp = None
            results[pos] = cp
    return results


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
    Cross-reference plate wells with LightCycler Cp values.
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

        # ── per-plate CSV upload ───────────────────────────────────────────────
        shdr("LIGHTCYCLER CSV  (one per plate)")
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
                       command=lambda p=pid, l=lbl: self._browse_csv(p, l)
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

        # placeholder shown before first analyse
        self._chart_placeholder = tk.Label(
            t3, text="Run ANALYSE to generate the chart",
            font=Theme.mono(9), fg=Theme.TEXT_DIM, bg=Theme.PANEL)
        self._chart_placeholder.place(relx=0.5, rely=0.5, anchor="center")

        # canvas inside a frame so we can set a large scrollregion
        cv_frame = tk.Frame(t3, bg=Theme.PANEL)
        cv_frame.pack(fill="both", expand=True, padx=4, pady=(4, 0))

        self._chart_canvas = tk.Canvas(cv_frame, bg=Theme.PANEL,
                                        highlightthickness=0)
        self._chart_canvas.pack(fill="both", expand=True)

        # horizontal slider (Scale) for panning — hidden until chart drawn
        self._chart_slider_var = tk.DoubleVar(value=0.0)
        self._chart_slider = ttk.Scale(
            t3, orient="horizontal",
            from_=0.0, to=1.0,
            variable=self._chart_slider_var,
            command=self._on_chart_slide)
        # packed later when chart is drawn

        return outer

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
        self._rebuild_left()
        n = len(self._project.get("plates", []))
        self.status.set_right(
            f"Loaded: {self._project.get('name','?')}  ({n} plates)",
            Theme.ACCENT)

    def _browse_csv(self, plate_id, label_widget):
        path = filedialog.askopenfilename(
            parent=self.root, title="Select LightCycler CSV",
            filetypes=[("CSV files", "*.csv *.txt"),
                        ("All files", "*.*")])
        if not path:
            return
        try:
            cp_map = load_lightcycler_csv(Path(path))
        except Exception as e:
            messagebox.showerror("CSV Error", str(e), parent=self.root)
            return
        self._plate_csv[plate_id] = Path(path)
        self._cp_maps[plate_id]   = cp_map
        label_widget.config(text=Path(path).name, fg=Theme.ACCENT2)
        self.status.set_right(
            f"Loaded CSV: {Path(path).name}  ({len(cp_map)} wells)", Theme.ACCENT2)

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
        self._populate_rep_tree()
        self._populate_res_tree()
        self._draw_chart()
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
        self._chart_canvas.delete("all")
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

    def _on_chart_slide(self, _=None):
        """Pan the chart canvas when the slider moves."""
        frac = self._chart_slider_var.get()
        self._chart_canvas.xview_moveto(frac)

    def _draw_chart(self):
        cv = self._chart_canvas
        cv.delete("all")

        # collect non-HK rows that have copy_norm
        plot_rows = [r for r in self._results
                     if not r.get("is_hk") and r.get("copy_norm") is not None]

        if not plot_rows:
            # fall back to copy_raw if no normalisation done
            plot_rows = [r for r in self._results
                         if r.get("copy_raw") is not None]
            y_key  = "copy_raw"
            y_label = "Raw copy number  (2^-Cp)"
        else:
            y_key  = "copy_norm"
            y_label = "Normalised copy number  (2^-ΔCp)"

        if not plot_rows:
            cv.create_text(400, 200, text="No data to plot",
                            fill=Theme.TEXT_DIM, font=Theme.mono(10))
            return

        cv.update_idletasks()
        VIEW_W = cv.winfo_width()  or 900
        H      = cv.winfo_height() or 500

        MARG_L, MARG_R, MARG_T, MARG_B = 80, 30, 30, 100

        # group by gene, within gene by condition
        genes = sorted({r["gene"] for r in plot_rows})
        conds = sorted({r["condition"] for r in plot_rows})

        # colour palette per condition
        PAL = ["#4e79a7","#f28e2b","#e15759","#76b7b2","#59a14f",
               "#edc948","#b07aa1","#ff9da7","#9c755f","#bab0ac"]
        cond_color = {c: PAL[i % len(PAL)] for i, c in enumerate(conds)}

        # build bar data: list of (gene, cond, value, status, plate)
        bars = []
        lookup = {(r["gene"], r["condition"]): r for r in plot_rows}
        for gene in genes:
            for cond in conds:
                r = lookup.get((gene, cond))
                if r:
                    bars.append((gene, cond, r[y_key], r["status"],
                                  r.get("plate_name","")))
            bars.append(None)   # gap between genes

        bars = [b for b in bars[:-1]]   # remove trailing gap

        n_bars = sum(1 for b in bars if b is not None)
        if n_bars == 0:
            return

        # Fix bar geometry first, then derive canvas width from it.
        # n_slots = real bars + one extra slot per gene-gap (the None entries)
        n_gaps  = sum(1 for b in bars if b is None)
        n_slots = n_bars + n_gaps          # total index steps
        BAR_W   = 36                       # fixed bar width (px)
        GAP_W   = 12                       # gap between bars within a gene
        GENE_GAP= 28                       # extra space between gene groups
        group_w = BAR_W + GAP_W           # step per real bar
        # total x span = real bars * group_w + gene_gaps * GENE_GAP
        span    = n_bars * group_w + n_gaps * GENE_GAP
        CONTENT_W = max(VIEW_W, MARG_L + span + MARG_R)
        W       = CONTENT_W
        bar_w   = BAR_W
        gap_w   = GAP_W

        plot_h  = H - MARG_T - MARG_B
        plot_w  = W - MARG_L - MARG_R

        # Configure scrollregion to match actual content width
        cv.configure(scrollregion=(0, 0, W, H))

        max_val = max(b[2] for b in bars if b is not None) or 1
        y_scale = plot_h / (max_val * 1.15)

        def px_y(val):
            return MARG_T + plot_h - val * y_scale

        # axes
        cv.create_line(MARG_L, MARG_T, MARG_L, MARG_T + plot_h,
                        fill=Theme.BORDER, width=1)
        cv.create_line(MARG_L, MARG_T + plot_h,
                        MARG_L + span, MARG_T + plot_h,
                        fill=Theme.BORDER, width=1)

        # y-axis ticks + horizontal grid lines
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

        # y label
        cv.create_text(12, MARG_T + plot_h // 2, text=y_label,
                        font=Theme.mono(7), fill=Theme.TEXT_DIM,
                        angle=90, anchor="center")

        # bars — advance cur_x directly so gene gaps are wider than bar gaps
        cur_x  = MARG_L
        gene_label_positions = {}   # gene -> centre x of the whole group
        gene_start_x = {}

        for b in bars:
            if b is None:
                cur_x += GENE_GAP   # wider inter-gene gap
                continue
            gene, cond, val, status, _ = b
            x  = cur_x + bar_w // 2
            y0 = MARG_T + plot_h
            y1 = px_y(val)

            color = STATUS_COLORS.get(status, "#888888")

            cv.create_rectangle(x - bar_w//2, y1, x + bar_w//2, y0,
                                  fill=color, outline="", width=0)

            # condition label angled below x-axis
            cv.create_text(x, y0 + 6, text=cond[:12],
                            font=Theme.mono(6), fill=Theme.TEXT_DIM,
                            anchor="n", angle=45)

            if gene not in gene_start_x:
                gene_start_x[gene] = x
            gene_label_positions[gene] = (gene_start_x[gene] + x) // 2
            cur_x += group_w

        # gene labels centred under their bar group
        for gene, x in gene_label_positions.items():
            cv.create_text(x, MARG_T + plot_h + 58, text=gene,
                            font=Theme.mono(8, "bold"), fill=Theme.ACCENT,
                            anchor="n")

        # legend: status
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

        # Show/hide slider and wire resize
        if CONTENT_W > VIEW_W:
            self._chart_slider.pack(fill="x", padx=8, pady=(0, 4))
            # reset slider to left whenever chart is redrawn
            self._chart_slider_var.set(0.0)
            cv.xview_moveto(0.0)
        else:
            self._chart_slider.pack_forget()
            cv.xview_moveto(0.0)

        # Remove placeholder once chart is drawn
        if hasattr(self, "_chart_placeholder"):
            self._chart_placeholder.place_forget()

        # Redraw on viewport resize (debounced with after)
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
