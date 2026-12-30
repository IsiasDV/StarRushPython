@echo off
setlocal EnableDelayedExpansion
title StarRushPython - Auto Extract ^& GitHub Updater (IsiasDV)

:: =========================================================================
:: CONFIGURE YOUR TARGET REPO URL HERE (one line)
:: =========================================================================
set "REPO_URL=https://github.com/IsiasDV/StarRushPython.git"
set "BRANCH=main"
set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"
set "REPO_DIR=%SCRIPT_DIR%"
set "ZIP_NAME=StarRushPython.zip"

echo.
echo ========================================================================
echo   StarRushPython - Auto Extract ^& Push to GitHub (IsiasDV)
echo ========================================================================
echo.

:: 1. Verify Git is installed
where git >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Git is not installed or not in PATH.
    echo         Install Git from https://git-scm.com/download/win and try again.
    pause
    exit /b 1
)

:: 2. Locate StarRushPython.zip (script folder -> Downloads -> Documents\Games)
set "ZIP_PATH="
if exist "%SCRIPT_DIR%\%ZIP_NAME%" set "ZIP_PATH=%SCRIPT_DIR%\%ZIP_NAME%"
if not defined ZIP_PATH if exist "%USERPROFILE%\Downloads\%ZIP_NAME%" set "ZIP_PATH=%USERPROFILE%\Downloads\%ZIP_NAME%"
if not defined ZIP_PATH if exist "%USERPROFILE%\Documents\Games\%ZIP_NAME%" set "ZIP_PATH=%USERPROFILE%\Documents\Games\%ZIP_NAME%"

if not defined ZIP_PATH (
    echo [ERROR] Could not find %ZIP_NAME% in:
    echo         - %SCRIPT_DIR%
    echo         - %USERPROFILE%\Downloads
    echo         - %USERPROFILE%\Documents\Games
    echo.
    echo Place %ZIP_NAME% next to this batch file and run it again.
    pause
    exit /b 1
)
echo [OK] Found zip: "%ZIP_PATH%"

:: 3. Initialize git repo if this folder isn't one yet
if not exist "%REPO_DIR%\.git" (
    echo [INFO] Initializing git repository in "%REPO_DIR%"...
    git -C "%REPO_DIR%" init -b "%BRANCH%"
    if errorlevel 1 (
        git -C "%REPO_DIR%" init
        git -C "%REPO_DIR%" checkout -B "%BRANCH%"
    )
    git -C "%REPO_DIR%" remote add origin "%REPO_URL%"
) else (
    echo [OK] Git repo detected in "%REPO_DIR%".
    git -C "%REPO_DIR%" remote get-url origin >nul 2>&1
    if errorlevel 1 (
        git -C "%REPO_DIR%" remote add origin "%REPO_URL%"
    )
)

:: 4. Extract StarRushPython.zip into a clean temp folder and mirror into repo
set "TEMP_EXTRACT=%TEMP%\starrush_extract_%RANDOM%"
if exist "%TEMP_EXTRACT%" rmdir /s /q "%TEMP_EXTRACT%"
mkdir "%TEMP_EXTRACT%"

echo [INFO] Extracting "%ZIP_PATH%"...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath '%ZIP_PATH%' -DestinationPath '%TEMP_EXTRACT%' -Force"
if errorlevel 1 (
    echo [ERROR] Failed to extract %ZIP_NAME%.
    if exist "%TEMP_EXTRACT%" rmdir /s /q "%TEMP_EXTRACT%"
    pause
    exit /b 1
)

:: Handle zips that wrap files inside a top-level StarRushPython\ folder
set "EXTRACT_ROOT=%TEMP_EXTRACT%"
if exist "%TEMP_EXTRACT%\StarRushPython\main.py" (
    set "EXTRACT_ROOT=%TEMP_EXTRACT%\StarRushPython"
)

if not exist "%REPO_DIR%\StarRushPython" mkdir "%REPO_DIR%\StarRushPython"

echo [INFO] Updating "%REPO_DIR%\StarRushPython" (preserving local logs/settings)...
robocopy "%EXTRACT_ROOT%" "%REPO_DIR%\StarRushPython" /E /XD __pycache__ /XF *.pyc *.log crash.log mp_debug.log face_debug.log settings.json relay_config.json /NFL /NDL /NJH /NJS /NC /NS
set "RC=%ERRORLEVEL%"
if %RC% GEQ 8 (
    echo [ERROR] robocopy failed with code %RC%.
    if exist "%TEMP_EXTRACT%" rmdir /s /q "%TEMP_EXTRACT%"
    pause
    exit /b 1
)

if exist "%TEMP_EXTRACT%" rmdir /s /q "%TEMP_EXTRACT%"
echo [OK] Files extracted and updated.

:: 5. Stage, commit, and push to GitHub
cd /d "%REPO_DIR%"
git add -A

git diff --cached --quiet
if not errorlevel 1 (
    echo.
    echo [OK] No new changes detected. Repo is already up to date!
    if exist "%ZIP_PATH%" (
        del /f /q "%ZIP_PATH%"
        echo [OK] Deleted "%ZIP_PATH%".
    )
    pause
    exit /b 0
)

for /f "tokens=1-3 delims=/ " %%a in ('date /t') do set "TODAY=%%c-%%a-%%b"
for /f "tokens=1-2 delims=: " %%a in ('time /t') do set "NOW=%%a:%%b"
set "COMMIT_MSG=Update StarRushPython %TODAY% %NOW%"

echo [INFO] Committing: "%COMMIT_MSG%"
git commit -m "%COMMIT_MSG%"
if errorlevel 1 (
    echo [ERROR] git commit failed. Make sure git user.name and user.email are configured.
    pause
    exit /b 1
)

echo [INFO] Pushing to %REPO_URL% (%BRANCH%)...
git push -u origin "%BRANCH%"
if errorlevel 1 (
    echo.
    echo [ERROR] git push failed.
    echo         Make sure the repo exists at %REPO_URL% and you are signed in to GitHub.
    pause
    exit /b 1
)

echo.
echo ========================================================================
echo   SUCCESS! StarRushPython has been extracted and pushed to GitHub.
echo ========================================================================
echo.
if exist "%ZIP_PATH%" (
    del /f /q "%ZIP_PATH%"
    echo [OK] Deleted "%ZIP_PATH%".
)
echo.
pause
endlocal
