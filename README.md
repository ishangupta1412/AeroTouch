<div align="center">

<img src="./assets/logo.png" alt="AeroTouch Logo" width="180" />

# AeroTouch

### Autonomous Dual-Hand Spatial Operating Layer for Windows 11
*Low-latency touchless OS control powered by isotropic 3D `world_landmarks` geometry, 120 ms Heisenberg click-drift rollback, adaptive 1€ + Velocity CD-Gain ballistics, async COM MTA Win32 UIAutomation magnetism, 5-second personal calibration, and hysteresis-gated LUT night vision.*

<br/>

[![CI](https://github.com/ishangupta1412/AeroTouch/actions/workflows/ci.yml/badge.svg)](https://github.com/ishangupta1412/AeroTouch/actions/workflows/ci.yml)
[![Tests Passing](https://img.shields.io/badge/tests-240%20passed-10b981.svg?style=flat-square&logo=pytest&logoColor=white)](./tests)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](./LICENSE)
[![Platform: Windows 11](https://img.shields.io/badge/Platform-Windows%2011%20%7C%2010-0078d4.svg?style=flat-square&logo=windows&logoColor=white)](https://microsoft.com/windows)
[![Python: 3.10+](https://img.shields.io/badge/Python-3.10%20%7C%203.11%20%7C%203.12-3776ab.svg?style=flat-square&logo=python&logoColor=white)](https://python.org)

<br/>

[**Architecture**](#system-architecture) &nbsp;•&nbsp;
[**Engineering Pillars**](#engineering-pillars) &nbsp;•&nbsp;
[**Gesture Matrix**](#bimanual-gesture-chording-matrix) &nbsp;•&nbsp;
[**Tech Stack**](#technologies--tech-stack) &nbsp;•&nbsp;
[**Quickstart**](#quickstart--installation) &nbsp;•&nbsp;
[**Contributing**](./CONTRIBUTING.md)

</div>

---

## Overview

Traditional webcam-based gesture controllers fail in daily use for four reasons:
1. **Heisenberg Click Drift**: Bringing thumb and index finger together pulls the cursor off 16–24 px UI targets right at click-down.
2. **Anisotropic 2D Distortion**: Evaluating pinch/fist thresholds in raw 16:9 image coordinates breaks when the hand tilts or moves toward/away from the camera.
3. **The Gorilla Arm & Midas Touch Problems**: Holding arms mid-air causes rapid fatigue, while always-on tracking fires accidental clicks.
4. **Hot-Path Stalls**: Synchronous COM calls, `time.sleep` click dwells, and heavy per-frame image filters ruin responsiveness.

**AeroTouch** solves these with a focused, deeply engineered spatial OS stack built specifically for Windows 10/11 commodity webcams.

---

## Engineering Pillars

### 1. Isotropic 3D `world_landmarks` & Pad-Contact Geometry (`src/gestures/engine.py`, `src/core/tracker.py`)
- **Metric 3D Space**: Extracts MediaPipe `hand_world_landmarks` (isotropic 3D meters) alongside image coordinates so pinch, fist, and finger-extension ratios remain invariant to 16:9 aspect distortion and hand tilt.
- **Segment-to-Segment Pad Pinch**: Computes minimum distance between distal finger segments (`3→4` thumb pad vs `7→8` / `11→12` finger pads) rather than brittle single-pixel tip points.
- **2-Frame Left-Hand Hysteresis & 3D Chirality**: Prevents single-frame `WINDOW_SNAP` / `DESKTOP_SWITCH` flickers and keeps palm-vs-back-of-hand rotation consistent.

### 2. Heisenberg 120 ms Rollback & Click-vs-Drag Symmetry (`src/gestures/engine.py`, `src/core/orchestrator.py`)
- **120 ms Lookback Buffer**: Locks the click coordinate to the stable cursor position ~100–140 ms before pinch closure, eliminating downward pinch pull.
- **Velocity-Gated Pre-Pinch Freeze**: Freezes pointer translation only while fingers are actively closing into a pinch — never while hovering normally.
- **True Physical Mouse Semantics**: Dispatches `mouse_down(left=True)` on pinch confirmation and `mouse_up(left=True)` on release (zero duplicate click before drag-and-drop), with automatic release on tracking loss or lock.

### 3. Async COM MTA UIAutomation Magnetism (`src/os_bridge/live_accessibility.py`, `src/os_bridge/ui_magnetism.py`)
- **Zero Hot-Path Blocking**: Runs `IUIAutomation.ElementFromPoint` + `WindowFromPoint` / `ChildWindowFromPointEx` inside a dedicated `AeroTouchUIAWorker` thread initialized with `COINIT_MULTITHREADED` (`CoUninitialize()` on exit).
- **Thread-Safe Gravity Basins**: `UIMagnetismEngine` softly pulls low-speed pointers toward real Windows buttons, tabs, and links while **Escape Velocity Gating** lets fast sweeps glide through cleanly.

### 4. Condition-Signaled Capture, 1€ Filter & Velocity CD Gain (`src/core/async_capture.py`, `src/core/one_euro_filter.py`, `src/core/calibrator.py`)
- **Zero-Poll `AsyncCameraCapture`**: Uses `threading.Condition` over DirectShow (`CAP_DSHOW`) capture so the main loop always processes the freshest frame without busy-wait jitter.
- **2-Stage Precision Pipeline**: Adaptive **1€ Filter + Deadband** crushes resting tremor (`0.0020`), followed by **Velocity-Dependent CD-Gain Ballistics** (`0.5×` sniper precision at low speed, up to `2.2×` sweep acceleration) and **Dynamic Ergonomic Reach**.
- **Relative Trackpad Mode (`t`)**: Clutched delta tracking preserves virtual cursor position across hand repositions.

### 5. 5-Second Personal Calibration & Unified Config (`src/core/personal_calibrator.py`, `src/core/config.py`)
- **Pose-Gated Calibration (`--calibrate` or `'k'`)**: Guides through *Open Hand → Left Pinch → Right Pinch → Closed Fist*, computing personalized bounded thresholds saved to `data/user_profile.json`.
- **Single Source of Truth**: `load_config()` merges `config.toml` (`[filter]`, `[ballistics]`, `[scroll]`, `[gestures]`, `[hardware]`) with `data/user_profile.json` and enforces pinch/release hysteresis invariants.

### 6. Sub-ms LUT Night Vision, Audio Haptics & Native Overlays
- **Hysteresis Gamma LUT (`src/core/night_vision.py`)**: Zero-copy `::8` strided luminance probe + `cv2.LUT` boost (`< 0.4 ms` on 1080p) replaces slow full-frame LAB CLAHE.
- **In-Memory Audio Haptics (`src/service/audio_haptics.py`)**: Pre-rendered 44.1 kHz PCM click, release, scroll ratchet, and snap cues.
- **Unified Tk Host (`src/ui/`)**: Runs `DynamicIslandOverlay`, `CursorHaloOverlay`, multi-monitor `AirCanvasOverlay`, and `FloatingOrbOverlay` on a single `AeroTouchTkHost` thread, plus a `Win32` System Tray daemon (`src/ui/tray.py`).

---

## System Architecture

```mermaid
flowchart TB
    subgraph L1["1. Vision & Capture Layer (60 FPS)"]
        CAM["Webcam Feed (CAP_DSHOW)"] --> AC["AsyncCameraCapture (threading.Condition)"]
        AC --> NV["AdaptiveNightVisionEnhancer (Hysteresis Gamma LUT)"]
        NV --> MP["DualHandTracker (MediaPipe VIDEO + 3D World Landmarks)"]
    end

    subgraph L2["2. Spatial Intelligence & Filtering Core"]
        MP -->|"Right & Left HandLandmarks"| ENG["BimanualEngine FSM (Pad Pinch, 120ms Rollback, 2F Hysteresis)"]
        ENG -->|"Cursor & Mode Events"| OEF["PrecisionSpatialFilter2D (1€ Filter + Deadband)"]
        OEF --> BAL["PointerBallistics (Velocity CD-Gain) & ScreenSpaceMapper"]
        ENG -->|"Mode & Pinch"| SVC["KineticScroll / FluidSwipe / BimanualZoom / WindowDragger"]
    end

    subgraph L3["3. Async OS Bridge & Native Overlays"]
        BAL --> MAG["UIMagnetismEngine (Thread-Safe Gravity Basins)"]
        UIA["AeroTouchUIAWorker (COM MTA ElementFromPoint)"] -.->|"Locked UI Rects"| MAG
        MAG --> WIN["Win32KernelBridge (64-bit ctypes, Per-Monitor v2 DPI)"]
        SVC --> WIN
        ENG --> HAP["AudioHapticsEngine (44.1 kHz PCM) & Core Audio"]
        WIN --> UI["Shared Tk Host (Dynamic Island, Cursor Halo, AirCanvas, Orb)"]
    end

    subgraph L4["4. Calibration, Config & Cortex Loop"]
        CFG["Unified Config (config.toml + user_profile.json)"] -.-> ENG
        CFG -.-> OEF
        CAL["5s PersonalCalibrationWizard (--calibrate)"] --> CFG
        ENG --> LOG["SessionTelemetryLogger (JSONL)"]
        LOG -->|"Opt-in (--auto-tune)"| QWEN["Qwen SessionAnalyst (Ollama)"]
        QWEN --> CFG
    end
```

---

## Bimanual Gesture Chording Matrix

| Operational Mode | Left Hand (Modifier) | Right Hand (Action) | Synthesized OS Output |
| :--- | :--- | :--- | :--- |
| **Precision Pointer** | Relaxed / out of view | Index Fingertip | 1€ + Velocity CD-Gain cursor with UIA magnetism |
| **Left Click / Drag-Hold** | Relaxed / out of view | Thumb + Index Pinch | `mouse_down` on confirm, `mouse_up` on release (tap = click, hold = drag) |
| **Right Click** | Relaxed / out of view | Thumb + Middle Pinch | Native Right Click (`VK_RBUTTON`) + Haptic Click |
| **Kinetic Scroll** | Relaxed / out of view | Index + Middle Parallel | `dt`-normalized momentum-decay trackpad scroll |
| **Spatial Window Drag** | Relaxed / out of view | Tight Closed Fist | Auto-restores maximized windows & drags foreground/target window |
| **Continuous Volume Slider** | Peace Sign (`V`) | Variable Thumb–Index | Continuous Core Audio volume scalar (`0%–100%`) |
| **4-Way Window Snap** | Closed Fist (Anchor) | Directional Pinch | Up (Maximize), Down (Minimize), Left/Right (Snap Split-Screen) |
| **Virtual Desktop Flip** | Three Fingers Extended | Index Pinch | Switch Virtual Desktop (`Win + Ctrl + Right`) |
| **3-Finger Desktop Swipes** | Relaxed / out of view | 3-Finger Swipe | Up (`Win+Tab`), Down (`Win+D`), Left/Right (Virtual Desktops) |
| **Bimanual Spatial Zoom** | Thumb + Index Pinch | Thumb + Index Pinch | Spread / contract hands for smooth `Ctrl + Wheel` zoom |
| **Sleep / Pause** | 🤙 Shaka (Hold 0.6s) | Either Hand | Safely releases held inputs & pauses spatial tracking |

---

## Technologies & Tech Stack

```
Spatial Engine        Python 3.10+, NumPy, 1€ Filter, Velocity CD-Gain Ballistics
Computer Vision       MediaPipe Tasks HandLandmarker (VIDEO + world_landmarks), OpenCV (Gamma LUT)
OS Interop & Kernel   64-bit Win32 ctypes (user32.dll, Per-Monitor v2 DPI, IUIAutomation COM MTA, pycaw)
Overlays & Tray       Shared-Thread Tkinter (Dynamic Island, Cursor Halo, Multi-Monitor AirCanvas, Orb), Win32 Tray
Self-Tuning (Opt-in)  Local Qwen via Ollama (--auto-tune / --vision-coach)
Testing & CI          unittest (240/240 Tests incl. 1000-Frame Fuzz Death-Test & Golden Benchmark), GitHub Actions
```

---

## Quickstart & Installation

### Prerequisites
- Windows 11 or Windows 10 (64-bit)
- Python 3.10, 3.11, or 3.12
- Standard USB or integrated laptop webcam (720p / 1080p)

### Installation
```bash
# Clone repository
git clone https://github.com/ishangupta1412/AeroTouch.git
cd AeroTouch

# Create virtual environment
python -m venv .venv
.venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Run the 240-test verification & golden benchmark suite
python -m unittest discover -s tests -p "test_*.py"

# Launch AeroTouch Spatial Operating Layer
python main.py
```

### Launch Options & Shortcuts
```bash
python main.py --calibrate      # Run 5-second personal gesture calibration on startup
python main.py --orb            # Launch with Ambient Floating Glass Orb
python main.py --tray           # Run headlessly in Windows System Tray (Cursor Halo auto-ON)
python main.py --headless       # Run without preview camera window (Cursor Halo auto-ON)
python main.py --halo           # Enable visionOS-style morphing cursor halo in preview mode
python main.py --vision-coach   # Enable opt-in rolling context coach (Ollama / Moondream)
python main.py --auto-tune      # Enable opt-in Qwen session telemetry tuning on exit
```

**Preview Window Hotkeys:** `k` (5s Calibration) • `t` (Toggle Relative Trackpad Mode) • `l` (Laser) • `c` (AirCanvas Draw) • `x` (Clear Canvas) • `r` (Record Landmarks) • `q` / `ESC` (Exit)

---

## Repository Structure

```
AeroTouch/
├── .github/
│   ├── workflows/ci.yml              # GitHub Actions CI matrix (Py 3.10, 3.11, 3.12)
│   ├── ISSUE_TEMPLATE/               # Bug report and feature request templates
│   └── pull_request_template.md      # Standardized pull request template
│
├── src/
│   ├── main.py                       # CLI entrypoint & main capture/render loop
│   ├── core/
│   │   ├── config.py                 # Unified TOML + JSON profile loader & bounds clamp
│   │   ├── personal_calibrator.py    # 5-second pose-gated personal calibration wizard
│   │   ├── tracker.py                # MediaPipe VIDEO mode + 3D world_landmarks + chirality
│   │   ├── async_capture.py          # Condition-signaled DirectShow frame grabber
│   │   ├── night_vision.py           # Zero-copy strided probe + hysteresis gamma LUT
│   │   ├── one_euro_filter.py        # 1€ dynamic filter + velocity deadband
│   │   ├── calibrator.py             # ScreenSpaceMapper & Velocity CD-Gain ballistics
│   │   ├── engagement.py             # Palm-normal gating & Relative Trackpad mode
│   │   ├── app_presets.py            # Foreground .exe process preset adapter
│   │   └── orchestrator.py           # Central spatial coordinator & async UIA worker
│   │
│   ├── gestures/
│   │   ├── engine.py                 # 3D pad-pinch, 120ms rollback, fist & left-mode FSM
│   │   ├── few_shot_engine.py        # 63-dim cosine similarity custom gesture matcher
│   │   └── train_custom.py           # CLI trainer for custom gestures
│   │
│   ├── os_bridge/
│   │   ├── win32_kernel.py           # 64-bit ctypes Win32 input & Per-Monitor v2 DPI
│   │   ├── live_accessibility.py     # COM MTA IUIAutomation & Win32 element inspector
│   │   ├── ui_magnetism.py           # Thread-safe gravitational target attraction basins
│   │   ├── volume_control.py         # Core Audio (pycaw) & brightness controller
│   │   └── audio_feedback.py         # Asynchronous chime cues
│   │
│   ├── service/
│   │   ├── audio_haptics.py          # In-memory 44.1 kHz PCM tactile audio haptics
│   │   ├── scroll_controller.py      # dt-normalized two-finger kinetic scroll
│   │   ├── swipe_detector.py         # 3-finger desktop/task-view swipe detector
│   │   ├── spatial_zoom.py           # Dual-hand pinch-to-zoom controller
│   │   ├── window_dragger.py         # Fist spatial window drag state machine
│   │   ├── voice_intent.py           # Offline faster-whisper / SpeechRecognition intents
│   │   ├── hotkey_daemon.py          # Global Ctrl+Alt+A Win32 toggle daemon
│   │   └── setup_hotkey.py           # Windows shortcut registrar
│   │
│   ├── cortex/
│   │   ├── session_analyst.py        # Qwen background session telemetry tuner
│   │   └── vision_analyst.py         # Opt-in rolling screen context analyst
│   │
│   ├── telemetry/
│   │   └── session_logger.py         # Per-frame JSONL telemetry logger
│   │
│   └── ui/
│       ├── tk_host.py                # Shared single-thread Tkinter host
│       ├── dynamic_island.py         # Morphing Dynamic Island status capsule
│       ├── cursor_halo.py            # Morphing glass cursor ring overlay
│       ├── air_canvas.py             # Multi-monitor click-through laser & ink canvas
│       ├── floating_orb.py           # Ambient floating glass orb overlay
│       ├── hud.py                    # Preview HUD, skeleton & live diagnostic bar
│       └── tray.py                   # Windows System Tray daemon
│
├── tests/                            # 240/240 Automated Unit, Golden & Death-Stress Tests
├── config.toml                       # Default filter, ballistics, scroll, gesture & hardware config
├── requirements.txt                  # Dependency specification
├── pyproject.toml                    # PEP 517/518/621 packaging (aerotouch = src.main:main)
├── CONTRIBUTING.md                   # Contribution guidelines
├── SECURITY.md                       # Security vulnerability reporting policy
└── LICENSE                           # MIT License
```

---

## License & Attribution

- **Architect & Author**: [Ishan Gupta](https://github.com/ishangupta1412) ([LinkedIn](https://www.linkedin.com/in/ishan14md?utm_source=share_via&utm_content=profile&utm_medium=member_android) • [X](https://x.com/itsishan14))
- **License**: [MIT License](./LICENSE)
