@echo off
rem Install/update the FitCheck workbench into every FreeCAD user Mod
rem folder present on this machine.  FreeCAD 1.0 reads
rem %APPDATA%\FreeCAD\Mod; 1.1+ uses versioned dirs such as
rem %APPDATA%\FreeCAD\v1-1\Mod.
set "SRC=%~dp0freecad-workbench\FitCheck"
set FAILED=0
call :install "%APPDATA%\FreeCAD\Mod\FitCheck"
for /d %%V in ("%APPDATA%\FreeCAD\v*") do call :install "%%~fV\Mod\FitCheck"
if %FAILED% NEQ 0 exit /b 1
echo Restart FreeCAD to pick it up.
exit /b 0

:install
robocopy "%SRC%" "%~1" /MIR /NFL /NDL /NJH /NJS >nul
if %ERRORLEVEL% GEQ 8 (
    echo Install FAILED for "%~1" - robocopy error %ERRORLEVEL%
    set FAILED=1
) else (
    echo FitCheck workbench installed to "%~1"
)
exit /b
