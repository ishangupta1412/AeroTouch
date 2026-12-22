"""
AeroTouch Hard Death-Test & Fuzzing Suite
Brutally stress-tests every core module against:
  - 1,000-frame chaotic/noisy dual-hand fuzzing with sudden hand drops
  - Strict mouse_down / mouse_up symmetry and zero stuck drag invariants
  - Degenerate zero-length landmarks, dt=0, huge dt=10s time jumps
  - Negative multi-monitor virtual desktop coordinates
  - Concurrent UI overlay lifecycle stress (DynamicIsland, FloatingOrb, CursorHalo, AirCanvas)
"""

import os
import random
import sys
import time
import unittest
from unittest.mock import MagicMock

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from src.core.calibrator import PointerBallistics, ScreenSpaceMapper
from src.core.one_euro_filter import PrecisionSpatialFilter2D
from src.core.orchestrator import SpatialOrchestrator
from src.gestures.engine import GestureMath, HandLandmarks
from src.service.scroll_controller import KineticScrollController


class TestHardDeathStress(unittest.TestCase):
    def test_1000_frame_chaotic_fuzz_preserves_input_symmetry(self):
        rng = random.Random(42)
        orch = SpatialOrchestrator(profile_path="__nonexistent__.json")
        orch.kernel.move_cursor = MagicMock()
        orch.kernel.click = MagicMock()
        orch.kernel.hotkey = MagicMock()
        orch.kernel.scroll = MagicMock()
        orch.kernel.zoom = MagicMock()
        orch.kernel.get_target_window_at_point_or_foreground = MagicMock(return_value=12345)
        orch.kernel.get_window_rect = MagicMock(return_value=(100, 100, 600, 500))
        orch.kernel.move_window = MagicMock()
        orch.kernel.is_window_maximized = MagicMock(return_value=False)

        down_count = 0
        up_count = 0

        def _down(left=True):
            nonlocal down_count
            if left:
                down_count += 1

        def _up(left=True):
            nonlocal up_count
            if left:
                up_count += 1

        orch.kernel.mouse_down = MagicMock(side_effect=_down)
        orch.kernel.mouse_up = MagicMock(side_effect=_up)

        t = 1.0
        for i in range(1000):
            t += rng.choice([0.001, 0.016, 0.033, 0.5])
            if rng.random() < 0.15:
                rh = None
            else:
                pts = [(rng.uniform(0.0, 1.0), rng.uniform(0.0, 1.0), rng.uniform(-0.1, 0.1)) for _ in range(21)]
                wpts = [(rng.uniform(-0.15, 0.15), rng.uniform(-0.15, 0.15), rng.uniform(-0.1, 0.1)) for _ in range(21)]
                rh = HandLandmarks(points=pts, handedness="Right", world_points=wpts)

            if rng.random() < 0.25:
                lh = None
            else:
                pts_l = [(rng.uniform(0.0, 1.0), rng.uniform(0.0, 1.0), rng.uniform(-0.1, 0.1)) for _ in range(21)]
                lh = HandLandmarks(points=pts_l, handedness="Left")

            res = orch.process_spatial_frame(rh, lh, timestamp=t)
            self.assertIn("mode", res)

        # Force final cleanup and verify zero leaked mouse_down or window drag
        orch.close()
        self.assertEqual(down_count, up_count, f"Unbalanced mouse_down ({down_count}) != mouse_up ({up_count})")
        self.assertFalse(orch._pinch_mouse_is_down)
        self.assertFalse(orch.dragger.is_dragging)

    def test_degenerate_landmarks_and_extreme_dt_never_crash(self):
        # All 21 points identical (zero bone lengths)
        zero_hand = HandLandmarks(points=[(0.5, 0.5, 0.0)] * 21, handedness="Right", world_points=[(0.0, 0.0, 0.0)] * 21)
        self.assertGreaterEqual(GestureMath.hand_scale(zero_hand), 0.01)
        self.assertEqual(GestureMath.normalized_pinch_distance(zero_hand, 8), 0.0)
        GestureMath.palm_local_frame(zero_hand)
        GestureMath.is_fist(zero_hand)
        GestureMath.is_shaka(zero_hand)

        # dt=0 and dt=10s jumps
        flt = PrecisionSpatialFilter2D()
        self.assertEqual(flt.filter(0.5, 0.5, timestamp=1.0), (0.5, 0.5))
        flt.filter(0.51, 0.51, timestamp=1.0)     # dt = 0
        flt.filter(0.80, 0.20, timestamp=11.0)    # dt = 10s

        bal = PointerBallistics()
        bal.apply(0.5, 0.5, timestamp=1.0)
        bal.apply(0.5, 0.5, timestamp=1.0)        # dt = 0
        bal.apply(0.9, 0.1, timestamp=11.0)       # dt > 0.2 resync

        scr = KineticScrollController()
        scr.update(True, 0.5, timestamp=1.0)
        scr.update(True, 0.4, timestamp=1.0)      # dt = 0
        scr.update(False, 0.4, timestamp=11.0)    # huge dt

    def test_negative_multimonitor_virtual_bounds_mapping(self):
        mapper = ScreenSpaceMapper(screen_width=3840, screen_height=2160, margin_x=0.0, margin_y=0.0, origin_x=-1920, origin_y=-1080)
        sx0, sy0 = mapper.map_to_screen(0.0, 0.0)
        sx1, sy1 = mapper.map_to_screen(1.0, 1.0)
        self.assertEqual((sx0, sy0), (-1920, -1080))
        self.assertEqual((sx1, sy1), (1919, 1079))

    def test_all_ui_overlays_concurrent_flood_and_clean_stop(self):
        from src.ui.air_canvas import AirCanvasOverlay
        from src.ui.cursor_halo import CursorHaloOverlay
        from src.ui.dynamic_island import DynamicIslandOverlay
        from src.ui.floating_orb import FloatingOrbOverlay

        island = DynamicIslandOverlay(); island.start()
        orb = FloatingOrbOverlay(size=64); orb.start()
        halo = CursorHaloOverlay(size=38); halo.start()
        canvas = AirCanvasOverlay(); canvas.start()

        time.sleep(0.15)
        for i in range(30):
            island.update_telemetry("ACTIVE", i / 30.0, "MOUSE_LEFT_CLICK", "POINTER_NAV")
            orb.set_state(is_tracking=True, action="MOUSE_LEFT_CLICK")
            halo.update_pointer(300 + i, 300 + i, locked=(i % 2 == 0), pinching=(i % 3 == 0))
            canvas.set_laser(i % 2 == 0)
            canvas.update_cursor(300 + i, 300 + i, is_drawing_down=(i % 4 == 0))
        time.sleep(0.1)

        canvas.stop()
        halo.stop()
        orb.stop()
        island.stop()
        self.assertFalse(canvas.running)
        self.assertFalse(halo.running)
        self.assertFalse(orb.running)
        self.assertFalse(island.running)


if __name__ == "__main__":
    unittest.main()
