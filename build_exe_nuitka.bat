@echo off
setlocal

echo ============================================================
echo  ProcessWindowSim  v2.0.0  --  Nuitka SECURE EXE builder
echo  Protection: compiled to native machine code via Zig/C
echo              Cannot be decompiled by any standard Python tool
echo ============================================================
echo.
echo Nuitka will automatically download Zig (~50 MB, one-time cache)
echo if it is not already present.  Internet access required.
echo.
echo NOTE: The resulting EXE requires the Microsoft Visual C++
echo       Redistributable 2015-2022 on the target PC.
echo       It is already present on most Windows machines.
echo       If needed: https://aka.ms/vs/17/release/vc_redist.x64.exe
echo.

set PYTHON=.venv\Scripts\python.exe
set PIP=.venv\Scripts\pip.exe

if not exist "%PYTHON%" (
    echo ERROR: .venv not found.
    echo        Run:  python -m venv .venv
    echo        Then: .venv\Scripts\pip install -r requirements.txt
    pause & exit /b 1
)

:: ── Auto-install any missing build/runtime dependencies ───────────────────────

"%PYTHON%" -c "import nuitka" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing Nuitka...
    "%PIP%" install nuitka
)

"%PYTHON%" -c "import numpy" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing numpy...
    "%PIP%" install numpy
)

"%PYTHON%" -c "import matplotlib" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing matplotlib...
    "%PIP%" install matplotlib
)

"%PYTHON%" -c "import scipy" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing scipy...
    "%PIP%" install scipy
)

"%PYTHON%" -c "import PyQt6" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing PyQt6...
    "%PIP%" install PyQt6
)

"%PYTHON%" -c "import PIL" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing Pillow...
    "%PIP%" install Pillow
)

"%PYTHON%" -c "import sklearn" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing scikit-learn...
    "%PIP%" install scikit-learn
)

"%PYTHON%" -c "import gdstk" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing gdstk...
    "%PIP%" install gdstk
)

"%PYTHON%" -c "import contourpy" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing contourpy...
    "%PIP%" install contourpy
)

"%PYTHON%" -c "import dateutil" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing python-dateutil...
    "%PIP%" install python-dateutil
)

"%PYTHON%" -c "import joblib" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing joblib...
    "%PIP%" install joblib
)

"%PYTHON%" -c "import threadpoolctl" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing threadpoolctl...
    "%PIP%" install threadpoolctl
)

"%PYTHON%" -c "import cycler" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing cycler...
    "%PIP%" install cycler
)

"%PYTHON%" -c "import kiwisolver" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing kiwisolver...
    "%PIP%" install kiwisolver
)

"%PYTHON%" -c "import fonttools" 2>nul || "%PYTHON%" -c "import fontTools" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing fonttools...
    "%PIP%" install fonttools
)

"%PYTHON%" -c "import pyparsing" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing pyparsing...
    "%PIP%" install pyparsing
)

"%PYTHON%" -c "import six" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing six...
    "%PIP%" install six
)

"%PYTHON%" -c "import packaging" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing packaging...
    "%PIP%" install packaging
)

"%PYTHON%" -c "import narwhals" 2>nul
if %ERRORLEVEL% neq 0 (
    echo Installing narwhals...
    "%PIP%" install narwhals
)

echo.
echo All dependencies verified.
echo.

:: ── Clean previous build artefacts ───────────────────────────────────────────

echo Cleaning previous Nuitka build...
if exist dist\app_gui.dist            rmdir /s /q dist\app_gui.dist
if exist dist\app_gui.build           rmdir /s /q dist\app_gui.build
if exist dist\app_gui.onefile-build   rmdir /s /q dist\app_gui.onefile-build
if exist dist\ProcessWindowSim_secure.exe  del /q dist\ProcessWindowSim_secure.exe

echo.
echo Running Nuitka (downloads Zig on first run, then compiles ~5-10 min)...
echo.

:: ── Nuitka compile ───────────────────────────────────────────────────────────
::
:: --include-module  : individual .py modules in this project
:: --include-package : entire third-party package trees
::   matplotlib sub-deps (contourpy, dateutil, cycler, etc.) are included
::   explicitly because Nuitka's static analysis misses dynamic imports in
::   matplotlib's plugin/backend loader and in sklearn's joblib workers.

echo yes | "%PYTHON%" -m nuitka ^
  --onefile ^
  --windows-console-mode=disable ^
  --assume-yes-for-downloads ^
  --enable-plugin=pyqt6 ^
  --include-module=resist_sim ^
  --include-module=mask_gds ^
  --include-module=mask_usaf ^
  --include-module=mask_squares ^
  --include-module=analysis_panels ^
  --include-module=experiment_engine ^
  --include-module=experiment_tab ^
  --include-module=pdf_report ^
  --include-module=quiz_mode ^
  --include-package=gdstk ^
  --include-package=PIL ^
  --include-package=matplotlib ^
  --include-package=mpl_toolkits ^
  --include-package=numpy ^
  --include-package=scipy ^
  --include-package=sklearn ^
  --include-package=joblib ^
  --include-package=threadpoolctl ^
  --include-package=contourpy ^
  --include-package=dateutil ^
  --include-package=cycler ^
  --include-package=kiwisolver ^
  --include-package=fontTools ^
  --include-package=pyparsing ^
  --include-package=six ^
  --include-package=packaging ^
  --include-package=narwhals ^
  --output-filename=ProcessWindowSim_secure ^
  --output-dir=dist ^
  app_gui.py

if %ERRORLEVEL% neq 0 (
    echo.
    echo BUILD FAILED -- see output above.
    pause & exit /b %ERRORLEVEL%
)

:: ── Clean intermediate directories ───────────────────────────────────────────
echo.
echo Cleaning intermediate build directories...
if exist dist\app_gui.dist            rmdir /s /q dist\app_gui.dist
if exist dist\app_gui.build           rmdir /s /q dist\app_gui.build
if exist dist\app_gui.onefile-build   rmdir /s /q dist\app_gui.onefile-build

echo.
echo ============================================================
echo  Nuitka build complete!
echo  Output:  dist\ProcessWindowSim_secure.exe
echo  Size:
for %%F in (dist\ProcessWindowSim_secure.exe) do echo           %%~zF bytes  ^(%%~nxF^)
echo.
echo  This binary was compiled to native machine code via Zig/C.
echo  Source code cannot be recovered by any standard Python tool.
echo.
echo  REQUIREMENT on target PC:
echo    Microsoft Visual C++ Redistributable 2015-2022 (x64)
echo    Already installed on most Windows machines.
echo    Download if needed: https://aka.ms/vs/17/release/vc_redist.x64.exe
echo ============================================================
pause
