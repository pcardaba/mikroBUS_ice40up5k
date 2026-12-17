@echo off
rem Run the mkbus_ice40up5k FPGA tools from fpga\.venv (created by: python fpga\install.py).
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo mkbus_ice40up5k is not installed yet: run  python "%~dp0install.py" 1>&2
    exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -m mkbus_ice40up5k %*
