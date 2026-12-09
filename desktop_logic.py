"""Pure interface logic for the PicVidFix desktop app (no Tk, easy to test).

The desktop window (``video_color_gui.py``) asks these small functions
questions such as "where is the photo drawn inside the viewer?", "what
should this mouse drag do?" and "how should this value be shown?". Keeping
them free of Tk means the unit tests in ``tests/test_desktop_logic.py`` can
check them quickly, without opening a window.

They mirror ``web/interaction.js`` and ``web/control-values.js`` so both
editions behave the same way.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# How close (in screen pixels) the mouse must be to grab a mask handle.
HANDLE_GRAB_DISTANCE = 14

# Compare modes for the viewer.
COMPARE_BEFORE = "before"
COMPARE_SPLIT = "split"
COMPARE_AFTER = "after"

# What a mouse drag on the viewer does.
DRAG_TOOL = "tool"      # draw a rectangle for the active tool
DRAG_MASK = "mask"      # move a mask handle
DRAG_SPLIT = "split"    # move the before/after divider
DRAG_NONE = "none"


# --------------------------------------------------------------------------
# Value display
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class ValueFormat:
    """How a slider value is shown: "+0.35 EV", "1.20×", "35%"."""

    decimals: int = 2
    signed: bool = False
    suffix: str = ""
    scale: float = 1.0  # e.g. 100 shows 0.35 as 35 (with suffix "%")


def format_value(value: float, fmt: ValueFormat) -> str:
    """Format a value for display, with a real minus sign and units.

    Values that round to zero never show a sign ("0.00", not "−0.00").
    """
    shown = value * fmt.scale
    text = f"{abs(shown):.{fmt.decimals}f}"
    if float(text) == 0:
        sign = ""
    elif shown < 0:
        sign = "−"  # a proper minus sign, easier to read than "-"
    else:
        sign = "+" if fmt.signed else ""
    suffix = fmt.suffix
    if suffix and suffix not in ("×", "%", "°"):
        suffix = " " + suffix
    return sign + text + suffix


def parse_number(text: str, low: float, high: float) -> float:
    """Read a typed number: accepts "1,5", "−2", "+0.3"; clamps to the range.

    Raises ValueError for text that is not a number.
    """
    cleaned = text.strip().replace(",", ".").replace("−", "-")
    for unit in ("ev", "×", "x", "%", "°"):
        if cleaned.lower().endswith(unit):
            cleaned = cleaned[: -len(unit)].strip()
    value = float(cleaned)
    if not math.isfinite(value):
        raise ValueError("Please type a finite number.")
    return min(high, max(low, value))


def is_modified(value: float, default: float) -> bool:
    return abs(value - default) > 1e-9


# --------------------------------------------------------------------------
# Viewer geometry
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    width: float
    height: float


def fit_rect(image_w: int, image_h: int, box_w: int, box_h: int,
             padding: int = 0, upscale: bool = False) -> Rect:
    """Where an image is drawn when fitted (centered) inside a box.

    ``upscale=False`` never enlarges small images beyond 100%.
    """
    if image_w <= 0 or image_h <= 0:
        raise ValueError("Image size must be positive.")
    avail_w = max(1, box_w - 2 * padding)
    avail_h = max(1, box_h - 2 * padding)
    scale = min(avail_w / image_w, avail_h / image_h)
    if not upscale:
        scale = min(scale, 1.0)
    width = max(1, round(image_w * scale))
    height = max(1, round(image_h * scale))
    return Rect((box_w - width) / 2, (box_h - height) / 2, width, height)


def to_fraction(rect: Rect, x: float, y: float, clamp: bool = True) -> tuple[float, float]:
    """Screen position -> position as fractions of the picture (0..1)."""
    fx = (x - rect.x) / rect.width
    fy = (y - rect.y) / rect.height
    if clamp:
        fx, fy = min(1.0, max(0.0, fx)), min(1.0, max(0.0, fy))
    return fx, fy


def to_screen(rect: Rect, fx: float, fy: float) -> tuple[float, float]:
    """Picture fractions -> screen position."""
    return rect.x + fx * rect.width, rect.y + fy * rect.height


def to_image_pixel(rect: Rect, x: float, y: float,
                   image_w: int, image_h: int) -> tuple[int, int] | None:
    """Screen position -> full-resolution pixel, or None outside the picture."""
    fx, fy = to_fraction(rect, x, y, clamp=False)
    if not (0 <= fx < 1 and 0 <= fy < 1):
        return None
    return min(image_w - 1, int(fx * image_w)), min(image_h - 1, int(fy * image_h))


def split_from_pointer(rect: Rect, x: float) -> float:
    """Divider position (percent of the picture width) for a pointer x."""
    return round(min(100.0, max(0.0, (x - rect.x) / rect.width * 100)), 1)


def choose_drag_action(*, tool_active: bool, on_mask_handle: bool,
                       compare_mode: str) -> str:
    """Decide what a mouse drag on the viewer does, in priority order.

    1. An active tool (pick neutral area, subject area) wins: the user
       asked for it explicitly.
    2. A mask handle: small targets that would otherwise be impossible to
       grab when they sit on the divider.
    3. In split view, a drag anywhere on the picture moves the divider
       (the picture is always fitted, so there is nothing to pan).
    """
    if tool_active:
        return DRAG_TOOL
    if on_mask_handle:
        return DRAG_MASK
    if compare_mode == COMPARE_SPLIT:
        return DRAG_SPLIT
    return DRAG_NONE


def rect_from_drag(start: tuple[float, float], end: tuple[float, float]) -> tuple[float, float, float, float]:
    """Two corner fractions -> (x1, y1, x2, y2) with x1 <= x2 and y1 <= y2."""
    (ax, ay), (bx, by) = start, end
    return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)


# --------------------------------------------------------------------------
# Timeline
# --------------------------------------------------------------------------

def frame_from_timeline(x: float, left: float, width: float, frame_count: int) -> int:
    """Frame number under a pointer on a timeline track."""
    if frame_count <= 1 or width <= 0:
        return 0
    fraction = min(1.0, max(0.0, (x - left) / width))
    return round(fraction * (frame_count - 1))


def timeline_x(frame: int, left: float, width: float, frame_count: int) -> float:
    """Screen x of a frame on a timeline track."""
    if frame_count <= 1:
        return left
    return left + width * min(1.0, max(0.0, frame / (frame_count - 1)))


def format_timecode(frame: int, fps: float) -> str:
    """Frame number -> "mm:ss.ff" (minutes, seconds, frame within the second)."""
    if fps <= 0:
        return "00:00.00"
    whole_fps = max(1, round(fps))
    seconds = int(frame // fps)
    within = int(frame - seconds * fps) % whole_fps
    return f"{seconds // 60:02d}:{seconds % 60:02d}.{within:02d}"


def clamp_frame_range(start: int, end: int | None, frame_count: int) -> tuple[int, int | None]:
    """Keep a range inside the clip and in the right order.

    ``end=None`` means "to the end of the clip" and is kept as None.
    """
    last = max(0, frame_count - 1)
    start = min(max(0, int(start)), last)
    if end is not None:
        end = min(max(0, int(end)), last)
        if end < start:
            start, end = end, start
        if end >= last:
            end = None  # reaching the last frame == "to the end"
    return start, end
