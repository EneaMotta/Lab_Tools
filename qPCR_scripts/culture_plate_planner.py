"""
Culture Plate Planner — Plan cell seeding experiments on multi-well plates.

Supports 6, 12, 24-well plates. Create projects with multiple plates, 
assign cell types with separate densities, treatments, harvest times, 
and custom labels. Export as SVG with cell count totals.

Run with:   python culture_plate_planner.py (from qPCR_scripts/ directory)
Requires:   Python 3.9+
"""

import json
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Optional
from PIL import Image, ImageDraw, ImageFont

# ── Import shared styles ────────────────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))
from qpcr_styles import (
    Theme, apply_theme, Header, StatusBar, PanelFrame,
    ScrollableFrame, StyledButton, _hover,
)


# ─────────────────────────────────────────────────────────────────────────────
#  DATA MODELS
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class WellData:
    """Data for a single well."""
    cell_type_1: str = ""
    cell_type_2: str = ""
    cell_density_1: str = ""  # cells per cm² for type 1
    cell_density_2: str = ""  # cells per cm² for type 2
    treatment: str = ""
    treatment_time: str = ""  # e.g., "24h" or "30min"
    harvest_time: str = ""  # e.g., "72h" or "48h"
    coverslip: bool = False
    notes: str = ""
    label: str = ""  # Text to display in the well

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d):
        return WellData(**{k: v for k, v in d.items() if k in WellData.__dataclass_fields__})


@dataclass
class Plate:
    """A single plate in a project."""
    name: str
    well_count: int = 24  # 6, 12, or 24
    well_data: dict = field(default_factory=dict)  # well_id -> WellData
    plate_notes: str = ""

    def to_dict(self):
        return {
            "name": self.name,
            "well_count": self.well_count,
            "well_data": {k: v.to_dict() for k, v in self.well_data.items()},
            "plate_notes": self.plate_notes,
        }

    @staticmethod
    def from_dict(d):
        plate = Plate(d["name"], d.get("well_count", 24))
        plate.plate_notes = d.get("plate_notes", "")
        for well_id, well_dict in d.get("well_data", {}).items():
            plate.well_data[well_id] = WellData.from_dict(well_dict)
        return plate


@dataclass
class Project:
    """A project containing multiple plates."""
    name: str
    plates: list = field(default_factory=list)
    created: str = ""
    modified: str = ""

    def to_dict(self):
        return {
            "name": self.name,
            "plates": [p.to_dict() for p in self.plates],
            "created": self.created,
            "modified": self.modified,
        }

    @staticmethod
    def from_dict(d):
        project = Project(d["name"])
        project.created = d.get("created", "")
        project.modified = d.get("modified", "")
        for plate_dict in d.get("plates", []):
            project.plates.append(Plate.from_dict(plate_dict))
        return project


WELL_LAYOUT = {
    6: (2, 3),
    12: (3, 4),
    24: (4, 6),
}


def well_index_to_name(idx: int, rows: int, cols: int) -> str:
    """Convert index (0-based) to well name (e.g., 'A1')."""
    row = idx // cols
    col = idx % cols
    return f"{chr(65 + row)}{col + 1}"


def well_name_to_index(name: str, cols: int) -> int:
    """Convert well name (e.g., 'A1') to index (0-based)."""
    row = ord(name[0]) - 65
    col = int(name[1:]) - 1
    return row * cols + col


# ─────────────────────────────────────────────────────────────────────────────
#  PLATE VISUALIZATION & SELECTION
# ─────────────────────────────────────────────────────────────────────────────

