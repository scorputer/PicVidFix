"""PicVidFix Desktop: photo and video correction with Tkinter, OpenCV and FFmpeg.

Run:  python video_color_gui.py      (Windows: py video_color_gui.py)

The window has the same layout as the web edition:

* a top bar with Open, Export and a ⋯ menu,
* one large before/after viewer with a draggable divider,
* a timeline for videos (play, step, exact frame number, mask frame ranges),
* a sidebar with tabs: Light, Color, Balance, Masks, Subject, Inspect,
* undo/redo for every edit.

Previews run the real full-resolution pipeline and only shrink the result
for display, so what you see is what you export. Exports never modify the
original file.

This file contains the processing helpers used by preview and export (top)
and the ``VideoColorApp`` window (bottom). Small pure helpers live in
``desktop_logic.py`` and the widgets/theme in ``desktop_widgets.py``.
"""

from __future__ import annotations

import copy
import json
import math
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from dataclasses import asdict, replace
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk
from typing import Callable

import cv2
import numpy as np
from PIL import Image, ImageTk

from region_inspector import RegionInspector
from light_ring import estimate_ring_ev
from object_dialog import ObjectSelectionDialog
from object_mask import ObjectCorrectionSettings
from reference_dialog import ReferenceMatchDialog
from reference_match import ReferenceReport
from color_pipeline import (
    AutoExposureSettings,
    ColorSettings,
    calculate_exposure_curve,
    measure_subject_level,
    subject_adjusted_settings,
    hex_to_bgr,
    measure_balance_offset,
    process_with_object,
)
from desktop_logic import (
    COMPARE_AFTER,
    COMPARE_BEFORE,
    COMPARE_SPLIT,
    DRAG_MASK,
    DRAG_SPLIT,
    DRAG_TOOL,
    HANDLE_GRAB_DISTANCE,
    ValueFormat,
    choose_drag_action,
    clamp_frame_range,
    fit_rect,
    format_timecode,
    rect_from_drag,
    split_from_pointer,
    to_fraction,
    to_image_pixel,
    to_screen,
)
from desktop_widgets import (
    ACCENT,
    BG,
    FONTS,
    MUTED,
    TEXT,
    ScrollFrame,
    Segmented,
    SliderRow,
    Timeline,
    apply_theme,
)
from edit_history import History
from mask_engine import (
    MASK_CONTROL_DEFAULTS,
    MASK_CONTROLS,
    MAX_MASKS,
    SHAPE_LABELS,
    apply_masks,
    create_mask,
    describe_frame_range,
    frame_factor,
    is_mask_neutral,
    mask_handles,
    mask_weight_map,
    move_mask_handle,
    validated_masks,
)

# Shown in the window title and the top bar. Keep README.md and
# CHANGELOG.md in step (tests/test_desktop_logic.py checks this).
DESKTOP_VERSION = "2.0"

VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".mpg", ".mpeg", ".wmv"}

# Name, minimum, maximum, neutral/default value, slider precision.
OBJECT_SPECS = (
    ("exposure_ev", "Object exposure (EV)", -3.0, 3.0, 0.0),
    ("saturation", "Object saturation", 0.0, 3.0, 1.0),
    ("strength", "Mask strength", 0.0, 1.0, 1.0),
    ("feather_px", "Edge feather (pixels)", 0.0, 100.0, 4.0),
)

RING_SPECS = (
    ("ring_ev", "Center correction (EV)", -3.0, 3.0, 0.0),
    ("ring_center_x", "Horizontal position", 0.0, 1.0, 0.5),
    ("ring_center_y", "Vertical position", 0.0, 1.0, 0.5),
    ("ring_radius", "Ring radius", 0.05, 2.0, 0.65),
    ("ring_feather", "Edge feathering", 0.0, 1.0, 0.75),
)

CONTROL_SPECS = (
    ("brightness", -255.0, 255.0, 0.0, 0.1),
    ("contrast", 0.0, 3.0, 1.0, 0.01),
    ("exposure", -3.0, 3.0, 0.0, 0.01),
    ("saturation", 0.0, 3.0, 1.0, 0.01),
    ("vibrance", -1.0, 1.0, 0.0, 0.01),
    ("highlights", -5.0, 5.0, 0.0, 0.01),
    ("shadows", -5.0, 5.0, 0.0, 0.01),
    ("gamma", 0.2, 3.0, 1.0, 0.01),
    ("sharpness", 0.0, 2.0, 0.0, 0.01),
    ("blue_gain", 0.0, 8.0, 1.0, 0.001),
    ("green_gain", 0.0, 8.0, 1.0, 0.001),
    ("red_gain", 0.0, 8.0, 1.0, 0.001),
    ("hue_low", 0.0, 179.0, 95.0, 1.0),
    ("hue_high", 0.0, 179.0, 135.0, 1.0),
)


def prepare_preview_frame(
    frame,
    settings: ColorSettings,
    max_width: int = 535,
    max_height: int = 355,
    extra_stops: float = 0.0,
    object_mask: np.ndarray | None = None,
    object_settings: ObjectCorrectionSettings | None = None,
    masks: list[dict] | None = None,
    frame_index: int | None = None,
):
    """Process original-resolution pixels before resizing for display.

    Resizing first changes nonlinear operations (HSV thresholding, highlights,
    sharpening, etc.), so it cannot represent the actual export reliably.
    Keeping processing order identical makes the preview an accurate look at
    the saved image/video apart from codec compression and display color space.
    """
    adjusted = subject_adjusted_settings(settings, extra_stops)
    corrected = process_with_object(
        frame, adjusted, object_mask, object_settings,
    )
    corrected = apply_masks(corrected, masks, frame_index)
    height, width = frame.shape[:2]
    scale = min(max_width / width, max_height / height, 1.0)
    if scale >= 1.0:
        return frame, corrected
    dimensions = (max(1, round(width * scale)), max(1, round(height * scale)))
    original_small = cv2.resize(frame, dimensions, interpolation=cv2.INTER_AREA)
    corrected_small = cv2.resize(
        corrected, dimensions, interpolation=cv2.INTER_AREA
    )
    return original_small, corrected_small


def object_settings_for_frame(
    settings: ObjectCorrectionSettings | None,
    frame_range: dict | None,
    frame_index: int | None,
) -> ObjectCorrectionSettings | None:
    """Object correction for one video frame, or None when it does not apply.

    ``frame_range`` has the same keys as a mask (start_frame, end_frame,
    fade_frames). Inside a fade the strength is reduced, so the correction
    eases in and out instead of popping. Photos (frame_index None) and a
    missing range always get the full settings.
    """
    if settings is None:
        return None
    if frame_range is None or frame_index is None:
        return settings
    factor = frame_factor(frame_range, frame_index)
    if factor <= 0:
        return None
    if factor >= 1:
        return settings
    return replace(settings, strength=settings.strength * factor)


def validate_number(name: str, text: str) -> float:
    """Parse exact typed values without rounding to slider resolution."""
    try:
        value = float(text.strip())
    except ValueError as exc:
        raise ValueError(f"{name.replace('_', ' ')} must be a number.") from exc
    if not math.isfinite(value):
        raise ValueError(f"{name.replace('_', ' ')} must be finite.")
    spec = next((item for item in CONTROL_SPECS if item[0] == name), None)
    if spec is None:
        raise KeyError(f"Unknown correction: {name}")
    _, low, high, _, _ = spec
    # A sampled dark calibration patch can produce gains above slider max 8.
    # Maintain the v1.2 behavior that expanded those gains as needed.
    if name in ("blue_gain", "green_gain", "red_gain"):
        high = 255.0
    if not low <= value <= high:
        raise ValueError(
            f"{name.replace('_', ' ')} must be between {low:g} and {high:g}."
        )
    if name in ("hue_low", "hue_high") and not value.is_integer():
        raise ValueError(f"{name.replace('_', ' ')} must be an integer.")
    return value


def _launch_cancellable_ffmpeg(
    command: list[str],
    stop_event: threading.Event,
    error_log,
    *,
    accept_video_frames: bool = False,
) -> tuple[subprocess.Popen, threading.Event, threading.Thread]:
    """Run FFmpeg, with a watcher that can interrupt blocked pipe writes.

    Setting a cancellation flag alone does not interrupt a Python thread
    blocked in stdin.write(). Killing the encoder releases that blocked writer.
    """
    if stop_event.is_set():
        raise InterruptedError("Export canceled")

    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE if accept_video_frames else subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=error_log,
        bufsize=0,
    )
    watcher_done = threading.Event()

    def watch_cancel() -> None:
        while not watcher_done.is_set():
            if stop_event.wait(0.1):
                if not watcher_done.is_set() and process.poll() is None:
                    process.kill()
                return

    watcher = threading.Thread(
        target=watch_cancel, name="FFmpeg cancellation monitor", daemon=True
    )
    watcher.start()
    return process, watcher_done, watcher


def _end_ffmpeg_process(
    process: subprocess.Popen,
    watcher_done: threading.Event,
    watcher: threading.Thread,
) -> None:
    """Close an encoder safely, including when export has been canceled."""
    watcher_done.set()
    if process.stdin is not None and not process.stdin.closed:
        try:
            process.stdin.close()
        except OSError:
            pass
    if process.poll() is None:
        process.kill()
    process.wait()
    watcher.join(timeout=0.5)


def _ffmpeg_error(error_log, prefix: str, exit_code: int) -> RuntimeError:
    """Include the useful tail of FFmpeg's diagnostic output in the error."""
    error_log.seek(0)
    detail = error_log.read().decode("utf-8", errors="replace").strip()
    return RuntimeError(
        f"{prefix} (exit {exit_code}): "
        f"{detail[-1600:] or 'No diagnostic information was returned.'}"
    )



