"""
配置中心
=========
集中管理所有平台的配置。可导出、可移植。

已有具体实现：platforms/xiaohongshu/config.py
此文件是配置中心的上层入口，将各个平台配置中心统一调度。

使用：
    from centers.config import ConfigHub
    ch = ConfigHub()
    
    # 获取某平台配置
    ch.get("xiaohongshu", "chrome.ports")
    
    # 列出所有已注册平台
    ch.platforms()
    
    # 导出全部配置
    ch.export_all("~/Desktop/全平台配置_导出.json")
"""

import os, json, sys, importlib, copy
from datetime import datetime


class ConfigHub:
    """
    配置中心 — 统一管理所有平台配置
    
    每个平台独立维护自己的 config.py，ConfigHub 负责汇总。
    """

    def __init__(self):
        self._platforms = {}    # name → config_module

    def register(self, platform_name):
        """
        注册/加载一个平台的配置模块
        
        应满足: platforms/{platform}/config.py 中存在 CONFIG 实例
        """
        if platform_name in self._platforms:
            return self._platforms[platform_name]

        try:
            mod = importlib.import_module(
                f"platforms.{platform_name}.config"
            )
            cfg = getattr(mod, "CONFIG", None)
            if cfg is None:
                raise ValueError(f"平台 {platform_name} config.py 中缺少 CONFIG 实例")
            self._platforms[platform_name] = cfg
            return cfg
        except ModuleNotFoundError:
            raise ValueError(
                f"平台 {platform_name} 未找到，请确认 platforms/{platform_name}/config.py 存在"
            )

    def get(self, platform, key_path, default=None):
        """获取配置"""
        cfg = self.register(platform)
        return cfg.get(key_path, default)

    def set(self, platform, key_path, value):
        """设置配置"""
        cfg = self.register(platform)
        cfg.set(key_path, value)

    def platforms(self):
        """列出已注册和可发现的平台"""
        # 已注册的
        names = set(self._platforms.keys())
        # 扫描 platforms/ 目录
        pdir = os.path.join(os.path.dirname(__file__), "..", "platforms")
        if os.path.isdir(pdir):
            for d in os.listdir(pdir):
                if d.startswith("_"):
                    continue
                cfg_py = os.path.join(pdir, d, "config.py")
                if os.path.isfile(cfg_py):
                    names.add(d)
        return sorted(names)

    def summary(self):
        """打印所有平台配置概览"""
        lines = ["===== 配置中心 · 总览 ====="]
        for p in self.platforms():
            try:
                cfg = self.register(p)
                lines.append(f"\n📱 {p}:")
                lines.append(f"  {cfg.summary().replace(chr(10), chr(10)+'  ')}")
            except Exception as e:
                lines.append(f"\n❌ {p}: 加载失败 — {e}")
        return "\n".join(lines)

    def export_all(self, export_path=None):
        """
        导出所有平台配置到单一 JSON 文件
        
        新机器只需改 paths.export_base 和 chrome.ports 即可迁移
        """
        all_configs = {}
        for p in self.platforms():
            try:
                cfg = self.register(p)
                # 通过实例的 _data 获取原始字典
                data = getattr(cfg, "_data", {})
                all_configs[p] = data
            except Exception as e:
                all_configs[p] = {"error": str(e)}

        export = {
            "export_time": datetime.now().isoformat(),
            "platforms": all_configs,
        }

        if export_path is None:
            export_path = os.path.expanduser(
                "~/Desktop/全平台配置_导出.json"
            )

        os.makedirs(os.path.dirname(export_path), exist_ok=True)
        with open(export_path, "w", encoding="utf-8") as f:
            json.dump(export, f, ensure_ascii=False, indent=2)

        print(f"[配置中心] 📤 全平台配置已导出: {export_path}")
        print(f"       迁移到新机器后修改：")
        print(f"         1. 各平台下的 paths.export_base → 新机器桌面路径")
        print(f"         2. 各平台下的 chrome.ports → 新机器的 Chrome 调试端口")
        return export_path

    def import_platform(self, platform, json_path):
        """从导出的 JSON 中导入一个平台的配置覆盖"""
        if not os.path.exists(json_path):
            raise FileNotFoundError(f"配置文件不存在: {json_path}")

        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        # 兼容两种格式
        if "platforms" in data:
            platform_data = data["platforms"].get(platform)
        else:
            platform_data = data

        if not platform_data:
            raise ValueError(f"文件中未找到平台 {platform} 的配置")

        cfg = self.register(platform)
        # 递归合并到现有配置
        self._deep_merge(getattr(cfg, "_data", {}), platform_data)
        cfg.save()

        print(f"[配置中心] ✅ 已导入 {platform} 配置")
        return True

    @staticmethod
    def _deep_merge(base, overrides):
        for key, val in overrides.items():
            if key in base and isinstance(base[key], dict) and isinstance(val, dict):
                ConfigHub._deep_merge(base[key], val)
            else:
                base[key] = copy.deepcopy(val)


# 全局单例
CONFIG_HUB = ConfigHub()
