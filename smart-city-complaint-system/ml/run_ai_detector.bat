@echo off
cd /d "%~dp0"
echo UrbanPulse AI-image detector is running. This takes about 15-30 minutes.
echo Do not close this window. Claude is watching the log file.
set LOG=ai_image_detector\run_log.txt
echo Started %date% %time% > %LOG%
where python >> %LOG% 2>&1
python -c "import sys, torch, transformers; print(sys.executable, sys.version); print(\"torch\", torch.__version__, \"transformers\", transformers.__version__)" >> %LOG% 2>&1
if "%URBANPULSE_IMAGES%"=="" set URBANPULSE_IMAGES=C:\images of Major project\urbanpulse_images
python -u ai_image_detector\run_ai_detector.py --images "%URBANPULSE_IMAGES%" --manifest "data\new_eval\manifest.csv" >> %LOG% 2>&1
echo EXIT %errorlevel% >> %LOG%
echo.
echo Finished. You can close this window.
pause
