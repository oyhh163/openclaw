"""platform_config.py 单元测试

覆盖:
  1. 旧配置 (无 platforms 字段) → 走 legacy fallback
  2. 新配置 (有 platforms 字段) → 用用户值
  3. 部分覆盖 (部分平台有 cdp_port 覆盖) → 混合优先级
  4. 端口冲突检测
  5. chrome_pid 读写
  6. 向后兼容: 旧 cdp_port=9222 仍能跑 xiaohongshu
  7. all_platforms / platform_label 显示

运行: cd /Users/gouxiaobao/Desktop/openclaw/openclaw && python3 -m pytest tests/test_platform_config.py -v
或:   python3 tests/test_platform_config.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# 让 tests/ 目录能找到 centers/
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from centers.tasks import platform_config  # noqa: E402


class TestPlatformConfig(unittest.TestCase):
    """platform_config.py 单元测试."""

    def setUp(self):
        # 临时 HOME, 不污染真实配置
        self.tmp_home = tempfile.mkdtemp(prefix="openclaw-test-")
        self._old_home = os.environ.get("HOME", "")
        os.environ["HOME"] = self.tmp_home
        # 临时 config 路径
        self.tmp_config = Path(self.tmp_home) / ".openclaw" / "launcher_config.json"

    def tearDown(self):
        os.environ["HOME"] = self._old_home
        shutil.rmtree(self.tmp_home, ignore_errors=True)

    def _write_config(self, data: dict) -> None:
        self.tmp_config.parent.mkdir(parents=True, exist_ok=True)
        with open(self.tmp_config, "w", encoding="utf-8") as f:
            json.dump(data, f)

    # ---- 1. 旧配置兼容 ----

    def test_legacy_config_no_platforms_field(self):
        """旧配置 (无 platforms 字段) → 自动 fallback 到 xiaohongshu 单平台."""
        self._write_config({"cdp_port": 9222, "server_url": "http://x"})
        plats = platform_config.get_enabled_platforms()
        self.assertIn("xiaohongshu", plats)
        self.assertTrue(plats["xiaohongshu"]["enabled"])
        self.assertEqual(plats["xiaohongshu"]["cdp_port"], 9222)

    def test_legacy_config_preserves_user_data_dir(self):
        """旧配置: 显式 user_data_dir 字段应被尊重 (虽然 launcher 写的是 last_chrome_pid)."""
        self._write_config({
            "cdp_port": 9222,
            "last_chrome_pid": 12345,
        })
        plats = platform_config.get_enabled_platforms()
        self.assertEqual(plats["xiaohongshu"]["chrome_pid"], 12345)

    def test_legacy_default_cdp_port_9222(self):
        """无 cdp_port 字段时 fallback 到 9222."""
        self._write_config({})
        plats = platform_config.get_enabled_platforms()
        self.assertEqual(plats["xiaohongshu"]["cdp_port"], 9222)

    def test_no_config_file_at_all(self):
        """配置文件不存在 → 仍返回 legacy xiaohongshu 平台."""
        # 不写任何东西
        plats = platform_config.get_enabled_platforms()
        self.assertIn("xiaohongshu", plats)
        self.assertTrue(plats["xiaohongshu"]["enabled"])
        self.assertEqual(plats["xiaohongshu"]["cdp_port"], 9222)

    # ---- 2. 新配置 ----

    def test_new_config_multi_platform(self):
        """新配置: 多个平台独立配置."""
        self._write_config({
            "platforms": {
                "xiaohongshu": {
                    "enabled": True,
                    "cdp_port": 18800,
                    "user_data_dir": "~/.openclaw/chrome_data/xhs",
                },
                "douyin": {
                    "enabled": True,
                    "cdp_port": 18801,
                    "user_data_dir": "~/.openclaw/chrome_data/dy",
                },
                "gongzhonghao": {
                    "enabled": False,  # 显式禁用
                    "cdp_port": 18802,
                },
            }
        })
        plats = platform_config.get_enabled_platforms()
        self.assertTrue(plats["xiaohongshu"]["enabled"])
        self.assertEqual(plats["xiaohongshu"]["cdp_port"], 18800)
        self.assertTrue(plats["douyin"]["enabled"])
        self.assertEqual(plats["douyin"]["cdp_port"], 18801)
        self.assertFalse(plats["gongzhonghao"]["enabled"])

    def test_new_config_partial_override(self):
        """新配置: 用户只覆盖部分字段, 其余用默认."""
        self._write_config({
            "platforms": {
                "xiaohongshu": {"enabled": True, "cdp_port": 19999},
            }
        })
        plats = platform_config.get_enabled_platforms()
        xhs = plats["xiaohongshu"]
        # cdp_port 用用户值
        self.assertEqual(xhs["cdp_port"], 19999)
        # user_data_dir 用 PLATFORM_DEFAULTS
        self.assertIn("xiaohongshu", xhs["user_data_dir"])

    # ---- 3. chrome_pid 读写 ----

    def test_chrome_pid_set_and_get(self):
        """set_platform_chrome_pid → get_platform_chrome_pid 一致."""
        self._write_config({
            "platforms": {
                "xiaohongshu": {"enabled": True, "cdp_port": 18800},
            }
        })
        platform_config.set_platform_chrome_pid("xiaohongshu", 12345)
        self.assertEqual(
            platform_config.get_platform_chrome_pid("xiaohongshu"), 12345
        )

    def test_chrome_pid_set_invalid_platform_no_crash(self):
        """设置未知平台不应崩溃 (保持原 config 不动)."""
        self._write_config({
            "platforms": {
                "xiaohongshu": {"enabled": True, "cdp_port": 18800, "chrome_pid": 100},
            }
        })
        platform_config.set_platform_chrome_pid("nonexistent", 999)
        # 原 xiaohongshu PID 不变
        self.assertEqual(
            platform_config.get_platform_chrome_pid("xiaohongshu"), 100
        )

    def test_chrome_pid_set_zero_ignored(self):
        """set_platform_chrome_pid(pid=0) → 不写入."""
        self._write_config({
            "platforms": {
                "xiaohongshu": {"enabled": True, "cdp_port": 18800, "chrome_pid": 100},
            }
        })
        platform_config.set_platform_chrome_pid("xiaohongshu", 0)
        self.assertEqual(
            platform_config.get_platform_chrome_pid("xiaohongshu"), 100
        )

    # ---- 4. 端口冲突检测 ----

    def test_no_port_conflict(self):
        """无冲突 → 空列表."""
        self._write_config({
            "platforms": {
                "xiaohongshu": {"enabled": True, "cdp_port": 18800},
                "douyin": {"enabled": True, "cdp_port": 18801},
            }
        })
        self.assertEqual(platform_config.validate_no_port_conflict(), [])

    def test_port_conflict_detected(self):
        """两个平台同端口 → 返回冲突描述."""
        self._write_config({
            "platforms": {
                "xiaohongshu": {"enabled": True, "cdp_port": 18800},
                "douyin": {"enabled": True, "cdp_port": 18800},  # 冲突!
            }
        })
        conflicts = platform_config.validate_no_port_conflict()
        self.assertEqual(len(conflicts), 1)
        self.assertIn("18800", conflicts[0])
        self.assertIn("xiaohongshu", conflicts[0])
        self.assertIn("douyin", conflicts[0])

    def test_port_conflict_ignore_disabled(self):
        """禁用的平台不参与冲突检测."""
        self._write_config({
            "platforms": {
                "xiaohongshu": {"enabled": True, "cdp_port": 18800},
                "douyin": {"enabled": False, "cdp_port": 18800},  # 禁用, 忽略
            }
        })
        self.assertEqual(platform_config.validate_no_port_conflict(), [])

    # ---- 5. 单平台查询 ----

    def test_get_platform_cdp_enabled(self):
        """启用平台: 返回 cdp_port."""
        self._write_config({
            "platforms": {
                "xiaohongshu": {"enabled": True, "cdp_port": 19999},
            }
        })
        self.assertEqual(platform_config.get_platform_cdp("xiaohongshu"), 19999)

    def test_get_platform_cdp_disabled_returns_zero(self):
        """禁用平台: 返回 0 (不可用)."""
        self._write_config({
            "platforms": {
                "xiaohongshu": {"enabled": False, "cdp_port": 19999},
            }
        })
        self.assertEqual(platform_config.get_platform_cdp("xiaohongshu"), 0)

    def test_get_platform_cdp_unknown_returns_zero(self):
        """未知平台: 返回 0."""
        self._write_config({})
        self.assertEqual(platform_config.get_platform_cdp("unknown"), 0)

    def test_get_platform_user_data_dir_expanded(self):
        """user_data_dir 返回 ~ 展开后的绝对路径."""
        self._write_config({
            "platforms": {
                "xiaohongshu": {
                    "enabled": True,
                    "user_data_dir": "~/.openclaw/chrome_data/xhs",
                },
            }
        })
        udd = platform_config.get_platform_user_data_dir("xiaohongshu")
        self.assertFalse(udd.startswith("~"))
        self.assertIn("chrome_data", udd)
        self.assertIn("xhs", udd)

    # ---- 6. 平台列表 / 标签 ----

    def test_all_platforms_includes_known(self):
        """all_platforms 返回已知平台列表."""
        plats = platform_config.all_platforms()
        self.assertIn("xiaohongshu", plats)
        self.assertIn("douyin", plats)

    def test_platform_label_known(self):
        """platform_label 返回中文标签."""
        self.assertEqual(
            platform_config.platform_label("xiaohongshu"), "小红书"
        )
        self.assertEqual(
            platform_config.platform_label("douyin"), "抖音"
        )

    def test_platform_label_unknown_returns_raw(self):
        """platform_label 未知平台 → 返回原 platform 名."""
        self.assertEqual(
            platform_config.platform_label("unknown"), "unknown"
        )

    # ---- 7. PLATFORM_DEFAULTS 完整性 ----

    def test_all_defaults_have_required_fields(self):
        """PLATFORM_DEFAULTS 每个平台都有 cdp_port 和 user_data_dir."""
        for plat, cfg in platform_config.PLATFORM_DEFAULTS.items():
            self.assertIn("cdp_port", cfg, f"{plat} 缺 cdp_port")
            self.assertIn("user_data_dir", cfg, f"{plat} 缺 user_data_dir")
            self.assertIsInstance(cfg["cdp_port"], int)
            self.assertGreater(cfg["cdp_port"], 0)

    def test_all_default_ports_unique(self):
        """PLATFORM_DEFAULTS 各平台 cdp_port 必须唯一 (避免启动冲突)."""
        ports = [cfg["cdp_port"] for cfg in platform_config.PLATFORM_DEFAULTS.values()]
        self.assertEqual(len(ports), len(set(ports)), f"端口有重复: {ports}")

    # ---- 8. 边界 ----

    def test_corrupted_config_returns_empty(self):
        """损坏的 JSON → 返回空 dict → 走 legacy."""
        self.tmp_config.parent.mkdir(parents=True, exist_ok=True)
        with open(self.tmp_config, "w") as f:
            f.write("not json {{{")
        plats = platform_config.get_enabled_platforms()
        # 应该走 legacy
        self.assertIn("xiaohongshu", plats)

    def test_platforms_field_not_dict(self):
        """platforms 字段是 list 或别的 → 走 legacy."""
        self._write_config({"platforms": ["invalid"]})
        plats = platform_config.get_enabled_platforms()
        self.assertIn("xiaohongshu", plats)


if __name__ == "__main__":
    unittest.main(verbosity=2)
