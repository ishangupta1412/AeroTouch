"""
AeroTouch 5-Second Personal Calibration Wizard
Captures 4 brief poses (Open Hand -> Left Pinch -> Right Pinch -> Closed Fist)
to compute user-specific normalized thresholds and persist them to data/user_profile.json.
"""

from enum import Enum, auto
import json
import os
import statistics
import time
from typing import Any, Dict, List, Optional

from src.core.config import DEFAULT_PROFILE_PATH, _clamp_param
from src.gestures.engine import GestureMath, HandLandmarks


class CalibrationStage(Enum):
    OPEN_HAND = auto()
    LEFT_PINCH = auto()
    RIGHT_PINCH = auto()
    CLOSED_FIST = auto()
    COMPLETE = auto()


STAGE_PROMPTS: Dict[CalibrationStage, str] = {
    CalibrationStage.OPEN_HAND: "Hold RIGHT hand open & relaxed (1.2s)",
    CalibrationStage.LEFT_PINCH: "Pinch Thumb + INDEX finger together (1.2s)",
    CalibrationStage.RIGHT_PINCH: "Pinch Thumb + MIDDLE finger together (1.2s)",
    CalibrationStage.CLOSED_FIST: "Make a tight CLOSED FIST (1.2s)",
    CalibrationStage.COMPLETE: "Calibration complete! Profile saved.",
}


class PersonalCalibrationWizard:
    """
    Stateful 4-stage personal gesture calibration (~5 seconds total).
    Works both interactively with webcam frames and deterministically in unit tests.
    """

    def __init__(self, samples_per_stage: int = 20, profile_path: Optional[str] = None):
        self.samples_per_stage = max(5, samples_per_stage)
        self.profile_path = profile_path or DEFAULT_PROFILE_PATH
        self.stage: CalibrationStage = CalibrationStage.OPEN_HAND

        self._open_left: List[float] = []
        self._open_right: List[float] = []
        self._left_pinch: List[float] = []
        self._right_pinch: List[float] = []
        self._fist_ratios: List[float] = []

    @property
    def is_complete(self) -> bool:
        return self.stage == CalibrationStage.COMPLETE

    @property
    def prompt(self) -> str:
        return STAGE_PROMPTS[self.stage]

    @property
    def progress(self) -> float:
        """Overall [0.0, 1.0] calibration progress across all 4 stages."""
        counts = {
            CalibrationStage.OPEN_HAND: (0, len(self._open_left)),
            CalibrationStage.LEFT_PINCH: (1, len(self._left_pinch)),
            CalibrationStage.RIGHT_PINCH: (2, len(self._right_pinch)),
            CalibrationStage.CLOSED_FIST: (3, len(self._fist_ratios)),
            CalibrationStage.COMPLETE: (4, 0),
        }
        idx, cur = counts[self.stage]
        if idx >= 4:
            return 1.0
        return min(1.0, (idx + (cur / self.samples_per_stage)) / 4.0)

    def feed_frame(self, right_hand: Optional[HandLandmarks]) -> CalibrationStage:
        """
        Consumes one right-hand landmark frame for the current calibration stage.
        Pose-gated: never records open-hand frames during pinch/fist stages!
        """
        if right_hand is None or self.stage == CalibrationStage.COMPLETE:
            return self.stage

        d_left = GestureMath.normalized_pinch_distance(right_hand, finger_idx=8)
        d_right = GestureMath.normalized_pinch_distance(right_hand, finger_idx=12)

        if self.stage == CalibrationStage.OPEN_HAND:
            if d_left > 0.35 and d_right > 0.35:
                self._open_left.append(d_left)
                self._open_right.append(d_right)
                if len(self._open_left) >= self.samples_per_stage:
                    self.stage = CalibrationStage.LEFT_PINCH

        elif self.stage == CalibrationStage.LEFT_PINCH:
            if d_left < 0.38:
                self._left_pinch.append(d_left)
                if len(self._left_pinch) >= self.samples_per_stage:
                    self.stage = CalibrationStage.RIGHT_PINCH

        elif self.stage == CalibrationStage.RIGHT_PINCH:
            if d_right < 0.44 and d_right < d_left:
                self._right_pinch.append(d_right)
                if len(self._right_pinch) >= self.samples_per_stage:
                    self.stage = CalibrationStage.CLOSED_FIST

        elif self.stage == CalibrationStage.CLOSED_FIST:
            ratios = []
            for tip, pip in [(8, 6), (12, 10), (16, 14), (20, 18)]:
                d_tip = GestureMath.euclidean_dist(right_hand.wrist, right_hand.points[tip])
                d_pip = max(GestureMath.euclidean_dist(right_hand.wrist, right_hand.points[pip]), 1e-4)
                ratios.append(d_tip / d_pip)
            max_ratio = max(ratios)
            if max_ratio < 0.88:
                self._fist_ratios.append(max_ratio)
                if len(self._fist_ratios) >= self.samples_per_stage:
                    self.stage = CalibrationStage.COMPLETE

        return self.stage

    def compute_parameters(self) -> Dict[str, Any]:
        """Computes safely bounded personalized thresholds from the collected pose samples."""
        open_l = statistics.median(self._open_left) if self._open_left else 0.75
        pinch_l = statistics.median(self._left_pinch) if self._left_pinch else 0.16
        pinch_r = statistics.median(self._right_pinch) if self._right_pinch else 0.20
        fist_r = statistics.median(self._fist_ratios) if self._fist_ratios else 0.72

        pinch_thr = min(0.35, _clamp_param("pinch_threshold", round(pinch_l + 0.25 * max(0.05, open_l - pinch_l), 4)))
        mid_thr = min(0.41, _clamp_param("middle_pinch_threshold", round(max(pinch_thr * 1.15, pinch_r + 0.12), 4)))
        rel_thr = min(0.44, _clamp_param("release_threshold", round(max(pinch_thr + 0.09, mid_thr + 0.03), 4)))
        fist_curl = min(0.84, _clamp_param("fist_curl_ratio", round(fist_r + 0.08, 4)))

        return {
            "pinch_threshold": pinch_thr,
            "middle_pinch_threshold": mid_thr,
            "release_threshold": rel_thr,
            "fist_curl_ratio": fist_curl,
        }

    def save_profile(self) -> Dict[str, Any]:
        """Merges calibrated thresholds into user_profile.json and returns the saved dict."""
        existing: Dict[str, Any] = {}
        if os.path.exists(self.profile_path):
            try:
                with open(self.profile_path, "r", encoding="utf-8") as f:
                    existing = json.load(f)
            except Exception:
                existing = {}

        params = self.compute_parameters()
        existing.update(params)
        existing["last_updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
        existing["calibrated"] = True

        os.makedirs(os.path.dirname(self.profile_path), exist_ok=True)
        with open(self.profile_path, "w", encoding="utf-8") as f:
            json.dump(existing, f, indent=2, ensure_ascii=False)
        return existing