def analyze_video_levels(
    source: Path,
    roi: tuple[float, float, float, float],
    cancel_event: threading.Event | None = None,
    report: Callable[[int, int], None] | None = None,
) -> list[float]:
    """First pass: read subject brightness from each frame in source order.

    Decoding is required even though only a small ROI is measured. Using this
    deterministic analysis for both preview and export avoids different
    exposure values when the user seeks backward in the timeline.
    """
    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        raise RuntimeError(f"Unable to open video for analysis: {source}")
    try:
        total = max(0, int(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
        levels = []
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Exposure analysis canceled")
            ok, frame = capture.read()
            if not ok:
                break
            levels.append(measure_subject_level(frame, roi))
            if report is not None and (len(levels) == 1 or len(levels) % 30 == 0):
                report(len(levels), total)
        if not levels:
            raise RuntimeError("Could not analyze any video frames.")
        if report is not None:
            report(len(levels), total)
        return levels
    finally:
        capture.release()


def save_corrected_image(
    source: Path,
    destination: Path,
    settings: ColorSettings,
    auto: AutoExposureSettings | None = None,
    object_mask: np.ndarray | None = None,
    object_settings: ObjectCorrectionSettings | None = None,
    masks: list[dict] | None = None,
) -> None:
    """Load an image, apply the shared pipeline, and save the corrected output."""
    source = Path(source)
    destination = Path(destination)
    if not source.is_file():
        raise FileNotFoundError(f"Source image does not exist: {source}")
    if not destination.parent.is_dir():
        raise FileNotFoundError(f"Output folder does not exist: {destination.parent}")
    image = cv2.imread(str(source), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise RuntimeError(f"Unable to read image: {source}")
    if auto is not None and auto.enabled:
        level = measure_subject_level(image, auto.roi)
        extra_stops = calculate_exposure_curve([level], 1.0, auto)[0]
        settings = subject_adjusted_settings(settings, extra_stops)
    corrected = process_with_object(
        image, settings, object_mask, object_settings,
    )
    corrected = apply_masks(corrected, masks, None)
    if not cv2.imwrite(str(destination), corrected):
        raise RuntimeError(f"Unable to write image: {destination}")


def export_video(
    source: Path,
    destination: Path,
    settings: ColorSettings,
    stop_event: threading.Event,
    report: Callable[[int, int], None],
    report_stage: Callable[[str], None] | None = None,
    auto: AutoExposureSettings | None = None,
    precomputed_levels: list[float] | None = None,
    object_mask: np.ndarray | None = None,
    object_settings: ObjectCorrectionSettings | None = None,
    object_range: dict | None = None,
    masks: list[dict] | None = None,
) -> None:
    """Export corrected video in two independent, cancellable stages.

    ``object_range`` limits the object correction to some frames (keys
    ``start_frame``, ``end_frame``, ``fade_frames``; None = every frame).
    Each mask in ``masks`` carries its own frame range.

    Stage 1 encodes corrected frames into a temporary video-only MP4.
    Stage 2 copies that video into a new MP4 with audio from the source.
    The source and output are NEVER opened as FFmpeg inputs concurrently
    with our raw frame writer, avoiding pipeline interleaving stalls.

    Work is staged in the destination folder, so canceled or failed jobs do
    not overwrite an existing output. The final rename is atomic on the same
    filesystem. The original video is read-only and never modified.
    """
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError(
            "FFmpeg not found. Install FFmpeg and add ffmpeg.exe to PATH."
        )
    source = Path(source)
    destination = Path(destination)
    if source.resolve() == destination.resolve():
        raise ValueError("Output must not overwrite the input video.")
    if not source.is_file():
        raise FileNotFoundError(f"Source video does not exist: {source}")
    if not destination.parent.is_dir():
        raise FileNotFoundError(f"Export folder does not exist: {destination.parent}")

    def stage(message: str) -> None:
        if report_stage is not None:
            report_stage(message)

    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        raise RuntimeError(f"Unable to open video: {source}")

    try:
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = capture.get(cv2.CAP_PROP_FPS)
        total = max(0, int(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
        if width <= 0 or height <= 0 or not 0 < fps < 1000:
            raise RuntimeError("Could not read valid source dimensions/FPS.")

        exposure_curve = None
        if auto is not None and auto.enabled:
            levels = precomputed_levels
            if levels is None:
                stage("Analyzing subject lighting")
                levels = analyze_video_levels(
                    source, auto.roi, stop_event, report
                )
            exposure_curve = calculate_exposure_curve(levels, fps, auto)

        with tempfile.TemporaryDirectory(
            prefix=".huesatval_export_", dir=str(destination.parent)
        ) as workspace:
            workdir = Path(workspace)
            silent_video = workdir / "corrected_video.mp4"
            finished_video = workdir / "video_with_audio.mp4"

            encode_command = [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "rawvideo", "-pix_fmt", "bgr24",
                "-s", f"{width}x{height}", "-r", f"{fps:.10f}",
                "-i", "pipe:0", "-an",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                "-threads", "4",
                # Explicit signaling lets players interpret encoded SDR colors
                # with the same BT.709 matrix used during RGB-to-YUV conversion.
                "-x264-params",
                "colorprim=bt709:transfer=bt709:colormatrix=bt709",
                "-vf", (
                    "pad=ceil(iw/2)*2:ceil(ih/2)*2,"
                    "scale=in_range=full:out_range=limited:"
                    "out_color_matrix=bt709,format=yuv420p"
                ),
                "-pix_fmt", "yuv420p",
                "-color_primaries", "bt709",
                "-color_trc", "bt709",
                "-colorspace", "bt709",
                "-color_range", "tv",
                str(silent_video),
            ]
            stage("Encoding corrected video")
            count = 0
            with tempfile.TemporaryFile(mode="w+b") as errors:
                process, done, watcher = _launch_cancellable_ffmpeg(
                    encode_command, stop_event, errors, accept_video_frames=True
                )
                try:
                    while not stop_event.is_set():
                        ok, frame = capture.read()
                        if not ok:
                            break
                        if exposure_curve is not None:
                            # Decode counts may occasionally differ from the
                            # reported frame count; handle a rare extra frame.
                            index = min(count, len(exposure_curve) - 1)
                            frame_settings = subject_adjusted_settings(
                                settings, exposure_curve[index]
                            )
                        else:
                            frame_settings = settings
                        # A supplied mask occupies fixed image coordinates.
                        # The caller must explicitly opt into this for video;
                        # it does not follow moving subjects.
                        frame_object = object_settings_for_frame(
                            object_settings, object_range, count
                        ) if object_mask is not None else None
                        corrected = process_with_object(
                            frame, frame_settings,
                            object_mask if frame_object is not None else None,
                            frame_object,
                        )
                        # Masks know which frames they belong to.
                        corrected = apply_masks(corrected, masks, count)
                        if process.poll() is not None:
                            if stop_event.is_set():
                                raise InterruptedError("Export canceled")
                            raise _ffmpeg_error(
                                errors, "Video encoder stopped unexpectedly",
                                process.returncode,
                            )
                        if process.stdin is None:
                            raise RuntimeError("Encoder input pipe is unavailable.")
                        process.stdin.write(corrected.tobytes())
                        count += 1
                        if count == 1 or count % 5 == 0:
                            report(count, total)

                    if stop_event.is_set():
                        raise InterruptedError("Export canceled")
                    if count == 0:
                        raise RuntimeError("Source contains no decodable frames.")
                    if process.stdin is not None:
                        process.stdin.close()
                    return_code = process.wait()
                    if stop_event.is_set():
                        raise InterruptedError("Export canceled")
                    if return_code != 0:
                        raise _ffmpeg_error(
                            errors, "Video encoding failed", return_code
                        )
                    report(count, total)
                except OSError as exc:
                    if stop_event.is_set():
                        raise InterruptedError("Export canceled") from exc
                    raise RuntimeError(
                        f"Unable to send frames to video encoder: {exc}"
                    ) from exc
                finally:
                    _end_ffmpeg_process(process, done, watcher)

            capture.release()
            if stop_event.is_set():
                raise InterruptedError("Export canceled")

            stage("Muxing original audio and finalizing MP4")
            mux_command = [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(silent_video), "-i", str(source),
                "-map", "0:v:0", "-map", "1:a?",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                str(finished_video),
            ]
            with tempfile.TemporaryFile(mode="w+b") as errors:
                process, done, watcher = _launch_cancellable_ffmpeg(
                    mux_command, stop_event, errors
                )
                try:
                    return_code = process.wait()
                    if stop_event.is_set():
                        raise InterruptedError("Export canceled")
                    if return_code != 0:
                        raise _ffmpeg_error(
                            errors, "Audio muxing failed", return_code
                        )
                finally:
                    _end_ffmpeg_process(process, done, watcher)

            if stop_event.is_set():
                raise InterruptedError("Export canceled")
            os.replace(finished_video, destination)
            stage("Export complete")
    finally:
        capture.release()



# --------------------------------------------------------------------------
# Window layout tables: which sliders go in which tab, and how values show.
# --------------------------------------------------------------------------

F_EV = ValueFormat(2, True, "EV")
F_TIMES = ValueFormat(2, False, "×")
F_SIGNED = ValueFormat(2, True)
F_SIGNED_INT = ValueFormat(0, True)
F_PLAIN = ValueFormat(2)
F_GAIN = ValueFormat(3, False, "×")
F_INT = ValueFormat(0)
F_PERCENT = ValueFormat(0, False, "%", 100)
F_PIXELS = ValueFormat(0, False, "px")

# (setting name, label, format) for each tab; limits come from CONTROL_SPECS.
LIGHT_ROWS = (
    ("exposure", "Exposure (EV)", F_EV),
    ("brightness", "Brightness", F_SIGNED_INT),
    ("contrast", "Contrast", F_TIMES),
    ("highlights", "Highlights", F_SIGNED),
    ("shadows", "Shadows", F_SIGNED),
    ("gamma", "Gamma", F_PLAIN),
)
COLOR_ROWS = (
    ("saturation", "Saturation", F_TIMES),
    ("vibrance", "Vibrance", F_SIGNED),
    ("sharpness", "Sharpness", F_PLAIN),
)
BLUE_ROWS = (
    ("hue_low", "Blue low (hue)", F_INT),
    ("hue_high", "Blue high (hue)", F_INT),
)
BALANCE_ROWS = (
    ("red_gain", "Red", F_GAIN),
    ("green_gain", "Green", F_GAIN),
    ("blue_gain", "Blue", F_GAIN),
)
MASK_ROWS = (
    ("exposure", "Exposure (EV)", F_EV),
    ("feather", "Feather", F_PERCENT),
    ("contrast", "Contrast", F_TIMES),
    ("highlights", "Highlights", F_SIGNED),
    ("shadows", "Shadows", F_SIGNED),
    ("saturation", "Saturation", F_TIMES),
    ("vibrance", "Vibrance", F_SIGNED),
    ("temperature", "Warmth", F_SIGNED),
    ("tint", "Tint", F_SIGNED),
    ("sharpness", "Sharpness", F_PLAIN),
    ("amount", "Amount", F_PERCENT),
)
OBJECT_FORMATS = {"exposure_ev": F_EV, "saturation": F_TIMES,
                  "strength": F_PERCENT, "feather_px": F_PIXELS}
RING_FORMATS = {"ring_ev": F_EV, "ring_center_x": F_PERCENT, "ring_center_y": F_PERCENT,
                "ring_radius": F_PLAIN, "ring_feather": F_PERCENT}

TABS = (
    ("light", "☀", "Light"),
    ("color", "◐", "Color"),
    ("balance", "⚖", "Balance"),
    ("masks", "◎", "Masks"),
    ("subject", "☺", "Subject"),
    ("inspect", "⌖", "Inspect"),
)

SPEC_BY_NAME = {spec[0]: spec for spec in CONTROL_SPECS}
MASK_SPEC = {c[0]: c for c in MASK_CONTROLS}

AUTO_FIELDS = (
    ("target", "Target level (1–255)", 1, 255, 1),
    ("strength", "Strength (0–1)", 0, 1, 0.05),
    ("max_stops", "Maximum correction (stops)", 0, 3, 0.05),
    ("smoothing_seconds", "Smoothing (seconds)", 0, 5, 0.05),
)
AUTO_DEFAULTS = {"target": "135", "strength": "1", "max_stops": "1.5",
                 "smoothing_seconds": "0.65"}

TOOL_HINTS = {
    "patch": "Drag over something that should be white or gray.  Esc cancels.",
    "subject": "Drag over the subject to meter (background is ignored).  Esc cancels.",
}


class _Ref:
    """Compares by identity, so snapshots can hold a big numpy mask cheaply."""

    def __init__(self, value) -> None:
        self.value = value

    def __eq__(self, other) -> bool:
        return isinstance(other, _Ref) and other.value is self.value


class FrameRangeEditor(ttk.Frame):
    """Start / end / fade fields for limiting a change to part of a video.

    ``on_change(start, end, fade)`` runs when the user finishes an edit;
    ``end`` is None for "until the end of the clip".
    """

    def __init__(self, parent: tk.Widget, app: "VideoColorApp",
                 on_change: Callable[[int, int | None, int], None]) -> None:
        super().__init__(parent)
        self.app, self.on_change = app, on_change
        self.start_var = tk.StringVar(value="0")
        self.end_var = tk.StringVar(value="end")
        self.fade_var = tk.StringVar(value="0")
        self.columnconfigure(1, weight=1)
        rows = (("First frame", self.start_var, "start"), ("Last frame", self.end_var, "end"))
        for row, (label, var, which) in enumerate(rows):
            ttk.Label(self, text=label).grid(row=row, column=0, sticky="w", pady=2)
            entry = ttk.Entry(self, textvariable=var, width=8, font=FONTS["mono"])
            entry.grid(row=row, column=1, sticky="we", padx=6, pady=2)
            entry.bind("<Return>", lambda _e: self._commit())
            entry.bind("<FocusOut>", lambda _e: self._commit())
            ttk.Button(self, text="Use current", style="Small.TButton",
                       command=lambda w=which: self._use_current(w)).grid(
                row=row, column=2, sticky="e", pady=2)
        ttk.Label(self, text="Fade (frames)").grid(row=2, column=0, sticky="w", pady=2)
        fade = ttk.Spinbox(self, from_=0, to=600, increment=1, width=7,
                           textvariable=self.fade_var, command=self._commit)
        fade.grid(row=2, column=1, sticky="w", padx=6, pady=2)
        fade.bind("<Return>", lambda _e: self._commit())
        fade.bind("<FocusOut>", lambda _e: self._commit())
        ttk.Button(self, text="Whole clip", style="Small.TButton",
                   command=self._whole_clip).grid(row=2, column=2, sticky="e", pady=2)
        self.summary = ttk.Label(self, style="Muted.TLabel")
        self.summary.grid(row=3, column=0, columnspan=3, sticky="w", pady=(2, 0))
        self._shown = (0, None, 0)

    def show(self, start: int, end: int | None, fade: int) -> None:
        self._shown = (start, end, fade)
        self.start_var.set(str(start))
        self.end_var.set("end" if end is None else str(end))
        self.fade_var.set(str(fade))
        last = max(0, self.app.frame_count - 1)
        self.summary.configure(text=describe_frame_range(start, end, last)
                               + "  ·  keys I / O set first / last")

    def _parse(self) -> tuple[int, int | None, int] | None:
        try:
            start = int(float(self.start_var.get().strip() or 0))
            end_text = self.end_var.get().strip().lower()
            end = None if end_text in ("", "end") else int(float(end_text))
            fade = max(0, int(float(self.fade_var.get().strip() or 0)))
        except ValueError:
            self.app.set_status("Frame numbers must be whole numbers (or 'end').")
            return None
        start, end = clamp_frame_range(start, end, self.app.frame_count)
        return start, end, min(fade, 600)

    def _commit(self) -> None:
        parsed = self._parse()
        if parsed is None:
            self.show(*self._shown)
            return
        if parsed != self._shown:
            self.on_change(*parsed)
        else:
            self.show(*parsed)

    def _use_current(self, which: str) -> None:
        start, end, fade = self._parse() or self._shown
        frame = self.app.current_frame
        if which == "start":
            start = frame
            if end is not None and end < start:
                end = start
        else:
            end = frame
            if end < start:
                start = end
        self.on_change(*clamp_frame_range(start, end, self.app.frame_count), fade)

    def _whole_clip(self) -> None:
        _start, _end, fade = self._parse() or self._shown
        self.on_change(0, None, fade)


class VideoColorApp:
    """The PicVidFix Desktop window: preview, adjust and export photos and videos."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"PicVidFix Desktop v{DESKTOP_VERSION}")
        self.root.geometry("1440x900")
        self.root.minsize(1060, 660)
        apply_theme(root)

        # --- The open file -------------------------------------------------
        self.source_path: Path | None = None
        self.media_kind: str | None = None  # "video" | "image" | None
        self.capture: cv2.VideoCapture | None = None
        self.source_frame = None
        self.current_frame = 0
        self.frame_count = 0
        self.fps = 30.0
        self.playing = False
        self.play_job: str | None = None
        self.preview_job: str | None = None
        self.seek_job: str | None = None

        # --- Background work -----------------------------------------------
        self.export_thread: threading.Thread | None = None
        self.cancel_event = threading.Event()
        self.events: queue.Queue = queue.Queue()
        self.exporting = False
        self.export_started_at = 0.0
        self.export_last_update_at = 0.0
        self.export_stage = ""
        self.export_progress = ""
        self.preview_generation = 0
        self.preview_busy = False
        self.preview_pending = None
        self.closing = False

        # --- Every adjustment (what undo/redo saves) ------------------------
        self.settings = {name: default for name, _, _, default, _ in CONTROL_SPECS}
        self.remap_enabled = tk.BooleanVar(value=False)
        self.remap_hex = "FF8800"
        self.calibration_hex = "FFFFFF"
        self.ring_enabled = tk.BooleanVar(value=False)
        self.ring_show_guide = tk.BooleanVar(value=True)
        self.ring = {name: default for name, _, _, _, default in RING_SPECS}
        self.object_mask: np.ndarray | None = None
        self.object_mask_frame: int | None = None
        self.object_enabled = tk.BooleanVar(value=False)
        self.object_show_outline = tk.BooleanVar(value=True)
        self.object_values = {name: default for name, _, _, _, default in OBJECT_SPECS}
        self.object_range = {"start_frame": 0, "end_frame": None, "fade_frames": 0}
        self.auto_enabled = tk.BooleanVar(value=False)
        self.auto_roi = AutoExposureSettings().roi
        self.auto_numbers = {k: tk.StringVar(value=v) for k, v in AUTO_DEFAULTS.items()}
        self.masks: list[dict] = []
        self.selected_mask_id: str | None = None
        self.mask_counter = 0

        # --- View state (not part of undo) ----------------------------------
        self.compare_mode = COMPARE_SPLIT
        self.split = 50.0
        self.show_mask_overlay = tk.BooleanVar(value=False)
        self.active_tab = "light"
        self.tool: str | None = None
        self.drag: dict | None = None
        self.region_box: tuple[int, int, int, int] | None = None
        self.preview_images: tuple | None = None  # last (original, corrected)
        self.view_rect = None
        self.photo = None
        self._outline_cache: tuple | None = None
        self.object_dialog: ObjectSelectionDialog | None = None
        self.reference_dialog: ReferenceMatchDialog | None = None

        # --- Subject-priority exposure analysis -----------------------------
        self.auto_levels: list[float] | None = None
        self.auto_levels_key = None
        self.auto_curve: list[float] | None = None
        self.auto_curve_key = None
        self.auto_analysis_thread: threading.Thread | None = None
        self.auto_analysis_cancel = threading.Event()
        self.auto_analysis_token = 0
        self.auto_analyzing = False
        self.auto_pending_key = None

        self.status = tk.StringVar(value="Open a photo or video to begin.")
        self.pixel_position = tk.StringVar(value="X: —  Y: —")
        self.frame_text = tk.StringVar(value="0")
        self.time_text = tk.StringVar(value="")
        self.auto_info = tk.StringVar(value="Off. Background does not affect metering.")
        self.object_info = tk.StringVar(value="No object selected.")
        self.ring_info = tk.StringVar(value="Off. Add fill light or soften a central hotspot.")
        self.region_text = tk.StringVar(value="None")

        self._build_ui()
        self.history = History(self._snapshot())
        self._sync_all()
        self._sync_media_buttons()
        self.root.after(100, self._poll_events)
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    # ======================================================================
    # Building the window
    # ======================================================================

    def _build_ui(self) -> None:
        self._build_top_bar()
        body = ttk.Frame(self.root, style="Bg.TFrame")
        body.pack(fill="both", expand=True)
        sidebar = ttk.Frame(body, width=384)
        sidebar.pack(side="right", fill="y")
        sidebar.pack_propagate(False)
        ttk.Separator(body, orient="vertical").pack(side="right", fill="y")
        main = ttk.Frame(body, style="Bg.TFrame")
        main.pack(side="left", fill="both", expand=True)
        self._build_status_bar(main)
        self._build_timeline(main)
        self._build_viewer_bar(main)
        self._build_viewer(main)
        self._build_sidebar(sidebar)
        self._bind_keys()

    def _build_top_bar(self) -> None:
        bar = ttk.Frame(self.root, padding=(14, 8))
        bar.pack(fill="x")
        ttk.Label(bar, text="◆", foreground=ACCENT, font=FONTS["brand"]).pack(side="left")
        ttk.Label(bar, text=" PicVidFix", style="Brand.TLabel").pack(side="left")
        ttk.Label(bar, text=f"Desktop {DESKTOP_VERSION}", style="Version.TLabel").pack(
            side="left", padx=(8, 0))
        ttk.Label(bar, text="●", foreground=ACCENT, font=FONTS["small"]).pack(side="left", padx=(10, 2))
        ttk.Label(bar, text="On-device", style="Muted.TLabel").pack(side="left")

        self.menu = tk.Menu(self.root, tearoff=False)
        self.menu.add_command(label="Open photo or video…", accelerator="Ctrl+O", command=self._open_media)
        self.menu.add_separator()
        self.menu.add_command(label="Save preset…", command=self._save_preset)
        self.menu.add_command(label="Load preset…", command=self._load_preset)
        self.menu.add_separator()
        self.menu.add_command(label="Compare photos / video frames…", command=self._open_reference_dialog)
        self.menu.add_command(label="Zoom / inspect / box…", command=self._inspect_region)
        self.menu.add_separator()
        self.menu.add_command(label="Reset all adjustments", command=self._reset)
        self.menu.add_command(label="Keyboard shortcuts", command=self._show_shortcuts)
        self.menu_anchor = ttk.Button(bar, text="⋯", style="Icon.TButton", width=3,
                                      command=self._open_menu)
        self.menu_anchor.pack(side="right")
        self.export_button = ttk.Button(bar, text="⤓  Export", style="Accent.TButton",
                                        command=self._export_clicked)
        self.export_button.pack(side="right", padx=(0, 8))
        ttk.Button(bar, text="Open", command=self._open_media).pack(side="right", padx=(0, 8))
        ttk.Separator(self.root).pack(fill="x")

    def _open_menu(self) -> None:
        anchor = self.menu_anchor
        self.menu.tk_popup(anchor.winfo_rootx() - 180, anchor.winfo_rooty() + anchor.winfo_height())

    def _build_viewer(self, parent: ttk.Frame) -> None:
        self.canvas = tk.Canvas(parent, background=BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _e: self._viewer_resized())
        self.canvas.bind("<ButtonPress-1>", self._pointer_down)
        self.canvas.bind("<B1-Motion>", self._pointer_move)
        self.canvas.bind("<ButtonRelease-1>", self._pointer_up)
        self.canvas.bind("<Motion>", self._pointer_hover)
        self.canvas.bind("<Leave>", lambda _e: self.pixel_position.set("X: —  Y: —"))
        self.canvas.bind("<Double-Button-1>", lambda _e: self._inspect_region())
        self.empty_button = ttk.Button(self.canvas, text="Open a photo or video",
                                       style="Accent.TButton", command=self._open_media)

    def _build_viewer_bar(self, parent: ttk.Frame) -> None:
        bar = ttk.Frame(parent, style="Bg.TFrame", padding=(12, 6))
        bar.pack(side="bottom", fill="x")
        self.compare = Segmented(bar, [(COMPARE_BEFORE, "Before"), (COMPARE_SPLIT, "Split"),
                                       (COMPARE_AFTER, "After")], self._set_compare, COMPARE_SPLIT)
        self.compare.pack(side="left")
        history = ttk.Frame(bar, style="Raised.TFrame", padding=2)
        history.pack(side="left", padx=16)
        self.undo_button = ttk.Button(history, text="↶", style="Icon.TButton", width=3,
                                      command=self.undo, takefocus=False)
        self.undo_button.pack(side="left")
        self.redo_button = ttk.Button(history, text="↷", style="Icon.TButton", width=3,
                                      command=self.redo, takefocus=False)
        self.redo_button.pack(side="left")
        ttk.Label(bar, textvariable=self.pixel_position, style="Bg.TLabel",
                  font=FONTS["mono_small"]).pack(side="right")

    def _build_timeline(self, parent: ttk.Frame) -> None:
        self.timeline_bar = ttk.Frame(parent, padding=(10, 6))
        # Packed (shown) only when a video is open; see _sync_media_buttons.
        self.play_button = ttk.Button(self.timeline_bar, text="▶", style="Icon.TButton",
                                      width=3, command=self._toggle_play, takefocus=False)
        self.play_button.pack(side="left")
        ttk.Button(self.timeline_bar, text="‹", style="Icon.TButton", width=2, takefocus=False,
                   command=lambda: self._step(-1)).pack(side="left", padx=(4, 0))
        ttk.Button(self.timeline_bar, text="›", style="Icon.TButton", width=2, takefocus=False,
                   command=lambda: self._step(1)).pack(side="left", padx=(2, 8))
        ttk.Label(self.timeline_bar, textvariable=self.time_text, style="Muted.TLabel",
                  font=FONTS["mono_small"]).pack(side="right")
        self.frame_total = ttk.Label(self.timeline_bar, text="/ 0", style="Muted.TLabel",
                                     font=FONTS["mono_small"])
        self.frame_total.pack(side="right", padx=(4, 12))
        entry = ttk.Entry(self.timeline_bar, textvariable=self.frame_text, width=7,
                          font=FONTS["mono"], justify="right")
        entry.pack(side="right")
        entry.bind("<Return>", lambda _e: self._frame_typed())
        entry.bind("<FocusOut>", lambda _e: self._frame_typed())
        ttk.Label(self.timeline_bar, text="Frame", style="Muted.TLabel").pack(side="right", padx=(8, 4))
        self.timeline = Timeline(self.timeline_bar, on_seek=self._timeline_seek)
        self.timeline.pack(side="left", fill="x", expand=True)

    def _build_status_bar(self, parent: ttk.Frame) -> None:
        bar = ttk.Frame(parent, padding=(12, 4))
        bar.pack(side="bottom", fill="x")
        self.progress_bar = ttk.Progressbar(bar, mode="determinate", length=180)
        self.progress_bar.pack(side="right")
        ttk.Label(bar, textvariable=self.status, style="Muted.TLabel").pack(side="left", fill="x")

    # --- Sidebar ------------------------------------------------------------

    def _build_sidebar(self, parent: ttk.Frame) -> None:
        tabs = ttk.Frame(parent, padding=(4, 4, 4, 0))
        tabs.pack(fill="x")
        self.tab_buttons: dict[str, ttk.Button] = {}
        for column, (key, icon, label) in enumerate(TABS):
            button = ttk.Button(tabs, text=f"{icon}\n{label}", style="Tab.TButton",
                                takefocus=False, command=lambda k=key: self._show_tab(k))
            button.grid(row=0, column=column, sticky="we")
            tabs.columnconfigure(column, weight=1)
            self.tab_buttons[key] = button
        ttk.Separator(parent).pack(fill="x")
        self.scroller = ScrollFrame(parent)
        self.scroller.pack(fill="both", expand=True)
        host = self.scroller.inner
        self.sliders: dict[str, SliderRow] = {}
        self.panels = {
            "light": self._build_light(host),
            "color": self._build_color(host),
            "balance": self._build_balance(host),
            "masks": self._build_masks(host),
            "subject": self._build_subject(host),
            "inspect": self._build_inspect(host),
        }
        self._show_tab("light")

    def _section(self, parent: ttk.Frame, title: str, first: bool = False) -> None:
        if not first:
            ttk.Separator(parent).pack(fill="x", pady=(14, 10))
        ttk.Label(parent, text=title.upper(), style="Heading.TLabel").pack(anchor="w", pady=(0, 6))

    def _hint(self, parent: ttk.Frame, text: str = "", variable=None) -> ttk.Label:
        label = ttk.Label(parent, text=text, textvariable=variable, style="Muted.TLabel",
                          wraplength=320, justify="left")
        label.pack(fill="x", pady=(4, 2))
        return label

    def _setting_slider(self, parent: ttk.Frame, name: str, label: str, fmt: ValueFormat) -> None:
        _, low, high, default, _ = SPEC_BY_NAME[name]

        def changed(value: float, key=name) -> None:
            if key in ("hue_low", "hue_high"):
                value = round(value)
            self.settings[key] = value
            self._schedule_preview()

        row = SliderRow(parent, label, low, high, default, fmt, changed,
                        lambda _v: self.commit_history())
        row.pack(fill="x", pady=(0, 8))
        self.sliders[name] = row

    def _switch(self, parent: ttk.Frame, text: str, variable: tk.BooleanVar,
                command: Callable[[], None], side: str | None = None) -> ttk.Checkbutton:
        widget = ttk.Checkbutton(parent, text=text, variable=variable, command=command)
        if side:
            widget.pack(side=side, padx=(0, 14))
        else:
            widget.pack(anchor="w")
        return widget

    def _color_row(self, parent: ttk.Frame, label: str, getter: Callable[[], str],
                   setter: Callable[[str], None]) -> tk.Frame:
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text=label).pack(side="left")
        swatch = tk.Frame(row, width=34, height=22, background="#" + getter(),
                          highlightthickness=1, highlightbackground="#3a4658", cursor="hand2")
        swatch.pack(side="right")

        def choose(_event=None) -> None:
            _rgb, chosen = colorchooser.askcolor(color="#" + getter(), parent=self.root,
                                                 title=label)
            if chosen:
                setter(chosen.lstrip("#").upper())

        swatch.bind("<Button-1>", choose)
        ttk.Button(row, text="Choose…", style="Small.TButton", command=choose).pack(
            side="right", padx=8)
        return swatch

    def _build_light(self, host: ttk.Frame) -> ttk.Frame:
        panel = ttk.Frame(host)
        self._section(panel, "Light & tone", first=True)
        for name, label, fmt in LIGHT_ROWS:
            self._setting_slider(panel, name, label, fmt)
        return panel

    def _build_color(self, host: ttk.Frame) -> ttk.Frame:
        panel = ttk.Frame(host)
        self._section(panel, "Color & detail", first=True)
        for name, label, fmt in COLOR_ROWS:
            self._setting_slider(panel, name, label, fmt)
        self._section(panel, "Recolor blues")
        self._switch(panel, "Replace blue hues", self.remap_enabled, self._option_changed)
        self.remap_swatch = self._color_row(panel, "New color", lambda: self.remap_hex,
                                            self._set_remap_color)
        for name, label, fmt in BLUE_ROWS:
            self._setting_slider(panel, name, label, fmt)
        self._hint(panel, "Blues between the low and high hue (OpenCV 0–179 scale) "
                          "take the new color, keeping their brightness.")
        return panel

    def _build_balance(self, host: ttk.Frame) -> ttk.Frame:
        panel = ttk.Frame(host)
        self._section(panel, "White balance", first=True)
        for name, label, fmt in BALANCE_ROWS:
            self._setting_slider(panel, name, label, fmt)
        self.sample_button = ttk.Button(panel, text="Pick neutral area",
                                        command=lambda: self._set_tool("patch"))
        self.sample_button.pack(fill="x", pady=(4, 4))
        self.calibration_swatch = self._color_row(
            panel, "Target color", lambda: self.calibration_hex, self._set_calibration_color)
        self._hint(panel, "Pick neutral area, then drag over something that should be "
                          "white or gray: the gains are calculated for you.")
        return panel

    def _build_masks(self, host: ttk.Frame) -> ttk.Frame:
        panel = ttk.Frame(host)
        self._section(panel, "Masks", first=True)
        self.mask_list = ttk.Frame(panel)
        self.mask_list.pack(fill="x")
        adds = ttk.Frame(panel)
        adds.pack(fill="x", pady=(6, 0))
        for column, (shape, label) in enumerate((("rectangle", "+ Rectangle"),
                                                 ("ellipse", "+ Ellipse"),
                                                 ("linear", "+ Linear"),
                                                 ("frame", "+ Whole frame"))):
            ttk.Button(adds, text=label, style="Chip.TButton",
                       command=lambda s=shape: self._add_mask(s)).grid(
                row=column // 2, column=column % 2, sticky="we", padx=2, pady=2)
            adds.columnconfigure(column % 2, weight=1)
        self.mask_empty = self._hint(panel, "Add a mask to adjust only part of the picture. "
                                            "Its soft edge (Feather) blends into the rest. "
                                            "On videos, each mask can be limited to a range "
                                            "of frames.")
        self.mask_options = ttk.Frame(panel)
        switches = ttk.Frame(self.mask_options)
        switches.pack(fill="x", pady=(8, 2))
        self.mask_enabled_var = tk.BooleanVar(value=True)
        self.mask_invert_var = tk.BooleanVar(value=False)
        self._switch(switches, "On", self.mask_enabled_var, self._mask_option_changed, "left")
        self._switch(switches, "Invert", self.mask_invert_var, self._mask_option_changed, "left")
        self._switch(switches, "Show", self.show_mask_overlay, self._redraw_view, "left")
        actions = ttk.Frame(self.mask_options)
        actions.pack(fill="x", pady=(4, 0))
        ttk.Button(actions, text="Duplicate", style="Small.TButton",
                   command=self._duplicate_mask).pack(side="left")
        ttk.Button(actions, text="Delete", style="Danger.TButton",
                   command=self._delete_mask).pack(side="left", padx=6)
        self.mask_frames_box = ttk.Frame(self.mask_options)
        self._section(self.mask_frames_box, "Frames")
        self.mask_range = FrameRangeEditor(self.mask_frames_box, self, self._set_mask_range)
        self.mask_range.pack(fill="x")
        self.mask_sliders_box = ttk.Frame(self.mask_options)
        self.mask_sliders_box.pack(fill="x")
        self._section(self.mask_sliders_box, "Adjustments in this mask")
        self.mask_sliders: dict[str, SliderRow] = {}
        for key, label, fmt in MASK_ROWS:
            _, _, low, high, _ = MASK_SPEC[key]

            def changed(value: float, k=key) -> None:
                mask = self._selected_mask()
                if mask is not None:
                    mask[k] = value
                    self._render_mask_list()
                    self._redraw_view()
                    self._schedule_preview()

            row = SliderRow(self.mask_sliders_box, label, low, high,
                            MASK_CONTROL_DEFAULTS[key], fmt, changed,
                            lambda _v: self.commit_history())
            row.pack(fill="x", pady=(0, 8))
            self.mask_sliders[key] = row
        self._hint(self.mask_options, "Drag the round handle to move, the square handle to "
                                      "resize. Masks stay in place: they do not follow "
                                      "moving subjects.")
        return panel

    def _build_subject(self, host: ttk.Frame) -> ttk.Frame:
        panel = ttk.Frame(host)
        self._section(panel, "Subject exposure (dynamic)", first=True)
        self._switch(panel, "Keep the subject evenly exposed", self.auto_enabled,
                     self._auto_toggled)
        actions = ttk.Frame(panel)
        actions.pack(fill="x", pady=4)
        ttk.Button(actions, text="Select subject area", style="Small.TButton",
                   command=lambda: self._set_tool("subject")).pack(side="left")
        self.analyze_button = ttk.Button(actions, text="Analyze clip", style="Small.TButton",
                                         command=self._begin_auto_analysis)
        self.analyze_button.pack(side="left", padx=6)
        for field, label, low, high, step in AUTO_FIELDS:
            row = ttk.Frame(panel)
            row.pack(fill="x", pady=1)
            ttk.Label(row, text=label).pack(side="left")
            box = ttk.Spinbox(row, from_=low, to=high, increment=step, width=8,
                              textvariable=self.auto_numbers[field],
                              command=self._auto_numbers_changed)
            box.pack(side="right")
            box.bind("<Return>", lambda _e: self._auto_numbers_changed())
            box.bind("<FocusOut>", lambda _e: self._auto_numbers_changed())
        self._hint(panel, variable=self.auto_info)

        self._section(panel, "Selected object")
        ttk.Button(panel, text="Select / refine object…", command=self._select_object).pack(
            fill="x", pady=(0, 4))
        switches = ttk.Frame(panel)
        switches.pack(fill="x")
        self._switch(switches, "On", self.object_enabled, self._object_option_changed, "left")
        self._switch(switches, "Show outline", self.object_show_outline, self._redraw_view, "left")
        self.object_sliders: dict[str, SliderRow] = {}
        for name, label, low, high, default in OBJECT_SPECS:
            def changed(value: float, key=name) -> None:
                self.object_values[key] = value
                if self.object_mask is not None:
                    self._schedule_preview()

            row = SliderRow(panel, label, low, high, default, OBJECT_FORMATS[name], changed,
                            lambda _v: self.commit_history())
            row.pack(fill="x", pady=(0, 8))
            self.object_sliders[name] = row
        self.object_frames_box = ttk.Frame(panel)
        self._section(self.object_frames_box, "Object frames")
        self.object_range_editor = FrameRangeEditor(self.object_frames_box, self,
                                                    self._set_object_range)
        self.object_range_editor.pack(fill="x")
        self.object_frames_anchor = ttk.Frame(panel)
        self.object_frames_anchor.pack(fill="x")
        ttk.Button(panel, text="Clear object", style="Small.TButton",
                   command=self._clear_object).pack(anchor="w", pady=(6, 0))
        self._hint(panel, variable=self.object_info)

        self._section(panel, "Virtual ring light")
        switches = ttk.Frame(panel)
        switches.pack(fill="x")
        self._switch(switches, "On", self.ring_enabled, self._option_changed, "left")
        self._switch(switches, "Show guide", self.ring_show_guide, self._redraw_view, "left")
        self.ring_sliders: dict[str, SliderRow] = {}
        for name, label, low, high, default in RING_SPECS:
            def changed(value: float, key=name) -> None:
                self.ring[key] = value
                self._update_ring_info()
                self._redraw_view()
                if self.ring_enabled.get():
                    self._schedule_preview()

            row = SliderRow(panel, label, low, high, default, RING_FORMATS[name], changed,
                            lambda _v: self.commit_history())
            row.pack(fill="x", pady=(0, 8))
            self.ring_sliders[name] = row
        ttk.Button(panel, text="Estimate center-to-edge lighting", style="Small.TButton",
                   command=self._estimate_ring).pack(anchor="w")
        self._hint(panel, variable=self.ring_info)
        return panel

    def _build_inspect(self, host: ttk.Frame) -> ttk.Frame:
        panel = ttk.Frame(host)
        self._section(panel, "Zoom & measure", first=True)
        ttk.Button(panel, text="Zoom / inspect / draw box…",
                   command=self._inspect_region).pack(fill="x")
        self._hint(panel, "Opens the full-resolution inspector (also: double-click the "
                          "picture). Draw a box there to measure pixels.")
        row = ttk.Frame(panel)
        row.pack(fill="x", pady=(8, 0))
        ttk.Label(row, text="Pointer").pack(side="left")
        ttk.Label(row, textvariable=self.pixel_position, style="Value.TLabel").pack(side="right")
        row = ttk.Frame(panel)
        row.pack(fill="x", pady=(4, 0))
        ttk.Label(row, text="Box").pack(side="left")
        ttk.Label(row, textvariable=self.region_text, style="Value.TLabel").pack(side="right")
        actions = ttk.Frame(panel)
        actions.pack(fill="x", pady=6)
        self.region_clear = ttk.Button(actions, text="Clear box", style="Small.TButton",
                                       command=lambda: self._store_region_box(None))
        self.region_clear.pack(side="left")
        self.region_to_mask = ttk.Button(actions, text="Box → mask", style="Small.TButton",
                                         command=self._region_to_mask)
        self.region_to_mask.pack(side="left", padx=6)
        self._section(panel, "Reference matching")
        ttk.Button(panel, text="Compare photos / video frames…",
                   command=self._open_reference_dialog).pack(fill="x")
        self._hint(panel, "Align overlapping scenes, compare several references, and "
                          "review suggested exposure and color balance.")
        return panel

    def _show_tab(self, key: str) -> None:
        if self.tool and key != self.active_tab:
            self._set_tool(None)
        self.active_tab = key
        for name, panel in self.panels.items():
            panel.pack_forget()
            self.tab_buttons[name].configure(style="TabOn.TButton" if name == key else "Tab.TButton")
        self.panels[key].pack(fill="x")
        self.scroller.scroll_to_top()
        self._update_timeline_range()
        self._redraw_view()

    def _bind_keys(self) -> None:
        root = self.root

        def typing() -> bool:
            focus = root.focus_get()
            return isinstance(focus, (ttk.Entry, tk.Entry, ttk.Spinbox))

        def guarded(handler: Callable[[], None]) -> Callable:
            def run(_event):
                if typing():
                    return None
                handler()
                return "break"
            return run

        root.bind("<Control-z>", guarded(self.undo))
        root.bind("<Control-Z>", guarded(self.redo))  # Ctrl+Shift+Z
        root.bind("<Control-y>", guarded(self.redo))
        if sys.platform == "darwin":  # the ⌘ key exists only on a Mac
            root.bind("<Command-z>", guarded(self.undo))
            root.bind("<Command-Z>", guarded(self.redo))
        root.bind("<Control-o>", lambda _e: self._open_media())
        root.bind("<Control-e>", lambda _e: self._export_clicked())
        root.bind("<space>", guarded(self._toggle_play))
        root.bind("<Left>", guarded(lambda: self._step(-1)))
        root.bind("<Right>", guarded(lambda: self._step(1)))
        root.bind("<Shift-Left>", guarded(lambda: self._step(-10)))
        root.bind("<Shift-Right>", guarded(lambda: self._step(10)))
        root.bind("<Home>", guarded(lambda: self._seek(0)))
        root.bind("<End>", guarded(lambda: self._seek(self.frame_count - 1)))
        root.bind("<i>", guarded(lambda: self._range_key("start")))
        root.bind("<o>", guarded(lambda: self._range_key("end")))
        root.bind("<Escape>", lambda _e: self._set_tool(None))

    def _show_shortcuts(self) -> None:
        messagebox.showinfo("Keyboard shortcuts", "\n".join((
            "Ctrl+Z  Undo        Ctrl+Y or Ctrl+Shift+Z  Redo",
            "Ctrl+O  Open        Ctrl+E  Export",
            "Space  Play / pause",
            "← / →  Previous / next frame (Shift: 10 frames)",
            "Home / End  First / last frame",
            "I / O  Set the selected mask's (or object's) first / last frame",
            "Esc  Cancel the current tool",
            "Double-click the picture  Zoom / inspect",
        )), parent=self.root)

    def set_status(self, text: str) -> None:
        self.status.set(text)

    # ======================================================================
    # Undo / redo
    # ======================================================================

    def _snapshot(self) -> dict:
        """Everything undo can restore (view settings such as zoom are left out)."""
        return {
            "settings": dict(self.settings),
            "remap_enabled": self.remap_enabled.get(),
            "remap_hex": self.remap_hex,
            "calibration_hex": self.calibration_hex,
            "ring_enabled": self.ring_enabled.get(),
            "ring": dict(self.ring),
            "object_enabled": self.object_enabled.get(),
            "object_values": dict(self.object_values),
            "object_range": dict(self.object_range),
            "object_mask": _Ref(self.object_mask),
            "object_mask_frame": self.object_mask_frame,
            "auto_enabled": self.auto_enabled.get(),
            "auto_roi": tuple(self.auto_roi),
            "auto_numbers": {k: v.get() for k, v in self.auto_numbers.items()},
            "masks": copy.deepcopy(self.masks),
        }

    def commit_history(self) -> None:
        """Record a finished edit (safe to call often: duplicates are ignored)."""
        self.history.commit(self._snapshot())
        self._update_history_buttons()

    def _update_history_buttons(self) -> None:
        self.undo_button.configure(state="normal" if self.history.can_undo else "disabled")
        self.redo_button.configure(state="normal" if self.history.can_redo else "disabled")

    def _restore(self, snap: dict) -> None:
        auto_before = (self.auto_enabled.get(), tuple(self.auto_roi),
                       {k: v.get() for k, v in self.auto_numbers.items()})
        self.settings = dict(snap["settings"])
        self.remap_enabled.set(snap["remap_enabled"])
        self.remap_hex = snap["remap_hex"]
        self.calibration_hex = snap["calibration_hex"]
        self.ring_enabled.set(snap["ring_enabled"])
        self.ring = dict(snap["ring"])
        self.object_enabled.set(snap["object_enabled"])
        self.object_values = dict(snap["object_values"])
        self.object_range = dict(snap["object_range"])
        self.object_mask = snap["object_mask"].value
        self.object_mask_frame = snap["object_mask_frame"]
        self.auto_enabled.set(snap["auto_enabled"])
        self.auto_roi = tuple(snap["auto_roi"])
        for key, value in snap["auto_numbers"].items():
            self.auto_numbers[key].set(value)
        self.masks = copy.deepcopy(snap["masks"])
        if self._selected_mask() is None:
            self.selected_mask_id = self.masks[-1]["id"] if self.masks else None
        auto_after = (self.auto_enabled.get(), tuple(self.auto_roi),
                      {k: v.get() for k, v in self.auto_numbers.items()})
        if auto_after != auto_before:
            self._auto_changed()
        self._sync_all()
        self._schedule_preview()
        self._update_history_buttons()

    def undo(self) -> None:
        snap = self.history.undo()
        if snap is not None:
            self._restore(snap)
            self.set_status("Undone.")

    def redo(self) -> None:
        snap = self.history.redo()
        if snap is not None:
            self._restore(snap)
            self.set_status("Redone.")

    def _sync_all(self) -> None:
        """Make every control show the current settings."""
        for name, row in self.sliders.items():
            row.set(self.settings[name])
        for name, row in self.object_sliders.items():
            row.set(self.object_values[name])
        for name, row in self.ring_sliders.items():
            row.set(self.ring[name])
        self.remap_swatch.configure(background="#" + self.remap_hex)
        self.calibration_swatch.configure(background="#" + self.calibration_hex)
        self._update_ring_info()
        self._object_changed(record=False)
        self._sync_mask_panel()
        self._sync_media_buttons()

    # ======================================================================
    # Simple option changes
    # ======================================================================

    def _option_changed(self) -> None:
        self._update_ring_info()
        self._schedule_preview()
        self.commit_history()

    def _set_remap_color(self, hex_value: str) -> None:
        self.remap_hex = hex_value
        self.remap_swatch.configure(background="#" + hex_value)
        self.remap_enabled.set(True)  # choosing a color implies recoloring
        self._option_changed()

    def _set_calibration_color(self, hex_value: str) -> None:
        self.calibration_hex = hex_value
        self.calibration_swatch.configure(background="#" + hex_value)
        self.commit_history()

    def _set_compare(self, mode: str) -> None:
        self.compare_mode = mode
        self._redraw_view()

    # ======================================================================
    # Masks
    # ======================================================================

    def _selected_mask(self) -> dict | None:
        return next((m for m in self.masks if m["id"] == self.selected_mask_id), None)

    def _mask_name(self, mask: dict) -> str:
        return f"{SHAPE_LABELS[mask['shape']]} {self.masks.index(mask) + 1}"

    def _new_mask_id(self) -> str:
        used = {m["id"] for m in self.masks}
        while True:
            self.mask_counter += 1
            if f"m{self.mask_counter}" not in used:
                return f"m{self.mask_counter}"

    def _add_mask(self, shape: str, overrides: dict | None = None) -> None:
        if len(self.masks) >= MAX_MASKS:
            messagebox.showinfo("Masks", f"You can use up to {MAX_MASKS} masks.", parent=self.root)
            return
        extra = dict(overrides or {})
        if shape == "frame":
            # A rectangle covering the whole picture with a hard edge: handy
            # for applying a change to a range of frames only.
            shape = "rectangle"
            extra = {"width": 1.0, "height": 1.0, "feather": 0.0, **extra}
        # New masks cover the whole clip; limit them with the Frames fields
        # (or the I and O keys) under the mask's switches.
        mask = create_mask(shape, self._new_mask_id())
        mask.update(extra)
        self.masks.append(mask)
        self.selected_mask_id = mask["id"]
        self._sync_mask_panel()
        self._schedule_preview()
        self.commit_history()

    def _delete_mask(self) -> None:
        mask = self._selected_mask()
        if mask is None:
            return
        index = self.masks.index(mask)
        self.masks.remove(mask)
        neighbor = self.masks[min(index, len(self.masks) - 1)] if self.masks else None
        self.selected_mask_id = neighbor["id"] if neighbor else None
        self._sync_mask_panel()
        self._schedule_preview()
        self.commit_history()
        self.set_status("Mask deleted. Undo (Ctrl+Z) brings it back.")

    def _duplicate_mask(self) -> None:
        mask = self._selected_mask()
        if mask is None:
            return
        shift = lambda value: min(1.0, value + 0.05)  # noqa: E731 - tiny helper
        copy_of = {**mask, "x": shift(mask["x"]), "y": shift(mask["y"]),
                   "x1": shift(mask["x1"]), "y1": shift(mask["y1"]),
                   "x2": shift(mask["x2"]), "y2": shift(mask["y2"])}
        copy_of.pop("id")
        self._add_mask(mask["shape"], copy_of)

    def _select_mask(self, mask_id: str) -> None:
        self.selected_mask_id = mask_id
        self._sync_mask_panel()

    def _mask_option_changed(self) -> None:
        mask = self._selected_mask()
        if mask is None:
            return
        mask["enabled"] = self.mask_enabled_var.get()
        mask["invert"] = self.mask_invert_var.get()
        self._render_mask_list()
        self._redraw_view()
        self._schedule_preview()
        self.commit_history()

    def _set_mask_range(self, start: int, end: int | None, fade: int) -> None:
        mask = self._selected_mask()
        if mask is None:
            return
        mask.update(start_frame=start, end_frame=end, fade_frames=fade)
        self._sync_mask_panel()
        self._schedule_preview()
        self.commit_history()

    def _range_key(self, which: str) -> None:
        """I / O keys: set the first / last frame of the selected mask or object."""
        if self.media_kind != "video":
            return
        if self.active_tab == "subject" and self.object_mask is not None:
            self.object_range_editor._use_current(which)
        elif self._selected_mask() is not None:
            self.mask_range._use_current(which)

    def _render_mask_list(self) -> None:
        for child in self.mask_list.winfo_children():
            child.destroy()
        for index, mask in enumerate(self.masks):
            if mask["id"] == self.selected_mask_id:
                style = "ChipOn.TButton"
            elif not mask["enabled"]:
                style = "ChipOff.TButton"
            else:
                style = "Chip.TButton"
            dot = "" if is_mask_neutral({**mask, "enabled": True}) else " •"
            ttk.Button(self.mask_list, text=self._mask_name(mask) + dot, style=style,
                       command=lambda i=mask["id"]: self._select_mask(i)).grid(
                row=index // 3, column=index % 3, sticky="we", padx=2, pady=2)
        for column in range(3):
            self.mask_list.columnconfigure(column, weight=1)

    def _sync_mask_panel(self) -> None:
        self._render_mask_list()
        mask = self._selected_mask()
        if mask is None:
            self.mask_options.pack_forget()
            self.mask_empty.pack(fill="x", pady=(4, 2))
        else:
            self.mask_empty.pack_forget()
            self.mask_options.pack(fill="x")
            self.mask_enabled_var.set(mask["enabled"])
            self.mask_invert_var.set(mask["invert"])
            for key, row in self.mask_sliders.items():
                row.set(mask[key])
            # Linear masks fade between their handles: Feather does not apply.
            feather = self.mask_sliders["feather"]
            if mask["shape"] == "linear":
                feather.pack_forget()
            elif not feather.winfo_ismapped():
                feather.pack(fill="x", pady=(0, 8), after=self.mask_sliders["exposure"])
            if self.media_kind == "video":
                self.mask_frames_box.pack(fill="x", before=self.mask_sliders_box)
                self.mask_range.show(mask["start_frame"], mask["end_frame"], mask["fade_frames"])
            else:
                self.mask_frames_box.pack_forget()
        self._update_timeline_range()
        self._redraw_view()

    def _region_to_mask(self) -> None:
        if self.region_box is None or self.source_frame is None:
            return
        height, width = self.source_frame.shape[:2]
        x, y, w, h = self.region_box
        before = len(self.masks)
        self._add_mask("rectangle", {
            "x": (x + w / 2) / width, "y": (y + h / 2) / height,
            "width": max(0.02, w / width), "height": max(0.02, h / height),
            "feather": 0.2,
        })
        if len(self.masks) > before:
            self._show_tab("masks")
            self.set_status("Box turned into a mask. Adjust it in the Masks tab.")

    def _update_timeline_range(self) -> None:
        """Show the frames of whatever is being edited on the timeline."""
        frame_range = None
        mask = self._selected_mask()
        if self.active_tab == "masks" and mask is not None:
            frame_range = (mask["start_frame"], mask["end_frame"])
        elif self.active_tab == "subject" and self.object_mask is not None:
            frame_range = (self.object_range["start_frame"], self.object_range["end_frame"])
        self.timeline.set_range(frame_range)

    # ======================================================================
    # The viewer: drawing
    # ======================================================================

    def _viewer_resized(self) -> None:
        if self.source_frame is None:
            self._redraw_view()
        else:
            self._schedule_preview()

    def _compose(self) -> np.ndarray | None:
        """The picture to show: before, after, or both split at the divider."""
        if self.preview_images is None:
            return None
        original, corrected = self.preview_images
        if self.compare_mode == COMPARE_BEFORE:
            shown = original.copy()
        elif self.compare_mode == COMPARE_AFTER:
            shown = corrected.copy()
        else:
            shown = corrected.copy()
            column = round(shown.shape[1] * self.split / 100)
            shown[:, :column] = original[:, :column]
        mask = self._selected_mask()
        if (self.active_tab == "masks" and mask is not None and self.show_mask_overlay.get()
                and not self.tool):
            # Tint the selected mask's area red, more strongly where it applies more.
            height, width = shown.shape[:2]
            alpha = mask_weight_map({**mask, "enabled": True}, width, height)[:, :, None] * 0.55
            if shown.ndim == 3 and shown.shape[2] >= 3:
                color = shown[:, :, :3].astype(np.float32)
                red = np.array((90, 70, 255), np.float32)  # BGR
                shown[:, :, :3] = np.clip(color * (1 - alpha) + red * alpha, 0, 255).astype(np.uint8)
        return shown

    def _redraw_view(self) -> None:
        """Redraw the picture and every overlay (cheap: no reprocessing)."""
        canvas = self.canvas
        canvas.delete("all")
        cw, ch = max(1, canvas.winfo_width()), max(1, canvas.winfo_height())
        shown = self._compose()
        if shown is None:
            self.view_rect = None
            canvas.create_text(cw / 2, ch / 2 - 70, text="Restore your memory!",
                               fill=TEXT, font=(FONTS["title"][0], 24, "bold"))
            canvas.create_text(cw / 2, ch / 2 - 30, fill=MUTED, font=FONTS["base"],
                               text="Fix colors, light and white balance in photos and videos. "
                                    "Everything stays on this computer.")
            canvas.create_window(cw / 2, ch / 2 + 20, window=self.empty_button)
            return
        rect = fit_rect(shown.shape[1], shown.shape[0], cw, ch, padding=12, upscale=True)
        self.view_rect = rect
        if (rect.width, rect.height) != (shown.shape[1], shown.shape[0]):
            shown = cv2.resize(shown, (int(rect.width), int(rect.height)),
                               interpolation=cv2.INTER_AREA if rect.width < shown.shape[1]
                               else cv2.INTER_LINEAR)
        self.photo = self._to_photo(shown)
        canvas.create_image(rect.x, rect.y, anchor="nw", image=self.photo)
        self._draw_overlays(rect)

    def _draw_overlays(self, rect) -> None:
        canvas = self.canvas
        x0, y0 = rect.x, rect.y
        x1, y1 = rect.x + rect.width, rect.y + rect.height

        def label(x, y, text, anchor):
            item = canvas.create_text(x, y, text=text, fill=TEXT, anchor=anchor,
                                      font=FONTS["heading"])
            box = canvas.bbox(item)
            back = canvas.create_rectangle(box[0] - 7, box[1] - 3, box[2] + 7, box[3] + 3,
                                           fill="#0e131b", outline="")
            canvas.tag_raise(item, back)

        if self.compare_mode == COMPARE_SPLIT:
            label(x0 + 14, y0 + 12, "BEFORE", "nw")
            label(x1 - 14, y0 + 12, "AFTER", "ne")
        else:
            label(x0 + 14, y0 + 12, self.compare_mode.upper(), "nw")
        if self.media_kind == "video":
            label(x1 - 14, y1 - 12, f"FRAME {self.current_frame}", "se")

        # Annotations (never part of exports).
        if self.region_box is not None and self.source_frame is not None:
            height, width = self.source_frame.shape[:2]
            bx, by, bw, bh = self.region_box
            sx, sy = to_screen(rect, bx / width, by / height)
            ex, ey = to_screen(rect, (bx + bw) / width, (by + bh) / height)
            canvas.create_rectangle(sx, sy, ex, ey, outline="#86eba5", width=2)
        if self.auto_enabled.get() or self.active_tab == "subject":
            rx1, ry1, rx2, ry2 = self.auto_roi
            sx, sy = to_screen(rect, rx1, ry1)
            ex, ey = to_screen(rect, rx2, ry2)
            canvas.create_rectangle(sx, sy, ex, ey, outline="#4fd8ff", dash=(5, 3),
                                    width=2 if self.auto_enabled.get() else 1)
        if self.object_show_outline.get() and self._object_mask_for_frame(self.current_frame) is not None:
            for points in self._object_outline(rect):
                canvas.create_polygon(points, outline="#d2f532", fill="", width=2)
        if self.ring_enabled.get() and self.ring_show_guide.get():
            cx, cy = to_screen(rect, self.ring["ring_center_x"], self.ring["ring_center_y"])
            radius = self.ring["ring_radius"] * min(rect.width, rect.height)
            canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius,
                               outline="#73e6aa", dash=(4, 4))
            canvas.create_line(cx - 7, cy, cx + 7, cy, fill="#73e6aa")
            canvas.create_line(cx, cy - 7, cx, cy + 7, fill="#73e6aa")
        if self._mask_guides_visible():
            selected = self._selected_mask()
            for mask in self.masks:
                if mask is not selected:
                    self._draw_mask_guide(rect, mask, selected=False)
            if selected is not None:
                self._draw_mask_guide(rect, selected, selected=True)

        if self.compare_mode == COMPARE_SPLIT:
            sx = x0 + rect.width * self.split / 100
            canvas.create_line(sx, y0, sx, y1, fill="white", width=2)
            if not (self._mask_guides_visible() and self._selected_mask()):
                cy = (y0 + y1) / 2
                canvas.create_oval(sx - 17, cy - 17, sx + 17, cy + 17, fill="white", outline="")
                canvas.create_text(sx, cy, text="‹ ›", fill=BG, font=FONTS["bold"])

        if self.tool:
            canvas.create_rectangle(x0, y0, x1, y0 + 34, fill="#0e131b", outline="")
            canvas.create_text((x0 + x1) / 2, y0 + 17, text=TOOL_HINTS[self.tool],
                               fill=ACCENT, font=FONTS["bold"])
        if self.drag and self.drag.get("action") == DRAG_TOOL and self.drag.get("end"):
            fx1, fy1, fx2, fy2 = rect_from_drag(self.drag["start"], self.drag["end"])
            sx, sy = to_screen(rect, fx1, fy1)
            ex, ey = to_screen(rect, fx2, fy2)
            color = "#ffd84d" if self.tool == "patch" else "#4fd8ff"
            canvas.create_rectangle(sx, sy, ex, ey, outline=color, width=2)

    def _mask_guides_visible(self) -> bool:
        return bool(self.masks and self.active_tab == "masks" and not self.tool
                    and self.view_rect is not None)

    def _draw_mask_guide(self, rect, mask: dict, selected: bool) -> None:
        canvas = self.canvas
        active = frame_factor(mask, self.current_frame if self.media_kind == "video" else None) > 0
        color = ("white" if active else MUTED) if selected else "#c9d2de"
        width = 2 if selected else 1
        dash = () if selected else (2, 3)
        if mask["shape"] == "linear":
            fx, fy = to_screen(rect, mask["x1"], mask["y1"])
            zx, zy = to_screen(rect, mask["x2"], mask["y2"])
            dx, dy = zx - fx, zy - fy
            length = math.hypot(dx, dy) or 1
            # Lines across the picture, perpendicular to the fade direction.
            px, py = -dy / length * 2000, dx / length * 2000
            canvas.create_line(fx - px, fy - py, fx + px, fy + py, fill=color, width=width, dash=dash)
            canvas.create_line(zx - px, zy - py, zx + px, zy + py, fill=color, width=1, dash=(6, 4))
            canvas.create_line(fx, fy, zx, zy, fill=color, width=1, dash=(2, 3))
        else:
            cx, cy = to_screen(rect, mask["x"], mask["y"])
            a = mask["width"] * rect.width / 2
            b = mask["height"] * rect.height / 2
            band = mask["feather"] * min(a, b)
            make = canvas.create_rectangle if mask["shape"] == "rectangle" else canvas.create_oval
            make(cx - a, cy - b, cx + a, cy + b, outline=color, width=width, dash=dash)
            if selected and band > 1 and a - band > 1 and b - band > 1:
                make(cx - a + band, cy - b + band, cx + a - band, cy + b - band,
                     outline=color, width=1, dash=(6, 4))
        if not selected:
            return
        for handle, hx, hy in mask_handles(mask):
            sx, sy = to_screen(rect, hx, hy)
            if handle in ("center", "full"):
                canvas.create_oval(sx - 9, sy - 9, sx + 9, sy + 9, fill=ACCENT, outline="white", width=2)
            else:
                canvas.create_rectangle(sx - 7, sy - 7, sx + 7, sy + 7, fill="white", outline=BG)
            if handle in ("full", "fade"):
                canvas.create_text(sx + 14, sy, text=handle.title(), anchor="w",
                                   fill="white", font=FONTS["heading"])
        if not active:
            cx, cy = to_screen(rect, *mask_handles(mask)[0][1:])
            canvas.create_text(cx, cy + 26, text="not on this frame", fill=MUTED,
                               font=FONTS["small"])

    def _object_outline(self, rect) -> list[list[float]]:
        size = (int(rect.width), int(rect.height))
        key = (id(self.object_mask), size)
        if self._outline_cache is None or self._outline_cache[0] != key:
            small = cv2.resize(self.object_mask, size, interpolation=cv2.INTER_NEAREST)
            contours, _ = cv2.findContours((small >= 128).astype(np.uint8),
                                           cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            outlines = [c.reshape(-1, 2) for c in contours if len(c) >= 3]
            self._outline_cache = (key, outlines)
        return [(points + (rect.x, rect.y)).flatten().tolist()
                for points in self._outline_cache[1]]

    def _to_photo(self, frame) -> ImageTk.PhotoImage:
        if frame.ndim == 2:
            converted = cv2.cvtColor(frame, cv2.COLOR_GRAY2RGB)
        elif frame.ndim == 3 and frame.shape[2] == 4:
            converted = cv2.cvtColor(frame, cv2.COLOR_BGRA2RGBA)
        else:
            converted = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        return ImageTk.PhotoImage(Image.fromarray(converted))

    # ======================================================================
    # The viewer: mouse
    # ======================================================================

    def _mask_handle_at(self, x: float, y: float) -> str | None:
        mask = self._selected_mask()
        if mask is None or not self._mask_guides_visible():
            return None
        best, best_distance = None, HANDLE_GRAB_DISTANCE
        for handle, hx, hy in mask_handles(mask):
            sx, sy = to_screen(self.view_rect, hx, hy)
            distance = math.hypot(x - sx, y - sy)
            if distance <= best_distance:
                best, best_distance = handle, distance
        return best

    def _pointer_down(self, event) -> None:
        if self.view_rect is None:
            return
        handle = self._mask_handle_at(event.x, event.y)
        action = choose_drag_action(tool_active=self.tool is not None,
                                    on_mask_handle=handle is not None,
                                    compare_mode=self.compare_mode)
        start = to_fraction(self.view_rect, event.x, event.y)
        self.drag = {"action": action, "handle": handle, "start": start, "end": None}
        if action == DRAG_SPLIT:
            self._pointer_move(event)

    def _pointer_move(self, event) -> None:
        drag, rect = self.drag, self.view_rect
        if not drag or rect is None:
            return
        if drag["action"] == DRAG_SPLIT:
            self.split = split_from_pointer(rect, event.x)
            self._redraw_view()
        elif drag["action"] == DRAG_MASK:
            mask = self._selected_mask()
            if mask is not None:
                fx, fy = to_fraction(rect, event.x, event.y)
                mask.update(move_mask_handle(mask, drag["handle"], fx, fy))
                self._redraw_view()
                self._schedule_preview()
        elif drag["action"] == DRAG_TOOL:
            drag["end"] = to_fraction(rect, event.x, event.y)
            self._redraw_view()

    def _pointer_up(self, event) -> None:
        drag, self.drag = self.drag, None
        if not drag:
            return
        if drag["action"] == DRAG_MASK:
            self.commit_history()
        elif drag["action"] == DRAG_TOOL and drag.get("end"):
            box = rect_from_drag(drag["start"], drag["end"])
            tool = self.tool
            self._set_tool(None)
            if tool == "patch":
                self._apply_patch(box)
            elif tool == "subject":
                self._apply_subject_area(box)
        self._redraw_view()

    def _pointer_hover(self, event) -> None:
        rect = self.view_rect
        if rect is None or self.source_frame is None:
            return
        height, width = self.source_frame.shape[:2]
        pixel = to_image_pixel(rect, event.x, event.y, width, height)
        self.pixel_position.set("X: —  Y: —" if pixel is None
                                else f"X: {pixel[0]:,}  Y: {pixel[1]:,}")
        if self.tool:
            cursor = "crosshair"
        elif self._mask_handle_at(event.x, event.y):
            cursor = "fleur"
        elif self.compare_mode == COMPARE_SPLIT:
            cursor = "sb_h_double_arrow"
        else:
            cursor = ""
        self.canvas.configure(cursor=cursor)

    def _set_tool(self, tool: str | None) -> None:
        if tool is not None and self.source_frame is None:
            messagebox.showinfo("PicVidFix", "Open a photo or video first.", parent=self.root)
            return
        if tool is not None:
            self._pause()
        self.tool = tool
        self.drag = None
        self._redraw_view()

    def _apply_patch(self, box) -> None:
        """White balance from a neutral area dragged on the original picture."""
        height, width = self.source_frame.shape[:2]
        fx1, fy1, fx2, fy2 = box
        coords = (round(fx1 * width), round(fy1 * height), round(fx2 * width), round(fy2 * height))
        try:
            hex_to_bgr(self.calibration_hex)
            gains = measure_balance_offset(self.source_frame, coords, self.calibration_hex)
        except ValueError as exc:
            messagebox.showerror("White balance", str(exc), parent=self.root)
            return
        for key, gain in zip(("blue_gain", "green_gain", "red_gain"), gains):
            gain = float(min(gain, 255.0))
            self.settings[key] = gain
            self.sliders[key].set(gain)
        self._schedule_preview()
        self.commit_history()
        self.set_status("White balance set. Gains R/G/B: "
                        + ", ".join(f"{g:.3f}" for g in reversed(gains)))

    def _apply_subject_area(self, box) -> None:
        fx1, fy1, fx2, fy2 = box
        if fx2 - fx1 < 0.01 or fy2 - fy1 < 0.01:
            self.set_status("Draw a larger subject area.")
            return
        self.auto_roi = (fx1, fy1, fx2, fy2)
        self.auto_levels = None
        self.auto_levels_key = None
        self.auto_info.set("Subject area selected.")
        self._auto_changed()
        self.commit_history()

    # ======================================================================
    # Subject exposure, object and ring light
    # ======================================================================

    def _get_auto_settings(self) -> AutoExposureSettings:
        """Snapshot dynamic settings without involving background Tk calls."""
        numbers = {}
        for name, _label, low, high, _step in AUTO_FIELDS:
            try:
                number = float(self.auto_numbers[name].get().replace(",", "."))
            except ValueError as exc:
                raise ValueError(f"Subject exposure {name.replace('_', ' ')} must be a number.") from exc
            if not math.isfinite(number) or not low <= number <= high:
                raise ValueError(f"Subject exposure {name.replace('_', ' ')} must be "
                                 f"between {low:g} and {high:g}.")
            numbers[name] = number
        return AutoExposureSettings(enabled=self.auto_enabled.get(),
                                    roi=tuple(self.auto_roi), **numbers)

    def _auto_toggled(self) -> None:
        self._auto_changed()
        self.commit_history()

    def _auto_numbers_changed(self) -> None:
        self._auto_changed()
        self.commit_history()

    def _auto_changed(self) -> None:
        """Apply auto settings; changing the metered area requires a new scan."""
        try:
            auto = self._get_auto_settings()
        except ValueError as exc:
            self.auto_info.set(str(exc))
            return
        self.auto_curve = None
        self.auto_curve_key = None
        self._sync_media_buttons()
        if auto.enabled and self.media_kind == "video":
            if self.auto_levels_key != (self.source_path, auto.roi):
                self._begin_auto_analysis()
        if not auto.enabled:
            self.auto_analysis_cancel.set()
            self.auto_analysis_token += 1
            self.auto_analyzing = False
            self.auto_pending_key = None
            self.auto_info.set("Off. Manual exposure only.")
        self._redraw_view()
        self._schedule_preview()

    def _begin_auto_analysis(self) -> None:
        """Scan the video asynchronously to construct a deterministic EV curve."""
        if self.media_kind != "video" or self.source_path is None:
            return
        try:
            auto = self._get_auto_settings()
        except ValueError as exc:
            self.auto_info.set(str(exc))
            return
        if not auto.enabled:
            return
        requested_key = (self.source_path, auto.roi)
        if self.auto_levels_key == requested_key and self.auto_levels is not None:
            self.auto_info.set("Subject lighting analysis ready.")
            self._schedule_preview()
            return
        # Settings such as target and smoothing don't change the raw brightness
        # readings, so don't restart the scan while one is already running.
        if (self.auto_analyzing and self.auto_pending_key == requested_key
                and not self.auto_analysis_cancel.is_set()):
            return
        # Obsolete analyses are canceled; only the newest token can update UI.
        self.auto_analysis_cancel.set()
        self.auto_analysis_cancel = threading.Event()
        self.auto_analysis_token += 1
        token = self.auto_analysis_token
        source, roi, cancel = self.source_path, auto.roi, self.auto_analysis_cancel
        self.auto_analyzing = True
        self.auto_pending_key = requested_key
        self.auto_info.set("Analyzing subject brightness across the clip…")

        def worker() -> None:
            try:
                levels = analyze_video_levels(
                    source, roi, cancel,
                    lambda done, total: self.events.put(("auto_scan", token, done, total)),
                )
                self.events.put(("auto_done", token, source, roi, levels))
            except InterruptedError:
                self.events.put(("auto_stopped", token))
            except Exception as exc:  # reported in the panel, never crashes the UI
                self.events.put(("auto_error", token, str(exc)))

        self.auto_analysis_thread = threading.Thread(
            target=worker, name="Subject exposure analysis", daemon=True)
        self.auto_analysis_thread.start()

    def _auto_exposure_for_frame(self, frame, index: int, auto: AutoExposureSettings) -> float:
        """Use analyzed timeline when available; otherwise instant metering."""
        if not auto.enabled:
            return 0.0
        key = (self.source_path, auto.roi)
        if (self.media_kind == "video" and self.auto_levels is not None
                and self.auto_levels_key == key):
            curve_key = (key, self.fps, auto)
            if self.auto_curve is None or self.auto_curve_key != curve_key:
                self.auto_curve = calculate_exposure_curve(self.auto_levels, self.fps, auto)
                self.auto_curve_key = curve_key
            return self.auto_curve[min(max(index, 0), len(self.auto_curve) - 1)]
        # Temporary instant estimate until the full video scan completes.
        return calculate_exposure_curve([measure_subject_level(frame, auto.roi)], 1.0, auto)[0]

    def _object_settings(self) -> ObjectCorrectionSettings:
        values = {}
        for name, _, minimum, maximum, _ in OBJECT_SPECS:
            value = float(self.object_values[name])
            if not math.isfinite(value) or not minimum <= value <= maximum:
                raise ValueError(f"Object correction out of range: {name}")
            values[name] = value
        return ObjectCorrectionSettings(enabled=self.object_enabled.get(), **values)

    def _object_option_changed(self) -> None:
        self._object_changed()
        self.commit_history()

    def _object_changed(self, record: bool = False) -> None:
        """Describe where the object correction applies, and refresh."""
        if self.object_mask is None:
            self.object_info.set("No object selected. Choose Select / refine object and "
                                 "draw a rough box around it.")
            self.object_frames_box.pack_forget()
        elif self.media_kind == "video":
            r = self.object_range
            where = describe_frame_range(r["start_frame"], r["end_frame"],
                                         max(0, self.frame_count - 1))
            self.object_info.set(f"Selected on frame {self.object_mask_frame}. Applies to: "
                                 f"{where}. The outline stays in place: it does NOT track a "
                                 "moving object.")
            self.object_frames_box.pack(fill="x", before=self.object_frames_anchor)
            self.object_range_editor.show(r["start_frame"], r["end_frame"], r["fade_frames"])
        else:
            self.object_info.set("Object ready. Its exposure and saturation affect only the "
                                 "outlined area.")
            self.object_frames_box.pack_forget()
        self._update_timeline_range()
        self._redraw_view()
        self._schedule_preview()
        if record:
            self.commit_history()

    def _set_object_range(self, start: int, end: int | None, fade: int) -> None:
        self.object_range = {"start_frame": start, "end_frame": end, "fade_frames": fade}
        self._object_changed(record=True)

    def _clear_object(self) -> None:
        self.object_mask = None
        self.object_mask_frame = None
        self.object_enabled.set(False)
        self._object_changed(record=True)

    def _accept_object(self, mask: np.ndarray) -> None:
        """Receive a copy of the refined object mask from the selection tool."""
        if self.source_frame is None or mask.dtype != np.uint8:
            return
        if mask.ndim != 2 or not np.any(mask):
            messagebox.showerror("Object selection", "The selected object is empty.")
            return
        self.object_mask = mask.copy()
        self.object_mask_frame = self.current_frame if self.media_kind == "video" else None
        # Start with just this frame; extend the range in the Subject tab.
        self.object_range = {"start_frame": self.current_frame, "end_frame": self.current_frame,
                             "fade_frames": 0} if self.media_kind == "video" else \
            {"start_frame": 0, "end_frame": None, "fade_frames": 0}
        self.object_enabled.set(True)
        self._show_tab("subject")
        self._object_changed(record=True)
        self.set_status("Object selected. Adjust its exposure and saturation in the Subject tab.")

    def _object_mask_for_frame(self, frame_index: int) -> np.ndarray | None:
        """The object mask if it applies to this frame (fixed position, no tracking)."""
        if not self.object_enabled.get() or self.object_mask is None:
            return None
        if self.media_kind != "video":
            return self.object_mask
        return self.object_mask if frame_factor(self.object_range, frame_index) > 0 else None

    def _select_object(self) -> None:
        """Open the zoomable, GrabCut-based object segmentation inspector."""
        if self.source_frame is None:
            messagebox.showinfo("Select object", "Open a photo or video first.")
            return
        self._pause()
        if self.object_dialog is not None and self.object_dialog.window.winfo_exists():
            self.object_dialog.window.lift()
            self.object_dialog.window.focus_set()
            return
        caption = (f"Frame {self.current_frame} (0-based)" if self.media_kind == "video"
                   else "Still image")
        existing = (self.object_mask if self.media_kind != "video"
                    or self.current_frame == self.object_mask_frame else None)
        self.object_dialog = ObjectSelectionDialog(
            self.root, self.source_frame, on_accept=self._accept_object,
            existing_mask=existing, frame_label=caption)

    def _update_ring_info(self) -> None:
        if not self.ring_enabled.get():
            self.ring_info.set("Off. Add fill light or soften a central hotspot.")
            return
        self.ring_info.set(f"On: {self.ring['ring_ev']:+.2f} EV at the ring center. "
                           "Positive fills shadows; negative softens a hotspot.")

    def _estimate_ring(self) -> None:
        if self.source_frame is None:
            messagebox.showinfo("Ring light", "Open a photo or video first.")
            return
        try:
            ev, center, edge = estimate_ring_ev(
                self.source_frame, center_x=self.ring["ring_center_x"],
                center_y=self.ring["ring_center_y"], radius=self.ring["ring_radius"])
        except ValueError as error:
            messagebox.showerror("Ring metering", str(error))
            return
        self.ring["ring_ev"] = ev
        self.ring_sliders["ring_ev"].set(ev)
        self.ring_enabled.set(True)
        self._schedule_preview()
        self.commit_history()
        self.ring_info.set(f"Meter: center {center:.0f}, surround {edge:.0f}; suggested "
                           f"{ev:+.2f} EV. A heuristic: check faces and highlights.")

    # ======================================================================
    # Reference matching and the region inspector
    # ======================================================================

    def _reference_source_frame(self):
        return None if self.source_frame is None else self.source_frame.copy()

    def _reference_video_info(self) -> tuple[str, int, int] | None:
        if self.media_kind != "video" or self.source_path is None:
            return None
        return str(self.source_path), self.current_frame, self.frame_count

    def _reference_source_label(self) -> str:
        filename = self.source_path.name if self.source_path is not None else "Source"
        return f"{filename} | frame {self.current_frame}" if self.media_kind == "video" else filename

    def _apply_reference_suggestion(self, report: ReferenceReport) -> None:
        """Apply only explicitly accepted GLOBAL reference recommendations."""
        if report.exposure_ev is None or report.balance_bgr is None:
            return
        for name, value in zip(("blue_gain", "green_gain", "red_gain"), report.balance_bgr):
            self.settings[name] = float(value)
        self.settings["exposure"] = float(report.exposure_ev)
        self._sync_all()
        self._schedule_preview()
        self.commit_history()
        self.set_status(f"Applied reference suggestion: {report.exposure_ev:+.2f} EV and "
                        "color balance. The regional map is advisory only.")

    def _open_reference_dialog(self) -> None:
        if self.source_frame is None:
            messagebox.showinfo("Reference matching", "Open a photo or video before comparing.")
            return
        if self.reference_dialog is not None and self.reference_dialog.window.winfo_exists():
            self.reference_dialog.window.lift()
            self.reference_dialog.window.focus_set()
            return
        self._pause()
        self.reference_dialog = ReferenceMatchDialog(
            self.root, source_provider=self._reference_source_frame,
            source_label=self._reference_source_label,
            apply_callback=self._apply_reference_suggestion,
            source_video_info=self._reference_video_info)

    def _inspect_region(self) -> None:
        if self.source_frame is None:
            messagebox.showinfo("Inspect", "Open a photo or video first.")
            return
        self._pause()
        filename = self.source_path.name if self.source_path is not None else "image"
        RegionInspector(self.root, self.source_frame, filename, on_box=self._store_region_box,
                        initial_box=self.region_box,
                        frame_index=self.current_frame if self.media_kind == "video" else None)

    def _store_region_box(self, box: tuple[int, int, int, int] | None) -> None:
        self.region_box = box
        if box is None:
            self.region_text.set("None")
            self.set_status("Box cleared.")
        else:
            x, y, width, height = box
            self.region_text.set(f"X {x}  Y {y}  W {width}  H {height}")
            self.set_status(f"Box: TL=({x},{y}), BR=({x + width - 1},{y + height - 1}) "
                            f"| {width} × {height} px")
        self._sync_media_buttons()
        self._redraw_view()

    # ======================================================================
    # Opening files and moving through video
    # ======================================================================

    def _open_media(self) -> None:
        path = filedialog.askopenfilename(
            title="Open a photo or video",
            filetypes=[("Photos and videos", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp "
                        + " ".join("*" + e for e in sorted(VIDEO_EXTENSIONS))),
                       ("Videos", " ".join("*" + e for e in sorted(VIDEO_EXTENSIONS))),
                       ("Photos", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp"),
                       ("All files", "*.*")])
        if path:
            self.open_path(Path(path))

    def open_path(self, path: Path) -> None:
        """Open a photo or video (decided by the file extension)."""
        if path.suffix.lower() in VIDEO_EXTENSIONS:
            self._open_video(path)
        else:
            self._open_image(path)

    def _reset_for_new_source(self) -> None:
        """Forget things that belong to the previous file."""
        self.auto_analysis_cancel.set()
        self.auto_levels = None
        self.auto_levels_key = None
        self.auto_curve = None
        self.auto_curve_key = None
        self.region_box = None
        self.region_text.set("None")
        self.object_mask = None
        self.object_mask_frame = None
        self.object_enabled.set(False)
        self.object_range = {"start_frame": 0, "end_frame": None, "fade_frames": 0}
        self._outline_cache = None
        self.preview_images = None
        self.current_frame = 0
        # Mask frame ranges may not fit a new clip; keep them valid.
        for mask in self.masks if self.media_kind == "video" else []:
            start, end = clamp_frame_range(mask["start_frame"], mask["end_frame"],
                                           max(1, self.frame_count))
            mask["start_frame"], mask["end_frame"] = start, end

    def _open_video(self, path: Path) -> None:
        self._pause()
        candidate = cv2.VideoCapture(str(path))
        if not candidate.isOpened():
            messagebox.showerror("Open video", f"Cannot open {path}")
            return
        if self.capture is not None:
            self.capture.release()
        self.capture = candidate
        self.frame_count = max(1, int(candidate.get(cv2.CAP_PROP_FRAME_COUNT)))
        self.fps = candidate.get(cv2.CAP_PROP_FPS) or 30.0
        self.media_kind = "video"
        self.source_path = path
        self._reset_for_new_source()
        self.timeline.configure_clip(self.frame_count)
        self._read_at(0)
        self.set_status(f"Opened video {path.name} | "
                        f"{int(candidate.get(cv2.CAP_PROP_FRAME_WIDTH))} × "
                        f"{int(candidate.get(cv2.CAP_PROP_FRAME_HEIGHT))} | "
                        f"{self.fps:.3f} fps | {self.frame_count:,} frames")
        self._after_open()
        if self.auto_enabled.get():
            self._begin_auto_analysis()

    def _open_image(self, path: Path) -> None:
        image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if image is None:
            messagebox.showerror("Open", f"Cannot open {path}")
            return
        self._pause()
        if self.capture is not None:
            self.capture.release()
            self.capture = None
        self.media_kind = "image"
        self.source_path = path
        self.frame_count = 1
        self.fps = 1.0
        self._reset_for_new_source()
        self.source_frame = image
        h, w = image.shape[:2]
        self.set_status(f"Opened photo {path.name} | {w} × {h}")
        self._after_open()

    def _after_open(self) -> None:
        # Undo history belongs to one file; adjustments themselves are kept
        # so the same correction can be reused on the next photo or clip.
        self.history.reset(self._snapshot())
        self._sync_all()
        self._update_time()
        self._schedule_preview()

    def _read_at(self, index: int) -> None:
        if self.capture is None:
            return
        index = min(max(0, index), max(0, self.frame_count - 1))
        self.capture.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok, frame = self.capture.read()
        if not ok:
            self.set_status(f"Unable to decode frame {index}.")
            return
        self.current_frame = index
        self.source_frame = frame
        self._update_time()
        self._schedule_preview()

    def _seek(self, index: int) -> None:
        if self.media_kind != "video":
            return
        self._pause()
        if self.seek_job:
            self.root.after_cancel(self.seek_job)
        index = min(max(0, index), self.frame_count - 1)
        # Show the new position immediately; decode after a short pause so
        # dragging the scrubber does not queue hundreds of slow seeks.
        self.timeline.set_frame(index)
        self.frame_text.set(str(index))
        self.seek_job = self.root.after(40, lambda: self._read_at(index))

    def _step(self, delta: int) -> None:
        self._seek(self.current_frame + delta)

    def _timeline_seek(self, frame: int) -> None:
        self._seek(frame)

    def _frame_typed(self) -> None:
        if self.media_kind != "video":
            return
        try:
            index = int(float(self.frame_text.get().strip()))
        except ValueError:
            self.frame_text.set(str(self.current_frame))
            return
        if index != self.current_frame:
            self._seek(index)

    def _update_time(self) -> None:
        if self.media_kind != "video":
            return
        self.timeline.set_frame(self.current_frame)
        self.frame_text.set(str(self.current_frame))
        self.frame_total.configure(text=f"/ {max(0, self.frame_count - 1):,}")
        self.time_text.set(f"{format_timecode(self.current_frame, self.fps)} / "
                           f"{format_timecode(max(0, self.frame_count - 1), self.fps)}")

    def _toggle_play(self) -> None:
        if self.capture is None or self.media_kind != "video":
            return
        if self.playing:
            self._pause()
            return
        if self.current_frame >= self.frame_count - 1:
            self._read_at(0)
        self.playing = True
        self.play_button.configure(text="⏸")
        self._play_next()

    def _play_next(self) -> None:
        self.play_job = None
        if not self.playing or self.capture is None or self.media_kind != "video":
            return
        ok, frame = self.capture.read()
        if not ok:
            self._pause()
            return
        self.current_frame += 1
        self.source_frame = frame
        self._update_time()
        self._schedule_preview()
        self.play_job = self.root.after(max(1, round(1000.0 / self.fps)), self._play_next)

    def _pause(self) -> None:
        self.playing = False
        if hasattr(self, "play_button"):
            self.play_button.configure(text="▶")
        if self.play_job:
            self.root.after_cancel(self.play_job)
            self.play_job = None

    def _sync_media_buttons(self) -> None:
        video = self.media_kind == "video"
        if video and not self.timeline_bar.winfo_ismapped():
            self.timeline_bar.pack(side="bottom", fill="x", before=self.canvas)
        elif not video and self.timeline_bar.winfo_ismapped():
            self.timeline_bar.pack_forget()
        if self.exporting:
            self.export_button.configure(text="Cancel export", style="Danger.TButton",
                                         state="normal")
        else:
            label = "⤓  Export MP4" if video else "⤓  Export"
            self.export_button.configure(text=label, style="Accent.TButton",
                                         state="normal" if self.media_kind else "disabled")
        self.analyze_button.configure(
            state="normal" if video and self.auto_enabled.get() else "disabled")
        has_box = self.region_box is not None
        self.region_clear.configure(state="normal" if has_box else "disabled")
        self.region_to_mask.configure(state="normal" if has_box else "disabled")
        if hasattr(self, "history"):  # not yet created while building the window
            self._update_history_buttons()

    # ======================================================================
    # Preview
    # ======================================================================

    def _get_settings(self) -> ColorSettings:
        low = int(round(self.settings["hue_low"]))
        high = int(round(self.settings["hue_high"]))
        if low > high:
            raise ValueError("Blue low cannot be higher than Blue high.")
        remap = self.remap_hex if self.remap_enabled.get() else None
        if remap:
            hex_to_bgr(remap)
        return ColorSettings(
            ring_enabled=self.ring_enabled.get(),
            offset=(self.settings["blue_gain"], self.settings["green_gain"],
                    self.settings["red_gain"]),
            remap_blue=remap,
            blue_range=(low, high),
            **self.ring,
            **{name: self.settings[name] for name, *_ in CONTROL_SPECS[:9]},
        )

    def _schedule_preview(self) -> None:
        """Queue the latest accurate frame without blocking the window."""
        if self.source_frame is None or self.closing:
            return
        self.preview_generation += 1
        if self.preview_job:
            self.root.after_cancel(self.preview_job)
        self.preview_job = self.root.after(35, self._render_preview)

    def _render_preview(self) -> None:
        """Snapshot the frame and corrections for the background worker."""
        self.preview_job = None
        if self.source_frame is None or self.closing:
            return
        try:
            settings = self._get_settings()
            auto = self._get_auto_settings()
            if auto.enabled:
                extra = self._auto_exposure_for_frame(self.source_frame, self.current_frame, auto)
                settings = subject_adjusted_settings(settings, extra)
                ready = (self.media_kind != "video"
                         or self.auto_levels_key == (self.source_path, auto.roi))
                suffix = "" if ready else " (temporary; analysis pending)"
                self.auto_info.set(f"Subject correction: {extra:+.2f} stops{suffix}")
            object_settings = object_settings_for_frame(
                self._object_settings(), self.object_range if self.media_kind == "video" else None,
                self.current_frame)
            masks = validated_masks(self.masks)
        except (ValueError, tk.TclError) as exc:
            self.set_status(f"Settings error: {exc}")
            return
        object_mask = self._object_mask_for_frame(self.current_frame)
        cw, ch = max(200, self.canvas.winfo_width() - 24), max(150, self.canvas.winfo_height() - 24)
        self.preview_pending = (
            self.preview_generation, self.source_frame, settings, object_mask,
            object_settings, masks, self.current_frame if self.media_kind == "video" else None,
            cw, ch)
        self._dispatch_preview()

    def _dispatch_preview(self) -> None:
        """At most one calculation runs, with only the latest frame pending."""
        if self.preview_busy or self.preview_pending is None or self.closing:
            return
        (generation, frame, settings, object_mask, object_settings, masks,
         frame_index, width, height) = self.preview_pending
        self.preview_pending = None
        self.preview_busy = True

        def worker() -> None:
            try:
                original, corrected = prepare_preview_frame(
                    frame, settings, width, height, object_mask=object_mask,
                    object_settings=object_settings, masks=masks, frame_index=frame_index)
                self.events.put(("preview", generation, original, corrected))
            except Exception as exc:  # shown in the status bar
                self.events.put(("preview_error", generation, str(exc)))

        threading.Thread(target=worker, name="Accurate preview worker", daemon=True).start()

    # ======================================================================
    # Reset and presets
    # ======================================================================

    def _reset(self) -> None:
        """Restore neutral values for everything (undo brings them back)."""
        self.settings = {name: default for name, _, _, default, _ in CONTROL_SPECS}
        for name, _, high, _, _ in CONTROL_SPECS:
            self.sliders[name].set_maximum(high)
        self.remap_enabled.set(False)
        self.remap_hex = "FF8800"
        self.calibration_hex = "FFFFFF"
        self.ring_enabled.set(False)
        self.ring = {name: default for name, _, _, _, default in RING_SPECS}
        self.object_values = {name: default for name, _, _, _, default in OBJECT_SPECS}
        self.object_enabled.set(False)
        self.auto_enabled.set(False)
        self.auto_roi = AutoExposureSettings().roi
        for key, value in AUTO_DEFAULTS.items():
            self.auto_numbers[key].set(value)
        self.masks = []
        self.selected_mask_id = None
        self._auto_changed()
        self._sync_all()
        self._schedule_preview()
        self.commit_history()
        self.set_status("All adjustments reset. Undo (Ctrl+Z) brings them back.")

    def _save_preset(self) -> None:
        try:
            settings = self._get_settings()
            auto = self._get_auto_settings()
            masks = validated_masks(self.masks)
        except ValueError as exc:
            messagebox.showerror("Preset", str(exc))
            return
        path = filedialog.asksaveasfilename(defaultextension=".json",
                                            filetypes=[("JSON preset", "*.json")])
        if not path:
            return
        Path(path).write_text(json.dumps({
            "schema": "picvidfix-desktop-preset",
            "version": 2,  # version 2 added masks and frame ranges
            "settings": asdict(settings),
            "calibration_hex": self.calibration_hex,
            "remap_hex": self.remap_hex,
            "auto_exposure": asdict(auto),
            # Only parameters are portable. Object masks are source-dependent
            # and must be selected again for each photo or clip.
            "object_correction": asdict(self._object_settings()),
            "object_frames": dict(self.object_range),
            "masks": masks,
        }, indent=2), encoding="utf-8")
        self.set_status(f"Saved preset: {path}")

    def _load_preset(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("JSON preset", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            self.apply_preset(payload)
            self.set_status(f"Loaded preset: {path}")
        except (OSError, KeyError, TypeError, ValueError) as exc:
            messagebox.showerror("Load preset", f"Invalid preset: {exc}")

    def apply_preset(self, payload: dict) -> None:
        """Apply a preset dictionary. Everything is checked before anything changes."""
        settings = ColorSettings(**payload["settings"])
        if settings.remap_blue:
            hex_to_bgr(settings.remap_blue)
        values = {name: float(getattr(settings, name)) for name, *_ in CONTROL_SPECS[:9]}
        gains = settings.offset or (1.0, 1.0, 1.0)
        values.update(blue_gain=float(gains[0]), green_gain=float(gains[1]),
                      red_gain=float(gains[2]), hue_low=float(settings.blue_range[0]),
                      hue_high=float(settings.blue_range[1]))
        for name, value in values.items():
            validate_number(name, str(value))
        ring = {}
        for name, _, low, high, _ in RING_SPECS:
            value = float(getattr(settings, name))
            if not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f"Invalid saved ring parameter: {name}")
            ring[name] = value
        object_data = ObjectCorrectionSettings(**payload.get("object_correction", {}))
        object_values = {}
        for name, _, low, high, _ in OBJECT_SPECS:
            value = float(getattr(object_data, name))
            if not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f"Invalid saved object correction: {name}")
            object_values[name] = value
        auto = AutoExposureSettings(**payload.get("auto_exposure", {}))
        masks = validated_masks(payload.get("masks", []))
        frames = payload.get("object_frames")
        object_range = dict(self.object_range)
        if isinstance(frames, dict):
            checked = validated_masks([{"shape": "rectangle", **frames}])[0]
            object_range = {k: checked[k] for k in ("start_frame", "end_frame", "fade_frames")}

        # All checks passed: apply.
        self.settings.update(values)
        self.remap_enabled.set(bool(settings.remap_blue))
        self.remap_hex = (settings.remap_blue or payload.get("remap_hex", "FF8800")).upper()
        self.calibration_hex = str(payload.get("calibration_hex", "FFFFFF")).upper()
        self.ring_enabled.set(settings.ring_enabled)
        self.ring = ring
        self.object_values = object_values
        self.object_range = object_range
        # Re-enable only when a mask already belongs to this source.
        self.object_enabled.set(bool(object_data.enabled and self.object_mask is not None))
        self.auto_enabled.set(auto.enabled)
        self.auto_roi = tuple(auto.roi)
        for name in self.auto_numbers:
            self.auto_numbers[name].set(f"{getattr(auto, name):g}")
        self.auto_levels = None
        self.auto_levels_key = None
        self.masks = masks
        self.selected_mask_id = masks[-1]["id"] if masks else None
        self._auto_changed()
        self._sync_all()
        self._schedule_preview()
        self.commit_history()

    # ======================================================================
    # Export
    # ======================================================================

    def _export_clicked(self) -> None:
        if self.exporting:
            self._cancel_export()
        elif self.media_kind == "image":
            self._save_image()
        elif self.media_kind == "video":
            self._start_export()

    def _save_image(self) -> None:
        if self.media_kind != "image" or self.source_path is None:
            return
        try:
            settings = self._get_settings()
            auto = self._get_auto_settings()
            masks = validated_masks(self.masks)
        except ValueError as exc:
            messagebox.showerror("Export", str(exc))
            return
        suffix = self.source_path.suffix or ".png"
        path = filedialog.asksaveasfilename(
            title="Save corrected photo", initialfile=f"{self.source_path.stem}_picvidfix{suffix}",
            defaultextension=suffix,
            filetypes=[("PNG image", "*.png"), ("JPEG image", "*.jpg *.jpeg"),
                       ("TIFF image", "*.tif *.tiff"), ("Bitmap image", "*.bmp"),
                       ("WebP image", "*.webp"), ("All files", "*.*")])
        if not path:
            return
        destination = Path(path)
        if destination.resolve() == self.source_path.resolve():
            messagebox.showerror("Export", "Choose a different file name: the original is "
                                           "never overwritten.")
            return
        try:
            save_corrected_image(
                self.source_path, destination, settings, auto,
                object_mask=self._object_mask_for_frame(self.current_frame),
                object_settings=self._object_settings(), masks=masks)
        except Exception as exc:  # shown to the user
            messagebox.showerror("Export", str(exc))
            return
        self.set_status(f"Saved: {destination}")

    def _start_export(self) -> None:
        if self.exporting or self.source_path is None or self.media_kind != "video":
            return
        try:
            settings = self._get_settings()
            auto = self._get_auto_settings()
            masks = validated_masks(self.masks)
            object_settings = self._object_settings()
        except ValueError as exc:
            messagebox.showerror("Export", str(exc))
            return
        mask_for_export = None
        if self.object_mask is not None and object_settings.enabled:
            r = self.object_range
            if r["end_frame"] is None or r["end_frame"] > r["start_frame"]:
                where = describe_frame_range(r["start_frame"], r["end_frame"], self.frame_count - 1)
                if not messagebox.askyesno(
                        "Object correction over several frames",
                        f"The object correction applies to: {where}.\n\nIts outline stays in "
                        "the SAME position on every frame and does NOT follow a moving "
                        "subject. Continue?"):
                    return
            mask_for_export = self.object_mask.copy()
        if not shutil.which("ffmpeg"):
            messagebox.showerror("FFmpeg required",
                                 "Install FFmpeg and add it to your system PATH to export MP4.")
            return
        path = filedialog.asksaveasfilename(
            title="Export corrected MP4", initialfile=f"{self.source_path.stem}_picvidfix.mp4",
            defaultextension=".mp4", filetypes=[("MP4 video", "*.mp4")])
        if not path:
            return
        destination = Path(path)
        source = self.source_path
        if destination.resolve() == source.resolve():
            messagebox.showerror("Export", "Choose a different file name: the original is "
                                           "never overwritten.")
            return

        self._pause()
        self.cancel_event.clear()
        readings = (list(self.auto_levels) if auto.enabled and self.auto_levels is not None
                    and self.auto_levels_key == (source, auto.roi) else None)
        object_range = dict(self.object_range)
        self.exporting = True
        self.export_started_at = time.monotonic()
        self.export_last_update_at = self.export_started_at
        self.export_stage = "Starting export"
        self.export_progress = ""
        self.progress_bar.configure(value=0)
        self.set_status("Starting export. You can keep using the window…")
        self._sync_media_buttons()

        def worker() -> None:
            try:
                export_video(
                    source, destination, settings, self.cancel_event,
                    lambda done, total: self.events.put(("progress", done, total)),
                    lambda stage: self.events.put(("stage", stage)),
                    auto=auto, precomputed_levels=readings,
                    object_mask=mask_for_export, object_settings=object_settings,
                    object_range=object_range, masks=masks)
                self.events.put(("success", str(destination)))
            except InterruptedError:
                self.events.put(("canceled",))
            except Exception as exc:  # shown to the user
                self.events.put(("error", str(exc)))

        self.export_thread = threading.Thread(target=worker, daemon=True)
        self.export_thread.start()

    def _cancel_export(self) -> None:
        if not self.exporting:
            return
        self.cancel_event.set()
        self.export_button.configure(state="disabled")
        self.export_stage = "Canceling export"
        self.set_status("Canceling export and cleaning up temporary files…")

    # ======================================================================
    # Messages from background threads
    # ======================================================================

    def _poll_events(self) -> None:
        try:
            for _ in range(100):
                event = self.events.get_nowait()
                self._handle_event(event)
        except queue.Empty:
            pass
        if self.exporting:
            elapsed = int(time.monotonic() - self.export_started_at)
            details = f" | {self.export_progress}" if self.export_progress else ""
            quiet = time.monotonic() - self.export_last_update_at >= 3
            self.set_status(f"{self.export_stage}{details} | {elapsed}s"
                            + (" | still working…" if quiet else ""))
        if not self.closing:
            self.root.after(150, self._poll_events)

    def _handle_event(self, event: tuple) -> None:
        kind = event[0]
        if kind in ("progress", "stage", "success", "canceled", "error"):
            self.export_last_update_at = time.monotonic()
        if kind in ("preview", "preview_error"):
            self.preview_busy = False
            # While playing, processing may be slower than the frame rate:
            # show the latest finished frame rather than nothing at all.
            current = event[1] == self.preview_generation
            if current or (self.playing and kind == "preview"):
                if kind == "preview":
                    self.preview_images = (event[2], event[3])
                    self._redraw_view()
                else:
                    self.set_status(f"Preview error: {event[2]}")
            self._dispatch_preview()
        elif kind == "progress":
            _, count, total = event
            if total > 0:
                if self.export_stage.startswith("Analyzing"):
                    value = min(15, 15 * count / total)
                else:
                    value = min(90, 15 + 75 * count / total)
                self.progress_bar.configure(value=value)
            self.export_progress = f"Frame {count:,} / {total:,}" if total > 0 else f"Frame {count:,}"
        elif kind == "stage":
            self.export_stage = event[1]
            self.export_progress = ""
            if self.export_stage.startswith("Muxing"):
                self.progress_bar.configure(value=90)
        elif kind == "auto_scan":
            _, token, count, total = event
            if token == self.auto_analysis_token:
                self.auto_info.set(f"Analyzing subject: frame {count:,} / {total:,}")
        elif kind == "auto_done":
            _, token, source, roi, levels = event
            if token == self.auto_analysis_token:
                self.auto_levels = levels
                self.auto_levels_key = (source, roi)
                self.auto_curve = None
                self.auto_curve_key = None
                self.auto_analyzing = False
                self.auto_pending_key = None
                self.auto_info.set("Subject lighting scan complete.")
                self._schedule_preview()
        elif kind == "auto_error":
            _, token, error = event
            if token == self.auto_analysis_token:
                self.auto_analyzing = False
                self.auto_pending_key = None
                self.auto_info.set(f"Lighting scan failed: {error}")
        elif kind == "auto_stopped":
            if event[1] == self.auto_analysis_token:
                self.auto_analyzing = False
                self.auto_pending_key = None
        else:
            self.exporting = False
            self._sync_media_buttons()
            if kind == "success":
                self.progress_bar.configure(value=100)
                self.set_status(f"Exported: {event[1]}")
                messagebox.showinfo("Export complete", event[1])
            elif kind == "canceled":
                self.progress_bar.configure(value=0)
                self.set_status("Export canceled. Temporary files removed.")
            elif kind == "error":
                self.set_status("Export failed. See the error message.")
                messagebox.showerror("Export failed", event[1])

    def _close(self) -> None:
        if self.exporting:
            if not messagebox.askyesno("Export in progress", "Cancel the export and close?"):
                return
            self._cancel_export()
        self.closing = True
        self._pause()
        self.auto_analysis_cancel.set()
        if self.capture is not None:
            self.capture.release()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    VideoColorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
