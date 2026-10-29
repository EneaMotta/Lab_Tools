"""
qpcr_planner_384.py — 384-Well qPCR Plate Planner  (Planning module)

Run standalone:  python qPCR_scripts/qpcr_planner_384.py
Or launch from:  qPCR_Console.py

Dependencies: Python 3.9+, tkinter (stdlib)
Optional:      Pillow (pip install Pillow) for PNG export; falls back to EPS.
"""

import copy
import json
import sys
import tkinter as tk
import tkinter.ttk as ttk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog

# ── path bootstrap ────────────────────────────────────────────────────────────
_HERE = Path(__file__).parent.resolve()
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from qpcr_styles import (
    Theme, apply_theme, Header, StatusBar, StyledButton, flash_message,
)
from qpcr_planner_384_db import (
    PlannerProject, ALL_WELLS, ROWS, COLS,
    BLANK_COLOR, EMPTY_COLOR, _ts_short,
)

# ── optional Pillow ───────────────────────────────────────────────────────────
try:
    from PIL import Image, ImageDraw, ImageFont
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False

# ── recent projects ───────────────────────────────────────────────────────────
RECENT_FILE = _HERE / "data" / "recent_projects.json"
MAX_RECENT  = 3

SCRIPT_META = {
    "id":       "qpcr-planner-384",
    "category": "planning",
    "name":     "384-Well Plate Planner",
    "desc":     "Design multi-plate 384-well qPCR experiments.",
    "icon":     "🧫",
    "file":     "qPCR_scripts/qpcr_planner_384.py",
}

# ── well grid geometry (canvas pixels) ───────────────────────────────────────
WELL_W  = 30
WELL_H  = 27
LABEL_W = 24
LABEL_H = 20
PAD     = 6


# =============================================================================
#  RECENT PROJECTS
# =============================================================================

