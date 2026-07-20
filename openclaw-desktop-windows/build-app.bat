@echo off
REM ============================================================
REM  智客源AI获客系统 · Windows 客户端完整打包（对齐 Mac build-app.sh）
REM  产出: dist\智客源AI获客系统\ + ZhiKeYuanAI-win.zip
REM ============================================================
setlocal EnableExtensions EnableDelayedExpansion

cd /d "%~dp0"

if exist "..\installer\mac\launcher.py" (
  set "OPENCLAW_ROOT=.."
) else (
  set "OPENCLAW_ROOT=..\openclaw"
)
set "APP_NAME=智客源AI获客系统"
set "ENGINE_NAME=ZhiKeYuanEngine"
set "DEFAULT_SERVER=http://streage.cn:8890"
set "MAC_LAUNCHER=%OPENCLAW_ROOT%\installer\mac\launcher.py"
set "MAC_LAUNCHER_BAK=%OPENCLAW_ROOT%\installer\mac\launcher.py.bak-win-zhikeyuan"
set "STAGING=%CD%\staging"
set "ENGINE_WS=%STAGING%\engine_workspace"

echo.
echo ============================================================
echo   智客源 Windows 客户端打包
echo ============================================================

if not exist "%MAC_LAUNCHER%" (
  echo [ERROR] 找不到 %MAC_LAUNCHER%
  exit /b 1
)

where python >nul 2>&1
if errorlevel 1 (
  echo [ERROR] 需要 Python 3.9+
  exit /b 1
)

for /f "delims=" %%V in ('python -c "import json;print(json.load(open('version.json',encoding='utf-8'))['client_version'])"') do set CLIENT_VER=%%V
for /f "delims=" %%V in ('python -c "import json;print(json.load(open('version.json',encoding='utf-8'))['client_build'])"') do set CLIENT_BUILD=%%V
echo   客户端版本: v!CLIENT_VER! build !CLIENT_BUILD!
echo   默认服务器: !DEFAULT_SERVER!

python -c "import PyInstaller" 2>nul
if errorlevel 1 python -m pip install pyinstaller --quiet
python -c "import websockets" 2>nul
if errorlevel 1 python -m pip install websockets --quiet

echo.
echo [1/5] 同步引擎 workspace ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0sync-engine-to-dist.ps1"
if errorlevel 1 exit /b 1

echo.
echo [2/5] 注入 DEFAULT_SERVER 到 launcher.py ...
copy /Y "%MAC_LAUNCHER%" "%MAC_LAUNCHER_BAK%" >nul
python -c "from pathlib import Path; p=Path(r'%MAC_LAUNCHER%'); url=r'%DEFAULT_SERVER%'; t=p.read_text(encoding='utf-8'); marker='DEFAULT_SERVER = os.environ.get'; idx=t.find(marker); assert idx>=0, 'DEFAULT_SERVER not found'; line_end=t.find(chr(10), idx); old=t[idx:line_end]; new='DEFAULT_SERVER = \"'+url+'\"'; p.write_text(t.replace(old,new,1), encoding='utf-8'); print('[OK]', url)"
if errorlevel 1 (
  copy /Y "%MAC_LAUNCHER_BAK%" "%MAC_LAUNCHER%" >nul
  exit /b 1
)

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist "%STAGING%\engine_dist" rmdir /s /q "%STAGING%\engine_dist"

