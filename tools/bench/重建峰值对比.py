# -*- coding: utf-8 -*-
"""同一份索引上，比 v1.0.0 与 v1.1.0 的增量重建峰值内存（各自跑在临时副本上）"""
import ctypes, os, shutil, sys, time, threading, tempfile, importlib.util

path = sys.argv[1]
tag = sys.argv[2]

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

def priv():
    c = PMC(); c.cb = ctypes.sizeof(c)
    psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return c.PagefileUsage / 1048576.0

spec = importlib.util.spec_from_file_location("ff", path)
srv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(srv)

src = os.path.join(os.environ["LOCALAPPDATA"], "FileFinder")
tmp = os.path.join(tempfile.gettempdir(), "ffcmp_" + tag)
shutil.rmtree(tmp, ignore_errors=True)
os.makedirs(tmp)
for name in ("index.txt", "dirs.txt", "stats.json", "config.json"):
    s = os.path.join(src, name)
    if os.path.exists(s):
        shutil.copy2(s, os.path.join(tmp, name))

srv.APP_DIR = tmp
srv.INDEX_FILE = os.path.join(tmp, "index.txt")
srv.DIRS_FILE = os.path.join(tmp, "dirs.txt")
srv.STATS_FILE = os.path.join(tmp, "stats.json")
srv.CONFIG_FILE = os.path.join(tmp, "config.json")
if hasattr(srv, "VIS_FILE"):
    srv.VIS_FILE = os.path.join(tmp, "vis.bin")
# 日志也写到临时目录：不然这次基准会往程序真正的运行日志里插几行假的重建记录
srv.LOG_HOME = tmp
srv.LOG_FILE = os.path.join(tmp, "bench.log")

st = srv.State()
st.load_index()
st.visible_offsets()
base = priv()
peak = [base]; stop = [False]

def sample():
    while not stop[0]:
        m = priv()
        if m > peak[0]:
            peak[0] = m
        time.sleep(0.02)

th = threading.Thread(target=sample, daemon=True); th.start()
t0 = time.time()
st.build(["C:\\", "D:\\", "E:\\"], mode="incremental")
dt = time.time() - t0
stop[0] = True
print("%-8s 索引 %d 条  重建 %.1fs  基线 %.1fMB  峰值 %.1fMB  净增 %.1fMB  结果条数 %d"
      % (tag, st.count, dt, base, peak[0], peak[0] - base,
         sum(1 for _ in open(srv.INDEX_FILE, "rb"))))
shutil.rmtree(tmp, ignore_errors=True)
