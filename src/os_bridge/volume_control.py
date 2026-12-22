"""
AeroTouch Volume & Brightness Scalar Controller
Maps continuous pinch distance [0.0 → 1.0] to system volume and screen brightness.
Uses pycaw for audio (Windows COM), screen-brightness-control for display.
Both are non-blocking — called per-frame only when MEDIA_CONTROL mode is active.
"""

from typing import Optional


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


class VolumeController:
    """
    Wraps pycaw Windows Core Audio API.
    Lazily imports so the whole system doesn't break if pycaw is missing.
    """

    def __init__(self):
        self._volume = None
        self._available = False
        try:
            from pycaw.pycaw import AudioUtilities
            speakers = AudioUtilities.GetSpeakers()
            # Modern pycaw (2024+) provides EndpointVolume directly on AudioDevice
            if hasattr(speakers, "EndpointVolume") and speakers.EndpointVolume is not None:
                self._volume = speakers.EndpointVolume
                self._available = True
            elif hasattr(speakers, "Activate"):
                from ctypes import cast, POINTER
                from comtypes import CLSCTX_ALL
                from pycaw.pycaw import IAudioEndpointVolume
                interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                self._volume = cast(interface, POINTER(IAudioEndpointVolume))
                self._available = True
        except Exception:
            self._available = False

    @property
    def available(self) -> bool:
        return self._available

    def get_volume(self) -> float:
        """Returns current volume as float in [0.0, 1.0]."""
        if not self._available:
            return 0.5
        try:
            return float(self._volume.GetMasterVolumeLevelScalar())
        except Exception:
            return 0.5

    def set_volume(self, level: float) -> None:
        """Sets volume scalar in [0.0, 1.0]."""
        if not self._available:
            return
        try:
            self._volume.SetMasterVolumeLevelScalar(_clamp(level, 0.0, 1.0), None)
        except Exception:
            pass


class MediaScalarController:
    """
    Unified entry point: pinch distance -> volume scalar.
    Pinch distance is INVERTED: smaller gap = louder.
    """

    DEADBAND = 0.02

    def __init__(self):
        self.volume = VolumeController()
        self._last_scalar: float = -1.0   # Force first update

    def pinch_to_scalar(self, norm_pinch: float) -> float:
        """Converts normalized pinch distance to a [0.0, 1.0] scalar."""
        scalar = _clamp(1.0 - (norm_pinch / 0.6), 0.0, 1.0)
        return scalar

    def apply_volume(self, norm_pinch: float) -> Optional[float]:
        """
        Applies volume from pinch if delta exceeds deadband.
        Returns the new volume level, or None if deadband suppressed it.
        """
        scalar = self.pinch_to_scalar(norm_pinch)
        if abs(scalar - self._last_scalar) < self.DEADBAND:
            return None
        self._last_scalar = scalar
        self.volume.set_volume(scalar)
        return scalar
