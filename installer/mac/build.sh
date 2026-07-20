#!/bin/bash
# ============================================
# OpenClaw Mac App 打包脚本
# ============================================
# 用法:
#   bash build.sh                  # 默认 prod (streage.cn:8898)
#   bash build.sh --env=prod       # 显式 prod
#   bash build.sh --env=test       # test  (streage.cn:8080)
#   OPENCLAW_DEFAULT_SERVER=http://x.x.x.x:yyyy bash build.sh  # 自定义
# 产出: dist/OpenClaw.app (prod) 或 dist/OpenClaw-test.app (test)
# ============================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

# ---- 解析环境参数 ----
BUILD_ENV="prod"
APP_BUNDLE_NAME="OpenClaw"
DMG_BUNDLE_NAME="OpenClaw"
APP_BUNDLE_ID="com.openclaw.desktop"
DEFAULT_SERVER_VAL="http://streage.cn:8898"
TARGET_ARCH="arm64"

for arg in "$@"; do
  case "$arg" in
    --env=prod)
      BUILD_ENV="prod"
      ;;
    --env=test)
      BUILD_ENV="test"
      APP_BUNDLE_NAME="OpenClaw-test"
      DMG_BUNDLE_NAME="OpenClaw-test"
      APP_BUNDLE_ID="com.openclaw.desktop.test"
      DEFAULT_SERVER_VAL="http://streage.cn:8080"
      ;;
    --arch=arm64)
      TARGET_ARCH="arm64"
      ;;
    --arch=x86_64)
      TARGET_ARCH="x86_64"
      ;;
    --arch=universal2)
      TARGET_ARCH="universal2"
      ;;
    *)
      echo "❌ 未知参数: $arg (支持: --env=prod|test, --arch=arm64|x86_64|universal2)"
      exit 1
      ;;
  esac
done

# 显式 OPENCLAW_DEFAULT_SERVER 覆盖
if [ -n "${OPENCLAW_DEFAULT_SERVER:-}" ]; then
  DEFAULT_SERVER_VAL="$OPENCLAW_DEFAULT_SERVER"
  # 根据 URL 自动推断 build env, 便于 dmg 命名
  case "$DEFAULT_SERVER_VAL" in
    *streage.cn:8080*)  BUILD_ENV="test"  ;;
    *streage.cn:8898*)  BUILD_ENV="prod"  ;;
  esac
  case "$BUILD_ENV" in
    test)
      APP_BUNDLE_NAME="OpenClaw-test"
      DMG_BUNDLE_NAME="OpenClaw-test"
      APP_BUNDLE_ID="com.openclaw.desktop.test"
      ;;
  esac
fi

echo "🦞 OpenClaw Mac App 打包 (环境: $BUILD_ENV)"
echo "============================================"
echo "  server url :  $DEFAULT_SERVER_VAL"
echo "  bundle name:  $APP_BUNDLE_NAME"
echo "  bundle id  :  $APP_BUNDLE_ID"
echo "  arch      :  $TARGET_ARCH"
echo ""

HOST_ARCH=$(uname -m)
if [ "$TARGET_ARCH" = "universal2" ] && [ "$HOST_ARCH" != "arm64" ]; then
    echo "❌ --arch=universal2 必须在 Apple Silicon (arm64) 上构建"
    echo "   当前主机架构: $HOST_ARCH"
    exit 1
fi


# 1. 检查 Python
if ! command -v python3 &>/dev/null; then
    echo "❌ 需要 Python 3.9+，请先安装"
    exit 1
fi

PYTHON_VER=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
echo "✅ Python $PYTHON_VER"

# 2. 安装 PyInstaller（如果未安装）
if ! python3 -c "import PyInstaller" 2>/dev/null; then
    echo "📦 安装 PyInstaller..."
    pip3 install pyinstaller --quiet
fi
echo "✅ PyInstaller 已就绪"

# 3. 清理旧产物
rm -rf build dist "OpenClaw.spec" "${APP_BUNDLE_NAME}.spec"

# 4. 打包 (传 OPENCLAW_DEFAULT_SERVER 给 PyInstaller 嵌进二进制)
echo "🔨 开始打包..."

# 关键: PyInstaller 不会把 build-time 环境变量自动注入 runtime (双击 .app 时
# 只有 Info.plist 的 LSEnvironment 和系统 env 生效), 所以我们用最稳的办法:
#   1. 直接修改原 launcher.py 的 DEFAULT_SERVER 常量 (os.environ.get 兜底)
#   2. 跑 PyInstaller
#   3. 打完后恢复原值
#   用 sed -i + trap 兜底恢复, 中途 Ctrl-C 也会恢复.
LAUNCHER_FILE="launcher.py"
ORIG_LINE='DEFAULT_SERVER = os.environ.get("OPENCLAW_DEFAULT_SERVER", "http://streage.cn:8898")'
NEW_LINE="DEFAULT_SERVER = \"$DEFAULT_SERVER_VAL\""

# 备份并替换
cp "$LAUNCHER_FILE" "$LAUNCHER_FILE.bak-$BUILD_ENV-$$"
sed -i '' "s|^$ORIG_LINE$|$NEW_LINE|" "$LAUNCHER_FILE" 2>/dev/null || \
  sed -i "s|^$ORIG_LINE$|$NEW_LINE|" "$LAUNCHER_FILE"
trap "mv '$LAUNCHER_FILE.bak-$BUILD_ENV-$$' '$LAUNCHER_FILE' 2>/dev/null; rm -f '$LAUNCHER_FILE.bak-$BUILD_ENV-$$'" EXIT

