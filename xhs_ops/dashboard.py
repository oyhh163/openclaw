"""
小红书运营看板 - Flask Web 服务
查看运行日志、评论记录、数据统计
"""
import json, os, sys
from datetime import datetime
from flask import Flask, jsonify, render_template_string

app = Flask(__name__)

OPS_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(OPS_DIR, "ops_state.json")
LOG_DIR = os.path.expanduser("~/Desktop/销售话术")

INDEX_HTML = r"""
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>小红书运营看板 · 西安观徼科技</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; background: #f5f5f7; color: #1d1d1f; padding: 20px; }
        .container { max-width: 1200px; margin: 0 auto; }
        header { margin-bottom: 24px; }
        h1 { font-size: 24px; font-weight: 600; }
        h1 small { font-size: 14px; color: #86868b; font-weight: 400; margin-left: 12px; }
        .subtitle { color: #86868b; font-size: 14px; margin-top: 4px; }
        
        .stats-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin-bottom: 24px; }
        .stat-card { background: white; border-radius: 12px; padding: 16px; box-shadow: 0 1px 3px rgba(0,0,0,0.08); }
        .stat-card .num { font-size: 28px; font-weight: 700; }
        .stat-card .label { font-size: 12px; color: #86868b; margin-top: 4px; }
        .stat-card .num.green { color: #34c759; }
        .stat-card .num.blue { color: #007aff; }
        .stat-card .num.orange { color: #ff9500; }
        .stat-card .num.purple { color: #af52de; }

        .card { background: white; border-radius: 12px; padding: 20px; box-shadow: 0 1px 3px rgba(0,0,0,0.08); margin-bottom: 16px; }
        .card h2 { font-size: 16px; font-weight: 600; margin-bottom: 12px; padding-bottom: 8px; border-bottom: 1px solid #f0f0f0; }

        .run-item { padding: 12px; border-bottom: 1px solid #f0f0f0; }
        .run-item:last-child { border-bottom: none; }
        .run-item .date { font-weight: 600; font-size: 14px; }
        .run-item .meta { font-size: 12px; color: #86868b; margin-top: 4px; }
        .run-item .status-badge { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 11px; margin-left: 8px; }
        .badge-success { background: #e8f8e8; color: #1a7d1a; }
        .badge-fail { background: #fde8e8; color: #c41e1e; }

        .comment-row { padding: 10px; margin: 6px 0; background: #fafafa; border-radius: 8px; font-size: 13px; }
        .comment-row .title { font-weight: 500; }
        .comment-row .text { color: #555; margin-top: 4px; padding-left: 8px; border-left: 3px solid #007aff; }
        .comment-row .meta { font-size: 11px; color: #86868b; margin-top: 4px; }
        .success { border-left: 3px solid #34c759; }
        .fail { border-left: 3px solid #ff3b30; }

        .log-content { background: #1d1d1f; color: #e0e0e0; border-radius: 8px; padding: 12px; font-family: monospace; font-size: 12px; line-height: 1.6; max-height: 400px; overflow-y: auto; white-space: pre-wrap; word-break: break-all; }

        .nav-tabs { display: flex; gap: 4px; margin-bottom: 16px; }
        .nav-tabs a { padding: 8px 16px; border-radius: 20px; background: white; text-decoration: none; color: #1d1d1f; font-size: 13px; box-shadow: 0 1px 2px rgba(0,0,0,0.06); }
        .nav-tabs a.active { background: #007aff; color: white; }

        table { width: 100%; border-collapse: collapse; font-size: 13px; }
        th { text-align: left; padding: 8px 12px; background: #f5f5f7; font-weight: 600; font-size: 11px; color: #86868b; text-transform: uppercase; }
        td { padding: 8px 12px; border-bottom: 1px solid #f0f0f0; }
        .text-truncate { max-width: 300px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .tag { display: inline-block; background: #e8f0fe; color: #1967d2; padding: 2px 8px; border-radius: 4px; font-size: 12px; margin: 2px 2px 2px 0; }
        .tag-mini { display: inline-block; background: #f0f0f5; color: #555; padding: 1px 6px; border-radius: 3px; font-size: 10px; margin: 1px 1px 1px 0; }
    </style>
</head>
<body>
<div class="container">
    <header>
        <h1>🧐 小红书运营看板 <small>西安观徼科技</small></h1>
        <div class="subtitle">数据更新时间: {{ now }}</div>
    </header>

    <!-- 统计卡片 -->
    <div class="stats-grid">
        <div class="stat-card"><div class="num blue">{{ stats.total_runs }}</div><div class="label">总运行次数</div></div>
        <div class="stat-card"><div class="num green">{{ stats.total_comments }}</div><div class="label">成功评论</div></div>
        <div class="stat-card"><div class="num orange">{{ stats.total_searches }}</div><div class="label">搜索次数</div></div>
        <div class="stat-card"><div class="num purple">{{ commented_count }}</div><div class="label">已评论不重复帖子</div></div>
    </div>

    <!-- 最近一次运行 -->
    {% if last_run %}
    <div class="card">
        <h2>📋 最近一次运行 · {{ last_run.date }}</h2>
        <div class="run-item">
            <div>搜索 <strong>{{ last_run.keywords_searched }}</strong> 组关键词 · 
                找到 <strong>{{ last_run.total_feeds_found }}</strong> 篇西安笔记 · 
                评论 <span class="badge badge-success">{{ last_run.comments_success }} 成功</span> 
                {% if last_run.comments_failed > 0 %}<span class="badge badge-fail">{{ last_run.comments_failed }} 失败</span>{% endif %}
            </div>
            <div class="meta">⏱ {{ last_run.start_time }} → {{ last_run.end_time }}</div>
            {% if last_run.keywords_used %}
            <div style="margin-top:6px;font-size:13px;line-height:1.6;">
                <strong>🔑 搜索词：</strong>
                {% for kw in last_run.keywords_used %}<span class="tag">{{ kw }}</span> {% endfor %}
            </div>
            {% endif %}
        </div>
        {% for d in last_run.details %}
        <div class="comment-row {{ 'success' if d.status == 'success' else 'fail' }}">
            <div class="title">{{ d.title }} <span style="color:#86868b;font-size:11px;">@{{ d.author }}</span></div>
            <div class="text">{{ d.comment }}</div>
            <div class="meta">状态: {{ d.status }} · ID: {{ d.feed_id[:20] }}...</div>
        </div>
        {% endfor %}
    </div>
    {% endif %}

    <!-- 今日日志 -->
    {% if today_logs %}
    <div class="card">
        <h2>📝 今日日志 ({{ today }})</h2>
        <div class="log-content">{{ today_logs }}</div>
    </div>
    {% endif %}

    <!-- 历史运行 -->
    <div class="card">
        <h2>📊 运行历史 (最近{{ runs|length }}次)</h2>
        {% if runs %}
        <table>
            <thead><tr><th>日期</th><th>搜索词数</th><th>搜到帖子</th><th>评论成功</th><th>评论失败</th><th>起止时间</th><th style="min-width:200px;">搜索词</th></tr></thead>
            <tbody>
            {% for r in runs %}
            <tr>
                <td>{{ r.date }}</td>
                <td>{{ r.keywords_searched }}</td>
                <td>{{ r.total_feeds_found }}</td>
                <td style="color:#34c759;">{{ r.comments_success }}</td>
                <td style="color:#ff3b30;">{{ r.comments_failed }}</td>
                <td style="font-size:12px;color:#86868b;">{{ r.start_time }} → {{ r.end_time }}</td>
                <td style="font-size:11px;max-width:300px;word-break:break-all;">
                    {% if r.keywords_used %}
                        {% for kw in r.keywords_used %}<span class="tag-mini">{{ kw }}</span> {% endfor %}
                    {% else %}<span style="color:#86868b;">—</span>{% endif %}
                </td>
            </tr>
            {% endfor %}
            </tbody>
        </table>
        {% else %}
        <div style="color:#86868b;text-align:center;padding:20px;">暂无运行记录</div>
        {% endif %}
    </div>
</div>
</body>
</html>
"""

