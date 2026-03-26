"""
primer_database_db.py — Headless data access layer for the qPCR primer database.

Naming convention used across the suite:
    <script_name>.py        — GUI application (tkinter window)
    <script_name>_db.py     — Headless data layer (no GUI, importable by any script)

This module is the single interface for reading and writing primer data.
Any script in the suite that needs primer information should import this
module rather than reading the JSON file directly.

Usage from another script:
    import sys
    sys.path.insert(0, str(Path(__file__).parent))   # ensure qPCR_scripts/ is on path
    from primer_database_db import PrimerDB

    db = PrimerDB()                         # loads automatically
    all_primers = db.all()                  # list of dicts
    pair = db.get("GAPDH_Hs_01")           # single entry by ID, or None
    db.add(entry)                           # add / overwrite
    db.remove("GAPDH_Hs_01")               # delete by ID
    db.save()                               # persist to disk

Data file location:
    <qPCR_scripts directory>/data/primer_db.json

Each primer-pair entry is a dict with the following keys:
    id              str   — unique identifier, e.g. "GAPDH_Hs_01"
    gene            str   — gene symbol / target name
    fwd_seq         str   — forward primer sequence (5'→3')
    rev_seq         str   — reverse primer sequence (5'→3')
    stock_fwd_uM    float — forward stock concentration (µM)
    stock_rev_uM    float — reverse stock concentration (µM)
    final_fwd_nM    float — forward final concentration in reaction (nM)
    final_rev_nM    float — reverse final concentration in reaction (nM)
    notes           str   — free-text notes (optional, may be empty)
    created         str   — ISO-8601 timestamp of first creation
    modified        str   — ISO-8601 timestamp of last modification

All concentration values are stored as floats.
Scripts that consume this DB (e.g. plate planner) should use:
    stock_fwd_uM / stock_rev_uM  to calculate dilution volumes
    final_fwd_nM / final_rev_nM  as the target working concentration
"""

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path


# ─── file location ────────────────────────────────────────────────────────────
_HERE    = Path(__file__).parent.resolve()
DATA_DIR = _HERE / "data"
DB_FILE  = DATA_DIR / "primer_db.json"

# ─── required keys every entry must have ─────────────────────────────────────
REQUIRED_KEYS = (
    "id", "gene",
    "stock_fwd_uM", "stock_rev_uM",
    "final_fwd_nM", "final_rev_nM",
)

FLOAT_KEYS = ("stock_fwd_uM", "stock_rev_uM", "final_fwd_nM", "final_rev_nM")


class PrimerDBError(Exception):
    """Raised for validation or I/O errors."""