echo "  注入 URL: $DEFAULT_SERVER_VAL"
grep -n "DEFAULT_SERVER = " "$LAUNCHER_FILE" | head -1

export OPENCLAW_DEFAULT_SERVER="$DEFAULT_SERVER_VAL"

PYINSTALLER_TARGET_ARCH_FLAG=""
if [ "$TARGET_ARCH" = "universal2" ] || [ "$TARGET_ARCH" = "arm64" ] || [ "$TARGET_ARCH" = "x86_64" ]; then
    PYINSTALLER_TARGET_ARCH_FLAG="--target-arch $TARGET_ARCH"
fi

python3 -m PyInstaller \
    --name "$APP_BUNDLE_NAME" \
    --windowed \
    --noconfirm \
    --clean \
    --onedir \
    --paths "../shared" \
    --paths "../.." \
    --paths "../../skills" \
    --hidden-import platform_chrome \
    --hidden-import centers.tasks.local_engine \
    --hidden-import centers.tasks.platform_config \
    --hidden-import centers.tasks.runner \
    --hidden-import centers.tasks.center \
    --hidden-import centers.intent.vocab_snapshot \
    --hidden-import centers.intent.center \
    --hidden-import centers.intent.db \
    --hidden-import centers.accounts.center \
    --hidden-import centers.accounts.task_state \
    --hidden-import centers.vocab \
    --hidden-import platforms.xiaohongshu.tasks.acquisition \
    --hidden-import platforms.xiaohongshu.config \
    --hidden-import skills.library.loader \
    --hidden-import websockets \
    --hidden-import websockets.sync \
    --hidden-import websockets.sync.client \
    --hidden-import websockets.exceptions \
    --osx-bundle-identifier "$APP_BUNDLE_ID" \
    --add-data "launcher.py:." \
    --add-data "../shared/platform_chrome.py:shared" \
    --add-data "../../skills:workspace/skills" \
    $PYINSTALLER_TARGET_ARCH_FLAG \
    launcher.py

# 恢复原 launcher.py (trap 也会兜底, 这里显式做一次)
mv "$LAUNCHER_FILE.bak-$BUILD_ENV-$$" "$LAUNCHER_FILE" 2>/dev/null
trap - EXIT

# 5. 检查产物
if [ -d "dist/${APP_BUNDLE_NAME}.app" ]; then
    # 5.1 注入 CFBundleURLTypes (注册 openclaw:// URL scheme)
    #     让浏览器/桌面客户端页面可以 <a href="openclaw://..."> 一键唤起 app
    PLIST="dist/${APP_BUNDLE_NAME}.app/Contents/Info.plist"
    PLIST_BUDDY="/usr/libexec/PlistBuddy"
    if [ -x "$PLIST_BUDDY" ] && [ -f "$PLIST" ]; then
        "$PLIST_BUDDY" -c "Delete :CFBundleURLTypes" "$PLIST" 2>/dev/null || true
        "$PLIST_BUDDY" -c "Add :CFBundleURLTypes array" "$PLIST" 2>/dev/null || true
        "$PLIST_BUDDY" -c "Add :CFBundleURLTypes:0 dict" "$PLIST" 2>/dev/null || true
        "$PLIST_BUDDY" -c "Add :CFBundleURLTypes:0:CFBundleURLName string com.openclaw.desktop.url" "$PLIST" 2>/dev/null || true
        "$PLIST_BUDDY" -c "Add :CFBundleURLTypes:0:CFBundleURLSchemes array" "$PLIST" 2>/dev/null || true
        "$PLIST_BUDDY" -c "Add :CFBundleURLTypes:0:CFBundleURLSchemes:0 string openclaw" "$PLIST" 2>/dev/null || true
        if "$PLIST_BUDDY" -c "Print :CFBundleURLTypes" "$PLIST" >/dev/null 2>&1; then
            echo "🔗 已注册 openclaw:// URL scheme"
        else
            echo "⚠️  URL scheme 注册失败, 但不影响 app 启动"
        fi
    fi

    # 5.2 修一下版本号 (PyInstaller 默认给 0.0.0)
    if [ -x "$PLIST_BUDDY" ] && [ -f "$PLIST" ]; then
        LAUNCHER_VER=$(grep -oE 'APP_VERSION = "[0-9.]+"' launcher.py | head -1 | grep -oE '[0-9.]+')
        if [ -n "$LAUNCHER_VER" ]; then
            "$PLIST_BUDDY" -c "Set :CFBundleShortVersionString $LAUNCHER_VER" "$PLIST" 2>/dev/null || true
            BUILD_NUM=$(echo "$LAUNCHER_VER" | tr -d '.')
            "$PLIST_BUDDY" -c "Set :CFBundleVersion $BUILD_NUM" "$PLIST" 2>/dev/null || true
            echo "📦 版本: v$LAUNCHER_VER (build $BUILD_NUM)"
        fi
    fi

    echo ""
    echo "✅ 打包成功!"
    echo "📍 产物位置: $(pwd)/dist/${APP_BUNDLE_NAME}.app"
    echo ""
    echo "使用方法:"
    echo "  1. 双击 dist/${APP_BUNDLE_NAME}.app 启动"
    echo "  2. 输入服务器地址 (默认已是 ${DEFAULT_SERVER_VAL})"
    echo "  3. 点击「连接」"
    echo ""
    echo "分发: 将 dist/${APP_BUNDLE_NAME}.app 拖到 Applications 文件夹即可"
    echo "      (建议拖到 /Applications/${APP_BUNDLE_NAME}.app, 避免覆盖 prod)"
else
    echo "❌ 打包失败，请检查上方日志"
    exit 1
fi
