@echo off
REM ============================================================
REM  OpenClaw Windows 桌面客户端打包脚本 (与 Mac build.sh 对齐)
REM ============================================================
REM  前置: Windows 10/11 x64, Python 3.9+, 已安装 Google Chrome
REM
REM  用法:
REM    build.bat                    默认 prod (streage.cn:8898)
REM    build.bat --env=prod
REM    build.bat --env=test         test 环境 (streage.cn:8080)
REM    set OPENCLAW_DEFAULT_SERVER=http://x.x.x.x:yyyy && build.bat
REM
REM  产出:
REM    dist\OpenClaw\OpenClaw.exe
REM    dist\OpenClaw-win-x64.zip    (上传服务器用)
REM ============================================================
setlocal EnableExtensions EnableDelayedExpansion

cd /d "%~dp0"

set "BUILD_ENV=prod"
set "APP_NAME=OpenClaw"
set "DEFAULT_SERVER=http://streage.cn:8898"

for %%A in (%*) do (
  if /I "%%~A"=="--env=test" (
    set "BUILD_ENV=test"
    set "APP_NAME=OpenClaw-test"
    set "DEFAULT_SERVER=http://streage.cn:8080"
  )
  if /I "%%~A"=="--env=prod" (
    set "BUILD_ENV=prod"
    set "APP_NAME=OpenClaw"
    set "DEFAULT_SERVER=http://streage.cn:8898"
  )
)

if defined OPENCLAW_DEFAULT_SERVER set "DEFAULT_SERVER=!OPENCLAW_DEFAULT_SERVER!"

set "REPO_ROOT=..\.."
set "MAC_LAUNCHER=..\mac\launcher.py"
set "MAC_LAUNCHER_BAK=..\mac\launcher.py.bak-win-build"

echo.
echo ============================================================
echo   OpenClaw Windows Build  env=!BUILD_ENV!
echo ============================================================
echo   server url : !DEFAULT_SERVER!
echo   app name   : !APP_NAME!
echo   repo root  : %CD%\!REPO_ROOT!
echo.

if not exist "!MAC_LAUNCHER!" (
  echo [ERROR] 找不到 !MAC_LAUNCHER!
  echo         请在本仓库 installer\windows 目录下运行此脚本
  exit /b 1
)

if not exist "!REPO_ROOT!\skills" (
  echo [ERROR] 找不到 skills 目录: !REPO_ROOT!\skills
  exit /b 1
)

where python >nul 2>&1
if errorlevel 1 (
  echo [ERROR] 未找到 python，请安装 Python 3.9+ 并加入 PATH
  exit /b 1
)

for /f "delims=" %%V in ('python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"') do set PYVER=%%V
echo [OK] Python !PYVER!

python -c "import PyInstaller" 2>nul
if errorlevel 1 (
  echo [..] 安装 PyInstaller ...
  python -m pip install pyinstaller --quiet
)

python -c "import websockets" 2>nul
if errorlevel 1 (
  echo [..] 安装 websockets ...
  python -m pip install websockets --quiet
)

echo [OK] 依赖就绪

REM ---- 注入 DEFAULT_SERVER 到 mac/launcher.py (与 Mac 打包一致) ----
copy /Y "!MAC_LAUNCHER!" "!MAC_LAUNCHER_BAK!" >nul
python -c "import sys; from pathlib import Path; p=Path(sys.argv[1]); url=sys.argv[2]; t=p.read_text(encoding='utf-8'); old='DEFAULT_SERVER = os.environ.get(\"OPENCLAW_DEFAULT_SERVER\", \"http://streage.cn:8898\")'; new=f'DEFAULT_SERVER = \"{url}\"'; assert old in t, 'DEFAULT_SERVER line not found'; p.write_text(t.replace(old,new,1), encoding='utf-8'); print('[OK] injected', url)" "!MAC_LAUNCHER!" "!DEFAULT_SERVER!"
if errorlevel 1 (
  echo [ERROR] 注入 DEFAULT_SERVER 失败
  if exist "!MAC_LAUNCHER_BAK!" copy /Y "!MAC_LAUNCHER_BAK!" "!MAC_LAUNCHER!" >nul
  exit /b 1
)

set "OPENCLAW_DEFAULT_SERVER=!DEFAULT_SERVER!"

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist "!APP_NAME!.spec" del /f "!APP_NAME!.spec"
if exist OpenClaw.spec del /f OpenClaw.spec

echo.
echo [..] PyInstaller 打包中 (约 3-8 分钟) ...
echo.

python -m PyInstaller ^
  --name "!APP_NAME!" ^
  --noconfirm ^
  --clean ^
  --onedir ^
  --noconsole ^
  --paths "..\shared" ^
  --paths "..\.." ^
  --paths "..\..\skills" ^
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
  --add-data "..\shared\platform_chrome.py;shared" ^
  --add-data "..\..\skills;workspace\skills" ^
  "!MAC_LAUNCHER!"

set "BUILD_EXIT=!ERRORLEVEL!"

REM ---- 恢复 launcher.py ----
if exist "!MAC_LAUNCHER_BAK!" (
  copy /Y "!MAC_LAUNCHER_BAK!" "!MAC_LAUNCHER!" >nul
  del /f "!MAC_LAUNCHER_BAK!" >nul 2>&1
)

if not "!BUILD_EXIT!"=="0" (
  echo [ERROR] PyInstaller 失败, exit=!BUILD_EXIT!
  exit /b 1
)

if not exist "dist\!APP_NAME!\!APP_NAME!.exe" (
  echo [ERROR] 未找到 dist\!APP_NAME!\!APP_NAME!.exe
  exit /b 1
)

REM ---- 打 zip 方便上传服务器 ----
set "ZIP_NAME=OpenClaw-win-x64.zip"
if /I "!BUILD_ENV!"=="test" set "ZIP_NAME=OpenClaw-test-win-x64.zip"

if exist "dist\!ZIP_NAME!" del /f "dist\!ZIP_NAME!"

powershell -NoProfile -Command "Compress-Archive -Path 'dist\!APP_NAME!\*' -DestinationPath 'dist\!ZIP_NAME!' -Force"
if errorlevel 1 (
  echo [WARN] zip 打包失败, 可手动压缩 dist\!APP_NAME! 文件夹
) else (
  echo [OK] zip: dist\!ZIP_NAME!
)

echo.
echo ============================================================
echo   打包成功
echo ============================================================
echo   程序目录: %CD%\dist\!APP_NAME!\
echo   主程序  : dist\!APP_NAME!\!APP_NAME!.exe
echo   压缩包  : dist\!ZIP_NAME!
echo.
echo   本地测试:
echo     1. 双击 dist\!APP_NAME!\!APP_NAME!.exe
echo     2. 浏览器打开 http://127.0.0.1:8765
echo     3. 确认已连接 !DEFAULT_SERVER!
echo.
echo   上传到生产服务器 (在本机有 ssh lobster 时):
echo     scp dist\!ZIP_NAME! lobster:/root/.openclaw/workspace/installer/windows/dist/
echo     ssh lobster "cd /root/.openclaw/workspace/installer/windows/dist && unzip -o !ZIP_NAME! -d OpenClaw && cp OpenClaw/!APP_NAME!.exe /root/.openclaw/workspace/installer/windows/dist/OpenClaw/OpenClaw.exe"
echo.
echo   或只上传 zip 后告诉我, 我帮你在服务器解压并更新下载链接
echo ============================================================

endlocal
exit /b 0
