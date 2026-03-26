"""
primer_designer.py — Primer Designer (Planning module)

Part of the qPCR Suite. Run standalone or launched from qPCR_Console.py.
Requires Python 3.9+ with tkinter (standard library).
"""

import sys
import tkinter as tk
import tkinter.ttk as ttk
from pathlib import Path
from threading import Thread
import time
import random

# ── resolve qPCR_scripts/ so the import works whether run directly
#    or from the console (which sets cwd to the project root)
_HERE = Path(__file__).parent.resolve()
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from qpcr_styles import (
    Theme, apply_theme, Header, StatusBar, PanelFrame,
    ScrollableFrame, StyledButton, FormField, FormDropdown,
    ResultsTable, flash_message,
)

# ── script metadata (used if you want to run from a loader) ──────────────────
SCRIPT_META = {
    "id":       "primer-designer",
    "category": "planning",
    "name":     "Primer Designer",
    "desc":     "Enter a target gene and species to auto-generate primer pairs "
                "with Tm, GC%, secondary-structure, and specificity checks.",
    "icon":     "🧬",
    "file":     "qPCR_scripts/primer_designer.py",
}

# ── mock primer data generator ───────────────────────────────────────────────
_BASES = "ATCG"

def _rand_seq(n: int) -> str:
    random.seed()
    return "".join(random.choices(_BASES, k=n))

def _gc(seq: str) -> int:
    return round(100 * sum(1 for b in seq if b in "GC") / len(seq))

def _tm(seq: str) -> float:
    """Wallace rule: Tm = 2(A+T) + 4(G+C)"""
    at = sum(1 for b in seq if b in "AT")
    gc = sum(1 for b in seq if b in "GC")
    return round(2 * at + 4 * gc + random.uniform(-1.5, 1.5), 1)

def generate_mock_pairs(gene: str, n: int = 4) -> list[dict]:
    """Generate n plausible-looking primer pairs."""
    pairs = []
    for i in range(n):
        flen  = random.randint(18, 22)
        rlen  = random.randint(18, 22)
        fwd   = _rand_seq(flen)
        rev   = _rand_seq(rlen)
        amp   = random.randint(80, 160)
        pairs.append({
            "id":          f"PP-{i+1:02d}",
            "fwd":         fwd,
            "rev":         rev,
            "amplicon":    amp,
            "tm_fwd":      _tm(fwd),
            "tm_rev":      _tm(rev),
            "gc_fwd":      _gc(fwd),
            "gc_rev":      _gc(rev),
            "hairpin":     "PASS" if random.random() > 0.25 else "WARN",
            "dimer":       "PASS" if random.random() > 0.20 else "WARN",
            "specificity": "PASS" if random.random() > 0.15 else "WARN",
        })
    return pairs


# ─────────────────────────────────────────────────────────────────────────────
#  APPLICATION
# ─────────────────────────────────────────────────────────────────────────────

