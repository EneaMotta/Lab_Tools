"""
qPCR_Console.py — Main hub for the qPCR toolkit.

Run with:   python qPCR_Console.py
Requires:   Python 3.9+ (tkinter is part of the standard library)

Script discovery:
    The console reads qPCR_scripts/manifest.json automatically.
    To register a new script, add an entry to that file — no changes
    to the console are needed.
"""

import json
import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path

# ── locate qPCR_scripts/ relative to this file ──────────────────────────────
BASE_DIR     = Path(__file__).parent.resolve()
SCRIPTS_DIR  = BASE_DIR / "qPCR_scripts"
MANIFEST     = SCRIPTS_DIR / "manifest.json"

# ── import shared styles (lives inside qPCR_scripts/) ───────────────────────
sys.path.insert(0, str(SCRIPTS_DIR))
from qpcr_styles import (
    Theme, apply_theme, Header, StatusBar, PanelFrame,
    ScrollableFrame, _hover,
)


# ─────────────────────────────────────────────────────────────────────────────
#  MANIFEST LOADER
# ─────────────────────────────────────────────────────────────────────────────

def load_manifest() -> tuple[list[dict], str | None]:
    """Return (scripts_list, error_message_or_None)."""
    if not MANIFEST.exists():
        return [], f"manifest.json not found.\nExpected: {MANIFEST}"
    try:
        with open(MANIFEST, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return [], "manifest.json must contain a JSON array."
        return data, None
    except json.JSONDecodeError as e:
        return [], f"manifest.json is not valid JSON:\n{e}"


# ─────────────────────────────────────────────────────────────────────────────
#  SCRIPT LAUNCHER
# ─────────────────────────────────────────────────────────────────────────────

def launch_script(file_rel: str, root: tk.Tk):
    """Open a script in a new process so the console stays alive."""
    script_path = BASE_DIR / file_rel
    if not script_path.exists():
        _err_popup(root, f"File not found:\n{script_path}")
        return
    subprocess.Popen(
        [sys.executable, str(script_path)],
        cwd=str(BASE_DIR),
    )


def _err_popup(root: tk.Tk, msg: str):
    win = tk.Toplevel(root)
    win.title("Error")
    win.configure(bg=Theme.PANEL)
    win.resizable(False, False)
    tk.Label(win, text="⚠  ERROR", font=Theme.mono(10, "bold"),
             fg=Theme.WARN, bg=Theme.PANEL, pady=10).pack()
    tk.Label(win, text=msg, font=Theme.mono(9),
             fg=Theme.TEXT, bg=Theme.PANEL,
             justify="left", padx=20, pady=6, wraplength=400).pack()
    tk.Button(win, text="CLOSE", command=win.destroy,
              font=Theme.mono(8), fg=Theme.TEXT_DIM, bg=Theme.PANEL,
              relief="flat", bd=1, highlightbackground=Theme.BORDER,
              cursor="hand2", padx=10, pady=5).pack(pady=(0, 14))
    win.grab_set()


# ─────────────────────────────────────────────────────────────────────────────
#  VIEWS
# ─────────────────────────────────────────────────────────────────────────────

class ConsoleApp:

    def __init__(self, root: tk.Tk):
        self.root    = root
        self.scripts = []
        self._current_view = None

        apply_theme(root, title="qPCR Console", width=860, height=620)

        # ── Header ──────────────────────────────────────────────────────────
        self.header = Header(root)
        self.header.pack(fill="x", side="top")

        # ── Status bar ──────────────────────────────────────────────────────
        self.statusbar = StatusBar(root, left_text="SCRIPTS DIR: ./qPCR_scripts/")
        self.statusbar.pack(fill="x", side="bottom")

        # ── View container ──────────────────────────────────────────────────
        self.container = tk.Frame(root, bg=Theme.BG)
        self.container.pack(fill="both", expand=True)

        # Build view frames
        self.view_home       = self._build_home()
        self.view_planning   = self._build_category_view("planning")
        self.view_processing = self._build_category_view("processing")
        self.view_other      = self._build_category_view("other")

        # Load manifest and populate
        self._load_and_populate()

        # Show home
        self.show_view("home")

    # ── View switcher ────────────────────────────────────────────────────────

    def show_view(self, name: str):
        views = {
            "home":       self.view_home,
            "planning":   self.view_planning,
            "processing": self.view_processing,
            "other":      self.view_other,
        }
        for v in views.values():
            v.pack_forget()
        views[name].pack(fill="both", expand=True)
        self._current_view = name

    # ── HOME VIEW ────────────────────────────────────────────────────────────

    def _build_home(self) -> tk.Frame:
        frame = tk.Frame(self.container, bg=Theme.BG)

        # Title section
        title_frame = tk.Frame(frame, bg=Theme.BG)
        title_frame.pack(pady=(42, 0))

        tk.Label(title_frame, text="SELECT A MODULE",
                 font=Theme.mono(22, "bold"),
                 fg=Theme.TEXT_WHITE, bg=Theme.BG).pack()
        tk.Label(title_frame,
                 text="// qPCR_SCRIPTS INTERFACE  //  CHOOSE WORKFLOW CATEGORY //",
                 font=Theme.mono(8),
                 fg=Theme.TEXT_DIM, bg=Theme.BG).pack(pady=(4, 0))

        # Divider
        div = tk.Frame(frame, bg=Theme.BG)
        div.pack(fill="x", padx=120, pady=22)
        tk.Frame(div, bg=Theme.BORDER, height=1).pack(fill="x")

        # Category cards - first row (Planning and Processing)
        cards_frame = tk.Frame(frame, bg=Theme.BG)
        cards_frame.pack(padx=60)

        self.card_planning   = self._make_category_card(
            cards_frame, "planning",
            icon="📋",
            title="Planning",
            desc="Design experiments, configure primers, calculate\nreagent volumes, and prepare plate layouts.",
            accent=Theme.ACCENT,
            command=lambda: self.show_view("planning"),
        )
        self.card_planning.pack(side="left", fill="both", expand=True,
                                padx=(0, 14), pady=8)

        self.card_processing = self._make_category_card(
            cards_frame, "processing",
            icon="📊",
            title="Processing",
            desc="Analyze Cq values, normalize expression data,\ncalculate fold-changes, and export results.",
            accent=Theme.ACCENT2,
            command=lambda: self.show_view("processing"),
        )
        self.card_processing.pack(side="left", fill="both", expand=True,
                                  padx=(7, 7), pady=8)

        # Second row (Other Tools - centered)
        other_frame = tk.Frame(frame, bg=Theme.BG)
        other_frame.pack(padx=60, pady=(0, 8), fill="x")

        self.card_other = self._make_category_card(
            other_frame, "other",
            icon="🛠️",
            title="Other Tools",
            desc="Utility scripts, data converters, reference\ntools, and miscellaneous lab utilities.",
            accent="#ff9600",
            command=lambda: self.show_view("other"),
        )
        self.card_other.pack(expand=True)

        # Script count labels stored so we can update them after load
        self._count_labels = {}
        return frame

    def _make_category_card(self, parent, cat_id, icon, title, desc,
                             accent, command) -> tk.Frame:
        card = tk.Frame(parent, bg=Theme.PANEL, cursor="hand2",
                        highlightbackground=Theme.BORDER,
                        highlightthickness=1,
                        width=340, height=240)
        card.pack_propagate(False)

        inner = tk.Frame(card, bg=Theme.PANEL)
        inner.place(relx=0.5, rely=0.5, anchor="center")

        icon_lbl = tk.Label(inner, text=icon, font=("", 30),
                            fg=Theme.TEXT_WHITE, bg=Theme.PANEL)
        icon_lbl.pack(pady=(0, 10))
        
        title_lbl = tk.Label(inner, text=title.upper(),
                             font=Theme.mono(15, "bold"),
                             fg=accent, bg=Theme.PANEL)
        title_lbl.pack()

        count_lbl = tk.Label(inner, text="— scripts",
                              font=Theme.mono(7),
                              fg=Theme.TEXT_DIM, bg=Theme.PANEL)
        count_lbl.pack(pady=(2, 8))
        self._count_labels = getattr(self, "_count_labels", {})
        self._count_labels[cat_id] = count_lbl

        desc_lbl = tk.Label(inner, text=desc, font=Theme.ui(9),
                            fg=Theme.TEXT_DIM, bg=Theme.PANEL,
                            justify="center")
        desc_lbl.pack(pady=(0, 14))

        arrow_lbl = tk.Label(inner,
                              text="OPEN MODULE  →",
                              font=Theme.mono(8, "bold"),
                              fg=accent, bg=Theme.PANEL,
                              cursor="hand2")
        arrow_lbl.pack()

        # Click handler
        def on_click(e):
            command()

        def on_enter(e):
            card.config(highlightbackground=accent)
            inner.config(bg=Theme.PANEL_ALT)
            icon_lbl.config(bg=Theme.PANEL_ALT)
            title_lbl.config(bg=Theme.PANEL_ALT)
            count_lbl.config(bg=Theme.PANEL_ALT)
            desc_lbl.config(bg=Theme.PANEL_ALT)
            arrow_lbl.config(bg=Theme.PANEL_ALT)

        def on_leave(e):
            card.config(highlightbackground=Theme.BORDER)
            inner.config(bg=Theme.PANEL)
            icon_lbl.config(bg=Theme.PANEL)
            title_lbl.config(bg=Theme.PANEL)
            count_lbl.config(bg=Theme.PANEL)
            desc_lbl.config(bg=Theme.PANEL)
            arrow_lbl.config(bg=Theme.PANEL)

        # Bind click and hover to all widgets
        for widget in [card, inner, icon_lbl, title_lbl, count_lbl, desc_lbl, arrow_lbl]:
            widget.bind("<Button-1>", on_click)
            widget.bind("<Enter>", on_enter)
            widget.bind("<Leave>", on_leave)

        return card

    # ── CATEGORY VIEW ────────────────────────────────────────────────────────

    def _build_category_view(self, category: str) -> tk.Frame:
        if category == "planning":
            accent = Theme.ACCENT
        elif category == "processing":
            accent = Theme.ACCENT2
        else:  # other
            accent = "#ff9600"

        frame = tk.Frame(self.container, bg=Theme.BG)

        # Sub-header
        sub_header = tk.Frame(frame, bg=Theme.PANEL_ALT)
        sub_header.pack(fill="x")
        tk.Frame(sub_header, bg=Theme.BORDER, height=1).pack(fill="x", side="bottom")

        left_h = tk.Frame(sub_header, bg=Theme.PANEL_ALT)
        left_h.pack(side="left", padx=20, pady=10)
        tk.Label(left_h, text=category.upper(),
                 font=Theme.mono(14, "bold"),
                 fg=accent, bg=Theme.PANEL_ALT).pack(anchor="w")
        lbl = tk.Label(left_h, text="",
                       font=Theme.mono(7), fg=Theme.TEXT_DIM,
                       bg=Theme.PANEL_ALT)
        lbl.pack(anchor="w")
        # store ref so we can update count after load
        setattr(self, f"_cat_count_{category}", lbl)

        back_btn = tk.Button(sub_header, text="← BACK TO HUB",
                             font=Theme.mono(8),
                             fg=Theme.TEXT_DIM, bg=Theme.PANEL_ALT,
                             activeforeground=Theme.ACCENT,
                             activebackground=Theme.PANEL_ALT,
                             relief="flat", bd=1,
                             highlightbackground=Theme.BORDER,
                             highlightthickness=1,
                             cursor="hand2",
                             command=lambda: self.show_view("home"),
                             padx=10, pady=5)
        back_btn.pack(side="right", padx=20, pady=10)
        _hover(back_btn, Theme.ACCENT, Theme.TEXT_DIM)

        # Scrollable script list
        scroll = ScrollableFrame(frame, bg=Theme.BG)
        scroll.pack(fill="both", expand=True, padx=20, pady=16)
        setattr(self, f"_list_frame_{category}", scroll.inner)

        return frame

    # ── POPULATE ─────────────────────────────────────────────────────────────

    def _load_and_populate(self):
        self.statusbar.set_dot(Theme.ACCENT)
        self.statusbar.set_right("SCANNING SCRIPTS…", Theme.ACCENT)

        scripts, error = load_manifest()

        if error:
            self.statusbar.set_dot(Theme.WARN)
            self.statusbar.set_right("MANIFEST ERROR", Theme.WARN)
            # Show error inside both category views
            for cat in ("planning", "processing"):
                self._show_empty(cat, f"⚠  {error}")
            return

        self.scripts = scripts
        planning   = [s for s in scripts if s.get("category") == "planning"]
        processing = [s for s in scripts if s.get("category") == "processing"]
        other      = [s for s in scripts if s.get("category") == "other"]

        # Update home card counts
        if hasattr(self, "_count_labels"):
            for cat, lst in (("planning", planning), ("processing", processing), ("other", other)):
                lbl = self._count_labels.get(cat)
                if lbl:
                    n = len(lst)
                    lbl.config(text=f"{n} script{'s' if n != 1 else ''}")

        # Populate lists
        self._populate_list("planning",   planning,   Theme.ACCENT)
        self._populate_list("processing", processing, Theme.ACCENT2)
        self._populate_list("other",      other,      "#ff9600")

        # Update footer
        n = len(scripts)
        self.statusbar.set_right(
            f"SCRIPTS DETECTED: {n}", Theme.ACCENT)
        self.statusbar.set_dot(Theme.ACCENT2)

    def _populate_list(self, category: str, items: list[dict], accent: str):
        container = getattr(self, f"_list_frame_{category}")
        count_lbl = getattr(self, f"_cat_count_{category}")

        n = len(items)
        count_lbl.config(text=f"{n} script{'s' if n != 1 else ''} available")

        if not items:
            self._show_empty(category, "// NO SCRIPTS FOUND IN THIS CATEGORY //")
            return

        for s in items:
            self._make_script_row(container, s, accent)

    def _make_script_row(self, parent: tk.Frame, script: dict, accent: str):
        row = tk.Frame(parent, bg=Theme.PANEL,
                       highlightbackground=Theme.BORDER,
                       highlightthickness=1,
                       cursor="hand2")
        row.pack(fill="x", pady=5)

        # Colour accent bar on left
        bar = tk.Frame(row, bg=accent, width=3)
        bar.pack(side="left", fill="y")
        bar.pack_propagate(False)

        icon_lbl = tk.Label(row, text=script.get("icon", "📄"),
                             font=("", 18),
                             fg=Theme.TEXT_WHITE, bg=Theme.PANEL, width=3)
        icon_lbl.pack(side="left", padx=(10, 6), pady=12)
        # Make icon non-blocking for clicks
        icon_lbl.bind("<Button-1>", lambda e: None, add="+")

        info = tk.Frame(row, bg=Theme.PANEL)
        info.pack(side="left", fill="both", expand=True, pady=10)

        name_lbl = tk.Label(info, text=script.get("name", "Unnamed Script"),
                            font=Theme.mono(10, "bold"),
                            fg=accent, bg=Theme.PANEL,
                            anchor="w")
        name_lbl.pack(fill="x")

        desc_lbl = tk.Label(info, text=script.get("desc", ""),
                            font=Theme.ui(9), fg=Theme.TEXT_DIM,
                            bg=Theme.PANEL, anchor="w",
                            wraplength=500, justify="left")
        desc_lbl.pack(fill="x")

        badge_text = script.get("category", "").upper()
        badge = tk.Label(row, text=badge_text,
                         font=Theme.mono(7, "bold"),
                         fg=accent, bg=Theme.PANEL,
                         padx=8, pady=3)
        badge.pack(side="right", padx=14)

        # Click handler
        file_rel = script.get("file", "")
        def on_click(e, f=file_rel):
            launch_script(f, self.root)

        def on_enter(e):
            row.config(highlightbackground=accent)
            row.config(bg=Theme.PANEL_ALT)  # Subtle background highlight
            info.config(bg=Theme.PANEL_ALT)
            name_lbl.config(bg=Theme.PANEL_ALT)
            desc_lbl.config(bg=Theme.PANEL_ALT)
        def on_leave(e):
            row.config(highlightbackground=Theme.BORDER)
            row.config(bg=Theme.PANEL)  # Back to normal
            info.config(bg=Theme.PANEL)
            name_lbl.config(bg=Theme.PANEL)
            desc_lbl.config(bg=Theme.PANEL)

        # Bind click events to all clickable widgets
        for widget in [row, bar, icon_lbl, info, name_lbl, desc_lbl, badge]:
            widget.bind("<Button-1>", on_click)
        
        # Bind hover events to all widgets so highlight works everywhere
        for widget in [row, bar, icon_lbl, info, name_lbl, desc_lbl, badge]:
            widget.bind("<Enter>", on_enter)
            widget.bind("<Leave>", on_leave)

    def _show_empty(self, category: str, message: str):
        container = getattr(self, f"_list_frame_{category}", None)
        if container is None:
            return
        for w in container.winfo_children():
            w.destroy()
        tk.Label(container, text=message,
                 font=Theme.mono(8), fg=Theme.TEXT_DIM,
                 bg=Theme.BG, justify="center",
                 wraplength=500).pack(pady=60, padx=30)


# ─────────────────────────────────────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def main():
    root = tk.Tk()
    app  = ConsoleApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