def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"runs": [], "commented_ids": {}, "stats": {"total_runs": 0, "total_comments": 0, "total_searches": 0}}

def get_today_logs(today):
    """收集今天的日志"""
    log_dir = os.path.join(LOG_DIR, today, "logs")
    if not os.path.exists(log_dir):
        return "暂无今日日志"
    
    logs = []
    for log_type in ["run", "search", "comment", "summary"]:
        log_file = os.path.join(log_dir, f"{log_type}.log")
        if os.path.exists(log_file):
            with open(log_file, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if content:
                    logs.append(f"── {log_type.upper()} ──\n{content}")
    
    return "\n\n".join(logs) if logs else "暂无今日日志"

@app.route("/")
def index():
    state = load_state()
    today = datetime.now().strftime("%Y-%m-%d")
    
    return render_template_string(
        INDEX_HTML,
        now=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        stats=state["stats"],
        commented_count=len(state.get("commented_ids", {})),
        last_run=state["runs"][-1] if state["runs"] else None,
        runs=list(reversed(state["runs"])),
        today=today,
        today_logs=get_today_logs(today),
    )

@app.route("/api/state")
def api_state():
    return jsonify(load_state())

@app.route("/api/runs")
def api_runs():
    state = load_state()
    return jsonify(state["runs"])

@app.route("/api/commented")
def api_commented():
    state = load_state()
    return jsonify(state.get("commented_ids", {}))

if __name__ == "__main__":
    print(f"🧐 运营看板启动: http://localhost:5566")
    app.run(host="127.0.0.1", port=5566, debug=False)
