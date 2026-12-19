@echo off
chcp 65001 >nul
title Brilliance iGPU Guard (UHD 770 Offload)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0IGPU-GUARD.ps1" -ApplyCommonNow
pause
