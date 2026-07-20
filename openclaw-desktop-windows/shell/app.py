"""智客源 Windows 桌面客户端 UI（对应 Mac SwiftUI 壳）。"""
from __future__ import annotations

import json
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import bridge
from server_client import CampaignItem, ServerClient


class DesktopApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("智客源AI获客系统")
        self.geometry("980x700")
        self.minsize(900, 640)
        self.server = ServerClient()
        self.campaigns: list[CampaignItem] = []
        self.selected_campaign: CampaignItem | None = None
        self.task: dict = {}
        self.status_var = tk.StringVar(value="")
        self.panel_notice = tk.StringVar(value="")
        self._poll_after_id: str | None = None
        self._build_ui()
        if self.server.is_logged_in:
            self._show_main()
            self._load_campaigns_async()
        else:
            self._show_login()

    def _build_ui(self) -> None:
        self.login_frame = ttk.Frame(self, padding=24)
        self.main_frame = ttk.Frame(self)

        ttk.Label(self.login_frame, text="智客源AI获客系统", font=("Microsoft YaHei UI", 18, "bold")).pack(anchor="w")
        ttk.Label(self.login_frame, text="Windows 客户端 · 与 Mac 版功能对齐").pack(anchor="w", pady=(4, 16))
        form = ttk.Frame(self.login_frame)
        form.pack(fill="x")
        ttk.Label(form, text="服务器").grid(row=0, column=0, sticky="w", pady=6)
        self.server_entry = ttk.Entry(form, width=48)
        self.server_entry.grid(row=0, column=1, sticky="ew", pady=6)
        self.server_entry.insert(0, self.server.server_url)
        ttk.Label(form, text="用户名").grid(row=1, column=0, sticky="w", pady=6)
        self.user_entry = ttk.Entry(form, width=48)
        self.user_entry.grid(row=1, column=1, sticky="ew", pady=6)
        self.user_entry.insert(0, self.server.username)
        ttk.Label(form, text="密码").grid(row=2, column=0, sticky="w", pady=6)
        self.pass_entry = ttk.Entry(form, width=48, show="•")
        self.pass_entry.grid(row=2, column=1, sticky="ew", pady=6)
        saved = self.server.saved_password()
        if saved:
            self.pass_entry.insert(0, saved)
        form.columnconfigure(1, weight=1)
        ttk.Button(self.login_frame, text="登录", command=self._login_clicked).pack(anchor="w", pady=(16, 0))

        header = ttk.Frame(self.main_frame)
        header.pack(fill="x", padx=12, pady=(8, 0))
        ttk.Label(header, text="智客源AI获客系统", font=("Microsoft YaHei UI", 14, "bold")).pack(side="left")
        ttk.Button(header, text="退出登录", command=self._logout).pack(side="right")

        self.notebook = ttk.Notebook(self.main_frame)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=8)

        self.campaign_tab = ttk.Frame(self.notebook)
        self.panel_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.campaign_tab, text="意向中心")
        self.notebook.add(self.panel_tab, text="控制面板")
        self._build_campaign_tab()
        self._build_panel_tab()

        footer = ttk.Label(self.main_frame, textvariable=self.status_var, foreground="#666")
        footer.pack(fill="x", padx=12, pady=(0, 8))

    def _build_campaign_tab(self) -> None:
        paned = ttk.Panedwindow(self.campaign_tab, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left = ttk.Frame(paned, padding=8)
        right = ttk.Frame(paned, padding=8)
        paned.add(left, weight=1)
        paned.add(right, weight=3)
        ttk.Label(left, text="意向活动").pack(anchor="w")
        self.campaign_list = tk.Listbox(left, height=20, exportselection=False)
        self.campaign_list.pack(fill="both", expand=True, pady=8)
        self.campaign_list.bind("<<ListboxSelect>>", self._on_campaign_select)
        ttk.Button(left, text="刷新", command=self._load_campaigns_async).pack(anchor="w")
        self.detail_title = ttk.Label(right, text="请选择一个活动", font=("Microsoft YaHei UI", 14, "bold"))
        self.detail_title.pack(anchor="w")
        self.detail_meta = ttk.Label(right, text="", wraplength=640)
        self.detail_meta.pack(anchor="w", pady=(8, 16))
        actions = ttk.Frame(right)
        actions.pack(fill="x", pady=8)
        ttk.Button(actions, text="开始采集", command=self._start_campaign).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="暂停采集", command=self._pause_campaign).pack(side="left")

    def _build_panel_tab(self) -> None:
        box = ttk.Frame(self.panel_tab, padding=12)
        box.pack(fill="both", expand=True)
        self.panel_status_label = ttk.Label(box, text="引擎状态：未连接", wraplength=800)
        self.panel_status_label.pack(anchor="w", pady=4)
        self.panel_task_label = ttk.Label(box, text="当前任务：—", wraplength=800)
        self.panel_task_label.pack(anchor="w", pady=4)
        ttk.Label(box, textvariable=self.panel_notice, wraplength=800).pack(anchor="w", pady=8)
        row = ttk.Frame(box)
        row.pack(anchor="w", pady=8)
        ttk.Button(row, text="连接服务器", command=self._panel_connect).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="断开连接", command=self._panel_disconnect).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="重启引擎", command=self._panel_restart).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="启动 Chrome", command=self._panel_start_chrome).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="关闭 Chrome", command=self._panel_close_chrome).pack(side="left")

    def _show_login(self) -> None:
        self.main_frame.pack_forget()
        self.login_frame.pack(fill="both", expand=True)

    def _show_main(self) -> None:
        self.login_frame.pack_forget()
        self.main_frame.pack(fill="both", expand=True)
        self._start_panel_poll()

    def _login_clicked(self) -> None:
        self.server.server_url = self.server_entry.get().strip()
        self.server.username = self.user_entry.get().strip()
        self.server.persist_fields()
        password = self.pass_entry.get()
        self.status_var.set("正在登录…")

        def work() -> None:
            try:
                self.server.login(password)
                bridge.sync_launcher_config(self.server.username, self.server.server_url)
                self.after(0, self._login_success)
            except Exception as e:
                self.after(0, lambda: messagebox.showerror("登录失败", str(e)))
                self.after(0, lambda: self.status_var.set(""))

        threading.Thread(target=work, daemon=True).start()

    def _login_success(self) -> None:
        self.status_var.set(f"已登录 · {self.server.username}")
        self._show_main()
        self._load_campaigns_async()

    def _logout(self) -> None:
        bridge.shutdown_panel_for_pause()
        self.server.logout()
        self._show_login()

    def _load_campaigns_async(self) -> None:
        self.status_var.set("加载活动…")

        def work() -> None:
            try:
                items = self.server.fetch_campaigns()
                self.after(0, lambda: self._set_campaigns(items))
            except Exception as e:
                self.after(0, lambda: self.status_var.set(f"加载活动失败：{e}"))

        threading.Thread(target=work, daemon=True).start()

    def _set_campaigns(self, items: list[CampaignItem]) -> None:
        self.campaigns = items
        self.campaign_list.delete(0, tk.END)
        for item in items:
            self.campaign_list.insert(tk.END, f"{item.name}  [{item.status_label}]")
        if items:
            self.campaign_list.selection_set(0)
            self._on_campaign_select()
        self.status_var.set(f"共 {len(items)} 个活动")

    def _on_campaign_select(self, _event=None) -> None:
        sel = self.campaign_list.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx >= len(self.campaigns):
            return
        self.selected_campaign = self.campaigns[idx]
        c = self.selected_campaign
        self.task = c.to_task_params(self.server.server_url)
        self.detail_title.config(text=c.name)
        self.detail_meta.config(
            text=f"状态：{c.status_label}\n平台：{c.platform}\n词库：{c.vocab_name or '—'}\n目标：{c.high_target}"
        )

        def enrich() -> None:
            try:
                self.task = self.server.enrich_task(self.task)
                meta = (
                    f"状态：{c.status_label}\n平台：{self.task.get('platform')}\n"
                    f"词库：{self.task.get('vocab_name') or '—'}\n"
                    f"关键词数：{self.task.get('keyword_count', 0)}\n目标：{self.task.get('high_target', 100)}"
                )
                self.after(0, lambda: self.detail_meta.config(text=meta))
            except Exception:
                pass

        threading.Thread(target=enrich, daemon=True).start()

    def _start_campaign(self) -> None:
        if not self.selected_campaign:
            messagebox.showwarning("提示", "请先选择一个活动")
            return
        password = self.server.saved_password() or self.pass_entry.get()
        if not password:
            messagebox.showwarning("提示", "需要密码以连接采集引擎")
            return
        self.status_var.set("正在启动采集…")

        def work() -> None:
            try:
                self.task = self.server.enrich_task(self.task)
                self.server.start_campaign(self.task)
                bridge.ensure_panel_engine()
                bridge.save_pending_task(self.task, self.server.username)
                bridge.ensure_connected_as(self.server.server_url, self.server.username, password)
                self.after(0, lambda: self.notebook.select(self.panel_tab))
                self.after(0, lambda: self.status_var.set("采集已启动，请在控制面板启动 Chrome"))
                self.after(0, lambda: messagebox.showinfo("已启动", "任务已写入采集引擎，请在控制面板启动 Chrome 并登录平台"))
            except Exception as e:
                self.after(0, lambda: messagebox.showerror("启动失败", str(e)))
                self.after(0, lambda: self.status_var.set(str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _pause_campaign(self) -> None:
        if not self.selected_campaign:
            return
        self.status_var.set("正在暂停…")

        def work() -> None:
            try:
                self.server.pause_campaign(self.task)
                bridge.shutdown_panel_for_pause()
                self.after(0, lambda: self.status_var.set("采集已暂停"))
                self.after(0, self._load_campaigns_async)
            except Exception as e:
                self.after(0, lambda: messagebox.showerror("暂停失败", str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _panel_connect(self) -> None:
        password = self.server.saved_password() or self.pass_entry.get()
        if not password:
            messagebox.showwarning("提示", "请先登录或保存密码")
            return
        self.panel_notice.set("正在连接…")

        def work() -> None:
            try:
                bridge.ensure_panel_engine()
                bridge.ensure_connected_as(self.server.server_url, self.server.username, password)
                self.after(0, lambda: self.panel_notice.set(f"已连接 · {self.server.username}"))
            except Exception as e:
                self.after(0, lambda: self.panel_notice.set(bridge.panel_error_message(e)))

        threading.Thread(target=work, daemon=True).start()

    def _panel_disconnect(self) -> None:
        def work() -> None:
            try:
                bridge.disconnect_panel()
                self.after(0, lambda: self.panel_notice.set("已断开"))
            except Exception as e:
                self.after(0, lambda: self.panel_notice.set(str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _panel_restart(self) -> None:
        password = self.server.saved_password() or ""
        self.panel_notice.set("正在重启引擎…")

        def work() -> None:
            try:
                bridge.restart_panel_engine()
                if password:
                    bridge.ensure_connected_as(self.server.server_url, self.server.username, password)
                self.after(0, lambda: self.panel_notice.set("引擎已重启"))
            except Exception as e:
                self.after(0, lambda: self.panel_notice.set(bridge.panel_error_message(e)))

        threading.Thread(target=work, daemon=True).start()

    def _panel_start_chrome(self) -> None:
        platform = self.task.get("platform") or "xiaohongshu"
        self.panel_notice.set("正在启动 Chrome…")

        def work() -> None:
            try:
                msg = bridge.start_chrome(platform)
                self.after(0, lambda: self.panel_notice.set(msg))
            except Exception as e:
                self.after(0, lambda: self.panel_notice.set(bridge.panel_error_message(e)))

        threading.Thread(target=work, daemon=True).start()

    def _panel_close_chrome(self) -> None:
        platform = self.task.get("platform") or "xiaohongshu"
        if not messagebox.askyesno("关闭 Chrome", "采集任务会在后台等待，重新打开后可继续。"):
            return

        def work() -> None:
            try:
                msg = bridge.close_chrome(platform)
                self.after(0, lambda: self.panel_notice.set(msg))
            except Exception as e:
                self.after(0, lambda: self.panel_notice.set(str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _start_panel_poll(self) -> None:
        self._poll_panel_once()

    def _poll_panel_once(self) -> None:
        def work() -> None:
            try:
                status = bridge.fetch_panel_status()
                task = bridge.fetch_panel_task_info()
                text = (
                    f"引擎 v{status.get('version', '—')} · "
                    f"{'已连接' if status.get('connected') else '未连接'} · "
                    f"用户 {status.get('logged_in_user') or '—'}"
                )
                task_text = f"当前任务：{task.get('campaign_name') or task.get('campaign_id') or '—'}"
                self.after(0, lambda: self.panel_status_label.config(text=text))
                self.after(0, lambda: self.panel_task_label.config(text=task_text))
            except Exception:
                self.after(0, lambda: self.panel_status_label.config(text="引擎状态：未运行"))
            finally:
                self.after(4000, self._poll_panel_once)

        threading.Thread(target=work, daemon=True).start()

    def on_close(self) -> None:
        bridge.shutdown_panel_for_pause()
        self.destroy()


def run_app() -> None:
    app = DesktopApp()
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    app.mainloop()
