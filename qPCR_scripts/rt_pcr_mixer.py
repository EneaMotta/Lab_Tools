"""
rt_pcr_mixer.py — RT-PCR Mixer (Other Tools)

Calculates sample, nuclease-free water, 5x iScript reaction mix, and
iScript reverse transcriptase volumes from sample RNA concentrations.

Run standalone or launch from qPCR_Console.py.
Requires Python 3.9+ with tkinter (standard library).
"""

import csv
import io
import math
import re
import sys
import tkinter as tk
import tkinter.ttk as ttk
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import List, Optional

_HERE = Path(__file__).parent.resolve()
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from qpcr_styles import (
    Theme, apply_theme, Header, StatusBar, PanelFrame,
    StyledButton, flash_message, _hover,
)

SCRIPT_META = {
    "id":       "rt-pcr-mixer",
    "category": "other",
    "name":     "RT-PCR Mixer",
    "desc":     "Calculate sample, water, 5x iScript, and enzyme volumes "
                "from RNA concentrations with fast numpad entry and CSV export.",
    "icon":     "🧪",
    "file":     "qPCR_scripts/rt_pcr_mixer.py",
}

ACCENT = "#ff9600"

DEFAULT_TOTAL_VOLUME = 20.0
DEFAULT_RNA_MASS_UG = 1.0
DEFAULT_MIX_FRACTION = 0.20
DEFAULT_ENZYME_FRACTION = 0.05
DEFAULT_PRECISION = 0.1
DEFAULT_EXCESS_PCT = 10.0
MIN_SAMPLE_VOLUME = 0.5


# ─────────────────────────────────────────────────────────────────────────────
#  NUMBER PARSING / FORMATTING
# ─────────────────────────────────────────────────────────────────────────────

_NUMBER_RE = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")


def parse_number(text, allow_zero: bool = False, allow_negative: bool = False):
    """Parse a positive number from free text. Accepts decimal commas and units."""
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    s = s.replace("µ", "u").replace("μ", "u")
    if "," in s and "." in s:
        s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    match = _NUMBER_RE.search(s)
    if not match:
        return None
    try:
        value = float(match.group(0))
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    if not allow_negative and value < 0:
        return None
    if not allow_zero and value == 0:
        return None
    return value


def format_conc(value: float) -> str:
    """Format a concentration for the entry cell without unnecessary zeros."""
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.4f}".rstrip("0").rstrip(".")


def round_to(value: float, step: float) -> float:
    """Round half-up to a pipetting step."""
    if step <= 0:
        return value
    return round(math.floor(value / step + 0.5) * step, 6)


# ─────────────────────────────────────────────────────────────────────────────
#  DATA MODELS / CALCULATION
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ReactionSettings:
    total_volume: float = DEFAULT_TOTAL_VOLUME
    rna_mass_ug: float = DEFAULT_RNA_MASS_UG
    mix_fraction: float = DEFAULT_MIX_FRACTION
    enzyme_fraction: float = DEFAULT_ENZYME_FRACTION
    precision: float = DEFAULT_PRECISION
    excess_pct: float = DEFAULT_EXCESS_PCT


@dataclass
class MixResult:
    concentration: float
    raw_sample_ul: float
    sample_ul: float
    water_ul: float
    mix_ul: float
    enzyme_ul: float
    total_ul: float
    status: str
    status_level: str
    note: str


@dataclass
class BatchTotals:
    n: int = 0
    excluded: int = 0
    sample_ul: float = 0.0
    water_ul: float = 0.0
    mix_ul: float = 0.0
    enzyme_ul: float = 0.0
    total_ul: float = 0.0
    mix_prepared_ul: float = 0.0
    enzyme_prepared_ul: float = 0.0
    prepared_reactions: float = 0.0


def compute_mix(concentration: float, settings: ReactionSettings) -> MixResult:
    """Calculate one reaction from a sample concentration in ng/uL."""
    mass_ng = settings.rna_mass_ug * 1000.0
    total = round_to(settings.total_volume, 0.01)
    mix = round_to(total * settings.mix_fraction, 0.01)
    enzyme = round_to(total * settings.enzyme_fraction, 0.01)
    max_sample = total - mix - enzyme

    if max_sample <= 0:
        return MixResult(
            concentration, 0.0, 0.0, total, mix, enzyme, total,
            "CHECK", "warn",
            "Kit ratios leave no room for sample. Check the advanced settings.",
        )

    raw_sample = mass_ng / concentration
    if raw_sample < settings.precision:
        sample = round_to(raw_sample, 0.01)
    else:
        sample = round_to(raw_sample, settings.precision)
    water = round_to(total - sample - mix - enzyme, 0.01)

    min_conc = mass_ng / max_sample
    max_mass = concentration * max_sample / 1000.0

    if raw_sample > max_sample + 1e-9 or water < 0:
        note = (
            f"Too dilute for {settings.rna_mass_ug:g} µg: needs ≥ "
            f"{min_conc:.1f} ng/µL (max {max_mass:.2f} µg at this concentration)."
        )
        return MixResult(
            concentration, raw_sample, sample, water, mix, enzyme, total,
            "TOO DILUTE", "warn", note,
        )

    if sample < MIN_SAMPLE_VOLUME - 1e-9:
        target_conc = mass_ng / 1.0
        factor = concentration / target_conc if target_conc > 0 else 0.0
        raw_text = f"{raw_sample:.3f}" if raw_sample < 0.01 else f"{raw_sample:.2f}"
        if factor > 1.05:
            note = (
                f"Sample volume {raw_text} µL is small — dilute "
                f"{factor:.1f}× to {target_conc:.0f} ng/µL."
            )
        else:
            note = (
                f"Sample volume {raw_text} µL is small — "
                "use a low-volume pipette."
            )
        return MixResult(
            concentration, raw_sample, sample, water, mix, enzyme, total,
            "LOW VOL", "warn", note,
        )

    return MixResult(
        concentration, raw_sample, sample, water, mix, enzyme, total,
        "OK", "ok", "",
    )


