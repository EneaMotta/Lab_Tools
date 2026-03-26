"""
qpcr_styles.py — Shared theme, colors, and reusable widgets for the qPCR suite.

Every script imports this module to stay visually consistent with the console.
Usage:
    from qpcr_styles import Theme, apply_theme, StyledFrame, StyledButton, ...
"""

import tkinter as tk
from tkinter import ttk
import platform


# ─────────────────────────────────────────────────────────────────────────────
#  COLOR & FONT TOKENS
# ─────────────────────────────────────────────────────────────────────────────

class Theme:
    # Backgrounds
    BG          = "#0a0e17"   # window / root
    PANEL       = "#0f1623"   # cards, frames
    PANEL_ALT   = "#111827"   # slightly lighter panels

    # Borders
    BORDER      = "#1e3a5f"
    BORDER_LT   = "#2a4a7a"

    # Accent colours
    ACCENT      = "#00c8ff"   # planning / primary
    ACCENT2     = "#00ffa3"   # processing / success
    WARN        = "#ff6b35"   # warning / error

    # Text
    TEXT        = "#c8dff0"
    TEXT_DIM    = "#4a6a8a"
    TEXT_WHITE  = "#ffffff"

    # Category tints (background fills)
    PLANNING_TINT   = "#051520"
    PROCESSING_TINT = "#051a10"

    # Fonts — resolved at runtime so we can pick the best available monospace
    @staticmethod
    def mono(size=10, weight="normal"):
        families = ["Share Tech Mono", "Consolas", "Courier New", "monospace"]
        return (families[0], size, weight)

    @staticmethod
    def ui(size=10, weight="normal"):
        families = ["Exo 2", "Segoe UI", "Helvetica Neue", "Arial"]
        return (families[0], size, weight)


# ─────────────────────────────────────────────────────────────────────────────
#  ROOT / WINDOW HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def apply_theme(root: tk.Tk | tk.Toplevel, title: str = "qPCR Suite",
                width: int = 900, height: int = 650):
    """Apply base window settings and dark background to a Tk root or Toplevel."""
    root.title(title)
    root.configure(bg=Theme.BG)
    
    # Get screen dimensions and maximize window (windowed fullscreen)
    root.update_idletasks()
    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    
    # Set to screen size (fullscreen windowed)
    root.geometry(f"{sw}x{sh}+0+0")
    root.minsize(600, 400)

    # ttk dark style
    style = ttk.Style(root)
    _apply_ttk_style(style)
    return style


def _apply_ttk_style(style: ttk.Style):
    style.theme_use("clam")
    style.configure(".",
        background   = Theme.BG,
        foreground   = Theme.TEXT,
        bordercolor  = Theme.BORDER,
        relief       = "flat",
        font         = Theme.ui(10),
    )
    style.configure("TFrame",  background=Theme.BG)
    style.configure("TLabel",  background=Theme.BG,    foreground=Theme.TEXT)
    style.configure("TEntry",
        fieldbackground = Theme.PANEL,
        foreground      = Theme.TEXT,
        insertcolor     = Theme.ACCENT,
        bordercolor     = Theme.BORDER,
        lightcolor      = Theme.BORDER,
        darkcolor       = Theme.BORDER,
    )
    style.map("TEntry",
        bordercolor=[("focus", Theme.ACCENT)],
        lightcolor =[("focus", Theme.ACCENT)],
    )
    style.configure("TCombobox",
        fieldbackground = Theme.PANEL,
        background      = Theme.PANEL,
        foreground      = Theme.TEXT,
        arrowcolor      = Theme.ACCENT,
        bordercolor     = Theme.BORDER,
        selectbackground= Theme.PANEL,
        selectforeground= Theme.TEXT,
    )
    style.map("TCombobox",
        fieldbackground=[("readonly", Theme.PANEL)],
        selectbackground=[("readonly", Theme.PANEL)],
    )
    style.configure("Vertical.TScrollbar",
        background   = Theme.PANEL,
        troughcolor  = Theme.BG,
        arrowcolor   = Theme.TEXT_DIM,
        bordercolor  = Theme.BORDER,
        relief       = "flat",
        width        = 10,
    )
    style.configure("TScrollbar",
        background   = Theme.PANEL,
        troughcolor  = Theme.BG,
        arrowcolor   = Theme.TEXT_DIM,
    )
    style.configure("TSeparator", background=Theme.BORDER)


