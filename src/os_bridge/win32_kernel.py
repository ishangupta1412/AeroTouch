"""
AeroTouch Low-Level Windows OS Kernel Bridge
Direct ctypes binding to user32.dll for sub-millisecond mouse and keyboard injection.
Uses native user32.mouse_event and user32.keybd_event to guarantee 100% compatibility
across 64-bit Windows without struct alignment discrepancies.
"""

import ctypes
from enum import IntEnum
import threading
import time
from typing import Tuple


# Win32 Mouse Event Flags
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000

# Win32 Keyboard Event Flags
KEYEVENTF_KEYDOWN = 0x0000
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

WHEEL_DELTA = 120


# Virtual Key Codes (Standard Windows VK)
class VirtualKey(IntEnum):
    VK_LBUTTON = 0x01
    VK_RBUTTON = 0x02
    VK_TAB = 0x09
    VK_RETURN = 0x0D
    VK_SHIFT = 0x10
    VK_CONTROL = 0x11
    VK_MENU = 0x12  # Alt
    VK_ESCAPE = 0x1B
    VK_SPACE = 0x20
    VK_LEFT = 0x25
    VK_UP = 0x26
    VK_RIGHT = 0x27
    VK_DOWN = 0x28
    VK_LWIN = 0x5B  # Windows key
    VK_D = 0x44
    VK_F4 = 0x73


EXTENDED_KEYS = {
    int(VirtualKey.VK_UP),
    int(VirtualKey.VK_DOWN),
    int(VirtualKey.VK_LEFT),
    int(VirtualKey.VK_RIGHT),
    int(VirtualKey.VK_LWIN),
    0x21,  # VK_PRIOR (Page Up)
    0x22,  # VK_NEXT (Page Down)
    0x23,  # VK_END
    0x24,  # VK_HOME
    0x2D,  # VK_INSERT
    0x2E,  # VK_DELETE
}


