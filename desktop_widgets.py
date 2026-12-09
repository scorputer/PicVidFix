"""Dark theme and reusable widgets for the PicVidFix desktop app.

The desktop window is built from these pieces so it looks and behaves like
the web edition:

``apply_theme``  the dark color scheme and fonts (same colors as web/styles.css)
``ScrollFrame``  a vertically scrolling area (the sidebar)
``SliderRow``    label, value read-out, type-in box, reset button and slider
``Segmented``    a row of mutually exclusive buttons (Before / Split / After)
``Timeline``     a video scrubber that also shows a mask's frame range

Everything here is plain Tkinter/ttk, which ships with Python.
"""

from __future__ import annotations

import sys
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from typing import Callable

from PIL import Image, ImageDraw, ImageTk

from desktop_logic import (
    ValueFormat,
    format_value,
    frame_from_timeline,
    is_modified,
    parse_number,
    timeline_x,
)

# Colors shared with the web edition (web/styles.css).
BG = "#0b0f15"          # behind the photo
SURFACE = "#121821"     # panels and bars
SURFACE_2 = "#19212c"   # raised controls
SURFACE_3 = "#212b38"   # hover
BORDER = "#263142"
TEXT = "#e9eef5"
MUTED = "#8d99aa"
ACCENT = "#7ce8c0"      # brand mint
ACCENT_INK = "#052019"  # text on the accent color
ACCENT_DIM = "#2c5c4b"  # accent mixed into the dark surface
DANGER = "#ff7c87"

FONTS: dict[str, tuple] = {}

# Tk forgets images that Python no longer references, so keep them here.
_IMAGES: list[ImageTk.PhotoImage] = []


def _hex_rgba(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16), alpha


def _drawn(root: tk.Misc, width: int, height: int, draw: Callable) -> ImageTk.PhotoImage:
    """Draw at 4× size and shrink, for smooth (antialiased) round shapes."""
    big = Image.new("RGBA", (width * 4, height * 4), (0, 0, 0, 0))
    draw(ImageDraw.Draw(big), 4)
    image = ImageTk.PhotoImage(big.resize((width, height), Image.LANCZOS), master=root)
    _IMAGES.append(image)
    return image


def _switch_image(root, on: bool, enabled: bool = True) -> ImageTk.PhotoImage:
    """A pill-shaped toggle (34×18) with 8 px of space for the label."""
    track = ACCENT if on else SURFACE_3
    knob = ACCENT_INK if on else MUTED
    if not enabled:
        track, knob = SURFACE_2, BORDER

    def draw(d, k):
        d.rounded_rectangle((0, 0, 34 * k - 1, 18 * k - 1), radius=9 * k, fill=_hex_rgba(track))
        x = (18 if on else 2) * k
        d.ellipse((x, 2 * k, x + 14 * k, 16 * k), fill=_hex_rgba(knob))

    return _drawn(root, 42, 18, draw)


def _thumb_image(root, enabled: bool = True) -> ImageTk.PhotoImage:
    fill = TEXT if enabled else SURFACE_3

    def draw(d, k):
        d.ellipse((1 * k, 1 * k, 17 * k, 17 * k), fill=_hex_rgba(fill),
                  outline=_hex_rgba(BG), width=k)

    return _drawn(root, 18, 18, draw)


def _trough_image(root) -> ImageTk.PhotoImage:
    """A thin rounded bar, 18 px tall so the round thumb fits."""
    def draw(d, k):
        d.rounded_rectangle((0, 7 * k, 20 * k - 1, 11 * k), radius=2 * k,
                            fill=_hex_rgba(SURFACE_3))

    return _drawn(root, 20, 18, draw)


def _first_available(candidates: list[str], fallback: str) -> str:
    available = set(tkfont.families())
    return next((name for name in candidates if name in available), fallback)


