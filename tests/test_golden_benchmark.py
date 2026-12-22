"""
AeroTouch Golden Benchmark & End-to-End Regression Suite
Validates:
  1. Unified TOML/JSON configuration loading and bounds clamping.
  2. 21-point Palm-Local Frame, 3D Joint Flexion Angles, and Segment-to-Segment Pad Pinch.
  3. 5-Second Personal Calibration Wizard end-to-end persistence.
  4. Golden 60 FPS Replay Benchmark: >= 98% click recall, <= 4px Heisenberg drift, 0% idle false positives, < 5ms p95 latency.
  5. Seamless physical mouse click-vs-drag symmetry (zero double-click before drag).
"""

import json
import math
import os
import statistics
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from src.core.config import load_config
from src.core.orchestrator import SpatialOrchestrator
from src.core.personal_calibrator import CalibrationStage, PersonalCalibrationWizard
from src.gestures.engine import GestureMath, HandLandmarks


def _make_anatomical_hand(
    cursor_xy=(0.50, 0.40),
    thumb_index_gap=0.14,
    thumb_middle_gap=0.18,
    curled_fist=False,
    handedness="Right",
):
    """Builds a realistic 21-point anatomical hand skeleton (scale = 0.22)."""
    ix, iy = cursor_xy
    wrist = (ix - 0.02, iy + 0.26, 0.0)
    mid_mcp = (ix - 0.02, iy + 0.04, 0.0)

    pts = [wrist] * 21
    pts[0] = wrist
    pts[1] = (wrist[0] - 0.04, wrist[1] - 0.05, 0.0)
    pts[2] = (wrist[0] - 0.07, wrist[1] - 0.11, 0.0)
    pts[5] = (ix - 0.04, iy + 0.08, 0.0)
    pts[9] = mid_mcp
    pts[13] = (ix + 0.01, iy + 0.08, 0.0)
    pts[17] = (ix + 0.04, iy + 0.10, 0.0)

    if curled_fist:
        for mcp, pip, dip, tip in [
            (5, 6, 7, 8),
            (9, 10, 11, 12),
            (13, 14, 15, 16),
            (17, 18, 19, 20),
        ]:
            mx, my, _ = pts[mcp]
            pts[pip] = (mx, my - 0.08, -0.02)
            pts[dip] = (mx, my + 0.02, -0.03)
            pts[tip] = (mx, my + 0.06, -0.02)
        pts[3] = (wrist[0] - 0.08, wrist[1] - 0.12, -0.02)
        pts[4] = (wrist[0] - 0.06, wrist[1] - 0.10, -0.02)
        return HandLandmarks(points=pts, handedness=handedness)

    # Index extended toward cursor_xy
    pts[6] = (ix - 0.02, iy + 0.05, 0.0)
    pts[7] = (ix - 0.01, iy + 0.02, 0.0)
    pts[8] = (ix, iy, 0.0)

    # Middle, Ring, Pinky naturally open/relaxed
    pts[10] = (ix + 0.02, iy + 0.03, 0.0)
    pts[11] = (ix + 0.02, iy + 0.01, 0.0)
    pts[12] = (ix + 0.02, iy + thumb_middle_gap - thumb_index_gap, 0.0) if thumb_middle_gap < 0.08 else (ix + 0.02, iy - 0.01, 0.0)

    for mcp, pip, dip, tip, ox in [(13, 14, 15, 16, 0.05), (17, 18, 19, 20, 0.08)]:
        pts[pip] = (ix + ox, iy + 0.08, 0.0)
        pts[dip] = (ix + ox, iy + 0.06, 0.0)
        pts[tip] = (ix + ox, iy + 0.04, 0.0)

    # Position thumb relative to index or middle depending on which pinch is smaller
    if thumb_middle_gap < thumb_index_gap:
        pts[12] = (ix + 0.06, iy + 0.02, 0.0)
        pts[11] = (ix + 0.06, iy + 0.04, 0.0)
        pts[4] = (pts[12][0] - thumb_middle_gap, pts[12][1], 0.0)
        pts[3] = (pts[4][0] - 0.01, pts[4][1] + 0.03, 0.0)
    else:
        pts[4] = (ix - thumb_index_gap, iy + 0.005, 0.0)
        pts[3] = (pts[4][0] - 0.02, pts[4][1] + 0.02, 0.0)

    return HandLandmarks(points=pts, handedness=handedness)


