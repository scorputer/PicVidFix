"""Video export with masks and frame ranges, plus a desktop window smoke test.

The export tests need FFmpeg on the PATH (GitHub's Ubuntu runners have it)
and are skipped otherwise. The window test needs a display; CI provides
one with xvfb-run, and it is skipped when no display is available.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

import cv2
import numpy as np

from color_pipeline import AutoExposureSettings, ColorSettings
from mask_engine import create_mask
from object_mask import ObjectCorrectionSettings
from video_color_gui import export_video, object_settings_for_frame

FFMPEG = shutil.which("ffmpeg")
FRAMES = 12


def make_clip(path: Path) -> None:
    """A plain gray 64×48 clip of 12 frames (easy to measure after encoding)."""
    subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", f"color=c=0x606060:s=64x48:r=12:d={FRAMES / 12}",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)


def read_frames(path: Path) -> list[np.ndarray]:
    capture = cv2.VideoCapture(str(path))
    frames = []
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        frames.append(frame)
    capture.release()
    return frames


class ObjectFrameRangeTests(unittest.TestCase):
    settings = ObjectCorrectionSettings(enabled=True, exposure_ev=1.0, strength=1.0)

    def test_photos_and_missing_ranges_use_full_settings(self):
        self.assertIs(object_settings_for_frame(self.settings, None, 5), self.settings)
        self.assertIs(object_settings_for_frame(self.settings, {"start_frame": 9}, None),
                      self.settings)

    def test_outside_the_range_there_is_no_object_correction(self):
        frames = {"start_frame": 3, "end_frame": 5, "fade_frames": 0}
        self.assertIsNone(object_settings_for_frame(self.settings, frames, 2))
        self.assertIs(object_settings_for_frame(self.settings, frames, 4), self.settings)

    def test_fades_reduce_the_strength(self):
        frames = {"start_frame": 0, "end_frame": None, "fade_frames": 3}
        faded = object_settings_for_frame(self.settings, frames, 0)
        self.assertAlmostEqual(faded.strength, 0.25)


@unittest.skipUnless(FFMPEG, "FFmpeg is not installed")
class VideoExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.source = Path(self.folder.name) / "source.mp4"
        self.output = Path(self.folder.name) / "output.mp4"
        make_clip(self.source)

    def tearDown(self) -> None:
        self.folder.cleanup()

    def export(self, **options) -> list[np.ndarray]:
        export_video(self.source, self.output, ColorSettings(), threading.Event(),
                     lambda _done, _total: None, **options)
        return read_frames(self.output)

    def test_mask_applies_only_inside_its_frame_range(self):
        mask = {**create_mask("rectangle", "m1"), "exposure": 1.0,
                "start_frame": 4, "end_frame": 7, "feather": 0.0}
        frames = self.export(masks=[mask])
        self.assertEqual(len(frames), FRAMES)
        source = read_frames(self.source)
        center = lambda frame: float(frame[24, 32].mean())  # noqa: E731
        corner = lambda frame: float(frame[2, 2].mean())  # noqa: E731
        for index, frame in enumerate(frames):
            with self.subTest(frame=index):
                original = center(source[index])
                if 4 <= index <= 7:
                    self.assertGreater(center(frame), original + 30)
                else:
                    self.assertAlmostEqual(center(frame), original, delta=6)
                # Outside the mask's area nothing changes on any frame.
                self.assertAlmostEqual(corner(frame), corner(source[index]), delta=6)

    def test_object_correction_follows_its_frame_range(self):
        object_mask = np.zeros((48, 64), np.uint8)
        object_mask[12:36, 16:48] = 255
        frames = self.export(
            object_mask=object_mask,
            object_settings=ObjectCorrectionSettings(enabled=True, exposure_ev=1.0),
            object_range={"start_frame": 0, "end_frame": 2, "fade_frames": 0})
        self.assertGreater(frames[1][24, 32].mean(), frames[6][24, 32].mean() + 30)

    def test_subject_exposure_export_without_prior_analysis(self):
        # Regression: this path used an undefined name and always crashed.
        auto = AutoExposureSettings(enabled=True, target=200.0)
        frames = self.export(auto=auto)
        self.assertEqual(len(frames), FRAMES)

    def test_standalone_edition_subject_exposure_export(self):
        # The archived v1.5 single-file edition had the same crash.
        import HueSatVal_v1_5_standalone as standalone

        standalone.export_video(
            self.source, self.output, standalone.ColorSettings(), threading.Event(),
            lambda _done, _total: None,
            auto=standalone.AutoExposureSettings(enabled=True, target=200.0))
        self.assertEqual(len(read_frames(self.output)), FRAMES)


class DesktopWindowTests(unittest.TestCase):
    """Open the real window, edit, undo and redo (skipped without a display)."""

    def setUp(self) -> None:
        import tkinter as tk

        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No display available: {exc}")
        self.root.withdraw()
        import video_color_gui

        self.app = video_color_gui.VideoColorApp(self.root)
        self.folder = tempfile.TemporaryDirectory()
        self.photo = Path(self.folder.name) / "photo.png"
        cv2.imwrite(str(self.photo), np.full((60, 80, 3), 100, np.uint8))

    def tearDown(self) -> None:
        if hasattr(self, "app"):
            self.app._close()
            self.folder.cleanup()

    def pump(self) -> None:
        for _ in range(5):
            self.root.update()

    def test_open_mask_undo_redo_and_presets(self):
        app = self.app
        app.open_path(self.photo)
        self.pump()
        self.assertEqual(app.media_kind, "image")
        self.assertFalse(app.history.can_undo)

        app._add_mask("ellipse")
        app.mask_sliders["exposure"].set(1.0)
        app.mask_sliders["exposure"].on_change(1.0)
        app.commit_history()
        self.assertEqual(app.masks[0]["exposure"], 1.0)

        app.undo()
        self.assertEqual(app.masks[0]["exposure"], 0.0)
        app.undo()
        self.assertEqual(app.masks, [])
        app.redo()
        app.redo()
        self.assertEqual(app.masks[0]["exposure"], 1.0)
        self.assertEqual(app.mask_sliders["exposure"].get(), 1.0)

        # A box from the inspector becomes a rectangle mask.
        app._store_region_box((10, 10, 20, 20))
        app._region_to_mask()
        self.assertEqual(app.masks[-1]["shape"], "rectangle")
        self.assertEqual(app.active_tab, "masks")

        # Presets carry masks and are applied in one undoable step.
        app.apply_preset({"settings": {"exposure": 0.5},
                          "masks": [{"shape": "linear", "exposure": -1.0}]})
        self.assertEqual(app.settings["exposure"], 0.5)
        self.assertEqual([m["shape"] for m in app.masks], ["linear"])
        app.undo()
        self.assertEqual(len(app.masks), 2)
        self.pump()


if __name__ == "__main__":
    unittest.main()
