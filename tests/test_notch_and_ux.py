import unittest

from wilsung_ai.ui.notch_logic import (
    DOCK_BREAKAWAY_THRESHOLD,
    DOCK_SNAP_THRESHOLD,
    compute_directional_wave_rect,
    compute_docked_position,
    compute_notch_dodge_target,
    detect_snap_edge,
    format_taskbar_title,
    should_undock_from_edge,
)


class TestNotchAndUx(unittest.TestCase):
    def test_detect_snap_edge_top_left_right_and_floating(self) -> None:
        sl, st, sr, sb = 0, 0, 1920, 1040

        self.assertEqual(
            detect_snap_edge(800, 5, 940, 65, sl, st, sr, sb, DOCK_SNAP_THRESHOLD),
            "top",
        )
        self.assertEqual(
            detect_snap_edge(6, 400, 146, 460, sl, st, sr, sb, DOCK_SNAP_THRESHOLD),
            "left",
        )
        self.assertEqual(
            detect_snap_edge(1772, 400, 1912, 460, sl, st, sr, sb, DOCK_SNAP_THRESHOLD),
            "right",
        )
        self.assertIsNone(
            detect_snap_edge(600, 300, 740, 360, sl, st, sr, sb, DOCK_SNAP_THRESHOLD)
        )

    def test_compute_docked_position_clamps_strictly_along_edge(self) -> None:
        sl, st, sr, sb = 0, 0, 1920, 1040

        tx, ty = compute_docked_position("top", 160, 54, sl, st, sr, sb, -50, 220)
        self.assertEqual((tx, ty), (0, 0))
        tx2, ty2 = compute_docked_position("top", 160, 54, sl, st, sr, sb, 2500, 100)
        self.assertEqual((tx2, ty2), (1760, 0))

        lx, ly = compute_docked_position("left", 56, 150, sl, st, sr, sb, 300, 500)
        self.assertEqual((lx, ly), (0, 500))

        rx, ry = compute_docked_position("right", 56, 150, sl, st, sr, sb, 1200, 999)
        self.assertEqual((rx, ry), (1864, 890))

    def test_pull_to_undock_breakaway_threshold(self) -> None:
        sl, st, sr, sb = 0, 0, 1920, 1040
        th = DOCK_BREAKAWAY_THRESHOLD

        self.assertFalse(should_undock_from_edge("top", 500, 20, sl, st, sr, sb, th))
        self.assertTrue(should_undock_from_edge("top", 500, th + 10, sl, st, sr, sb, th))

        self.assertFalse(should_undock_from_edge("left", 30, 500, sl, st, sr, sb, th))
        self.assertTrue(should_undock_from_edge("left", th + 10, 500, sl, st, sr, sb, th))

        self.assertFalse(should_undock_from_edge("right", 1900, 500, sl, st, sr, sb, th))
        self.assertTrue(should_undock_from_edge("right", sr - th - 10, 500, sl, st, sr, sb, th))

    def test_notch_dodge_destinations(self) -> None:
        sl, st, sr, sb = 0, 0, 1920, 1040

        edge1, x1, y1 = compute_notch_dodge_target("right", 1864, 320, 56, 150, sl, st, sr, sb)
        self.assertEqual(edge1, "left")
        self.assertEqual(x1, 0)
        self.assertEqual(y1, 320)

        edge2, x2, y2 = compute_notch_dodge_target("left", 0, 410, 56, 150, sl, st, sr, sb)
        self.assertEqual(edge2, "right")
        self.assertEqual(x2, 1920 - 56)
        self.assertEqual(y2, 410)

        edge3, x3, y3 = compute_notch_dodge_target("top", 880, 0, 56, 150, sl, st, sr, sb)
        self.assertEqual(edge3, "right")
        self.assertEqual(x3, 1920 - 56)
        self.assertEqual(y3, (1040 - 150) // 2)

    def test_directional_wave_rect_radiates_inward_only(self) -> None:
        wl, wt, wr, wb = compute_directional_wave_rect(16.0, 0.0, 156.0, 44.0, 10.0, "top")
        self.assertEqual(wt, 0.0)
        self.assertEqual(wb, 54.0)
        self.assertLess(wl, 16.0)
        self.assertGreater(wr, 156.0)

        wl2, wt2, wr2, wb2 = compute_directional_wave_rect(16.0, 16.0, 60.0, 150.0, 10.0, "right")
        self.assertEqual(wr2, 60.0)
        self.assertEqual(wl2, 6.0)

        wl3, wt3, wr3, wb3 = compute_directional_wave_rect(0.0, 16.0, 44.0, 150.0, 10.0, "left")
        self.assertEqual(wl3, 0.0)
        self.assertEqual(wr3, 54.0)

        wl4, wt4, wr4, wb4 = compute_directional_wave_rect(15.0, 15.0, 155.0, 65.0, 10.0, None)
        self.assertEqual((wl4, wt4, wr4, wb4), (5.0, 5.0, 165.0, 75.0))

    def test_taskbar_title_is_concise_and_clean(self) -> None:
        fresh = format_taskbar_title(118, "↗", False, "mg/dL", "Wilsung AI")
        self.assertEqual(fresh, "118 ↗ mg/dL")
        self.assertLessEqual(len(fresh), 14)

        double_arr = format_taskbar_title(245, "↑↑", False, "mg/dL", "Wilsung AI")
        self.assertEqual(double_arr, "245 ↑↑ mg/dL")
        self.assertLessEqual(len(double_arr), 15)

        no_arr = format_taskbar_title(98, "", False, "mg/dL", "Wilsung AI")
        self.assertEqual(no_arr, "98 mg/dL")

        stale = format_taskbar_title(118, "→", True, "mg/dL", "Wilsung AI")
        self.assertEqual(stale, "-- ? Wilsung AI")

        waiting = format_taskbar_title(None, "", False, "mg/dL", "Wilsung AI")
        self.assertEqual(waiting, "Wilsung AI")


if __name__ == "__main__":
    unittest.main()
