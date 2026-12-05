# -*- coding: utf-8 -*-
"""文件快找 · 桌面版入口（pywebview + 系统自带 WebView2）

窗口是自绘的：没有 Windows 原生标题栏和外框，界面自己画一条标题栏
（印章 + 版本牌 + 三个窗钮）和一圈 1px 墨线外框；拖动、缩放、最大化照旧能用。

- 拖动：标题栏带 .pywebview-drag-region，由 pywebview 自己处理
- 缩放：贴边热区在界面里，按下后由这里的 _resize_loop 跟着光标改窗口大小
- 圆角/阴影交给 DWM，边框线由界面画（DWM 那条会盖住墨线）
- 关窗 = 退出

没装 WebView2 的机器会提示下载并写一条 ERROR 日志；纯网页模式还走 server.py 的 main()。
"""
import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes

import webview

import server

T0 = time.perf_counter()      # 进程内的粗计时，只写进日志，用来盯启动耗时

TITLE = "文件快找"
DEF_W, DEF_H = 1180, 820
MIN_W, MIN_H = 860, 600
MAX_W, MAX_H = 6000, 4000

WEBVIEW2_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WEBVIEW2_URL = "https://developer.microsoft.com/microsoft-edge/webview2/"

# 窗口底色跟着主题走：WebView2 画出第一帧之前露出的就是这块颜色，
# 于是深色主题下重开窗口不会先闪一下白。
THEME_BG = {"paper": "#FBFAF7", "light": "#F7F8FA", "dark": "#141416"}

user32 = ctypes.windll.user32

SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
VK_LBUTTON = 0x01
VK_ESCAPE = 0x1B

_window = None          # 全局窗口引用（回调里要用）
_size = {"w": 0, "h": 0}


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT),
                ("rcWork", RECT), ("dwFlags", wintypes.DWORD)]


def log(msg, level="INFO"):
    try:
        server.log(msg, level)
    except Exception:
        pass


def msgbox(text, title=TITLE, flags=0x10):
    """没有窗口时也能把话说清楚：直接调 Win32 MessageBoxW。"""
    try:
        ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    except Exception:
        pass


# ---------------------------------------------------------------- WebView2 检测
def webview2_version():
    """读注册表判断 WebView2 Runtime 是否装了；返回版本串，没装返回空串。"""
    import winreg
    keys = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients" + "\\" + WEBVIEW2_GUID),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\EdgeUpdate\Clients" + "\\" + WEBVIEW2_GUID),
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\EdgeUpdate\Clients" + "\\" + WEBVIEW2_GUID),
    ]
    for hive, sub in keys:
        try:
            with winreg.OpenKey(hive, sub) as k:
                pv, _ = winreg.QueryValueEx(k, "pv")
                pv = str(pv or "").strip()
                if pv:
                    return pv
        except OSError:
            continue
    return ""


# ---------------------------------------------------------------- 单实例
def focus_existing_window():
    """把已经在跑的「文件快找」窗口顶到最前；没窗口返回 False。"""
    try:
        hwnd = ctypes.windll.user32.FindWindowW(None, TITLE)
        if hwnd:
            server.force_foreground(hwnd)
            return True
    except Exception:
        pass
    return False


# ---------------------------------------------------------------- 窗口几何
def window_rect(hwnd):
    r = RECT()
    try:
        if user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return (r.left, r.top, r.right - r.left, r.bottom - r.top)
    except Exception:
        pass
    return None


def dpi_scale(hwnd):
    try:
        dpi = user32.GetDpiForWindow(hwnd)
        if dpi:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0


def work_area(hwnd):
    """当前显示器去掉任务栏之后的那块地方（物理像素）。"""
    try:
        hmon = user32.MonitorFromWindow(hwnd, 2)      # MONITOR_DEFAULTTONEAREST
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcWork
            return (r.left, r.top, r.right - r.left, r.bottom - r.top)
    except Exception:
        pass
    return None