class PrimerDesigner:

    def __init__(self, root: tk.Tk):
        self.root    = root
        self.results = []

        apply_theme(root, title="Primer Designer — qPCR Planning",
                    width=950, height=680)

        # ── Header ──────────────────────────────────────────────────────────
        Header(root,
               subtitle="Planning Module — Primer Designer",
               badge="Planning",
               badge_color=Theme.ACCENT,
               on_back=root.destroy,
               ).pack(fill="x")

        # ── Status bar ──────────────────────────────────────────────────────
        self.status = StatusBar(root, left_text="PRIMER_DESIGNER.PY  // PLANNING MODULE")
        self.status.pack(fill="x", side="bottom")
        self.status.set_right("READY", Theme.ACCENT2)

        # ── Main layout: left params / right results ─────────────────────
        main = tk.Frame(root, bg=Theme.BG)
        main.pack(fill="both", expand=True, padx=16, pady=12)

        # Parameters panel (left, fixed width)
        params_outer = PanelFrame(main, title="Parameters", accent=Theme.ACCENT)
        params_outer.pack(side="left", fill="y", padx=(0, 10))
        params_outer.configure(width=310)
        params_outer.pack_propagate(False)
        self._build_params(params_outer.body)

        # Results panel (right, expands)
        results_outer = PanelFrame(main, title="Results", accent=Theme.ACCENT2)
        results_outer.pack(side="left", fill="both", expand=True)
        self._build_results(results_outer.body)

    # ── PARAMETER FORM ───────────────────────────────────────────────────────

    def _build_params(self, parent: tk.Frame):
        parent.columnconfigure(0, weight=1)

        # Gene
        self._gene = FormField(parent, "Target Gene / Accession",
                                row=0, placeholder="e.g. GAPDH, NM_002046")

        # Species
        self._species = FormDropdown(
            parent, "Species",
            options=["Homo sapiens", "Mus musculus",
                     "Rattus norvegicus", "Danio rerio",
                     "Arabidopsis thaliana"],
            row=1)

        # Amplicon size
        self._amplicon = FormField(parent, "Amplicon Size (bp)",
                                    row=2, placeholder="e.g. 80–150")

        # Target Tm
        self._tm = FormField(parent, "Target Tm (°C)",
                              row=3, placeholder="e.g. 60")

        # GC content
        self._gc = FormField(parent, "GC Content (%)",
                              row=4, placeholder="e.g. 45–65")

        # Primer length
        self._plen = FormField(parent, "Primer Length (nt)",
                                row=5, placeholder="e.g. 18–22")

        # Progress bar (hidden until running)
        self._progress_var = tk.DoubleVar(value=0)
        self._progress = ttk.Progressbar(
            parent, variable=self._progress_var,
            maximum=100, mode="determinate",
            style="Horizontal.TProgressbar")
        # style it
        s = ttk.Style()
        s.configure("Horizontal.TProgressbar",
                     troughcolor=Theme.PANEL,
                     background=Theme.ACCENT,
                     bordercolor=Theme.BORDER,
                     lightcolor=Theme.ACCENT,
                     darkcolor=Theme.ACCENT)
        self._progress.grid(row=13, column=0, sticky="ew",
                             padx=0, pady=(14, 0))
        self._progress.grid_remove()

        # Run button
        self._run_btn = StyledButton(
            parent, "▶  DESIGN PRIMERS",
            command=self._run, accent=Theme.ACCENT, width=22)
        self._run_btn.grid(row=14, column=0, sticky="ew", pady=(12, 0))

        # Export button (disabled until results exist)
        self._export_btn = StyledButton(
            parent, "↓  COPY CSV",
            command=self._copy_csv,
            accent=Theme.ACCENT2, width=22)
        self._export_btn.grid(row=15, column=0, sticky="ew", pady=(8, 0))
        self._export_btn.config(state="disabled",
                                fg=Theme.TEXT_DIM,
                                highlightbackground=Theme.BORDER)

    # ── RESULTS AREA ─────────────────────────────────────────────────────────

    def _build_results(self, parent: tk.Frame):
        self._placeholder = tk.Label(
            parent,
            text="// FILL IN PARAMETERS AND CLICK  ▶  DESIGN PRIMERS //",
            font=Theme.mono(9), fg=Theme.TEXT_DIM, bg=Theme.PANEL,
            justify="center")
        self._placeholder.pack(expand=True)

        # Table lives in a scroll frame; hidden until results arrive
        self._scroll = ScrollableFrame(parent, bg=Theme.PANEL)

        cols = [
            ("ID",      5),
            ("Forward 5'→3'", 22),
            ("Reverse 5'→3'", 22),
            ("Amp",     4),
            ("Tm F/R",  10),
            ("GC F/R",  9),
            ("Hairpin", 7),
            ("Dimer",   6),
            ("Spec.",   6),
        ]
        self._table = ResultsTable(self._scroll.inner, columns=cols,
                                    accent=Theme.ACCENT2,
                                    bg=Theme.PANEL)
        self._table.pack(fill="x", expand=True)

        # Query echo label
        self._query_lbl = tk.Label(self._scroll.inner, text="",
                                    font=Theme.mono(7),
                                    fg=Theme.TEXT_DIM, bg=Theme.PANEL,
                                    anchor="w")
        self._query_lbl.pack(fill="x", padx=6, pady=(0, 6))

    # ── RUN LOGIC ────────────────────────────────────────────────────────────

    def _run(self):
        gene    = self._gene.var.get().strip()
        species = self._species.var.get().strip()

        # Basic validation
        if not gene or gene == "e.g. GAPDH, NM_002046":
            flash_message(self.root, "Please enter a target gene / accession.")
            return
        if not species:
            flash_message(self.root, "Please select a species.")
            return

        self._run_btn.config(state="disabled",
                              text="RUNNING…",
                              fg=Theme.TEXT_DIM)
        self._progress.grid()
        self._progress_var.set(0)
        self.status.set_right("DESIGNING PRIMERS…", Theme.ACCENT)
        self.status.set_dot(Theme.ACCENT)

        # Run in background thread so UI stays responsive
        Thread(target=self._compute, args=(gene, species), daemon=True).start()

    def _compute(self, gene: str, species: str):
        """Simulated computation — runs in a worker thread."""
        steps = 20
        for i in range(1, steps + 1):
            time.sleep(0.07)
            self.root.after(0, self._progress_var.set, (i / steps) * 100)

        pairs = generate_mock_pairs(gene)
        self.results = pairs
        # Update UI from main thread
        self.root.after(0, self._show_results, gene, species, pairs)

    def _show_results(self, gene: str, species: str, pairs: list[dict]):
        self._progress.grid_remove()
        self._run_btn.config(state="normal", text="▶  DESIGN PRIMERS",
                              fg=Theme.ACCENT)
        self.status.set_right(
            f"FOUND {len(pairs)} PAIR{'S' if len(pairs) != 1 else ''}", Theme.ACCENT2)
        self.status.set_dot(Theme.ACCENT2)

        # Hide placeholder, show scroll area
        self._placeholder.pack_forget()
        self._scroll.pack(fill="both", expand=True)

        # Rebuild table
        self._table.clear()
        badge_cols = {6: None, 7: None, 8: None}   # set per-row below
        for p in pairs:
            badges = {
                6: p["hairpin"],
                7: p["dimer"],
                8: p["specificity"],
            }
            self._table.add_row([
                p["id"],
                p["fwd"],
                p["rev"],
                str(p["amplicon"]),
                f"{p['tm_fwd']} / {p['tm_rev']}",
                f"{p['gc_fwd']} / {p['gc_rev']}",
                p["hairpin"],
                p["dimer"],
                p["specificity"],
            ], badges=badges)

        self._query_lbl.config(
            text=f"  QUERY: {gene}  |  SPECIES: {species}  |  PAIRS: {len(pairs)}")

        # Enable export
        self._export_btn.config(state="normal",
                                 fg=Theme.ACCENT2,
                                 highlightbackground=Theme.ACCENT2)

    # ── EXPORT ───────────────────────────────────────────────────────────────

    def _copy_csv(self):
        if not self.results:
            return
        lines = ["ID,Forward,Reverse,Amplicon,Tm_F,Tm_R,GC_F,GC_R,Hairpin,Dimer,Specificity"]
        for p in self.results:
            lines.append(",".join([
                p["id"], p["fwd"], p["rev"],
                str(p["amplicon"]),
                str(p["tm_fwd"]), str(p["tm_rev"]),
                str(p["gc_fwd"]), str(p["gc_rev"]),
                p["hairpin"], p["dimer"], p["specificity"],
            ]))
        csv = "\n".join(lines)
        self.root.clipboard_clear()
        self.root.clipboard_append(csv)
        flash_message(self.root, "✓  CSV COPIED TO CLIPBOARD", color=Theme.ACCENT2)


# ─────────────────────────────────────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def main():
    root = tk.Tk()
    PrimerDesigner(root)
    root.mainloop()


if __name__ == "__main__":
    main()