class PrimerDB:
    """
    In-memory primer pair database backed by a JSON file.

    The class keeps an ordered list of entries internally.
    Call save() after any mutation to persist changes.
    """

    def __init__(self, path: Path | None = None):
        self._path: Path = path or DB_FILE
        self._entries: list[dict] = []
        self.load()

    # ── persistence ──────────────────────────────────────────────────────────

    def load(self) -> None:
        """Load the database from disk. Creates an empty DB if file absent."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if not self._path.exists():
            self._entries = []
            return
        try:
            raw = self._path.read_text(encoding="utf-8")
            data = json.loads(raw)
            if not isinstance(data, list):
                raise PrimerDBError("primer_db.json must contain a JSON array.")
            self._entries = data
        except json.JSONDecodeError as e:
            raise PrimerDBError(f"Could not parse primer_db.json: {e}") from e

    def save(self) -> None:
        """Atomically write the database to disk."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(self._entries, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        shutil.move(str(tmp), str(self._path))

    # ── read operations ───────────────────────────────────────────────────────

    def all(self) -> list[dict]:
        """Return a shallow copy of all entries."""
        return list(self._entries)

    def get(self, entry_id: str) -> dict | None:
        """Return entry by ID, or None if not found."""
        for e in self._entries:
            if e.get("id") == entry_id:
                return dict(e)
        return None

    def search(self, query: str) -> list[dict]:
        """
        Case-insensitive search across id, gene, and notes fields.
        Returns a list of matching entries (shallow copies).
        """
        q = query.lower().strip()
        if not q:
            return self.all()
        return [
            dict(e) for e in self._entries
            if q in e.get("id",    "").lower()
            or q in e.get("gene",  "").lower()
            or q in e.get("notes", "").lower()
        ]

    def count(self) -> int:
        return len(self._entries)

    def ids(self) -> list[str]:
        return [e["id"] for e in self._entries]

    # ── write operations ──────────────────────────────────────────────────────

    def add(self, entry: dict, overwrite: bool = False) -> dict:
        """
        Validate and insert a new entry.
        Raises PrimerDBError on validation failure.
        If overwrite=True, replaces an existing entry with the same ID.
        Returns the normalised entry that was stored.
        """
        entry = self._validate(entry)
        existing_idx = next(
            (i for i, e in enumerate(self._entries) if e["id"] == entry["id"]),
            None,
        )
        if existing_idx is not None:
            if not overwrite:
                raise PrimerDBError(
                    f"ID '{entry['id']}' already exists. "
                    "Use overwrite=True to update it."
                )
            # preserve original created timestamp (may be absent in older entries)
            entry["created"]  = self._entries[existing_idx].get("created", _now())
            entry["modified"] = _now()
            self._entries[existing_idx] = entry
        else:
            entry["created"]  = _now()
            entry["modified"] = _now()
            self._entries.append(entry)
        return dict(entry)

    def remove(self, entry_id: str) -> bool:
        """
        Remove entry by ID.
        Returns True if found and removed, False if not found.
        """
        before = len(self._entries)
        self._entries = [e for e in self._entries if e["id"] != entry_id]
        return len(self._entries) < before

    # ── validation ────────────────────────────────────────────────────────────

    @staticmethod
    def _validate(raw: dict) -> dict:
        """Return a normalised copy of the entry, raising on bad values."""
        entry = dict(raw)

        # Required fields
        for key in REQUIRED_KEYS:
            if not str(entry.get(key, "")).strip():
                raise PrimerDBError(f"Field '{key}' is required and cannot be empty.")

        # Normalise ID: strip whitespace, replace spaces with underscores
        entry["id"] = entry["id"].strip().replace(" ", "_")

        # Numeric fields
        for key in FLOAT_KEYS:
            try:
                val = float(str(entry[key]).replace(",", "."))
                if val <= 0:
                    raise ValueError
                entry[key] = round(val, 4)
            except (ValueError, TypeError):
                raise PrimerDBError(
                    f"'{key}' must be a positive number (got: {entry.get(key)!r})."
                )

        # Sequences: uppercase, strip whitespace — optional, but validated if provided
        for key in ("fwd_seq", "rev_seq"):
            seq = str(entry.get(key, "")).strip().upper().replace(" ", "")
            if seq:
                invalid = set(seq) - set("ATCGNRYMKSWHBVD")
                if invalid:
                    raise PrimerDBError(
                        f"Sequence '{key}' contains invalid bases: {', '.join(sorted(invalid))}"
                    )
            entry[key] = seq  # store empty string if not provided

        # Optional notes
        entry.setdefault("notes", "")
        entry["notes"] = str(entry["notes"]).strip()

        return entry

    # ── convenience for consumers ─────────────────────────────────────────────

    def working_stock_info(self, entry_id: str) -> dict | None:
        """
        Return a dict with pre-computed dilution helpers for the plate planner.
        Returns None if ID not found.

        Keys:
            id, gene,
            fwd_dilution_factor  (stock_fwd_uM * 1000 / final_fwd_nM)
            rev_dilution_factor  (stock_rev_uM * 1000 / final_rev_nM)
        """
        e = self.get(entry_id)
        if e is None:
            return None
        return {
            "id":   e["id"],
            "gene": e["gene"],
            "fwd_dilution_factor": round(
                (e["stock_fwd_uM"] * 1000) / e["final_fwd_nM"], 2),
            "rev_dilution_factor": round(
                (e["stock_rev_uM"] * 1000) / e["final_rev_nM"], 2),
            "stock_fwd_uM":  e["stock_fwd_uM"],
            "stock_rev_uM":  e["stock_rev_uM"],
            "final_fwd_nM":  e["final_fwd_nM"],
            "final_rev_nM":  e["final_rev_nM"],
        }


# ─────────────────────────────────────────────────────────────────────────────
#  Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