def apply_dwm(hwnd):
    """圆角和阴影交给 DWM，但不要它那条边框线：外框由界面里的 CSS 画。"""
    try:
        dwm = ctypes.windll.dwmapi
        round_pref = ctypes.c_int(2)                    # DWMWCP_ROUND
        dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(round_pref), 4)
        none_border = ctypes.c_uint(0xFFFFFFFE)         # DWMWA_COLOR_NONE
        dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(none_border), 4)
    except Exception:
        pass


# ---------------------------------------------------------------- 界面能调的窗口动作
def edge_rect(edge, start, dx, dy, scale):
    """算拖边之后的窗口矩形（物理像素）。纯函数，便于单独核对。

    start = (x, y, w, h) 是按下去那一刻的窗口矩形；dx / dy 是光标相对起点的位移；
    对边不动，只有被拖的那条边跟光标走，最小尺寸按 MIN_W / MIN_H 折算。
    """
    x0, y0, w0, h0 = start
    min_w, min_h = int(MIN_W * scale), int(MIN_H * scale)
    max_w, max_h = int(MAX_W * scale), int(MAX_H * scale)
    nx, ny, nw, nh = x0, y0, w0, h0
    if "e" in edge:
        nw = w0 + dx
    if "w" in edge:
        nw = w0 - dx
        nx = x0 + dx
    if "s" in edge:
        nh = h0 + dy
    if "n" in edge:
        nh = h0 - dy
        ny = y0 + dy
    if nw < min_w:
        if "w" in edge:
            nx = x0 + (w0 - min_w)
        nw = min_w
    elif nw > max_w:
        nw = max_w
    if nh < min_h:
        if "n" in edge:
            ny = y0 + (h0 - min_h)
        nh = min_h
    elif nh > max_h:
        nh = max_h
    return int(nx), int(ny), int(nw), int(nh)


class Api(object):
    """方法名要和 web\index.html 里调用的一致。"""

    def __init__(self):
        self._win = None
        self._resizing = False

    def bind(self, win):
        self._win = win

    def _hwnd(self):
        return self._win.native.Handle.ToInt32()

    def window_state(self):
        try:
            st = int(self._win.native.WindowState)
        except Exception:
            st = 0
        return {"maximized": st == 2, "minimized": st == 1,
                "scale": round(dpi_scale(self._hwnd()), 3)}

    def minimize(self):
        self._win.minimize()
        return True

    def close(self):
        self._win.destroy()
        return True

    def toggle_max(self):
        try:
            st = int(self._win.native.WindowState)
        except Exception:
            st = 0
        if st == 2:
            self._win.restore()
            return "restored"
        self.ensure_max_bounds()
        self._win.maximize()
        return "maximized"

    def ensure_max_bounds(self):
        """无边框窗口最大化时默认会连任务栏一起盖住，把它限制在工作区里。"""
        try:
            area = work_area(self._hwnd())
            if not area:
                return
            import clr
            clr.AddReference("System.Drawing")
            from System.Drawing import Rectangle
            self._win.native.MaximizedBounds = Rectangle(*area)
        except Exception:
            server.log_exc("设置最大化范围失败")

    def save_theme(self, theme):
        """记下界面主题，下次开场用同色打底，别先闪一下白。"""
        try:
            theme = str(theme or "")
            if theme not in THEME_BG:
                return False
            cfg = server.STATE.cfg
            if cfg.get("theme") == theme:
                return True
            cfg["theme"] = theme
            server.save_config(cfg)
        except Exception:
            server.log_exc("记录界面主题失败")
        return True

    def begin_resize(self, edge):
        """界面里按下贴边热区 → 起一个线程跟着光标改窗口大小。"""
        if self._resizing or edge not in ("n", "s", "e", "w", "ne", "nw", "se", "sw"):
            return False
        try:
            hwnd = self._hwnd()
            rect = window_rect(hwnd)
            if not rect:
                return False
            self._resizing = True
            threading.Thread(target=self._resize_loop, args=(hwnd, edge, rect), daemon=True).start()
            return True
        except Exception:
            self._resizing = False
            server.log_exc("开始缩放失败")
            return False

    def _resize_loop(self, hwnd, edge, start):
        """跟光标走：对边固定，被拖的那条边跟着鼠标；大约 120 次/秒。"""
        scale = dpi_scale(hwnd)
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        sx, sy = pt.x, pt.y
        try:
            while user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000:
                if user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000:      # 中途按 Esc = 放弃
                    x0, y0, w0, h0 = start
                    user32.SetWindowPos(hwnd, None, x0, y0, w0, h0, SWP_NOZORDER | SWP_NOACTIVATE)
                    return
                user32.GetCursorPos(ctypes.byref(pt))
                nx, ny, nw, nh = edge_rect(edge, start, pt.x - sx, pt.y - sy, scale)
                user32.SetWindowPos(hwnd, None, nx, ny, nw, nh, SWP_NOZORDER | SWP_NOACTIVATE)
                time.sleep(0.008)
        except Exception:
            server.log_exc("缩放过程中出错")
        finally:
            self._resizing = False


