"""
AeroTouch Kinetic Scroll Controller
macOS-grade two-finger kinetic scrolling with dt-normalized inertia & fractional accumulator.
Synthesizes native Win32 wheel events via user32.mouse_event.
"""

from typing import Optional


class KineticScrollController:
    """
    Simulates high-precision trackpad-grade kinetic scrolling with momentum friction decay.
    Triggered by parallel Index + Middle fingers pointing upward.
    """

    def __init__(
        self,
        sensitivity: float = 14.0,
        friction_decay: float = 0.85,
        min_velocity: float = 0.15
    ):
        self.sensitivity = sensitivity
        self.friction_decay = friction_decay
        self.min_velocity = min_velocity

        self.is_active: bool = False
        self.prev_anchor_y: Optional[float] = None
        self.current_velocity: float = 0.0
        self.last_update_time: Optional[float] = None
        self._remainder: float = 0.0

    def update(
        self,
        is_gesture_active: bool,
        current_y: float,
        timestamp: float
    ) -> int:
        """
        Returns integer scroll steps to pass directly to Win32 mouse_event(MOUSEEVENTF_WHEEL).
        Positive steps = Scroll UP, Negative steps = Scroll DOWN.
        """
        if is_gesture_active:
            if not self.is_active or self.prev_anchor_y is None:
                self.is_active = True
                self.prev_anchor_y = current_y
                self.current_velocity = 0.0
                self.last_update_time = timestamp
                self._remainder = 0.0
                return 0

            dt = max(1e-3, min(0.1, timestamp - (self.last_update_time or timestamp)))
            delta_y = -(current_y - self.prev_anchor_y)
            self.prev_anchor_y = current_y
            self.last_update_time = timestamp

            # Normalize to 60 FPS reference step so wheel speed is invariant to camera FPS
            instant_vel = delta_y * self.sensitivity * 50.0
            blend = 1.0 - (0.6 ** (dt * 60.0))
            self.current_velocity = (1.0 - blend) * self.current_velocity + blend * instant_vel

            total = self.current_velocity + self._remainder
            steps = int(round(total))
            self._remainder = total - steps
            return steps

        else:
            # Gesture released: apply dt-normalized kinetic momentum friction decay
            if abs(self.current_velocity) > self.min_velocity:
                dt = max(1e-3, min(0.1, timestamp - (self.last_update_time or timestamp)))
                self.last_update_time = timestamp
                self.current_velocity *= (self.friction_decay ** (dt * 60.0))
                total = self.current_velocity + self._remainder
                steps = int(round(total))
                self._remainder = total - steps
                if abs(self.current_velocity) <= self.min_velocity and steps == 0:
                    self.current_velocity = 0.0
                    self.is_active = False
                    self.prev_anchor_y = None
                    self._remainder = 0.0
                return steps
            else:
                self.current_velocity = 0.0
                self.is_active = False
                self.prev_anchor_y = None
                self._remainder = 0.0
                return 0

    def reset(self):
        self.is_active = False
        self.prev_anchor_y = None
        self.current_velocity = 0.0
        self.last_update_time = None
        self._remainder = 0.0
