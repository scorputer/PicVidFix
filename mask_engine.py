"""Shape masks (local adjustments) for the PicVidFix desktop app.

A mask limits a set of adjustments to part of the picture, with a soft
("feathered") edge that blends into the rest. This is the Python twin of
``web/mask-engine.js``: the shapes, handles, feather math and the mask
format in presets are the same in both editions.

Desktop extras for video
------------------------
Every mask also has a FRAME RANGE, so a change can be limited to part of a
clip (for example "brighten this face only from frame 120 to 300"):

``start_frame``  first frame the mask applies to (0-based, inclusive)
``end_frame``    last frame it applies to (inclusive), or ``None`` for
                 "until the end of the clip"
``fade_frames``  frames over which the effect fades in after the start and
                 fades out before the end, so it does not pop on or off

Photos ignore the range. Masks stay in a FIXED position on screen: they do
not follow a moving subject (there is no motion tracking yet).

How a mask changes pixels
-------------------------
1. ``mask_weight_map`` gives every pixel a weight from 0 (untouched) to
   1 (full effect).
2. ``process_frame`` from ``color_pipeline`` applies the mask's own
   adjustments to the whole frame (only the masked area is kept).
3. The two are blended: ``result = before + (after - before) * weight``.

Masks are applied one after another, after the whole-image corrections.

A mask is a plain ``dict`` (JSON-friendly, easy to copy for undo/redo).
"""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Iterable

import numpy as np

from color_pipeline import ColorSettings, process_frame

# The shapes a mask can have, and how they are named in the interface.
MASK_SHAPES = ("rectangle", "ellipse", "linear")
SHAPE_LABELS = {"rectangle": "Rectangle", "ellipse": "Ellipse", "linear": "Linear"}

# Keeps the interface tidy and export time reasonable.
MAX_MASKS = 8

# (id, label, minimum, maximum, group). "shape" controls describe the mask
# itself; "adjust" controls are the corrections applied inside it.
MASK_CONTROLS = (
    ("feather", "Feather", 0.0, 1.0, "shape"),
    ("amount", "Amount", 0.0, 1.0, "shape"),
    ("exposure", "Exposure (EV)", -3.0, 3.0, "adjust"),
    ("contrast", "Contrast", 0.0, 3.0, "adjust"),
    ("highlights", "Highlights", -5.0, 5.0, "adjust"),
    ("shadows", "Shadows", -5.0, 5.0, "adjust"),
    ("saturation", "Saturation", 0.0, 3.0, "adjust"),
    ("vibrance", "Vibrance", -1.0, 1.0, "adjust"),
    ("temperature", "Warmth", -1.0, 1.0, "adjust"),
    ("tint", "Tint", -1.0, 1.0, "adjust"),
    ("sharpness", "Sharpness", 0.0, 2.0, "adjust"),
)

MASK_CONTROL_DEFAULTS = {
    "feather": 0.35,
    "amount": 1.0,
    "exposure": 0.0,
    "contrast": 1.0,
    "highlights": 0.0,
    "shadows": 0.0,
    "saturation": 1.0,
    "vibrance": 0.0,
    "temperature": 0.0,
    "tint": 0.0,
    "sharpness": 0.0,
}

ADJUSTMENT_IDS = tuple(c[0] for c in MASK_CONTROLS if c[4] == "adjust")

# Rectangle/ellipse size limits, as fractions of the image (3 = can extend
# well past the edges, which is useful for soft vignette-like masks).
MIN_SIZE = 0.02
MAX_SIZE = 3.0

# How strongly Warmth and Tint change the color channels.
TEMPERATURE_STRENGTH = 0.3
TINT_STRENGTH = 0.25

# The largest frame number we accept (about 4.6 hours at 60 fps).
MAX_FRAME = 1_000_000


def _clamp(value: float, low: float, high: float) -> float:
    return min(high, max(low, value))


