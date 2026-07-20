#!/usr/bin/env python3
"""
OpenClaw 本地执行器 - Windows 入口
与 Mac 版共用 installer/mac/launcher.py（控制面板、租约、采集逻辑一致）。
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_SHARED = _ROOT / "shared"
_MAC = _ROOT / "mac"

if getattr(sys, "frozen", False):
    _bundle = Path(getattr(sys, "_MEIPASS", ""))
    for sub in ("shared", "mac"):
        p = _bundle / sub
        if p.is_dir():
            s = str(p)
            if s not in sys.path:
                sys.path.insert(0, s)
    _MAC_LAUNCHER = _bundle / "mac" / "launcher.py"
else:
    for p in (_SHARED, _MAC):
        s = str(p)
        if p.is_dir() and s not in sys.path:
            sys.path.insert(0, s)
    _MAC_LAUNCHER = _MAC / "launcher.py"

if not _MAC_LAUNCHER.is_file():
    raise SystemExit(f"缺少启动文件: {_MAC_LAUNCHER}")

runpy.run_path(str(_MAC_LAUNCHER), run_name="__main__")