def apply_theme(root: tk.Tk) -> ttk.Style:
    """Apply the dark theme to every ttk widget in the application."""
    family = _first_available(
        ["Segoe UI", "SF Pro Text", "Helvetica Neue", "Ubuntu", "Cantarell",
         "DejaVu Sans", "Arial"], "TkDefaultFont")
    mono = _first_available(
        ["Cascadia Mono", "Consolas", "SF Mono", "Menlo", "DejaVu Sans Mono",
         "Courier New"], "TkFixedFont")
    FONTS.update(
        base=(family, 10), small=(family, 9), bold=(family, 10, "bold"),
        heading=(family, 9, "bold"), title=(family, 13, "bold"),
        brand=(family, 14, "bold"), icon=(family, 15), mono=(mono, 10),
        mono_small=(mono, 9),
    )
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
        tkfont.nametofont(name).configure(family=family, size=10)

    root.configure(background=BG)
    # Classic Tk widgets (menus, the canvas) read these defaults.
    root.option_add("*Menu.background", SURFACE_2)
    root.option_add("*Menu.foreground", TEXT)
    root.option_add("*Menu.activeBackground", SURFACE_3)
    root.option_add("*Menu.activeForeground", TEXT)
    root.option_add("*Menu.borderWidth", 0)

    style = ttk.Style(root)
    style.theme_use("clam")  # the most customizable built-in theme
    style.configure(".", background=SURFACE, foreground=TEXT, font=FONTS["base"],
                    bordercolor=BORDER, darkcolor=SURFACE, lightcolor=SURFACE,
                    troughcolor=SURFACE_3, focuscolor=ACCENT,
                    selectbackground=ACCENT_DIM, selectforeground=TEXT,
                    insertcolor=TEXT, fieldbackground=SURFACE_2)
    style.configure("TFrame", background=SURFACE)
    style.configure("Bg.TFrame", background=BG)
    style.configure("Raised.TFrame", background=SURFACE_2)
    style.configure("TLabel", background=SURFACE, foreground=TEXT)
    style.configure("Bg.TLabel", background=BG, foreground=MUTED)
    style.configure("Muted.TLabel", foreground=MUTED, font=FONTS["small"])
    style.configure("Heading.TLabel", foreground=MUTED, font=FONTS["heading"])
    style.configure("Title.TLabel", font=FONTS["title"])
    style.configure("Brand.TLabel", font=FONTS["brand"])
    style.configure("Version.TLabel", foreground=MUTED, font=FONTS["small"],
                    background=SURFACE_2, padding=(6, 1))
    style.configure("Value.TLabel", foreground=MUTED, font=FONTS["mono"])
    style.configure("ValueOn.TLabel", foreground=ACCENT, font=FONTS["mono"])

    def button(name: str, bg: str, fg: str, hover: str, border: str = BORDER,
               padding=(12, 6), font=None) -> None:
        style.configure(name, background=bg, foreground=fg, bordercolor=border,
                        darkcolor=bg, lightcolor=bg, padding=padding,
                        relief="flat", focusthickness=1, font=font or FONTS["base"])
        style.map(name,
                  background=[("disabled", SURFACE), ("pressed", hover), ("active", hover)],
                  foreground=[("disabled", "#4d5866")],
                  bordercolor=[("focus", ACCENT)])

    button("TButton", SURFACE_2, TEXT, SURFACE_3)
    button("Accent.TButton", ACCENT, ACCENT_INK, "#a2f0d4", ACCENT, font=FONTS["bold"])
    button("Danger.TButton", SURFACE_2, DANGER, SURFACE_3)
    button("Icon.TButton", SURFACE_2, TEXT, SURFACE_3, padding=(8, 4), font=FONTS["icon"])
    button("Small.TButton", SURFACE_2, TEXT, SURFACE_3, padding=(6, 2), font=FONTS["small"])
    button("Reset.TButton", SURFACE, MUTED, SURFACE_3, SURFACE, padding=(4, 0))
    # Chips: pick one item (mask list, add-mask buttons, segmented control).
    button("Chip.TButton", SURFACE_2, MUTED, SURFACE_3, padding=(10, 4))
    button("ChipOn.TButton", ACCENT_DIM, ACCENT, ACCENT_DIM, ACCENT, padding=(10, 4))
    button("ChipOff.TButton", SURFACE_2, "#56606e", SURFACE_3, padding=(10, 4))
    button("Seg.TButton", SURFACE_2, MUTED, SURFACE_3, SURFACE_2, padding=(12, 5))
    button("SegOn.TButton", TEXT, BG, TEXT, TEXT, padding=(12, 5), font=FONTS["bold"])
    # Sidebar tabs: icon above a label.
    button("Tab.TButton", SURFACE, MUTED, SURFACE_2, SURFACE, padding=(1, 6),
           font=FONTS["small"])
    button("TabOn.TButton", SURFACE, ACCENT, SURFACE_2, SURFACE, padding=(1, 6),
           font=(FONTS["small"][0], FONTS["small"][1], "bold"))
    # clam gives buttons a minimum width of 11 characters; tabs need less.
    for name in ("Tab.TButton", "TabOn.TButton", "Chip.TButton", "ChipOn.TButton",
                 "ChipOff.TButton", "Small.TButton", "Seg.TButton", "SegOn.TButton"):
        style.configure(name, width=-4)

    # Checkbuttons are drawn as toggle switches, like the web edition.
    style.element_create(
        "pv.Switch.indicator", "image", _switch_image(root, False),
        ("disabled", "selected", _switch_image(root, True, False)),
        ("disabled", _switch_image(root, False, False)),
        ("selected", _switch_image(root, True)))
    style.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
        ("pv.Switch.indicator", {"side": "left", "sticky": ""}),
        ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
            ("Checkbutton.label", {"sticky": "nswe"})]})]})])
    style.configure("TCheckbutton", background=SURFACE, foreground=TEXT, padding=(0, 4))
    style.map("TCheckbutton", background=[("active", SURFACE)],
              foreground=[("disabled", "#4d5866")])
    # Sliders: a thin bar with a round thumb.
    style.element_create("pv.Horizontal.Scale.trough", "image", _trough_image(root),
                         border=(9, 0, 9, 0), sticky="ew")
    style.element_create("pv.Horizontal.Scale.slider", "image", _thumb_image(root),
                         ("disabled", _thumb_image(root, False)))
    style.layout("Horizontal.TScale", [("pv.Horizontal.Scale.trough", {
        "sticky": "ew", "children": [
            ("pv.Horizontal.Scale.slider", {"side": "left", "sticky": ""})]})])
    style.configure("Horizontal.TScale", background=SURFACE)
    style.configure("TEntry", fieldbackground=SURFACE_2, foreground=TEXT,
                    bordercolor=BORDER, padding=(6, 3), insertcolor=TEXT)
    style.map("TEntry", bordercolor=[("focus", ACCENT)],
              fieldbackground=[("disabled", SURFACE)])
    style.configure("TSpinbox", fieldbackground=SURFACE_2, foreground=TEXT,
                    arrowcolor=MUTED, background=SURFACE_2, bordercolor=BORDER,
                    padding=(6, 2))
    style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=SURFACE_2,
                    bordercolor=SURFACE, lightcolor=ACCENT, darkcolor=ACCENT, thickness=4)
    style.configure("Vertical.TScrollbar", background=SURFACE_2, troughcolor=SURFACE,
                    bordercolor=SURFACE, arrowcolor=MUTED, lightcolor=SURFACE_2,
                    darkcolor=SURFACE_2, gripcount=0, arrowsize=12)
    style.configure("TSeparator", background=BORDER)
    return style


