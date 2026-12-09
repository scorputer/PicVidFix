"""Desktop interface logic, undo history and version bookkeeping.

These run without opening a window (see test_desktop_gui.py for that).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from desktop_logic import (
    COMPARE_AFTER,
    COMPARE_SPLIT,
    DRAG_MASK,
    DRAG_NONE,
    DRAG_SPLIT,
    DRAG_TOOL,
    ValueFormat,
    choose_drag_action,
    clamp_frame_range,
    fit_rect,
    format_timecode,
    format_value,
    frame_from_timeline,
    parse_number,
    rect_from_drag,
    split_from_pointer,
    timeline_x,
    to_fraction,
    to_image_pixel,
    to_screen,
)
from edit_history import History

ROOT = Path(__file__).resolve().parents[1]


class FormatTests(unittest.TestCase):
    def test_units_signs_and_scale(self):
        self.assertEqual(format_value(0.35, ValueFormat(2, True, "EV")), "+0.35 EV")
        self.assertEqual(format_value(-2.5, ValueFormat(1, True, "°")), "−2.5°")
        self.assertEqual(format_value(1.2, ValueFormat(2, False, "×")), "1.20×")
        self.assertEqual(format_value(0.35, ValueFormat(0, False, "%", 100)), "35%")

    def test_values_rounding_to_zero_have_no_sign(self):
        self.assertEqual(format_value(-0.001, ValueFormat(2, True)), "0.00")

    def test_parse_typed_numbers(self):
        self.assertEqual(parse_number("1,5", -3, 3), 1.5)
        self.assertEqual(parse_number("−2", -3, 3), -2.0)
        self.assertEqual(parse_number("+0.30 EV", -3, 3), 0.3)
        self.assertEqual(parse_number("35%", 0, 100), 35.0)
        self.assertEqual(parse_number("99", -3, 3), 3.0)  # clamped
        for bad in ("", "abc", "inf"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_number(bad, -3, 3)


class ViewerTests(unittest.TestCase):
    def test_fit_centers_and_keeps_aspect_ratio(self):
        rect = fit_rect(2000, 1000, 1000, 1000)
        self.assertEqual((rect.width, rect.height), (1000, 500))
        self.assertEqual((rect.x, rect.y), (0, 250))

    def test_small_images_are_not_enlarged_unless_asked(self):
        self.assertEqual(fit_rect(100, 50, 1000, 1000).width, 100)
        self.assertEqual(fit_rect(100, 50, 1000, 1000, upscale=True).width, 1000)

    def test_screen_and_picture_coordinates_round_trip(self):
        rect = fit_rect(400, 200, 800, 800, padding=10)
        fx, fy = to_fraction(rect, *to_screen(rect, 0.25, 0.75))
        self.assertAlmostEqual(fx, 0.25)
        self.assertAlmostEqual(fy, 0.75)
        self.assertEqual(to_image_pixel(rect, *to_screen(rect, 0.5, 0.5), 400, 200), (200, 100))
        self.assertIsNone(to_image_pixel(rect, 0, 0, 400, 200))

    def test_split_from_pointer_is_clamped(self):
        rect = fit_rect(100, 100, 100, 100)
        self.assertEqual(split_from_pointer(rect, 25), 25.0)
        self.assertEqual(split_from_pointer(rect, -50), 0.0)
        self.assertEqual(split_from_pointer(rect, 500), 100.0)

    def test_drag_priority(self):
        both = dict(on_mask_handle=True, compare_mode=COMPARE_SPLIT)
        self.assertEqual(choose_drag_action(tool_active=True, **both), DRAG_TOOL)
        self.assertEqual(choose_drag_action(tool_active=False, **both), DRAG_MASK)
        self.assertEqual(choose_drag_action(tool_active=False, on_mask_handle=False,
                                            compare_mode=COMPARE_SPLIT), DRAG_SPLIT)
        self.assertEqual(choose_drag_action(tool_active=False, on_mask_handle=False,
                                            compare_mode=COMPARE_AFTER), DRAG_NONE)

    def test_rect_from_drag_orders_corners(self):
        self.assertEqual(rect_from_drag((0.8, 0.2), (0.1, 0.6)), (0.1, 0.2, 0.8, 0.6))


class TimelineTests(unittest.TestCase):
    def test_frame_and_position_round_trip(self):
        for frame in (0, 37, 99):
            x = timeline_x(frame, 10, 500, 100)
            self.assertEqual(frame_from_timeline(x, 10, 500, 100), frame)
        self.assertEqual(frame_from_timeline(-100, 10, 500, 100), 0)
        self.assertEqual(frame_from_timeline(9999, 10, 500, 100), 99)
        self.assertEqual(frame_from_timeline(50, 10, 500, 1), 0)

    def test_timecode(self):
        self.assertEqual(format_timecode(0, 30), "00:00.00")
        self.assertEqual(format_timecode(45, 30), "00:01.15")
        self.assertEqual(format_timecode(30 * 75 + 2, 30), "01:15.02")

    def test_frame_ranges_are_kept_inside_the_clip(self):
        self.assertEqual(clamp_frame_range(-5, 20, 100), (0, 20))
        self.assertEqual(clamp_frame_range(30, 10, 100), (10, 30))  # swapped
        self.assertEqual(clamp_frame_range(10, 99, 100), (10, None))  # last frame = "end"
        self.assertEqual(clamp_frame_range(500, None, 100), (99, None))


class HistoryTests(unittest.TestCase):
    def test_undo_redo_and_branching(self):
        history = History({"v": 0})
        self.assertFalse(history.can_undo)
        history.commit({"v": 1})
        history.commit({"v": 2})
        self.assertEqual(history.undo(), {"v": 1})
        self.assertEqual(history.redo(), {"v": 2})
        history.undo()
        history.commit({"v": 3})  # a new edit discards the redo step
        self.assertFalse(history.can_redo)
        self.assertEqual(history.undo(), {"v": 1})

    def test_duplicates_are_ignored(self):
        history = History("a")
        self.assertTrue(history.commit("b"))
        self.assertFalse(history.commit("b"))
        self.assertEqual(history.undo(), "a")
        self.assertIsNone(history.undo())

    def test_limit_forgets_the_oldest(self):
        history = History(0, limit=3)
        for value in range(1, 6):
            history.commit(value)
        self.assertEqual(history.undo(), 4)
        self.assertEqual(history.undo(), 3)
        self.assertIsNone(history.undo())

    def test_reset(self):
        history = History(1)
        history.commit(2)
        history.reset(9)
        self.assertEqual(history.current, 9)
        self.assertFalse(history.can_undo)


class VersionTests(unittest.TestCase):
    """The desktop version appears in several places; keep them in step."""

    def test_readme_and_changelog_match_the_app(self):
        source = (ROOT / "video_color_gui.py").read_text(encoding="utf-8")
        version = re.search(r'^DESKTOP_VERSION = "(\d+\.\d+)"', source, re.M).group(1)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"| **Desktop v{version}** |", readme)
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        newest = re.search(r"^## Desktop v(\d+\.\d+)", changelog, re.M).group(1)
        self.assertEqual(newest, version)


if __name__ == "__main__":
    unittest.main()
