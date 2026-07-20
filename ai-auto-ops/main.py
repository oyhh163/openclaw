"""
🖋️ 小墨 · AI 全自动运营平台
AI Auto Operations Platform — Entry Point

Usage:
    python main.py                  # Start web dashboard (default)
    python main.py --cli            # CLI mode (interactive)
    python main.py --help           # Show options
"""

import os
import sys
import argparse
import threading
import time
from pathlib import Path

from loguru import logger


def setup_environment():
    """Load .env file and configure logging."""
    # Load .env if exists
    env_path = Path(".env")
    if env_path.exists():
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key.strip(), value.strip())

    # Configure loguru
    log_level = os.getenv("LOG_LEVEL", "INFO")
    log_file = os.getenv("LOG_FILE", "logs/auto_ops.log")
    
    Path("logs").mkdir(exist_ok=True)
    
    logger.remove()  # Remove default handler
    logger.add(sys.stderr, level=log_level, format="<green>{time:HH:mm:ss}</green> | <level>{level:7}</level> | {message}")
    logger.add(log_file, level="DEBUG", rotation="10 MB", retention="30 days",
               format="{time:YYYY-MM-DD HH:mm:ss} | {level:7} | {name}:{function}:{line} | {message}")

    return log_level


def cli_mode():
    """Interactive CLI mode."""
    from core.config import cfg
    from core.database import db
    from core.engine import engine
    from modules.content_factory.generator import content_factory
    from modules.interaction.interactor import interaction_engine
    from modules.health.monitor import health_monitor
    from modules.risk.detector import risk_detector

    db.init()
    engine.start()
    engine.registry.register("content_factory", content_factory)
    engine.registry.register("interaction", interaction_engine)
    engine.registry.register("health", health_monitor)
    engine.registry.register("risk", risk_detector)

    print("\n" + "=" * 50)
    print("  🖋️ 小墨 · AI 全自动运营平台 (CLI)")
    print("=" * 50)
    print()
    print("  可用命令:")
    print("    gen <主题>          — 生成一篇笔记")
    print("    batch <主题> <数量> — 批量生成")
    print("    check <账号ID>      — 健康检查")
    print("    status              — 系统状态")
    print("    accounts            — 账号列表")
    print("    help                — 帮助")
    print("    exit                — 退出")
    print()

    while True:
        try:
            cmd = input("小墨 > ").strip()
            if not cmd:
                continue
            if cmd == "exit":
                break
            elif cmd == "status":
                print(engine.stats)
            elif cmd == "accounts":
                from modules.config_center import account_manager
                accts = account_manager.list_accounts()
                for a in accts:
                    print(f"  #{a['id']} {a['platform']}/{a['nickname']} [{a['status']}] score={a['health_score']}")
            elif cmd.startswith("gen "):
                topic = cmd[4:]
                note = content_factory.generate_note(topic)
                if note.get("title"):
                    print(f"\n📝 {note['title']}\n")
                    print(note['body'][:500] + "...\n")
                    print(f"🏷️  {' '.join(f'#{t}' for t in note.get('tags', []))}")
                else:
                    print(f"❌ 生成失败: {note.get('error')}")
            elif cmd.startswith("batch "):
                parts = cmd.split(maxsplit=2)
                topic = parts[1] if len(parts) > 1 else ""
                count = int(parts[2]) if len(parts) > 2 else 3
                results = content_factory.generate_batch([topic], count=count)
                print(f"✅ 生成了 {len(results)} 篇笔记")
            elif cmd.startswith("check "):
                aid = int(cmd.split()[1])
                result = health_monitor.check_account(aid)
                print(f"📊 健康度: {result['total_score']}/100 [{result['severity']}]")
                for r in result.get("reasons", []):
                    print(f"  {r}")
            elif cmd == "help":
                print("gen <主题> | batch <主题> <数量> | check <账号ID> | status | accounts | exit")
            else:
                print("未知命令，输入 help 查看")
        except KeyboardInterrupt:
            print()
            break
        except Exception as e:
            logger.error(f"Command error: {e}")

    engine.stop()
    db.close()


def web_mode():
    """Start the web dashboard."""
    from web.app import app
    import uvicorn

    host = os.getenv("WEB_HOST", "0.0.0.0")
    port = int(os.getenv("WEB_PORT", "8080"))
    
    print(f"\n  🖋️ 小墨 · AI 全自动运营平台")
    print(f"  ════════════════════════════════")
    print(f"  🌐 管理面板: http://localhost:{port}")
    print(f"  📡 API:      http://localhost:{port}/api/status")
    print(f"  ════════════════════════════════\n")
    
    uvicorn.run(app, host=host, port=port, log_level="info")


def main():
    parser = argparse.ArgumentParser(description="小墨 · AI 全自动运营平台")
    parser.add_argument("--cli", action="store_true", help="CLI 交互模式")
    parser.add_argument("--host", type=str, default=os.getenv("WEB_HOST", "0.0.0.0"), help="Web 服务监听地址")
    parser.add_argument("--port", type=int, default=int(os.getenv("WEB_PORT", "8080")), help="Web 服务端口")
    parser.add_argument("--profile", type=str, default="default", help="配置文件名")
    
    args = parser.parse_args()
    
    # Setup
    log_level = setup_environment()
    
    from core.config import cfg
    cfg.load_env()
    if args.profile:
        cfg.load_profile(args.profile)
    
    # Start
    if args.cli:
        cli_mode()
    else:
        web_mode()


if __name__ == "__main__":
    main()
