@echo off
rem Ponto de entrada (Windows). Edite plano.json e execute em um terminal de Administrador: instalar.bat
cd /d "%~dp0"
set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY where python >nul 2>nul && set PY=python
if not defined PY (
  echo Python 3.9+ e necessario: winget install -e --id Python.Python.3.12
  exit /b 1
)
%PY% m3d_setup.py %*
