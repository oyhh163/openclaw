#!/usr/bin/env python3
"""极简HTTP服务器，为看板提供数据"""
import http.server
import socketserver
import os
import json
import sys

PORT = 8899
DATA_DIR = os.path.expanduser("~/Desktop/销售话术/中央空调")

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=DATA_DIR, **kwargs)

    def end_headers(self):
        # 允许跨域（如果看板从file://访问的话）
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()

if __name__ == '__main__':
    os.makedirs(DATA_DIR, exist_ok=True)
    print(f"📡 看板服务启动: http://localhost:{PORT}")
    print(f"📂 数据目录: {DATA_DIR}")
    print(f"🌐 打开浏览器访问: http://localhost:{PORT}/看板.html")
    print(f"   (实时数据通过 /实时数据.json 接口获取)")
    print(f"   ⏹ Ctrl+C 停止")
    with socketserver.TCPServer(("127.0.0.1", PORT), Handler) as httpd:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n👋 服务已停止")
            httpd.server_close()
