@echo off
setlocal
title Hy-MT3-1.8B (Auto RX 9070 XT / 8 E-Core Yield Proxy)
"C:\Program Files\Python312\python.exe" -X utf8 "%~dp0hy_mt3_router.py" %*
set "rc=%errorlevel%"
if not "%rc%"=="0" (
    echo.
    echo Hy-MT3-1.8B proxy exited with error code %rc%.
    pause
)
exit /b %rc%
