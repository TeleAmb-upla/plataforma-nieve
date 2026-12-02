@echo off
cd /d "%~dp0"
echo Buscando fechas nuevas en IT_VIIRS, IT_HLSS30 e IT_SWE ...
python pipeline\actualizar.py %*
if errorlevel 1 py pipeline\actualizar.py %*
pause
