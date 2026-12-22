"""
AeroTouch Spatial Orchestrator & Event Loop
Harmonizes Camera Vision, 1-Euro Jitter Filtering, Velocity CD Ballistics,
Heisenberg Click-Drift Stabilization, Async UIAutomation Magnetism, and Win32 OS Dispatch.
"""

import queue
import threading
import time
from typing import Callable, Dict, Optional, Tuple

from src.core.app_presets import AppPresetEngine
from src.core.calibrator import PointerBallistics, ScreenSpaceMapper
from src.core.config import AeroTouchConfig, load_config
from src.core.engagement import EngagementGatingEngine, TrackingParadigm
from src.core.gaze_tracker import GazeHybridTracker
from src.core.one_euro_filter import PrecisionSpatialFilter2D
from src.gestures.engine import BimanualEngine, GestureMath, HandLandmarks, HandMode
from src.gestures.few_shot_engine import FewShotGestureEngine
from src.os_bridge.audio_feedback import play_chime_async
from src.os_bridge.live_accessibility import LiveUIAccessibilityInspector
from src.os_bridge.ui_magnetism import UIMagnetismEngine
from src.os_bridge.volume_control import MediaScalarController
from src.os_bridge.win32_kernel import VirtualKey, Win32KernelBridge
from src.service.audio_haptics import AudioHapticsEngine, HapticCue
from src.service.scroll_controller import KineticScrollController
from src.service.spatial_zoom import BimanualZoomController
from src.service.swipe_detector import FluidSwipeDetector
from src.service.window_dragger import WindowDragger