# ---------------------------------------------------------------- 窗口回调
CORNER_RADIUS = 18      # 跟 web\index.html 里 .win 的 border-radius 保持一致（逻辑像素）


def apply_window_region(hwnd=None):
    """把窗口本身裁成圆角矩形。

    透明窗口在这套组合里其实并不透明——窗体底色会从界面的圆角外面透出来，
    就是那四个角上的小方块。CSS 只能把「自己画的东西」裁圆，裁不到窗口本身，
    所以用窗口区域（SetWindowRgn）把窗口切成同样的圆角，外圈那点底子就没了。
    最大化时撤掉区域，回到方角铺满。
    """
    try:
        hwnd = hwnd or _window.native.Handle.ToInt32()
        if user32.IsZoomed(hwnd):
            user32.SetWindowRgn(hwnd, None, True)
            return
        rect = window_rect(hwnd)
        if not rect:
            return
        _, _, w, h = rect
        rad = int(round(CORNER_RADIUS * dpi_scale(hwnd)))
        hrgn = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, rad * 2, rad * 2)
        if hrgn:
            user32.SetWindowRgn(hwnd, hrgn, True)   # 区域交给系统托管，不用自己删
    except Exception:
        server.log_exc("设置圆角窗口区域失败")


def on_shown(*_args):
    """窗口一出现就把外框定下来：DWM 设置 + 圆角窗口区域；顺手记一笔样式。"""
    try:
        hwnd = _window.native.Handle.ToInt32()
        apply_dwm(hwnd)
        apply_window_region(hwnd)
        style = user32.GetWindowLongW(hwnd, -16) & 0xFFFFFFFF
        framed = bool(style & 0x00C00000)          # WS_CAPTION
        log("窗口已就绪：句柄 %d，样式 0x%08X，原生标题栏%s，缩放 %.2fx"
            % (hwnd, style, "还在" if framed else "已去掉", dpi_scale(hwnd)))
    except Exception:
        server.log_exc("初始化窗口外观失败")


def on_loaded(*_args):
    """页面加载完：告诉界面「你在桌面窗口里」，顺手把「停止服务」按钮藏掉。

    WebView2 里 confirm() 不弹原生框（通常直接返回 false），那个按钮点了会像没反应；
    桌面版关窗口就是退出，用不上它。这里只改 DOM，不动 web/index.html 一个字节。
    （窗钮、拖拽热区、缩放热区都靠 body.desktop 这个类出现，所以必须由这边主动开。）
    """
    try:
        _window.evaluate_js(
            "(function(){var b=document.getElementById('btnQuit');"
            "if(b&&b.parentNode){b.parentNode.removeChild(b);}"
            "if(window.ffChrome){window.ffChrome.enableDesktop();}})()"
        )
        log("窗口已加载完成，界面可交互（%.2f 秒）" % (time.perf_counter() - T0))
    except Exception:
        server.log_exc("初始化窗口界面失败")


def on_resized(*args):
    """记住窗口尺寸（最大化时的尺寸不算，否则关窗会把铺满屏幕的尺寸存下来）。"""
    try:
        apply_window_region()          # 尺寸变了，圆角区域跟着重算
        if int(_window.native.WindowState) == 2:
            return
        if len(args) >= 2:
            w, h = int(args[0]), int(args[1])
        else:
            w, h = int(_window.width), int(_window.height)
        if w >= MIN_W and h >= MIN_H:
            _size["w"], _size["h"] = w, h
    except Exception:
        pass