echo.
echo [3/5] PyInstaller 打包内置引擎 ...
set "OPENCLAW_DEFAULT_SERVER=%DEFAULT_SERVER%"
python -m PyInstaller ^
  --name "%ENGINE_NAME%" ^
  --noconfirm --clean --onedir --noconsole ^
  --distpath "%STAGING%\engine_dist" ^
  --workpath "%STAGING%\engine_build" ^
  --specpath "%STAGING%" ^
  --paths "%OPENCLAW_ROOT%\installer\shared" ^
  --paths "%OPENCLAW_ROOT%" ^
  --paths "%OPENCLAW_ROOT%\skills" ^
  --hidden-import platform_chrome ^
  --hidden-import centers.tasks.local_engine ^
  --hidden-import centers.tasks.platform_config ^
  --hidden-import centers.tasks.runner ^
  --hidden-import centers.tasks.center ^
  --hidden-import centers.intent.vocab_snapshot ^
  --hidden-import centers.intent.center ^
  --hidden-import centers.intent.db ^
  --hidden-import centers.accounts.center ^
  --hidden-import centers.accounts.task_state ^
  --hidden-import centers.vocab ^
  --hidden-import platforms.xiaohongshu.tasks.acquisition ^
  --hidden-import platforms.xiaohongshu.config ^
  --hidden-import platforms.douyin.tasks.acquisition ^
  --hidden-import platforms.douyin.config ^
  --hidden-import skills.library.loader ^
  --hidden-import websockets ^
  --hidden-import websockets.sync ^
  --hidden-import websockets.sync.client ^
  --hidden-import websockets.exceptions ^
  --add-data "%STAGING%\shared;shared" ^
  --add-data "%ENGINE_WS%\platforms;workspace\platforms" ^
  --add-data "%ENGINE_WS%\centers;workspace\centers" ^
  --add-data "%ENGINE_WS%\skills;workspace\skills" ^
  "%STAGING%\launcher.py"

set "ENGINE_EXIT=!ERRORLEVEL!"
if exist "%MAC_LAUNCHER_BAK%" (
  copy /Y "%MAC_LAUNCHER_BAK%" "%MAC_LAUNCHER%" >nul
  del /f "%MAC_LAUNCHER_BAK%" >nul 2>&1
)
if not "!ENGINE_EXIT!"=="0" (
  echo [ERROR] 引擎打包失败
  exit /b 1
)

echo.
echo [4/5] PyInstaller 打包客户端壳 ...
if not exist "dist\Bundled" mkdir "dist\Bundled"
if not exist "dist\Bundled\Engine" mkdir "dist\Bundled\Engine"
xcopy /E /I /Y "%STAGING%\engine_dist\%ENGINE_NAME%\*" "dist\Bundled\Engine\" >nul

python -m PyInstaller ^
  --name "%APP_NAME%" ^
  --noconfirm --clean --onedir --windowed ^
  --paths "shell" ^
  --add-data "dist\Bundled;Bundled" ^
  --add-data "version.json;." ^
  shell\main.py

if errorlevel 1 (
  echo [ERROR] 客户端壳打包失败
  exit /b 1
)

REM 将 Bundled 引擎复制进最终目录（add-data 可能在 _internal 内）
if exist "dist\%APP_NAME%\Bundled" (
  echo [OK] Bundled 引擎已嵌入
) else (
  mkdir "dist\%APP_NAME%\Bundled\Engine" 2>nul
  xcopy /E /I /Y "%STAGING%\engine_dist\%ENGINE_NAME%\*" "dist\%APP_NAME%\Bundled\Engine\" >nul
)

echo.
echo [5/5] 生成 ZhiKeYuanAI-win.zip ...
set "ZIP_OUT=%CD%\ZhiKeYuanAI-win.zip"
if exist "!ZIP_OUT!" del /f "!ZIP_OUT!"
powershell -NoProfile -Command "Compress-Archive -Path 'dist\%APP_NAME%\*' -DestinationPath '!ZIP_OUT!' -Force"

for /f "delims=" %%E in ('python -c "import re; t=open(r''%MAC_LAUNCHER%'','',encoding=''utf-8'').read(); m=re.search(r''APP_VERSION = \"([^\"]+)\"'', t); print(m.group(1) if m else ''unknown'')') do set ENGINE_VER=%%E

echo.
echo ============================================================
echo   打包成功
echo ============================================================
echo   程序目录: dist\%APP_NAME%\
echo   主程序  : dist\%APP_NAME%\%APP_NAME%.exe
echo   压缩包  : !ZIP_OUT!
echo   客户端  : v!CLIENT_VER! build !CLIENT_BUILD!
echo   引擎    : !ENGINE_VER!
echo.
echo   归档到 releases/test/windows/:
echo     set CLIENT_VERSION=!CLIENT_VER!
echo     set CLIENT_BUILD=!CLIENT_BUILD!
echo     set ENGINE_VERSION=!ENGINE_VER!
echo     set UPLOAD_RELEASE=1
echo     bash scripts\archive-release.sh dist\..\..\ZhiKeYuanAI-win.zip
echo ============================================================

endlocal
exit /b 0
