"""
AeroTouch Unified Configuration Loader (Single Source of Truth)
Loads defaults from config.toml ([filter], [ballistics], [scroll], [gestures], [hardware]),
overlays adaptive user calibration from data/user_profile.json, and enforces safe bounds.
"""

from dataclasses import dataclass
import json
import os
import tomllib
from typing import Any, Dict, Optional, Tuple


_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_CONFIG_PATH = os.path.join(_PROJECT_ROOT, "config.toml")
DEFAULT_PROFILE_PATH = os.path.join(_PROJECT_ROOT, "data", "user_profile.json")

# Safe parameter bounds shared across config loader and Qwen SessionAnalyst
PARAM_BOUNDS: Dict[str, Tuple[float, float]] = {
    "pinch_threshold": (0.15, 0.42),
    "middle_pinch_threshold": (0.18, 0.48),
    "release_threshold": (0.28, 0.58),
    "debounce_seconds": (0.10, 0.40),
    "confirm_frames": (1, 4),
    "fist_curl_ratio": (0.65, 0.92),
    "deadband": (0.0010, 0.0080),
    "min_cutoff": (0.05, 1.50),
    "beta": (0.50, 3.50),
    "shaka_frames": (15, 90),
    "precision_threshold": (0.001, 0.015),
    "precision_gain": (0.20, 1.00),
    "flick_threshold": (0.008, 0.050),
    "max_multiplier": (1.20, 3.50),
    "scroll_sensitivity": (4.0, 30.0),
    "friction_decay": (0.50, 0.95),
    "camera_index": (0, 10),
    "target_fps": (15, 120),
}


@dataclass
class AeroTouchConfig:
    # [filter]
    min_cutoff: float = 0.65
    beta: float = 2.2
    deadband: float = 0.0014

    # [ballistics]
    precision_threshold: float = 0.003
    precision_gain: float = 0.5
    flick_threshold: float = 0.015
    max_multiplier: float = 2.2

    # [scroll]
    scroll_sensitivity: float = 14.0
    friction_decay: float = 0.85

    # [gestures]
    pinch_threshold: float = 0.30
    middle_pinch_threshold: float = 0.35
    release_threshold: float = 0.39
    debounce_seconds: float = 0.15
    confirm_frames: int = 2
    fist_curl_ratio: float = 0.80
    shaka_frames: int = 35

    # [hardware]
    camera_index: int = 0
    target_fps: int = 60

    def to_dict(self) -> Dict[str, Any]:
        return {
            "min_cutoff": self.min_cutoff,
            "beta": self.beta,
            "deadband": self.deadband,
            "precision_threshold": self.precision_threshold,
            "precision_gain": self.precision_gain,
            "flick_threshold": self.flick_threshold,
            "max_multiplier": self.max_multiplier,
            "scroll_sensitivity": self.scroll_sensitivity,
            "friction_decay": self.friction_decay,
            "pinch_threshold": self.pinch_threshold,
            "middle_pinch_threshold": self.middle_pinch_threshold,
            "release_threshold": self.release_threshold,
            "debounce_seconds": self.debounce_seconds,
            "confirm_frames": self.confirm_frames,
            "fist_curl_ratio": self.fist_curl_ratio,
            "shaka_frames": self.shaka_frames,
            "camera_index": self.camera_index,
            "target_fps": self.target_fps,
        }


def _clamp_param(key: str, value: Any) -> Any:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return value
    if key in PARAM_BOUNDS:
        lo, hi = PARAM_BOUNDS[key]
        clamped = max(lo, min(hi, float(value)))
        if key in ("confirm_frames", "shaka_frames", "camera_index", "target_fps"):
            return int(round(clamped))
        return clamped
    return value


def load_config(
    profile_path: Optional[str] = None,
    config_path: Optional[str] = None,
) -> AeroTouchConfig:
    """
    Loads AeroTouchConfig from config.toml and overlays user_profile.json (if present).
    """
    cfg = AeroTouchConfig()
    cfg_file = config_path or DEFAULT_CONFIG_PATH
    prof_file = profile_path or DEFAULT_PROFILE_PATH

    if cfg_file and os.path.exists(cfg_file):
        try:
            with open(cfg_file, "rb") as f:
                toml_data = tomllib.load(f)
            for section in ("filter", "ballistics", "scroll", "gestures", "hardware"):
                sec_dict = toml_data.get(section, {})
                if isinstance(sec_dict, dict):
                    for k, v in sec_dict.items():
                        if hasattr(cfg, k):
                            setattr(cfg, k, _clamp_param(k, v))
        except Exception:
            pass

    if prof_file and os.path.exists(prof_file):
        try:
            with open(prof_file, "r", encoding="utf-8") as f:
                prof_data = json.load(f)
            if isinstance(prof_data, dict):
                for k, v in prof_data.items():
                    if hasattr(cfg, k):
                        setattr(cfg, k, _clamp_param(k, v))
        except Exception:
            pass

    # Ensure release_threshold preserves hysteresis above BOTH left and right pinch thresholds
    min_rel = max(cfg.pinch_threshold + 0.08, cfg.middle_pinch_threshold + 0.05)
    if cfg.release_threshold < min_rel:
        cfg.release_threshold = round(min(0.58, min_rel), 4)

    # Ensure middle_pinch_threshold scales cleanly if not explicitly calibrated
    if cfg.middle_pinch_threshold < cfg.pinch_threshold:
        cfg.middle_pinch_threshold = round(min(0.48, cfg.pinch_threshold * 1.15), 4)

    return cfg