def _smoothstep(t: np.ndarray) -> np.ndarray:
    """0 -> 0 and 1 -> 1 with a gentle S-curve (no visible "edge" line)."""
    x = np.clip(t, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


# --------------------------------------------------------------------------
# Creating and validating masks
# --------------------------------------------------------------------------

def create_mask(shape: str, mask_id: str = "m1") -> dict:
    """A new mask with sensible defaults, centered in the picture."""
    if shape not in MASK_SHAPES:
        raise ValueError(f"Unknown mask shape: {shape}")
    return {
        "id": str(mask_id),
        "shape": shape,
        "enabled": True,
        "invert": False,
        # Rectangle and ellipse: center (x, y) and full width/height.
        "x": 0.5,
        "y": 0.5,
        "width": 0.45,
        "height": 0.45,
        # Linear: (x1, y1) is the full-effect end, (x2, y2) the fade end.
        "x1": 0.5,
        "y1": 0.9,
        "x2": 0.5,
        "y2": 0.45,
        # Video frame range (ignored for photos).
        "start_frame": 0,
        "end_frame": None,
        "fade_frames": 0,
        **MASK_CONTROL_DEFAULTS,
    }


def validated_mask(data: dict) -> dict:
    """Check a mask (from a preset or the editor) and return a clean copy.

    Missing values get defaults; out-of-range values raise ``ValueError``
    with a readable message, so a bad preset cannot break the editor.
    """
    if not isinstance(data, dict):
        raise ValueError("Invalid mask.")
    if data.get("shape") not in MASK_SHAPES:
        raise ValueError("Mask shape must be rectangle, ellipse or linear.")
    mask = create_mask(data["shape"], data.get("id", "m1"))
    mask["enabled"] = bool(data.get("enabled", True))
    mask["invert"] = bool(data.get("invert", False))

    def number(key: str, low: float, high: float) -> None:
        if data.get(key) is None:
            return
        try:
            value = float(data[key])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Mask {key} must be a number.") from exc
        if not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"Mask {key} must be between {low:g} and {high:g}.")
        mask[key] = value

    for key in ("x", "y", "x1", "y1", "x2", "y2"):
        number(key, 0.0, 1.0)
    number("width", MIN_SIZE, MAX_SIZE)
    number("height", MIN_SIZE, MAX_SIZE)
    for key, _label, low, high, _group in MASK_CONTROLS:
        number(key, low, high)

    def frame(key: str, allow_none: bool) -> None:
        value = data.get(key, mask[key])
        if value is None and allow_none:
            mask[key] = None
            return
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not float(value).is_integer() or not 0 <= value <= MAX_FRAME:
            raise ValueError(f"Mask {key} must be a whole frame number.")
        mask[key] = int(value)

    frame("start_frame", False)
    frame("end_frame", True)
    frame("fade_frames", False)
    if mask["end_frame"] is not None and mask["end_frame"] < mask["start_frame"]:
        raise ValueError("A mask's last frame cannot come before its first frame.")
    return mask


def validated_masks(masks: Iterable[dict] | None) -> list[dict]:
    """Validate a whole list; ids are made unique so masks can be told apart."""
    masks = list(masks or [])
    if len(masks) > MAX_MASKS:
        raise ValueError(f"At most {MAX_MASKS} masks are supported.")
    seen: set[str] = set()
    result = []
    for index, data in enumerate(masks):
        mask = validated_mask(data)
        if mask["id"] in seen:
            mask["id"] = f"m{index + 1}-{len(seen)}"
        seen.add(mask["id"])
        result.append(mask)
    return result


def is_mask_neutral(mask: dict) -> bool:
    """True when a mask would not change any pixel."""
    if not mask["enabled"] or mask["amount"] == 0:
        return True
    return all(mask[key] == MASK_CONTROL_DEFAULTS[key] for key in ADJUSTMENT_IDS)


# --------------------------------------------------------------------------
# Frame ranges (video)
# --------------------------------------------------------------------------

def frame_factor(mask: dict, frame_index: int | None) -> float:
    """How strongly a mask applies on one video frame: 0, 1, or in between.

    ``frame_index`` is ``None`` for photos, which always get the full effect.
    Inside the range the effect is 1, except for the first and last
    ``fade_frames`` frames, where it ramps up from (and down to) zero.

    Example: start 10, end 20, fade 2 gives frames 10, 11, 12 the factors
    1/3, 2/3, 1 and frames 18, 19, 20 the factors 1, 2/3, 1/3.
    """
    if frame_index is None:
        return 1.0
    start = mask.get("start_frame", 0)
    end = mask.get("end_frame")
    if frame_index < start or (end is not None and frame_index > end):
        return 0.0
    fade = mask.get("fade_frames", 0)
    if fade <= 0:
        return 1.0
    factor = min(1.0, (frame_index - start + 1) / (fade + 1))
    if end is not None:
        factor = min(factor, (end - frame_index + 1) / (fade + 1))
    return float(factor)


