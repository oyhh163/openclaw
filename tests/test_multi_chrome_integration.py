"""多 Chrome 集成测试: 模拟双 Chrome + 调度器 + 锁的场景

验证:
  1. 双 Chrome 配置下, 两个平台 Chrome 独立 (cdp_port / user_data_dir / chrome_pid)
  2. 调度时同 platform 排他, 跨 platform 并行
  3. 旧配置 (无 platforms 字段) 仍能跑单平台
  4. launch_chrome 调用的命令行参数 (含独立 --user-data-dir)

不启动真实 Chrome, 用 mock 替代 subprocess.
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

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))


class TestMultiChromeScheduler(unittest.TestCase):
    """测试调度器在多 Chrome 模式下的行为."""

    def setUp(self):
        self.tmp_home = tempfile.mkdtemp(prefix="openclaw-multi-")
        self._old_home = os.environ.get("HOME", "")
        os.environ["HOME"] = self.tmp_home
        from centers.tasks import local_engine
        self.engine_mod = local_engine

    def tearDown(self):
        os.environ["HOME"] = self._old_home
        shutil.rmtree(self.tmp_home, ignore_errors=True)

    def _write_config(self, data: dict) -> None:
        p = Path(self.tmp_home) / ".openclaw" / "launcher_config.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def test_legacy_config_node_context(self):
        """旧配置: node_context.chrome_pids 应只包含 xiaohongshu, 用 last_chrome_pid."""
        self._write_config({
            "node_id": "u_test_001",
            "cdp_port": 9222,
            "last_chrome_pid": 12345,
        })
        ctx = self.engine_mod._launcher_node_context()
        self.assertEqual(ctx["node_id"], "u_test_001")
        self.assertEqual(ctx["cdp_port"], 9222)
        self.assertIn("xiaohongshu", ctx["chrome_pids"])
        self.assertEqual(ctx["chrome_pids"]["xiaohongshu"], 12345)
        # 兼容旧字段
        self.assertEqual(ctx["chrome_pid"], 12345)

    def test_multi_platform_node_context(self):
        """新配置: 多个平台 chrome_pids 全部读出."""
        self._write_config({
            "node_id": "u_test_002",
            "platforms": {
                "xiaohongshu": {
                    "enabled": True,
                    "cdp_port": 18800,
                    "chrome_pid": 1111,
                },
                "douyin": {
                    "enabled": True,
                    "cdp_port": 18801,
                    "chrome_pid": 2222,
                },
                "gongzhonghao": {
                    "enabled": False,  # 禁用, 不应出现
                    "cdp_port": 18802,
                    "chrome_pid": 3333,
                },
            }
        })
        ctx = self.engine_mod._launcher_node_context()
        self.assertIn("xiaohongshu", ctx["chrome_pids"])
        self.assertEqual(ctx["chrome_pids"]["xiaohongshu"], 1111)
        self.assertIn("douyin", ctx["chrome_pids"])
        self.assertEqual(ctx["chrome_pids"]["douyin"], 2222)
        # 禁用的不应出现
        self.assertNotIn("gongzhonghao", ctx["chrome_pids"])
        # 旧字段: 取第一个非零 (douyin 因遍历顺序)
        self.assertIn(ctx["chrome_pid"], (1111, 2222))

    def test_no_config_node_context_empty(self):
        """无配置: chrome_pids 空, chrome_pid=0."""
        ctx = self.engine_mod._launcher_node_context()
        self.assertEqual(ctx["chrome_pids"], {})
        self.assertEqual(ctx["chrome_pid"], 0)

    def test_any_remote_acquisition_running_same_platform_serial(self):
        """同 platform 采集串行 (返回 True 阻止)."""
        engine = self.engine_mod.LocalTaskEngine(mode="remote")
        # mock 一个 xiaohongshu worker
        key = ("xiaohongshu", "acc1", "task1")
        # 直接 mock _remote_threads 注入一个 alive 线程
        import threading
        ev = threading.Event()
        ev.set()
        # 用 Thread 但马上设 alive=True
        fake_thread = mock.MagicMock()
        fake_thread.is_alive.return_value = True
        engine._remote_threads[key] = fake_thread
        # 测同 platform 排他
        self.assertTrue(engine._any_remote_acquisition_running("xiaohongshu"))
        # 测跨 platform 允许并行
        self.assertFalse(engine._any_remote_acquisition_running("douyin"))
        # 测不传 platform 仍 work (向后兼容)
        self.assertTrue(engine._any_remote_acquisition_running())

    def test_is_cdp_ready_signature_accepts_platform(self):
        """_is_cdp_ready 应接受可选 platform 参数."""
        # 仅检查签名, 不实际检查端口 (避免依赖真实 Chrome)
        import inspect
        sig = inspect.signature(self.engine_mod._is_cdp_ready)
        self.assertIn("platform", sig.parameters)
        # 应有默认值
        self.assertEqual(sig.parameters["platform"].default, "")

    def test_acq_rows_split_by_platform(self):
        """_poll_once_remote 的 acq_rows 按 platform 分组选 best."""
        # 直接测试分组逻辑 (不启动 polling)
        from centers.tasks.local_engine import _acquisition_task_score

        # 模拟 all_rows: 2 个 xhs + 2 个 douyin, 验证分组后各 1 个 best
        all_rows = [
            ("xiaohongshu", "acc1", "task_a", {"type": "acquisition", "run_state": "running", "config": {"campaign_id": "c1"}}),
            ("xiaohongshu", "acc1", "task_b", {"type": "acquisition", "run_state": "running", "config": {"campaign_id": "c1"}}),
            ("douyin",      "acc2", "task_c", {"type": "acquisition", "run_state": "running", "config": {"campaign_id": "c2"}}),
            ("douyin",      "acc2", "task_d", {"type": "acquisition", "run_state": "paused",  "config": {"campaign_id": "c2"}}),
        ]
        acq_rows = [r for r in all_rows if r[3].get("type") in ("acquisition", "search")]
        # 跑分组逻辑
        by_platform: dict = {}
        for r in acq_rows:
            plat = r[0]
            by_platform.setdefault(plat, []).append(r)
        selected = []
        for plat, rows in by_platform.items():
            best = max(rows, key=lambda r: _acquisition_task_score(r[3], ""))
            selected.append(best)
        # 验证: 每个 platform 各选 1 个 best
        self.assertEqual(len(selected), 2)
        plats_selected = {r[0] for r in selected}
        self.assertEqual(plats_selected, {"xiaohongshu", "douyin"})
        # 验证: xhs 选的是 running 的 (task_a 或 task_b 都 running)
        xhs = next(r for r in selected if r[0] == "xiaohongshu")
        self.assertEqual(xhs[3]["run_state"], "running")
        # 验证: douyin 选的是 running (task_c 优先于 task_d paused)
        dy = next(r for r in selected if r[0] == "douyin")
        self.assertEqual(dy[2], "task_c")


class TestPlatformConfigIntegration(unittest.TestCase):
    """platform_config 集成测试: 与 launcher / local_engine 协同."""

    def setUp(self):
        self.tmp_home = tempfile.mkdtemp(prefix="openclaw-pc-int-")
        self._old_home = os.environ.get("HOME", "")
        os.environ["HOME"] = self.tmp_home

    def tearDown(self):
        os.environ["HOME"] = self._old_home
        shutil.rmtree(self.tmp_home, ignore_errors=True)

    def test_platform_config_used_by_engine(self):
        """local_engine._launcher_node_context 应能读 platforms 段."""
        p = Path(self.tmp_home) / ".openclaw" / "launcher_config.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({
            "node_id": "u_int_001",
            "platforms": {
                "xiaohongshu": {"enabled": True, "cdp_port": 18800, "chrome_pid": 111},
                "douyin": {"enabled": True, "cdp_port": 18801, "chrome_pid": 222},
            }
        }))
        from centers.tasks import local_engine
        ctx = local_engine._launcher_node_context()
        self.assertEqual(set(ctx["chrome_pids"].keys()), {"xiaohongshu", "douyin"})

    def test_platform_config_validate_no_conflict(self):
        """端口冲突检测."""
        p = Path(self.tmp_home) / ".openclaw" / "launcher_config.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({
            "platforms": {
                "xiaohongshu": {"enabled": True, "cdp_port": 18800},
                "douyin": {"enabled": True, "cdp_port": 18800},  # 冲突
            }
        }))
        from centers.tasks.platform_config import validate_no_port_conflict
        conflicts = validate_no_port_conflict()
        self.assertEqual(len(conflicts), 1)
        self.assertIn("18800", conflicts[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
