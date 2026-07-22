@echo off
setlocal

echo ============================================================
echo  ProcessWindowSim  v2.0.0  --  Standard EXE builder
echo  Protection: bytecode compiled, source .py files not included
echo  For native-binary protection, use build_exe_nuitka.bat
echo ============================================================

set PYINST=.venv\Scripts\pyinstaller.exe

if not exist "%PYINST%" (
    echo ERROR: %PYINST% not found.
    echo        Run:  .venv\Scripts\pip install pyinstaller
    pause
    exit /b 1
)

echo Cleaning previous build artefacts...
if exist build\ProcessWindowSim  rmdir /s /q build\ProcessWindowSim
if exist dist\ProcessWindowSim.exe  del /q dist\ProcessWindowSim.exe

echo.
echo Running PyInstaller (1-3 minutes on first build)...
"%PYINST%" ProcessWindowSim.spec --noconfirm

if %ERRORLEVEL% neq 0 (
    echo.
    echo BUILD FAILED -- see output above for details.
    pause
    exit /b %ERRORLEVEL%
)

echo.
echo ============================================================
echo  Build complete!
echo  Output:  dist\ProcessWindowSim.exe
echo  Size:
for %%F in (dist\ProcessWindowSim.exe) do echo           %%~zF bytes  ^(%%~nxF^)
echo.
echo  Share dist\ProcessWindowSim.exe with colleagues.
echo  They need no Python installation.
echo  Source code is not readable -- bundled as compiled bytecode.
echo ============================================================
pause
