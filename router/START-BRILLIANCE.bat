@echo off
chcp 65001 >nul
title Brilliance Auto-Swap Router (Uncensored IQ4R-V4 + DFlash2) - Port 18338
echo ====================================================================
echo   Brilliance Qwen4-35B-A3B Uncensored IQ4R-V4 + DFlash2
echo   Endpoint : http://127.0.0.1:18338/v1  (Dashboard: http://127.0.0.1:18338/)
echo   Models   : qwen4-64k-fast (default, 96K zero-miss, DFlash2 adaptive)
echo              qwen4-256k-fast / qwen4-512k-long (auto hot-swap ~10s)
echo   Tip      : Double-click to cleanly restart; [X] frees VRAM; 15m idle unload.
echo ====================================================================
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=@(Get-CimInstance Win32_Process -Filter 'Name=''python.exe''' | Where-Object {$_.CommandLine -like '*brilliance_router.py*'}); $r=@(Get-Process -Name 'radiance-patched' -ErrorAction SilentlyContinue); if(($p.Count + $r.Count) -gt 0){ Write-Host '[startup] Stopping previous Brilliance instance...'; $p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; $r | Stop-Process -Force -ErrorAction SilentlyContinue; Start-Sleep -Seconds 2 }"
"C:\Program Files\Python312\python.exe" -X utf8 "E:\Brilliance\brilliance_router.py"
pause