# ─────────────────────────────────────────────────────────────────────────────
#  REUSABLE WIDGETS
# ─────────────────────────────────────────────────────────────────────────────

class Header(tk.Frame):
    """Top header bar shared by console and all scripts."""

    def __init__(self, parent, subtitle: str = "Quantitative PCR Toolkit — v1.0",
                 badge: str | None = None, badge_color: str = Theme.ACCENT,
                 on_back=None, **kwargs):
        super().__init__(parent, bg=Theme.PANEL, **kwargs)

        # Left: logo + title
        left = tk.Frame(self, bg=Theme.PANEL)
        left.pack(side="left", padx=(16, 0), pady=10)

        tk.Label(left, text="qPCR_CONSOLE",
                 font=Theme.mono(13, "bold"),
                 fg=Theme.ACCENT, bg=Theme.PANEL).pack(anchor="w")
        tk.Label(left, text=subtitle,
                 font=Theme.mono(7),
                 fg=Theme.TEXT_DIM, bg=Theme.PANEL).pack(anchor="w")

        # Right: badge + back button
        right = tk.Frame(self, bg=Theme.PANEL)
        right.pack(side="right", padx=16, pady=10)

        if badge:
            tk.Label(right, text=badge.upper(),
                     font=Theme.mono(7, "bold"),
                     fg=badge_color, bg=Theme.PANEL,
                     padx=8, pady=3,
                     relief="flat",
                     bd=1).pack(side="right", padx=(8, 0))

        if on_back:
            btn = tk.Button(right, text="← BACK TO HUB",
                            font=Theme.mono(7),
                            fg=Theme.TEXT_DIM, bg=Theme.PANEL,
                            activeforeground=Theme.ACCENT,
                            activebackground=Theme.PANEL,
                            relief="flat", bd=1,
                            cursor="hand2",
                            command=on_back,
                            padx=10, pady=4)
            btn.pack(side="right")
            _hover(btn, Theme.ACCENT, Theme.TEXT_DIM)

        # Bottom border line
        tk.Frame(self, bg=Theme.BORDER, height=1).pack(
            side="bottom", fill="x")


class StatusBar(tk.Frame):
    """Bottom status / footer bar."""

    def __init__(self, parent, left_text: str = "", **kwargs):
        super().__init__(parent, bg=Theme.PANEL, **kwargs)
        tk.Frame(self, bg=Theme.BORDER, height=1).pack(fill="x", side="top")

        self._left = tk.Label(self, text=left_text,
                               font=Theme.mono(7), fg=Theme.TEXT_DIM,
                               bg=Theme.PANEL)
        self._left.pack(side="left", padx=16, pady=6)

        self._right = tk.Label(self, text="",
                                font=Theme.mono(7), fg=Theme.TEXT_DIM,
                                bg=Theme.PANEL)
        self._right.pack(side="right", padx=16, pady=6)

        # Status dot
        self._dot = tk.Label(self, text="●", font=Theme.mono(9),
                              fg=Theme.ACCENT2, bg=Theme.PANEL)
        self._dot.pack(side="right")

    def set_right(self, text: str, color: str = Theme.TEXT_DIM):
        self._right.config(text=text, fg=color)

    def set_dot(self, color: str):
        self._dot.config(fg=color)

    def set_left(self, text: str):
        self._left.config(text=text)


class PanelFrame(tk.Frame):
    """A bordered card panel with an optional header label."""

    def __init__(self, parent, title: str | None = None,
                 accent: str = Theme.ACCENT, **kwargs):
        bg = kwargs.pop("bg", Theme.PANEL)
        super().__init__(parent, bg=bg, bd=1, relief="flat",
                         highlightbackground=Theme.BORDER,
                         highlightthickness=1, **kwargs)

        if title:
            header = tk.Frame(self, bg=Theme.PANEL_ALT)
            header.pack(fill="x", side="top")

            tk.Label(header, text="● " + title.upper(),
                     font=Theme.mono(8, "bold"),
                     fg=accent, bg=Theme.PANEL_ALT,
                     pady=6, padx=12).pack(side="left")

            tk.Frame(self, bg=Theme.BORDER, height=1).pack(fill="x")

        self.body = tk.Frame(self, bg=bg)
        self.body.pack(fill="both", expand=True, padx=12, pady=10)


