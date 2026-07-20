"""
公众号平台配置
"""
import os, json

class PlatformConfig:
    """公众号配置"""
    def __init__(self):
        self._data = {
            "chrome": {
                "ports": [9222],
            },
            "paths": {
                "export_base": "~/Desktop/销售话术/",
                "data_files": "~/Desktop/销售话术/gongzhonghao/",
            },
            "content_gen": {
                "enabled": True,
                "max_words": 2000,
            },
        }

    def get(self, key_path, default=None):
        keys = key_path.split(".")
        val = self._data
        for k in keys:
            if isinstance(val, dict) and k in val:
                val = val[k]
            else:
                return default
        return val

    def data_file(self, name):
        return os.path.expanduser(f"~/Desktop/销售话术/gongzhonghao/")

CONFIG = PlatformConfig()
