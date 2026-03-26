"""
primer_database.py — Primer Database (Planning module)

Browse, add, edit, and delete primer pairs. Data is saved automatically
to qPCR_scripts/data/primer_db.json and is accessible by all suite scripts.

Run standalone:  python qPCR_scripts/primer_database.py
Or launch from:  qPCR_Console.py
"""

import sys
import tkinter as tk
import tkinter.ttk as ttk
from pathlib import Path
from tkinter import messagebox

_HERE = Path(__file__).parent.resolve()
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from qpcr_styles import (
    Theme, apply_theme, Header, StatusBar, PanelFrame,
    StyledButton, flash_message, _hover,
)
from primer_database_db import PrimerDB, PrimerDBError

# ── script metadata ───────────────────────────────────────────────────────────
SCRIPT_META = {
    "id":       "primer-database",
    "category": "planning",
    "name":     "Primer Database",
    "desc":     "Add, edit, and remove primer pairs. Stores stock and working "
                "concentrations for use by the plate planner and other scripts.",
    "icon":     "🗄️",
    "file":     "qPCR_scripts/primer_database.py",
}

# ── column definitions for the Treeview ──────────────────────────────────────
# (id_key, display_header, width_px, anchor)
COLUMNS = [
    ("id",           "ID",            160, "w"),
    ("gene",         "Gene / Target",  120, "w"),
    ("fwd_seq",      "Forward 5'→3'",  190, "w"),
    ("rev_seq",      "Reverse 5'→3'",  190, "w"),
    ("stock_fwd_uM", "Stock Fwd (µM)",  90, "center"),
    ("stock_rev_uM", "Stock Rev (µM)",  90, "center"),
    ("final_fwd_nM", "Final Fwd (nM)",  88, "center"),
    ("final_rev_nM", "Final Rev (nM)",  88, "center"),
    ("notes",        "Notes",          160, "w"),
]

# ─────────────────────────────────────────────────────────────────────────────
#  FORM DIALOG  (Add / Edit)
# ─────────────────────────────────────────────────────────────────────────────

