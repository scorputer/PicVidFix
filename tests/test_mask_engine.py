"""Shape masks and frame ranges for the desktop app (mask_engine.py).

Generated images keep the tests fast and independent of sample photos.
"""

from __future__ import annotations

import unittest

import numpy as np

from mask_engine import (
    MASK_CONTROL_DEFAULTS,
    MAX_MASKS,
    apply_masks,
    create_mask,
    describe_frame_range,
    frame_factor,
    is_mask_neutral,
    mask_handles,
    mask_weight,
    mask_weight_map,
    move_mask_handle,
    validated_mask,
    validated_masks,
)

GRAY = np.full((100, 200, 3), 100, np.uint8)


def brighter(**changes) -> dict:
    """An enabled mask that adds exposure, with optional overrides."""
    return {**create_mask(changes.pop("shape", "rectangle"), "m1"), "exposure": 1.0, **changes}


class WeightTests(unittest.TestCase):
    def test_rectangle_is_full_inside_and_zero_outside(self):
        mask = create_mask("rectangle")
        self.assertEqual(mask_weight(mask, 0.5, 0.5, 200, 100), 1.0)
        self.assertEqual(mask_weight(mask, 0.02, 0.5, 200, 100), 0.0)

    def test_feather_softens_the_edge_only(self):
        mask = {**create_mask("rectangle"), "feather": 0.5}
        # Halfway into the feather band the weight is between 0 and 1.
        edge = mask_weight(mask, 0.5 - 0.225 + 0.02, 0.5, 200, 100)
        self.assertGreater(edge, 0.0)
        self.assertLess(edge, 1.0)
        self.assertEqual(mask_weight(mask, 0.5, 0.5, 200, 100), 1.0)

    def test_zero_feather_gives_a_hard_edge(self):
        mask = {**create_mask("rectangle"), "feather": 0.0}
        self.assertEqual(mask_weight(mask, 0.29, 0.5, 200, 100), 1.0)
        self.assertEqual(mask_weight(mask, 0.26, 0.5, 200, 100), 0.0)

    def test_ellipse_corners_are_outside(self):
        mask = create_mask("ellipse")
        self.assertEqual(mask_weight(mask, 0.5, 0.5, 200, 100), 1.0)
        # The bounding box corner of an ellipse is outside the ellipse.
        self.assertEqual(mask_weight(mask, 0.5 + 0.22, 0.5 + 0.22, 200, 100), 0.0)

    def test_linear_fades_from_full_to_fade_handle(self):
        mask = create_mask("linear")  # full at y=0.9, fade at y=0.45
        self.assertAlmostEqual(mask_weight(mask, 0.5, 0.99, 200, 100), 1.0)
        self.assertEqual(mask_weight(mask, 0.5, 0.1, 200, 100), 0.0)
        middle = mask_weight(mask, 0.5, 0.675, 200, 100)
        self.assertAlmostEqual(middle, 0.5, delta=0.05)

    def test_invert_and_amount(self):
        mask = {**create_mask("rectangle"), "invert": True, "amount": 0.5}
        self.assertEqual(mask_weight(mask, 0.5, 0.5, 200, 100), 0.0)
        self.assertEqual(mask_weight(mask, 0.02, 0.02, 200, 100), 0.5)

    def test_weight_map_is_cached_and_read_only(self):
        mask = create_mask("ellipse")
        first = mask_weight_map(mask, 64, 32)
        self.assertIs(first, mask_weight_map(dict(mask), 64, 32))
        self.assertEqual(first.shape, (32, 64))
        with self.assertRaises(ValueError):
            first[0, 0] = 1


class ApplyTests(unittest.TestCase):
    def test_neutral_masks_change_nothing(self):
        self.assertIs(apply_masks(GRAY, [create_mask("ellipse")]), GRAY)
        self.assertTrue(is_mask_neutral(create_mask("ellipse")))

    def test_exposure_brightens_inside_only_and_keeps_source(self):
        source = GRAY.copy()
        result = apply_masks(source, [brighter()])
        self.assertGreater(result[50, 100, 0], 150)
        self.assertEqual(result[5, 5, 0], 100)
        np.testing.assert_array_equal(source, GRAY)  # never modified

    def test_disabled_mask_is_skipped(self):
        result = apply_masks(GRAY, [brighter(enabled=False)])
        np.testing.assert_array_equal(result, GRAY)

    def test_warmth_adds_red_and_removes_blue(self):
        result = apply_masks(GRAY, [brighter(exposure=0.0, temperature=1.0)])
        blue, green, red = (int(v) for v in result[50, 100])
        self.assertGreater(red, green)
        self.assertLess(blue, green)

    def test_alpha_channel_is_preserved(self):
        rgba = np.dstack([GRAY, np.full((100, 200), 77, np.uint8)])
        result = apply_masks(rgba, [brighter()])
        self.assertEqual(result.shape, rgba.shape)
        self.assertTrue((result[:, :, 3] == 77).all())

    def test_grayscale_images_work(self):
        result = apply_masks(GRAY[:, :, 0].copy(), [brighter()])
        self.assertEqual(result.ndim, 2)
        self.assertGreater(result[50, 100], 150)