class StyledButton(tk.Button):
    """Accent-bordered flat button matching the dark theme."""

    def __init__(self, parent, text: str, command=None,
                 accent: str = Theme.ACCENT,
                 width: int = 18, **kwargs):
        super().__init__(parent,
            text=text, command=command,
            font=Theme.mono(8, "bold"),
            fg=accent, bg=Theme.PANEL,
            activeforeground=Theme.BG,
            activebackground=accent,
            relief="flat", bd=1,
            highlightbackground=accent,
            highlightthickness=1,
            cursor="hand2",
            width=width,
            padx=12, pady=6,
            **kwargs)
        _hover(self, Theme.BG, accent, bg_on=accent, bg_off=Theme.PANEL)


class FormField:
    """Label + Entry pair, returns the StringVar."""

    def __init__(self, parent, label: str, row: int, col: int = 0,
                 colspan: int = 1, placeholder: str = ""):
        bg = parent.cget("bg") if hasattr(parent, "cget") else Theme.PANEL

        tk.Label(parent, text=label.upper(),
                 font=Theme.mono(7), fg=Theme.TEXT_DIM, bg=bg
                 ).grid(row=row*2, column=col, columnspan=colspan,
                        sticky="w", padx=(0, 8), pady=(8, 2))

        self.var = tk.StringVar()
        self.entry = ttk.Entry(parent, textvariable=self.var,
                               font=Theme.mono(9))
        self.entry.grid(row=row*2+1, column=col, columnspan=colspan,
                        sticky="ew", pady=(0, 4))
        if placeholder:
            _add_placeholder(self.entry, placeholder, self.var)


class FormDropdown:
    """Label + Combobox pair, returns the StringVar."""

    def __init__(self, parent, label: str, options: list[str],
                 row: int, col: int = 0, colspan: int = 1):
        bg = parent.cget("bg") if hasattr(parent, "cget") else Theme.PANEL

        tk.Label(parent, text=label.upper(),
                 font=Theme.mono(7), fg=Theme.TEXT_DIM, bg=bg
                 ).grid(row=row*2, column=col, columnspan=colspan,
                        sticky="w", padx=(0, 8), pady=(8, 2))

        self.var = tk.StringVar()
        self.combo = ttk.Combobox(parent, textvariable=self.var,
                                  values=options, state="readonly",
                                  font=Theme.mono(9))
        self.combo.grid(row=row*2+1, column=col, columnspan=colspan,
                        sticky="ew", pady=(0, 4))