class PlateCanvas(tk.Canvas):
    """Interactive plate visualization with click/drag well selection."""

    def __init__(self, parent, plate: Plate, on_selection_changed=None, **kwargs):
        super().__init__(parent, bg=Theme.BG, highlightthickness=0, **kwargs)
        self.plate = plate
        self.on_selection_changed = on_selection_changed

        rows, cols = WELL_LAYOUT[plate.well_count]
        self.rows = rows
        self.cols = cols

        self.selected_wells = set()
        self.dragging = False
        self.drag_start = None
        self.last_selected = None  # For shift-click range

        # Well dimensions
        self.well_size = 40
        self.spacing = 8
        self.margin = 30

        # Calculate canvas size
        width = self.margin * 2 + cols * (self.well_size + self.spacing)
        height = self.margin * 2 + rows * (self.well_size + self.spacing)
        self.config(width=width, height=height)

        self.bind("<Button-1>", self._on_click)
        self.bind("<Shift-Button-1>", self._on_shift_click)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)

        self._draw_plate()

    def _get_well_at(self, x: int, y: int) -> Optional[int]:
        """Get well index at canvas coordinates, or None."""
        local_x = x - self.margin
        local_y = y - self.margin

        if local_x < 0 or local_y < 0:
            return None

        col = local_x // (self.well_size + self.spacing)
        row = local_y // (self.well_size + self.spacing)

        if col >= self.cols or row >= self.rows:
            return None

        return row * self.cols + col

    def _on_click(self, event):
        well_idx = self._get_well_at(event.x, event.y)
        if well_idx is not None:
            self.selected_wells = {well_idx}
            self.last_selected = well_idx
            self.dragging = True
            self.drag_start = (event.x, event.y)
            self._draw_plate()
            if self.on_selection_changed:
                self.on_selection_changed()

    def _on_shift_click(self, event):
        """Shift+click for range selection."""
        well_idx = self._get_well_at(event.x, event.y)
        if well_idx is not None:
            if self.last_selected is not None:
                # Select range from last_selected to current
                start_idx = min(self.last_selected, well_idx)
                end_idx = max(self.last_selected, well_idx)
                
                self.selected_wells = set()
                for idx in range(start_idx, end_idx + 1):
                    self.selected_wells.add(idx)
            else:
                self.selected_wells = {well_idx}
            
            self.last_selected = well_idx
            self._draw_plate()
            if self.on_selection_changed:
                self.on_selection_changed()

    def _on_drag(self, event):
        if not self.dragging or self.drag_start is None:
            return

        # Rubberband selection
        x0, y0 = self.drag_start
        x1, y1 = event.x, event.y

        start_well = self._get_well_at(x0, y0)
        end_well = self._get_well_at(x1, y1)

        if start_well is not None and end_well is not None:
            start_row, start_col = divmod(start_well, self.cols)
            end_row, end_col = divmod(end_well, self.cols)

            min_row = min(start_row, end_row)
            max_row = max(start_row, end_row)
            min_col = min(start_col, end_col)
            max_col = max(start_col, end_col)

            self.selected_wells = set()
            for r in range(min_row, max_row + 1):
                for c in range(min_col, max_col + 1):
                    self.selected_wells.add(r * self.cols + c)

            self._draw_plate()
            # Notify parent of selection change during drag
            if self.on_selection_changed:
                self.on_selection_changed()

    def _on_release(self, event):
        self.dragging = False
        self.drag_start = None

    def _draw_plate(self):
        self.delete("all")

        # Group wells by data for coloring replicates
        data_groups = {}
        for idx in range(self.rows * self.cols):
            well_name = well_index_to_name(idx, self.rows, self.cols)
            well_data = self.plate.well_data.get(well_name)
            if well_data:
                data_key = (well_data.cell_type_1, well_data.cell_type_2, well_data.cell_density_1, well_data.cell_density_2,
                            well_data.treatment, well_data.treatment_time, well_data.harvest_time, well_data.coverslip, well_data.notes, well_data.label)
                if data_key not in data_groups:
                    data_groups[data_key] = []
                data_groups[data_key].append(idx)

        # Assign colors to groups (faded colors)
        group_colors = {}
        base_colors = [(230, 244, 248), (248, 230, 244), (244, 248, 230), (248, 244, 230), (244, 230, 248)]
        for i, key in enumerate(data_groups):
            group_colors[key] = base_colors[i % len(base_colors)]

        # Draw wells
        for idx in range(self.rows * self.cols):
            row, col = divmod(idx, self.cols)
            x = self.margin + col * (self.well_size + self.spacing)
            y = self.margin + row * (self.well_size + self.spacing)

            well_name = well_index_to_name(idx, self.rows, self.cols)
            is_selected = idx in self.selected_wells
            has_data = bool(self.plate.well_data.get(well_name))

            # Color
            if is_selected:
                fill_color = Theme.ACCENT
                outline_color = Theme.ACCENT2
            elif has_data:
                well_data = self.plate.well_data[well_name]
                data_key = (well_data.cell_type_1, well_data.cell_type_2, well_data.cell_density_1, well_data.cell_density_2,
                            well_data.treatment, well_data.treatment_time, well_data.harvest_time, well_data.coverslip, well_data.notes, well_data.label)
                fill_color = group_colors.get(data_key, Theme.PANEL_ALT)
                outline_color = Theme.ACCENT
            else:
                fill_color = Theme.PANEL
                outline_color = Theme.BORDER

            self.create_rectangle(
                x, y, x + self.well_size, y + self.well_size,
                fill=self._rgb_to_hex(fill_color) if isinstance(fill_color, tuple) else fill_color,
                outline=outline_color, width=2
            )

            # Well label or data label
            if has_data and self.plate.well_data[well_name].label:
                label_text = self.plate.well_data[well_name].label
                # Auto break text
                lines = self._break_text(label_text, self.well_size - 8)
                font_size = self._calculate_font_size(lines, self.well_size - 8, self.well_size - 8)
                for i, line in enumerate(lines):
                    self.create_text(
                        x + self.well_size // 2,
                        y + self.well_size // 2 + (i - len(lines)//2) * (font_size + 2),
                        text=line,
                        fill=Theme.TEXT if not is_selected else Theme.BG,
                        font=Theme.mono(font_size),
                        tags=f"well_{idx}"
                    )
            else:
                self.create_text(
                    x + self.well_size // 2,
                    y + self.well_size // 2,
                    text=well_name,
                    fill=Theme.TEXT if not is_selected else Theme.BG,
                    font=Theme.mono(7, "bold"),
                    tags=f"well_{idx}"
                )

    def _rgb_to_hex(self, rgb):
        return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"

    def _break_text(self, text, max_width):
        """Break text into lines that fit within max_width."""
        words = text.split()
        lines = []
        current_line = ""
        for word in words:
            test_line = current_line + " " + word if current_line else word
            if self._text_width(test_line) <= max_width:
                current_line = test_line
            else:
                if current_line:
                    lines.append(current_line)
                current_line = word
        if current_line:
            lines.append(current_line)
        return lines

    def _text_width(self, text):
        """Estimate text width in pixels."""
        return len(text) * 6  # Rough estimate

    def _calculate_font_size(self, lines, width, height):
        """Calculate adaptive font size."""
        max_line_len = max(len(line) for line in lines) if lines else 1
        font_size = min(width // max_line_len, height // len(lines)) if lines else 7
        return max(6, min(font_size, 12))

    def get_selected_wells(self) -> list[str]:
        """Return list of selected well names."""
        well_names = []
        for idx in sorted(self.selected_wells):
            name = well_index_to_name(idx, self.rows, self.cols)
            well_names.append(name)
        return well_names


# ─────────────────────────────────────────────────────────────────────────────
#  INPUT FORMS
# ─────────────────────────────────────────────────────────────────────────────

class WellInputForm(tk.Frame):
    """Form to edit well data for selected wells."""

    def __init__(self, parent, on_save=None, **kwargs):
        super().__init__(parent, bg=Theme.BG, **kwargs)

        self.on_save = on_save
        self.well_names = []
        self.original_data: Optional[WellData] = None  # Track original state for change detection
        self.field_changed = {}  # Track which fields have been modified: field_name -> bool

        # Title
        tk.Label(self, text="Well Data", font=Theme.mono(10, "bold"),
                 fg=Theme.ACCENT, bg=Theme.BG).pack(anchor="w", padx=10, pady=(10, 0))
        tk.Label(self, text="(Editing: N/A)", font=Theme.mono(7),
                 fg=Theme.TEXT_DIM, bg=Theme.BG).pack(anchor="w", padx=10)
        self._label_wells = self.winfo_children()[-1]

        # Fields
        frame = tk.Frame(self, bg=Theme.BG)
        frame.pack(fill="x", padx=10, pady=10)

        self.fields = {}
        self._entry_vars = {}  # StringVar objects for trace callbacks

        # Helper to create entry with change tracking
        def make_entry_with_tracking(parent, field_name):
            var = tk.StringVar()
            var.trace_add("write", lambda *args, fn=field_name: self._mark_field_changed(fn))
            entry = tk.Entry(parent, width=30, textvariable=var,
                            bg=Theme.PANEL, fg=Theme.TEXT,
                            insertbackground=Theme.ACCENT)
            self._entry_vars[field_name] = var
            return entry

        # Cell Type 1
        tk.Label(frame, text="Cell Type 1:", font=Theme.ui(9),
                 fg=Theme.TEXT, bg=Theme.BG).grid(row=0, column=0, sticky="w", pady=5)
        self.fields["cell_type_1"] = make_entry_with_tracking(frame, "cell_type_1")
        self.fields["cell_type_1"].grid(row=0, column=1, sticky="ew", padx=(10, 0))

        # Cell Type 2 (co-culture)
        tk.Label(frame, text="Cell Type 2:", font=Theme.ui(9),
                 fg=Theme.TEXT, bg=Theme.BG).grid(row=1, column=0, sticky="w", pady=5)
        self.fields["cell_type_2"] = make_entry_with_tracking(frame, "cell_type_2")
        self.fields["cell_type_2"].grid(row=1, column=1, sticky="ew", padx=(10, 0))

        # Cell Density 1
        tk.Label(frame, text="Cell Density 1 (cells/cm²):", font=Theme.ui(9),
                 fg=Theme.TEXT, bg=Theme.BG).grid(row=2, column=0, sticky="w", pady=5)
        self.fields["cell_density_1"] = make_entry_with_tracking(frame, "cell_density_1")
        self.fields["cell_density_1"].grid(row=2, column=1, sticky="ew", padx=(10, 0))

        # Cell Density 2
        tk.Label(frame, text="Cell Density 2 (cells/cm²):", font=Theme.ui(9),
                 fg=Theme.TEXT, bg=Theme.BG).grid(row=3, column=0, sticky="w", pady=5)
        self.fields["cell_density_2"] = make_entry_with_tracking(frame, "cell_density_2")
        self.fields["cell_density_2"].grid(row=3, column=1, sticky="ew", padx=(10, 0))

        # Treatment
        tk.Label(frame, text="Treatment (What):", font=Theme.ui(9),
                 fg=Theme.TEXT, bg=Theme.BG).grid(row=4, column=0, sticky="w", pady=5)
        self.fields["treatment"] = make_entry_with_tracking(frame, "treatment")
        self.fields["treatment"].grid(row=4, column=1, sticky="ew", padx=(10, 0))

        # Treatment Time
        tk.Label(frame, text="Treatment Time (When):", font=Theme.ui(9),
                 fg=Theme.TEXT, bg=Theme.BG).grid(row=5, column=0, sticky="w", pady=5)
        self.fields["treatment_time"] = make_entry_with_tracking(frame, "treatment_time")
        self.fields["treatment_time"].grid(row=5, column=1, sticky="ew", padx=(10, 0))

        # Harvest Time
        tk.Label(frame, text="Harvest Time (After seeding):", font=Theme.ui(9),
                 fg=Theme.TEXT, bg=Theme.BG).grid(row=6, column=0, sticky="w", pady=5)
        self.fields["harvest_time"] = make_entry_with_tracking(frame, "harvest_time")
        self.fields["harvest_time"].grid(row=6, column=1, sticky="ew", padx=(10, 0))

        # Coverslip
        tk.Label(frame, text="Coverslip:", font=Theme.ui(9),
                 fg=Theme.TEXT, bg=Theme.BG).grid(row=7, column=0, sticky="w", pady=5)
        self.fields["coverslip"] = tk.BooleanVar()
        self.fields["coverslip"].trace_add("write", 
            lambda *args: self._mark_field_changed("coverslip"))
        tk.Checkbutton(frame, text="Yes",
                       variable=self.fields["coverslip"],
                       bg=Theme.BG, fg=Theme.ACCENT,
                       activebackground=Theme.BG,
                       activeforeground=Theme.ACCENT,
                       selectcolor=Theme.PANEL).grid(row=7, column=1, sticky="w", padx=(10, 0))

        # Notes
        tk.Label(frame, text="Notes:", font=Theme.ui(9),
                 fg=Theme.TEXT, bg=Theme.BG).grid(row=8, column=0, sticky="nw", pady=5)
        self.fields["notes"] = tk.Text(frame, width=30, height=3,
                                        bg=Theme.PANEL, fg=Theme.TEXT,
                                        insertbackground=Theme.ACCENT)
        self.fields["notes"].grid(row=8, column=1, sticky="ew", padx=(10, 0))
        self.fields["notes"].bind("<KeyRelease>", lambda e: self._mark_field_changed("notes"))

        # Label
        tk.Label(frame, text="Label:", font=Theme.ui(9),
                 fg=Theme.TEXT, bg=Theme.BG).grid(row=9, column=0, sticky="nw", pady=5)
        self.fields["label"] = tk.Text(frame, width=30, height=2,
                                        bg=Theme.PANEL, fg=Theme.TEXT,
                                        insertbackground=Theme.ACCENT)
        self.fields["label"].grid(row=9, column=1, sticky="ew", padx=(10, 0))
        self.fields["label"].bind("<KeyRelease>", lambda e: self._mark_field_changed("label"))

        frame.columnconfigure(1, weight=1)

        # Buttons
        btn_frame = tk.Frame(self, bg=Theme.BG)
        btn_frame.pack(fill="x", padx=10, pady=10)

        tk.Button(btn_frame, text="SAVE", font=Theme.mono(8, "bold"),
                  fg=Theme.ACCENT, bg=Theme.PANEL,
                  command=self._save, relief="flat",
                  padx=15, pady=5).pack(side="left", padx=5)

        tk.Button(btn_frame, text="CLEAR", font=Theme.mono(8),
                  fg=Theme.TEXT_DIM, bg=Theme.PANEL,
                  command=self._clear, relief="flat",
                  padx=15, pady=5).pack(side="left", padx=5)

    def set_wells(self, well_names: list[str]):
        """Set which wells are being edited."""
        self.well_names = well_names
        self._reset_change_tracking()  # Reset when selecting new wells
        if well_names:
            count_text = f" ({len(well_names)} wells)"
            self._label_wells.config(text=f"(Editing: {', '.join(well_names)}{count_text if len(well_names) > 1 else ''})")
        else:
            self._label_wells.config(text="(Editing: N/A)")
            self._clear()

    def _mark_field_changed(self, field_name: str):
        """Mark a field as changed by user."""
        self.field_changed[field_name] = True

    def _reset_change_tracking(self):
        """Reset all change tracking flags."""
        self.field_changed = {key: False for key in WellData.__dataclass_fields__}

    def get_data(self) -> WellData:
        """Get data from form."""
        return WellData(
            cell_type_1=self._entry_vars["cell_type_1"].get(),
            cell_type_2=self._entry_vars["cell_type_2"].get(),
            cell_density_1=self._entry_vars["cell_density_1"].get(),
            cell_density_2=self._entry_vars["cell_density_2"].get(),
            treatment=self._entry_vars["treatment"].get(),
            treatment_time=self._entry_vars["treatment_time"].get(),
            harvest_time=self._entry_vars["harvest_time"].get(),
            coverslip=self.fields["coverslip"].get(),
            notes=self.fields["notes"].get("1.0", "end").strip(),
            label=self.fields["label"].get("1.0", "end").strip(),
        )

    def set_data(self, data: WellData):
        """Populate form from data. Does not mark fields as changed."""
        self._entry_vars["cell_type_1"].set(data.cell_type_1)
        self._entry_vars["cell_type_2"].set(data.cell_type_2)
        self._entry_vars["cell_density_1"].set(data.cell_density_1)
        self._entry_vars["cell_density_2"].set(data.cell_density_2)
        self._entry_vars["treatment"].set(data.treatment)
        self._entry_vars["treatment_time"].set(data.treatment_time)
        self._entry_vars["harvest_time"].set(data.harvest_time)
        self.fields["coverslip"].set(data.coverslip)
        self.fields["notes"].delete("1.0", "end")
        self.fields["notes"].insert("1.0", data.notes)
        self.fields["label"].delete("1.0", "end")
        self.fields["label"].insert("1.0", data.label)
        # Reset change tracking after loading data
        self._reset_change_tracking()

    def _clear(self):
        """Clear all fields."""
        for key in self._entry_vars:
            self._entry_vars[key].set("")
        self.fields["coverslip"].set(False)
        self.fields["notes"].delete("1.0", "end")
        self.fields["label"].delete("1.0", "end")
        self._reset_change_tracking()

    def get_changed_fields(self) -> dict:
        """Return only the fields that have been changed by the user."""
        current = self.get_data()
        changed = {}
        
        for field_name, was_changed in self.field_changed.items():
            if was_changed:
                changed[field_name] = getattr(current, field_name)
        
        return changed

    def _save(self):
        if not self.well_names:
            messagebox.showwarning("No wells selected", "Please select wells first.")
            return
        if self.on_save:
            self.on_save(self.well_names, self.get_data())


# ─────────────────────────────────────────────────────────────────────────────
#  MAIN APPLICATION
# ─────────────────────────────────────────────────────────────────────────────

class CulturePlantPlanner:
    """Main application."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.project: Optional[Project] = None
        self.current_plate_idx = 0
        self.project_file: Optional[Path] = None

        apply_theme(root, title="Culture Plate Planner", width=1200, height=800)

        # ── Header ──────────────────────────────────────────────────────────
        self.header = Header(root, subtitle="Cell Culture Planning — Plan seeding experiments",
                             badge="PLANNING", badge_color=Theme.ACCENT)
        self.header.pack(fill="x", side="top")

        # ── Status bar ──────────────────────────────────────────────────────
        self.statusbar = StatusBar(root)
        self.statusbar.pack(fill="x", side="bottom")

        # ── Main container ──────────────────────────────────────────────────
        main = tk.Frame(root, bg=Theme.BG)
        main.pack(fill="both", expand=True)

        # Left side: plate navigator and visualization
        left = tk.Frame(main, bg=Theme.BG)
        left.pack(side="left", fill="both", expand=False, padx=(10, 5), pady=10)

        # Plate navigation
        nav_frame = PanelFrame(left, title="Plates", accent=Theme.ACCENT)
        nav_frame.pack(fill="x", pady=(0, 10))

        self.plate_listbox = tk.Listbox(nav_frame.body,
                                         bg=Theme.PANEL, fg=Theme.TEXT,
                                         height=8, width=25,
                                         selectmode="single",
                                         selectbackground=Theme.ACCENT,
                                         selectforeground=Theme.BG)
        self.plate_listbox.pack(fill="both", expand=True)
        self.plate_listbox.bind("<<ListboxSelect>>", self._on_plate_select)

        btn_frame = tk.Frame(nav_frame.body, bg=Theme.PANEL)
        btn_frame.pack(fill="x", pady=(10, 0))

        tk.Button(btn_frame, text="+ NEW PLATE", font=Theme.mono(7, "bold"),
                  fg=Theme.ACCENT, bg=Theme.PANEL,
                  command=self._new_plate, relief="flat",
                  padx=8, pady=3).pack(side="left", padx=(0, 5))

        tk.Button(btn_frame, text="- DELETE", font=Theme.mono(7),
                  fg=Theme.WARN, bg=Theme.PANEL,
                  command=self._delete_plate, relief="flat",
                  padx=8, pady=3).pack(side="left")

        # Plate canvas placeholder
        help_label = tk.Label(left, text="// Click+Drag = select | Shift+Click = range //",
                             font=Theme.mono(7), fg=Theme.TEXT_DIM, bg=Theme.BG)
        help_label.pack(pady=(5, 2))
        
        self.canvas_frame = tk.Frame(left, bg=Theme.BG)
        self.canvas_frame.pack(fill="both", expand=True, pady=(0, 10))

        self.plate_canvas: Optional[PlateCanvas] = None

        # Right side: input form and info
        right = tk.Frame(main, bg=Theme.BG)
        right.pack(side="right", fill="both", expand=True, padx=(5, 10), pady=10)

        # Project info
        info_frame = PanelFrame(right, title="Project", accent=Theme.ACCENT2)
        info_frame.pack(fill="x", pady=(0, 10))

        self.info_text = tk.Label(info_frame.body, text="No project loaded.",
                                   font=Theme.mono(8), fg=Theme.TEXT_DIM,
                                   bg=Theme.PANEL, justify="left", anchor="nw")
        self.info_text.pack(fill="x")

        btn_frame = tk.Frame(info_frame.body, bg=Theme.PANEL)
        btn_frame.pack(fill="x", pady=(10, 0))

        tk.Button(btn_frame, text="NEW", font=Theme.mono(7, "bold"),
                  fg=Theme.ACCENT2, bg=Theme.PANEL,
                  command=self._new_project, relief="flat",
                  padx=8, pady=3).pack(side="left", padx=(0, 5))

        tk.Button(btn_frame, text="OPEN", font=Theme.mono(7),
                  fg=Theme.ACCENT2, bg=Theme.PANEL,
                  command=self._open_project, relief="flat",
                  padx=8, pady=3).pack(side="left", padx=(0, 5))

        tk.Button(btn_frame, text="SAVE", font=Theme.mono(7),
                  fg=Theme.ACCENT2, bg=Theme.PANEL,
                  command=self._save_project, relief="flat",
                  padx=8, pady=3).pack(side="left", padx=(0, 5))

        tk.Button(btn_frame, text="EXPORT", font=Theme.mono(7),
                  fg=Theme.ACCENT, bg=Theme.PANEL,
                  command=self._export_plate, relief="flat",
                  padx=8, pady=3).pack(side="left")

        # Input form
        self.input_form = WellInputForm(right, on_save=self._on_well_data_save)
        self.input_form.pack(fill="both", expand=True)

        # Initial state
        self._new_project()

    def _new_project(self):
        """Create a new project."""
        self.project = Project(name="Untitled Project")
        self.project.plates.append(Plate(name="Plate 1", well_count=24))
        self.current_plate_idx = 0
        self.project_file = None
        self._refresh_ui()

    def _open_project(self):
        """Open a JSON project file."""
        file_path = filedialog.askopenfilename(
            title="Open Project",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")]
        )
        if not file_path:
            return

        try:
            with open(file_path, "r") as f:
                data = json.load(f)
            self.project = Project.from_dict(data)
            self.project_file = Path(file_path)
            self.current_plate_idx = 0
            self._refresh_ui()
            self.statusbar.set_right(f"Opened: {self.project_file.name}", Theme.ACCENT2)
        except Exception as e:
            messagebox.showerror("Error", f"Failed to open project:\n{e}")

    def _save_project(self):
        """Save project to JSON."""
        if not self.project:
            return

        if not self.project_file:
            self.project_file = Path(filedialog.asksaveasfilename(
                title="Save Project",
                defaultext=".json",
                filetypes=[("JSON files", "*.json"), ("All files", "*.*")]
            ))
            if not self.project_file or str(self.project_file) == ".":
                self.project_file = None
                return

        try:
            from datetime import datetime
            self.project.modified = datetime.now().isoformat()
            if not self.project.created:
                self.project.created = self.project.modified

            with open(self.project_file, "w") as f:
                json.dump(self.project.to_dict(), f, indent=2)

            self.statusbar.set_right(f"Saved: {self.project_file.name}", Theme.ACCENT2)
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save project:\n{e}")

    def _new_plate(self):
        """Add a new plate to the project."""
        if not self.project:
            return

        # Dialog for plate configuration
        dialog = tk.Toplevel(self.root)
        dialog.title("New Plate")
        dialog.configure(bg=Theme.BG)
        dialog.geometry("300x180")

        tk.Label(dialog, text="Plate Configuration", font=Theme.mono(10, "bold"),
                 fg=Theme.ACCENT, bg=Theme.BG).pack(pady=(10, 0))

        frame = tk.Frame(dialog, bg=Theme.BG)
        frame.pack(padx=20, pady=10, fill="both")

        tk.Label(frame, text="Plate Name:", font=Theme.ui(9),
                 fg=Theme.TEXT, bg=Theme.BG).grid(row=0, column=0, sticky="w", pady=5)
        name_var = tk.StringVar(value=f"Plate {len(self.project.plates) + 1}")
        tk.Entry(frame, textvariable=name_var, bg=Theme.PANEL, fg=Theme.TEXT,
                 width=25).grid(row=0, column=1, padx=(10, 0))

        tk.Label(frame, text="Well Count:", font=Theme.ui(9),
                 fg=Theme.TEXT, bg=Theme.BG).grid(row=1, column=0, sticky="w", pady=5)
        well_var = tk.StringVar(value="24")
        well_combo = tk.ttk.Combobox(frame, textvariable=well_var,
                                     values=["6", "12", "24"],
                                     state="readonly", width=22)
        well_combo.grid(row=1, column=1, padx=(10, 0))

        def create():
            plate = Plate(name=name_var.get(), well_count=int(well_var.get()))
            self.project.plates.append(plate)
            self.current_plate_idx = len(self.project.plates) - 1
            self._refresh_ui()
            dialog.destroy()

        tk.Button(frame, text="CREATE", font=Theme.mono(8, "bold"),
                  fg=Theme.ACCENT, bg=Theme.PANEL,
                  command=create, relief="flat").grid(row=2, column=0, columnspan=2,
                                                       sticky="ew", pady=(10, 0))

        dialog.transient(self.root)
        dialog.grab_set()

    def _delete_plate(self):
        """Delete the current plate."""
        if not self.project or len(self.project.plates) <= 1:
            messagebox.showwarning("Cannot delete", "Must have at least one plate.")
            return

        if messagebox.askyesno("Confirm", "Delete this plate?"):
            self.project.plates.pop(self.current_plate_idx)
            if self.current_plate_idx >= len(self.project.plates):
                self.current_plate_idx = len(self.project.plates) - 1
            self._refresh_ui()

    def _on_plate_select(self, event):
        """Handle plate listbox selection."""
        sel = self.plate_listbox.curselection()
        if sel:
            self.current_plate_idx = sel[0]
            self._refresh_plate_view()

    def _on_well_selection_changed(self):
        """Handle well selection change in canvas."""
        if not self.plate_canvas:
            return
        wells = self.plate_canvas.get_selected_wells()
        self.input_form.set_wells(wells)
        if wells:
            well_name = wells[0]
            plate = self.project.plates[self.current_plate_idx]
            if well_name in plate.well_data:
                self.input_form.set_data(plate.well_data[well_name])
            else:
                self.input_form._clear()

    def _on_well_data_save(self, well_names: list[str], data: WellData):
        """Save well data to all selected wells, only updating changed fields."""
        plate = self.project.plates[self.current_plate_idx]
        changed_fields = self.input_form.get_changed_fields()
        
        for well_name in well_names:
            # Get existing well data or create new
            if well_name in plate.well_data:
                existing = plate.well_data[well_name]
            else:
                existing = WellData()
            
            # Update only the changed fields
            for field_name, new_value in changed_fields.items():
                setattr(existing, field_name, new_value)
            
            plate.well_data[well_name] = existing
        
        self._refresh_plate_view()

    def _export_plate(self):
        """Export current plate as SVG."""
        if not self.project or not self.project.plates:
            messagebox.showwarning("No plate", "No plate to export.")
            return

        plate = self.project.plates[self.current_plate_idx]
        file_path = filedialog.asksaveasfilename(
            title="Export Plate",
            defaultext=".svg",
            filetypes=[("SVG image", "*.svg"), ("All files", "*.*")]
        )

        if not file_path:
            return

        try:
            self._generate_plate_svg(plate, file_path)
            self.statusbar.set_right(f"Exported: {Path(file_path).name}", Theme.ACCENT2)
        except Exception as e:
            messagebox.showerror("Error", f"Failed to export:\n{e}")

    def _generate_plate_svg(self, plate: Plate, file_path: str):
        """Generate an SVG of the plate with well labels and cell counts."""
        rows, cols = WELL_LAYOUT[plate.well_count]
        
        well_size = 100
        spacing = 12
        margin = 40
        side_margin = 20
        top_margin = 20
        
        plate_width = side_margin + margin + cols * (well_size + spacing) + margin
        plate_height = top_margin + margin + rows * (well_size + spacing) + margin
        total_height = plate_height + 200  # Extra for totals
        
        svg_lines = []
        svg_lines.append(f'<svg width="{plate_width}" height="{total_height}" xmlns="http://www.w3.org/2000/svg">')
        
        # Background
        svg_lines.append(f'<rect width="{plate_width}" height="{total_height}" fill="white"/>')
        
        plate_x_start = side_margin + margin
        plate_y_start = top_margin + margin
        
        # Group wells by data for coloring
        data_groups = {}
        for idx in range(rows * cols):
            well_name = well_index_to_name(idx, rows, cols)
            well_data = plate.well_data.get(well_name)
            if well_data:
                data_key = (well_data.cell_type_1, well_data.cell_type_2, well_data.cell_density_1, well_data.cell_density_2,
                            well_data.treatment, well_data.treatment_time, well_data.harvest_time, well_data.coverslip, well_data.notes, well_data.label)
                if data_key not in data_groups:
                    data_groups[data_key] = []
                data_groups[data_key].append((idx, well_data))
        
        # Assign colors
        group_colors = {}
        base_colors = ["#e6f4f8", "#f8e6f4", "#f4f8e6", "#f8f4e6", "#f4e6f8"]
        for i, key in enumerate(data_groups):
            group_colors[key] = base_colors[i % len(base_colors)]
        
        # Draw wells
        for idx in range(rows * cols):
            row, col = divmod(idx, cols)
            x = plate_x_start + col * (well_size + spacing)
            y = plate_y_start + row * (well_size + spacing)
            
            well_name = well_index_to_name(idx, rows, cols)
            well_data = plate.well_data.get(well_name)
            
            fill_color = "white"
            if well_data:
                data_key = (well_data.cell_type_1, well_data.cell_type_2, well_data.cell_density_1, well_data.cell_density_2,
                            well_data.treatment, well_data.treatment_time, well_data.harvest_time, well_data.coverslip, well_data.notes, well_data.label)
                fill_color = group_colors.get(data_key, "#f0f0f0")
            
            svg_lines.append(f'<rect x="{x}" y="{y}" width="{well_size}" height="{well_size}" fill="{fill_color}" stroke="#333" stroke-width="2"/>')
            
            # Label
            if well_data and well_data.label:
                label_text = well_data.label
                lines = self._break_text_svg(label_text, well_size - 8)
                font_size = self._calculate_font_size_svg(lines, well_size - 8, well_size - 8)
                for i, line in enumerate(lines):
                    text_y = y + well_size // 2 + (i - len(lines)//2) * (font_size + 2)
                    svg_lines.append(f'<text x="{x + well_size // 2}" y="{text_y}" text-anchor="middle" font-family="monospace" font-size="{font_size}" fill="#333">{line}</text>')
            else:
                svg_lines.append(f'<text x="{x + well_size // 2}" y="{y + well_size // 2}" text-anchor="middle" font-family="monospace" font-size="12" font-weight="bold" fill="#333">{well_name}</text>')
        
        # Calculate cell counts
        cell_counts = {}
        well_area = {6: 10, 12: 4, 24: 2}[plate.well_count]
        for well_data in plate.well_data.values():
            if well_data.cell_type_1 and well_data.cell_density_1:
                try:
                    density = float(well_data.cell_density_1)
                    cell_counts[well_data.cell_type_1] = cell_counts.get(well_data.cell_type_1, 0) + density * well_area
                except ValueError:
                    pass
            if well_data.cell_type_2 and well_data.cell_density_2:
                try:
                    density = float(well_data.cell_density_2)
                    cell_counts[well_data.cell_type_2] = cell_counts.get(well_data.cell_type_2, 0) + density * well_area
                except ValueError:
                    pass
        
        # Draw totals
        totals_y = plate_y_start + rows * (well_size + spacing) + 50
        svg_lines.append(f'<text x="{plate_x_start}" y="{totals_y}" font-family="sans-serif" font-size="16" font-weight="bold" fill="#333">Cell Counts:</text>')
        y_offset = totals_y + 30
        for cell_type, count in sorted(cell_counts.items()):
            svg_lines.append(f'<text x="{plate_x_start}" y="{y_offset}" font-family="sans-serif" font-size="14" fill="#333">{cell_type}: {int(count)} cells</text>')
            y_offset += 20
        
        svg_lines.append('</svg>')
        
        with open(file_path, 'w') as f:
            f.write('\n'.join(svg_lines))

    def _break_text_svg(self, text, max_width):
        """Break text for SVG."""
        words = text.split()
        lines = []
        current_line = ""
        for word in words:
            test_line = current_line + " " + word if current_line else word
            if len(test_line) * 6 <= max_width:  # Rough estimate
                current_line = test_line
            else:
                if current_line:
                    lines.append(current_line)
                current_line = word
        if current_line:
            lines.append(current_line)
        return lines

    def _calculate_font_size_svg(self, lines, width, height):
        """Calculate font size for SVG."""
        if not lines:
            return 10
        max_len = max(len(line) for line in lines)
        font_size = min(width // (max_len * 0.6), height // len(lines))
        return max(8, min(int(font_size), 14))

    def _refresh_ui(self):
        """Refresh all UI elements."""
        if not self.project:
            return

        # Update info panel
        info_text = f"Project: {self.project.name}\n"
        info_text += f"Plates: {len(self.project.plates)}\n"
        if self.project_file:
            info_text += f"File: {self.project_file.name}"
        else:
            info_text += "File: (unsaved)"
        self.info_text.config(text=info_text)

        # Update plate listbox
        self.plate_listbox.delete(0, "end")
        for i, plate in enumerate(self.project.plates):
            self.plate_listbox.insert("end", plate.name)
        self.plate_listbox.selection_set(self.current_plate_idx)

        self._refresh_plate_view()

    def _refresh_plate_view(self):
        """Refresh the plate visualization."""
        if not self.project or self.current_plate_idx >= len(self.project.plates):
            return

        plate = self.project.plates[self.current_plate_idx]

        # Clear old canvas
        for w in self.canvas_frame.winfo_children():
            w.destroy()

        # Create new canvas
        self.plate_canvas = PlateCanvas(
            self.canvas_frame, plate,
            on_selection_changed=self._on_well_selection_changed
        )
        self.plate_canvas.pack(fill="both", expand=True)

        self.input_form.set_wells([])
        self.statusbar.set_right(f"Plate: {plate.name} ({plate.well_count}-well)", Theme.ACCENT)


# ─────────────────────────────────────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def main():
    root = tk.Tk()
    app = CulturePlantPlanner(root)
    root.mainloop()


if __name__ == "__main__":
    main()