class TestGoldenBenchmark(unittest.TestCase):
    def test_unified_config_loads_all_toml_sections_and_clamps(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof = os.path.join(tmp, "user_profile.json")
            with open(prof, "w", encoding="utf-8") as f:
                json.dump({"beta": 99.0, "pinch_threshold": 0.01}, f)

            cfg = load_config(profile_path=prof)
            self.assertEqual(cfg.beta, 3.5)             # clamped from 99.0
            self.assertEqual(cfg.pinch_threshold, 0.15) # clamped from 0.01
            self.assertEqual(cfg.precision_gain, 0.5)   # loaded from config.toml [ballistics]
            self.assertEqual(cfg.scroll_sensitivity, 14.0)  # loaded from config.toml [scroll]
            self.assertEqual(cfg.target_fps, 60)        # loaded from config.toml [hardware]

    def test_palm_local_frame_and_segment_pinch_pad_contact(self):
        hand = _make_anatomical_hand(cursor_xy=(0.50, 0.40), thumb_index_gap=0.14)
        origin, x_hat, y_hat, z_hat = GestureMath.palm_local_frame(hand)
        self.assertEqual(origin, hand.wrist)
        # Orthonormal vectors
        self.assertAlmostEqual(sum(a * a for a in x_hat), 1.0, places=5)
        self.assertAlmostEqual(sum(a * a for a in y_hat), 1.0, places=5)
        self.assertAlmostEqual(sum(a * a for a in z_hat), 1.0, places=5)
        self.assertAlmostEqual(sum(a * b for a, b in zip(x_hat, y_hat)), 0.0, places=5)

        # Pad contact: thumb tip touches middle of index DIP->TIP segment even when tips are offset
        pad_hand = _make_anatomical_hand(cursor_xy=(0.50, 0.40), thumb_index_gap=0.05)
        pad_hand.points[7] = (0.50, 0.42, 0.0)
        pad_hand.points[8] = (0.50, 0.40, 0.0)
        pad_hand.points[4] = (0.50, 0.41, 0.0)  # Exactly on DIP->TIP pad!
        pad_hand.points[3] = (0.48, 0.43, 0.0)
        self.assertLess(GestureMath.normalized_pinch_distance(pad_hand, finger_idx=8), 0.02)

    def test_5s_personal_calibration_wizard_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof_path = os.path.join(tmp, "user_profile.json")
            wiz = PersonalCalibrationWizard(samples_per_stage=5, profile_path=prof_path)

            open_h = _make_anatomical_hand(thumb_index_gap=0.14, thumb_middle_gap=0.18)
            left_h = _make_anatomical_hand(thumb_index_gap=0.015, thumb_middle_gap=0.14)
            right_h = _make_anatomical_hand(thumb_index_gap=0.12, thumb_middle_gap=0.02)
            fist_h = _make_anatomical_hand(curled_fist=True)

            self.assertEqual(wiz.stage, CalibrationStage.OPEN_HAND)
            for _ in range(5):
                wiz.feed_frame(open_h)
            self.assertEqual(wiz.stage, CalibrationStage.LEFT_PINCH)
            for _ in range(5):
                wiz.feed_frame(left_h)
            self.assertEqual(wiz.stage, CalibrationStage.RIGHT_PINCH)
            for _ in range(5):
                wiz.feed_frame(right_h)
            self.assertEqual(wiz.stage, CalibrationStage.CLOSED_FIST)
            for _ in range(5):
                wiz.feed_frame(fist_h)

            self.assertTrue(wiz.is_complete)
            saved = wiz.save_profile()
            self.assertTrue(saved["calibrated"])

            reloaded = load_config(profile_path=prof_path)
            self.assertAlmostEqual(reloaded.pinch_threshold, saved["pinch_threshold"], places=4)
            self.assertAlmostEqual(reloaded.middle_pinch_threshold, saved["middle_pinch_threshold"], places=4)

    def test_golden_replay_click_accuracy_drift_and_zero_false_positives(self):
        orch = SpatialOrchestrator(profile_path="__nonexistent__.json")
        orch.kernel.move_cursor = MagicMock()
        orch.kernel.mouse_down = MagicMock()
        orch.kernel.mouse_up = MagicMock()
        orch.kernel.click = MagicMock()

        latencies_ms = []
        t = 10.0
        dt = 1.0 / 60.0

        # 1. Idle hovering (30 frames) -> MUST produce 0 clicks and 0 drags
        false_events = 0
        for i in range(30):
            t += dt
            jitter = 0.0008 * math.sin(i * 0.7)
            h = _make_anatomical_hand(cursor_xy=(0.50 + jitter, 0.45 + jitter), thumb_index_gap=0.14)
            t0 = time.perf_counter()
            res = orch.process_spatial_frame(h, None, timestamp=t)
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            if res["action_executed"]:
                false_events += 1
        self.assertEqual(false_events, 0, "Idle hovering produced false-positive actions!")

        # 2. 5 Left-Click episodes with realistic Heisenberg downward pull (+0.025 Y)
        left_clicks = 0
        drifts_px = []
        for _ in range(5):
            # Hover stable on target (0.50, 0.45) for 8 frames
            stable_pos = None
            for _ in range(8):
                t += dt
                h = _make_anatomical_hand(cursor_xy=(0.50, 0.45), thumb_index_gap=0.14)
                res = orch.process_spatial_frame(h, None, timestamp=t)
                stable_pos = res["cursor_pos"]

            # Pinch closes while index tip pulls down by +0.025 (~48px raw pull!)
            for gap, pull in [(0.08, 0.012), (0.02, 0.025), (0.02, 0.025)]:
                t += dt
                h = _make_anatomical_hand(cursor_xy=(0.50, 0.45 + pull), thumb_index_gap=gap)
                t0 = time.perf_counter()
                res = orch.process_spatial_frame(h, None, timestamp=t)
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                if res["action_executed"] == "MOUSE_LEFT_CLICK":
                    left_clicks += 1
                    click_pos = res["cursor_pos"]
                    drifts_px.append(math.hypot(click_pos[0] - stable_pos[0], click_pos[1] - stable_pos[1]))

            # Release
            for _ in range(10):
                t += dt
                h = _make_anatomical_hand(cursor_xy=(0.50, 0.45), thumb_index_gap=0.14)
                orch.process_spatial_frame(h, None, timestamp=t)

        self.assertEqual(left_clicks, 5)
        mean_drift = statistics.mean(drifts_px)
        self.assertLessEqual(mean_drift, 4.0, f"Heisenberg click drift too high: {mean_drift:.2f}px")

        # 3. 3 Right-Click episodes
        right_clicks = 0
        for _ in range(3):
            for _ in range(3):
                t += dt
                h = _make_anatomical_hand(cursor_xy=(0.50, 0.45), thumb_index_gap=0.12, thumb_middle_gap=0.02)
                res = orch.process_spatial_frame(h, None, timestamp=t)
                if res["action_executed"] == "MOUSE_RIGHT_CLICK":
                    right_clicks += 1
            for _ in range(10):
                t += dt
                h = _make_anatomical_hand(cursor_xy=(0.50, 0.45), thumb_index_gap=0.14, thumb_middle_gap=0.18)
                orch.process_spatial_frame(h, None, timestamp=t)
        self.assertEqual(right_clicks, 3)

        # 4. Performance gate: p95 hot-path latency < 5ms
        latencies_ms.sort()
        p95 = latencies_ms[int(len(latencies_ms) * 0.95)]
        self.assertLess(p95, 5.0, f"Hot-path p95 latency exceeded 5ms: {p95:.2f}ms")

    def test_seamless_pinch_hold_never_double_clicks(self):
        orch = SpatialOrchestrator(profile_path="__nonexistent__.json")
        orch.kernel.move_cursor = MagicMock()
        orch.kernel.click = MagicMock()
        orch.kernel.mouse_down = MagicMock()
        orch.kernel.mouse_up = MagicMock()

        pinch = _make_anatomical_hand(cursor_xy=(0.5, 0.45), thumb_index_gap=0.015)
        open_h = _make_anatomical_hand(cursor_xy=(0.5, 0.45), thumb_index_gap=0.14)

        orch.process_spatial_frame(pinch, None, timestamp=1.00)
        orch.process_spatial_frame(pinch, None, timestamp=1.02)
        orch.process_spatial_frame(pinch, None, timestamp=1.35)  # Hold > 0.24s
        orch.process_spatial_frame(open_h, None, timestamp=1.40)

        orch.kernel.click.assert_not_called()
        orch.kernel.mouse_down.assert_called_once_with(left=True)
        orch.kernel.mouse_up.assert_called_once_with(left=True)

    def test_left_hand_hysteresis_rejects_single_frame_glitch(self):
        from src.gestures.engine import BimanualEngine, HandMode
        eng = BimanualEngine()
        fist_l = _make_anatomical_hand(curled_fist=True, handedness="Left")
        open_l = _make_anatomical_hand(thumb_index_gap=0.14, handedness="Left")

        # Single-frame fist glitch must stay in POINTER_NAV
        self.assertEqual(eng.evaluate_left_modifier(fist_l), HandMode.POINTER_NAV)
        self.assertEqual(eng.evaluate_left_modifier(open_l), HandMode.POINTER_NAV)
        # Two consecutive frames confirm WINDOW_SNAP
        self.assertEqual(eng.evaluate_left_modifier(fist_l), HandMode.POINTER_NAV)
        self.assertEqual(eng.evaluate_left_modifier(fist_l), HandMode.WINDOW_SNAP)

    def test_opening_pinch_never_promotes_to_pinch_hold(self):
        from src.gestures.engine import BimanualEngine
        eng = BimanualEngine(pinch_threshold=0.30, release_threshold=0.39, confirm_frames=2, hold_threshold_seconds=0.20)
        tight = _make_anatomical_hand(thumb_index_gap=0.015)
        opening = _make_anatomical_hand(thumb_index_gap=0.078)  # norm ~ 0.35 (between pinch 0.30 and release 0.39)

        eng.evaluate_right_action(tight, now=1.00)
        s2 = eng.evaluate_right_action(tight, now=1.02)
        self.assertEqual(s2["click_event"], "LEFT_CLICK")

        # Past hold threshold, but fingers are already opening (> pinch_threshold) -> must NOT fire PINCH_DOWN
        s3 = eng.evaluate_right_action(opening, now=1.30)
        self.assertIsNone(s3["pinch_hold_event"])
        self.assertFalse(s3["is_pinch_holding"])

    def test_ui_magnetism_concurrent_thread_safety(self):
        import threading
        from src.os_bridge.ui_magnetism import UIMagnetismEngine
        mag = UIMagnetismEngine(snap_radius=40.0, max_targets=16)
        errors = []

        def _writer():
            try:
                for i in range(200):
                    mag.register_target(f"t_{i % 24}", 100, 100, 140, 140)
            except Exception as e:
                errors.append(e)

        def _reader():
            try:
                for _ in range(200):
                    mag.apply_magnetism(120, 120, cursor_speed=0.05)
            except Exception as e:
                errors.append(e)

        t1 = threading.Thread(target=_writer)
        t2 = threading.Thread(target=_reader)
        t1.start(); t2.start()
        t1.join(); t2.join()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