class ScrollableFrame(tk.Frame):
    """A vertically scrollable container."""

    def __init__(self, parent, **kwargs):
        bg = kwargs.pop("bg", Theme.BG)
        super().__init__(parent, bg=bg, **kwargs)

        canvas = tk.Canvas(self, bg=bg, bd=0,
                           highlightthickness=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical",
                                  command=canvas.yview)
        self.inner = tk.Frame(canvas, bg=bg)

        self.inner.bind("<Configure>",
            lambda e: canvas.configure(
                scrollregion=canvas.bbox("all")))

        canvas.create_window((0, 0), window=self.inner, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # Mouse-wheel scroll
        def _on_wheel(event):
            delta = -1 * (event.delta // 120) if event.delta else (
                1 if event.num == 5 else -1)
            canvas.yview_scroll(delta, "units")

        canvas.bind_all("<MouseWheel>", _on_wheel)
        canvas.bind_all("<Button-4>",   _on_wheel)
        canvas.bind_all("<Button-5>",   _on_wheel)


class ResultsTable(tk.Frame):
    """A simple grid-based read-only table with dark styling."""

    def __init__(self, parent, columns: list[tuple[str, int]],
                 accent: str = Theme.ACCENT2, **kwargs):
        """
        columns: list of (header_text, column_width_chars)
        """
        bg = kwargs.pop("bg", Theme.PANEL)
        super().__init__(parent, bg=bg, **kwargs)
        self._cols   = columns
        self._accent = accent
        self._row    = 0

        # Header row
        for c, (text, w) in enumerate(columns):
            tk.Label(self, text=text.upper(),
                     font=Theme.mono(7, "bold"),
                     fg=Theme.TEXT_DIM, bg=bg,
                     width=w, anchor="w",
                     padx=6, pady=4
                     ).grid(row=0, column=c, sticky="ew", padx=1)

        # Separator
        sep = tk.Frame(self, bg=Theme.BORDER, height=1)
        sep.grid(row=1, column=0, columnspan=len(columns), sticky="ew", pady=2)
        self._row = 2

        for c in range(len(columns)):
            self.grid_columnconfigure(c, weight=1)

    def add_row(self, values: list[str],
                badges: dict[int, str] | None = None):
        """Add a data row. badges={col_index: 'PASS'|'WARN'} for colored badges."""
        bg_row = Theme.PANEL if self._row % 2 == 0 else Theme.PANEL_ALT
        badges = badges or {}

        for c, (val, (_, w)) in enumerate(zip(values, self._cols)):
            if c in badges:
                color = Theme.ACCENT2 if badges[c] == "PASS" else Theme.WARN
                lbl = tk.Label(self, text=val,
                               font=Theme.mono(8, "bold"),
                               fg=color, bg=bg_row,
                               width=w, anchor="w", padx=6, pady=5)
            else:
                is_seq = len(val) > 6 and all(
                    ch in "ATCGatcg" for ch in val.replace(" ",""))
                color  = self._accent if is_seq else Theme.TEXT
                lbl    = tk.Label(self, text=val,
                                  font=Theme.mono(9 if is_seq else 8),
                                  fg=color, bg=bg_row,
                                  width=w, anchor="w", padx=6, pady=5)
            lbl.grid(row=self._row, column=c, sticky="ew", padx=1)

        self._row += 1

    def clear(self):
        for widget in self.winfo_children():
            info = widget.grid_info()
            if info and int(info.get("row", 0)) >= 2:
                widget.destroy()
        self._row = 2


# ─────────────────────────────────────────────────────────────────────────────
#  INTERNAL HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _hover(widget, fg_on, fg_off, bg_on=None, bg_off=None):
    """Bind enter/leave color changes to a widget."""
    def on_enter(e):
        widget.config(fg=fg_on)
        if bg_on:  widget.config(bg=bg_on)
    def on_leave(e):
        widget.config(fg=fg_off)
        if bg_off: widget.config(bg=bg_off)
    widget.bind("<Enter>", on_enter)
    widget.bind("<Leave>", on_leave)


def _add_placeholder(entry: ttk.Entry, text: str, var: tk.StringVar):
    """Show grey placeholder text when entry is empty."""
    def on_focus_in(e):
        if var.get() == text:
            var.set("")
            entry.config(foreground=Theme.TEXT)
    def on_focus_out(e):
        if not var.get():
            var.set(text)
            entry.config(foreground=Theme.TEXT_DIM)

    var.set(text)
    entry.config(foreground=Theme.TEXT_DIM)
    entry.bind("<FocusIn>",  on_focus_in)
    entry.bind("<FocusOut>", on_focus_out)


def flash_message(root: tk.Misc, message: str,
                  color: str = Theme.WARN, duration_ms: int = 2800):
    """Show a temporary toast message at the bottom of the window."""
    toast = tk.Toplevel(root)
    toast.overrideredirect(True)
    toast.configure(bg=Theme.PANEL)
    toast.attributes("-topmost", True)

    tk.Label(toast, text=message,
             font=Theme.mono(8), fg=color, bg=Theme.PANEL,
             padx=20, pady=10).pack()

    # Position near bottom-centre of root
    root.update_idletasks()
    rx = root.winfo_rootx()
    ry = root.winfo_rooty()
    rw = root.winfo_width()
    rh = root.winfo_height()
    toast.update_idletasks()
    tw = toast.winfo_width()
    th = toast.winfo_height()
    toast.geometry(f"+{rx + (rw - tw)//2}+{ry + rh - th - 40}")

    toast.after(duration_ms, toast.destroy)