class ScrollFrame(ttk.Frame):
    """A frame whose ``inner`` frame scrolls vertically with the mouse wheel."""

    def __init__(self, parent: tk.Widget, **kwargs) -> None:
        super().__init__(parent, **kwargs)
        self.canvas = tk.Canvas(self, background=SURFACE, highlightthickness=0, bd=0)
        bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = ttk.Frame(self.canvas, padding=(16, 12, 14, 16))
        window = self.canvas.create_window((0, 0), anchor="nw", window=self.inner)
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(
            window, width=e.width))
        # One application-wide wheel handler; it scrolls only when the
        # pointer is over this area (including over its sliders and buttons).
        self.bind_all("<MouseWheel>", self._on_wheel, add="+")
        self.bind_all("<Button-4>", lambda e: self._on_wheel(e, -1), add="+")
        self.bind_all("<Button-5>", lambda e: self._on_wheel(e, 1), add="+")

    def _pointer_inside(self, event) -> bool:
        widget = self.winfo_containing(event.x_root, event.y_root)
        return widget is not None and str(widget).startswith(str(self))

    def _on_wheel(self, event, direction: int | None = None) -> None:
        if not self._pointer_inside(event):
            return
        if direction is None:
            # Windows reports multiples of 120; macOS reports small numbers.
            delta = event.delta if sys.platform == "darwin" else event.delta / 120
            direction = -1 if delta > 0 else 1
            steps = max(1, round(abs(delta)))
        else:
            steps = 1
        self.canvas.yview_scroll(direction * steps * 3, "units")

    def scroll_to_top(self) -> None:
        self.canvas.yview_moveto(0)


