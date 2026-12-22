@echo off
title AeroTouch - Spatial Hand Control
color 0b
echo =====================================================================
echo                AEROTOUCH: SPATIAL OPERATING LAYER
echo =====================================================================
echo Starting Webcam and Dual-Hand Engine...
echo Press 'q' inside the camera window anytime to exit.
echo.
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m src.main %*
) else (
    python -m src.main %*
)
pause