class PrimerFormDialog(tk.Toplevel):
    """
    Modal dialog for adding or editing a single primer pair.
    On confirm, sets self.result to the validated dict (or None on cancel).
    """

    FIELDS = [
        # (key,            label,                         placeholder,           required)
        ("id",           "Primer Pair ID *",             "e.g. GAPDH_Hs_01",    True),
        ("gene",         "Gene / Target *",              "e.g. GAPDH",           True),
        ("fwd_seq",      "Forward Sequence 5'→3'",       "e.g. ATGGCCTTGACC…",  False),
        ("rev_seq",      "Reverse Sequence 5'→3'",       "e.g. TTCAGCACGGTC…",  False),
        ("stock_fwd_uM", "Stock Concentration Fwd (µM) *", "e.g. 100",           True),
        ("stock_rev_uM", "Stock Concentration Rev (µM) *", "e.g. 100",           True),
        ("final_fwd_nM", "Final Concentration Fwd (nM) *", "e.g. 300",          True),
        ("final_rev_nM", "Final Concentration Rev (nM) *", "e.g. 300",          True),
        ("notes",        "Notes",                        "Optional comments…",   False),
    ]

    def __init__(self, parent: tk.Tk, existing: dict | None = None):
        super().__init__(parent)
        self.result: dict | None = None
        self._editing = existing is not None

        self.title("Edit Primer Pair" if self._editing else "Add Primer Pair")
        self.configure(bg=Theme.PANEL)
        self.resizable(False, False)
        self.grab_set()          # modal
        self.transient(parent)

        # ── title bar ────────────────────────────────────────────────────────
        bar = tk.Frame(self, bg=Theme.PANEL_ALT)
        bar.pack(fill="x")
        tk.Frame(bar, bg=Theme.BORDER, height=1).pack(fill="x", side="bottom")
        tk.Label(bar,
                 text=("EDIT PRIMER PAIR" if self._editing else "ADD PRIMER PAIR"),
                 font=Theme.mono(10, "bold"),
                 fg=Theme.ACCENT, bg=Theme.PANEL_ALT,
                 pady=10, padx=16).pack(side="left")

        # ── form body ─────────────────────────────────────────────────────────
        body = tk.Frame(self, bg=Theme.PANEL)
        body.pack(fill="both", expand=True, padx=20, pady=(14, 6))

        self._vars: dict[str, tk.StringVar] = {}

        for i, (key, label, placeholder, required) in enumerate(self.FIELDS):
            # split into two columns for the 4 concentration fields
            col   = 1 if i in (4, 5, 6, 7) else 0
            r_abs = i if i < 4 else (i - 4) if i < 8 else 4

            lbl_frame = body if col == 0 else body
            is_wide = key in ("fwd_seq", "rev_seq", "notes")

            tk.Label(body,
                     text=label,
                     font=Theme.mono(7),
                     fg=Theme.TEXT_DIM if not required else Theme.TEXT,
                     bg=Theme.PANEL,
                     anchor="w",
                     ).grid(row=i * 2, column=0, columnspan=2,
                            sticky="w", padx=0, pady=(10 if i == 0 else 4, 1))

            var = tk.StringVar()
            entry = ttk.Entry(body, textvariable=var, font=Theme.mono(9), width=52)
            entry.grid(row=i * 2 + 1, column=0, columnspan=2,
                       sticky="ew", pady=(0, 2))
            body.columnconfigure(0, weight=1)

            # populate from existing entry
            if existing and key in existing:
                var.set(str(existing[key]))
            else:
                # placeholder styling
                var.set(placeholder)
                entry.config(foreground=Theme.TEXT_DIM)

                def _fi(e, v=var, ph=placeholder, ent=entry):
                    if v.get() == ph:
                        v.set("")
                        ent.config(foreground=Theme.TEXT)

                def _fo(e, v=var, ph=placeholder, ent=entry):
                    if not v.get():
                        v.set(ph)
                        ent.config(foreground=Theme.TEXT_DIM)

                entry.bind("<FocusIn>",  _fi)
                entry.bind("<FocusOut>", _fo)

            self._vars[key] = var

        # lock ID field when editing
        if self._editing:
            for child in body.winfo_children():
                if isinstance(child, ttk.Entry) and \
                   self._vars.get("id") is not None and \
                   child.cget("textvariable") == str(self._vars["id"]):
                    child.config(state="disabled")

        # ── buttons ───────────────────────────────────────────────────────────
        btn_row = tk.Frame(self, bg=Theme.PANEL)
        btn_row.pack(fill="x", padx=20, pady=(10, 16))

        StyledButton(btn_row,
                     text="SAVE ENTRY",
                     command=self._on_save,
                     accent=Theme.ACCENT, width=16
                     ).pack(side="left", padx=(0, 10))

        StyledButton(btn_row,
                     text="CANCEL",
                     command=self.destroy,
                     accent=Theme.TEXT_DIM, width=12
                     ).pack(side="left")

        tk.Frame(self, bg=Theme.BORDER, height=1).pack(fill="x", side="bottom")

        # center on parent
        self.update_idletasks()
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        pw = parent.winfo_width()
        ph = parent.winfo_height()
        w  = self.winfo_width()
        h  = self.winfo_height()
        self.geometry(f"+{px + (pw - w)//2}+{py + (ph - h)//2}")

    def _on_save(self):
        raw = {}
        placeholders = {f[0]: f[2] for f in self.FIELDS}
        for key, var in self._vars.items():
            val = var.get().strip()
            if val == placeholders.get(key, ""):
                val = ""
            raw[key] = val
        self.result = raw
        self.destroy()


import csv as _csv

# Expected column order for CSV import (positional, header names are ignored)
CSV_COLUMN_ORDER = [
    "id", "gene", "fwd_seq", "rev_seq",
    "stock_fwd_uM", "stock_rev_uM",
    "final_fwd_nM", "final_rev_nM",
    "notes",
]

# Human-readable labels for the preview header
CSV_COLUMN_LABELS = [
    "ID", "Gene", "Fwd Seq", "Rev Seq",
    "Stock Fwd (µM)", "Stock Rev (µM)",
    "Final Fwd (nM)", "Final Rev (nM)",
    "Notes",
]


