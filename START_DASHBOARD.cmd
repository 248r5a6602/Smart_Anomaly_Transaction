@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" launch_dashboard.py %*
) else if exist "%LocalAppData%\Programs\Python\Python38\python.exe" (
  "%LocalAppData%\Programs\Python\Python38\python.exe" launch_dashboard.py %*
) else (
  py -3.8 -V >nul 2>&1
  if errorlevel 1 (
    python launch_dashboard.py %*
  ) else (
    py -3.8 launch_dashboard.py %*
  )
)
if errorlevel 1 (
  if "%~1"=="" pause
  exit /b 1
)
