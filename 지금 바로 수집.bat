@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo 지금 한 번 수집합니다 (약 30초).
echo.
python -u -m collector.run
pause