def compute_batch(results: List[MixResult], settings: ReactionSettings) -> BatchTotals:
    """Sum feasible rows. Rows with negative water are excluded."""
    feasible = [r for r in results if r.water_ul >= 0 and r.status_level != "invalid"]
    batch = BatchTotals()
    batch.n = len(feasible)
    batch.excluded = len(results) - len(feasible)
    batch.sample_ul = round(sum(r.sample_ul for r in feasible), 2)
    batch.water_ul = round(sum(r.water_ul for r in feasible), 2)
    batch.mix_ul = round(sum(r.mix_ul for r in feasible), 2)
    batch.enzyme_ul = round(sum(r.enzyme_ul for r in feasible), 2)
    batch.total_ul = round(sum(r.total_ul for r in feasible), 2)
    factor = 1.0 + max(0.0, settings.excess_pct) / 100.0
    batch.prepared_reactions = batch.n * factor
    batch.mix_prepared_ul = round(batch.mix_ul * factor, 2)
    batch.enzyme_prepared_ul = round(batch.enzyme_ul * factor, 2)
    return batch


# ─────────────────────────────────────────────────────────────────────────────
#  TABLE WIDGETS
# ─────────────────────────────────────────────────────────────────────────────

COL_SPECS = [
    ("num",     34,  "#",              "w"),
    ("conc",    84,  "CONC. NG/ΜL",    "center"),
    ("sample",  72,  "SAMPLE (µL)",    "center"),
    ("water",   72,  "H2O (µL)",       "center"),
    ("mix",     84,  "5× iS (µL)",     "center"),
    ("enzyme",  84,  "ENZYME (µL)",    "center"),
    ("total",   72,  "TOTAL (µL)",     "center"),
    ("flag",    118, "FLAG",           "w"),
    ("del",     28,  "",               "center"),
]
COL_WIDTHS = {key: width for key, width, _text, _anchor in COL_SPECS}


