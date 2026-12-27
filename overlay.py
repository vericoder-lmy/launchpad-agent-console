# -*- coding: utf-8 -*-
"""屏幕右下角的审批提示窗和小提示。不抢键盘焦点。"""
import ctypes as C
import tkinter as tk
from ctypes import wintypes as W

u32 = C.WinDLL("user32")
u32.GetAncestor.argtypes, u32.GetAncestor.restype = [W.HWND, W.UINT], W.HWND
u32.GetWindowLongW.argtypes = [W.HWND, C.c_int]
u32.SetWindowLongW.argtypes = [W.HWND, C.c_int, W.LONG]
BG, FG, DIM, BOX = "#1f1e1c", "#f0eee6", "#a8a499", "#2b2a27"
FONT = "Microsoft YaHei UI"


def _window(root):
    w = tk.Toplevel(root, bg=BG)
    w.withdraw()
    w.overrideredirect(True)
    w.attributes("-topmost", True)
    w.update_idletasks()
    h = u32.GetAncestor(w.winfo_id(), 2)
    u32.SetWindowLongW(h, -20, u32.GetWindowLongW(h, -20) | 0x08000000 | 0x80)  # 不激活、不进任务栏
    return w


class Overlay:
    def __init__(self, root, on_choice):
        self.root, self.req = root, None
        w = self.win = _window(root)
        self.bar = tk.Frame(w, height=5, bg="#ff9f0a")
        self.bar.pack(fill="x")
        body = tk.Frame(w, bg=BG, padx=18, pady=12)
        body.pack(fill="both", expand=True)
        self.head = tk.Label(body, bg=BG, fg=FG, font=(FONT, 12, "bold"), anchor="w", justify="left", wraplength=500)
        self.head.pack(fill="x")
        self.sub = tk.Label(body, bg=BG, fg=DIM, font=(FONT, 9), anchor="w", justify="left", wraplength=500)
        self.sub.pack(fill="x", pady=(2, 8))
        box = tk.Frame(body, bg=BOX)
        box.pack(fill="both", expand=True)
        scroll = tk.Scrollbar(box)
        scroll.pack(side="right", fill="y")
        self.text = tk.Text(box, height=9, width=60, bg=BOX, fg=FG, font=("Consolas", 10), wrap="char",
                            relief="flat", padx=8, pady=6, yscrollcommand=scroll.set)
        self.text.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.text.yview)
        self.foot = tk.Label(body, bg=BG, fg=DIM, font=(FONT, 9), anchor="w", justify="left", wraplength=500)
        self.foot.pack(fill="x", pady=(8, 6))
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x")
        for label, val, color in (("批准", "allow", "#2e7d4f"), ("拒绝", "deny", "#a33a32"),
                                  ("到 Codex 里处理", "none", "#4a4843")):
            tk.Button(row, text=label, bg=color, fg="white", activebackground=color, activeforeground="white",
                      relief="flat", font=(FONT, 10), padx=14, pady=4,
                      command=lambda v=val: self.req and on_choice(self.req, v)).pack(side="left", padx=(0, 8))
        self.tip = _window(root)
        self.tip_label = tk.Label(self.tip, bg=BG, fg=FG, font=(FONT, 11), padx=18, pady=10, wraplength=420,
                                  justify="left")
        self.tip_label.pack()
        self.tip_label.bind("<Button-1>", lambda e: self.unpin(True))
        self._tip_job = None
        self.pinned = ""            # 要一直留着的提示

    def _place(self, w):
        w.update_idletasks()
        x = w.winfo_screenwidth() - w.winfo_reqwidth() - 24
        y = w.winfo_screenheight() - w.winfo_reqheight() - 72
        w.geometry(f"+{x}+{y}")
        w.deiconify()
        w.lift()

    def show(self, req, title, more, left):
        """显示请求；req 为 None 时隐藏。"""
        if req is None:
            if self.req:
                self.req = None
                self.win.withdraw()
                self._rest()
            return
        if req is not self.req:
            self.req = req
            self.bar.config(bg="#ff453a" if req.danger else "#ff9f0a")
            self.head.config(text=("危险操作：" if req.danger else "请求批准：") + title)
            self.sub.config(text="\n".join(filter(None, (f"工具 {req.tool}    目录 {req.cwd}", req.reason))))
            self.text.config(state="normal")
            self.text.delete("1.0", "end")
            self.text.insert("1.0", req.text)
            self.text.config(state="disabled")
            self.tip.withdraw()
            self._place(self.win)
        hold = "1.5 秒" if req.danger else "0.5 秒"
        extra = f"    后面还有 {more} 个" if more else ""
        self.foot.config(text=f"Launchpad：绿色键按住 {hold} 批准，红色键拒绝。{left} 秒后交还给 Codex{extra}")

    def showing(self, req):
        return self.req is req and bool(self.win.winfo_viewable())

    def toast(self, text, ms=2500):
        if self.req:
            return
        self.tip_label.config(text=text)
        self._place(self.tip)
        self._cancel()
        self._tip_job = self.root.after(ms, self._rest)

    def _cancel(self):
        if self._tip_job:
            self.root.after_cancel(self._tip_job)
            self._tip_job = None

    def _rest(self):
        """小提示到时间了：有要留着的就换回它，没有就收起。"""
        self._cancel()
        if self.pinned and not self.req:
            self.tip_label.config(text=self.pinned)
            self._place(self.tip)
        else:
            self.tip.withdraw()

    def pin(self, text):
        """一直留在屏幕上，直到 unpin 或被点掉。"""
        self.pinned = text
        self._rest()

    def unpin(self, now=False):
        had, self.pinned = self.pinned, ""
        if now or had and not self._tip_job:
            self._rest()