def describe_frame_range(start: int, end: int | None, last_frame: int | None = None) -> str:
    """A short human-readable range such as "Frames 10–250" or "Whole clip"."""
    if start <= 0 and (end is None or (last_frame is not None and end >= last_frame)):
        return "Whole clip"
    if end is None:
        return f"Frame {start} to the end"
    if end == start:
        return f"Frame {start} only"
    return f"Frames {start}–{end}"


# --------------------------------------------------------------------------
# Weights
# --------------------------------------------------------------------------

def _geometry_key(mask: dict) -> tuple:
    """Everything that affects a mask's weights (used for caching)."""
    return tuple(mask[key] for key in (
        "shape", "invert", "x", "y", "width", "height",
        "x1", "y1", "x2", "y2", "feather", "amount",
    ))


@lru_cache(maxsize=16)
def _cached_weights(key: tuple, width: int, height: int) -> np.ndarray:
    shape, invert, x, y, mask_w, mask_h, x1, y1, x2, y2, feather, amount = key
    # Pixel centers, so a pixel's weight describes its middle.
    px = np.arange(width, dtype=np.float32)[None, :] + 0.5
    py = np.arange(height, dtype=np.float32)[:, None] + 0.5

    if shape == "linear":
        # Work in fractions of the image, like the web edition, so the
        # handles behave identically on any aspect ratio.
        dx, dy = x1 - x2, y1 - y2
        length_squared = dx * dx + dy * dy
        if length_squared < 1e-10:
            weight = np.zeros((height, width), np.float32)
        else:
            t = ((px / width - x2) * dx + (py / height - y2) * dy) / length_squared
            weight = _smoothstep(t)
    else:
        cx, cy = x * width, y * height
        a = mask_w * width / 2.0   # half-width in pixels
        b = mask_h * height / 2.0  # half-height in pixels
        # The feather band is measured in pixels, so it has the same width on
        # every side, even for long thin shapes.
        band = feather * min(a, b)
        if shape == "rectangle":
            inside = np.minimum(a - np.abs(px - cx), b - np.abs(py - cy))
        else:
            # Ellipse: the exact distance to the outline has no simple
            # formula; value / gradient-length is exact for circles and very
            # close near the edge of any ellipse, where the feather lives.
            p, q = px - cx, py - cy
            r = np.sqrt(p * p / (a * a) + q * q / (b * b))  # 1 on the outline
            gradient = np.sqrt(p * p / a ** 4 + q * q / b ** 4)
            with np.errstate(divide="ignore", invalid="ignore"):
                inside = np.where(gradient > 1e-12, (1 - r) * r / gradient, min(a, b))
            inside = np.where(r >= 1, 0.0, inside)
        if band <= 0:
            weight = (inside > 0).astype(np.float32)
        else:
            weight = np.where(inside > 0, _smoothstep(inside / band), 0.0)

    weight = np.broadcast_to(weight, (height, width)).astype(np.float32)
    if invert:
        weight = 1.0 - weight
    weight = weight * np.float32(amount)
    weight.setflags(write=False)  # cached: callers must not change it
    return weight


def mask_weight_map(mask: dict, width: int, height: int) -> np.ndarray:
    """Weights 0..1 for every pixel, as a read-only float32 (height, width) array.

    Results are cached, so a video export computes each mask only once.
    Includes Invert and Amount, but NOT the frame range (see frame_factor).
    """
    if width <= 0 or height <= 0:
        raise ValueError("Image size must be positive.")
    return _cached_weights(_geometry_key(mask), int(width), int(height))


def mask_weight(mask: dict, fx: float, fy: float, width: int, height: int) -> float:
    """Weight at one point given as fractions of the image (for tests)."""
    weights = mask_weight_map(validated_mask(mask), width, height)
    col = min(width - 1, max(0, int(fx * width)))
    row = min(height - 1, max(0, int(fy * height)))
    return float(weights[row, col])


# --------------------------------------------------------------------------
# Applying masks
# --------------------------------------------------------------------------