class SpatialOrchestrator:
    """
    Central loop coordinator executing sub-millisecond gesture-to-OS commands.
    Features unified TOML/JSON configuration, 2-stage 1-Euro + CD-gain filtering,
    Heisenberg click-drift rollback, async UIAutomation probing, and thread-safe command dispatch.
    """

    def __init__(self, profile_path: Optional[str] = None, config_path: Optional[str] = None):
        self.kernel = Win32KernelBridge()
        screen_w, screen_h = self.kernel.get_screen_resolution()
        vx, vy, vw, vh = 0, 0, screen_w, screen_h
        try:
            bounds = self.kernel.get_virtual_screen_bounds()
            if isinstance(bounds, tuple) and len(bounds) == 4 and bounds[2] > 0 and bounds[3] > 0:
                vx, vy, vw, vh = bounds
        except Exception:
            pass

        # Load unified configuration (config.toml + user_profile.json)
        self.config: AeroTouchConfig = load_config(profile_path=profile_path, config_path=config_path)

        self.mapper = ScreenSpaceMapper(screen_width=vw, screen_height=vh, origin_x=vx, origin_y=vy)
        self.filter = PrecisionSpatialFilter2D(
            min_cutoff=self.config.min_cutoff,
            beta=self.config.beta,
            deadband=self.config.deadband,
        )
        self.ballistics = PointerBallistics(
            precision_threshold=self.config.precision_threshold,
            precision_gain=self.config.precision_gain,
            flick_threshold=self.config.flick_threshold,
            max_multiplier=self.config.max_multiplier,
        )
        self.engine = BimanualEngine(
            pinch_threshold=self.config.pinch_threshold,
            middle_pinch_threshold=self.config.middle_pinch_threshold,
            release_threshold=self.config.release_threshold,
            debounce_seconds=self.config.debounce_seconds,
            confirm_frames=self.config.confirm_frames,
            fist_curl_ratio=self.config.fist_curl_ratio,
        )

        self.dragger = WindowDragger()
        self.scroll_ctrl = KineticScrollController(
            sensitivity=self.config.scroll_sensitivity,
            friction_decay=self.config.friction_decay,
        )
        self.swipe_detector = FluidSwipeDetector()
        self.zoom_ctrl = BimanualZoomController()
        self.media_ctrl = MediaScalarController()
        self.air_canvas = None
        self.last_snap_time: float = 0.0

        # Few-Shot Custom Gesture Engine
        self.custom_engine = FewShotGestureEngine()
        self.custom_gesture_streak: int = 0
        self.last_custom_gesture_time: float = 0.0
        self.last_custom_gesture_name: Optional[str] = None

        # Shaka Gesture (🤙) Lock / Sleep State Machine
        self.is_locked: bool = False
        self.shaka_streak: int = 0
        self.last_lock_toggle_time: float = 0.0
        self.shaka_required_frames: int = self.config.shaka_frames
        self.lock_cooldown: float = 1.2

        # Spatial Computing Engines
        self.engagement_engine = EngagementGatingEngine()
        self.use_engagement_gating: bool = False
        self.gaze_tracker = GazeHybridTracker(enabled=True)
        self.haptics = AudioHapticsEngine()
        self.magnetism = UIMagnetismEngine()
        self.app_presets = AppPresetEngine()
        self._last_preset_refresh_time: float = 0.0
        self._last_locked_ui_target: Optional[str] = None

        # Thread-safe command queue for Voice, Tray, and Context updates
        self._command_queue: "queue.SimpleQueue[Callable[[], None]]" = queue.SimpleQueue()
        self._pinch_mouse_is_down: bool = False

        # Background Async UIAutomation Probe (never blocks 60 FPS hot path)
        self.live_inspector = LiveUIAccessibilityInspector()
        self._uia_lock = threading.Lock()
        self._uia_target_point: Optional[Tuple[int, int]] = None
        self._uia_running: bool = False
        self._uia_thread: Optional[threading.Thread] = None

    def start_accessibility_worker(self) -> None:
        """Starts background UIAutomation element probing thread."""
        if self._uia_running:
            return
        self._uia_running = True

        def _uia_loop():
            self.live_inspector.init_com_mta()
            try:
                last_probed: Optional[Tuple[int, int]] = None
                while self._uia_running:
                    with self._uia_lock:
                        pt = self._uia_target_point
                    if pt is not None and pt != last_probed:
                        last_probed = pt
                        try:
                            elem = self.live_inspector.get_element_rect_at_point(pt[0], pt[1])
                            if elem:
                                target_id, el_l, el_t, el_r, el_b = elem
                                self.magnetism.register_target(target_id, el_l, el_t, el_r, el_b)
                        except Exception:
                            pass
                    time.sleep(0.040)
            finally:
                self.live_inspector.uninit_com()

        self._uia_thread = threading.Thread(target=_uia_loop, daemon=True, name="AeroTouchUIAWorker")
        self._uia_thread.start()

    def stop_accessibility_worker(self) -> None:
        """Stops the background UIAutomation probing thread cleanly."""
        self._uia_running = False
        if self._uia_thread and self._uia_thread.is_alive():
            try:
                self._uia_thread.join(timeout=0.3)
            except Exception:
                pass
        self._uia_thread = None

    def close(self) -> None:
        """Releases all background workers and held OS inputs cleanly."""
        self._release_active_inputs_and_reset_tracking()
        self.stop_accessibility_worker()
        try:
            self.gaze_tracker.close()
        except Exception:
            pass

    def _release_active_inputs_and_reset_tracking(self) -> None:
        """
        Safely releases any held mouse button or active window drag and resets
        all temporal/tracking state on hand loss, lock, or disengage.
        """
        if self._pinch_mouse_is_down:
            self._pinch_mouse_is_down = False
            try:
                self.kernel.mouse_up(left=True)
            except Exception:
                pass
        if self.dragger.is_dragging:
            self.dragger.end_drag()

        saved_cx, saved_cy = self.ballistics.cursor_x, self.ballistics.cursor_y
        self.filter.reset()
        self.ballistics.reset()
        if self.engagement_engine.current_paradigm == TrackingParadigm.RELATIVE_CLUTCHED:
            self.ballistics.cursor_x = saved_cx
            self.ballistics.cursor_y = saved_cy
        self.scroll_ctrl.reset()
        self.swipe_detector.reset()
        self.zoom_ctrl.reset()

        self.engine.pinch_streak = 0
        self.engine.middle_pinch_streak = 0
        self.engine.is_pinching = False
        self.engine._is_pinch_holding = False
        self.engine._pinch_anchor = None
        self.engine._last_stable_cursor = None
        self.engine._cursor_history.clear()
        self.engine._prev_norm_pinch = None
        self.engine.is_fist_active = False
        self.engine.fist_streak = 0
        self.engine.fist_release_streak = 0

        self.custom_gesture_streak = 0
        self.last_custom_gesture_name = None

    def _drain_commands(self) -> None:
        """Executes queued cross-thread commands safely on the main frame thread."""
        while True:
            try:
                fn = self._command_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                pass

    def toggle_tracking_paradigm(self) -> TrackingParadigm:
        """Toggles between 1:1 Absolute Laser mode and Relative Desk/Lap Trackpad mode."""
        new_mode = (
            TrackingParadigm.RELATIVE_CLUTCHED
            if self.engagement_engine.current_paradigm == TrackingParadigm.ABSOLUTE_LASER
            else TrackingParadigm.ABSOLUTE_LASER
        )
        self.engagement_engine.set_paradigm(new_mode)
        self.use_engagement_gating = (new_mode == TrackingParadigm.RELATIVE_CLUTCHED)
        self._release_active_inputs_and_reset_tracking()
        return new_mode

    def recalibrate(self) -> None:
        """Resets all spatial filters, pointer ballistics, and dragging states."""
        self._release_active_inputs_and_reset_tracking()
        self.dragger.reset()
        self.magnetism.clear_targets()

    def request_recalibrate(self) -> None:
        """Thread-safe recalibrate request (for Tray / background threads)."""
        self._command_queue.put(self.recalibrate)

    def request_toggle_lock(self) -> bool:
        """Thread-safe lock toggle for Tray daemon."""
        self.is_locked = not self.is_locked
        if self.is_locked:
            self._command_queue.put(self._release_active_inputs_and_reset_tracking)
        return self.is_locked

    def apply_context_profile(self, recommendations: Dict[str, any]) -> None:
        """
        Queues live parameter updates from background intelligence threads
        so they apply atomically on the main frame loop.
        """
        def _apply():
            if "deadband" in recommendations:
                self.filter.deadband = max(0.001, min(0.008, float(recommendations["deadband"])))
            if "ballistics_precision_gain" in recommendations:
                self.ballistics.precision_gain = max(0.3, min(0.8, float(recommendations["ballistics_precision_gain"])))
            if "ballistics_max_multiplier" in recommendations:
                self.ballistics.max_multiplier = max(1.5, min(2.5, float(recommendations["ballistics_max_multiplier"])))
            if "scroll_sensitivity" in recommendations:
                self.scroll_ctrl.sensitivity = max(8.0, min(25.0, float(recommendations["scroll_sensitivity"])))
            reasoning = recommendations.get("reasoning", "")
            if reasoning:
                print(f"[AeroTouch Vision]: Context adaptation applied — {reasoning}")

        self._command_queue.put(_apply)

    def attach_air_canvas(self, air_canvas) -> None:
        """Attaches live desktop AirCanvas overlay instance."""
        self.air_canvas = air_canvas

    def handle_voice_intent(self, intent: str) -> Optional[str]:
        """
        Executes multimodal voice intents directly through the OS kernel bridge.
        Returns the name of the executed action or None.
        """
        action = None
        if intent == "VOICE_COPY":
            self.kernel.hotkey(VirtualKey.VK_CONTROL, ord('C'))
            action = "VOICE_COPY"
        elif intent == "VOICE_PASTE":
            self.kernel.hotkey(VirtualKey.VK_CONTROL, ord('V'))
            action = "VOICE_PASTE"
        elif intent == "VOICE_UNDO":
            self.kernel.hotkey(VirtualKey.VK_CONTROL, ord('Z'))
            action = "VOICE_UNDO"
        elif intent == "VOICE_CLOSE_WINDOW":
            self.kernel.hotkey(VirtualKey.VK_MENU, VirtualKey.VK_F4)
            action = "VOICE_CLOSE_WINDOW"
        elif intent == "VOICE_MAXIMIZE":
            self.kernel.hotkey(VirtualKey.VK_LWIN, VirtualKey.VK_UP)
            action = "VOICE_MAXIMIZE"
        elif intent == "VOICE_MINIMIZE":
            self.kernel.hotkey(VirtualKey.VK_LWIN, VirtualKey.VK_DOWN)
            action = "VOICE_MINIMIZE"
        elif intent == "VOICE_TASK_VIEW":
            self.kernel.hotkey(VirtualKey.VK_LWIN, VirtualKey.VK_TAB)
            action = "VOICE_TASK_VIEW"
        elif intent == "VOICE_SCREENSHOT":
            self.kernel.hotkey(VirtualKey.VK_LWIN, VirtualKey.VK_SHIFT, ord('S'))
            action = "VOICE_SCREENSHOT"
        elif intent == "VOICE_TOGGLE_LASER":
            if self.air_canvas:
                self.air_canvas.set_laser(not self.air_canvas.laser_enabled)
                action = "VOICE_LASER_TOGGLED"
        elif intent == "VOICE_TOGGLE_DRAW":
            if self.air_canvas:
                self.air_canvas.set_drawing(not self.air_canvas.drawing_enabled)
                action = "VOICE_DRAW_TOGGLED"
        elif intent == "VOICE_CLEAR_CANVAS":
            if self.air_canvas:
                self.air_canvas.clear()
                action = "VOICE_CANVAS_CLEARED"
        elif intent == "VOICE_PAUSE":
            self.is_locked = True
            if hasattr(self, "_command_queue"):
                self._command_queue.put(self._release_active_inputs_and_reset_tracking)
            action = "VOICE_SYSTEM_PAUSED"
            play_chime_async(is_lock=True)
        elif intent == "VOICE_RESUME":
            self.is_locked = False
            action = "VOICE_SYSTEM_RESUMED"
            play_chime_async(is_lock=False)

        return action

    def process_spatial_frame(
        self,
        right_hand: Optional[HandLandmarks],
        left_hand: Optional[HandLandmarks],
        timestamp: Optional[float] = None
    ) -> Dict[str, any]:
        """
        Executes a single end-to-end spatial frame:
        1. Drains queued thread-safe commands.
        2. Evaluates Shaka Lock / Unlock & Left Hand Modifier Mode.
        3. Applies 2-stage 1-Euro + Velocity CD Gain filtering (bypassed during pre-pinch freeze).
        4. Dispatches Win32 Mouse & Keyboard inputs with strict down/up symmetry.
        """
        if timestamp is None:
            timestamp = time.perf_counter()

        self._drain_commands()

        # Step 0: Shaka (🤙) Gesture Lock / Unlock State Machine
        shaka_detected = False
        if right_hand is not None and GestureMath.is_shaka(right_hand):
            shaka_detected = True
        elif left_hand is not None and GestureMath.is_shaka(left_hand):
            shaka_detected = True

        toggle_action = None
        if shaka_detected:
            if (timestamp - self.last_lock_toggle_time) > self.lock_cooldown:
                self.shaka_streak += 1
                if self.shaka_streak >= self.shaka_required_frames:
                    self.is_locked = not self.is_locked
                    self.last_lock_toggle_time = timestamp
                    self.shaka_streak = 0
                    toggle_action = "AEROTOUCH_LOCKED" if self.is_locked else "AEROTOUCH_UNLOCKED"
                    play_chime_async(is_lock=self.is_locked)
        else:
            self.shaka_streak = max(0, self.shaka_streak - 2)

        lock_progress = min(1.0, self.shaka_streak / max(1, self.shaka_required_frames))

        # If system is LOCKED, release any held inputs and freeze all spatial inputs completely
        if self.is_locked:
            self._release_active_inputs_and_reset_tracking()
            return {
                "system_state": "LOCKED",
                "lock_progress": lock_progress,
                "mode": "PAUSED",
                "cursor_pos": None,
                "action_executed": toggle_action or ("HOLDING_SHAKA" if lock_progress > 0 else None),
                "action_state": None
            }

        # Step 1: Left-hand modifier mode (with 2-frame hysteresis)
        left_mode = self.engine.evaluate_left_modifier(left_hand)

        result_summary = {
            "system_state": "ACTIVE",
            "lock_progress": lock_progress,
            "mode": left_mode.name,
            "cursor_pos": None,
            "action_executed": toggle_action,
            "action_state": None
        }

        # Step 2: Right-hand execution
        if right_hand is not None:
            # Optional Palm-Normal Midas-Touch Gating (active in Relative Trackpad Mode or when enabled)
            if self.use_engagement_gating:
                engaged, _eng_conf = self.engagement_engine.evaluate_engagement(right_hand)
                if not engaged:
                    self._release_active_inputs_and_reset_tracking()
                    result_summary["mode"] = "DISENGAGED"
                    return result_summary

            # Refresh active application preset periodically (~0.5s)
            if (timestamp - self._last_preset_refresh_time) > 0.5:
                try:
                    self.app_presets.update_active_window()
                except Exception:
                    pass
                self._last_preset_refresh_time = timestamp
            active_preset = self.app_presets.get_active_preset()

            action_state = self.engine.evaluate_right_action(right_hand, now=timestamp)
            result_summary["action_state"] = action_state
            norm_x = action_state["cursor_x"]
            norm_y = action_state["cursor_y"]

            # Relative Desk/Lap Trackpad Mode (delta wrist/finger clutching)
            is_relative = (self.engagement_engine.current_paradigm == TrackingParadigm.RELATIVE_CLUTCHED)
            if is_relative:
                dx_rel, dy_rel = self.engagement_engine.compute_relative_delta(right_hand)
                sens = active_preset.pointer_sensitivity
                self.ballistics.cursor_x = max(0.0, min(1.0, self.ballistics.cursor_x + dx_rel * sens))
                self.ballistics.cursor_y = max(0.0, min(1.0, self.ballistics.cursor_y + dy_rel * sens))
                norm_x, norm_y = self.ballistics.cursor_x, self.ballistics.cursor_y

            # Optional Gaze + Hand Hybrid Coarse Assist ("Look + Pinch")
            if self.gaze_tracker.available:
                norm_x, norm_y = self.gaze_tracker.blend_with_hand(norm_x, norm_y)

            # Stage 1: Adaptive 1-Euro Filter + Deadband Noise Gate
            smooth_x, smooth_y = self.filter.filter(norm_x, norm_y, timestamp=timestamp)

            # Stage 2: Velocity-Dependent CD Gain Ballistics (bypassed during pre-pinch freeze/tap or relative mode)
            if is_relative or ((action_state.get("approaching_pinch") or action_state.get("is_pinching")) and not action_state.get("is_pinch_holding")):
                accel_x, accel_y = smooth_x, smooth_y
            else:
                accel_x, accel_y = self.ballistics.apply(smooth_x, smooth_y, timestamp=timestamp)

            # Stage 3: Dynamic Ergonomic Reach & Screen Space Mapping
            self.mapper.update_ergonomics(GestureMath.hand_scale(right_hand))
            screen_x, screen_y = self.mapper.map_to_screen(accel_x, accel_y)

            # Feed async UIAutomation worker without blocking the hot path
            with self._uia_lock:
                self._uia_target_point = (screen_x, screen_y)

            # Sub-Pixel UI Magnetism (Apple visionOS gravitational attraction)
            screen_x, screen_y, locked_target = self.magnetism.apply_magnetism(
                screen_x, screen_y, cursor_speed=self.ballistics.current_speed
            )
            if locked_target and locked_target != self._last_locked_ui_target:
                self.haptics.trigger(HapticCue.SNAP_PING)
            self._last_locked_ui_target = locked_target

            result_summary["cursor_pos"] = (screen_x, screen_y)
            result_summary["magnetic_lock"] = locked_target
            result_summary["app_preset"] = active_preset.name

            # Two-Finger Kinetic Scroll with Momentum Decay + App Preset Multiplier
            is_scroll = action_state.get("is_scroll", False)
            scroll_y = action_state.get("scroll_y", norm_y)
            scroll_steps = self.scroll_ctrl.update(is_scroll, scroll_y, timestamp=timestamp)
            if scroll_steps != 0 and active_preset.scroll_multiplier != 1.0:
                scaled = int(round(scroll_steps * active_preset.scroll_multiplier))
                scroll_steps = scaled if scaled != 0 else scroll_steps

            # Bimanual Spatial Zoom (Ctrl + Wheel) — requires POINTER_NAV + both hands pinched
            zoom_active_now = False
            if left_hand is not None and left_mode == HandMode.POINTER_NAV and not is_scroll and not action_state.get("is_fist"):
                zoom_steps = self.zoom_ctrl.update(right_hand, left_hand, timestamp=timestamp)
                zoom_active_now = self.zoom_ctrl.is_active
                if zoom_steps != 0:
                    self.kernel.zoom(zoom_steps)
                    result_summary["action_executed"] = f"BIMANUAL_ZOOM_{zoom_steps}"
            else:
                self.zoom_ctrl.reset()

            # 3-Finger Fluid Desktop & Mission Control Swipes (only when in POINTER_NAV and not pinching/fist/scrolling)
            is_three_finger_pose = GestureMath.is_three_fingers(right_hand)
            if (
                left_mode == HandMode.POINTER_NAV
                and not is_scroll
                and not action_state.get("is_fist")
                and not action_state.get("is_pinching")
                and not action_state.get("approaching_pinch")
                and not zoom_active_now
            ):
                swipe = self.swipe_detector.update(right_hand, timestamp=timestamp)
                if swipe:
                    if swipe == "SWIPE_UP":
                        self.kernel.hotkey(VirtualKey.VK_LWIN, VirtualKey.VK_TAB)
                        result_summary["action_executed"] = "TASK_VIEW"
                    elif swipe == "SWIPE_DOWN":
                        self.kernel.hotkey(VirtualKey.VK_LWIN, VirtualKey.VK_D)
                        result_summary["action_executed"] = "SHOW_DESKTOP"
                    elif swipe == "SWIPE_LEFT":
                        self.kernel.hotkey(VirtualKey.VK_LWIN, VirtualKey.VK_CONTROL, VirtualKey.VK_LEFT)
                        result_summary["action_executed"] = "DESKTOP_PREV"
                    elif swipe == "SWIPE_RIGHT":
                        self.kernel.hotkey(VirtualKey.VK_LWIN, VirtualKey.VK_CONTROL, VirtualKey.VK_RIGHT)
                        result_summary["action_executed"] = "DESKTOP_NEXT"
            else:
                self.swipe_detector.reset()

            if is_scroll:
                if scroll_steps != 0:
                    self.kernel.scroll(scroll_steps)
                    self.haptics.trigger(HapticCue.SCROLL_RATCHET)
                    result_summary["action_executed"] = f"TWO_FINGER_SCROLL_{scroll_steps}"
            else:
                if scroll_steps != 0:
                    self.kernel.scroll(scroll_steps)
                    self.haptics.trigger(HapticCue.SCROLL_RATCHET)
                    result_summary["action_executed"] = f"KINETIC_SCROLL_{scroll_steps}"

                # Move cursor only during normal pointing (not during 3-finger swipe, volume slider, or bimanual zoom)
                if not is_three_finger_pose and left_mode != HandMode.MEDIA_CONTROL and not zoom_active_now:
                    self.kernel.move_cursor(screen_x, screen_y)

            # AirCanvas Real-Time Inking & Laser Reticle
            is_air_drawing = bool(self.air_canvas and getattr(self.air_canvas, "drawing_enabled", False))
            if self.air_canvas:
                is_draw_down = action_state.get("is_pinching", False)
                self.air_canvas.update_cursor(screen_x, screen_y, is_drawing_down=is_draw_down)

            # Continuous Media Scalar Control (Volume)
            if left_mode == HandMode.MEDIA_CONTROL:
                vol = self.media_ctrl.apply_volume(action_state["pinch_distance"])
                if vol is not None:
                    result_summary["action_executed"] = f"VOLUME_SCALAR_{int(vol * 100)}"

            # Fist-based Spatial Window Dragging
            fist_ev = action_state.get("fist_event")
            if fist_ev == "DRAG_START":
                hwnd = self.kernel.get_target_window_at_point_or_foreground(screen_x, screen_y)
                if hwnd:
                    if hasattr(self.kernel, "is_window_maximized") and self.kernel.is_window_maximized(hwnd) is True:
                        self.kernel.restore_window(hwnd)
                    rect = self.kernel.get_window_rect(hwnd)
                    self.dragger.start_drag(hwnd, rect, screen_x, screen_y)
                    result_summary["action_executed"] = "WINDOW_DRAG_START"
            elif action_state.get("is_fist") and self.dragger.is_dragging:
                hwnd, new_x, new_y, w, h = self.dragger.update_drag(screen_x, screen_y)
                if hwnd:
                    self.kernel.move_window(hwnd, new_x, new_y, w, h)
                    result_summary["action_executed"] = "WINDOW_DRAG_MOVE"
            elif fist_ev == "DRAG_END" and self.dragger.is_dragging:
                self.dragger.end_drag()
                result_summary["action_executed"] = "WINDOW_DRAG_END"

            # Handle Actions & Left-Hand Compound Modifiers
            if action_state["click_event"] == "LEFT_CLICK":
                self.haptics.trigger(HapticCue.MECHANICAL_CLICK)
                if left_mode == HandMode.WINDOW_SNAP:
                    if timestamp - self.last_snap_time > 0.5:
                        direction = GestureMath.get_snap_direction(right_hand)
                        if direction == "UP":
                            self.kernel.hotkey(VirtualKey.VK_LWIN, VirtualKey.VK_UP)
                            result_summary["action_executed"] = "WINDOW_MAXIMIZE"
                        elif direction == "DOWN":
                            self.kernel.hotkey(VirtualKey.VK_LWIN, VirtualKey.VK_DOWN)
                            result_summary["action_executed"] = "WINDOW_MINIMIZE"
                        elif direction == "RIGHT":
                            self.kernel.hotkey(VirtualKey.VK_LWIN, VirtualKey.VK_RIGHT)
                            result_summary["action_executed"] = "WINDOW_SNAP_RIGHT"
                        else:
                            self.kernel.hotkey(VirtualKey.VK_LWIN, VirtualKey.VK_LEFT)
                            result_summary["action_executed"] = "WINDOW_SNAP_LEFT"
                        self.last_snap_time = timestamp
                elif left_mode == HandMode.DESKTOP_SWITCH:
                    self.kernel.hotkey(VirtualKey.VK_LWIN, VirtualKey.VK_CONTROL, VirtualKey.VK_RIGHT)
                    result_summary["action_executed"] = "DESKTOP_NEXT"
                elif left_mode == HandMode.MEDIA_CONTROL or zoom_active_now or is_air_drawing:
                    pass
                else:
                    # Seamless physical mouse semantics: press down on confirm, release on unpinch
                    # (avoids firing a duplicate click before drag-and-drop!)
                    self._pinch_mouse_is_down = True
                    self.kernel.mouse_down(left=True)
                    result_summary["action_executed"] = "MOUSE_LEFT_CLICK"

            elif action_state["right_click_event"] == "RIGHT_CLICK" and left_mode == HandMode.POINTER_NAV and not zoom_active_now and not is_air_drawing:
                self.haptics.trigger(HapticCue.MECHANICAL_CLICK)
                self.kernel.click(left=False)
                result_summary["action_executed"] = "MOUSE_RIGHT_CLICK"

            # Pinch-and-Hold Drag-and-Drop / Text Selection (strict down/up symmetry)
            pinch_hold_ev = action_state.get("pinch_hold_event")
            if pinch_hold_ev == "PINCH_DOWN" and left_mode == HandMode.POINTER_NAV and not zoom_active_now and not is_air_drawing:
                if not self._pinch_mouse_is_down:
                    self._pinch_mouse_is_down = True
                    self.kernel.mouse_down(left=True)
                result_summary["action_executed"] = "MOUSE_PINCH_HOLD_START"
            elif pinch_hold_ev == "PINCH_UP" and self._pinch_mouse_is_down:
                self._pinch_mouse_is_down = False
                self.kernel.mouse_up(left=True)
                result_summary["action_executed"] = "MOUSE_PINCH_HOLD_END"
            elif not action_state.get("is_pinching") and self._pinch_mouse_is_down:
                # Normal quick tap release before hold_threshold_seconds
                self._pinch_mouse_is_down = False
                self.kernel.mouse_up(left=True)

            # Check Custom Few-Shot Gestures (e.g. Media, Hotkey, Screenshot)
            if (
                not is_scroll
                and not action_state.get("is_fist")
                and not action_state.get("click_event")
                and not action_state.get("right_click_event")
            ):
                custom_match = self.custom_engine.classify(right_hand)
                if custom_match is not None:
                    c_name, _c_sim, c_meta = custom_match
                    if c_name == self.last_custom_gesture_name:
                        self.custom_gesture_streak += 1
                    else:
                        self.custom_gesture_streak = 1
                        self.last_custom_gesture_name = c_name

                    if self.custom_gesture_streak >= 3 and (timestamp - self.last_custom_gesture_time) > 0.8:
                        action_type = c_meta.get("action", "HOTKEY")
                        action_param = c_meta.get("action_param")
                        self.kernel.execute_named_action(action_type, action_param)
                        result_summary["action_executed"] = f"CUSTOM_GESTURE_{c_name}"
                        self.last_custom_gesture_time = timestamp
                else:
                    self.custom_gesture_streak = 0
                    self.last_custom_gesture_name = None
        else:
            # Tracking lost / Hand absent: safely release held inputs and reset spatial state
            self._release_active_inputs_and_reset_tracking()

        return result_summary
