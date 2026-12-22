import unittest
from src.gestures.engine import BimanualEngine, HandLandmarks, HandMode, GestureMath


class TestBimanualEngine(unittest.TestCase):
    def setUp(self):
        self.engine = BimanualEngine(
            pinch_threshold=0.28,
            release_threshold=0.38,
            debounce_seconds=0.20,
            confirm_frames=2
        )

    def _make_dummy_hand(self, handedness="Right", pinch=False):
        """Creates synthetic 21 3D landmarks."""
        points = [(0.5, 0.8, 0.0)] * 21
        points[0] = (0.5, 0.8, 0.0)      # Wrist
        points[9] = (0.5, 0.5, 0.0)      # Middle MCP (Scale = 0.3)
        points[4] = (0.5, 0.3, 0.0)      # Thumb tip
        points[12] = (0.7, 0.2, 0.0)     # Middle tip far away (no right-click)

        if pinch:
            points[8] = (0.5, 0.3, 0.0)  # Index tip touching thumb tip
        else:
            points[8] = (0.7, 0.2, 0.0)  # Index tip extended far away

        return HandLandmarks(points=points, handedness=handedness)

    def test_scale_invariant_pinch(self):
        hand_open = self._make_dummy_hand(pinch=False)
        self.assertGreater(GestureMath.normalized_pinch_distance(hand_open), 0.5)

        hand_pinched = self._make_dummy_hand(pinch=True)
        self.assertLess(GestureMath.normalized_pinch_distance(hand_pinched), 0.05)

    def test_single_frame_does_not_click(self):
        """A single frame with pinch must NOT fire click (ghost-click prevention)."""
        hand_pinched = self._make_dummy_hand(pinch=True)

        res1 = self.engine.evaluate_right_action(hand_pinched, now=10.0)
        self.assertIsNone(res1["click_event"], "Single frame pinch must NOT trigger LEFT_CLICK")
        self.assertFalse(res1["is_pinching"], "Single frame should not transition to pinching state")
        self.assertEqual(self.engine.pinch_streak, 1)

    def test_multi_frame_confirmation_fires_click(self):
        """Sustained pinch across confirm_frames (2) DOES fire click."""
        hand_pinched = self._make_dummy_hand(pinch=True)

        # Frame 1: streak builds to 1, no click
        res1 = self.engine.evaluate_right_action(hand_pinched, now=10.0)
        self.assertIsNone(res1["click_event"])

        # Frame 2: streak hits confirm_frames=2, fires LEFT_CLICK
        res2 = self.engine.evaluate_right_action(hand_pinched, now=10.016)
        self.assertEqual(res2["click_event"], "LEFT_CLICK")
        self.assertTrue(res2["is_pinching"])

    def test_non_blocking_debounce(self):
        """After a confirmed click, immediate next frames must NOT re-trigger."""
        hand_pinched = self._make_dummy_hand(pinch=True)

        # Build up to click (2 frames)
        self.engine.evaluate_right_action(hand_pinched, now=10.0)
        res_click = self.engine.evaluate_right_action(hand_pinched, now=10.016)
        self.assertEqual(res_click["click_event"], "LEFT_CLICK")

        # Immediate next frame (16ms later) must NOT re-trigger click
        res_post = self.engine.evaluate_right_action(hand_pinched, now=10.032)
        self.assertIsNone(res_post["click_event"])
        self.assertTrue(res_post["is_pinching"])

    def test_release_resets_pinch_state(self):
        """After release, pinch state and streaks must fully reset."""
        hand_pinched = self._make_dummy_hand(pinch=True)
        hand_open = self._make_dummy_hand(pinch=False)

        # Click sequence
        self.engine.evaluate_right_action(hand_pinched, now=10.0)
        self.engine.evaluate_right_action(hand_pinched, now=10.016)

        # Release
        res_release = self.engine.evaluate_right_action(hand_open, now=10.032)
        self.assertFalse(res_release["is_pinching"])
        self.assertEqual(self.engine.pinch_streak, 0)

    def test_left_hand_modes(self):
        """Left hand modifier mode detection."""
        # Fist (0 extended) => WINDOW_SNAP
        fist_hand = HandLandmarks(
            points=[(0.5, 0.8, 0.0)] * 21,
            handedness="Left"
        )
        fist_hand.points[0] = (0.5, 0.8, 0.0)
        fist_hand.points[9] = (0.5, 0.5, 0.0)
        # Frame 1 -> pending, Frame 2 -> confirmed WINDOW_SNAP
        self.engine.evaluate_left_modifier(fist_hand)
        mode = self.engine.evaluate_left_modifier(fist_hand)
        self.assertEqual(mode, HandMode.WINDOW_SNAP)

        # No left hand => POINTER_NAV
        mode_none = self.engine.evaluate_left_modifier(None)
        self.assertEqual(mode_none, HandMode.POINTER_NAV)

    def test_left_click_releases_even_when_middle_finger_relaxed(self):
        """Left click must release as soon as index separates, even if middle stays near thumb."""
        hand_pinch = self._make_dummy_hand(pinch=True)
        hand_pinch.points[12] = (0.50, 0.34, 0.0)  # middle relaxed near thumb (dist/0.3 = 0.13 < 0.38)

        self.engine.evaluate_right_action(hand_pinch, now=1.00)
        res_click = self.engine.evaluate_right_action(hand_pinch, now=1.02)
        self.assertEqual(res_click["click_event"], "LEFT_CLICK")
        self.assertTrue(res_click["is_pinching"])

        # Open index far from thumb, while middle stays relaxed near thumb
        hand_release = self._make_dummy_hand(pinch=False)
        hand_release.points[12] = (0.50, 0.34, 0.0)
        res_rel = self.engine.evaluate_right_action(hand_release, now=1.04)
        self.assertFalse(res_rel["is_pinching"])

        # Second click must fire cleanly after debounce (0.20s)
        self.engine.evaluate_right_action(hand_pinch, now=1.26)
        res_click2 = self.engine.evaluate_right_action(hand_pinch, now=1.28)
        self.assertEqual(res_click2["click_event"], "LEFT_CLICK")

    def test_monocular_z_occlusion_does_not_block_pinch(self):
        """Monocular z-axis spike when thumb occludes index must not prevent pinch click."""
        hand_z_spike = self._make_dummy_hand(pinch=True)
        hand_z_spike.points[4] = (0.50, 0.30, 0.08)
        hand_z_spike.points[8] = (0.51, 0.30, -0.02)  # dz = 0.10

        self.engine.evaluate_right_action(hand_z_spike, now=2.00)
        res = self.engine.evaluate_right_action(hand_z_spike, now=2.02)
        self.assertEqual(res["click_event"], "LEFT_CLICK")

    def test_orchestrator_relative_clutched_and_app_presets(self):
        """Regression: AppPresetEngine.update_active_window and EngagementGatingEngine.compute_relative_delta must work."""
        from unittest.mock import MagicMock
        from src.core.orchestrator import SpatialOrchestrator
        from src.core.engagement import TrackingParadigm

        orch = SpatialOrchestrator()
        orch.kernel.move_cursor = MagicMock()
        orch.toggle_tracking_paradigm()
        self.assertEqual(orch.engagement_engine.current_paradigm, TrackingParadigm.RELATIVE_CLUTCHED)

        hand = self._make_dummy_hand(pinch=False)
        hand.points[5] = (0.44, 0.52, 0.0)
        hand.points[17] = (0.56, 0.52, 0.0)
        hand.points[0] = (0.50, 0.80, 0.0)
        hand.points[9] = (0.50, 0.50, -0.05)  # Palm facing camera

        res = orch.process_spatial_frame(hand, None, timestamp=1.0)
        self.assertIn(res["mode"], ("POINTER_NAV", "DISENGAGED"))

    def test_right_click_middle_pinch_fires_reliably(self):
        """Right click (thumb + middle pinch) fires reliably even when index finger is co-flexed."""
        points = [(0.5, 0.8, 0.0)] * 21
        points[0] = (0.5, 0.8, 0.0)      # Wrist
        points[9] = (0.5, 0.5, 0.0)      # Middle MCP (Scale = 0.3)
        points[4] = (0.5, 0.3, 0.0)      # Thumb tip
        points[12] = (0.5, 0.3, 0.0)     # Middle tip touching thumb tip
        points[8] = (0.56, 0.34, 0.0)    # Index tip co-flexed nearby (middle clearly closer)
        for pip in [6, 10, 14, 18]:
            points[pip] = (0.5, 0.4, 0.0)
        hand = HandLandmarks(points=points, handedness="Right")

        # Frame 1: Streak starts
        res1 = self.engine.evaluate_right_action(hand, now=15.0)
        self.assertIsNone(res1["right_click_event"])
        self.assertEqual(self.engine.middle_pinch_streak, 1)

        # Frame 2: Confirmed RIGHT_CLICK
        res2 = self.engine.evaluate_right_action(hand, now=15.033)
        self.assertEqual(res2["right_click_event"], "RIGHT_CLICK")
        self.assertTrue(res2["is_pinching"])

    def test_left_click_fires_when_middle_finger_moves_along(self):
        """Left click fires reliably even when middle finger co-flexes within narrow margin."""
        points = [(0.5, 0.8, 0.0)] * 21
        points[0] = (0.5, 0.8, 0.0)      # Wrist
        points[9] = (0.5, 0.5, 0.0)      # Middle MCP (Scale = 0.3)
        points[4] = (0.5, 0.3, 0.0)      # Thumb tip
        points[8] = (0.5, 0.3, 0.0)      # Index tip touching thumb tip
        points[12] = (0.52, 0.32, 0.0)   # Middle tip co-flexed very close (delta < 0.03)
        for pip in [6, 10, 14, 18]:
            points[pip] = (0.5, 0.4, 0.0)
        hand = HandLandmarks(points=points, handedness="Right")

        # Frame 1: Streak starts
        res1 = self.engine.evaluate_right_action(hand, now=20.0)
        self.assertIsNone(res1["click_event"])
        self.assertEqual(self.engine.pinch_streak, 1)

        # Frame 2: Confirmed LEFT_CLICK
        res2 = self.engine.evaluate_right_action(hand, now=20.033)
        self.assertEqual(res2["click_event"], "LEFT_CLICK")
        self.assertTrue(res2["is_pinching"])

    def test_relaxed_left_hand_preserves_pointer_nav_mode(self):
        """A relaxed left hand must NOT be classified as fist, preserving POINTER_NAV for clicking."""
        from src.gestures.engine import HandMode
        points = [(0.5, 0.8, 0.0)] * 21
        points[0] = (0.5, 0.8, 0.0)      # Wrist
        points[9] = (0.5, 0.5, 0.0)      # Middle MCP
        for pip in [6, 10, 14, 18]:
            points[pip] = (0.5, 0.5, 0.0) # PIP joints
        for tip in [8, 12, 16, 20]:
            points[tip] = (0.5, 0.48, 0.0) # Tips barely curled (relaxed)
        hand = HandLandmarks(points=points, handedness="Left")

        self.assertFalse(GestureMath.is_fist(hand))
        self.engine.evaluate_left_modifier(hand)
        mode = self.engine.evaluate_left_modifier(hand)
        self.assertEqual(mode, HandMode.POINTER_NAV)

    def test_pinch_override_during_active_fist_emits_drag_end(self):
        """If a pinch overrides an active fist drag, DRAG_END must be emitted so dragger never leaks."""
        points = [(0.5, 0.8, 0.0)] * 21
        points[0] = (0.5, 0.8, 0.0)
        points[9] = (0.5, 0.6, 0.0)
        points[2] = (0.45, 0.75, 0.0)
        points[17] = (0.55, 0.65, 0.0)
        for pip in [6, 10, 14, 18]:
            points[pip] = (0.5, 0.5, 0.0)
        for tip in [8, 12, 16, 20]:
            points[tip] = (0.5, 0.65, 0.0)
        points[4] = (0.43, 0.72, 0.0)
        fist = HandLandmarks(points=points, handedness="Right")

        self.engine.evaluate_right_action(fist, now=30.0)
        res_start = self.engine.evaluate_right_action(fist, now=30.033)
        self.assertEqual(res_start["fist_event"], "DRAG_START")
        self.assertTrue(self.engine.is_fist_active)

        pinch = self._make_dummy_hand(pinch=True)
        res_override = self.engine.evaluate_right_action(pinch, now=30.066)
        self.assertEqual(res_override["fist_event"], "DRAG_END")
        self.assertFalse(self.engine.is_fist_active)

    def test_tracking_loss_releases_held_pinch_mouse_button(self):
        """When right_hand drops during pinch-hold, orchestrator must call mouse_up(left=True)."""
        from unittest.mock import MagicMock
        from src.core.orchestrator import SpatialOrchestrator

        orch = SpatialOrchestrator(profile_path="__nonexistent_profile__.json")
        self.assertEqual(orch.filter.filter_x.beta, 1.8)
        orch.kernel.move_cursor = MagicMock()
        orch.kernel.click = MagicMock()
        orch.kernel.mouse_down = MagicMock()
        orch.kernel.mouse_up = MagicMock()

        pinch = self._make_dummy_hand(pinch=True)
        orch.process_spatial_frame(pinch, None, timestamp=1.00)
        orch.process_spatial_frame(pinch, None, timestamp=1.02)
        res_hold = orch.process_spatial_frame(pinch, None, timestamp=1.35)
        self.assertEqual(res_hold["action_executed"], "MOUSE_PINCH_HOLD_START")
        orch.kernel.mouse_down.assert_called_once_with(left=True)

        # Hand disappears suddenly
        orch.process_spatial_frame(None, None, timestamp=1.40)
        orch.kernel.mouse_up.assert_called_once_with(left=True)
        self.assertFalse(orch._pinch_mouse_is_down)
        self.assertFalse(orch.engine.is_pinching)
        self.assertFalse(orch.engine._is_pinch_holding)


if __name__ == '__main__':
    unittest.main()
