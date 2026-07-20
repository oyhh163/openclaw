#!/bin/bash
# Windows 客户端 zip 归档到 releases/test/windows/
# 用法:
#   ./archive-release.sh dist/OpenClaw-win-x64.zip
#   CLIENT_VERSION=1.0.0 CLIENT_BUILD=1 ENGINE_VERSION=1.5.13 ./archive-release.sh dist/OpenClaw-win-x64.zip
#   UPLOAD_RELEASE=1 ./archive-release.sh dist/OpenClaw-win-x64.zip
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
WORKSPACE_ROOT="$(cd "$ROOT/../.." && pwd)"
PLATFORM_ID="windows"
ZIP_IN="${1:-$ROOT/dist/OpenClaw-win-x64.zip}"
RELEASES_DIR="${RELEASES_DIR:-$WORKSPACE_ROOT/installer/mac/releases/test/$PLATFORM_ID}"
MANIFEST="$RELEASES_DIR/manifest.json"

if [[ ! -f "$ZIP_IN" ]]; then
  echo "!! zip 不存在: $ZIP_IN" >&2
  exit 1
fi

CLIENT_VER="${CLIENT_VERSION:-0.0.0}"
CLIENT_BUILD="${CLIENT_BUILD:-0}"
ENGINE_VER="${ENGINE_VERSION:-unknown}"
CODE_REV="${ENGINE_CODE_REV:-}"

if [[ "$CLIENT_VER" == "0.0.0" ]]; then
  base=$(basename "$ZIP_IN" .zip)
  if [[ "$base" =~ v([0-9.]+)-build([0-9]+)-engine(.+) ]]; then
    CLIENT_VER="${BASH_REMATCH[1]}"
    CLIENT_BUILD="${BASH_REMATCH[2]}"
    ENGINE_VER="${BASH_REMATCH[3]}"
  fi
fi

ARCHIVE_NAME="ZhiKeYuanAI-win-v${CLIENT_VER}-build${CLIENT_BUILD}-engine${ENGINE_VER}.zip"
mkdir -p "$RELEASES_DIR"
ARCHIVE_PATH="$RELEASES_DIR/$ARCHIVE_NAME"
cp -f "$ZIP_IN" "$ARCHIVE_PATH"

SHA256=$(shasum -a 256 "$ARCHIVE_PATH" | awk '{print $1}')
SIZE=$(stat -f%z "$ARCHIVE_PATH" 2>/dev/null || stat -c%s "$ARCHIVE_PATH")
NOW=$(date -u +"%Y-%m-%dT%H:%M:%SZ")

python3 - <<PY
import json, os
manifest_path = "$MANIFEST"
platform_id = "$PLATFORM_ID"
entry = {
    "client_version": "$CLIENT_VER",
    "client_build": int("$CLIENT_BUILD"),
    "engine_version": "$ENGINE_VER",
    "engine_code_rev": "$CODE_REV",
    "filename": "$ARCHIVE_NAME",
    "platform": "windows",
    "arch": "x64",
    "sha256": "$SHA256",
    "size_bytes": int("$SIZE"),
    "archived_at": "$NOW",
}
data = {"releases": [], "policy": f"构建自动归档到 releases/test/{platform_id}/ 测试包备份"}
if os.path.isfile(manifest_path):
    with open(manifest_path, encoding="utf-8") as f:
        data = json.load(f)
rels = [r for r in data.get("releases", []) if r.get("filename") != entry["filename"]]
rels.append(entry)
data["releases"] = sorted(rels, key=lambda r: (r.get("client_version",""), r.get("client_build",0), r.get("archived_at","")))
with open(manifest_path, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
print(json.dumps(entry, ensure_ascii=False, indent=2))
PY

echo "==> 已归档 [$PLATFORM_ID]: $ARCHIVE_PATH"
echo "    清单: $MANIFEST"

if [[ "${UPLOAD_RELEASE:-}" == "1" ]]; then
  REMOTE="${RELEASE_REMOTE:-lobster:/root/.openclaw/workspace/installer/mac/releases/test/$PLATFORM_ID/}"
  echo "==> 上传到服务器 releases/test/$PLATFORM_ID …"
  ssh "${REMOTE%%:*}" "mkdir -p ${REMOTE#*:}"
  scp "$ARCHIVE_PATH" "$MANIFEST" "$REMOTE"
  echo "    服务器: $REMOTE$ARCHIVE_NAME"
fi