def on_closed(*_args):
    """窗口关掉：尺寸写回 config.json，日志记一笔。"""
    try:
        w = int(_size.get("w") or 0)
        h = int(_size.get("h") or 0)
        if w >= MIN_W and h >= MIN_H:
            cfg = server.STATE.cfg
            cfg["winW"] = w
            cfg["winH"] = h
            server.save_config(cfg)
            log("窗口尺寸已记下：%d x %d" % (w, h))
    except Exception:
        server.log_exc("保存窗口尺寸失败")


def _sync_max(on):
    """最大化 / 还原：让界面换掉窗钮图标、去掉外框和拖拽热区。"""
    try:
        _window.evaluate_js("window.ffChrome&&window.ffChrome.setMaxed(%s)"
                            % ("true" if on else "false"))
    except Exception:
        pass


# ---------------------------------------------------------------- 主流程
def run():
    pv = webview2_version()
    if not pv:
        log("未检测到 Microsoft WebView2 Runtime，桌面窗口无法启动", "ERROR")
        msgbox("需要安装 Microsoft WebView2 Runtime 才能打开窗口。\n\n"
               "下载地址：\n" + WEBVIEW2_URL, "文件快找 · 缺少运行环境")
        return 1

    httpd, port = server.prepare()
    if httpd is None:
        if port == 0:
            if focus_existing_window():
                log("已有实例在运行，已把窗口唤到最前")
            else:
                msgbox("文件快找已经在运行了（窗口可能还在启动，请稍等）。", "文件快找")
        return 0

    threading.Thread(target=server.serve_forever, args=(httpd,), daemon=True).start()
    log("服务就绪（%.2f 秒）" % (time.perf_counter() - T0))

    cfg = server.STATE.cfg
    w = int(cfg.get("winW") or 0)
    h = int(cfg.get("winH") or 0)
    if w < MIN_W or h < MIN_H:
        w, h = DEF_W, DEF_H
    w, h = min(w, MAX_W), min(h, MAX_H)
    _size["w"], _size["h"] = w, h

    theme = str(cfg.get("theme") or "paper")
    bg = THEME_BG.get(theme, "#FBFAF7")

    log("WebView2 版本：%s" % pv)
    log("窗口尺寸：%d x %d，主题：%s，底色：%s" % (w, h, theme, bg))

    api = Api()
    global _window
    _window = webview.create_window(
        TITLE,
        "http://127.0.0.1:%d/" % port,
        width=w, height=h,
        min_size=(MIN_W, MIN_H),
        frameless=True,          # 自绘窗口：标题栏和外框都由界面画
        easy_drag=False,         # 别整窗都是拖拽区，只认 .pywebview-drag-region
        transparent=True,        # 窗口底色透明：圆角以外要能透出桌面
        shadow=False,            # 透明窗口 DWM 不给投影，省掉那层无效的设置
        background_color=bg,
        text_select=False,       # 别让搜索结果被随手拖选
        confirm_close=False,     # 关窗不弹“确定要关闭吗”
        js_api=api,
    )
    api.bind(_window)
    _window.events.shown += on_shown
    _window.events.loaded += on_loaded
    _window.events.resized += on_resized
    _window.events.closed += on_closed
    _window.events.maximized += lambda *a: (_sync_max(True), apply_window_region())
    _window.events.restored += lambda *a: (_sync_max(False), apply_window_region())
    log("窗口已创建（%.2f 秒）" % (time.perf_counter() - T0))

    webview.start(gui="edgechromium", private_mode=False, debug=False)

    # 走到这里说明窗口已经关掉
    server.log("窗口已关闭，服务停止")
    try:
        httpd.shutdown()
    except Exception:
        pass
    os._exit(0)


def main():
    try:
        return run()
    except Exception:
        server.log_exc("桌面版启动失败")
        msgbox("文件快找启动失败，详情见日志：\n%s" % server.LOG_FILE, "文件快找")
        return 1


if __name__ == "__main__":
    if sys.stdout is None:
        server.bootstrap()
    sys.exit(main())