class FrameRangeTests(unittest.TestCase):
    def test_photos_always_get_the_full_effect(self):
        self.assertEqual(frame_factor({"start_frame": 50, "end_frame": 60}, None), 1.0)

    def test_outside_the_range_does_nothing(self):
        mask = brighter(start_frame=10, end_frame=20)
        np.testing.assert_array_equal(apply_masks(GRAY, [mask], frame_index=9), GRAY)
        np.testing.assert_array_equal(apply_masks(GRAY, [mask], frame_index=21), GRAY)
        self.assertGreater(apply_masks(GRAY, [mask], frame_index=15)[50, 100, 0], 150)

    def test_open_ended_range_runs_to_the_end(self):
        mask = {"start_frame": 10, "end_frame": None, "fade_frames": 0}
        self.assertEqual(frame_factor(mask, 9), 0.0)
        self.assertEqual(frame_factor(mask, 10_000), 1.0)

    def test_fade_in_and_out(self):
        mask = {"start_frame": 10, "end_frame": 20, "fade_frames": 2}
        self.assertEqual(frame_factor(mask, 9), 0.0)
        self.assertAlmostEqual(frame_factor(mask, 10), 1 / 3)
        self.assertAlmostEqual(frame_factor(mask, 11), 2 / 3)
        self.assertAlmostEqual(frame_factor(mask, 12), 1.0)
        self.assertAlmostEqual(frame_factor(mask, 19), 2 / 3)
        self.assertAlmostEqual(frame_factor(mask, 20), 1 / 3)
        self.assertEqual(frame_factor(mask, 21), 0.0)

    def test_fading_frames_get_a_partial_effect(self):
        mask = brighter(start_frame=10, end_frame=20, fade_frames=2)
        partial = int(apply_masks(GRAY, [mask], frame_index=10)[50, 100, 0])
        full = int(apply_masks(GRAY, [mask], frame_index=15)[50, 100, 0])
        self.assertLess(100, partial)
        self.assertLess(partial, full)

    def test_descriptions(self):
        self.assertEqual(describe_frame_range(0, None), "Whole clip")
        self.assertEqual(describe_frame_range(0, 99, last_frame=99), "Whole clip")
        self.assertEqual(describe_frame_range(5, 5), "Frame 5 only")
        self.assertEqual(describe_frame_range(5, None), "Frame 5 to the end")
        self.assertEqual(describe_frame_range(5, 9), "Frames 5–9")


class ValidationTests(unittest.TestCase):
    def test_missing_values_get_defaults(self):
        mask = validated_mask({"shape": "ellipse", "id": "a"})
        self.assertEqual(mask["feather"], MASK_CONTROL_DEFAULTS["feather"])
        self.assertEqual((mask["start_frame"], mask["end_frame"]), (0, None))

    def test_web_presets_without_frame_ranges_are_accepted(self):
        web_mask = {"id": "m1", "shape": "linear", "enabled": True, "invert": False,
                    "x1": 0.5, "y1": 0.9, "x2": 0.5, "y2": 0.4, "exposure": -0.5}
        self.assertEqual(validated_mask(web_mask)["exposure"], -0.5)

    def test_bad_values_are_rejected(self):
        for bad in ({"shape": "star"}, {"shape": "ellipse", "x": 2},
                    {"shape": "ellipse", "exposure": "lots"},
                    {"shape": "ellipse", "start_frame": 1.5},
                    {"shape": "ellipse", "start_frame": 10, "end_frame": 5}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validated_mask(bad)

    def test_list_limits_and_unique_ids(self):
        masks = validated_masks([{"shape": "ellipse", "id": "x"}] * 3)
        self.assertEqual(len({m["id"] for m in masks}), 3)
        with self.assertRaises(ValueError):
            validated_masks([{"shape": "ellipse"}] * (MAX_MASKS + 1))


class HandleTests(unittest.TestCase):
    def test_center_moves_and_corner_resizes(self):
        mask = create_mask("rectangle")
        moved = move_mask_handle(mask, "center", 0.2, 0.3)
        self.assertEqual((moved["x"], moved["y"]), (0.2, 0.3))
        self.assertEqual(mask["x"], 0.5)  # original untouched
        resized = move_mask_handle(mask, "corner", 0.7, 0.6)
        self.assertAlmostEqual(resized["width"], 0.4)
        self.assertAlmostEqual(resized["height"], 0.2)

    def test_linear_handles(self):
        mask = create_mask("linear")
        self.assertEqual([h[0] for h in mask_handles(mask)], ["full", "fade"])
        moved = move_mask_handle(mask, "fade", 1.5, -1)  # clamped to the picture
        self.assertEqual((moved["x2"], moved["y2"]), (1.0, 0.0))

    def test_unknown_handle(self):
        with self.assertRaises(ValueError):
            move_mask_handle(create_mask("ellipse"), "nose", 0, 0)


if __name__ == "__main__":
    unittest.main()
