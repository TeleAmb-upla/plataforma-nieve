@echo off
pushd "%~dp0"
echo Iniciando la plataforma de nieve en http://127.0.0.1:8765/ ...
python servidor.py 8765
if errorlevel 1 py servidor.py 8765
popd
pause
