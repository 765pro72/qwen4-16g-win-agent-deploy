@echo off
chcp 65001 >nul
echo Stopping Brilliance router and GPU backend to free 100%% VRAM and RAM...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*brilliance_router*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
taskkill /F /IM radiance-patched.exe >nul 2>&1
taskkill /F /IM radiance.exe >nul 2>&1
echo Done! GPU VRAM and RAM are now 100%% free.
timeout /t 2 >nul