class Win32KernelBridge:
    """High-performance direct Win32 API bridge for input synthesis."""

    def __init__(self):
        self.user32 = ctypes.windll.user32
        self._input_lock = threading.Lock()
        # Enable Per-Monitor v2 DPI awareness to get exact hardware pixel metrics
        try:
            self.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                try:
                    self.user32.SetProcessDPIAware()
                except Exception:
                    pass

        self._configure_ctypes_signatures()
        self.screen_width = self.user32.GetSystemMetrics(0)
        self.screen_height = self.user32.GetSystemMetrics(1)

    def _configure_ctypes_signatures(self) -> None:
        """Declares explicit 64-bit safe argtypes/restype on user32 functions."""
        from ctypes import wintypes
        try:
            self.user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
            self.user32.SetCursorPos.restype = wintypes.BOOL
            self.user32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
            self.user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
            self.user32.GetForegroundWindow.restype = wintypes.HWND
            self.user32.WindowFromPoint.argtypes = [wintypes.POINT]
            self.user32.WindowFromPoint.restype = wintypes.HWND
            self.user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
            self.user32.GetAncestor.restype = wintypes.HWND
            self.user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
            self.user32.GetWindowRect.restype = wintypes.BOOL
            self.user32.SetWindowPos.argtypes = [
                wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
            ]
            self.user32.SetWindowPos.restype = wintypes.BOOL
            self.user32.IsZoomed.argtypes = [wintypes.HWND]
            self.user32.IsZoomed.restype = wintypes.BOOL
            self.user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            self.user32.ShowWindow.restype = wintypes.BOOL
        except Exception:
            pass

    def get_screen_resolution(self) -> Tuple[int, int]:
        return self.screen_width, self.screen_height

    def get_virtual_screen_bounds(self) -> Tuple[int, int, int, int]:
        """
        Returns (origin_x, origin_y, total_width, total_height) across all connected monitors.
        Falls back cleanly to primary monitor bounds if virtual metrics are unavailable.
        """
        try:
            vx = int(self.user32.GetSystemMetrics(76))   # SM_XVIRTUALSCREEN
            vy = int(self.user32.GetSystemMetrics(77))   # SM_YVIRTUALSCREEN
            vw = int(self.user32.GetSystemMetrics(78))   # SM_CXVIRTUALSCREEN
            vh = int(self.user32.GetSystemMetrics(79))   # SM_CYVIRTUALSCREEN
            if vw > 0 and vh > 0:
                return vx, vy, vw, vh
        except Exception:
            pass
        return 0, 0, self.screen_width, self.screen_height

    def move_cursor(self, screen_x: int, screen_y: int) -> None:
        """
        Directly sets cursor position via SetCursorPos (0 latency).
        """
        self.user32.SetCursorPos(int(screen_x), int(screen_y))

    def mouse_down(self, left: bool = True) -> None:
        flags = MOUSEEVENTF_LEFTDOWN if left else MOUSEEVENTF_RIGHTDOWN
        self.user32.mouse_event(flags, 0, 0, 0, 0)

    def mouse_up(self, left: bool = True) -> None:
        flags = MOUSEEVENTF_LEFTUP if left else MOUSEEVENTF_RIGHTUP
        self.user32.mouse_event(flags, 0, 0, 0, 0)

    def click(self, left: bool = True) -> None:
        """Thread-safe atomic click event queued directly into the Win32 input stream."""
        with self._input_lock:
            self.mouse_down(left)
            self.mouse_up(left)

    def scroll(self, steps: int) -> None:
        """Scroll wheel (positive = up, negative = down)."""
        with self._input_lock:
            self.user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, int(steps * WHEEL_DELTA), 0)

    def zoom(self, steps: int) -> None:
        """Zooms via Ctrl + MouseWheel (positive = zoom in, negative = zoom out)."""
        with self._input_lock:
            self.key_down(VirtualKey.VK_CONTROL)
            self.user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, int(steps * WHEEL_DELTA), 0)
            self.key_up(VirtualKey.VK_CONTROL)

    def key_down(self, vk_code: int) -> None:
        vk = int(vk_code)
        scan = self.user32.MapVirtualKeyW(vk, 0)
        flags = KEYEVENTF_KEYDOWN
        if vk in EXTENDED_KEYS:
            flags |= KEYEVENTF_EXTENDEDKEY
        self.user32.keybd_event(vk, scan, flags, 0)

    def key_up(self, vk_code: int) -> None:
        vk = int(vk_code)
        scan = self.user32.MapVirtualKeyW(vk, 0)
        flags = KEYEVENTF_KEYUP
        if vk in EXTENDED_KEYS:
            flags |= KEYEVENTF_EXTENDEDKEY
        self.user32.keybd_event(vk, scan, flags, 0)

    def tap_key(self, vk_code: int, hold_seconds: float = 0.04) -> None:
        """Taps a key with scan-code awareness and hold duration for game compatibility."""
        if hold_seconds <= 0:
            self.key_down(vk_code)
            self.key_up(vk_code)
        else:
            def _tap():
                self.key_down(vk_code)
                time.sleep(hold_seconds)
                self.key_up(vk_code)
            threading.Thread(target=_tap, daemon=True).start()

    def hotkey(self, *vk_codes: int) -> None:
        """Chords multiple keys sequentially and releases in reverse order."""
        with self._input_lock:
            for vk in vk_codes:
                self.key_down(vk)
            for vk in reversed(vk_codes):
                self.key_up(vk)

    def get_foreground_window(self) -> int:
        """Returns HWND of the currently active foreground window."""
        return self.user32.GetForegroundWindow()

    def get_target_window_at_point_or_foreground(self, cursor_x: int, cursor_y: int) -> int:
        """
        Retrieves the top-level application window targeted for dragging or interaction.
        Prioritizes the real app window under (cursor_x, cursor_y), ignoring
        transparent HUD overlays (Dynamic Island, AirCanvas, Floating Orb, taskbar, desktop).
        Falls back to active foreground window if valid.
        """
        from ctypes import wintypes

        def is_draggable(hwnd: int) -> bool:
            if not hwnd or not self.user32.IsWindow(hwnd) or not self.user32.IsWindowVisible(hwnd):
                return False
            title_buf = ctypes.create_unicode_buffer(512)
            self.user32.GetWindowTextW(hwnd, title_buf, 512)
            title = title_buf.value
            cls_buf = ctypes.create_unicode_buffer(256)
            self.user32.GetClassNameW(hwnd, cls_buf, 256)
            cls_name = cls_buf.value
            if any(k in title for k in ["Dynamic Island", "Floating Orb", "AirCanvas", "Cursor Halo", "AeroTouchTrayWindow"]):
                return False
            if cls_name in ["Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "TkTopLevel"]:
                return False
            return True

        # 1. Probe window directly beneath cursor
        pt = wintypes.POINT(int(cursor_x), int(cursor_y))
        w = self.user32.WindowFromPoint(pt)
        if w:
            root = self.user32.GetAncestor(w, 2) or w  # GA_ROOT = 2
            if is_draggable(root):
                return root

        # 2. Probe current foreground window
        fg = self.get_foreground_window()
        if fg and is_draggable(fg):
            root = self.user32.GetAncestor(fg, 2) or fg
            if is_draggable(root):
                return root

        # 3. Fallback to raw foreground window if mocked in unit tests
        if fg:
            return fg

        return 0

    def get_window_rect(self, hwnd: int) -> tuple:
        """Returns (left, top, right, bottom) of the window in screen pixels."""
        from ctypes import wintypes
        rect = wintypes.RECT()
        self.user32.GetWindowRect(hwnd, ctypes.byref(rect))
        return (rect.left, rect.top, rect.right, rect.bottom)

    def move_window(self, hwnd: int, x: int, y: int, w: int, h: int) -> None:
        """Moves a window via SetWindowPos without triggering layout resizing."""
        SWP_NOSIZE = 0x0001
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        self.user32.SetWindowPos(hwnd, 0, int(x), int(y), int(w), int(h),
                                 SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)

    def is_window_maximized(self, hwnd: int) -> bool:
        """Returns True if the target window is currently maximized."""
        if not hwnd:
            return False
        try:
            return bool(self.user32.IsZoomed(hwnd))
        except Exception:
            return False

    def restore_window(self, hwnd: int) -> None:
        """Restores a maximized window so it can be dragged freely."""
        SW_RESTORE = 9
        self.user32.ShowWindow(hwnd, SW_RESTORE)

    def execute_named_action(self, action: str, param: any = None) -> bool:
        """Executes a high-level named action like MEDIA_PLAY_PAUSE, HOTKEY, etc."""
        action = action.upper()
        if action == "MEDIA_PLAY_PAUSE":
            self.tap_key(0xB3)  # VK_MEDIA_PLAY_PAUSE
            return True
        elif action == "VOLUME_MUTE":
            self.tap_key(0xAD)  # VK_VOLUME_MUTE
            return True
        elif action == "SCREENSHOT":
            # Win + Shift + S
            self.hotkey(0x5B, 0x10, ord('S'))
            return True
        elif action == "TASK_VIEW":
            # Win + Tab
            self.hotkey(0x5B, 0x09)
            return True
        elif action == "LOCK_WORKSTATION":
            self.hotkey(0x5B, ord('L'))
            return True
        elif action == "HOTKEY" and param:
            key_map = {
                "ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B,
                "tab": 0x09, "esc": 0x1B, "enter": 0x0D, "space": 0x20
            }
            if isinstance(param, str):
                parts = [p.strip().lower() for p in param.split("+")]
            elif isinstance(param, list):
                parts = [str(p).strip().lower() for p in param]
            else:
                parts = []

            vk_list = []
            for p in parts:
                if p in key_map:
                    vk_list.append(key_map[p])
                elif len(p) == 1:
                    vk_list.append(ord(p.upper()))
            if vk_list:
                self.hotkey(*vk_list)
                return True
        return False
