@echo off
REM Start Appium server with ANDROID_HOME set
REM Run this before using mobile grabber

IF "%ANDROID_HOME%"=="" (
    set ANDROID_HOME=D:\platform-tools-latest-windows
    set ANDROID_SDK_ROOT=D:\platform-tools-latest-windows
)

echo Starting Appium server with ANDROID_HOME=%ANDROID_HOME%...
where appium >nul 2>nul
IF NOT ERRORLEVEL 1 (
    appium --address 127.0.0.1 --port 4723
    goto :eof
)

IF EXIST "%APPDATA%\npm\appium.cmd" (
    "%APPDATA%\npm\appium.cmd" --address 127.0.0.1 --port 4723
    goto :eof
)

echo Appium command not found.
echo Install or repair Appium:
echo   npm install -g appium
echo   appium driver install uiautomator2
pause
