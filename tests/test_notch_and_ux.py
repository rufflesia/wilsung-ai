import unittest

from wirsung_ai.ui.notch_logic import (
    COMPACT_CONTROLS_RESERVE_PX,
    compute_compact_controls_opacity,
    compute_compact_reveal_inset,
    DOCK_BREAKAWAY_THRESHOLD,
    DOCK_SNAP_THRESHOLD,
    HOVER_GHOST_DELAY_MS,
    INTERACTION_COOLDOWN_SEC,
    SmartGhostGuard,
    compute_pull_tension,
    compute_top_right_anchored_pos,
    compute_directional_wave_rect,
    compute_docked_position,
    compute_elastic_notch_rect,
    compute_notch_dodge_target,
    compute_notch_flare,
    detect_snap_edge,
    format_taskbar_title,
    has_hidden_event_filters,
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

    def test_curved_notch_flare_geometry(self) -> None:
        self.assertEqual(compute_notch_flare(160.0, 48.0, None), 0.0)
        f_top = compute_notch_flare(160.0, 44.0, "top")
        self.assertGreater(f_top, 8.0)
        self.assertLessEqual(f_top, 12.0)

        f_side = compute_notch_flare(44.0, 130.0, "right")
        self.assertGreater(f_side, 8.0)
        self.assertLessEqual(f_side, 12.0)

        f_tiny = compute_notch_flare(20.0, 20.0, "left")
        self.assertLessEqual(f_tiny, 3.2)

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

    def test_smart_ghost_guard_respects_2s_delay_and_active_use(self) -> None:
        self.assertEqual(HOVER_GHOST_DELAY_MS, 2000)
        guard = SmartGhostGuard()
        t0 = 100.0
        guard.reset_hover_anchor(500, 500, t0)

        self.assertFalse(
            guard.can_activate_ghost(t0 + 1.5, True, None, False, False, False, False, False, False)
        )
        self.assertTrue(
            guard.can_activate_ghost(t0 + 2.05, True, None, False, False, False, False, False, False)
        )

        self.assertFalse(
            guard.can_activate_ghost(t0 + 2.5, True, None, False, True, False, False, False, False)
        )
        self.assertTrue(
            guard.can_activate_ghost(t0 + 2.5, True, None, True, True, False, False, False, False)
        )

        self.assertFalse(guard.record_pointer_move(502, 501, t0 + 2.1))
        self.assertTrue(guard.record_pointer_move(510, 500, t0 + 2.2))
        self.assertFalse(
            guard.can_activate_ghost(t0 + 3.5, True, None, False, False, False, False, False, False)
        )
        self.assertTrue(
            guard.can_activate_ghost(t0 + 4.3, True, None, False, False, False, False, False, False)
        )

        guard.record_interaction(t0 + 5.0)
        self.assertFalse(
            guard.can_activate_ghost(t0 + 7.2, True, None, False, False, False, False, False, False)
        )
        self.assertGreater(guard.remaining_delay_ms(t0 + 7.2), 0)
        self.assertTrue(
            guard.can_activate_ghost(
                t0 + 5.0 + INTERACTION_COOLDOWN_SEC + 0.1,
                True,
                None,
                False,
                False,
                False,
                False,
                False,
                False,
            )
        )

        self.assertFalse(
            guard.can_activate_ghost(t0 + 20.0, True, "right", True, False, False, False, False, False)
        )
        self.assertFalse(
            guard.can_activate_ghost(t0 + 20.0, True, None, False, False, True, False, False, False)
        )

    def test_taskbar_title_is_concise_and_clean(self) -> None:
        fresh = format_taskbar_title(118, "↗", False, "mg/dL", "Wirsung AI")
        self.assertEqual(fresh, "118 ↗ mg/dL")
        self.assertLessEqual(len(fresh), 14)

        double_arr = format_taskbar_title(245, "↑↑", False, "mg/dL", "Wirsung AI")
        self.assertEqual(double_arr, "245 ↑↑ mg/dL")
        self.assertLessEqual(len(double_arr), 15)

        no_arr = format_taskbar_title(98, "", False, "mg/dL", "Wirsung AI")
        self.assertEqual(no_arr, "98 mg/dL")

        stale = format_taskbar_title(118, "→", True, "mg/dL", "Wirsung AI")
        self.assertEqual(stale, "-- ? Wirsung AI")

        waiting = format_taskbar_title(None, "", False, "mg/dL", "Wirsung AI")
        self.assertEqual(waiting, "Wirsung AI")



    def test_top_right_anchored_compact_morph_position(self) -> None:
        sl, st, sr, sb = 0, 0, 1920, 1040

        cx, cy = compute_top_right_anchored_pos(
            old_x=1200,
            old_y=300,
            old_w=384,
            new_w=150,
            new_h=78,
            screen_left=sl,
            screen_top=st,
            screen_right=sr,
            screen_bottom=sb,
        )
        self.assertEqual(cx + 150, 1200 + 384)
        self.assertEqual(cy, 300)

        fx, fy = compute_top_right_anchored_pos(
            old_x=cx,
            old_y=cy,
            old_w=150,
            new_w=384,
            new_h=340,
            screen_left=sl,
            screen_top=st,
            screen_right=sr,
            screen_bottom=sb,
        )
        self.assertEqual((fx, fy), (1200, 300))

        clamped_x, clamped_y = compute_top_right_anchored_pos(
            old_x=20,
            old_y=900,
            old_w=150,
            new_w=384,
            new_h=340,
            screen_left=sl,
            screen_top=st,
            screen_right=sr,
            screen_bottom=sb,
        )
        self.assertEqual(clamped_x, 0)
        self.assertEqual(clamped_y, 1040 - 340)

    def test_pull_tension_and_hidden_filter_indicator(self) -> None:
        sl, st, sr, sb = 0, 0, 1920, 1040
        self.assertEqual(compute_pull_tension(None, 500, 500, sl, st, sr, sb), 0.0)
        self.assertEqual(compute_pull_tension("right", 1920, 400, sl, st, sr, sb, 60), 0.0)
        self.assertAlmostEqual(compute_pull_tension("right", 1890, 400, sl, st, sr, sb, 60), 0.5, places=2)
        self.assertEqual(compute_pull_tension("right", 1800, 400, sl, st, sr, sb, 60), 1.0)
        self.assertAlmostEqual(compute_pull_tension("left", 30, 400, sl, st, sr, sb, 60), 0.5, places=2)
        self.assertAlmostEqual(compute_pull_tension("top", 500, 30, sl, st, sr, sb, 60), 0.5, places=2)

        self.assertFalse(has_hidden_event_filters({"carb": True, "insulin": True}))
        self.assertTrue(has_hidden_event_filters({"carb": True, "insulin": False}))



    def test_elastic_notch_stretch_pins_attached_edge_and_squeezes_sides(self) -> None:
        tl, tt, tr, tb = compute_elastic_notch_rect(10.0, 0.0, 150.0, 44.0, "top", 1.0)
        self.assertEqual(tt, 0.0)
        self.assertGreater(tb, 44.0)
        self.assertGreater(tl, 10.0)
        self.assertLess(tr, 150.0)

        rl, rt, rr, rb = compute_elastic_notch_rect(10.0, 20.0, 54.0, 160.0, "right", 1.0)
        self.assertEqual(rr, 54.0)
        self.assertLess(rl, 10.0)
        self.assertGreater(rt, 20.0)
        self.assertLess(rb, 160.0)

        ll, lt, lr, lb = compute_elastic_notch_rect(0.0, 20.0, 44.0, 160.0, "left", 1.0)
        self.assertEqual(ll, 0.0)
        self.assertGreater(lr, 44.0)
        self.assertGreater(lt, 20.0)
        self.assertLess(lb, 160.0)

    def test_taskbar_title_supports_mmol_string_values(self) -> None:
        mmol_title = format_taskbar_title("6.5", "↗", False, "mmol/L", "Wirsung AI")
        self.assertEqual(mmol_title, "6.5 ↗ mmol/L")



    def test_compact_hover_reveal_inset_and_opacity_curve(self) -> None:
        self.assertEqual(compute_compact_reveal_inset(COMPACT_CONTROLS_RESERVE_PX, 0.0), float(COMPACT_CONTROLS_RESERVE_PX))
        self.assertEqual(compute_compact_reveal_inset(COMPACT_CONTROLS_RESERVE_PX, 1.0), 0.0)
        self.assertAlmostEqual(
            compute_compact_reveal_inset(COMPACT_CONTROLS_RESERVE_PX, 0.5),
            float(COMPACT_CONTROLS_RESERVE_PX) * 0.5,
            places=2,
        )

        self.assertEqual(compute_compact_controls_opacity(0.0), 0.0)
        self.assertEqual(compute_compact_controls_opacity(0.10), 0.0)
        mid_op = compute_compact_controls_opacity(0.51)
        self.assertGreater(mid_op, 0.35)
        self.assertLess(mid_op, 0.65)
        self.assertEqual(compute_compact_controls_opacity(1.0), 1.0)


if __name__ == "__main__":
    unittest.main()
