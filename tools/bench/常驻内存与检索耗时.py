# -*- coding: utf-8 -*-
"""文件快找 基准：常驻内存 / 载入 / 检索 / 浏览 / 增量重建峰值"""
import ctypes, os, sys, time, threading, subprocess, json

PROJ = r"D:\5_程序\5.4_自开发软件\检索程序\文件快找-工程"
sys.path.insert(0, PROJ)

class PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)
k32.GetCurrentProcess.restype = ctypes.c_void_p
psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(PMC), ctypes.c_ulong]
psapi.GetProcessMemoryInfo.restype = ctypes.c_int

def mem():
    c = PMC(); c.cb = ctypes.sizeof(c)
    psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return c.WorkingSetSize / 1048576.0, c.PeakWorkingSetSize / 1048576.0, c.PagefileUsage / 1048576.0

import server

def run(stage, fn):
    t0 = time.perf_counter()
    r = fn()
    dt = time.perf_counter() - t0
    ws, peak, pf = mem()
    print("%-22s %7.1fs  WS=%7.1fMB  Peak=%7.1fMB  Priv=%7.1fMB  %s"
          % (stage, dt, ws, peak, pf, r if isinstance(r, str) else ""))
    return r

print("== 载入 ==")
st = server.State()
run("load_index", st.load_index)
run("visible_offsets", st.visible_offsets)
run("get_stats", st.get_stats)
run("kind_offsets(doc)", lambda: len(st.kind_offsets("doc")))
run("kind_offsets(img)", lambda: len(st.kind_offsets("img")))

print("== 检索 ==")
for q in ["a", "报告", "中东铁路", "wechat", "2026"]:
    t0 = time.perf_counter()
    items, total, trunc = st.search(q)
    dt = (time.perf_counter() - t0) * 1000
    ws, peak, pf = mem()
    print("search %-12r %7.0fms hits=%d trunc=%s  WS=%.1fMB Priv=%.1fMB"
          % (q, dt, len(items), trunc, ws, pf))

print("== 浏览 ==")
for off in (0, 5000, 100000):
    t0 = time.perf_counter()
    items, total, nxt, hidden = st.browse("all", off, 200)
    dt = (time.perf_counter() - t0) * 1000
    ws, peak, pf = mem()
    print("browse off=%-7d %7.0fms items=%d total=%d  WS=%.1fMB" % (off, dt, len(items), total, ws))

ws, peak, pf = mem()
print("最终 WS=%.1fMB Peak=%.1fMB Priv=%.1fMB  vis=%s kind=%s open_flags=%s"
      % (ws, peak, pf, len(st.vis) if st.vis else None, sorted(st.kind_cache),
         len(st.snap.open_flags) if hasattr(st.snap, "open_flags") else "n/a"))
