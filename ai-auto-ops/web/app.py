"""
小墨 · Web 管理面板主入口
FastAPI application — dashboard, APIs, and status monitoring.
"""

import json
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from loguru import logger

from core.config import cfg
from core.database import db
from core.engine import engine, Task, TaskPriority
from core.ai_engine import ai

from modules.content_factory.generator import content_factory
from modules.interaction.interactor import interaction_engine
from modules.health.monitor import health_monitor
from modules.risk.detector import risk_detector
from modules.config_center import (
    profile_manager, module_config, account_manager, schedule_manager,
)


# ---------- FastAPI App ----------

app = FastAPI(
    title="小墨 · AI 全自动运营平台",
    description="AI Auto Operations Platform — Content Factory, Interaction, Health, Risk Control",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ========== Dashboard Routes ==========

@app.get("/", response_class=HTMLResponse)
async def dashboard():
    """Main dashboard HTML."""
    return HTMLResponse(
        content=_DASHBOARD_HTML,
        media_type="text/html; charset=utf-8",
    )


@app.get("/api/status")
async def api_status():
    """Platform status overview."""
    return {
        "platform": "小墨 · AI Auto Ops",
        "version": "1.0.0",
        "status": "running",
        "time": datetime.utcnow().isoformat(),
        "engine": engine.stats,
        "modules": {
            "content_factory": content_factory.get_stats(),
            "interaction": interaction_engine.get_stats(),
            "health": health_monitor.get_stats(),
            "risk": risk_detector.get_stats(),
        },
    }


# ========== Account APIs ==========

@app.get("/api/accounts")
async def list_accounts(
    platform: str = "",
    status: str = "",
):
    """List all accounts."""
    return {"accounts": account_manager.list_accounts(platform, status)}


@app.get("/api/accounts/{account_id}")
async def get_account(account_id: int):
    """Get account details."""
    acct = account_manager.get_account(account_id)
    if not acct:
        raise HTTPException(status_code=404, detail="Account not found")
    return acct


@app.post("/api/accounts")
async def add_account(
    platform: str,
    user_id: str,
    nickname: str = "",
    cookies: str = "",
):
    """Register a new account."""
    acct_id = account_manager.add_account(platform, user_id, nickname, cookies)
    if not acct_id:
        raise HTTPException(status_code=400, detail="Failed to add account")
    return {"id": acct_id, "message": "Account added"}


@app.delete("/api/accounts/{account_id}")
async def remove_account(account_id: int):
    """Remove an account."""
    if account_manager.remove_account(account_id):
        return {"message": "Account removed"}
    raise HTTPException(status_code=404, detail="Account not found")


# ========== Content Factory APIs ==========

@app.get("/api/content/types")
async def content_types():
    """List available content types and templates."""
    from modules.content_factory.generator import CONTENT_TYPES
    return {
        "types": list(CONTENT_TYPES.keys()),
        "templates": content_factory.templates.list_templates(),
    }


@app.post("/api/content/generate")
async def generate_content(
    topic: str = Query(..., description="Content topic"),
    content_type: str = Query("种草推荐"),
    count: int = Query(1, ge=1, le=10),
):
    """Generate content using AI."""
    if count == 1:
        result = content_factory.generate_note(topic, content_type)
        return {"notes": [result]}
    else:
        results = content_factory.generate_batch([topic], content_type, count)
        return {"notes": results}


# ========== Interaction APIs ==========

@app.get("/api/interaction/strategies")
async def interaction_strategies():
    """List available interaction strategies."""
    return interaction_engine.get_stats()


@app.post("/api/interaction/session")
async def run_interaction_session(
    account_id: int = Query(...),
    strategy: str = Query("balanced"),
    duration: int = Query(30),
):
    """Run an interaction session."""
    # Get account
    acct = account_manager.get_account(account_id)
    if not acct:
        raise HTTPException(status_code=404, detail="Account not found")

    # Create client
    from platforms.xiaohongshu.client import XHSClient
    client = XHSClient(
        cookies="",  # Would load from account
        account_id=account_id,
    )

    interaction_engine.set_strategy(strategy)
    result = interaction_engine.run_session(
        client=client,
        account_id=account_id,
        strategy_name=strategy,
        max_duration_minutes=duration,
    )
    return result


# ========== Health APIs ==========

@app.get("/api/health/check/{account_id}")
async def health_check(account_id: int):
    """Run health check for an account."""
    result = health_monitor.check_account(account_id)
    return result


@app.get("/api/health/report/{account_id}")
async def health_report(account_id: int):
    """Generate health report for an account."""
    report = health_monitor.generate_report(account_id)
    return {"account_id": account_id, "report": report}


@app.get("/api/health/check-all")
async def health_check_all():
    """Check all active accounts."""
    results = health_monitor.check_all_active()
    return {"results": results}


# ========== Risk APIs ==========

@app.get("/api/risk/assessment/{account_id}")
async def risk_assessment(account_id: int):
    """Get risk assessment for an account."""
    return risk_detector.daily_risk_assessment(account_id)


@app.post("/api/risk/cooldown/{account_id}")
async def apply_cooldown(account_id: int, duration: int = 60):
    """Apply cooldown to an account."""
    risk_detector.apply_cooldown(account_id, duration)
    return {"message": f"Cooldown applied for {duration} minutes"}


@app.get("/api/risk/safe-budget/{account_id}")
async def safe_action_budget(account_id: int):
    """Get safe action budget for an account."""
    return risk_detector.get_safe_action_budget(account_id)


# ========== Config APIs ==========

@app.get("/api/config")
async def get_config():
    """Get all module configurations."""
    return {
        "modules": module_config.export(),
        "profile": profile_manager.current,
        "profiles": profile_manager.list(),
    }


@app.post("/api/config/{module}")
async def update_config(module: str, config: dict):
    """Update a module's configuration."""
    if module_config.update_module(module, config):
        return {"message": f"Config updated for {module}"}
    raise HTTPException(status_code=400, detail=f"Unknown module: {module}")


@app.post("/api/config/profile/load")
async def load_profile(name: str):
    """Load a configuration profile."""
    if profile_manager.load(name):
        return {"message": f"Profile '{name}' loaded"}
    raise HTTPException(status_code=404, detail=f"Profile '{name}' not found")


@app.post("/api/config/profile/save")
async def save_profile(name: str, config: dict):
    """Save current config as a profile."""
    if profile_manager.save(name, config):
        return {"message": f"Profile '{name}' saved"}
    raise HTTPException(status_code=400, detail="Failed to save profile")


# ========== Schedule APIs ==========

@app.get("/api/schedules")
async def list_schedules():
    """List all schedules."""
    return {"schedules": schedule_manager.list_rules()}


@app.post("/api/schedules")
async def add_schedule(
    name: str,
    module: str,
    cron_expr: str = "",
    interval_minutes: int = 0,
    config: str = "{}",
):
    """Add a schedule rule."""
    rule_id = schedule_manager.add_rule(
        name, module, cron_expr, interval_minutes,
        json.loads(config),
    )
    if rule_id:
        return {"id": rule_id, "message": "Schedule added"}
    raise HTTPException(status_code=400, detail="Failed to add schedule")


@app.post("/api/schedules/{rule_id}/toggle")
async def toggle_schedule(rule_id: int):
    """Toggle schedule on/off."""
    state = schedule_manager.toggle(rule_id)
    if state is not None:
        return {"enabled": state}
    raise HTTPException(status_code=404, detail="Schedule not found")


@app.delete("/api/schedules/{rule_id}")
async def remove_schedule(rule_id: int):
    """Remove a schedule."""
    if schedule_manager.remove_rule(rule_id):
        return {"message": "Schedule removed"}
    raise HTTPException(status_code=404, detail="Schedule not found")


# ========== Task APIs ==========

@app.post("/api/tasks")
async def submit_task(
    module: str,
    action: str,
    params: str = "{}",
    account_id: int = 0,
    priority: str = "NORMAL",
):
    """Submit a task to the engine."""
    task = Task(
        name=f"{module}.{action}",
        module=module,
        action=action,
        params=json.loads(params),
        account_id=account_id if account_id else None,
        priority=TaskPriority[priority.upper()],
    )
    task_id = engine.submit(task)
    return {"task_id": task_id, "message": "Task submitted"}


@app.get("/api/tasks/stats")
async def task_stats():
    """Get task engine statistics."""
    return engine.stats


# ========== Start/Stop ==========

@app.on_event("startup")
async def startup():
    """Initialize on app start."""
    logger.info("🖋️ 小墨 AI Auto Ops Platform starting...")
    db.init()
    engine.start()

    # Register modules with engine
    engine.registry.register("content_factory", content_factory)
    engine.registry.register("interaction", interaction_engine)
    engine.registry.register("health", health_monitor)
    engine.registry.register("risk", risk_detector)

    logger.info("✅ 小墨平台已启动")


@app.on_event("shutdown")
async def shutdown():
    """Clean shutdown."""
    engine.stop()
    db.close()
    logger.info("👋 小墨平台已关闭")


# ========== Dashboard HTML ==========

_DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>小墨 · AI 全自动运营平台</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #f0f2f5;
            color: #1a1a2e;
            padding: 20px;
        }
        .header {
            display: flex; align-items: center; gap: 12px;
            margin-bottom: 24px; padding-bottom: 16px;
            border-bottom: 2px solid #e0e0e0;
        }
        .header h1 { font-size: 24px; }
        .header .badge {
            background: #10b981; color: white;
            padding: 4px 12px; border-radius: 12px;
            font-size: 12px; font-weight: 600;
        }
        .grid {
            display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
            gap: 16px; margin-bottom: 24px;
        }
        .card {
            background: white; border-radius: 12px;
            padding: 20px; box-shadow: 0 1px 3px rgba(0,0,0,0.08);
        }
        .card h3 { font-size: 14px; color: #6b7280; margin-bottom: 12px;
                   text-transform: uppercase; letter-spacing: 0.5px; }
        .card .value { font-size: 28px; font-weight: 700; margin-bottom: 4px; }
        .card .sub { font-size: 12px; color: #9ca3af; }
        .module-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 16px; }
        .module-card {
            background: white; border-radius: 12px; padding: 20px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.08);
            border-left: 4px solid #6366f1;
        }
        .module-card h4 { font-size: 16px; margin-bottom: 8px; }
        .module-card p { font-size: 13px; color: #6b7280; line-height: 1.5; }
        .module-card .actions { margin-top: 12px; display: flex; gap: 8px; }
        .btn {
            padding: 6px 14px; border-radius: 6px; border: none;
            font-size: 12px; font-weight: 500; cursor: pointer;
            background: #6366f1; color: white; text-decoration: none;
        }
        .btn:hover { opacity: 0.9; }
        .btn-outline {
            background: transparent; border: 1px solid #d1d5db; color: #374151;
        }
        .layout { display: flex; gap: 24px; }
        .sidebar { width: 240px; flex-shrink: 0; }
        .sidebar nav { background: white; border-radius: 12px; padding: 16px;
                       box-shadow: 0 1px 3px rgba(0,0,0,0.08); }
        .sidebar nav a {
            display: block; padding: 10px 12px; border-radius: 8px;
            color: #374151; text-decoration: none; font-size: 14px;
            margin-bottom: 4px; transition: background 0.2s;
        }
        .sidebar nav a:hover { background: #f3f4f6; }
        .sidebar nav a.active { background: #eef2ff; color: #6366f1; font-weight: 600; }
        .main { flex: 1; min-width: 0; }
        .status-dot {
            display: inline-block; width: 8px; height: 8px;
            border-radius: 50%; margin-right: 6px;
        }
        .status-dot.green { background: #10b981; }
        .status-dot.yellow { background: #f59e0b; }
        .status-dot.red { background: #ef4444; }
        .api-section { margin-top: 24px; }
        .api-section h3 { margin-bottom: 12px; }
        .api-endpoint {
            background: white; border-radius: 8px; padding: 12px 16px;
            margin-bottom: 8px; font-family: 'SF Mono', monospace; font-size: 13px;
            box-shadow: 0 1px 2px rgba(0,0,0,0.05);
        }
        .api-endpoint .method {
            display: inline-block; padding: 2px 8px; border-radius: 4px;
            font-weight: 600; font-size: 11px; margin-right: 8px;
        }
        .method.get { background: #dbeafe; color: #2563eb; }
        .method.post { background: #dcfce7; color: #16a34a; }
        .method.delete { background: #fee2e2; color: #dc2626; }
    </style>
</head>
<body>
    <div class="header">
        <h1>🖋️ 小墨 · AI 全自动运营平台</h1>
        <span class="badge">● Running</span>
    </div>

    <div class="layout">
        <div class="sidebar">
            <nav>
                <a href="#" class="active" onclick="loadDashboard()">📊 总览</a>
                <a href="#" onclick="loadAccounts()">👤 账号管理</a>
                <a href="#" onclick="loadContent()">🎨 内容工厂</a>
                <a href="#" onclick="loadInteraction()">🤝 互动引擎</a>
                <a href="#" onclick="loadHealth()">💚 健康监控</a>
                <a href="#" onclick="loadRisk()">🛡️ 风控检测</a>
                <a href="#" onclick="loadConfig()">⚙️ 配置中心</a>
                <a href="#" onclick="loadSchedules()">⏰ 定时任务</a>
            </nav>
        </div>

        <div class="main" id="main-content">
            <div class="grid" id="status-cards">
                <div class="card"><h3>系统状态</h3><div class="value">加载中...</div></div>
                <div class="card"><h3>任务队列</h3><div class="value">-</div></div>
                <div class="card"><h3>账号总数</h3><div class="value">-</div></div>
                <div class="card"><h3>今日操作</h3><div class="value">-</div></div>
            </div>

            <div class="module-grid" id="module-cards">
                <div class="module-card">
                    <h4>🎨 内容生成工厂</h4>
                    <p>AI驱动的内容创作、模板管理、批量生成、定时发布</p>
                    <div class="actions">
                        <a class="btn" href="#" onclick="loadContent()">进入</a>
                    </div>
                </div>
                <div class="module-card" style="border-left-color: #10b981;">
                    <h4>🤝 主动互动引擎</h4>
                    <p>自动点赞、评论、关注、收藏，真人行为模拟</p>
                    <div class="actions">
                        <a class="btn" href="#" onclick="loadInteraction()">进入</a>
                    </div>
                </div>
                <div class="module-card" style="border-left-color: #f59e0b;">
                    <h4>💚 账号健康度监控</h4>
                    <p>多维度健康评分、异常检测、自动暂停、AI报告</p>
                    <div class="actions">
                        <a class="btn" href="#" onclick="loadHealth()">进入</a>
                    </div>
                </div>
                <div class="module-card" style="border-left-color: #ef4444;">
                    <h4>🛡️ 风控检测引擎</h4>
                    <p>代理管理、行为模拟、限流检测、自动冷却</p>
                    <div class="actions">
                        <a class="btn" href="#" onclick="loadRisk()">进入</a>
                    </div>
                </div>
                <div class="module-card" style="border-left-color: #8b5cf6;">
                    <h4>⚙️ 配置中心</h4>
                    <p>多账号管理、配置文件、定时任务、策略切换</p>
                    <div class="actions">
                        <a class="btn" href="#" onclick="loadConfig()">进入</a>
                    </div>
                </div>
            </div>

            <div class="api-section">
                <h3>📡 API 接口</h3>
                <div class="api-endpoint"><span class="method get">GET</span> /api/status — 系统状态</div>
                <div class="api-endpoint"><span class="method get">GET</span> /api/accounts — 账号列表</div>
                <div class="api-endpoint"><span class="method post">POST</span> /api/content/generate — 生成内容</div>
                <div class="api-endpoint"><span class="method post">POST</span> /api/interaction/session — 运行互动</div>
                <div class="api-endpoint"><span class="method get">GET</span> /api/health/check/{id} — 健康检查</div>
                <div class="api-endpoint"><span class="method get">GET</span> /api/risk/assessment/{id} — 风险评估</div>
                <div class="api-endpoint"><span class="method get">GET</span> /api/config — 配置查看</div>
            </div>
        </div>
    </div>

    <script>
        async function loadDashboard() {
            const main = document.getElementById('main-content');
            main.innerHTML = '<p>加载中...</p>';
            const resp = await fetch('/api/status');
            const data = await resp.json();

            // Try to get accounts too
            let accountCount = '-';
            try {
                const aResp = await fetch('/api/accounts');
                const aData = await aResp.json();
                accountCount = aData.accounts?.length || 0;
            } catch(e) {}

            main.innerHTML = `
                <div class="grid">
                    <div class="card"><h3>系统状态</h3><div class="value"><span class="status-dot green"></span>Running</div><div class="sub">${data.time}</div></div>
                    <div class="card"><h3>任务队列</h3><div class="value">${data.engine?.queue_size || 0}</div><div class="sub">workers: ${data.engine?.workers || 0}</div></div>
                    <div class="card"><h3>账号总数</h3><div class="value">${accountCount}</div><div class="sub">已注册账号</div></div>
                    <div class="card"><h3>总任务量</h3><div class="value">${data.engine?.total_tasks || 0}</div><div class="sub">成功: ${data.engine?.success || 0} | 失败: ${data.engine?.failed || 0}</div></div>
                </div>
                <div style="margin-top:16px">
                    <a class="btn" href="#" onclick="loadAccounts()">👤 管理账号</a>
                    <a class="btn" href="#" onclick="loadContent()" style="margin-left:8px">🎨 生成内容</a>
                </div>
            `;
        }

        async function loadAccounts() {
            document.getElementById('main-content').innerHTML = '<p>加载账号中...</p>';
            const resp = await fetch('/api/accounts');
            const data = await resp.json();
            const accounts = data.accounts || [];
            let html = '<h2>👤 账号管理</h2><div style="margin:12px 0">';
            if (accounts.length === 0) {
                html += '<p style="color:#6b7280">暂无账号，请添加。</p>';
            } else {
                html += '<table style="width:100%;border-collapse:collapse;background:white;border-radius:8px;overflow:hidden;box-shadow:0 1px 3px rgba(0,0,0,0.08)">';
                html += '<tr style="background:#f9fafb"><th style="padding:12px;text-align:left">ID</th><th>平台</th><th>昵称</th><th>状态</th><th>健康度</th><th>最后活跃</th></tr>';
                for (const a of accounts) {
                    const healthColor = a.health_score >= 80 ? '#10b981' : a.health_score >= 60 ? '#f59e0b' : '#ef4444';
                    html += `<tr style="border-top:1px solid #e5e7eb">
                        <td style="padding:12px">#${a.id}</td>
                        <td>${a.platform}</td>
                        <td>${a.nickname || '-'}</td>
                        <td><span class="status-dot ${a.status === 'active' ? 'green' : 'red'}"></span>${a.status}</td>
                        <td style="color:${healthColor};font-weight:600">${a.health_score}</td>
                        <td style="font-size:12px;color:#6b7280">${a.last_active_at ? new Date(a.last_active_at).toLocaleString() : '-'}</td>
                    </tr>`;
                }
                html += '</table>';
            }
            html += '</div><a class="btn" href="#" onclick="loadDashboard()">← 返回</a>';
            document.getElementById('main-content').innerHTML = html;
        }

        async function loadContent() {
            const resp = await fetch('/api/content/types');
            const data = await resp.json();
            document.getElementById('main-content').innerHTML = `
                <h2>🎨 内容生成工厂</h2>
                <div class="grid" style="margin-top:16px">
                    <div class="card">
                        <h3>内容类型</h3>
                        <div class="value" style="font-size:16px">${(data.types || []).join('、')}</div>
                    </div>
                    <div class="card">
                        <h3>模板数量</h3>
                        <div class="value">${(data.templates || []).length}</div>
                    </div>
                </div>
                <div style="margin-top:16px;background:white;border-radius:12px;padding:20px;box-shadow:0 1px 3px rgba(0,0,0,0.08)">
                    <h4>快速生成内容</h4>
                    <div style="margin-top:12px">
                        <input id="gen-topic" placeholder="输入主题..." style="padding:8px 12px;border:1px solid #d1d5db;border-radius:6px;width:300px;font-size:14px">
                        <select id="gen-type" style="padding:8px 12px;border:1px solid #d1d5db;border-radius:6px;margin-left:8px;font-size:14px">
                            ${(data.types || []).map(t => '<option>' + t + '</option>').join('')}
                        </select>
                        <button class="btn" onclick="generateContent()" style="margin-left:8px">生成</button>
                    </div>
                    <div id="gen-output" style="margin-top:16px;white-space:pre-wrap;font-size:13px;color:#374151;line-height:1.6"></div>
                </div>
                <a class="btn" href="#" onclick="loadDashboard()" style="margin-top:16px;display:inline-block">← 返回</a>
            `;
        }

        async function generateContent() {
            const topic = document.getElementById('gen-topic').value;
            const type = document.getElementById('gen-type').value;
            if (!topic) { alert('请输入主题'); return; }
            document.getElementById('gen-output').textContent = '生成中...';
            const resp = await fetch('/api/content/generate?topic=' + encodeURIComponent(topic) + '&content_type=' + encodeURIComponent(type));
            const data = await resp.json();
            const note = data.notes?.[0];
            if (note?.title) {
                document.getElementById('gen-output').innerHTML = 
                    '<b>标题：</b>' + note.title + '<br><br>' +
                    '<b>正文：</b><br>' + note.body.replace(/\\n/g, '<br>') + '<br><br>' +
                    '<b>标签：</b>' + (note.tags || []).join('  ');
            } else {
                document.getElementById('gen-output').textContent = '生成失败: ' + JSON.stringify(note);
            }
        }

        async function loadInteraction() {
            document.getElementById('main-content').innerHTML = `
                <h2>🤝 主动互动引擎</h2>
                <p style="color:#6b7280;margin:8px 0">自动点赞、评论、关注、收藏，真人行为模拟</p>
                <div style="margin-top:16px;background:white;border-radius:12px;padding:20px;box-shadow:0 1px 3px rgba(0,0,0,0.08)">
                    <p>当前状态：就绪</p>
                    <p style="margin-top:8px">策略：balanced · 活跃时段：8:00-23:00</p>
                    <p style="margin-top:8px">运行互动会话需要先添加账号并配置 cookies。</p>
                </div>
                <a class="btn" href="#" onclick="loadDashboard()" style="margin-top:16px;display:inline-block">← 返回</a>
            `;
        }

        async function loadHealth() {
            document.getElementById('main-content').innerHTML = `
                <h2>💚 账号健康度监控</h2>
                <p style="color:#6b7280;margin:8px 0">多维度健康评分、异常检测、自动暂停</p>
                <div style="margin-top:16px;background:white;border-radius:12px;padding:20px;box-shadow:0 1px 3px rgba(0,0,0,0.08)">
                    <p>评分维度：内容质量(10%) · 互动健康(25%) · 账号稳定(25%) · 风险历史(25%) · 活动一致性(15%)</p>
                    <p style="margin-top:8px">异常阈值：60分 · 自动检查间隔：6小时</p>
                </div>
                <button class="btn" onclick="runHealthCheck()" style="margin-top:12px">运行全部健康检查</button>
                <div id="health-output" style="margin-top:12px"></div>
                <a class="btn" href="#" onclick="loadDashboard()" style="margin-top:16px;display:inline-block">← 返回</a>
            `;
        }

        async function runHealthCheck() {
            document.getElementById('health-output').textContent = '检查中...';
            const resp = await fetch('/api/health/check-all');
            const data = await resp.json();
            document.getElementById('health-output').textContent = JSON.stringify(data, null, 2);
        }

        async function loadRisk() {
            document.getElementById('main-content').innerHTML = `
                <h2>🛡️ 风控检测引擎</h2>
                <p style="color:#6b7280;margin:8px 0">代理管理、行为模拟、限流检测、自动冷却</p>
                <div style="margin-top:16px;background:white;border-radius:12px;padding:20px;box-shadow:0 1px 3px rgba(0,0,0,0.08)">
                    <p>代理状态：待配置 · 行为级别：low</p>
                    <p style="margin-top:8px">支持信号类型：登录失败、验证码触发、操作限制、封禁检测</p>
                </div>
                <a class="btn" href="#" onclick="loadDashboard()" style="margin-top:16px;display:inline-block">← 返回</a>
            `;
        }

        async function loadConfig() {
            document.getElementById('main-content').innerHTML = `
                <h2>⚙️ 配置中心</h2>
                <p style="color:#6b7280;margin:8px 0">多账号管理、配置文件、策略切换</p>
                <div style="margin-top:16px;background:white;border-radius:12px;padding:20px;box-shadow:0 1px 3px rgba(0,0,0,0.08)">
                    <p>配置文件管理、环境变量覆盖、热重载支持</p>
                </div>
                <a class="btn" href="#" onclick="loadDashboard()" style="margin-top:16px;display:inline-block">← 返回</a>
            `;
        }

        async function loadSchedules() {
            document.getElementById('main-content').innerHTML = '<p>加载定时任务...</p>';
            const resp = await fetch('/api/schedules');
            const data = await resp.json();
            const schedules = data.schedules || [];
            let html = '<h2>⏰ 定时任务</h2>';
            if (schedules.length === 0) {
                html += '<p style="color:#6b7280;margin:12px 0">暂无定时任务，请在配置中心添加。</p>';
            } else {
                html += '<table style="width:100%;border-collapse:collapse;background:white;border-radius:8px;overflow:hidden;box-shadow:0 1px 3px rgba(0,0,0,0.08)">';
                html += '<tr style="background:#f9fafb"><th style="padding:12px;text-align:left">ID</th><th>名称</th><th>模块</th><th>启用</th><th>Cron</th></tr>';
                for (const s of schedules) {
                    html += '<tr style="border-top:1px solid #e5e7eb">';
                    html += '<td style="padding:12px">#' + s.id + '</td>';
                    html += '<td>' + s.name + '</td>';
                    html += '<td>' + s.module + '</td>';
                    html += '<td>' + (s.enabled ? '✅' : '❌') + '</td>';
                    html += '<td style="font-family:monospace">' + (s.cron_expr || '-' + '(' + s.interval_minutes + 'min)') + '</td>';
                    html += '</tr>';
                }
                html += '</table>';
            }
            html += '<div style="margin-top:16px"><a class="btn" href="#" onclick="loadDashboard()">← 返回</a></div>';
            document.getElementById('main-content').innerHTML = html;
        }

        // Load dashboard on startup
        loadDashboard();
    </script>
</body>
</html>
"""