def mask_color_settings(mask: dict) -> ColorSettings:
    """The mask's sliders as ``ColorSettings`` for ``process_frame``.

    Warmth and Tint become channel gains (OpenCV order: blue, green, red):
    warmer = more red and less blue; positive tint = less green (magenta).
    """
    warm = mask["temperature"] * TEMPERATURE_STRENGTH
    tint = mask["tint"] * TINT_STRENGTH
    gains = (1.0 - warm, 1.0 - tint, 1.0 + warm)
    return ColorSettings(
        exposure=mask["exposure"],
        contrast=mask["contrast"],
        highlights=mask["highlights"],
        shadows=mask["shadows"],
        saturation=mask["saturation"],
        vibrance=mask["vibrance"],
        sharpness=mask["sharpness"],
        offset=None if gains == (1.0, 1.0, 1.0) else gains,
    )


def _active_bounds(weights: np.ndarray, margin: int) -> tuple[int, int, int, int] | None:
    """The smallest box (top, bottom, left, right) holding every non-zero weight."""
    rows = np.flatnonzero(weights.max(axis=1) > 0)
    if rows.size == 0:
        return None
    cols = np.flatnonzero(weights.max(axis=0) > 0)
    height, width = weights.shape
    return (max(0, rows[0] - margin), min(height, rows[-1] + 1 + margin),
            max(0, cols[0] - margin), min(width, cols[-1] + 1 + margin))


def apply_masks(frame: np.ndarray, masks: Iterable[dict] | None,
                frame_index: int | None = None) -> np.ndarray:
    """Apply masks in order and return a NEW image (``frame`` is not changed).

    ``frame`` is a uint8 grayscale, BGR or BGRA image (alpha is kept).
    ``frame_index`` is the 0-based video frame, or ``None`` for a photo.
    """
    masks = [m for m in (masks or []) if not is_mask_neutral(m)]
    if not masks:
        return frame
    current = frame
    height, width = frame.shape[:2]
    for mask in masks:
        factor = frame_factor(mask, frame_index)
        if factor <= 0:
            continue
        weights = mask_weight_map(mask, width, height)
        # Only process the area the mask touches (plus a small margin so
        # sharpening near the edge sees real neighbors). Big speed-up for
        # small masks on 4K video.
        bounds = _active_bounds(weights, margin=8)
        if bounds is None:
            continue
        top, bottom, left, right = bounds
        region = current[top:bottom, left:right]
        corrected = process_frame(region, mask_color_settings(mask))
        w = weights[top:bottom, left:right] * np.float32(factor)
        before = region.astype(np.float32)
        if region.ndim == 3:
            w = w[:, :, None]
            if region.shape[2] == 4:
                # Blend color only; keep the original transparency.
                w = np.concatenate([np.repeat(w, 3, axis=2), np.zeros_like(w)], axis=2)
        if region.ndim == 2:
            # process_frame returns BGR for grayscale input: compare in gray.
            corrected = corrected.mean(axis=2)
        blended = before + (corrected.astype(np.float32) - before) * w
        if current is frame:
            current = frame.copy()
        current[top:bottom, left:right] = np.clip(np.rint(blended), 0, 255).astype(np.uint8)
    return current


# --------------------------------------------------------------------------
# On-screen handles
# --------------------------------------------------------------------------

def mask_handles(mask: dict) -> list[tuple[str, float, float]]:
    """Draggable points as (id, x, y) fractions of the image.

    rectangle/ellipse: "center" moves, "corner" resizes.
    linear: "full" and "fade" are the two ends of the fade.
    """
    if mask["shape"] == "linear":
        return [("full", mask["x1"], mask["y1"]), ("fade", mask["x2"], mask["y2"])]
    return [
        ("center", mask["x"], mask["y"]),
        ("corner", _clamp(mask["x"] + mask["width"] / 2, 0, 1),
         _clamp(mask["y"] + mask["height"] / 2, 0, 1)),
    ]


def move_mask_handle(mask: dict, handle_id: str, fx: float, fy: float) -> dict:
    """Return a copy of ``mask`` with one handle dragged to (fx, fy)."""
    x = _clamp(fx, 0.0, 1.0)
    y = _clamp(fy, 0.0, 1.0)
    moved = dict(mask)
    if handle_id == "center":
        moved["x"], moved["y"] = x, y
    elif handle_id == "corner":
        moved["width"] = _clamp(2 * abs(x - mask["x"]), MIN_SIZE, MAX_SIZE)
        moved["height"] = _clamp(2 * abs(y - mask["y"]), MIN_SIZE, MAX_SIZE)
    elif handle_id == "full":
        moved["x1"], moved["y1"] = x, y
    elif handle_id == "fade":
        moved["x2"], moved["y2"] = x, y
    else:
        raise ValueError(f"Unknown mask handle: {handle_id}")
    return moved