class CsvImportDialog(tk.Toplevel):
    """
    Preview a CSV file and import its rows into the primer database.

    Column names in the CSV are ignored — columns are mapped by position:
      col 1 → id
      col 2 → gene
      col 3 → fwd_seq       (optional, may be empty)
      col 4 → rev_seq       (optional, may be empty)
      col 5 → stock_fwd_uM
      col 6 → stock_rev_uM
      col 7 → final_fwd_nM
      col 8 → final_rev_nM
      col 9 → notes         (optional, may be empty or absent)

    The first row is always treated as a header and skipped.
    After import, self.imported holds the count of successfully added rows.
    """

    _COL_WIDTHS = [130, 90, 160, 160, 90, 90, 90, 90, 120]

    def __init__(self, parent: tk.Tk, path: str, db: "PrimerDB"):
        super().__init__(parent)
        self.imported = 0
        self._db      = db
        self._path    = path
        self._rows: list[dict] = []      # parsed, not yet validated
        self._row_status: list[str] = [] # "ok" | "duplicate" | "error: ..."

        self.title("Import CSV")
        self.configure(bg=Theme.PANEL)
        self.resizable(True, True)
        self.grab_set()
        self.transient(parent)
        self.geometry("1100x620")

        # ── center on parent ─────────────────────────────────────────────────
        self.update_idletasks()
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        w,  h  = self.winfo_width(),  self.winfo_height()
        self.geometry(f"1100x620+{px + (pw - 1100)//2}+{py + (ph - 620)//2}")

        # ── title bar ────────────────────────────────────────────────────────
        bar = tk.Frame(self, bg=Theme.PANEL_ALT)
        bar.pack(fill="x")
        tk.Frame(bar, bg=Theme.BORDER, height=1).pack(fill="x", side="bottom")
        tk.Label(bar, text="IMPORT FROM CSV",
                 font=Theme.mono(10, "bold"),
                 fg=Theme.ACCENT2, bg=Theme.PANEL_ALT,
                 pady=10, padx=16).pack(side="left")
        self._title_right = tk.Label(bar, text="",
                                      font=Theme.mono(7),
                                      fg=Theme.TEXT_DIM, bg=Theme.PANEL_ALT,
                                      padx=16)
        self._title_right.pack(side="right")

        # ── column mapping legend ────────────────────────────────────────────
        legend_outer = tk.Frame(self, bg=Theme.BG)
        legend_outer.pack(fill="x", padx=14, pady=(10, 0))
        tk.Label(legend_outer,
                 text="COLUMN MAPPING  (by position — header row is skipped)",
                 font=Theme.mono(7, "bold"), fg=Theme.TEXT_DIM, bg=Theme.BG,
                 anchor="w").pack(anchor="w", pady=(0, 4))

        legend = tk.Frame(legend_outer, bg=Theme.BG)
        legend.pack(fill="x")
        for i, (key, label) in enumerate(zip(CSV_COLUMN_ORDER, CSV_COLUMN_LABELS)):
            col_f = tk.Frame(legend, bg=Theme.PANEL,
                              highlightbackground=Theme.BORDER,
                              highlightthickness=1)
            col_f.grid(row=0, column=i, padx=2, pady=0, sticky="ew")
            legend.columnconfigure(i, weight=1)
            tk.Label(col_f, text=f"col {i+1}",
                     font=Theme.mono(6), fg=Theme.TEXT_DIM,
                     bg=Theme.PANEL, pady=2).pack()
            tk.Label(col_f, text=label,
                     font=Theme.mono(7, "bold"),
                     fg=Theme.ACCENT if key not in ("fwd_seq","rev_seq","notes")
                         else Theme.TEXT_DIM,
                     bg=Theme.PANEL, pady=2).pack()

        # ── preview table ─────────────────────────────────────────────────────
        table_outer = tk.Frame(self, bg=Theme.BG)
        table_outer.pack(fill="both", expand=True, padx=14, pady=10)

        style = ttk.Style()
        style.configure("Import.Treeview",
            background=Theme.PANEL, fieldbackground=Theme.PANEL,
            foreground=Theme.TEXT, rowheight=24, font=Theme.mono(8))
        style.configure("Import.Treeview.Heading",
            background=Theme.PANEL_ALT, foreground=Theme.TEXT_DIM,
            font=Theme.mono(7, "bold"), relief="flat")
        style.map("Import.Treeview",
            background=[("selected", "#2a4a7a")],
            foreground=[("selected", Theme.ACCENT)])
        style.layout("Import.Treeview", [
            ("Import.Treeview.treearea", {"sticky": "nswe"})])

        preview_cols = ["_status"] + CSV_COLUMN_ORDER
        preview_hdrs = ["Status"]  + CSV_COLUMN_LABELS

        self._preview = ttk.Treeview(
            table_outer,
            columns=preview_cols,
            show="headings",
            style="Import.Treeview",
        )
        for col_id, hdr, w in zip(
                preview_cols,
                preview_hdrs,
                [70] + self._COL_WIDTHS):
            self._preview.heading(col_id, text=hdr)
            self._preview.column(col_id, width=w, minwidth=30,
                                  stretch=(col_id in ("fwd_seq","rev_seq","notes")))

        self._preview.tag_configure("ok",        foreground=Theme.TEXT)
        self._preview.tag_configure("duplicate", foreground=Theme.WARN)
        self._preview.tag_configure("error",     foreground=Theme.WARN)
        self._preview.tag_configure("even_ok",   background=Theme.PANEL,
                                     foreground=Theme.TEXT)
        self._preview.tag_configure("odd_ok",    background=Theme.PANEL_ALT,
                                     foreground=Theme.TEXT)
        self._preview.tag_configure("warn",      background="#1a0e05",
                                     foreground=Theme.WARN)

        vsb = ttk.Scrollbar(table_outer, orient="vertical",
                             command=self._preview.yview)
        hsb = ttk.Scrollbar(table_outer, orient="horizontal",
                             command=self._preview.xview)
        self._preview.configure(yscrollcommand=vsb.set,
                                 xscrollcommand=hsb.set)
        self._preview.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        table_outer.grid_rowconfigure(0, weight=1)
        table_outer.grid_columnconfigure(0, weight=1)

        # ── summary label ────────────────────────────────────────────────────
        self._summary = tk.Label(self, text="",
                                  font=Theme.mono(8),
                                  fg=Theme.TEXT_DIM, bg=Theme.PANEL,
                                  anchor="w", padx=14, pady=4)
        self._summary.pack(fill="x")

        # ── buttons ───────────────────────────────────────────────────────────
        btn_row = tk.Frame(self, bg=Theme.PANEL)
        btn_row.pack(fill="x", padx=14, pady=(4, 14))
        tk.Frame(self, bg=Theme.BORDER, height=1).pack(fill="x", side="bottom")

        self._btn_import = StyledButton(btn_row,
                                         text="IMPORT VALID ROWS",
                                         command=self._do_import,
                                         accent=Theme.ACCENT2, width=20)
        self._btn_import.pack(side="left", padx=(0, 10))

        StyledButton(btn_row,
                     text="CANCEL",
                     command=self.destroy,
                     accent=Theme.TEXT_DIM, width=12).pack(side="left")

        self._skip_dupes_var = tk.BooleanVar(value=True)
        tk.Checkbutton(btn_row,
                        text="Skip duplicates (don't overwrite existing IDs)",
                        variable=self._skip_dupes_var,
                        font=Theme.mono(8),
                        fg=Theme.TEXT_DIM, bg=Theme.PANEL,
                        selectcolor=Theme.PANEL_ALT,
                        activeforeground=Theme.TEXT,
                        activebackground=Theme.PANEL,
                        relief="flat", bd=0,
                        command=self._parse_and_preview,
                        ).pack(side="left", padx=(16, 0))

        # ── load & preview ────────────────────────────────────────────────────
        self._parse_and_preview()

    # ── parsing ───────────────────────────────────────────────────────────────

    def _parse_and_preview(self):
        """Read the CSV and populate the preview table."""
        self._preview.delete(*self._preview.get_children())
        self._rows.clear()
        self._row_status.clear()

        try:
            with open(self._path, newline="", encoding="utf-8-sig") as f:
                reader = _csv.reader(f)
                all_rows = list(reader)
        except Exception as e:
            self._summary.config(
                text=f"Could not read file: {e}", fg=Theme.WARN)
            self._btn_import.config(state="disabled")
            return

        if len(all_rows) < 2:
            self._summary.config(
                text="File has no data rows (need at least 1 header + 1 data row).",
                fg=Theme.WARN)
            self._btn_import.config(state="disabled")
            return

        header_row = all_rows[0]
        data_rows  = all_rows[1:]
        existing_ids = set(self._db.ids())
        skip_dupes   = self._skip_dupes_var.get()

        ok_count   = 0
        warn_count = 0

        for row in data_rows:
            # pad to 9 columns
            padded = (row + [""] * 9)[:9]
            entry = {key: padded[i].strip()
                     for i, key in enumerate(CSV_COLUMN_ORDER)}

            # determine status
            is_dupe = entry["id"].replace(" ", "_") in existing_ids
            if is_dupe and skip_dupes:
                status     = "SKIP"
                status_tag = "warn"
                warn_count += 1
            elif is_dupe and not skip_dupes:
                status     = "OVERWRITE"
                status_tag = "warn"
                warn_count += 1
            else:
                # quick validation preview (full validation happens on import)
                missing = [k for k in ("id","gene","stock_fwd_uM","stock_rev_uM",
                                        "final_fwd_nM","final_rev_nM")
                           if not entry.get(k)]
                if missing:
                    status     = f"ERR: missing {missing[0]}"
                    status_tag = "warn"
                    warn_count += 1
                else:
                    status     = "OK"
                    status_tag = "even_ok" if ok_count % 2 == 0 else "odd_ok"
                    ok_count  += 1

            self._rows.append(entry)
            self._row_status.append(status)

            preview_vals = [status] + [entry[k] for k in CSV_COLUMN_ORDER]
            self._preview.insert("", "end", values=preview_vals,
                                  tags=(status_tag,))

        # update title and summary
        self._title_right.config(
            text=f"{len(data_rows)} rows  //  {self._path}")
        self._summary.config(
            text=f"Ready to import: {ok_count} valid  ·  {warn_count} skipped/warned",
            fg=Theme.ACCENT2 if ok_count > 0 else Theme.WARN)

        can_import = ok_count > 0 or (not skip_dupes and warn_count > 0)
        self._btn_import.config(
            state="normal" if can_import else "disabled",
            fg=Theme.ACCENT2 if can_import else Theme.TEXT_DIM,
            highlightbackground=Theme.ACCENT2 if can_import else Theme.BORDER)

    # ── import ────────────────────────────────────────────────────────────────

    def _do_import(self):
        skip_dupes   = self._skip_dupes_var.get()
        existing_ids = set(self._db.ids())
        added = 0
        errors: list[str] = []

        for entry, status in zip(self._rows, self._row_status):
            if status.startswith("ERR"):
                continue
            is_dupe = entry["id"].replace(" ", "_") in existing_ids
            if is_dupe and skip_dupes:
                continue
            try:
                self._db.add(entry, overwrite=(is_dupe and not skip_dupes))
                added += 1
            except PrimerDBError as e:
                errors.append(f"{entry.get('id','?')}: {e}")

        if errors:
            messagebox.showwarning(
                "Import Warnings",
                f"Imported {added} rows.\n\n"
                f"{len(errors)} row(s) failed validation:\n" +
                "\n".join(errors[:10]) +
                ("\n…" if len(errors) > 10 else ""),
                parent=self,
            )

        if added > 0:
            self._db.save()

        self.imported = added
        self.destroy()