class SliderRow(ttk.Frame):
    """One adjustment: label, value (click to type), reset button and slider.

    ``on_change(value)`` runs continuously while dragging (for live preview);
    ``on_commit(value)`` runs once an edit is finished (mouse released,
    Enter pressed, or reset), which is when undo history is recorded.
    """

    def __init__(self, parent: tk.Widget, label: str, low: float, high: float,
                 default: float, fmt: ValueFormat,
                 on_change: Callable[[float], None],
                 on_commit: Callable[[float], None] | None = None) -> None:
        super().__init__(parent)
        self.low, self.high, self.default, self.fmt = low, high, default, fmt
        self.on_change, self.on_commit = on_change, on_commit
        self.var = tk.DoubleVar(value=default)
        self._quiet = False

        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text=label).pack(side="left")
        self.reset_button = ttk.Button(top, text="↺", style="Reset.TButton",
                                       width=2, command=self.reset, takefocus=False)
        self.reset_button.pack(side="right")
        self.value_label = ttk.Label(top, style="Value.TLabel", cursor="xterm")
        self.value_label.pack(side="right", padx=(0, 4))
        self.value_label.bind("<Button-1>", lambda _e: self._start_typing())
        self.entry = ttk.Entry(top, width=10, font=FONTS.get("mono"), justify="right")
        self.entry.bind("<Return>", lambda _e: self._finish_typing(True))
        self.entry.bind("<KP_Enter>", lambda _e: self._finish_typing(True))
        self.entry.bind("<Escape>", lambda _e: self._finish_typing(False))
        self.entry.bind("<FocusOut>", lambda _e: self._finish_typing(True))

        self.scale = ttk.Scale(self, from_=low, to=high, variable=self.var,
                               command=self._dragged)
        self.scale.pack(fill="x", pady=(2, 0))
        self.scale.bind("<ButtonRelease-1>", lambda _e: self._commit())
        self.scale.bind("<Double-Button-1>", lambda _e: self.reset())
        self._refresh()

    # Reading and writing ---------------------------------------------------
    def get(self) -> float:
        return float(self.var.get())

    def set(self, value: float) -> None:
        """Show a value without calling the callbacks (used when syncing)."""
        if value > self.high:
            self.set_maximum(value)
        self._quiet = True
        self.var.set(value)
        self._quiet = False
        self._refresh()

    def set_maximum(self, high: float) -> None:
        """Widen the slider (white-balance gains can exceed 8× after picking)."""
        self.high = high
        self.scale.configure(to=high)

    def reset(self) -> None:
        self.set(self.default)
        self.on_change(self.default)
        self._commit()

    # Internals --------------------------------------------------------------
    def _dragged(self, _text: str) -> None:
        if self._quiet:
            return
        self._refresh()
        self.on_change(self.get())

    def _commit(self) -> None:
        if self.on_commit is not None:
            self.on_commit(self.get())

    def _refresh(self) -> None:
        value = self.get()
        self.value_label.configure(
            text=format_value(value, self.fmt),
            style="ValueOn.TLabel" if is_modified(value, self.default) else "Value.TLabel")

    def _start_typing(self) -> None:
        if str(self.scale.cget("state")) == "disabled":
            return
        self.value_label.pack_forget()
        self.entry.pack(side="right", padx=(0, 4))
        self.entry.delete(0, "end")
        self.entry.insert(0, f"{self.get() * self.fmt.scale:.{max(self.fmt.decimals, 0)}f}")
        self.entry.select_range(0, "end")
        self.entry.focus_set()

    def _finish_typing(self, accept: bool) -> None:
        if not self.entry.winfo_ismapped():
            return
        if accept:
            try:
                scale = self.fmt.scale or 1
                value = parse_number(self.entry.get(), self.low * scale,
                                     max(self.high, self.low) * scale) / scale
            except ValueError:
                value = None
                self.bell()
            if value is not None:
                self.set(value)
                self.on_change(value)
                self._commit()
        self.entry.pack_forget()
        self.value_label.pack(side="right", padx=(0, 4))


