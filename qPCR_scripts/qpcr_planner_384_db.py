"""
qpcr_planner_384_db.py — Headless data layer for the 384-well qPCR Planner.

Naming convention:
    qpcr_planner_384.py     — GUI application
    qpcr_planner_384_db.py  — this file, headless data layer

Project structure on disk:
    <project_dir>/
        project.json          — all plate data, conditions, metadata
        recipe_<timestamp>.csv — exported master-mix recipe
        plate_<name>_<timestamp>.png — exported plate images

project.json schema:
{
  "name":    "My Experiment",
  "created": "ISO timestamp",
  "modified":"ISO timestamp",
  "plates": [
    {
      "id":    "plate-uuid",
      "name":  "Plate 1",
      "wells": {                        // keys = "A01"…"P24"
        "A01": {"gene": "GAPDH", "condition": "ctrl", "blank": false},
        ...
      }
    }
  ],
  "conditions": ["ctrl", "treatment_A", "treatment_B"],
  "gene_colors": {"GAPDH": "#4e79a7", ...}   // auto-assigned, persisted
}
"""

import copy
import csv
import json
import math
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path


# ─── constants ────────────────────────────────────────────────────────────────
ROWS    = list("ABCDEFGHIJKLMNOP")          # 16 rows
COLS    = [f"{c:02d}" for c in range(1, 25)] # 24 cols  → 384 wells
ALL_WELLS = [f"{r}{c}" for r in ROWS for c in COLS]

PROJECT_FILE = "project.json"

# Default palette for gene color assignment (high-contrast, colorblind-friendly)
GENE_PALETTE = [
    "#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f",
    "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac",
    "#00b4d8", "#90e0ef", "#d62828", "#f77f00", "#fcbf49",
    "#a8dadc", "#457b9d", "#e63946", "#2a9d8f", "#e9c46a",
]

BLANK_COLOR  = "#b0b0b0"
EMPTY_COLOR  = "#ffffff"


# ─── helpers ──────────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def _ts_short() -> str:
    """Short local timestamp for filenames."""
    return datetime.now().strftime("%Y%m%d_%H%M%S")

def _new_plate(name: str = "Plate 1") -> dict:
    return {"id": str(uuid.uuid4()), "name": name, "wells": {}}

def well_is_empty(well: dict | None) -> bool:
    if not well:
        return True
    return not well.get("gene") and not well.get("condition") and not well.get("blank")


# ─── Project ──────────────────────────────────────────────────────────────────

