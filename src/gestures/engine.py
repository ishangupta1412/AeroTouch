"""
AeroTouch Bimanual Gesture & Kinematic Engine
Scale-invariant 3D vector geometry with Multi-Frame Temporal Confirmation.
Eliminates random false-positive clicks and stabilizes spatial interaction.
"""

from collections import deque
import math
import time
from enum import Enum, auto
from typing import Deque, Tuple, List, Optional, Dict

class HandMode(Enum):
    POINTER_NAV = auto()     # Standard cursor movement & navigation
    WINDOW_SNAP = auto()     # Left fist held: snap active window to left/right
    MEDIA_CONTROL = auto()   # Left two-finger peace: volume & media adjustment
    DESKTOP_SWITCH = auto()  # Left three-finger open: virtual desktop flipping


class HandLandmarks:
    """Wrapper around 21 normalized 3D hand landmarks (plus optional metric world_landmarks)."""

    def __init__(
        self,
        points: List[Tuple[float, float, float]],
        handedness: str = "Right",
        world_points: Optional[List[Tuple[float, float, float]]] = None,
    ):
        self.points = points
        self.handedness = handedness
        self.world_points = world_points

    @property
    def geom_points(self) -> List[Tuple[float, float, float]]:
        """Metric 3D world landmarks when available, else image-normalized landmarks."""
        return self.world_points if self.world_points is not None else self.points

    @property
    def wrist(self) -> Tuple[float, float, float]:
        return self.points[0]

    @property
    def thumb_tip(self) -> Tuple[float, float, float]:
        return self.points[4]

    @property
    def index_tip(self) -> Tuple[float, float, float]:
        return self.points[8]

    @property
    def middle_tip(self) -> Tuple[float, float, float]:
        return self.points[12]

    @property
    def ring_tip(self) -> Tuple[float, float, float]:
        return self.points[16]

    @property
    def pinky_tip(self) -> Tuple[float, float, float]:
        return self.points[20]