class Segmented(ttk.Frame):
    """Mutually exclusive buttons; ``command(value)`` runs on a click."""

    def __init__(self, parent: tk.Widget, options: list[tuple[str, str]],
                 command: Callable[[str], None], value: str | None = None,
                 style_prefix: str = "Seg") -> None:
        super().__init__(parent, style="Raised.TFrame", padding=2)
        self.command, self.prefix = command, style_prefix
        self.buttons: dict[str, ttk.Button] = {}
        for key, label in options:
            button = ttk.Button(self, text=label, takefocus=False,
                                command=lambda k=key: self._clicked(k))
            button.pack(side="left")
            self.buttons[key] = button
        self.set(value or options[0][0])

    def set(self, value: str) -> None:
        self.value = value
        for key, button in self.buttons.items():
            button.configure(style=f"{self.prefix}{'On' if key == value else ''}.TButton")

    def _clicked(self, value: str) -> None:
        self.set(value)
        self.command(value)


class Timeline(tk.Canvas):
    """A video scrubber with frame ticks and an optional highlighted range.

    ``on_seek(frame)`` runs while clicking or dragging; ``on_release()``
    when the mouse button is released.
    """

    HEIGHT = 34
    PAD = 9  # room at both ends for the playhead knob

    def __init__(self, parent: tk.Widget, on_seek: Callable[[int], None],
                 on_release: Callable[[], None] | None = None) -> None:
        super().__init__(parent, height=self.HEIGHT, background=SURFACE,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.on_seek, self.on_release = on_seek, on_release
        self.frame_count = 0
        self.frame = 0
        self.range: tuple[int, int | None] | None = None
        self.enabled = False
        self.bind("<Configure>", lambda _e: self.redraw())
        self.bind("<ButtonPress-1>", self._pointer)
        self.bind("<B1-Motion>", self._pointer)
        self.bind("<ButtonRelease-1>", lambda _e: self.on_release and self.on_release())

    def configure_clip(self, frame_count: int) -> None:
        self.frame_count = max(0, frame_count)
        self.enabled = self.frame_count > 1
        self.redraw()

    def set_frame(self, frame: int) -> None:
        self.frame = frame
        self.redraw()

    def set_range(self, frame_range: tuple[int, int | None] | None) -> None:
        """Highlight a mask's frames (start, end or None for "to the end")."""
        self.range = frame_range
        self.redraw()

    def _track(self) -> tuple[float, float]:
        width = max(1, self.winfo_width())
        return self.PAD, max(1, width - 2 * self.PAD)

    def _pointer(self, event) -> None:
        if not self.enabled:
            return
        left, width = self._track()
        self.on_seek(frame_from_timeline(event.x, left, width, self.frame_count))

    def redraw(self) -> None:
        self.delete("all")
        left, width = self._track()
        mid = self.HEIGHT / 2
        self.create_rectangle(left, mid - 3, left + width, mid + 3,
                              fill=SURFACE_3, outline="")
        if not self.enabled:
            return
        count = self.frame_count
        if self.range is not None:
            start, end = self.range
            x1 = timeline_x(start, left, width, count)
            x2 = timeline_x(count - 1 if end is None else end, left, width, count)
            # A band the full height marks where the mask applies.
            self.create_rectangle(x1, 4, max(x2, x1 + 2), self.HEIGHT - 4,
                                  fill=ACCENT_DIM, outline=ACCENT, width=1)
        x = timeline_x(self.frame, left, width, count)
        self.create_rectangle(left, mid - 3, x, mid + 3, fill=MUTED, outline="")
        self.create_line(x, 3, x, self.HEIGHT - 3, fill=TEXT, width=2)
        self.create_oval(x - 6, mid - 6, x + 6, mid + 6, fill=TEXT, outline=BG, width=2)
