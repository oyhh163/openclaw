"""
gongzhonghao 内容生产 —— 委托统一生成脚本
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from content_gen_unified import main
sys.argv = ["content_gen_unified.py", "--platform", "gongzhonghao"]
main()