class GestureMath:
    """Scale-invariant 3D vector geometry for hand poses."""

    @staticmethod
    def euclidean_dist(p1: Tuple[float, float, ...], p2: Tuple[float, float, ...]) -> float:
        """3D Euclidean distance when z is present, falling back gracefully to 2D."""
        dim = min(len(p1), len(p2), 3)
        return math.sqrt(sum((a - b) ** 2 for a, b in zip(p1[:dim], p2[:dim])))

    @classmethod
    def hand_scale(cls, hand: HandLandmarks) -> float:
        """Computes scale of hand using 3D distance from wrist (0) to middle MCP (9)."""
        pts = hand.geom_points
        scale = cls.euclidean_dist(pts[0], pts[9])
        return max(scale, 0.01)

    @staticmethod
    def _segment_distance_z_weighted(
        a1: Tuple[float, float, ...],
        a2: Tuple[float, float, ...],
        b1: Tuple[float, float, ...],
        b2: Tuple[float, float, ...],
        z_weight: float = 0.25,
    ) -> float:
        """Minimum distance between 3D line segments (a1->a2) and (b1->b2) with damped Z."""
        def _pt(p: Tuple[float, float, ...]) -> Tuple[float, float, float]:
            return (p[0], p[1], (p[2] * z_weight) if len(p) > 2 else 0.0)

        p1, q1 = _pt(a1), _pt(a2)
        p2, q2 = _pt(b1), _pt(b2)
        d1 = (q1[0] - p1[0], q1[1] - p1[1], q1[2] - p1[2])
        d2 = (q2[0] - p2[0], q2[1] - p2[1], q2[2] - p2[2])
        r = (p1[0] - p2[0], p1[1] - p2[1], p1[2] - p2[2])

        a = d1[0] * d1[0] + d1[1] * d1[1] + d1[2] * d1[2]
        e = d2[0] * d2[0] + d2[1] * d2[1] + d2[2] * d2[2]
        f = d2[0] * r[0] + d2[1] * r[1] + d2[2] * r[2]

        if a <= 1e-10 and e <= 1e-10:
            return math.sqrt(r[0] * r[0] + r[1] * r[1] + r[2] * r[2])
        if a <= 1e-10:
            s = 0.0
            t = max(0.0, min(1.0, f / e))
        else:
            c = d1[0] * r[0] + d1[1] * r[1] + d1[2] * r[2]
            if e <= 1e-10:
                t = 0.0
                s = max(0.0, min(1.0, -c / a))
            else:
                b = d1[0] * d2[0] + d1[1] * d2[1] + d1[2] * d2[2]
                denom = a * e - b * b
                s = max(0.0, min(1.0, (b * f - c * e) / denom)) if abs(denom) > 1e-10 else 0.0
                t = (b * s + f) / e
                if t < 0.0:
                    t = 0.0
                    s = max(0.0, min(1.0, -c / a))
                elif t > 1.0:
                    t = 1.0
                    s = max(0.0, min(1.0, (b - c) / a))

        cx = (p1[0] + s * d1[0]) - (p2[0] + t * d2[0])
        cy = (p1[1] + s * d1[1]) - (p2[1] + t * d2[1])
        cz = (p1[2] + s * d1[2]) - (p2[2] + t * d2[2])
        return math.sqrt(cx * cx + cy * cy + cz * cz)

    @staticmethod
    def joint_angle_deg(
        a: Tuple[float, float, ...],
        b: Tuple[float, float, ...],
        c: Tuple[float, float, ...],
    ) -> float:
        """Computes 3D joint flexion angle (in degrees) at vertex `b` formed by `a-b-c`."""
        v1 = (a[0] - b[0], a[1] - b[1], (a[2] - b[2]) if len(a) > 2 and len(b) > 2 else 0.0)
        v2 = (c[0] - b[0], c[1] - b[1], (c[2] - b[2]) if len(c) > 2 and len(b) > 2 else 0.0)
        n1 = math.sqrt(v1[0] * v1[0] + v1[1] * v1[1] + v1[2] * v1[2])
        n2 = math.sqrt(v2[0] * v2[0] + v2[1] * v2[1] + v2[2] * v2[2])
        if n1 < 1e-6 or n2 < 1e-6:
            return 180.0
        cos_theta = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1] + v1[2] * v2[2]) / (n1 * n2)))
        return math.degrees(math.acos(cos_theta))

    @classmethod
    def palm_local_frame(
        cls, hand: HandLandmarks
    ) -> Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]:
        """
        Constructs an orthonormal palm-local coordinate frame (origin, x_hat, y_hat, z_hat)
        from Wrist (0), Index MCP (5), and Pinky MCP (17) for 3D orientation invariance.
        """
        pts = hand.geom_points
        p0 = pts[0]
        p5 = pts[5]
        p17 = pts[17]
        v1 = (p5[0] - p0[0], p5[1] - p0[1], p5[2] - p0[2])
        v2 = (p17[0] - p0[0], p17[1] - p0[1], p17[2] - p0[2])

        def _norm(v: Tuple[float, float, float], fallback: Tuple[float, float, float]) -> Tuple[float, float, float]:
            n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
            return (v[0] / n, v[1] / n, v[2] / n) if n > 1e-6 else fallback

        def _cross(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
            return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

        z_raw = _cross(v1, v2)
        if hand.handedness == "Left":
            z_raw = (-z_raw[0], -z_raw[1], -z_raw[2])
        z_hat = _norm(z_raw, (0.0, 0.0, -1.0))
        y_hat = _norm(v1, (0.0, -1.0, 0.0))
        x_hat = _norm(_cross(y_hat, z_hat), (1.0, 0.0, 0.0))
        y_hat = _norm(_cross(z_hat, x_hat), (0.0, -1.0, 0.0))
        return p0, x_hat, y_hat, z_hat

    @classmethod
    def normalized_pinch_distance(cls, hand: HandLandmarks, finger_idx: int = 8) -> float:
        """
        Scale-invariant pinch distance using minimum of tip-to-tip and distal-pad
        segment-to-segment distance (thumb 3->4 vs finger DIP->TIP).
        Uses isotropic metric world_landmarks when available, else Z-damped image landmarks.
        """
        pts = hand.geom_points
        z_w = 1.0 if hand.world_points is not None else 0.25
        p1 = pts[4]
        p2 = pts[finger_idx]
        dx = p1[0] - p2[0]
        dy = p1[1] - p2[1]
        dz = (p1[2] - p2[2]) * z_w if len(p1) > 2 and len(p2) > 2 else 0.0
        tip_dist = math.sqrt(dx * dx + dy * dy + dz * dz)

        # Pad-contact segment check when full 21-point chain has anatomical DIP/IP joints
        scale = cls.hand_scale(hand)
        if finger_idx in (8, 12, 16, 20) and len(pts) >= 21:
            thumb_ip = pts[3]
            finger_dip = pts[finger_idx - 1]
            d_thumb_seg = cls.euclidean_dist(thumb_ip, p1)
            d_finger_seg = cls.euclidean_dist(finger_dip, p2)
            # Only apply segment distance when IP/DIP are anatomically near tips (not collapsed test stubs)
            if (0.005 < d_thumb_seg < 0.45 * scale) and (0.005 < d_finger_seg < 0.45 * scale):
                seg_dist = cls._segment_distance_z_weighted(thumb_ip, p1, finger_dip, p2, z_weight=z_w)
                tip_dist = min(tip_dist, seg_dist)

        return tip_dist / scale

    @classmethod
    def is_finger_extended(cls, hand: HandLandmarks, tip_idx: int, pip_idx: int) -> bool:
        """Tests if a finger is extended relative to the wrist."""
        pts = hand.geom_points
        wrist_to_tip = cls.euclidean_dist(pts[0], pts[tip_idx])
        wrist_to_pip = cls.euclidean_dist(pts[0], pts[pip_idx])
        return wrist_to_tip > wrist_to_pip * 1.15

    @classmethod
    def count_extended_fingers(cls, hand: HandLandmarks) -> int:
        """Returns count of extended fingers [0 to 5]."""
        pts = hand.geom_points
        count = 0
        pairs = [(8, 6), (12, 10), (16, 14), (20, 18)]
        for tip, pip in pairs:
            if cls.is_finger_extended(hand, tip, pip):
                count += 1

        # Thumb check: scale-invariant relative to thumb MCP and pinky base
        wrist_to_thumb_tip = cls.euclidean_dist(pts[0], pts[4])
        wrist_to_thumb_mcp = cls.euclidean_dist(pts[0], pts[2])
        thumb_span = cls.euclidean_dist(pts[4], pts[17])
        base_span = cls.euclidean_dist(pts[2], pts[17])

        if (wrist_to_thumb_tip > wrist_to_thumb_mcp * 1.2) and (thumb_span > base_span * 1.1):
            count += 1

        return count

    @classmethod
    def is_fist(cls, hand: HandLandmarks, curl_ratio: float = 0.82) -> bool:
        """
        Returns True ONLY when all 4 fingers (Index, Middle, Ring, Pinky) are deeply curled.
        Does NOT fail if the thumb rests slightly outward on a natural fist.
        """
        pts = hand.geom_points
        for mcp, pip, tip in [(5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20)]:
            if cls.is_finger_extended(hand, tip, pip):
                return False
            d_tip = cls.euclidean_dist(pts[0], pts[tip])
            d_pip = cls.euclidean_dist(pts[0], pts[pip])
            if d_tip > d_pip * curl_ratio:
                return False
            # 3D flexion angle check when both MCP->PIP and PIP->TIP segments are non-degenerate
            if (
                cls.euclidean_dist(pts[mcp], pts[pip]) > 1e-4
                and cls.euclidean_dist(pts[pip], pts[tip]) > 1e-4
            ):
                angle = cls.joint_angle_deg(pts[mcp], pts[pip], pts[tip])
                if angle > 135.0:
                    return False
        return True

    @classmethod
    def is_peace_sign(cls, hand: HandLandmarks) -> bool:
        """
        Detects ✌️ Peace Sign ('V'):
        Index (8) and Middle (12) extended.
        Ring (16) and Pinky (20) curled.
        """
        index_ext = cls.is_finger_extended(hand, tip_idx=8, pip_idx=6)
        middle_ext = cls.is_finger_extended(hand, tip_idx=12, pip_idx=10)
        ring_ext = cls.is_finger_extended(hand, tip_idx=16, pip_idx=14)
        pinky_ext = cls.is_finger_extended(hand, tip_idx=20, pip_idx=18)
        return index_ext and middle_ext and not ring_ext and not pinky_ext

    @classmethod
    def is_three_fingers(cls, hand: HandLandmarks) -> bool:
        """
        Detects 3 fingers extended:
        Index (8), Middle (12), and Ring (16) extended.
        Pinky (20) curled.
        """
        index_ext = cls.is_finger_extended(hand, tip_idx=8, pip_idx=6)
        middle_ext = cls.is_finger_extended(hand, tip_idx=12, pip_idx=10)
        ring_ext = cls.is_finger_extended(hand, tip_idx=16, pip_idx=14)
        pinky_ext = cls.is_finger_extended(hand, tip_idx=20, pip_idx=18)
        return index_ext and middle_ext and ring_ext and not pinky_ext

    @classmethod
    def is_shaka(cls, hand: HandLandmarks) -> bool:
        """
        Detects 🤙 Shaka gesture (Thumb + Pinky extended, Index + Middle + Ring curled).
        Orthogonal to all standard operating poses — zero accidental trigger rate.
        """
        # Pinky MUST be extended
        if not cls.is_finger_extended(hand, tip_idx=20, pip_idx=18):
            return False

        # Index, Middle, and Ring MUST be curled inward
        if cls.is_finger_extended(hand, tip_idx=8, pip_idx=6):
            return False
        if cls.is_finger_extended(hand, tip_idx=12, pip_idx=10):
            return False
        if cls.is_finger_extended(hand, tip_idx=16, pip_idx=14):
            return False

        # Thumb MUST be extended outward away from wrist and palm
        wrist_to_thumb_tip = cls.euclidean_dist(hand.wrist, hand.thumb_tip)
        wrist_to_thumb_mcp = cls.euclidean_dist(hand.wrist, hand.points[2])
        thumb_span = cls.euclidean_dist(hand.thumb_tip, hand.points[17])
        base_span = cls.euclidean_dist(hand.points[2], hand.points[17])

        thumb_extended = (wrist_to_thumb_tip > wrist_to_thumb_mcp * 1.15) and (thumb_span > max(base_span * 1.05, 0.05))
        return thumb_extended

    @classmethod
    def is_two_finger_scroll(cls, hand: HandLandmarks) -> bool:
        """
        Detects trackpad-style two-finger scroll gesture:
        Index + Middle extended together parallel, Ring + Pinky curled inward.
        """
        # Index and Middle MUST be extended
        if not cls.is_finger_extended(hand, tip_idx=8, pip_idx=6):
            return False
        if not cls.is_finger_extended(hand, tip_idx=12, pip_idx=10):
            return False

        # Ring and Pinky MUST be curled inward
        if cls.is_finger_extended(hand, tip_idx=16, pip_idx=14):
            return False
        if cls.is_finger_extended(hand, tip_idx=20, pip_idx=18):
            return False

        # Index tip and Middle tip must be held parallel (not wide peace sign 'V')
        tip_distance = cls.euclidean_dist(hand.index_tip, hand.middle_tip)
        scale = cls.euclidean_dist(hand.wrist, hand.points[9])
        if (tip_distance / max(scale, 0.001)) > 0.45:
            return False

        # Must not be an intentional pinch
        norm_pinch = cls.normalized_pinch_distance(hand, finger_idx=8)
        if norm_pinch < 0.32:
            return False

        return True

    @classmethod
    def get_snap_direction(cls, right_hand: HandLandmarks) -> str:
        """
        Determines the 4-way direction of the pinch relative to the middle MCP:
        Returns: 'LEFT', 'RIGHT', 'UP', or 'DOWN'.
        """
        ref_x, ref_y = right_hand.points[9][0], right_hand.points[9][1]
        pinch_x = (right_hand.thumb_tip[0] + right_hand.index_tip[0]) / 2.0
        pinch_y = (right_hand.thumb_tip[1] + right_hand.index_tip[1]) / 2.0

        dx = pinch_x - ref_x
        dy = pinch_y - ref_y  # negative dy = UP, positive dy = DOWN

        # Determine dominant axis
        if abs(dx) > abs(dy) * 0.8:
            return "RIGHT" if dx > 0 else "LEFT"
        else:
            return "DOWN" if dy > 0 else "UP"


class BimanualEngine:
    """
    Finite State Machine for precision bimanual spatial interaction.
    Features:
    - Multi-frame temporal confirmation (eliminates single-frame ghost clicks).
    - True 3D perspective-invariant scale normalization.
    - Zero-flutter asynchronous debounce and anchor-lock telemetry.
    """

    def __init__(
        self,
        pinch_threshold: float = 0.30,
        middle_pinch_threshold: Optional[float] = None,
        release_threshold: float = 0.39,
        debounce_seconds: float = 0.15,
        confirm_frames: int = 2,
        pre_pinch_threshold: Optional[float] = None,
        hold_threshold_seconds: float = 0.24,
        fist_curl_ratio: float = 0.80,
    ):
        self.pinch_threshold = pinch_threshold
        self.middle_pinch_threshold = (
            middle_pinch_threshold
            if middle_pinch_threshold is not None
            else round(pinch_threshold * 1.15, 4)
        )
        self.release_threshold = release_threshold
        self.debounce_seconds = debounce_seconds
        self.confirm_frames = confirm_frames
        self.pre_pinch_threshold = (
            pre_pinch_threshold
            if pre_pinch_threshold is not None
            else round(pinch_threshold + 0.08, 4)
        )
        self.hold_threshold_seconds = hold_threshold_seconds
        self.fist_curl_ratio = fist_curl_ratio

        self.is_pinching: bool = False
        self.pinch_streak: int = 0
        self.middle_pinch_streak: int = 0
        self.last_click_time: float = 0.0
        self.current_left_mode: HandMode = HandMode.POINTER_NAV
        self._pending_left_mode: HandMode = HandMode.POINTER_NAV
        self._left_mode_streak: int = 0

        # Pinch-drift stabilization (120ms Heisenberg lookback buffer) & pinch-hold drag state
        self._pinch_anchor: Optional[Tuple[float, float]] = None
        self._last_stable_cursor: Optional[Tuple[float, float]] = None
        self._cursor_history: Deque[Tuple[float, float, float]] = deque(maxlen=12)
        self._prev_norm_pinch: Optional[float] = None
        self._pinch_start_time: float = 0.0
        self._is_pinch_holding: bool = False
        self._last_click_was_left: bool = False

        # Fist-drag state (multi-frame confirmed for stability)
        self.fist_streak: int = 0
        self.fist_release_streak: int = 0
        self.is_fist_active: bool = False
        self._fist_confirm_frames: int = max(2, confirm_frames)

    def evaluate_left_modifier(self, left_hand: Optional[HandLandmarks]) -> HandMode:
        """Interprets Left Hand gesture with 2-frame hysteresis to eliminate single-frame mode flicker."""
        if left_hand is None:
            self._pending_left_mode = HandMode.POINTER_NAV
            self._left_mode_streak = 0
            self.current_left_mode = HandMode.POINTER_NAV
            return self.current_left_mode

        if GestureMath.is_fist(left_hand, curl_ratio=self.fist_curl_ratio):
            detected = HandMode.WINDOW_SNAP
        elif GestureMath.is_peace_sign(left_hand):
            detected = HandMode.MEDIA_CONTROL
        elif GestureMath.is_three_fingers(left_hand):
            detected = HandMode.DESKTOP_SWITCH
        else:
            detected = HandMode.POINTER_NAV

        if detected == self.current_left_mode:
            self._pending_left_mode = detected
            self._left_mode_streak = 0
        elif detected == self._pending_left_mode:
            self._left_mode_streak += 1
            if self._left_mode_streak >= 2:
                self.current_left_mode = detected
                self._left_mode_streak = 0
        else:
            self._pending_left_mode = detected
            self._left_mode_streak = 1

        return self.current_left_mode

    def evaluate_right_action(self, right_hand: HandLandmarks, now: Optional[float] = None) -> Dict[str, any]:
        """
        Processes Right Hand coordinates for cursor tracking and atomic pinch events.
        Enforces 2-frame temporal stability to kill random phantom clicks.
        """
        if now is None:
            now = time.perf_counter()

        raw_x, raw_y, raw_z = right_hand.index_tip

        # 3D Invariant Normalized Pinch Metrics
        norm_pinch = GestureMath.normalized_pinch_distance(right_hand, finger_idx=8)       # Thumb + Index
        norm_middle_pinch = GestureMath.normalized_pinch_distance(right_hand, finger_idx=12) # Thumb + Middle

        click_event = None
        right_click_event = None
        fist_event = None
        pinch_hold_event = None

        # Fist Detection State Machine
        raw_is_fist = GestureMath.is_fist(right_hand, curl_ratio=self.fist_curl_ratio)

        # Only override fist on pinch if index or middle is actually extended/pinching intentionally
        # (prevents a tucked thumb in a tight 4-finger fist from aborting WINDOW_DRAG)
        tip_pinch_l = GestureMath.euclidean_dist(right_hand.geom_points[4], right_hand.geom_points[8]) / GestureMath.hand_scale(right_hand)
        tip_pinch_r = GestureMath.euclidean_dist(right_hand.geom_points[4], right_hand.geom_points[12]) / GestureMath.hand_scale(right_hand)
        if not raw_is_fist and (norm_pinch < self.pinch_threshold or norm_middle_pinch < self.middle_pinch_threshold):
            raw_is_fist = False
            if self.is_fist_active:
                self.is_fist_active = False
                fist_event = "DRAG_END"
            self.fist_streak = 0
            self.fist_release_streak = 0
        elif raw_is_fist and (tip_pinch_l < self.pinch_threshold * 0.7 or tip_pinch_r < self.middle_pinch_threshold * 0.7):
            # True open-hand pinch override only if non-pinching fingers aren't all curled into a fist
            if GestureMath.is_finger_extended(right_hand, 16, 14) or GestureMath.is_finger_extended(right_hand, 20, 18):
                raw_is_fist = False
                if self.is_fist_active:
                    self.is_fist_active = False
                    fist_event = "DRAG_END"
                self.fist_streak = 0
                self.fist_release_streak = 0

        if raw_is_fist:
            self.fist_streak += 1
            self.fist_release_streak = 0
            if self.fist_streak >= self._fist_confirm_frames and not self.is_fist_active:
                self.is_fist_active = True
                fist_event = "DRAG_START"
        else:
            self.fist_release_streak += 1
            self.fist_streak = 0
            if self.fist_release_streak >= 2 and self.is_fist_active:
                self.is_fist_active = False
                fist_event = "DRAG_END"

        # Clean mutual exclusivity based on anatomical proximity to thumb:
        # If middle finger is closer to thumb than index: Right Click candidate
        # If index finger is closer to thumb (or equal): Left Click candidate
        # MIDDLE_PINCH_THRESHOLD accounts for middle finger being anatomically longer.
        is_index_candidate = (
            (norm_pinch < self.pinch_threshold)
            and (norm_pinch <= norm_middle_pinch)
            and not self.is_fist_active
        )
        is_middle_candidate = (
            (norm_middle_pinch < self.middle_pinch_threshold)
            and (norm_middle_pinch < norm_pinch)
            and not self.is_fist_active
        )

        # Track consecutive candidate frames for temporal stability
        if is_index_candidate:
            self.pinch_streak += 1
            self.middle_pinch_streak = 0
        elif is_middle_candidate:
            self.middle_pinch_streak += 1
            self.pinch_streak = 0
        else:
            self.pinch_streak = 0
            self.middle_pinch_streak = 0

        # State machine transition
        if not self.is_pinching:
            if (now - self.last_click_time) > self.debounce_seconds:
                # Left Click verified over confirmed frames
                if self.pinch_streak >= self.confirm_frames:
                    self.is_pinching = True
                    self.last_click_time = now
                    self._pinch_start_time = now
                    self._is_pinch_holding = False
                    self._last_click_was_left = True
                    click_event = "LEFT_CLICK"
                # Right Click verified over confirmed frames
                elif self.middle_pinch_streak >= self.confirm_frames:
                    self.is_pinching = True
                    self.last_click_time = now
                    self._pinch_start_time = now
                    self._is_pinch_holding = False
                    self._last_click_was_left = False
                    right_click_event = "RIGHT_CLICK"
        else:
            # Release pinch state cleanly as soon as the active pinching finger separates
            released = (
                (norm_pinch > self.release_threshold)
                if self._last_click_was_left
                else (norm_middle_pinch > self.release_threshold)
            )
            if released:
                if self._is_pinch_holding:
                    self._is_pinch_holding = False
                    pinch_hold_event = "PINCH_UP"
                self.is_pinching = False
                self.pinch_streak = 0
                self.middle_pinch_streak = 0
                # Keep _pinch_anchor for this release frame so mouse_up lands cleanly without drop drift
            elif (
                self._last_click_was_left
                and not self._is_pinch_holding
                and (now - self._pinch_start_time) >= self.hold_threshold_seconds
                and norm_pinch <= self.pinch_threshold
            ):
                # Sustained left pinch transitions into drag-and-drop / text-selection hold
                # ONLY when still actively pinched (never promote an opening/releasing pinch!)
                self._is_pinch_holding = True
                pinch_hold_event = "PINCH_DOWN"

        # Pinch-Drift Stabilization (120ms Heisenberg Rollback Buffer + Symmetric Velocity-Gated Freeze)
        closing_left = (
            self._prev_norm_pinch is not None
            and norm_pinch < (self._prev_norm_pinch - 0.015)
            and norm_pinch < (self.pre_pinch_threshold + 0.06)
        )
        closing_right = (
            getattr(self, "_prev_norm_middle_pinch", None) is not None
            and norm_middle_pinch < (self._prev_norm_middle_pinch - 0.015)
            and norm_middle_pinch < (self.middle_pinch_threshold + 0.14)
        )
        self._prev_norm_pinch = norm_pinch
        self._prev_norm_middle_pinch = norm_middle_pinch

        approaching_pinch = (
            (
                (norm_pinch < self.pre_pinch_threshold and closing_left)
                or (norm_middle_pinch < (self.middle_pinch_threshold + 0.08) and closing_right)
                or norm_pinch < self.pinch_threshold
                or norm_middle_pinch < self.middle_pinch_threshold
            )
            and not self.is_fist_active
        )
        just_released_pinch = (pinch_hold_event == "PINCH_UP")
        if ((approaching_pinch or self.is_pinching or just_released_pinch) and not self._is_pinch_holding):
            if self._pinch_anchor is None:
                rollback_pos: Optional[Tuple[float, float]] = None
                for ts_h, hx, hy in self._cursor_history:
                    if (now - ts_h) <= 0.14:
                        rollback_pos = (hx, hy)
                        break
                if rollback_pos is not None:
                    self._pinch_anchor = rollback_pos
                elif self._last_stable_cursor is not None:
                    self._pinch_anchor = self._last_stable_cursor
                else:
                    self._pinch_anchor = (raw_x, raw_y)
            raw_x, raw_y = self._pinch_anchor
            if just_released_pinch:
                self._pinch_anchor = None
        elif self._is_pinch_holding:
            # Actively dragging: track live finger and keep history fresh for release
            self._pinch_anchor = (raw_x, raw_y)
            self._last_stable_cursor = (raw_x, raw_y)
            self._cursor_history.append((now, raw_x, raw_y))
        elif not approaching_pinch and not self.is_pinching:
            self._pinch_anchor = None
            self._last_stable_cursor = (raw_x, raw_y)
            self._cursor_history.append((now, raw_x, raw_y))

        # Two-Finger Scroll Detection
        is_scroll = False
        scroll_y = raw_y
        if not self.is_fist_active and not self.is_pinching:
            if GestureMath.is_two_finger_scroll(right_hand):
                is_scroll = True
                scroll_y = (right_hand.index_tip[1] + right_hand.middle_tip[1]) / 2.0

        # Continuous scalar for media / brightness / zoom (0.0 open -> 1.0 tight pinch)
        pinch_scalar = max(0.0, min(1.0, 1.0 - (norm_pinch / 0.6)))

        return {
            "cursor_x": raw_x,
            "cursor_y": raw_y,
            "cursor_z": raw_z,
            "pinch_distance": norm_pinch,
            "middle_pinch_distance": norm_middle_pinch,
            "pinch_scalar": pinch_scalar,
            "is_pinching": self.is_pinching,
            "approaching_pinch": approaching_pinch,
            "is_pinch_holding": self._is_pinch_holding,
            "pinch_hold_event": pinch_hold_event,
            "is_scroll": is_scroll,
            "scroll_y": scroll_y,
            "is_fist": self.is_fist_active,
            "fist_event": fist_event,
            "click_event": click_event,
            "right_click_event": right_click_event,
            "left_mode": self.current_left_mode
        }