class PlannerProject:
    """
    Holds the in-memory state of a 384-well planner project.
    Call save() to persist; load() to read from disk.
    """

    def __init__(self, directory: Path | None = None):
        self._dir: Path | None = directory
        self.name: str = "New Project"
        self.created: str  = _now()
        self.modified: str = _now()
        self.plates: list[dict]   = [_new_plate("Plate 1")]
        self.conditions: list[str] = []
        self.gene_colors: dict[str, str] = {}
        self._palette_idx: int = 0

    # ── file I/O ──────────────────────────────────────────────────────────────

    @property
    def directory(self) -> Path | None:
        return self._dir

    @property
    def path(self) -> Path | None:
        return self._dir / PROJECT_FILE if self._dir else None

    def set_directory(self, directory: Path):
        self._dir = Path(directory)

    @classmethod
    def load(cls, directory: Path) -> "PlannerProject":
        p = cls(Path(directory))
        proj_file = p.path
        if not proj_file or not proj_file.exists():
            raise FileNotFoundError(f"project.json not found in {directory}")
        data = json.loads(proj_file.read_text(encoding="utf-8"))
        p.name       = data.get("name", "Untitled")
        p.created    = data.get("created", _now())
        p.modified   = data.get("modified", _now())
        p.plates     = data.get("plates", [_new_plate()])
        p.conditions = data.get("conditions", [])
        p.gene_colors= data.get("gene_colors", {})
        p._palette_idx = len(p.gene_colors)
        return p

    def save(self):
        if not self._dir:
            raise RuntimeError("Project has no directory — call set_directory() first.")
        self._dir.mkdir(parents=True, exist_ok=True)
        self.modified = _now()
        data = {
            "name":        self.name,
            "created":     self.created,
            "modified":    self.modified,
            "plates":      self.plates,
            "conditions":  self.conditions,
            "gene_colors": self.gene_colors,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False),
                       encoding="utf-8")
        shutil.move(str(tmp), str(self.path))

    # ── color assignment ──────────────────────────────────────────────────────

    def color_for_gene(self, gene: str) -> str:
        """Return (and persist) a consistent color for a gene name."""
        if gene not in self.gene_colors:
            color = GENE_PALETTE[self._palette_idx % len(GENE_PALETTE)]
            self.gene_colors[gene] = color
            self._palette_idx += 1
        return self.gene_colors[gene]

    # ── plate helpers ─────────────────────────────────────────────────────────

    def plate_by_id(self, plate_id: str) -> dict | None:
        for p in self.plates:
            if p["id"] == plate_id:
                return p
        return None

    def add_plate(self, name: str = "") -> dict:
        name = name or f"Plate {len(self.plates) + 1}"
        plate = _new_plate(name)
        self.plates.append(plate)
        return plate

    def remove_plate(self, plate_id: str) -> bool:
        before = len(self.plates)
        self.plates = [p for p in self.plates if p["id"] != plate_id]
        return len(self.plates) < before

    def rename_plate(self, plate_id: str, new_name: str):
        p = self.plate_by_id(plate_id)
        if p:
            p["name"] = new_name.strip() or p["name"]

    def plate_is_empty(self, plate_id: str) -> bool:
        p = self.plate_by_id(plate_id)
        return p is not None and not p.get("wells")

    # ── well helpers ──────────────────────────────────────────────────────────

    def set_well(self, plate_id: str, well: str,
                 gene: str = "", condition: str = "", blank: bool = False):
        p = self.plate_by_id(plate_id)
        if p is None:
            return
        if not gene and not condition and not blank:
            p["wells"].pop(well, None)
        else:
            p["wells"][well] = {
                "gene":      gene,
                "condition": condition,
                "blank":     blank,
            }
            if gene:
                self.color_for_gene(gene)   # ensure color registered

    def get_well(self, plate_id: str, well: str) -> dict | None:
        p = self.plate_by_id(plate_id)
        return p["wells"].get(well) if p else None

    def clear_wells(self, plate_id: str, wells: list[str]):
        p = self.plate_by_id(plate_id)
        if p:
            for w in wells:
                p["wells"].pop(w, None)

    def clear_plate(self, plate_id: str):
        p = self.plate_by_id(plate_id)
        if p:
            p["wells"] = {}

    # ── condition helpers ─────────────────────────────────────────────────────

    def add_condition(self, name: str) -> bool:
        name = name.strip()
        if not name or name in self.conditions:
            return False
        self.conditions.append(name)
        return True

    def rename_condition(self, old: str, new: str) -> bool:
        new = new.strip()
        if not new or new == old:
            return False
        if new in self.conditions:
            return False
        idx = self.conditions.index(old) if old in self.conditions else -1
        if idx < 0:
            return False
        self.conditions[idx] = new
        # update all wells
        for plate in self.plates:
            for well in plate["wells"].values():
                if well.get("condition") == old:
                    well["condition"] = new
        return True

    def remove_condition(self, name: str):
        if name in self.conditions:
            self.conditions.remove(name)
        # clear from wells
        for plate in self.plates:
            for well in plate["wells"].values():
                if well.get("condition") == name:
                    well["condition"] = ""

    # ── CSV import ────────────────────────────────────────────────────────────

    # ── CSV cell address helpers ──────────────────────────────────────────────

    @staticmethod
    def _parse_cell(addr: str) -> tuple[int, int]:
        """
        Parse an Excel-style cell address into (row_index, col_index), both 1-based.
        Excel convention: letters = column, number = row.
            "B3"  → row 3,  col 2
            "Y18" → row 18, col 25
            "A1"  → row 1,  col 1
            "P24" → row 24, col 16
        Raises ValueError on bad input.
        """
        addr = addr.strip().upper()
        i = 0
        while i < len(addr) and addr[i].isalpha():
            i += 1
        if i == 0 or i == len(addr):
            raise ValueError(f"Cannot parse cell address: {addr!r}")

        letters = addr[:i]
        digits  = addr[i:]

        if not digits.isdigit():
            raise ValueError(f"Cannot parse cell address: {addr!r}")

        # letters → 1-based column index (A=1, B=2, … Z=26, AA=27, …)
        col_idx = 0
        for ch in letters:
            col_idx = col_idx * 26 + (ord(ch) - ord('A') + 1)

        # digits → 1-based row index
        row_idx = int(digits)

        return row_idx, col_idx

    def import_csv_as_plate(self, csv_path: Path,
                             top_left: str, bottom_right: str,
                             plate_id: str | None = None
                             ) -> tuple[dict, list[str]]:
        """
        Import a CSV template into a plate.

        top_left / bottom_right are Excel-style CSV cell addresses, e.g.:
            "A1", "B3", "Y18", "AA1"  — any row letter(s) + column number.
        The selected block must cover exactly 384 cells (16 rows × 24 cols,
        or 24 rows × 16 cols — orientation is auto-detected).

        Cell text → condition; "B" / "BLK" / "BLANK" (case-insensitive) → blank.
        Returns (plate, warnings).
        """
        warnings: list[str] = []

        # ── parse cell addresses ───────────────────────────────────────────────
        try:
            r1, c1 = self._parse_cell(top_left)
            r2, c2 = self._parse_cell(bottom_right)
        except ValueError as e:
            raise ValueError(str(e))

        if r2 < r1 or c2 < c1:
            raise ValueError(
                f"Bottom-right cell ({bottom_right}) must be below and to the "
                f"right of top-left cell ({top_left}).")

        n_rows = r2 - r1 + 1   # CSV rows in block  (= plate cols for normal orientation)
        n_cols = c2 - c1 + 1   # CSV cols in block  (= plate rows for normal orientation)
        n_cells = n_rows * n_cols

        if n_cells != 384:
            raise ValueError(
                f"Selected range {top_left}:{bottom_right} covers "
                f"{n_rows} rows × {n_cols} cols = {n_cells} cells, "
                f"but exactly 384 are required (16 plate-rows × 24 plate-cols).\n"
                f"Please re-enter the top-left and bottom-right corners.")

        # ── read CSV ──────────────────────────────────────────────────────────
        with open(csv_path, newline="", encoding="utf-8-sig") as f:
            raw = list(csv.reader(f))

        if len(raw) <= r2:
            raise ValueError(
                f"CSV only has {len(raw)} row(s) but the range needs row "
                f"{r2 + 1} (bottom-right = {bottom_right}).")

        # Extract the rectangular block  [n_rows][n_cols]
        block = []
        for ri in range(r1, r2 + 1):
            row_data = raw[ri] if ri < len(raw) else []
            block.append(row_data[c1:c2 + 1])

        # ── map block onto plate ───────────────────────────────────────────────
        # In Excel the template is laid out with plate-columns as spreadsheet
        # columns and plate-rows as spreadsheet rows.
        # So block[spreadsheet_row][spreadsheet_col]
        #      = block[plate_row_idx][plate_col_idx]
        # n_rows must be 16 (plate rows A-P) and n_cols must be 24 (plate cols 1-24).
        # If the user gave a 24-row × 16-col block (transposed), flip it.
        if n_rows == 24 and n_cols == 16:
            block = [list(col_vals) for col_vals in zip(*block)]
            n_rows, n_cols = 16, 24
            warnings.append(
                "Block is 24 rows × 16 cols — automatically transposed "
                "to 16 rows × 24 cols.")

        # ── create or clear plate ─────────────────────────────────────────────
        if plate_id:
            plate = self.plate_by_id(plate_id)
            if plate:
                plate["wells"] = {}
        else:
            plate = self.add_plate()
            plate_id = plate["id"]

        new_conditions: set[str] = set()
        for ri, row_letter in enumerate(ROWS):          # 0-15 → A-P
            row_data = block[ri] if ri < len(block) else []
            for ci, col_num in enumerate(range(1, 25)):  # 1-24
                cell_text = row_data[ci].strip() if ci < len(row_data) else ""
                if not cell_text:
                    continue
                well_id = f"{row_letter}{col_num:02d}"
                if cell_text.upper() in ("B", "BLK", "BLANK"):
                    self.set_well(plate_id, well_id, blank=True)
                else:
                    self.set_well(plate_id, well_id, condition=cell_text)
                    new_conditions.add(cell_text)

        for c in sorted(new_conditions):
            self.add_condition(c)

        return plate, warnings

    # ── master mix calculation ─────────────────────────────────────────────────

    def calculate_master_mix(self, primer_db=None) -> list[dict]:
        """
        Calculate master-mix ingredients per gene across all plates.

        Returns a list of dicts (one per gene), sorted by gene name:
        {
            "gene":        str,
            "total_wells": int,    # occupied (non-blank) wells across all plates
            "n_reactions": int,    # total_wells + 10% margin (min +5)
            "sybr_uL":     float,  # 5 µL × n_reactions
            "fwd_uL":      float,  # calculated from primer DB or 0.5 µL default
            "rev_uL":      float,
            "water_uL":    float,  # 8 - sybr - fwd - rev per reaction × n_reactions
            "total_uL":    float,  # 8 µL × n_reactions (no sample)
            "sample_uL":   float,  # 2 µL × n_reactions
            "note":        str,    # warning if primer not found in DB
        }

        Volume per reaction = 10 µL total − 2 µL sample = 8 µL master mix:
            5.0 µL SybrGreen
            fwd primer volume  (stock dilution from DB, else 0.5 µL placeholder)
            rev primer volume  (stock dilution from DB, else 0.5 µL placeholder)
            water = 8 − 5.0 − fwd − rev
        """
        # Count wells per gene across all plates
        gene_counts: dict[str, int] = {}
        for plate in self.plates:
            for well in plate["wells"].values():
                gene = well.get("gene", "")
                if gene and not well.get("blank"):
                    gene_counts[gene] = gene_counts.get(gene, 0) + 1

        results = []
        for gene, count in sorted(gene_counts.items()):
            margin      = max(5, math.ceil(count * 0.10))
            n_reactions = count + margin
            sybr        = 5.0 * n_reactions

            fwd_uL_each = 0.5
            rev_uL_each = 0.5
            note        = ""

            if primer_db is not None:
                entry = primer_db.get(gene)
                if entry is None:
                    # try gene field match
                    all_entries = primer_db.all()
                    matches = [e for e in all_entries
                               if e.get("gene","").lower() == gene.lower()]
                    entry = matches[0] if matches else None

                if entry:
                    # µL of primer per reaction = final_nM / (stock_uM × 1000) × reaction_vol
                    # reaction master mix = 8 µL
                    reaction_vol = 10.0
                    stock_f = float(entry.get("stock_fwd_uM", 0) or 0)
                    stock_r = float(entry.get("stock_rev_uM", 0) or 0)
                    final_f = float(entry.get("final_fwd_nM", 0) or 0)
                    final_r = float(entry.get("final_rev_nM", 0) or 0)
                    if stock_f > 0 and final_f > 0:
                        fwd_uL_each = (final_f / (stock_f * 1000)) * reaction_vol
                    if stock_r > 0 and final_r > 0:
                        rev_uL_each = (final_r / (stock_r * 1000)) * reaction_vol
                else:
                    note = "Primer not found in DB — using 0.5 µL placeholder"

            fwd_total   = round(fwd_uL_each * n_reactions, 2)
            rev_total   = round(rev_uL_each * n_reactions, 2)
            sample_uL   = 2.0
            water_each  = 10.0 - 5.0 - fwd_uL_each - rev_uL_each - sample_uL
            water_total = round(water_each * n_reactions, 2)
            total_vol   = round(10.0 * n_reactions, 2)

            results.append({
                "gene":        gene,
                "total_wells": count,
                "n_reactions": n_reactions,
                "sybr_uL":     round(sybr, 2),
                "fwd_uL":      fwd_total,
                "rev_uL":      rev_total,
                "water_uL":    water_total,
                "total_uL":    total_vol,
                "sample_uL":   round(sample_uL * n_reactions, 2),
                "note":        note,
            })

        return results

    def export_recipe_csv(self, primer_db=None) -> Path:
        """Write master-mix recipe to CSV in project directory. Returns the path."""
        if not self._dir:
            raise RuntimeError("Project has no directory.")
        rows = self.calculate_master_mix(primer_db)
        fname = self._dir / f"recipe_{_ts_short()}.csv"
        with open(fname, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "Gene", "Occupied Wells", "Reactions (+margin)",
                "SybrGreen (uL)", "Fwd Primer (uL)", "Rev Primer (uL)",
                "Water (uL)", "Total MM (uL)", "Sample (uL)", "Notes",
            ])
            for r in rows:
                writer.writerow([
                    r["gene"], r["total_wells"], r["n_reactions"],
                    r["sybr_uL"], r["fwd_uL"], r["rev_uL"],
                    r["water_uL"], r["total_uL"], r["sample_uL"], r["note"],
                ])
        return fname