# ─────────────────────────────────────────────────────────────────────────────
#  MAIN APPLICATION
# ─────────────────────────────────────────────────────────────────────────────

class PrimerDatabase:

    def __init__(self, root: tk.Tk):
        self.root = root
        self.db   = PrimerDB()
        self._search_query = ""

        apply_theme(root, title="Primer Database — qPCR Planning",
                    width=1380, height=780)

        # ── Header ───────────────────────────────────────────────────────────
        Header(root,
               subtitle="Planning Module — Primer Database",
               badge="Planning",
               badge_color=Theme.ACCENT,
               on_back=root.destroy,
               ).pack(fill="x")

        # ── Status bar ───────────────────────────────────────────────────────
        self.status = StatusBar(
            root, left_text="PRIMER_DATABASE.PY  // PLANNING MODULE")
        self.status.pack(fill="x", side="bottom")

        # ── Toolbar ──────────────────────────────────────────────────────────
        self._build_toolbar(root)

        # ── Main area ────────────────────────────────────────────────────────
        main = tk.Frame(root, bg=Theme.BG)
        main.pack(fill="both", expand=True, padx=12, pady=(0, 8))

        self._build_table(main)

        # ── Initial load ─────────────────────────────────────────────────────
        self._refresh()

    # ── TOOLBAR ──────────────────────────────────────────────────────────────

    def _build_toolbar(self, parent: tk.Widget):
        bar = tk.Frame(parent, bg=Theme.PANEL_ALT)
        bar.pack(fill="x", padx=0)
        tk.Frame(bar, bg=Theme.BORDER, height=1).pack(fill="x", side="bottom")

        # Left: action buttons
        left = tk.Frame(bar, bg=Theme.PANEL_ALT)
        left.pack(side="left", padx=12, pady=8)

        self._btn_add = self._toolbar_btn(
            left, "＋  ADD", self._on_add, Theme.ACCENT)
        self._btn_add.pack(side="left", padx=(0, 6))

        self._btn_edit = self._toolbar_btn(
            left, "✎  EDIT", self._on_edit, Theme.ACCENT)
        self._btn_edit.pack(side="left", padx=(0, 6))
        self._btn_edit.config(state="disabled", fg=Theme.TEXT_DIM,
                               highlightbackground=Theme.BORDER)

        self._btn_del = self._toolbar_btn(
            left, "✕  DELETE", self._on_delete, Theme.WARN)
        self._btn_del.pack(side="left", padx=(0, 14))
        self._btn_del.config(state="disabled", fg=Theme.TEXT_DIM,
                              highlightbackground=Theme.BORDER)

        # Separator
        tk.Frame(left, bg=Theme.BORDER, width=1, height=24).pack(
            side="left", padx=(0, 14))

        self._btn_import = self._toolbar_btn(
            left, "⬆  IMPORT CSV", self._on_import_csv, Theme.ACCENT2)
        self._btn_import.pack(side="left")

        # Right: search
        right = tk.Frame(bar, bg=Theme.PANEL_ALT)
        right.pack(side="right", padx=12, pady=8)

        tk.Label(right, text="SEARCH:",
                 font=Theme.mono(7), fg=Theme.TEXT_DIM,
                 bg=Theme.PANEL_ALT).pack(side="left", padx=(0, 6))

        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", self._on_search)
        search_entry = ttk.Entry(right, textvariable=self._search_var,
                                  font=Theme.mono(9), width=24)
        search_entry.pack(side="left")

        # Clear button
        clr = tk.Button(right, text="✕",
                         font=Theme.mono(8), fg=Theme.TEXT_DIM,
                         bg=Theme.PANEL_ALT,
                         activeforeground=Theme.WARN,
                         activebackground=Theme.PANEL_ALT,
                         relief="flat", bd=0, cursor="hand2",
                         command=lambda: self._search_var.set(""))
        clr.pack(side="left", padx=(4, 0))

    @staticmethod
    def _toolbar_btn(parent, text, command, accent) -> tk.Button:
        btn = tk.Button(parent, text=text, command=command,
                         font=Theme.mono(8, "bold"),
                         fg=accent, bg=Theme.PANEL_ALT,
                         activeforeground=Theme.BG,
                         activebackground=accent,
                         relief="flat", bd=1,
                         highlightbackground=accent,
                         highlightthickness=1,
                         cursor="hand2",
                         padx=10, pady=4)
        return btn

    # ── TABLE ─────────────────────────────────────────────────────────────────

    def _build_table(self, parent: tk.Widget):
        # Outer frame with border
        outer = tk.Frame(parent, bg=Theme.PANEL,
                          highlightbackground=Theme.BORDER,
                          highlightthickness=1)
        outer.pack(fill="both", expand=True)

        # ttk style for the Treeview
        style = ttk.Style()
        style.configure("Primer.Treeview",
            background        = Theme.PANEL,
            fieldbackground   = Theme.PANEL,
            foreground        = Theme.TEXT,
            rowheight         = 28,
            borderwidth       = 0,
            relief            = "flat",
            font              = Theme.mono(9),
        )
        style.configure("Primer.Treeview.Heading",
            background  = Theme.PANEL_ALT,
            foreground  = Theme.TEXT_DIM,
            relief      = "flat",
            font        = Theme.mono(7, "bold"),
            borderwidth = 0,
            padding     = (6, 5),
        )
        style.map("Primer.Treeview",
            background=[("selected", Theme.BORDER_LT if hasattr(Theme, "BORDER_LT") else "#2a4a7a")],
            foreground=[("selected", Theme.ACCENT)],
        )
        style.map("Primer.Treeview.Heading",
            background=[("active", Theme.BORDER)],
        )
        # Remove the border that ttk adds around the treeview
        style.layout("Primer.Treeview", [
            ("Primer.Treeview.treearea", {"sticky": "nswe"})
        ])

        col_ids = [c[0] for c in COLUMNS]

        self._tree = ttk.Treeview(
            outer,
            columns=col_ids,
            show="headings",
            style="Primer.Treeview",
            selectmode="browse",
        )

        # Configure columns
        for key, header, width, anchor in COLUMNS:
            self._tree.heading(key, text=header,
                                command=lambda k=key: self._sort_by(k))
            self._tree.column(key, width=width, minwidth=40, anchor=anchor,
                               stretch=(key in ("fwd_seq", "rev_seq", "notes")))

        # Alternating row tags
        self._tree.tag_configure("odd",  background=Theme.PANEL)
        self._tree.tag_configure("even", background=Theme.PANEL_ALT)
        self._tree.tag_configure("seq",  foreground=Theme.ACCENT2)

        # Scrollbars
        vsb = ttk.Scrollbar(outer, orient="vertical",
                             command=self._tree.yview)
        hsb = ttk.Scrollbar(outer, orient="horizontal",
                             command=self._tree.xview)
        self._tree.configure(yscrollcommand=vsb.set,
                              xscrollcommand=hsb.set)

        self._tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        outer.grid_rowconfigure(0, weight=1)
        outer.grid_columnconfigure(0, weight=1)

        # Event bindings
        self._tree.bind("<<TreeviewSelect>>", self._on_select)
        self._tree.bind("<Double-1>",         lambda e: self._on_edit())
        self._tree.bind("<Delete>",           lambda e: self._on_delete())

        # Sort state
        self._sort_col = "gene"
        self._sort_rev = False

    # ── DATA OPERATIONS ───────────────────────────────────────────────────────

    def _refresh(self, keep_selection: str | None = None):
        """Reload the Treeview from the DB (filtered by current search query)."""
        query   = self._search_var.get() if hasattr(self, "_search_var") else ""
        entries = self.db.search(query)

        # Sort
        rev = self._sort_rev if hasattr(self, "_sort_rev") else False
        col = self._sort_col if hasattr(self, "_sort_col") else "gene"
        entries.sort(key=lambda e: str(e.get(col, "")).lower(), reverse=rev)

        self._tree.delete(*self._tree.get_children())

        _conc_keys = {"stock_fwd_uM", "stock_rev_uM", "final_fwd_nM", "final_rev_nM"}
        for i, entry in enumerate(entries):
            tag = "even" if i % 2 == 0 else "odd"
            values = []
            for c in COLUMNS:
                raw = entry.get(c[0], "")
                if c[0] in _conc_keys and raw != "":
                    try:
                        raw = str(round(float(raw)))
                    except (ValueError, TypeError):
                        raw = str(raw)
                else:
                    raw = str(raw)
                values.append(raw)
            self._tree.insert("", "end", iid=entry["id"],
                               values=values, tags=(tag,))

        # Restore selection
        if keep_selection and self._tree.exists(keep_selection):
            self._tree.selection_set(keep_selection)
            self._tree.see(keep_selection)

        n = self.db.count()
        shown = len(entries)
        if query:
            self.status.set_right(
                f"SHOWING {shown} OF {n} ENTRIES", Theme.ACCENT)
        else:
            self.status.set_right(
                f"{n} PRIMER PAIR{'S' if n != 1 else ''} IN DATABASE",
                Theme.ACCENT2 if n > 0 else Theme.TEXT_DIM)
        self.status.set_dot(Theme.ACCENT2 if n > 0 else Theme.TEXT_DIM)
        self._update_button_states()

    def _selected_id(self) -> str | None:
        sel = self._tree.selection()
        return sel[0] if sel else None

    def _update_button_states(self):
        has_sel = bool(self._tree.selection())
        for btn, key in ((self._btn_edit, "edit"), (self._btn_del, "delete")):
            if has_sel:
                accent = Theme.ACCENT if key == "edit" else Theme.WARN
                btn.config(state="normal", fg=accent,
                            highlightbackground=accent)
            else:
                btn.config(state="disabled", fg=Theme.TEXT_DIM,
                            highlightbackground=Theme.BORDER)

    # ── EVENT HANDLERS ────────────────────────────────────────────────────────

    def _on_select(self, _event=None):
        self._update_button_states()

    def _on_search(self, *_):
        self._refresh()

    def _on_add(self):
        dialog = PrimerFormDialog(self.root)
        self.root.wait_window(dialog)
        if dialog.result is None:
            return
        try:
            self.db.add(dialog.result, overwrite=False)
            self.db.save()
            new_id = dialog.result["id"].strip().replace(" ", "_")
            self._refresh(keep_selection=new_id)
            flash_message(self.root,
                          f"✓  ADDED: {new_id}", color=Theme.ACCENT2)
        except PrimerDBError as e:
            messagebox.showerror("Validation Error", str(e), parent=self.root)

    def _on_edit(self):
        entry_id = self._selected_id()
        if not entry_id:
            return
        existing = self.db.get(entry_id)
        if not existing:
            return
        dialog = PrimerFormDialog(self.root, existing=existing)
        self.root.wait_window(dialog)
        if dialog.result is None:
            return
        # Preserve the original ID (field was locked in the dialog)
        dialog.result["id"] = entry_id
        try:
            self.db.add(dialog.result, overwrite=True)
            self.db.save()
            self._refresh(keep_selection=entry_id)
            flash_message(self.root,
                          f"✓  UPDATED: {entry_id}", color=Theme.ACCENT2)
        except PrimerDBError as e:
            messagebox.showerror("Validation Error", str(e), parent=self.root)

    def _on_delete(self):
        entry_id = self._selected_id()
        if not entry_id:
            return
        entry = self.db.get(entry_id)
        gene  = entry.get("gene", entry_id) if entry else entry_id

        confirmed = messagebox.askyesno(
            "Confirm Delete",
            f"Delete primer pair '{entry_id}'  ({gene})?\n\nThis cannot be undone.",
            icon="warning",
            parent=self.root,
        )
        if not confirmed:
            return
        self.db.remove(entry_id)
        self.db.save()
        self._refresh()
        flash_message(self.root,
                      f"✕  DELETED: {entry_id}", color=Theme.WARN)

    def _on_import_csv(self):
        from tkinter.filedialog import askopenfilename
        path = askopenfilename(
            parent=self.root,
            title="Select CSV file to import",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return
        dialog = CsvImportDialog(self.root, path, self.db)
        self.root.wait_window(dialog)
        if dialog.imported > 0:
            self._refresh()
            flash_message(self.root,
                          f"✓  IMPORTED {dialog.imported} ENTRIES",
                          color=Theme.ACCENT2)

    def _sort_by(self, col: str):
        if self._sort_col == col:
            self._sort_rev = not self._sort_rev
        else:
            self._sort_col = col
            self._sort_rev = False
        self._refresh(keep_selection=self._selected_id())


# ─────────────────────────────────────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def main():
    root = tk.Tk()
    PrimerDatabase(root)
    root.mainloop()


if __name__ == "__main__":
    main()