def _load_recent():
    try:
        if RECENT_FILE.exists():
            return json.loads(RECENT_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return []


def _save_recent(path, name):
    entries = [e for e in _load_recent() if e.get("path") != path]
    entries.insert(0, {"path": path, "name": name})
    RECENT_FILE.parent.mkdir(parents=True, exist_ok=True)
    RECENT_FILE.write_text(
        json.dumps(entries[:MAX_RECENT], indent=2), encoding="utf-8")


# =============================================================================
#  PRIMER DB HELPERS
# =============================================================================

def _load_primer_entries():
    """Return list of primer dicts from PrimerDB, or [] if unavailable."""
    try:
        from primer_database_db import PrimerDB
        return PrimerDB().all()
    except Exception:
        return []


def _gene_display(entry):
    pid  = entry.get("id",   "") or ""
    gene = entry.get("gene", "") or ""
    if pid and gene:
        return f"{pid}  -  {gene}"
    return pid or gene or "?"


def _gene_key(entry):
    """The string stored in well['gene'] — the primer ID."""
    return entry.get("id", "") or ""


# =============================================================================
#  WELL APPEARANCE HELPER
# =============================================================================

def _well_appearance(well_data, project):
    """Return (fill_hex, text_hex, label_str) for one well."""
    if not well_data:
        return EMPTY_COLOR, "#888888", ""
    if well_data.get("blank"):
        return BLANK_COLOR, "#333333", "BLK"
    gene = well_data.get("gene", "")
    cond = well_data.get("condition", "")
    if gene:
        color = project.color_for_gene(gene)
        return color, "#ffffff", cond
    if cond:
        return "#1e3a5a", "#c8dff0", cond
    return EMPTY_COLOR, "#888888", ""


# =============================================================================
#  PLATE CANVAS
# =============================================================================

class PlateCanvas(tk.Frame):
    """Scrollable 384-well canvas with rubber-band drag-to-select.

    The well grid auto-scales to use the available canvas area, so the plate
    grows when the master-mix panel is collapsed and shrinks to fit when the
    window is narrow. A minimum/maximum zoom keeps the labels readable.
    """

    _MIN_SCALE = 0.55
    _MAX_SCALE = 2.00

    def __init__(self, parent, app, **kw):
        super().__init__(parent, bg=Theme.BG, **kw)
        self._app      = app
        self._plate_id = None

        # geometry state (updated by _on_configure)
        self._scale   = 1.0
        self._well_w  = WELL_W
        self._well_h  = WELL_H
        self._label_w = LABEL_W
        self._label_h = LABEL_H
        self._off_x   = PAD
        self._off_y   = PAD
        self._geom_sig = None

        hbar = ttk.Scrollbar(self, orient="horizontal")
        vbar = ttk.Scrollbar(self, orient="vertical")
        hbar.pack(side="bottom", fill="x")
        vbar.pack(side="right",  fill="y")

        self._cv = tk.Canvas(
            self, bg="#18243a",
            highlightthickness=1, highlightbackground=Theme.BORDER,
            scrollregion=(0, 0, self._content_w(), self._content_h()),
            xscrollcommand=hbar.set, yscrollcommand=vbar.set,
        )
        self._cv.pack(side="left", fill="both", expand=True)
        hbar.config(command=self._cv.xview)
        vbar.config(command=self._cv.yview)

        self._cv.bind("<Configure>",   self._on_configure)
        self._cv.bind("<MouseWheel>", self._on_wheel)
        self._cv.bind("<Button-4>",   self._on_wheel)
        self._cv.bind("<Button-5>",   self._on_wheel)

        self._drag_start = None
        self._band_id    = None
        self._sel_wells  = set()

        self._cv.bind("<ButtonPress-1>",   self._on_press)
        self._cv.bind("<B1-Motion>",       self._on_drag)
        self._cv.bind("<ButtonRelease-1>", self._on_release)

        # Right-button = live brush (paint each well as cursor moves over it)
        self._brush_painted = set()   # wells painted in current brush stroke
        self._cv.bind("<ButtonPress-3>",   self._on_brush_press)
        self._cv.bind("<B3-Motion>",       self._on_brush_move)
        self._cv.bind("<ButtonRelease-3>", self._on_brush_release)

        self._rect_ids = {}
        self._text_ids = {}
        self._draw_labels()

    # ── responsive geometry ───────────────────────────────────────────────────

    def _content_w(self):
        return self._label_w + len(COLS) * self._well_w + 2 * PAD

    def _content_h(self):
        return self._label_h + len(ROWS) * self._well_h + 2 * PAD

    def _well_font(self):
        size = max(5, min(11, round(5 * min(self._scale, 2.0))))
        return ("Consolas", size)

    def _on_configure(self, event):
        """Recompute the zoom so the grid fills the available canvas area."""
        w = max(event.width, 1)
        h = max(event.height, 1)
        avail_w = w - 2 * PAD - LABEL_W
        avail_h = h - 2 * PAD - LABEL_H
        if avail_w <= 0 or avail_h <= 0:
            return
        scale = min(avail_w / (len(COLS) * WELL_W),
                    avail_h / (len(ROWS) * WELL_H))
        scale = max(self._MIN_SCALE, min(self._MAX_SCALE, scale))

        well_w  = max(8, int(round(WELL_W * scale)))
        well_h  = max(8, int(round(WELL_H * scale)))
        label_s = min(scale, 1.25)          # keep axis labels from growing too big
        label_w = max(12, int(round(LABEL_W * label_s)))
        label_h = max(12, int(round(LABEL_H * label_s)))

        grid_w = label_w + len(COLS) * well_w
        grid_h = label_h + len(ROWS) * well_h
        off_x  = max(PAD, (w - grid_w) // 2)
        off_y  = max(PAD, (h - grid_h) // 2)

        sig = (well_w, well_h, label_w, label_h, off_x, off_y)
        if sig == self._geom_sig:
            return
        self._geom_sig = sig
        self._scale   = scale
        self._well_w  = well_w
        self._well_h  = well_h
        self._label_w = label_w
        self._label_h = label_h
        self._off_x   = off_x
        self._off_y   = off_y

        self._cv.config(scrollregion=(
            0, 0,
            max(w, self._content_w()),
            max(h, self._content_h()),
        ))
        self._draw_labels()
        # Items are re-created because their coordinates changed.
        self._cv.delete("well")
        self._rect_ids.clear()
        self._text_ids.clear()
        self.redraw()

    def _well_bbox(self, row, col):
        r = ROWS.index(row)
        c = COLS.index(col)
        x1 = self._off_x + self._label_w + c * self._well_w
        y1 = self._off_y + self._label_h + r * self._well_h
        return x1, y1, x1 + self._well_w - 1, y1 + self._well_h - 1

    def _cv_to_well(self, cx, cy):
        gx = cx - self._off_x - self._label_w
        gy = cy - self._off_y - self._label_h
        if gx < 0 or gy < 0:
            return None
        c = int(gx // self._well_w)
        r = int(gy // self._well_h)
        if 0 <= r < len(ROWS) and 0 <= c < len(COLS):
            return ROWS[r] + COLS[c]
        return None

    def _wells_in_rect(self, x1, y1, x2, y2):
        lx, rx = min(x1, x2), max(x1, x2)
        ty, by = min(y1, y2), max(y1, y2)
        result = set()
        for row in ROWS:
            for col in COLS:
                wx1, wy1, wx2, wy2 = self._well_bbox(row, col)
                cx = (wx1 + wx2) // 2
                cy = (wy1 + wy2) // 2
                if lx <= cx <= rx and ty <= cy <= by:
                    result.add(row + col)
        return result

    def _canvas_xy(self, event):
        return int(self._cv.canvasx(event.x)), int(self._cv.canvasy(event.y))

    def _draw_labels(self):
        cv = self._cv
        cv.delete("axis")
        col_size = max(5, min(12, round(6 * min(self._scale, 1.6))))
        row_size = max(6, min(13, round(7 * min(self._scale, 1.6))))
        for ci, col in enumerate(COLS):
            x = self._off_x + self._label_w + ci * self._well_w + self._well_w // 2
            y = self._off_y + self._label_h // 2
            cv.create_text(x, y, text=str(int(col)),
                            font=("Consolas", col_size), fill=Theme.TEXT_DIM,
                            anchor="center", tags="axis")
        for ri, row in enumerate(ROWS):
            x = self._off_x + self._label_w // 2
            y = self._off_y + self._label_h + ri * self._well_h + self._well_h // 2
            cv.create_text(x, y, text=row,
                            font=("Consolas", row_size, "bold"),
                            fill=Theme.TEXT_DIM, anchor="center", tags="axis")

    def load_plate(self, plate_id):
        self._plate_id = plate_id
        self._rect_ids.clear()
        self._text_ids.clear()
        self._cv.delete("well")
        self.redraw()

    def redraw(self):
        if not self._plate_id:
            return
        project = self._app.project
        plate   = project.plate_by_id(self._plate_id)
        if not plate:
            return
        cv = self._cv
        for well_id in ALL_WELLS:
            row, col = well_id[0], well_id[1:]
            x1, y1, x2, y2 = self._well_bbox(row, col)
            well_data = plate["wells"].get(well_id)
            fill, fg, label = _well_appearance(well_data, project)
            if well_id in self._rect_ids:
                cv.itemconfig(self._rect_ids[well_id], fill=fill,
                               outline=Theme.BORDER)
                cv.itemconfig(self._text_ids[well_id], text=label, fill=fg)
            else:
                rid = cv.create_rectangle(
                    x1, y1, x2, y2, fill=fill,
                    outline=Theme.BORDER, width=1, tags="well")
                tid = cv.create_text(
                    (x1 + x2) // 2, (y1 + y2) // 2,
                    text=label, fill=fg, font=self._well_font(),
                    width=self._well_w - 4, anchor="center", tags="well")
                self._rect_ids[well_id] = rid
                self._text_ids[well_id] = tid

    def _set_highlight(self, wells, on):
        for wid, rid in self._rect_ids.items():
            if wid in wells and on:
                self._cv.itemconfig(rid,
                    outline="#00c8ff", width=2)
            else:
                # Reset all others to default border so no stale highlights remain.
                self._cv.itemconfig(rid, outline=Theme.BORDER, width=1)

    def _on_press(self, event):
        self._drag_start = self._canvas_xy(event)
        self._sel_wells  = set()
        if self._band_id:
            self._cv.delete(self._band_id)
            self._band_id = None

    def _on_drag(self, event):
        if not self._drag_start:
            return
        sx, sy = self._drag_start
        ex, ey = self._canvas_xy(event)
        if self._band_id:
            self._cv.delete(self._band_id)
        self._band_id = self._cv.create_rectangle(
            sx, sy, ex, ey,
            outline="#00c8ff", fill="#00c8ff11", dash=(4, 3), width=2)
        self._sel_wells = self._wells_in_rect(sx, sy, ex, ey)
        self._set_highlight(self._sel_wells, True)

    def _on_release(self, event):
        if self._band_id:
            self._cv.delete(self._band_id)
            self._band_id = None
        if self._drag_start:
            sx, sy = self._drag_start
            ex, ey = self._canvas_xy(event)
            if abs(ex - sx) < 4 and abs(ey - sy) < 4:
                well = self._cv_to_well(ex, ey)
                self._sel_wells = {well} if well else set()
            else:
                # Ensure selection uses final drag box in case _on_drag
                # wasn't called for every move on all systems.
                self._sel_wells = self._wells_in_rect(sx, sy, ex, ey)
        if self._sel_wells:
            self._app.on_wells_selected(
                frozenset(self._sel_wells), self._plate_id)
        self._drag_start = None

    # ── right-button live brush ───────────────────────────────────────────────

    def _on_brush_press(self, event):
        self._brush_painted.clear()
        cx, cy = self._canvas_xy(event)
        well = self._cv_to_well(cx, cy)
        if well and well not in self._brush_painted:
            self._brush_painted.add(well)
            self._app.on_wells_selected(frozenset({well}), self._plate_id)

    def _on_brush_move(self, event):
        cx, cy = self._canvas_xy(event)
        well = self._cv_to_well(cx, cy)
        if well and well not in self._brush_painted:
            self._brush_painted.add(well)
            self._app.on_wells_selected(frozenset({well}), self._plate_id)

    def _on_brush_release(self, event):
        self._brush_painted.clear()

    def _on_wheel(self, event):
        if event.num == 4 or event.delta > 0:
            self._cv.yview_scroll(-1, "units")
        else:
            self._cv.yview_scroll(1, "units")


# =============================================================================
#  CSV IMPORT DIALOG
# =============================================================================

class CsvImportDialog(tk.Toplevel):

    def __init__(self, parent):
        super().__init__(parent)
        self.result = None
        self.title("Import CSV Template")
        self.configure(bg=Theme.PANEL)
        self.resizable(False, False)
        self.grab_set()
        self.transient(parent)

        bar = tk.Frame(self, bg=Theme.PANEL_ALT)
        bar.pack(fill="x")
        tk.Frame(bar, bg=Theme.BORDER, height=1).pack(fill="x", side="bottom")
        tk.Label(bar, text="IMPORT CSV TEMPLATE",
                 font=Theme.mono(10, "bold"), fg=Theme.ACCENT2,
                 bg=Theme.PANEL_ALT, pady=10, padx=16).pack(side="left")

        body = tk.Frame(self, bg=Theme.PANEL)
        body.pack(fill="both", padx=20, pady=14)

        tk.Label(body, text="CSV FILE", font=Theme.mono(7),
                 fg=Theme.TEXT, bg=Theme.PANEL, anchor="w").pack(
                     fill="x", pady=(0, 3))
        fr = tk.Frame(body, bg=Theme.PANEL)
        fr.pack(fill="x", pady=(0, 12))
        self._path_var = tk.StringVar()
        ttk.Entry(fr, textvariable=self._path_var,
                   font=Theme.mono(8), width=38).pack(
                       side="left", fill="x", expand=True)
        tk.Button(fr, text="Browse...",
                   font=Theme.mono(8), fg=Theme.ACCENT, bg=Theme.PANEL,
                   activeforeground=Theme.BG, activebackground=Theme.ACCENT,
                   relief="flat", bd=1, highlightbackground=Theme.ACCENT,
                   highlightthickness=1, cursor="hand2", padx=8, pady=3,
                   command=self._browse).pack(side="left", padx=(8, 0))

        tk.Label(body,
                 text="CELL RANGE  (e.g. B3:Y18  ->  16 rows x 24 cols = 384 wells)",
                 font=Theme.mono(7), fg=Theme.TEXT, bg=Theme.PANEL,
                 anchor="w").pack(fill="x", pady=(0, 4))
        rr = tk.Frame(body, bg=Theme.PANEL)
        rr.pack(fill="x", pady=(0, 8))
        self._tl_var = tk.StringVar(value="A1")
        self._br_var = tk.StringVar(value="X16")
        for lbl, var in (("Top-left:", self._tl_var),
                         ("Bottom-right:", self._br_var)):
            tk.Label(rr, text=lbl, font=Theme.mono(8),
                      fg=Theme.TEXT_DIM, bg=Theme.PANEL).pack(side="left")
            ttk.Entry(rr, textvariable=var, font=Theme.mono(9),
                       width=6).pack(side="left", padx=(4, 14))

        self._err = tk.Label(body, text="", font=Theme.mono(7),
                              fg=Theme.WARN, bg=Theme.PANEL, anchor="w")
        self._err.pack(fill="x", pady=(0, 4))

        tk.Frame(body, bg=Theme.BORDER, height=1).pack(fill="x", pady=(2, 10))
        btns = tk.Frame(body, bg=Theme.PANEL)
        btns.pack(fill="x")
        StyledButton(btns, text="IMPORT", command=self._confirm,
                     accent=Theme.ACCENT2, width=12).pack(
                         side="left", padx=(0, 8))
        StyledButton(btns, text="CANCEL", command=self.destroy,
                     accent=Theme.TEXT_DIM, width=10).pack(side="left")

        _center_on(self, parent)

    def _browse(self):
        p = filedialog.askopenfilename(
            parent=self, title="Select CSV template",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if p:
            self._path_var.set(p)

    def _confirm(self):
        path = self._path_var.get().strip()
        tl   = self._tl_var.get().strip().upper()
        br   = self._br_var.get().strip().upper()
        if not path or not Path(path).exists():
            self._err.config(text="Please select a valid CSV file.")
            return
        if not tl or not br:
            self._err.config(text="Enter both cell addresses.")
            return
        self.result = {"path": path, "top_left": tl, "bottom_right": br}
        self.destroy()


# =============================================================================
#  MASTER MIX PANEL
# =============================================================================

class MasterMixPanel(tk.Frame):

    _COLS = [
        ("Gene",     12, "w"),
        ("Wells",     5, "center"),
        ("Rxns",      5, "center"),
        ("SyBr uL",   7, "center"),
        ("Fwd uL",    6, "center"),
        ("Rev uL",    6, "center"),
        ("H2O uL",    6, "center"),
        ("Total uL",  7, "center"),
    ]

    def __init__(self, parent, app, on_collapse=None, **kw):
        super().__init__(parent, bg=Theme.PANEL,
                          highlightbackground=Theme.BORDER,
                          highlightthickness=1, **kw)
        self._app = app
        self._on_collapse = on_collapse

        hdr = tk.Frame(self, bg=Theme.PANEL_ALT)
        hdr.pack(fill="x")
        tk.Frame(hdr, bg=Theme.BORDER, height=1).pack(fill="x", side="bottom")
        tk.Label(hdr, text="MASTER MIX CALCULATOR",
                 font=Theme.mono(8, "bold"), fg=Theme.ACCENT2,
                 bg=Theme.PANEL_ALT, pady=6, padx=10).pack(side="left")
        if on_collapse is not None:
            tk.Button(hdr, text="»", command=on_collapse,
                       font=Theme.mono(9, "bold"), fg=Theme.TEXT_DIM,
                       bg=Theme.PANEL_ALT, activeforeground=Theme.BG,
                       activebackground=Theme.ACCENT2, relief="flat", bd=0,
                       cursor="hand2", padx=6, pady=2).pack(
                           side="right", padx=(0, 6), pady=4)
        tk.Button(hdr, text="RECALC",
                   font=Theme.mono(7), fg=Theme.ACCENT2, bg=Theme.PANEL_ALT,
                   activeforeground=Theme.BG, activebackground=Theme.ACCENT2,
                   relief="flat", bd=1, highlightbackground=Theme.ACCENT2,
                   highlightthickness=1, cursor="hand2", padx=6, pady=2,
                   command=self.refresh).pack(side="right", padx=(0, 6), pady=4)

        style = ttk.Style()
        style.configure("MM.Treeview",
            background=Theme.PANEL, fieldbackground=Theme.PANEL,
            foreground=Theme.TEXT, rowheight=22, font=Theme.mono(8))
        style.configure("MM.Treeview.Heading",
            background=Theme.PANEL_ALT, foreground=Theme.TEXT_DIM,
            font=Theme.mono(7, "bold"), relief="flat")
        style.map("MM.Treeview",
            background=[("selected", "#2a4a7a")],
            foreground=[("selected", Theme.ACCENT2)])
        style.layout("MM.Treeview",
            [("MM.Treeview.treearea", {"sticky": "nswe"})])

        col_ids = [c[0] for c in self._COLS]
        self._tree = ttk.Treeview(self, columns=col_ids, show="headings",
                                   style="MM.Treeview", height=10)
        for cid, w, anchor in self._COLS:
            self._tree.heading(cid, text=cid)
            self._tree.column(cid, width=w * 8, minwidth=28, anchor=anchor)
        self._tree.pack(fill="both", expand=True, padx=2, pady=2)
        self._tree.tag_configure("even", background=Theme.PANEL)
        self._tree.tag_configure("odd",  background=Theme.PANEL_ALT)
        self._tree.tag_configure("warn", foreground=Theme.WARN)

    def refresh(self):
        self._tree.delete(*self._tree.get_children())
        try:
            from primer_database_db import PrimerDB
            pdb = PrimerDB()
        except Exception:
            pdb = None
        rows = self._app.project.calculate_master_mix(pdb)
        for i, r in enumerate(rows):
            tag = "warn" if r["note"] else ("even" if i % 2 == 0 else "odd")
            self._tree.insert("", "end", tags=(tag,), values=(
                r["gene"], r["total_wells"], r["n_reactions"],
                f"{r['sybr_uL']:.2f}", f"{r['fwd_uL']:.2f}",
                f"{r['rev_uL']:.2f}", f"{r['water_uL']:.2f}",
                f"{r['total_uL']:.2f}",
            ))
        if not rows:
            self._tree.insert("", "end",
                               values=("-- assign genes to wells --",
                                       *[""] * 7))


# =============================================================================
#  PLATE EXPORTER
# =============================================================================

class PlateExporter:
    W = 46; H = 44; LBL_W = 32; LBL_H = 26; MARG = 48; LEG_W = 200; DPI = 150

    @classmethod
    def export(cls, plate, project, out_path):
        if HAS_PILLOW:
            return cls._png(plate, project, out_path.with_suffix(".png"))
        return cls._eps(plate, project, out_path.with_suffix(".eps"))

    @classmethod
    def _png(cls, plate, project, out):
        W, H = cls.W, cls.H
        LW, LH, M, LGW = cls.LBL_W, cls.LBL_H, cls.MARG, cls.LEG_W
        img_w = M + LW + len(COLS) * W + LGW + M
        img_h = M + LH + len(ROWS) * H + M
        img  = Image.new("RGB", (img_w, img_h), "white")
        draw = ImageDraw.Draw(img)
        f_sm, f_md, f_bd = cls._fonts(8, 9, 11)

        for ci, col in enumerate(COLS):
            draw.text((M + LW + ci * W + W // 2, M + LH // 2),
                       str(int(col)), fill="black", font=f_sm, anchor="mm")
        for ri, row in enumerate(ROWS):
            draw.text((M + LW // 2, M + LH + ri * H + H // 2),
                       row, fill="black", font=f_bd, anchor="mm")

        used_genes = {}
        for ri, row in enumerate(ROWS):
            for ci, col in enumerate(COLS):
                well_id   = row + col
                well_data = plate["wells"].get(well_id)
                x1 = M + LW + ci * W; y1 = M + LH + ri * H
                x2, y2 = x1 + W - 1, y1 + H - 1
                if well_data and well_data.get("blank"):
                    fill = BLANK_COLOR; lines = ["BLK"]; tc = "black"
                elif well_data and well_data.get("gene"):
                    gene = well_data["gene"]
                    fill = project.color_for_gene(gene)
                    used_genes[gene] = fill
                    cond = well_data.get("condition", "")
                    lines = [cond] if cond else []; tc = "black"
                elif well_data and well_data.get("condition"):
                    fill = "#ddeef8"; lines = [well_data["condition"]]; tc = "black"
                else:
                    fill = "#f2f2f2"; lines = []; tc = "black"
                draw.rectangle([x1, y1, x2, y2], fill=fill,
                                outline="#cccccc", width=1)
                if lines:
                    max_w = W - 6
                    wrapped = []
                    for li, line in enumerate(lines):
                        font = f_md if li == 0 else f_sm
                        wrapped += [(p, font)
                                    for p in cls._wrap_text(draw, line,
                                                            font, max_w)]
                    lh_e = 11
                    max_n = max(1, (H - 6) // lh_e)
                    if len(wrapped) > max_n:
                        wrapped = wrapped[:max_n]
                        t, ft = wrapped[-1]
                        wrapped[-1] = (t[:-1] + "…" if len(t) > 1 else "…", ft)
                    total_h = len(wrapped) * lh_e
                    sy = (y1 + y2) // 2 - total_h // 2 + lh_e // 2
                    for li, (txt, ft) in enumerate(wrapped):
                        draw.text(((x1 + x2) // 2, sy + li * lh_e), txt,
                                   fill=tc, font=ft, anchor="mm")

        lx = M + LW + len(COLS) * W + 20; ly = M + LH
        draw.text((lx, ly - 18), "LEGEND", fill="black",
                   font=f_bd, anchor="lm")
        for gene, color in sorted(used_genes.items()):
            draw.rectangle([lx, ly, lx + 20, ly + 20],
                            fill=color, outline="#cccccc", width=1)
            draw.text((lx + 28, ly + 10), gene, fill="black",
                       font=f_md, anchor="lm")
            ly += 28
        if any(w.get("blank") for w in plate["wells"].values()):
            draw.rectangle([lx, ly, lx + 20, ly + 20],
                            fill=BLANK_COLOR, outline="#cccccc", width=1)
            draw.text((lx + 28, ly + 10), "BLANK", fill="black",
                       font=f_md, anchor="lm")
        draw.text((M, M // 2), plate["name"], fill="black",
                   font=f_bd, anchor="lm")
        img.save(out, dpi=(cls.DPI, cls.DPI))
        return out

    @staticmethod
    def _wrap_text(draw, text, font, max_w):
        """Greedy word wrap that also breaks over-long single words."""
        text = " ".join(str(text).split())
        if not text:
            return []

        def fits(s):
            try:
                return draw.textlength(s, font=font) <= max_w
            except AttributeError:
                return font.getsize(s)[0] <= max_w

        if fits(text):
            return [text]
        out, cur = [], ""
        for word in text.split():
            trial = word if not cur else cur + " " + word
            if fits(trial):
                cur = trial
                continue
            if cur:
                out.append(cur); cur = ""
            if fits(word):
                cur = word
                continue
            buf = ""
            for ch in word:
                if fits(buf + ch):
                    buf += ch
                else:
                    if buf:
                        out.append(buf)
                    buf = ch
            cur = buf
        if cur:
            out.append(cur)
        return out

    @staticmethod
    def _fonts(sm, md, bd):
        import os as _os, sys as _sys
        cands = ["consolab.ttf", "consola.ttf",
                 "DejaVuSansMono-Bold.ttf", "DejaVuSansMono.ttf",
                 "arial.ttf", "Arial.ttf"]
        if _sys.platform == "win32":
            wf = Path(_os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
            cands = [str(wf / c) for c in cands] + cands
        for fname in cands:
            try:
                return (ImageFont.truetype(fname, sm),
                        ImageFont.truetype(fname, md),
                        ImageFont.truetype(fname, bd))
            except Exception:
                pass
        d = ImageFont.load_default()
        return d, d, d

    @classmethod
    def _eps(cls, plate, project, out):
        W, H = cls.W, cls.H
        LW, LH, M = cls.LBL_W, cls.LBL_H, cls.MARG
        iw = M + LW + len(COLS) * W + cls.LEG_W + M
        ih = M + LH + len(ROWS) * H + M
        def h2r(h):
            h = h.lstrip("#")
            return tuple(int(h[i:i+2], 16) / 255 for i in (0, 2, 4))
        ps = ["%!PS-Adobe-3.0 EPSF-3.0",
              f"%%BoundingBox: 0 0 {iw} {ih}",
              "1 1 1 setrgbcolor", f"0 0 {iw} {ih} rectfill"]
        for ri, row in enumerate(ROWS):
            for ci, col in enumerate(COLS):
                wid  = row + col; data = plate["wells"].get(wid)
                x1   = M + LW + ci * W; y1 = M + LH + ri * H
                color = (BLANK_COLOR if data and data.get("blank")
                         else project.color_for_gene(data["gene"])
                              if data and data.get("gene")
                         else "#ddeef8" if data and data.get("condition")
                         else "#f2f2f2")
                r, g, b = h2r(color)
                ey = ih - (y1 + H)
                ps += [f"{r:.3f} {g:.3f} {b:.3f} setrgbcolor",
                       f"newpath {x1} {ey} {W} {H} rectfill",
                       "0.8 0.8 0.8 setrgbcolor",
                       f"newpath {x1} {ey} {W} {H} rectstroke"]
        ps.append("%%EOF")
        out.write_text("\n".join(ps), encoding="utf-8")
        return out


# =============================================================================
#  UTILITY
# =============================================================================

def _center_on(win, parent):
    win.update_idletasks()
    px = parent.winfo_rootx() + parent.winfo_width()  // 2
    py = parent.winfo_rooty() + parent.winfo_height() // 2
    win.geometry(f"+{px - win.winfo_width()//2}+{py - win.winfo_height()//2}")


# =============================================================================
#  MAIN APPLICATION
# =============================================================================

class PlannerApp:

    _UNDO_MAX = 60

    def __init__(self, root):
        self.root    = root
        self.project = PlannerProject()
        self._current_plate_id = None
        self._undo_stack       = []
        self._dirty            = False
        # paint_mode: None | {"type": "gene",      "value": primer_id_str}
        #                   | {"type": "condition", "value": cond_str}
        #                   | {"type": "blank"}
        self._paint_mode    = None
        self._gene_row_btns = {}   # primer_id -> SELECT button widget
        self._cond_row_btns = {}   # cond_str  -> SELECT button widget

        apply_theme(root, title="384-Well Plate Planner — qPCR Planning",
                    width=1480, height=860)

        Header(root,
               subtitle="Planning Module — 384-Well Plate Planner",
               badge="Planning", badge_color=Theme.ACCENT,
               on_back=self._on_close).pack(fill="x")

        self.status = StatusBar(
            root, left_text="QPCR_PLANNER_384.PY  //  PLANNING MODULE")
        self.status.pack(fill="x", side="bottom")

        self._build_toolbar(root)

        body = tk.Frame(root, bg=Theme.BG)
        body.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        self._build_sidebar(body)
        self._build_center(body)
        self._build_right(body)

        root.bind_all("<Control-z>", lambda e: self._undo())
        root.bind_all("<Control-Z>", lambda e: self._undo())
        root.bind_all("<Control-s>", lambda e: self._on_save())
        root.bind_all("<Control-S>", lambda e: self._on_save())
        root.bind_all("<Control-m>", lambda e: self._toggle_mm())
        root.bind_all("<Control-M>", lambda e: self._toggle_mm())

        if self.project.plates:
            self._switch_plate(self.project.plates[0]["id"])
        self._update_title()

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

        btn("NEW",        self._on_new)
        btn("OPEN",       self._on_open)
        btn("RECENT",     self._on_recent)
        btn("SAVE",       self._on_save)
        sep()
        btn("IMPORT CSV", self._on_import_csv, Theme.ACCENT2)
        btn("EXPORT ALL", self._on_export,     Theme.ACCENT2)

    # ── sidebar ───────────────────────────────────────────────────────────────

    def _build_sidebar(self, parent):
        sb_outer = tk.Frame(parent, bg=Theme.PANEL,
                             highlightbackground=Theme.BORDER,
                             highlightthickness=1, width=230)
        sb_outer.pack(side="left", fill="y", padx=(0, 6))
        sb_outer.pack_propagate(False)

        # paint mode indicator pinned at bottom
        mode_footer = tk.Frame(sb_outer, bg=Theme.PANEL_ALT)
        mode_footer.pack(side="bottom", fill="x")
        tk.Frame(mode_footer, bg=Theme.BORDER, height=1).pack(fill="x")
        self._mode_lbl = tk.Label(
            mode_footer, text="--- no paint mode ---",
            font=Theme.mono(8, "bold"), fg=Theme.TEXT_DIM,
            bg=Theme.PANEL_ALT, anchor="w", padx=10, pady=6)
        self._mode_lbl.pack(fill="x")

        # scrollable inner frame
        sb_scroll = tk.Frame(sb_outer, bg=Theme.PANEL)
        sb_scroll.pack(side="top", fill="both", expand=True)
        sb_vs = tk.Scrollbar(sb_scroll, orient="vertical",
                              bg=Theme.PANEL, troughcolor=Theme.BG)
        sb_vs.pack(side="right", fill="y")
        sb_cv = tk.Canvas(sb_scroll, bg=Theme.PANEL,
                           highlightthickness=0, bd=0,
                           yscrollcommand=sb_vs.set)
        sb_cv.pack(side="left", fill="both", expand=True)
        sb_vs.config(command=sb_cv.yview)
        sb = tk.Frame(sb_cv, bg=Theme.PANEL)
        _win = sb_cv.create_window((0, 0), window=sb, anchor="nw")
        sb.bind("<Configure>",
                lambda e: sb_cv.configure(scrollregion=sb_cv.bbox("all")))
        sb_cv.bind("<Configure>",
                   lambda e: sb_cv.itemconfig(_win, width=e.width))

        def _sbw(ev):
            sb_cv.yview_scroll(
                -1 if (ev.num == 4 or ev.delta > 0) else 1, "units")
        for w in (sb_cv, sb):
            w.bind("<MouseWheel>", _sbw)
            w.bind("<Button-4>",   _sbw)
            w.bind("<Button-5>",   _sbw)

        # PLATES
        self._section_hdr(sb, "PLATES", Theme.ACCENT)
        pr = tk.Frame(sb, bg=Theme.PANEL)
        pr.pack(fill="x", padx=6, pady=(4, 2))
        self._mini_btn(pr, "+ ADD",  self._add_plate,
                       Theme.ACCENT).pack(side="left", padx=(0, 4))
        self._mini_btn(pr, "RENAME", self._rename_plate,
                       Theme.ACCENT).pack(side="left", padx=(0, 4))
        self._mini_btn(pr, "X",      self._delete_plate,
                       Theme.WARN).pack(side="left")
        self._plate_lb = tk.Listbox(
            sb, bg=Theme.PANEL, fg=Theme.TEXT,
            selectbackground="#2a4a7a", selectforeground=Theme.ACCENT,
            font=Theme.mono(9), highlightthickness=0,
            relief="flat", height=4, activestyle="none")
        self._plate_lb.pack(fill="x", padx=6, pady=(0, 4))
        self._plate_lb.bind("<<ListboxSelect>>", self._on_plate_select)

        # GENES
        tk.Frame(sb, bg=Theme.BORDER, height=1).pack(fill="x", pady=(2, 0))
        self._section_hdr(sb, "GENES  (SELECT to paint)", Theme.ACCENT)
        ghr = tk.Frame(sb, bg=Theme.PANEL)
        ghr.pack(fill="x", padx=6, pady=(2, 2))
        self._mini_btn(ghr, "REFRESH", self._refresh_genes,
                       Theme.ACCENT).pack(side="left")
        self._gene_filter_var = tk.StringVar()
        self._gene_filter_var.trace_add("write", lambda *_: self._refresh_genes())
        ff = tk.Frame(sb, bg=Theme.PANEL)
        ff.pack(fill="x", padx=6, pady=(0, 4))
        tk.Label(ff, text="Filter:", font=Theme.mono(8),
                  fg=Theme.TEXT_DIM, bg=Theme.PANEL).pack(side="left")
        ttk.Entry(ff, textvariable=self._gene_filter_var,
                   font=Theme.mono(8)).pack(
                       side="left", fill="x", expand=True, padx=(3, 0))
        self._gene_rows_frame = tk.Frame(sb, bg=Theme.PANEL)
        self._gene_rows_frame.pack(fill="x", padx=4, pady=(0, 4))

        # CONDITIONS
        tk.Frame(sb, bg=Theme.BORDER, height=1).pack(fill="x", pady=(2, 0))
        self._section_hdr(sb, "CONDITIONS  (SELECT to paint)", Theme.ACCENT)
        cr = tk.Frame(sb, bg=Theme.PANEL)
        cr.pack(fill="x", padx=6, pady=(4, 2))
        self._mini_btn(cr, "+ ADD",  self._add_condition,
                       Theme.ACCENT).pack(side="left", padx=(0, 4))
        self._mini_btn(cr, "RENAME", self._rename_condition,
                       Theme.ACCENT).pack(side="left", padx=(0, 4))
        self._mini_btn(cr, "X",      self._delete_condition,
                       Theme.WARN).pack(side="left")
        self._cond_rows_frame = tk.Frame(sb, bg=Theme.PANEL)
        self._cond_rows_frame.pack(fill="x", padx=4, pady=(4, 4))

        # BLANK WELLS + ERASE
        tk.Frame(sb, bg=Theme.BORDER, height=1).pack(fill="x", pady=(2, 0))
        self._section_hdr(sb, "BLANK / ERASE", Theme.WARN)
        bf = tk.Frame(sb, bg=Theme.PANEL)
        bf.pack(fill="x", padx=6, pady=(4, 2))
        self._blank_btn = tk.Button(
            bf, text="[ ] BLANK MODE",
            command=self._toggle_blank_mode,
            font=Theme.mono(8, "bold"),
            fg=Theme.WARN, bg=Theme.PANEL,
            activeforeground=Theme.BG, activebackground=Theme.WARN,
            relief="flat", bd=1,
            highlightbackground=Theme.WARN, highlightthickness=1,
            cursor="hand2", padx=8, pady=5)
        self._blank_btn.pack(fill="x", pady=(0, 4))
        self._erase_btn = tk.Button(
            bf, text="[ ] ERASE MODE",
            command=self._toggle_erase_mode,
            font=Theme.mono(8, "bold"),
            fg="#ff6060", bg=Theme.PANEL,
            activeforeground=Theme.BG, activebackground="#ff6060",
            relief="flat", bd=1,
            highlightbackground="#ff6060", highlightthickness=1,
            cursor="hand2", padx=8, pady=5)
        self._erase_btn.pack(fill="x")
        tk.Label(bf, text="right-drag = live brush in any mode",
                  font=Theme.mono(6), fg=Theme.TEXT_DIM,
                  bg=Theme.PANEL, anchor="w").pack(fill="x", pady=(4, 0))

        # UNDO
        tk.Frame(sb, bg=Theme.BORDER, height=1).pack(fill="x", pady=(2, 0))
        uf = tk.Frame(sb, bg=Theme.PANEL)
        uf.pack(fill="x", padx=6, pady=8)
        self._btn_undo = tk.Button(
            uf, text="UNDO  (Ctrl+Z)", command=self._undo,
            font=Theme.mono(8, "bold"),
            fg=Theme.TEXT_DIM, bg=Theme.PANEL,
            activeforeground=Theme.BG, activebackground=Theme.ACCENT,
            relief="flat", bd=1,
            highlightbackground=Theme.BORDER, highlightthickness=1,
            cursor="hand2", padx=8, pady=5, state="disabled")
        self._btn_undo.pack(fill="x")
        self._undo_lbl = tk.Label(
            uf, text="", font=Theme.mono(6),
            fg=Theme.TEXT_DIM, bg=Theme.PANEL, anchor="center")
        self._undo_lbl.pack(fill="x", pady=(3, 0))

        self._refresh_sidebar()

    @staticmethod
    def _section_hdr(parent, text, color):
        f = tk.Frame(parent, bg=Theme.PANEL_ALT)
        f.pack(fill="x", pady=(4, 2))
        tk.Label(f, text=text, font=Theme.mono(7, "bold"),
                  fg=color, bg=Theme.PANEL_ALT,
                  pady=3, padx=8, anchor="w").pack(fill="x")

    @staticmethod
    def _mini_btn(parent, text, cmd, accent):
        return tk.Button(
            parent, text=text, command=cmd,
            font=Theme.mono(7, "bold"),
            fg=accent, bg=Theme.PANEL,
            activeforeground=Theme.BG, activebackground=accent,
            relief="flat", bd=1,
            highlightbackground=accent, highlightthickness=1,
            cursor="hand2", padx=5, pady=2)

    # ── sidebar refresh ───────────────────────────────────────────────────────

    def _refresh_sidebar(self):
        sel = None
        self._plate_lb.delete(0, "end")
        for i, p in enumerate(self.project.plates):
            self._plate_lb.insert("end", p["name"])
            if p["id"] == self._current_plate_id:
                sel = i
        if sel is not None:
            self._plate_lb.selection_set(sel)
        self._refresh_genes()
        self._refresh_conditions_panel()
        n = len(self._undo_stack)
        if n:
            self._btn_undo.config(state="normal", fg=Theme.ACCENT,
                                   highlightbackground=Theme.ACCENT)
            self._undo_lbl.config(
                text=f"{n} step{'s' if n > 1 else ''} available")
        else:
            self._btn_undo.config(state="disabled", fg=Theme.TEXT_DIM,
                                   highlightbackground=Theme.BORDER)
            self._undo_lbl.config(text="")

    # ── gene rows ─────────────────────────────────────────────────────────────

    def _refresh_genes(self):
        for w in self._gene_rows_frame.winfo_children():
            w.destroy()
        self._gene_row_btns.clear()
        q = getattr(self, "_gene_filter_var", None)
        q = q.get().strip().lower() if q else ""
        all_entries = _load_primer_entries()
        entries = (
            [e for e in all_entries
             if q in (e.get("id",   "") or "").lower()
             or q in (e.get("gene", "") or "").lower()]
            if q else all_entries)
        if not entries:
            hint = ('no match for "' + q + '"') if q else "no primers in DB"
            tk.Label(self._gene_rows_frame, text=hint,
                      font=Theme.mono(7), fg=Theme.TEXT_DIM,
                      bg=Theme.PANEL, anchor="w").pack(
                          fill="x", padx=4, pady=2)
            return
        for e in entries:
            self._build_gene_row(e)

    def _build_gene_row(self, entry):
        pid   = _gene_key(entry)
        color = self.project.color_for_gene(pid)
        row   = tk.Frame(self._gene_rows_frame, bg=Theme.PANEL)
        row.pack(fill="x", pady=1)
        tk.Label(row, bg=color, width=2,
                  relief="flat").pack(side="left", padx=(2, 5))
        tk.Label(row, text=_gene_display(entry),
                  font=Theme.mono(7), fg=Theme.TEXT,
                  bg=Theme.PANEL, anchor="w").pack(
                      side="left", fill="x", expand=True)
        is_on = (self._paint_mode is not None
                 and self._paint_mode.get("type") == "gene"
                 and self._paint_mode.get("value") == pid)
        btn = tk.Button(
            row, text="[ON]" if is_on else "SELECT",
            font=Theme.mono(6, "bold"),
            fg=Theme.BG if is_on else color,
            bg=color    if is_on else Theme.PANEL,
            activeforeground=Theme.BG, activebackground=color,
            relief="flat", bd=1,
            highlightbackground=color, highlightthickness=1,
            cursor="hand2", padx=4, pady=1,
            command=lambda p=pid: self._activate_gene(p))
        btn.pack(side="right", padx=(4, 2))
        self._gene_row_btns[pid] = btn

    def _activate_gene(self, pid):
        if (self._paint_mode
                and self._paint_mode.get("type") == "gene"
                and self._paint_mode.get("value") == pid):
            self._set_paint_mode(None)
        else:
            self._set_paint_mode({"type": "gene", "value": pid})

    # ── condition rows ────────────────────────────────────────────────────────

    def _refresh_conditions_panel(self):
        for w in self._cond_rows_frame.winfo_children():
            w.destroy()
        self._cond_row_btns.clear()
        if not self.project.conditions:
            tk.Label(self._cond_rows_frame, text="no conditions yet",
                      font=Theme.mono(7), fg=Theme.TEXT_DIM,
                      bg=Theme.PANEL, anchor="w").pack(
                          fill="x", padx=4, pady=2)
            return
        for cond in self.project.conditions:
            self._build_cond_row(cond)

    def _build_cond_row(self, cond):
        C   = Theme.ACCENT2
        row = tk.Frame(self._cond_rows_frame, bg=Theme.PANEL)
        row.pack(fill="x", pady=1)
        tk.Label(row, text="*", font=Theme.mono(8), fg=C,
                  bg=Theme.PANEL).pack(side="left", padx=(2, 4))
        tk.Label(row, text=cond, font=Theme.mono(8), fg=Theme.TEXT,
                  bg=Theme.PANEL, anchor="w").pack(
                      side="left", fill="x", expand=True)
        is_on = (self._paint_mode is not None
                 and self._paint_mode.get("type") == "condition"
                 and self._paint_mode.get("value") == cond)
        btn = tk.Button(
            row, text="[ON]" if is_on else "SELECT",
            font=Theme.mono(6, "bold"),
            fg=Theme.BG if is_on else C,
            bg=C        if is_on else Theme.PANEL,
            activeforeground=Theme.BG, activebackground=C,
            relief="flat", bd=1,
            highlightbackground=C, highlightthickness=1,
            cursor="hand2", padx=4, pady=1,
            command=lambda c=cond: self._activate_condition(c))
        btn.pack(side="right", padx=(4, 2))
        self._cond_row_btns[cond] = btn

    def _activate_condition(self, cond):
        if (self._paint_mode
                and self._paint_mode.get("type") == "condition"
                and self._paint_mode.get("value") == cond):
            self._set_paint_mode(None)
        else:
            self._set_paint_mode({"type": "condition", "value": cond})

    # ── paint mode ────────────────────────────────────────────────────────────

    def _set_paint_mode(self, mode):
        self._paint_mode = mode
        v = mode.get("value", "") if mode else ""
        ERASE_C = "#ff6060"
        # Reset all toggle buttons to off state first
        if hasattr(self, "_blank_btn"):
            self._blank_btn.config(text="[ ] BLANK MODE",
                                    fg=Theme.WARN, bg=Theme.PANEL,
                                    highlightbackground=Theme.WARN)
        if hasattr(self, "_erase_btn"):
            self._erase_btn.config(text="[ ] ERASE MODE",
                                    fg=ERASE_C, bg=Theme.PANEL,
                                    highlightbackground=ERASE_C)
        if mode is None:
            self._mode_lbl.config(text="--- no paint mode ---",
                                   fg=Theme.TEXT_DIM)
        elif mode["type"] == "gene":
            color = self.project.color_for_gene(v)
            self._mode_lbl.config(text="[PAINT] GENE: " + v, fg=color)
        elif mode["type"] == "condition":
            self._mode_lbl.config(text="[PAINT] COND: " + v,
                                   fg=Theme.ACCENT2)
        elif mode["type"] == "blank":
            self._mode_lbl.config(text="[PAINT] BLANK MODE", fg=Theme.WARN)
            if hasattr(self, "_blank_btn"):
                self._blank_btn.config(text="[ON] BLANK MODE",
                                        fg=Theme.BG, bg=Theme.WARN,
                                        highlightbackground=Theme.WARN)
        elif mode["type"] == "erase":
            self._mode_lbl.config(text="[ERASE] CLEAR WELLS", fg=ERASE_C)
            if hasattr(self, "_erase_btn"):
                self._erase_btn.config(text="[ON] ERASE MODE",
                                        fg=Theme.BG, bg=ERASE_C,
                                        highlightbackground=ERASE_C)
        if hasattr(self, "_gene_rows_frame"):
            self._refresh_genes()
        if hasattr(self, "_cond_rows_frame"):
            self._refresh_conditions_panel()

    def _toggle_blank_mode(self):
        if self._paint_mode and self._paint_mode.get("type") == "blank":
            self._set_paint_mode(None)
        else:
            self._set_paint_mode({"type": "blank"})

    def _toggle_erase_mode(self):
        if self._paint_mode and self._paint_mode.get("type") == "erase":
            self._set_paint_mode(None)
        else:
            self._set_paint_mode({"type": "erase"})

    # ── center + right ────────────────────────────────────────────────────────

    def _build_center(self, parent):
        frame = tk.Frame(parent, bg=Theme.BG)
        frame.pack(side="left", fill="both", expand=True)
        self._plate_name_lbl = tk.Label(
            frame, text="",
            font=Theme.mono(10, "bold"), fg=Theme.ACCENT,
            bg=Theme.BG, anchor="w")
        self._plate_name_lbl.pack(fill="x", padx=4, pady=(4, 2))
        self._plate_canvas = PlateCanvas(frame, self)
        self._plate_canvas.pack(fill="both", expand=True)

    def _build_right(self, parent):
        holder = tk.Frame(parent, bg=Theme.BG)
        holder.pack(side="right", fill="y")

        self._mm_panel = MasterMixPanel(
            holder, self, width=440, on_collapse=self._toggle_mm)
        self._mm_panel.pack(side="left", fill="y")
        self._mm_panel.pack_propagate(False)
        self._mm_open = True

        # Slim always-visible rail: doubles as collapse / expand handle.
        rail = tk.Frame(holder, bg=Theme.PANEL_ALT, width=26,
                        highlightbackground=Theme.BORDER,
                        highlightthickness=1, cursor="hand2")
        rail.pack(side="left", fill="y")
        rail.pack_propagate(False)
        self._mm_rail = rail

        cv = tk.Canvas(rail, bg=Theme.PANEL_ALT, highlightthickness=0,
                       bd=0, width=24, cursor="hand2")
        cv.pack(fill="both", expand=True)
        self._mm_rail_cv = cv
        self._mm_arrow_id = cv.create_text(
            13, 18, text="»", font=Theme.mono(10, "bold"),
            fill=Theme.ACCENT2, anchor="center")
        self._mm_rail_lbl = cv.create_text(
            13, 42, text="MASTER MIX", font=Theme.mono(7, "bold"),
            fill=Theme.TEXT_DIM, angle=270, anchor="w")
        for w in (rail, cv):
            w.bind("<Button-1>", lambda _e: self._toggle_mm())

    def _toggle_mm(self):
        if self._mm_open:
            self._mm_panel.pack_forget()
            self._mm_open = False
            self._mm_rail_cv.itemconfig(self._mm_arrow_id, text="«")
            self._mm_rail_cv.itemconfig(self._mm_rail_lbl,
                                         fill=Theme.ACCENT2)
        else:
            self._mm_panel.pack(side="left", fill="y",
                                 before=self._mm_rail)
            self._mm_open = True
            self._mm_rail_cv.itemconfig(self._mm_arrow_id, text="»")
            self._mm_rail_cv.itemconfig(self._mm_rail_lbl,
                                         fill=Theme.TEXT_DIM)

    # ── plate switching + undo ────────────────────────────────────────────────

    def _switch_plate(self, plate_id):
        self._current_plate_id = plate_id
        self._undo_stack.clear()
        plate = self.project.plate_by_id(plate_id)
        if plate:
            self._plate_name_lbl.config(text=plate["name"])
        self._plate_canvas.load_plate(plate_id)
        self._refresh_sidebar()
        self._update_well_count()

    def _push_undo(self):
        plate = self.project.plate_by_id(self._current_plate_id)
        if plate:
            self._undo_stack.append(copy.deepcopy(plate["wells"]))
            if len(self._undo_stack) > self._UNDO_MAX:
                self._undo_stack.pop(0)
        self._dirty = True
        self._refresh_sidebar()

    def _undo(self):
        if not self._undo_stack:
            return
        plate = self.project.plate_by_id(self._current_plate_id)
        if plate:
            plate["wells"] = self._undo_stack.pop()
            self._plate_canvas.redraw()
            self._mm_panel.refresh()
            self._update_well_count()
        self._refresh_sidebar()

    # ── painting ──────────────────────────────────────────────────────────────

    def on_wells_selected(self, wells, plate_id):
        """Called by PlateCanvas on drag-release. Applies active paint mode."""
        if not wells:
            return
        mode = self._paint_mode
        if mode is None:
            flash_message(self.root,
                          "SELECT a gene or condition in the sidebar first",
                          color=Theme.WARN)
            self._plate_canvas._set_highlight(wells, False)
            return
        self._push_undo()
        plate = self.project.plate_by_id(plate_id)
        for w in wells:
            existing = (plate["wells"].get(w) or {}) if plate else {}
            if mode["type"] == "erase":
                self.project.set_well(plate_id, w)   # clear
            elif mode["type"] == "blank":
                self.project.set_well(plate_id, w, blank=True)
            elif mode["type"] == "gene":
                self.project.set_well(plate_id, w,
                                       gene=mode["value"],
                                       condition=existing.get("condition", ""),
                                       blank=False)
            elif mode["type"] == "condition":
                self.project.set_well(plate_id, w,
                                       gene=existing.get("gene", ""),
                                       condition=mode["value"],
                                       blank=False)
        self._plate_canvas._set_highlight(wells, False)
        self._plate_canvas.redraw()
        self._mm_panel.refresh()
        self._update_well_count()

    def _update_well_count(self):
        plate = self.project.plate_by_id(self._current_plate_id)
        if not plate:
            return
        n = len(plate["wells"])
        self.status.set_right(f"{n} / 384 WELLS OCCUPIED", Theme.ACCENT)
        self.status.set_dot(Theme.ACCENT2 if n > 0 else Theme.TEXT_DIM)

    # ── sidebar actions ───────────────────────────────────────────────────────

    def _on_plate_select(self, _=None):
        sel = self._plate_lb.curselection()
        if not sel:
            return
        pid = self.project.plates[sel[0]]["id"]
        if pid != self._current_plate_id:
            self._switch_plate(pid)

    def _add_plate(self):
        name = simpledialog.askstring(
            "Add Plate", "Plate name:",
            initialvalue=f"Plate {len(self.project.plates)+1}",
            parent=self.root)
        if not name:
            return
        plate = self.project.add_plate(name)
        self._dirty = True
        self._refresh_sidebar()
        self._switch_plate(plate["id"])

    def _rename_plate(self):
        plate = self.project.plate_by_id(self._current_plate_id)
        if not plate:
            return
        name = simpledialog.askstring(
            "Rename Plate", "New name:",
            initialvalue=plate["name"], parent=self.root)
        if name:
            self.project.rename_plate(self._current_plate_id, name)
            self._plate_name_lbl.config(text=plate["name"])
            self._dirty = True
            self._refresh_sidebar()

    def _delete_plate(self):
        if len(self.project.plates) <= 1:
            messagebox.showinfo("Cannot Delete",
                                "A project must have at least one plate.",
                                parent=self.root)
            return
        plate = self.project.plate_by_id(self._current_plate_id)
        if not plate:
            return
        if not messagebox.askyesno(
                "Delete Plate",
                f"Delete '{plate['name']}'?\nThis cannot be undone.",
                parent=self.root):
            return
        self.project.remove_plate(self._current_plate_id)
        self._dirty = True
        self._switch_plate(self.project.plates[0]["id"])

    def _add_condition(self):
        name = simpledialog.askstring(
            "Add Condition", "Condition name:", parent=self.root)
        if name:
            self.project.add_condition(name)
            self._dirty = True
            self._refresh_sidebar()

    def _rename_condition(self):
        # Use the active paint condition if one is selected, else ask
        active = (self._paint_mode.get("value")
                  if self._paint_mode
                  and self._paint_mode.get("type") == "condition"
                  else None)
        if active is None:
            if not self.project.conditions:
                messagebox.showinfo("Rename Condition",
                                    "No conditions yet.", parent=self.root)
                return
            if len(self.project.conditions) == 1:
                active = self.project.conditions[0]
            else:
                active = simpledialog.askstring(
                    "Rename Condition",
                    "Which condition to rename?\n("
                    + ", ".join(self.project.conditions) + ")",
                    parent=self.root)
            if not active or active not in self.project.conditions:
                return
        old = active
        new = simpledialog.askstring(
            "Rename Condition", f"New name for '{old}':",
            initialvalue=old, parent=self.root)
        if new:
            self.project.rename_condition(old, new)
            self._dirty = True
            if (self._paint_mode
                    and self._paint_mode.get("type") == "condition"
                    and self._paint_mode.get("value") == old):
                self._set_paint_mode({"type": "condition", "value": new})
            self._refresh_sidebar()
            self._plate_canvas.redraw()

    def _delete_condition(self):
        active = (self._paint_mode.get("value")
                  if self._paint_mode
                  and self._paint_mode.get("type") == "condition"
                  else None)
        if active is None:
            if not self.project.conditions:
                messagebox.showinfo("Delete Condition",
                                    "No conditions yet.", parent=self.root)
                return
            if len(self.project.conditions) == 1:
                active = self.project.conditions[0]
            else:
                active = simpledialog.askstring(
                    "Delete Condition",
                    "Which condition to delete?\n("
                    + ", ".join(self.project.conditions) + ")",
                    parent=self.root)
            if not active or active not in self.project.conditions:
                return
        name = active
        if messagebox.askyesno("Delete Condition",
                                f"Remove '{name}' from all wells?",
                                parent=self.root):
            if (self._paint_mode
                    and self._paint_mode.get("type") == "condition"
                    and self._paint_mode.get("value") == name):
                self._set_paint_mode(None)
            self.project.remove_condition(name)
            self._dirty = True
            self._refresh_sidebar()
            self._plate_canvas.redraw()

    # ── project I/O ───────────────────────────────────────────────────────────

    def _update_title(self):
        d      = str(self.project.directory) if self.project.directory else "unsaved"
        marker = " *" if self._dirty else ""
        self.root.title(
            f"{self.project.name}{marker} — 384-Well Planner  [{d}]")

    def _confirm_discard(self):
        if not self._dirty:
            return True
        ans = messagebox.askyesnocancel(
            "Unsaved Changes",
            "You have unsaved changes.\nSave before continuing?",
            parent=self.root)
        if ans is None:
            return False
        if ans:
            self._on_save()
        return True

    def _on_new(self):
        if not self._confirm_discard():
            return
        self.project = PlannerProject()
        self._undo_stack.clear()
        self._dirty = False
        self._set_paint_mode(None)
        self._switch_plate(self.project.plates[0]["id"])
        self._mm_panel.refresh()
        self._update_title()
        self.status.set_right("NEW PROJECT — unsaved", Theme.TEXT_DIM)

    def _on_open(self):
        if not self._confirm_discard():
            return
        d = filedialog.askdirectory(title="Open Project Folder",
                                     parent=self.root)
        if d:
            self._load_project(Path(d))

    def _on_recent(self):
        recent = _load_recent()
        if not recent:
            messagebox.showinfo("Recent Projects",
                                "No recent projects found.", parent=self.root)
            return
        win = tk.Toplevel(self.root)
        win.title("Recent Projects")
        win.configure(bg=Theme.PANEL)
        win.resizable(False, False)
        win.grab_set()
        win.transient(self.root)
        tk.Label(win, text="RECENT PROJECTS",
                  font=Theme.mono(10, "bold"), fg=Theme.ACCENT,
                  bg=Theme.PANEL, pady=10, padx=16).pack(anchor="w")
        tk.Frame(win, bg=Theme.BORDER, height=1).pack(fill="x")
        for entry in recent:
            exists = Path(entry.get("path", "")).exists()
            row = tk.Frame(win, bg=Theme.PANEL,
                            cursor="hand2" if exists else "arrow")
            row.pack(fill="x", padx=12, pady=4)
            tk.Label(row, text=entry.get("name", "Unknown"),
                      font=Theme.mono(9, "bold"),
                      fg=Theme.ACCENT if exists else Theme.TEXT_DIM,
                      bg=Theme.PANEL, anchor="w").pack(fill="x")
            tk.Label(row, text=entry.get("path", ""),
                      font=Theme.mono(7), fg=Theme.TEXT_DIM,
                      bg=Theme.PANEL, anchor="w").pack(fill="x")
            if not exists:
                tk.Label(row, text="(folder not found)",
                          font=Theme.mono(7), fg=Theme.WARN,
                          bg=Theme.PANEL, anchor="w").pack(fill="x")
            tk.Frame(win, bg=Theme.BORDER, height=1).pack(fill="x", padx=12)
            if exists:
                def _opener(p=entry["path"]):
                    win.destroy()
                    if self._confirm_discard():
                        self._load_project(Path(p))
                row.bind("<Button-1>", lambda e, fn=_opener: fn())
                for ch in row.winfo_children():
                    ch.bind("<Button-1>", lambda e, fn=_opener: fn())
        tk.Button(win, text="CLOSE", command=win.destroy,
                   font=Theme.mono(8), fg=Theme.TEXT_DIM, bg=Theme.PANEL,
                   relief="flat", bd=1, highlightbackground=Theme.BORDER,
                   cursor="hand2", padx=10, pady=5).pack(pady=(6, 12))
        _center_on(win, self.root)

    def _load_project(self, path):
        try:
            self.project = PlannerProject.load(path)
        except Exception as e:
            messagebox.showerror("Open Failed", str(e), parent=self.root)
            return
        self._undo_stack.clear()
        self._dirty = False
        self._set_paint_mode(None)
        pid = self.project.plates[0]["id"] if self.project.plates else None
        if pid:
            self._switch_plate(pid)
        self._mm_panel.refresh()
        _save_recent(str(path), self.project.name)
        self._update_title()
        self.status.set_right(f"LOADED: {self.project.name}", Theme.ACCENT2)

    def _on_save(self):
        if not self.project.directory:
            d = filedialog.askdirectory(
                title="Choose Project Folder", parent=self.root)
            if not d:
                return
            self.project.set_directory(Path(d))
            self.project.name = Path(d).name
        try:
            self.project.save()
        except Exception as e:
            messagebox.showerror("Save Failed", str(e), parent=self.root)
            return
        self._dirty = False
        _save_recent(str(self.project.directory), self.project.name)
        self._update_title()
        self.status.set_right("SAVED", Theme.ACCENT2)
        flash_message(self.root, "PROJECT SAVED", color=Theme.ACCENT2)

    def _on_close(self):
        if self._confirm_discard():
            self.root.destroy()

    # ── CSV import ────────────────────────────────────────────────────────────

    def _on_import_csv(self):
        while True:
            dlg = CsvImportDialog(self.root)
            self.root.wait_window(dlg)
            if not dlg.result:
                return
            res           = dlg.result
            current_empty = (self._current_plate_id and
                              self.project.plate_is_empty(
                                  self._current_plate_id))
            target_id = self._current_plate_id if current_empty else None
            try:
                plate, warnings = self.project.import_csv_as_plate(
                    csv_path     = Path(res["path"]),
                    top_left     = res["top_left"],
                    bottom_right = res["bottom_right"],
                    plate_id     = target_id,
                )
            except ValueError as e:
                if not messagebox.askretrycancel(
                        "Range Error", str(e), parent=self.root):
                    return
                continue
            except Exception as e:
                messagebox.showerror("Import Failed", str(e), parent=self.root)
                return
            if warnings:
                messagebox.showwarning(
                    "Import Warnings",
                    "\n".join(warnings[:20]) +
                    ("\n..." if len(warnings) > 20 else ""),
                    parent=self.root)
            self._dirty = True
            self._switch_plate(plate["id"])
            self._refresh_sidebar()
            self._mm_panel.refresh()
            flash_message(self.root,
                          f"IMPORTED  {len(plate['wells'])}  WELLS",
                          color=Theme.ACCENT2)
            return

    # ── export ────────────────────────────────────────────────────────────────

    def _on_export(self):
        if not self.project.directory:
            messagebox.showinfo(
                "Save First",
                "Please save the project before exporting.",
                parent=self.root)
            self._on_save()
            if not self.project.directory:
                return
        try:
            from primer_database_db import PrimerDB
            pdb = PrimerDB()
        except Exception:
            pdb = None
        try:
            recipe_path = self.project.export_recipe_csv(pdb)
        except Exception as e:
            messagebox.showerror("Export Failed",
                                  f"Recipe CSV failed:\n{e}", parent=self.root)
            return
        suffix    = ".png" if HAS_PILLOW else ".eps"
        img_paths = []
        for i, plate in enumerate(self.project.plates):
            safe = plate["name"].replace(" ", "_").replace("/", "-")
            out  = (self.project.directory /
                    f"plate_{i+1:02d}_{safe}_{_ts_short()}{suffix}")
            try:
                img_paths.append(PlateExporter.export(plate, self.project, out))
            except Exception as e:
                messagebox.showwarning(
                    "Image Export Warning",
                    f"Could not export '{plate['name']}':\n{e}",
                    parent=self.root)
        msg = (f"Export complete!\n\n"
               f"  Recipe CSV:    {recipe_path.name}\n"
               f"  Plate images:  {len(img_paths)} x {suffix}\n\n"
               f"Location: {self.project.directory}")
        if not HAS_PILLOW:
            msg += "\n\nTip: pip install Pillow for PNG output."
        messagebox.showinfo("Export Complete", msg, parent=self.root)
        self.status.set_right("EXPORT COMPLETE", Theme.ACCENT2)


# =============================================================================
#  ENTRY POINT
# =============================================================================

def main():
    root = tk.Tk()
    PlannerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
