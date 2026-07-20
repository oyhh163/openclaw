#!/bin/bash
# 用法:
#   bash build_dmg.sh            # 默认 prod  (打 OpenClaw.dmg)
#   bash build_dmg.sh --env=test # test 环境 (打 OpenClaw-test.dmg)
#   bash build_dmg.sh --arch=universal2  # Intel + Apple Silicon
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

# 解析 --env= 和 --arch=
BUILD_ENV="prod"
APP_BUNDLE_NAME="OpenClaw"
DMG_NAME="OpenClaw"
for arg in "$@"; do
  case "$arg" in
    --env=prod) BUILD_ENV="prod" ;;
    --env=test)
      BUILD_ENV="test"
      APP_BUNDLE_NAME="OpenClaw-test"
      DMG_NAME="OpenClaw-test"
      ;;
    --arch=*)
      ;;
  esac
done

echo "🦞 OpenClaw DMG 打包 (环境: $BUILD_ENV)"

if [ ! -d "dist/${APP_BUNDLE_NAME}.app" ]; then
    echo "📦 先打包 .app..."
    bash build.sh "$@"
fi

if ! command -v create-dmg &>/dev/null; then
    echo "📦 安装 create-dmg..."
    brew install create-dmg --quiet 2>/dev/null || { echo "需要 brew install create-dmg"; exit 1; }
fi

rm -f "dist/${DMG_NAME}.dmg"
create-dmg \
    --volname "$DMG_NAME" \
    --window-size 600 400 \
    --icon-size 100 \
    --icon "${APP_BUNDLE_NAME}.app" 150 190 \
    --hide-extension "${APP_BUNDLE_NAME}.app" \
    --app-drop-link 450 190 \
    "dist/${DMG_NAME}.dmg" \
    "dist/${APP_BUNDLE_NAME}.app" || true

if [ -f "dist/${DMG_NAME}.dmg" ]; then
    echo "✅ DMG 打包成功: dist/${DMG_NAME}.dmg"
else
    echo "❌ DMG 创建失败"
    exit 1
fi