class ScrollFrame(tk.Frame):
    """Vertical scroll area whose inner frame always fills the available width."""

    def __init__(self, parent, bg: str = Theme.PANEL, **kwargs):
        super().__init__(parent, bg=bg, **kwargs)

        self.canvas = tk.Canvas(self, bg=bg, bd=0, highlightthickness=0)
        self.vsb = ttk.Scrollbar(self, orient="vertical",
                                 command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._window = self.canvas.create_window(
            (0, 0), window=self.inner, anchor="nw")

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.configure(yscrollcommand=self.vsb.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        self.vsb.pack(side="right", fill="y")

        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind_all("<Button-4>", self._on_mousewheel)
        self.canvas.bind_all("<Button-5>", self._on_mousewheel)

    def _on_inner_configure(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self._window, width=event.width)

    def _on_mousewheel(self, event):
        try:
            px, py = self.winfo_pointerxy()
            cx, cy = self.canvas.winfo_rootx(), self.canvas.winfo_rooty()
            cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        except tk.TclError:
            return
        if not (cx <= px <= cx + cw and cy <= py <= cy + ch):
            return

        if getattr(event, "num", None) == 4:
            delta = -1
        elif getattr(event, "num", None) == 5:
            delta = 1
        else:
            delta = -1 * int(event.delta / 120) if event.delta else 0
        if delta:
            self.canvas.yview_scroll(delta, "units")

    def see(self, widget):
        """Scroll just enough to make widget visible."""
        self.update_idletasks()
        total = self.inner.winfo_height()
        view = self.canvas.winfo_height()
        if total <= view or total <= 0:
            return
        y = widget.winfo_y()
        h = widget.winfo_height()
        top = self.canvas.canvasy(0)
        if y < top:
            self.canvas.yview_moveto(max(0.0, y / total))
        elif y + h > top + view:
            self.canvas.yview_moveto(min(1.0, (y + h - view) / total))


class SampleRow:
    """One editable concentration cell plus its calculated read-only cells."""

    def __init__(self, app, index: int):
        self.app = app
        self.index = index
        self.result: Optional[MixResult] = None
        self._bg = Theme.PANEL
        self._bg_widgets = []

        self.frame = tk.Frame(app.rows_inner, bg=self._bg, height=32)
        self.frame.pack(fill="x", pady=(0, 1))
        self.frame.pack_propagate(False)
        self._bg_widgets.append(self.frame)

        num_cell = self._cell("num")
        self.num_lbl = tk.Label(
            num_cell, text=f"{index + 1:02d}", font=Theme.mono(8),
            fg=Theme.TEXT_DIM, bg=self._bg, anchor="w", padx=6)
        self.num_lbl.pack(fill="both", expand=True)
        self._bg_widgets.append(self.num_lbl)

        conc_cell = self._cell("conc")
        self.var = tk.StringVar()
        self.entry = tk.Entry(
            conc_cell, textvariable=self.var, font=Theme.mono(9),
            justify="right", bg=self._bg, fg=Theme.TEXT,
            insertbackground=Theme.ACCENT, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=Theme.BORDER,
            highlightcolor=Theme.ACCENT, width=10)
        self.entry.pack(fill="both", expand=True, padx=3, pady=3)
        self._bg_widgets.append(self.entry)

        self.sample_lbl = self._value_label("sample")
        self.water_lbl = self._value_label("water")
        self.mix_lbl = self._value_label("mix")
        self.enzyme_lbl = self._value_label("enzyme")
        self.total_lbl = self._value_label("total")

        flag_cell = self._cell("flag")
        self.flag_lbl = tk.Label(
            flag_cell, text="", font=Theme.mono(8, "bold"),
            fg=Theme.TEXT_DIM, bg=self._bg, anchor="w", padx=6)
        self.flag_lbl.pack(fill="both", expand=True)
        self._bg_widgets.append(self.flag_lbl)

        del_cell = self._cell("del")
        self.del_btn = tk.Button(
            del_cell, text="×", command=lambda: app._delete_row(self),
            font=Theme.mono(10, "bold"), fg=Theme.TEXT_DIM, bg=self._bg,
            activeforeground=Theme.BG, activebackground=Theme.WARN,
            relief="flat", bd=0, cursor="hand2", padx=0, pady=0)
        self.del_btn.pack(fill="both", expand=True)
        self._bg_widgets.append(self.del_btn)
        _hover(self.del_btn, Theme.WARN, Theme.TEXT_DIM)

        self.var.trace_add("write", self._on_text)
        self.entry.bind("<Return>", self._on_enter)
        self.entry.bind("<KP_Enter>", self._on_enter)
        self.entry.bind("<Down>", self._on_down)
        self.entry.bind("<Up>", self._on_up)
        self.entry.bind("<Tab>", self._on_tab)
        self.entry.bind("<Shift-Tab>", self._on_shift_tab)
        self.entry.bind("<ISO_Left_Tab>", self._on_shift_tab)
        self.entry.bind("<FocusIn>", self._on_focus)
        self.entry.bind("<<Paste>>", self._on_paste)

        self.set_blank()
        self.set_index(index)

    # ── widget helpers ───────────────────────────────────────────────────────

    def _cell(self, key: str) -> tk.Frame:
        cell = tk.Frame(self.frame, width=COL_WIDTHS[key], bg=self._bg)
        cell.pack(side="left", fill="y")
        cell.pack_propagate(False)
        self._bg_widgets.append(cell)
        return cell

    def _value_label(self, key: str) -> tk.Label:
        cell = self._cell(key)
        lbl = tk.Label(cell, text="—", font=Theme.mono(9),
                       fg=Theme.TEXT_DIM, bg=self._bg, anchor="center")
        lbl.pack(fill="both", expand=True)
        self._bg_widgets.append(lbl)
        return lbl

    # ── events ───────────────────────────────────────────────────────────────

    def _on_text(self, *_args):
        self.app._row_text_changed(self)

    def _on_enter(self, _event=None):
        self.app._enter_row(self)
        return "break"

    def _on_down(self, _event=None):
        self.app._move_focus(self, 1)
        return "break"

    def _on_up(self, _event=None):
        self.app._move_focus(self, -1)
        return "break"

    def _on_tab(self, _event=None):
        self.app._move_focus(self, 1)
        return "break"

    def _on_shift_tab(self, _event=None):
        self.app._move_focus(self, -1)
        return "break"

    def _on_focus(self, _event=None):
        self.app._on_row_focus(self)

    def _on_paste(self, _event=None):
        return self.app._handle_paste(self)

    # ── display state ────────────────────────────────────────────────────────

    def set_index(self, index: int):
        self.index = index
        self.num_lbl.config(text=f"{index + 1:02d}")
        self._set_bg(Theme.PANEL if index % 2 == 0 else Theme.PANEL_ALT)

    def _set_bg(self, bg: str):
        self._bg = bg
        for widget in self._bg_widgets:
            try:
                widget.configure(bg=bg)
            except tk.TclError:
                pass

    def _set_input_state(self, state: str):
        if state == "invalid":
            self.entry.configure(
                highlightbackground=Theme.WARN,
                highlightcolor=Theme.WARN,
                fg=Theme.WARN)
        else:
            self.entry.configure(
                highlightbackground=Theme.BORDER,
                highlightcolor=Theme.ACCENT,
                fg=Theme.TEXT)

    def _clear_values(self):
        for lbl in (self.sample_lbl, self.water_lbl, self.mix_lbl,
                    self.enzyme_lbl, self.total_lbl):
            lbl.config(text="—", fg=Theme.TEXT_DIM)
        self.flag_lbl.config(text="", fg=Theme.TEXT_DIM)

    def set_blank(self):
        self.result = None
        self._clear_values()
        self._set_input_state("blank")

    def set_invalid(self):
        self.result = None
        self._clear_values()
        self.flag_lbl.config(text="INVALID", fg=Theme.WARN)
        self._set_input_state("invalid")

    def set_result(self, result: MixResult):
        self.result = result
        self.sample_lbl.config(
            text=f"{result.sample_ul:.2f}",
            fg=Theme.WARN if result.status == "LOW VOL" else Theme.TEXT)
        self.water_lbl.config(
            text=f"{result.water_ul:.2f}",
            fg=Theme.WARN if result.water_ul < 0 else Theme.TEXT)
        self.mix_lbl.config(text=f"{result.mix_ul:.2f}", fg=Theme.TEXT)
        self.enzyme_lbl.config(text=f"{result.enzyme_ul:.2f}", fg=Theme.TEXT)
        self.total_lbl.config(text=f"{result.total_ul:.2f}", fg=Theme.TEXT_DIM)
        if result.status == "OK":
            self.flag_lbl.config(text="OK", fg=Theme.ACCENT2)
        else:
            self.flag_lbl.config(text=result.status, fg=Theme.WARN)
        self._set_input_state("ok")

    def destroy(self):
        self.frame.destroy()


# ─────────────────────────────────────────────────────────────────────────────
#  APPLICATION
# ─────────────────────────────────────────────────────────────────────────────

class RTPCRMixer:

    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings = ReactionSettings()
        self.rows: List[SampleRow] = []
        self._suspend = 0
        self._settings_valid = True
        self._focused_row: Optional[SampleRow] = None

        apply_theme(root, title="RT-PCR Mixer — qPCR Other Tools",
                    width=1050, height=700)

        Header(
            root,
            subtitle="Other Tools — RT-PCR Mixer",
            badge="Other",
            badge_color=ACCENT,
            on_back=root.destroy,
        ).pack(fill="x")

        self.status = StatusBar(
            root, left_text="RT_PCR_MIXER.PY  //  OTHER TOOLS")
        self.status.pack(fill="x", side="bottom")
        self.status.set_right("READY", Theme.ACCENT2)

        main = tk.Frame(root, bg=Theme.BG)
        main.pack(fill="both", expand=True, padx=16, pady=12)

        settings_outer = PanelFrame(main, title="Reaction Settings",
                                    accent=ACCENT)
        settings_outer.configure(width=310)
        settings_outer.pack(side="left", fill="y", padx=(0, 10))
        settings_outer.pack_propagate(False)
        self._build_settings(settings_outer.body)

        table_outer = PanelFrame(main, title="Sample Mix",
                                 accent=Theme.ACCENT2)
        table_outer.pack(side="left", fill="both", expand=True)
        self._build_table(table_outer.body)

        self._add_row(focus=False)
        self._on_settings_changed()
        self.root.after(120, lambda: self._focus_row(0))

    # ── SETTINGS PANEL ───────────────────────────────────────────────────────

    def _build_settings(self, parent: tk.Frame):
        bg = parent.cget("bg")
        self._setting_entries = {}
        self._adv_open = False

        self._total_var = tk.StringVar(value="20")
        self._mass_var = tk.StringVar(value="1.0")
        self._mix_var = tk.StringVar(value="20")
        self._enz_var = tk.StringVar(value="5")
        self._precision_var = tk.StringVar(value="0.1 µL")
        self._excess_var = tk.StringVar(value="10")

        self._field(parent, "TOTAL REACTION VOLUME (µL)",
                    self._total_var, "total")
        self._field(parent, "RNA MASS / REACTION (µg)",
                    self._mass_var, "mass")

        self._adv_btn = tk.Button(
            parent, text="▸ ADVANCED", command=self._toggle_advanced,
            font=Theme.mono(8, "bold"), fg=Theme.TEXT_DIM, bg=bg,
            activeforeground=ACCENT, activebackground=bg,
            relief="flat", bd=0, cursor="hand2", anchor="w", padx=0, pady=4)
        self._adv_btn.pack(fill="x", pady=(6, 0))

        self._adv_body = tk.Frame(parent, bg=bg)
        self._field(self._adv_body, "5× iSCRIPT (% OF TOTAL)",
                    self._mix_var, "mix")
        self._field(self._adv_body, "iSCRIPT ENZYME (% OF TOTAL)",
                    self._enz_var, "enzyme")

        tk.Label(self._adv_body, text="PIPETTE ROUNDING",
                 font=Theme.mono(7), fg=Theme.TEXT_DIM, bg=bg,
                 anchor="w").pack(fill="x", pady=(8, 2))
        self._precision_combo = ttk.Combobox(
            self._adv_body, textvariable=self._precision_var,
            values=["0.5 µL", "0.1 µL", "0.01 µL"],
            state="readonly", font=Theme.mono(9))
        self._precision_combo.pack(fill="x", ipady=2)

        self._field(self._adv_body, "MASTER MIX EXCESS (%)",
                    self._excess_var, "excess")

        tk.Label(
            self._adv_body,
            text="Defaults: 20% / 5% for Bio-Rad iScript.",
            font=Theme.mono(7), fg=Theme.TEXT_DIM, bg=bg,
            anchor="w", justify="left", wraplength=270,
        ).pack(fill="x", pady=(6, 0))

        self._settings_msg = tk.Label(
            parent, text="", font=Theme.mono(7), fg=Theme.WARN, bg=bg,
            anchor="w", justify="left", wraplength=270)
        self._settings_msg.pack(fill="x", pady=(6, 0))

        # Bottom buttons (packed before the hint box so hint sits above them)
        buttons = tk.Frame(parent, bg=bg)
        buttons.pack(side="bottom", fill="x")
        StyledButton(
            buttons, "↓  EXPORT CSV", command=self._export_csv,
            accent=ACCENT, width=24,
        ).pack(fill="x", pady=(0, 6))
        StyledButton(
            buttons, "COPY CSV", command=self._copy_csv,
            accent=Theme.ACCENT2, width=24,
        ).pack(fill="x", pady=(0, 6))
        StyledButton(
            buttons, "CLEAR ALL", command=self._clear_all,
            accent=Theme.WARN, width=24,
        ).pack(fill="x")

        hint_box = tk.Frame(
            parent, bg=Theme.PANEL_ALT,
            highlightbackground=Theme.BORDER, highlightthickness=1)
        hint_box.pack(side="bottom", fill="x", pady=(8, 8))
        hint_inner = tk.Frame(hint_box, bg=Theme.PANEL_ALT)
        hint_inner.pack(fill="x", padx=10, pady=8)
        hint_inner.columnconfigure(1, weight=1)

        def hint_row(row: int, label: str):
            tk.Label(hint_inner, text=label, font=Theme.mono(7),
                     fg=Theme.TEXT_DIM, bg=Theme.PANEL_ALT,
                     anchor="w").grid(row=row, column=0, sticky="w",
                                      pady=1)
            value = tk.Label(hint_inner, text="—", font=Theme.mono(8, "bold"),
                             fg=ACCENT, bg=Theme.PANEL_ALT, anchor="e")
            value.grid(row=row, column=1, sticky="e", pady=1)
            return value

        self._min_conc_lbl = hint_row(0, "MIN CONC.")
        self._max_sample_lbl = hint_row(1, "MAX SAMPLE")
        self._mix_hint_lbl = hint_row(2, "5× / ENZYME")

        tk.Label(
            hint_inner,
            text="sample = mass × 1000 / conc.   water balances to total.",
            font=Theme.mono(7), fg=Theme.TEXT_DIM, bg=Theme.PANEL_ALT,
            anchor="w", justify="left", wraplength=260,
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))

        for var in (self._total_var, self._mass_var, self._mix_var,
                    self._enz_var, self._precision_var, self._excess_var):
            var.trace_add("write", self._on_settings_changed)

    def _field(self, parent: tk.Frame, label: str,
               var: tk.StringVar, key: str) -> tk.Entry:
        bg = parent.cget("bg")
        tk.Label(parent, text=label, font=Theme.mono(7), fg=Theme.TEXT_DIM,
                 bg=bg, anchor="w").pack(fill="x", pady=(8, 2))
        entry = tk.Entry(
            parent, textvariable=var, font=Theme.mono(10), justify="right",
            bg=Theme.PANEL_ALT, fg=Theme.TEXT, insertbackground=Theme.ACCENT,
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=Theme.BORDER, highlightcolor=Theme.ACCENT)
        entry.pack(fill="x", ipady=4)
        entry.bind("<Return>", self._settings_enter)
        entry.bind("<KP_Enter>", self._settings_enter)
        self._setting_entries[key] = entry
        return entry

    def _settings_enter(self, _event=None):
        self._focus_row(0)
        return "break"

    def _toggle_advanced(self):
        self._adv_open = not self._adv_open
        if self._adv_open:
            self._adv_body.pack(fill="x", pady=(2, 0),
                                after=self._adv_btn)
            self._adv_btn.config(text="▾ ADVANCED", fg=ACCENT)
        else:
            self._adv_body.pack_forget()
            self._adv_btn.config(text="▸ ADVANCED", fg=Theme.TEXT_DIM)

    # ── TABLE PANEL ──────────────────────────────────────────────────────────

    def _build_table(self, parent: tk.Frame):
        bg = parent.cget("bg")

        toolbar = tk.Frame(parent, bg=bg)
        toolbar.pack(fill="x", pady=(0, 6))
        tk.Label(
            toolbar, text="TYPE CONCENTRATION, PRESS ENTER",
            font=Theme.mono(7), fg=Theme.TEXT_DIM, bg=bg,
            anchor="w",
        ).pack(side="left")

        add_btn = tk.Button(
            toolbar, text="+ ADD ROW", command=self._add_row_clicked,
            font=Theme.mono(7, "bold"), fg=Theme.ACCENT2, bg=bg,
            activeforeground=Theme.BG, activebackground=Theme.ACCENT2,
            relief="flat", bd=1, highlightbackground=Theme.ACCENT2,
            highlightthickness=1, cursor="hand2", padx=8, pady=2)
        add_btn.pack(side="right")
        _hover(add_btn, Theme.BG, Theme.ACCENT2,
               bg_on=Theme.ACCENT2, bg_off=bg)

        header = tk.Frame(parent, bg=Theme.PANEL_ALT, height=24)
        header.pack(fill="x")
        header.pack_propagate(False)
        for key, width, text, anchor in COL_SPECS:
            cell = tk.Frame(header, width=width, bg=Theme.PANEL_ALT)
            cell.pack(side="left", fill="y")
            cell.pack_propagate(False)
            if text:
                tk.Label(
                    cell, text=text, font=Theme.mono(7, "bold"),
                    fg=Theme.TEXT_DIM, bg=Theme.PANEL_ALT, anchor=anchor,
                    padx=6 if key in ("num", "flag") else 0,
                ).pack(fill="both", expand=True)

        tk.Frame(parent, bg=Theme.BORDER, height=1).pack(fill="x")

        self._batch_frame = tk.Frame(
            parent, bg=Theme.PANEL_ALT,
            highlightbackground=Theme.BORDER, highlightthickness=1)
        self._batch_frame.pack(side="bottom", fill="x", pady=(0, 6))
        self._batch_line1 = tk.Label(
            self._batch_frame, text="", font=Theme.mono(8),
            fg=Theme.TEXT, bg=Theme.PANEL_ALT, anchor="w", justify="left",
            wraplength=630)
        self._batch_line1.pack(fill="x", padx=10, pady=(6, 0))
        self._batch_line2 = tk.Label(
            self._batch_frame, text="", font=Theme.mono(8),
            fg=Theme.TEXT_DIM, bg=Theme.PANEL_ALT, anchor="w", justify="left",
            wraplength=630)
        self._batch_line2.pack(fill="x", padx=10, pady=(0, 6))

        self._row_hint = tk.Label(
            parent, text="", font=Theme.mono(8), fg=Theme.TEXT_DIM, bg=bg,
            anchor="w", justify="left", wraplength=630)
        self._row_hint.pack(side="bottom", fill="x", pady=(0, 4))

        self.scroll = ScrollFrame(parent, bg=Theme.PANEL)
        self.scroll.pack(fill="both", expand=True, pady=(2, 0))
        self.rows_inner = self.scroll.inner

    # ── SETTINGS VALIDATION ──────────────────────────────────────────────────

    def _read_settings(self) -> Optional[ReactionSettings]:
        errors = []
        ok = {}

        total = parse_number(self._total_var.get())
        ok["total"] = total is not None
        if total is None:
            errors.append("Total volume must be a positive number.")

        mass = parse_number(self._mass_var.get())
        ok["mass"] = mass is not None
        if mass is None:
            errors.append("RNA mass must be a positive number.")

        mix_pct = parse_number(self._mix_var.get())
        enz_pct = parse_number(self._enz_var.get())
        ratio_ok = True
        if mix_pct is None or not (0 < mix_pct < 100):
            errors.append("5× iScript % must be between 0 and 100.")
            ratio_ok = False
        if enz_pct is None or not (0 < enz_pct < 100):
            errors.append("iScript enzyme % must be between 0 and 100.")
            ratio_ok = False
        if (mix_pct is not None and enz_pct is not None
                and mix_pct + enz_pct >= 100):
            errors.append("5× iScript + enzyme must total less than 100%.")
            ratio_ok = False
        ok["mix"] = ratio_ok
        ok["enzyme"] = ratio_ok

        precision = parse_number(self._precision_var.get())
        if precision is None:
            errors.append("Pipette rounding must be a positive number.")

        excess = parse_number(self._excess_var.get(), allow_zero=True)
        ok["excess"] = excess is not None
        if excess is None:
            errors.append("Excess must be zero or greater.")

        for key, valid in ok.items():
            self._mark_setting(key, valid)

        if errors:
            self._settings_msg.config(text=errors[0])
            return None

        self._settings_msg.config(text="")
        return ReactionSettings(
            total_volume=total,
            rna_mass_ug=mass,
            mix_fraction=mix_pct / 100.0,
            enzyme_fraction=enz_pct / 100.0,
            precision=precision,
            excess_pct=excess,
        )

    def _mark_setting(self, key: str, valid: bool):
        entry = self._setting_entries.get(key)
        if entry is None:
            return
        entry.configure(
            highlightbackground=Theme.BORDER if valid else Theme.WARN,
            highlightcolor=Theme.ACCENT if valid else Theme.WARN,
        )

    def _on_settings_changed(self, *_args):
        if self._suspend:
            return
        new_settings = self._read_settings()
        if new_settings is None:
            self._settings_valid = False
            self._update_settings_hints(None)
            self.status.set_right("CHECK SETTINGS", Theme.WARN)
            self.status.set_dot(Theme.WARN)
            return
        self._settings_valid = True
        self.settings = new_settings
        self._update_settings_hints(new_settings)
        self._recalc_all()

    def _update_settings_hints(self, settings: Optional[ReactionSettings]):
        if settings is None:
            self._min_conc_lbl.config(text="—")
            self._max_sample_lbl.config(text="—")
            self._mix_hint_lbl.config(text="—")
            return

        mass_ng = settings.rna_mass_ug * 1000.0
        mix = round_to(settings.total_volume * settings.mix_fraction, 0.01)
        enzyme = round_to(settings.total_volume * settings.enzyme_fraction, 0.01)
        max_sample = settings.total_volume - mix - enzyme

        self._max_sample_lbl.config(text=f"{max_sample:.2f} µL")
        self._mix_hint_lbl.config(text=f"{mix:.2f} / {enzyme:.2f} µL")
        if max_sample > 0:
            self._min_conc_lbl.config(text=f"{mass_ng / max_sample:.1f} ng/µL")
        else:
            self._min_conc_lbl.config(text="—")

    # ── ROW LIFECYCLE ────────────────────────────────────────────────────────

    def _add_row(self, focus: bool = False) -> SampleRow:
        row = SampleRow(self, len(self.rows))
        self.rows.append(row)
        self._renumber()
        if focus:
            self._focus_row(len(self.rows) - 1)
        return row

    def _add_row_clicked(self):
        if self.rows and not self.rows[-1].var.get().strip():
            self._focus_row(len(self.rows) - 1)
        else:
            self._add_row(focus=True)

    def _renumber(self):
        for index, row in enumerate(self.rows):
            row.set_index(index)

    def _recalc_row(self, row: SampleRow):
        text = row.var.get().strip()
        if not text:
            row.set_blank()
            return
        concentration = parse_number(text)
        if concentration is None:
            row.set_invalid()
            return
        row.set_result(compute_mix(concentration, self.settings))

    def _recalc_all(self):
        for row in self.rows:
            self._recalc_row(row)
        self._update_batch()
        self._update_status()
        if self._focused_row is not None:
            try:
                if self._focused_row.frame.winfo_exists():
                    self._show_row_hint(self._focused_row)
            except tk.TclError:
                pass

    def _row_text_changed(self, row: SampleRow):
        if self._suspend:
            return
        self._recalc_row(row)
        if self.rows and row is self.rows[-1] and row.var.get().strip():
            self._add_row(focus=False)
        self._update_batch()
        self._update_status()
        if self._is_row_focused(row):
            self._show_row_hint(row)

    def _enter_row(self, row: SampleRow):
        text = row.var.get().strip()
        if not text:
            return
        concentration = parse_number(text)
        if concentration is None:
            self._recalc_row(row)
            self._show_row_hint(row)
            flash_message(
                self.root,
                "Enter a positive concentration, e.g. 125.5",
                color=Theme.WARN,
            )
            return
        clean = format_conc(concentration)
        if row.var.get().strip() != clean:
            row.var.set(clean)
        index = self.rows.index(row)
        self._focus_row(index + 1)

    def _move_focus(self, row: SampleRow, delta: int):
        index = self.rows.index(row) + delta
        if index < 0:
            index = 0
        if index >= len(self.rows):
            self._add_row(focus=False)
            index = len(self.rows) - 1
        self._focus_row(index)

    def _focus_row(self, index: int):
        if not self.rows:
            self._add_row(focus=False)
        index = max(0, min(index, len(self.rows) - 1))
        row = self.rows[index]

        def do_focus():
            try:
                if row.frame.winfo_exists():
                    row.entry.focus_set()
                    row.entry.icursor("end")
                    self.scroll.see(row.frame)
            except tk.TclError:
                pass

        self.root.after_idle(do_focus)

    def _on_row_focus(self, row: SampleRow):
        self._focused_row = row
        self._show_row_hint(row)
        self.root.after_idle(lambda: self.scroll.see(row.frame))

    def _is_row_focused(self, row: SampleRow) -> bool:
        try:
            return self.root.focus_get() == row.entry
        except (tk.TclError, KeyError):
            return False

    def _show_row_hint(self, row: SampleRow):
        text = row.var.get().strip()
        sample_no = row.index + 1
        if not text:
            message = (
                f"Sample {sample_no:02d} — enter concentration in ng/µL; "
                "press Enter for the next sample."
            )
            color = Theme.TEXT_DIM
        elif row.result is None:
            message = (
                f"Sample {sample_no:02d} — invalid concentration. "
                "Enter a positive number, e.g. 125.5."
            )
            color = Theme.WARN
        elif row.result.note:
            message = f"Sample {sample_no:02d} — {row.result.note}"
            color = Theme.WARN
        else:
            result = row.result
            message = (
                f"Sample {sample_no:02d} — sample {result.sample_ul:.2f} µL · "
                f"H2O {result.water_ul:.2f} µL · "
                f"5× {result.mix_ul:.2f} µL · "
                f"enzyme {result.enzyme_ul:.2f} µL"
            )
            color = Theme.TEXT_DIM
        self._row_hint.config(text=message, fg=color)

    def _delete_row(self, row: SampleRow):
        if len(self.rows) == 1:
            self._suspend += 1
            try:
                row.var.set("")
            finally:
                self._suspend -= 1
            self._recalc_row(row)
            self._update_batch()
            self._update_status()
            self._focus_row(0)
            return

        index = self.rows.index(row)
        self.rows.pop(index)
        row.destroy()
        if not self.rows or self.rows[-1].var.get().strip():
            self._add_row(focus=False)
        self._renumber()
        self._recalc_all()
        self._focus_row(min(index, len(self.rows) - 1))

    def _clear_all(self):
        if any(row.var.get().strip() for row in self.rows):
            if not messagebox.askyesno(
                    "Clear all",
                    "Remove all sample concentrations?",
                    parent=self.root):
                return
        self._suspend += 1
        try:
            for row in self.rows:
                row.destroy()
            self.rows = []
            self._add_row(focus=False)
        finally:
            self._suspend -= 1
        self._recalc_all()
        self._focus_row(0)

    # ── PASTE ────────────────────────────────────────────────────────────────

    def _handle_paste(self, row: SampleRow):
        try:
            data = self.root.clipboard_get()
        except tk.TclError:
            return None

        tokens = [t.strip() for t in re.split(r"[\r\n\t;]+", data)
                  if t.strip()]
        if len(tokens) <= 1:
            # Allow a whitespace-separated list if every token is numeric.
            words = data.split()
            parsed_words = [parse_number(w) for w in words]
            if len(words) > 1 and all(v is not None for v in parsed_words):
                tokens = words
            else:
                return None  # normal single-cell paste

        values = []
        skipped = 0
        for token in tokens:
            value = parse_number(token)
            if value is None:
                skipped += 1
            else:
                values.append(value)

        if not values:
            flash_message(self.root, "No numeric concentrations found.",
                          color=Theme.WARN)
            return "break"

        start = self.rows.index(row)
        self._suspend += 1
        try:
            while len(self.rows) < start + len(values):
                self._add_row(focus=False)
            for offset, value in enumerate(values):
                self.rows[start + offset].var.set(format_conc(value))
            self._add_row(focus=False)
        finally:
            self._suspend -= 1

        self._renumber()
        self._recalc_all()
        self._focus_row(min(start + len(values), len(self.rows) - 1))

        message = f"✓  PASTED {len(values)} CONCENTRATION"
        if len(values) != 1:
            message += "S"
        if skipped:
            message += f"  ·  SKIPPED {skipped} NON-NUMERIC"
        flash_message(self.root, message,
                      color=Theme.ACCENT2 if not skipped else Theme.WARN)
        return "break"

    # ── SUMMARY / STATUS ─────────────────────────────────────────────────────

    def _update_batch(self):
        results = [row.result for row in self.rows if row.result is not None]
        batch = compute_batch(results, self.settings)

        if batch.n == 0:
            line1 = "BATCH — no feasible samples yet"
            line2 = ""
        else:
            suffix = "s" if batch.n != 1 else ""
            line1 = (
                f"BATCH  {batch.n} sample{suffix}  ·  "
                f"5× iS {batch.mix_ul:.2f} µL"
            )
            if self.settings.excess_pct > 0:
                line1 += (
                    f" (+{self.settings.excess_pct:g}% = "
                    f"{batch.mix_prepared_ul:.2f})"
                )
            line1 += f"  ·  ENZYME {batch.enzyme_ul:.2f} µL"
            if self.settings.excess_pct > 0:
                line1 += (
                    f" (+{self.settings.excess_pct:g}% = "
                    f"{batch.enzyme_prepared_ul:.2f})"
                )
            line2 = (
                f"SAMPLE {batch.sample_ul:.2f} µL  ·  "
                f"H2O {batch.water_ul:.2f} µL  ·  "
                f"TOTAL {batch.total_ul:.2f} µL"
            )
            if batch.excluded:
                line2 += f"  ·  {batch.excluded} flagged row(s) excluded"

        self._batch_line1.config(text=line1)
        self._batch_line2.config(text=line2)

    def _update_status(self):
        if not self._settings_valid:
            self.status.set_right("CHECK SETTINGS", Theme.WARN)
            self.status.set_dot(Theme.WARN)
            return

        active = [row for row in self.rows if row.var.get().strip()]
        invalid = [row for row in active if row.result is None]
        warnings = [
            row for row in active
            if row.result is not None and row.result.status_level == "warn"
        ]

        if not active:
            text, color = "READY — TYPE A CONCENTRATION", Theme.ACCENT2
        elif invalid:
            text = f"{len(active)} ROW(S) · {len(invalid)} INVALID"
            color = Theme.WARN
        elif warnings:
            text = f"{len(active)} SAMPLE(S) · {len(warnings)} WARNING(S)"
            color = Theme.WARN
        else:
            text = f"{len(active)} SAMPLE(S) · READY"
            color = Theme.ACCENT2

        self.status.set_right(text, color)
        self.status.set_dot(color)

    # ── EXPORT ───────────────────────────────────────────────────────────────

    def _compact_rows(self):
        nonblank = [row for row in self.rows if row.var.get().strip()]
        blank = [row for row in self.rows if not row.var.get().strip()]
        for row in blank:
            row.destroy()
        self.rows = nonblank

        self._suspend += 1
        try:
            self._add_row(focus=False)
        finally:
            self._suspend -= 1
        self._renumber()

    def _prepare_export(self) -> Optional[List[SampleRow]]:
        if not self._settings_valid:
            flash_message(self.root, "Fix the reaction settings first.",
                          color=Theme.WARN)
            return None

        self._compact_rows()
        self._recalc_all()

        nonblank = [row for row in self.rows if row.var.get().strip()]
        if not nonblank:
            flash_message(self.root, "No samples to export.",
                          color=Theme.WARN)
            return None

        invalid = [row for row in nonblank if row.result is None]
        if invalid:
            flash_message(
                self.root,
                "Fix invalid concentrations before exporting.",
                color=Theme.WARN,
            )
            self._focus_row(self.rows.index(invalid[0]))
            return None

        return [row for row in nonblank if row.result is not None]

    def _csv_text(self) -> Optional[str]:
        rows = self._prepare_export()
        if rows is None:
            return None

        results = [row.result for row in rows]
        batch = compute_batch(results, self.settings)
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")

        writer.writerow([
            "Sample", "Concentration (ng/uL)", "Sample (uL)", "H2O (uL)",
            "5x iScript (uL)", "iScript Enzyme (uL)", "Total (uL)",
            "Status", "Note",
        ])
        for row in rows:
            result = row.result
            writer.writerow([
                f"{row.index + 1:02d}",
                f"{result.concentration:.2f}",
                f"{result.sample_ul:.2f}",
                f"{result.water_ul:.2f}",
                f"{result.mix_ul:.2f}",
                f"{result.enzyme_ul:.2f}",
                f"{result.total_ul:.2f}",
                result.status,
                result.note,
            ])

        writer.writerow([])
        writer.writerow([
            "TOTAL (feasible rows)", "",
            f"{batch.sample_ul:.2f}", f"{batch.water_ul:.2f}",
            f"{batch.mix_ul:.2f}", f"{batch.enzyme_ul:.2f}",
            f"{batch.total_ul:.2f}", "",
            f"{batch.excluded} row(s) excluded" if batch.excluded else "",
        ])

        writer.writerow([])
        writer.writerow(["BATCH SUMMARY"])
        writer.writerow(["Samples", batch.n])
        writer.writerow(["Prepared reactions (+excess)", f"{batch.prepared_reactions:.2f}"])
        writer.writerow(["5x iScript (uL)", f"{batch.mix_ul:.2f}"])
        writer.writerow([
            f"5x iScript +{self.settings.excess_pct:g}% (uL)",
            f"{batch.mix_prepared_ul:.2f}",
        ])
        writer.writerow(["iScript Enzyme (uL)", f"{batch.enzyme_ul:.2f}"])
        writer.writerow([
            f"iScript Enzyme +{self.settings.excess_pct:g}% (uL)",
            f"{batch.enzyme_prepared_ul:.2f}",
        ])
        writer.writerow(["H2O per-tube total (uL)", f"{batch.water_ul:.2f}"])
        writer.writerow(["Sample total (uL)", f"{batch.sample_ul:.2f}"])
        writer.writerow(["Total reaction volume (uL)", f"{batch.total_ul:.2f}"])

        writer.writerow([])
        writer.writerow(["SETTINGS"])
        writer.writerow(["Total reaction volume (uL)",
                         f"{self.settings.total_volume:g}"])
        writer.writerow(["RNA mass per reaction (ug)",
                         f"{self.settings.rna_mass_ug:g}"])
        writer.writerow(["5x iScript (% of total)",
                         f"{self.settings.mix_fraction * 100:g}"])
        writer.writerow(["iScript enzyme (% of total)",
                         f"{self.settings.enzyme_fraction * 100:g}"])
        writer.writerow(["Pipette rounding (uL)",
                         f"{self.settings.precision:g}"])
        writer.writerow(["Master mix excess (%)",
                         f"{self.settings.excess_pct:g}"])
        writer.writerow(["Generated", datetime.now().strftime("%Y-%m-%d %H:%M")])

        return buffer.getvalue()

    def _export_csv(self):
        text = self._csv_text()
        if text is None:
            return
        default_name = f"rt_pcr_mix_{datetime.now():%Y-%m-%d_%H%M}.csv"
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export RT-PCR mix",
            defaultextension=".csv",
            initialfile=default_name,
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as handle:
                handle.write(text)
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc), parent=self.root)
            return
        flash_message(self.root, "✓  CSV EXPORTED", color=Theme.ACCENT2)
        self.status.set_right(f"EXPORTED: {Path(path).name}", Theme.ACCENT2)
        self.status.set_dot(Theme.ACCENT2)

    def _copy_csv(self):
        text = self._csv_text()
        if text is None:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update()
        flash_message(self.root, "✓  CSV COPIED TO CLIPBOARD",
                      color=Theme.ACCENT2)
        self.status.set_right("CSV COPIED", Theme.ACCENT2)
        self.status.set_dot(Theme.ACCENT2)


# ─────────────────────────────────────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def main():
    root = tk.Tk()
    RTPCRMixer(root)
    root.mainloop()


if __name__ == "__main__":
    main()
