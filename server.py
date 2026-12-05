# -*- coding: utf-8 -*-
"""文件快找 · 本地检索服务（网页版）

启动后浏览器打开 http://127.0.0.1:8765/
只依赖 Python 标准库。
"""
import bisect
import ctypes
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from array import array
from ctypes import wintypes
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

FROZEN = bool(getattr(sys, "frozen", False))
# 打包成 exe 后：exe 所在目录 = 用户目录，可以放一个 web\index.html 来覆盖内置界面；
# 没有就退回打包时塞进 exe 里的那份（sys._MEIPASS）。
if FROZEN:
    EXE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    _OUTER_WEB = os.path.join(EXE_DIR, "web")
    _INNER_WEB = os.path.join(getattr(sys, "_MEIPASS", EXE_DIR), "web")
    WEB_DIR = _OUTER_WEB if os.path.isfile(os.path.join(_OUTER_WEB, "index.html")) else _INNER_WEB
    BASE_DIR = EXE_DIR
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    WEB_DIR = os.path.join(BASE_DIR, "web")
APP_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "FileFinder")
INDEX_FILE = os.path.join(APP_DIR, "index.txt")
DIRS_FILE = os.path.join(APP_DIR, "dirs.txt")
STATS_FILE = os.path.join(APP_DIR, "stats.json")
CONFIG_FILE = os.path.join(APP_DIR, "config.json")
LOG_FILE = os.path.join(APP_DIR, "server.log")
VIS_FILE = os.path.join(APP_DIR, "vis.bin")       # 「可见文件」偏移表的磁盘缓存
DEFAULT_PORT = 8765
VERSION = "2.2.2"

# ---------------------------------------------------------------- 运行日志
# 单个日志文件，放在程序旁边：<程序根目录>\文件快找.log
# 程序根目录 = exe 所在目录；源码运行时用工程目录（工程在 exe 旁一层时自动用上一层）
def _log_home():
    env = os.environ.get("FF_LOG_FILE")
    if env:
        return os.path.dirname(os.path.abspath(env)), os.path.basename(env)
    if FROZEN:
        home = EXE_DIR
    else:
        home = BASE_DIR
        parent = os.path.dirname(BASE_DIR)
        if os.path.isfile(os.path.join(parent, "文件快找.exe")):
            home = parent
    return home, "文件快找.log"


LOG_HOME, LOG_NAME = _log_home()
LOG_FILE = os.path.join(LOG_HOME, LOG_NAME)
LOG_MAX_BYTES = 8 * 1024 * 1024      # 超过 8MB 只保留最近 4000 行，始终一个文件
LOG_KEEP_LINES = 4000
_log_lock = threading.Lock()


def _log_path(when=None):
    return LOG_FILE


def log(msg, level="INFO"):
    """写一行日志。日志本身绝不能影响主流程，任何异常都吞掉。"""
    try:
        with _log_lock:
            if not os.path.isdir(LOG_HOME):
                os.makedirs(LOG_HOME, exist_ok=True)
            line = "%s [%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), level, msg)
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line)
    except Exception:
        pass


def log_exc(where):
    """把当前异常连同调用栈写进日志。"""
    try:
        log("%s 出错：\n%s" % (where, traceback.format_exc().rstrip()), "ERROR")
    except Exception:
        pass


def slim_log():
    """日志太大时只保留尾部若干行，保证永远只有一个日志文件、也不会无限膨胀。"""
    try:
        if not os.path.isfile(LOG_FILE) or os.path.getsize(LOG_FILE) <= LOG_MAX_BYTES:
            return
        with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
            tail = f.readlines()[-LOG_KEEP_LINES:]
        with open(LOG_FILE, "w", encoding="utf-8") as f:
            f.write("（日志超过 %d MB，已只保留最近 %d 行）\n"
                    % (LOG_MAX_BYTES // 1048576, LOG_KEEP_LINES))
            f.writelines(tail)
    except Exception:
        pass


def clean_old_logs():
    """兼容旧版本：把以前按天存在 %LOCALAPPDATA%\FileFinder\logs 的日志清掉。"""
    try:
        old_dir = os.path.join(APP_DIR, "logs")
        if os.path.isdir(old_dir):
            for name in os.listdir(old_dir):
                try:
                    os.remove(os.path.join(old_dir, name))
                except OSError:
                    pass
            try:
                os.rmdir(old_dir)
            except OSError:
                pass
    except Exception:
        pass


def log_startup(title, extra=None):
    """启动横幅：把这次启动的完整环境一次性记下来，排查问题时不用再问。"""
    log("=" * 66)
    log("%s · 文件快找 v%s" % (title, VERSION))
    log("程序形态：%s" % ("打包 exe（单文件，解包到临时目录运行）" if FROZEN else "源码运行"))
    log("程序路径：%s" % sys.executable)
    if FROZEN:
        log("exe 所在目录：%s" % EXE_DIR)
    log("界面目录：%s" % WEB_DIR)
    log("工作目录：%s" % os.getcwd())
    log("Python：%s" % sys.version.split()[0])
    try:
        log("系统：%s %s (%s)" % (platform.system(), platform.release(), platform.machine()))
    except Exception:
        pass
    log("索引目录：%s" % APP_DIR)
    log("日志文件：%s" % LOG_FILE)
    log("启动参数：%s" % (sys.argv[1:] or "（无）"))
    for k, v in (extra or {}).items():
        log("%s：%s" % (k, v))

GROUPS = {
    "doc": {".doc", ".docx", ".pdf", ".txt", ".md", ".rtf", ".xls", ".xlsx", ".ppt", ".pptx",
            ".csv", ".wps", ".et", ".dps", ".epub", ".mobi", ".ofd"},
    "img": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".psd", ".ai", ".heic",
            ".tif", ".tiff", ".raw", ".ico"},
    "video": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".ts", ".rmvb"},
    "audio": {".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg", ".wma", ".ape"},
    "code": {".py", ".js", ".ts", ".java", ".c", ".cpp", ".h", ".hpp", ".cs", ".go", ".rs",
             ".php", ".html", ".css", ".json", ".xml", ".yml", ".yaml", ".sql", ".sh", ".bat",
             ".ps1", ".ipynb", ".vue", ".jsx", ".tsx", ".md"},
    "zip": {".zip", ".rar", ".7z", ".tar", ".gz", ".iso", ".bz2", ".xz"},
}

# 扩展名 → 类别（先到先得：.md 归入文档）
EXT_KIND = {}
for _k, _exts in GROUPS.items():
    for _e in _exts:
        EXT_KIND.setdefault(_e, _k)
KIND_ORDER = ["doc", "img", "video", "audio", "code", "zip", "other"]

# 这些路径片段里的命中排在最后：系统目录、程序目录、临时/最近记录。
# 不是排除，只是别让它们压在自己的文件前面。
SYS_HINTS = ("\\appdata\\", "\\program files", "\\programdata\\",
             "\\windows\\", "\\$recycle.bin\\", "\\users\\public\\")

# 系统垃圾 / 权限受限目录，索引和浏览都没有意义
SKIP_DIRS = {
    "$recycle.bin", "system volume information", "$winreagent", "$sysreset",
    "config.msi", "recovery", "$windows.~bt", "$windows.~ws", "found.000",
}


# ---------------------------------------------------------------- 基础工具
def default_roots():
    roots = []
    try:
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            if mask & (1 << i):
                drive = chr(65 + i) + ":\\"
                try:
                    if ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive)) == 3:
                        roots.append(drive)
                except Exception:
                    pass
    except Exception:
        pass
    return roots or ["C:\\"]


def load_config():
    cfg = {"roots": [], "auto": True, "lastBuild": "", "hideBlocked": True, "hideNoise": True,
           "winW": 0, "winH": 0, "theme": ""}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            cfg["roots"] = [r for r in raw.get("roots", []) if isinstance(r, str) and r.strip()]
            cfg["auto"] = bool(raw.get("auto", True))
            cfg["lastBuild"] = str(raw.get("lastBuild", "") or "")
            cfg["hideBlocked"] = bool(raw.get("hideBlocked", True))
            cfg["hideNoise"] = bool(raw.get("hideNoise", True))
            # 桌面版窗口尺寸记忆：0 表示还没记过，用默认尺寸
            try:
                cfg["winW"] = int(raw.get("winW", 0) or 0)
                cfg["winH"] = int(raw.get("winH", 0) or 0)
            except (TypeError, ValueError):
                cfg["winW"] = cfg["winH"] = 0
            # 桌面版记下的界面主题：开场先用同色打底，免得深色主题闪一下白
            cfg["theme"] = str(raw.get("theme", "") or "")
    except Exception:
        pass
    if not cfg["roots"]:
        cfg["roots"] = default_roots()
    return cfg


def save_config(cfg):
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def sort_key(path):
    """按「根目录 → 目录 → 子目录 → 文件名」层级排序的备用键（内存占用较高）。"""
    return path.replace("/", "\\").lower().split("\\")


# ---------------------------------------------------------------- 窗口定位
user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
shell32.ILCreateFromPathW.restype = ctypes.c_void_p
shell32.ILCreateFromPathW.argtypes = [wintypes.LPCWSTR]
shell32.ILFree.argtypes = [ctypes.c_void_p]
shell32.SHOpenFolderAndSelectItems.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, wintypes.DWORD]


def title_matches(title, name):
    """Win11 的资源管理器标题形如「文件夹名 - 文件资源管理器」，需要兼容后缀。"""
    t = (title or "").strip()
    if not t or not name:
        return False
    if t == name:
        return True
    return t.startswith(name + " - ") or t.startswith(name + " -")


def find_folder_window(folder_name):
    """找出标题对应目标文件夹的资源管理器窗口。"""
    hits = []

    def cb(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        if buf.value not in ("CabinetWClass", "ExploreWClass"):
            return True
        tbuf = ctypes.create_unicode_buffer(1024)
        user32.GetWindowTextW(hwnd, tbuf, 1024)
        if title_matches(tbuf.value, folder_name):
            hits.append(hwnd)
            return False
        return True

    try:
        user32.EnumWindows(EnumWindowsProc(cb), 0)
    except Exception:
        pass
    return hits[0] if hits else None


def force_foreground(hwnd):
    try:
        SW_RESTORE = 9
        user32.ShowWindow(hwnd, SW_RESTORE)
        fg = user32.GetForegroundWindow()
        t_fg = user32.GetWindowThreadProcessId(fg, None)
        t_tg = user32.GetWindowThreadProcessId(hwnd, None)
        if t_fg and t_tg and t_fg != t_tg:
            user32.AttachThreadInput(t_fg, t_tg, True)
            user32.SetForegroundWindow(hwnd)
            user32.AttachThreadInput(t_fg, t_tg, False)
        else:
            user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
        return True
    except Exception:
        return False


def folder_title(folder):
    name = os.path.basename(folder.rstrip("\\"))
    if not name:
        name = folder.rstrip("\\")          # C:\ 这类根目录，标题就是 "C:"
    return name


_explorer_last = None


def open_and_select(path):
    """打开所在文件夹并选中文件。

    必须把引号加在路径上：explorer.exe /select,"C:\\a b\\c.txt"。
    若把整个 "/select,C:\\..." 一起加引号，explorer 会解析失败且不报错，
    表现为「点了没有任何反应」。
    """
    global _explorer_last
    now = time.time()
    # 5 秒内对同一路径重复点击直接忽略，避免误双击开出两个窗口
    if _explorer_last and _explorer_last[0] == path and now - _explorer_last[1] < 5:
        return True
    try:
        cmd = 'explorer.exe /select,"%s"' % path
        subprocess.Popen(cmd)
        _explorer_last = (path, now)
        return True
    except Exception:
        pass
    try:
        pidl = shell32.ILCreateFromPathW(path)
        if pidl:
            try:
                shell32.SHOpenFolderAndSelectItems(pidl, 0, None, 0)
                return True
            finally:
                shell32.ILFree(pidl)
    except Exception:
        pass
    return False


def reveal_in_explorer(path):
    """已打开同一文件夹则复用并置顶，否则打开新窗口并置顶。"""
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        return {"ok": False, "error": "所在目录不存在，可能已被移动或删除"}
    if not os.path.exists(path):
        return {"ok": False, "error": "文件已不存在，请刷新索引"}

    title = folder_title(folder)

    hwnd = find_folder_window(title)
    if hwnd:
        force_foreground(hwnd)
        return {"ok": True, "reused": True}

    open_and_select(path)
    for _ in range(16):
        time.sleep(0.1)
        hwnd = find_folder_window(title)
        if hwnd:
            force_foreground(hwnd)
            return {"ok": True, "reused": False}
    return {"ok": True, "reused": False}


def make_stats(paths, roots_count=0):
    kinds = dict((k, 0) for k in KIND_ORDER)
    for p in paths:
        i = p.rfind(".")
        if i > 0 and i > p.rfind("\\"):
            k = EXT_KIND.get(p[i:].lower(), "other")
        else:
            k = "other"
        kinds[k] += 1
    return {
        "total": len(paths),
        "kinds": kinds,
        "roots": roots_count,
        "built": time.strftime("%Y-%m-%d %H:%M"),
    }


def save_stats(stats):
    try:
        with open(STATS_FILE, "w", encoding="utf-8") as f:
            json.dump(stats, f, ensure_ascii=False)
    except Exception:
        pass


def load_stats():
    try:
        with open(STATS_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("kinds"), dict):
            return d
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- 日志/缓存
# 一次正则扫过整行，比逐条 endswith/in 快一个数量级（86 万行约 0.3 秒）
NOISE_RE = re.compile(
    rb"(?i)(\\cache\\|\\caches\\|\\temp\\|\\tmp\\|\\logs\\|\\log\\|\\crashsightlog\\|"
    rb"\\\$recycle\.bin\\|\\gpucache\\|\\service worker\\|\\code cache\\|\\blob_storage\\|\\dumps\\)"
    rb"|\.(?:log\d?|etl|tmp|temp|dmp|cache|part|crdownload)$"
    rb"|[_.-]cache$|cache\.(?:bin|dat|idx)$|[_.-]cache[._-]"
)


def is_noise(line):
    """日志 / 缓存类文件：不进浏览列表，也不进搜索结果（索引里仍保留）。"""
    return NOISE_RE.search(line) is not None


# ---------------------------------------------------------------- 检索缓存
# 每敲一个字都会重新编译一遍关键字正则，输入长一点就白费几毫秒。
_search_pats = {}
_search_pats_lock = threading.Lock()
_PAT_CACHE_MAX = 256


def compile_term(term):
    key = term.lower()
    pat = _search_pats.get(key)
    if pat is not None:
        return pat
    pat = re.compile(re.escape(term).encode("utf-8", "replace"), re.IGNORECASE)
    with _search_pats_lock:
        if len(_search_pats) >= _PAT_CACHE_MAX:
            _search_pats.clear()
        _search_pats[key] = pat
    return pat


# ---------------------------------------------------------------- 可读性
_ak32 = ctypes.WinDLL("kernel32", use_last_error=True)
_ak32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
_ak32.CreateFileW.restype = wintypes.HANDLE
_ak32.CloseHandle.argtypes = [wintypes.HANDLE]

_INVALID_HANDLE = ctypes.c_void_p(-1).value
_FILE_READ_ATTRIBUTES = 0x0080
_FILE_SHARE_ALL = 0x0007
_OPEN_EXISTING = 3


def probe_openable(path):
    """能否以当前用户权限打开这个文件。

    只请求「读取属性」权限：ACL 拒绝时和真正读取一样会失败，
    但不会读文件内容，代价约为真开文件的 1/30，也不会触发杀软内容扫描。

    这里只负责探测，不做缓存：缓存按「索引代 + 行号」挂在 Snapshot 上，
    换一代索引自动作废，也不会像按路径存的字典那样越攒越大。
    """
    h = _ak32.CreateFileW(path, _FILE_READ_ATTRIBUTES, _FILE_SHARE_ALL, None, _OPEN_EXISTING, 0, None)
    if h == _INVALID_HANDLE:
        return False
    _ak32.CloseHandle(h)
    return True


# ---------------------------------------------------------------- 目录快照
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)


# ---------------------------------------------------------------- 内存观测
# 日志里记「常驻 / 峰值」内存，往后判断某次改动到底省没省下来，不用再猜。
class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _init_mem_probe():
    try:
        _k32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p,
                                               ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
                                               ctypes.c_ulong]
        psapi.GetProcessMemoryInfo.restype = ctypes.c_int
        return psapi.GetProcessMemoryInfo
    except Exception:
        return None


_mem_probe = _init_mem_probe()


def mem_report():
    """返回「常驻 128.0MB · 峰值 350.2MB」这样的字符串，拿不到就返回空串。"""
    if _mem_probe is None:
        return ""
    try:
        c = _PROCESS_MEMORY_COUNTERS()
        c.cb = ctypes.sizeof(c)
        if not _mem_probe(_k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
            return ""
        return "常驻 %.1fMB · 峰值 %.1fMB" % (c.PagefileUsage / 1048576.0,
                                            c.PeakPagefileUsage / 1048576.0)
    except Exception:
        return ""


class _FILE_ATTR_DATA(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", wintypes.DWORD),
        ("ftCreationTime", wintypes.FILETIME),
        ("ftLastAccessTime", wintypes.FILETIME),
        ("ftLastWriteTime", wintypes.FILETIME),
        ("dwVolumeSerialNumber", wintypes.DWORD),
        ("nFileSizeHigh", wintypes.DWORD),
        ("nFileSizeLow", wintypes.DWORD),
        ("nNumberOfLinks", wintypes.DWORD),
        ("nFileIndexHigh", wintypes.DWORD),
        ("nFileIndexLow", wintypes.DWORD),
    ]


_gfa = _k32.GetFileAttributesExW
_gfa.argtypes = [wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(_FILE_ATTR_DATA)]
_gfa.restype = wintypes.BOOL

_EPOCH_DIFF = 116444736000000000   # 1601-01-01 → 1970-01-01，单位 100ns


def dir_mtime_ns(d):
    """目录最后修改时间（纳秒）。比 os.stat 快约 4 倍：不打开句柄。"""
    fd = _FILE_ATTR_DATA()
    if _gfa(d, 0, ctypes.byref(fd)):
        ft = (fd.ftLastWriteTime.dwHighDateTime << 32) | fd.ftLastWriteTime.dwLowDateTime
        if ft:
            return (ft - _EPOCH_DIFF) * 100
    try:
        return os.stat(d).st_mtime_ns
    except OSError:
        return None


def load_dir_snapshot():
    """读取上次索引时每个目录的 mtime（目录内增删文件会改变它）。"""
    m = {}
    try:
        with open(DIRS_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\n")
                if not line:
                    continue
                mt, sep, d = line.partition("\t")
                if not sep or not d:
                    continue
                try:
                    m[d] = int(mt)
                except ValueError:
                    pass
    except Exception:
        pass
    return m


def save_dir_snapshot(mtimes):
    tmp = DIRS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8", buffering=1 << 20) as f:
        for d, mt in mtimes.items():
            f.write("%d\t%s\n" % (mt, d))
    os.replace(tmp, DIRS_FILE)


def iter_prev_paths():
    """逐行读上一次的索引（流式）。

    旧版是一次 read() 整个 97MB、decode 成字符串（内存里再翻一份约 190MB）、
    再 split 成 87 万个字符串；增量重建时这段临时内存是峰值的主要来源之一。
    这里改成按行 yield，边读边分组，内存占用只有按目录分组的那一份。
    """
    try:
        with open(INDEX_FILE, "r", encoding="utf-8", errors="replace", buffering=1 << 20) as f:
            for line in f:
                if line.endswith("\n"):
                    line = line[:-1]
                if line:
                    yield line
    except Exception:
        return


def write_index(paths, tmp):
    """分块写索引。

    "\\n".join(全部路径) 会先造一个约 190MB 的字符串、再编码出 97MB 的 bytes，
    重建峰值里最大的一块就在这儿；按 4096 行一批写，临时对象只有几百 KB。
    """
    chunk = []
    with open(tmp, "wb", buffering=1 << 20) as out:
        for p in paths:
            chunk.append(p)
            if len(chunk) >= 4096:
                out.write(("\n".join(chunk) + "\n").encode("utf-8", "replace"))
                chunk.clear()
        if chunk:
            out.write(("\n".join(chunk) + "\n").encode("utf-8", "replace"))


# ---------------------------------------------------------------- 可见表缓存
# 「隐藏日志/缓存文件」用的是一整遍正则（97MB 文本约 3.5 秒）。
# 以前每次启动都要重算一遍，页面第一次浏览、类型占比都得等它。
# 现在算一次就写进 vis.bin，索引没变下次启动直接读（3MB 上下，毫秒级）。
_VIS_MAGIC = b"FFVIS1\n"


def _index_stamp():
    try:
        st = os.stat(INDEX_FILE)
        return st.st_size, st.st_mtime_ns
    except OSError:
        return 0, 0


def load_vis_sidecar(count):
    """读可见表缓存；索引大小/时间/条数任何一个对不上就当没缓存。"""
    if not count:
        return None
    try:
        size, mtime = _index_stamp()
        with open(VIS_FILE, "rb") as f:
            if f.read(len(_VIS_MAGIC)) != _VIS_MAGIC:
                return None
            head = f.readline().split()
            if len(head) != 4:
                return None
            nvis, nlines, csize, cmtime = (int(x) for x in head)
            if nlines != count or csize != size or cmtime != mtime:
                return None
            if nvis > count:
                return None
            raw = f.read()
        if len(raw) != nvis * 4:
            return None
        arr = array("I")
        arr.frombytes(raw)
        return arr
    except Exception:
        return None


def save_vis_sidecar(arr, count):
    try:
        if not len(arr):
            return
        size, mtime = _index_stamp()
        tmp = VIS_FILE + ".tmp"
        with open(tmp, "wb") as f:
            f.write(_VIS_MAGIC)
            f.write(("%d %d %d %d\n" % (len(arr), count, size, mtime)).encode("ascii"))
            f.write(arr.tobytes())
        os.replace(tmp, VIS_FILE)
    except Exception:
        pass


def drop_vis_sidecar():
    """索引重建后旧缓存作废，直接删掉，别等下次启动再发现对不上。"""
    try:
        if os.path.exists(VIS_FILE):
            os.remove(VIS_FILE)
    except Exception:
        pass


def scan_one(d):
    """读取单个目录（不递归），返回 (mtime, 文件列表, 子目录列表)。"""
    files = []
    subs = []
    mt = None
    try:
        with os.scandir(d) as it:
            mt = dir_mtime_ns(d)
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if e.name.lower() in SKIP_DIRS:
                            continue
                        subs.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        files.append(e.path)
                except OSError:
                    pass
    except OSError:
        return 0, [], []
    return (mt or 0), files, subs


# ---------------------------------------------------------------- 索引状态
class Snapshot(object):
    """一代索引的只读视图。

    索引载入后 data / offsets 就不再改动；可见表、分类表、可读性缓存
    全部挂在这一代上。重建索引时整体换掉，旧的那一份随之释放。
    """
    __slots__ = ("data", "offsets", "count", "vis", "kinds", "open_flags", "stats", "gen")

    def __init__(self, data=b"", offsets=None, gen=0):
        self.data = data
        self.offsets = offsets if offsets is not None else array("I")
        self.count = len(self.offsets)
        self.vis = None
        self.kinds = {}
        self.open_flags = bytearray(self.count)   # 0 未探测 / 1 能打开 / 2 打不开
        self.stats = None
        self.gen = gen

    def line_no(self, off):
        """字节偏移 → 行号。offsets 有序，二分即可。"""
        return bisect.bisect_right(self.offsets, off) - 1

    def openable(self, line_no, path):
        """同一个文件只探测一次。

        结果按行号存成一字节：87 万行也只要 0.9MB。旧版按完整路径存字典、
        上限 40 万条，那是几十 MB，而且重建索引后还会留着过期的判断。
        """
        f = self.open_flags[line_no]
        if f:
            return f == 1
        try:
            ok = probe_openable(path)
        except Exception:
            ok = True
        if 0 <= line_no < self.count:
            self.open_flags[line_no] = 1 if ok else 2
        return ok


class State(object):
    def __init__(self):
        self.lock = threading.Lock()
        self.snap = Snapshot()
        self._gen = 0
        self.building = False
        self.scanned = 0
        self.started = 0.0
        self.duration = 0.0
        self.error = ""
        self.mode = "idle"
        self.phase = "idle"
        self.checked = 0
        self.cfg = load_config()
        self.should_exit = False

    # 下面几个是给状态接口 / 日志用的只读别名，都指向当前这一代索引
    @property
    def data(self):
        return self.snap.data

    @property
    def offsets(self):
        return self.snap.offsets

    @property
    def count(self):
        return self.snap.count

    @property
    def vis(self):
        return self.snap.vis

    @property
    def kind_cache(self):
        return self.snap.kinds

    # ---------- 索引读写 ----------
    def load_index(self):
        try:
            with open(INDEX_FILE, "rb") as f:
                data = f.read()
        except Exception:
            data = b""

        offsets = array("I")
        pos = 0
        ln = len(data)
        while pos < ln:
            offsets.append(pos)
            nl = data.find(b"\n", pos)
            if nl < 0:
                break
            pos = nl + 1

        snap = Snapshot(data, offsets, self._gen + 1)
        snap.vis = load_vis_sidecar(snap.count)      # 索引没变就直接读缓存，省 3.5 秒
        with self.lock:
            self._gen = snap.gen
            self.snap = snap
        return snap.count

    def scan_full(self, roots):
        paths = []
        mtimes = {}
        dirs_done = 0
        for root in roots:
            root = os.path.abspath(root)
            if not os.path.isdir(root):
                continue
            stack = [root]
            while stack:
                d = stack.pop()
                mt, files, subs = scan_one(d)
                mtimes[d] = mt
                if files:
                    paths.extend(files)
                if subs:
                    stack.extend(subs)
                dirs_done += 1
                if dirs_done % 200 == 0:
                    self.scanned = len(paths)
        self.scanned = len(paths)
        return paths, mtimes

    def scan_incremental(self, roots, old_paths, known):
        """只重扫 mtime 变化过的目录；未变目录直接复用旧索引里的文件。"""
        by_dir = {}
        for p in old_paths:
            i = p.rfind("\\")
            d = p[:i] if i > 0 else p
            lst = by_dir.get(d)
            if lst is None:
                by_dir[d] = [p]
            else:
                lst.append(p)

        prefixes = [r.rstrip("\\").lower() for r in roots]

        def under_roots(d):
            dl = d.lower()
            for pre in prefixes:
                if dl == pre or dl.startswith(pre + "\\"):
                    return True
            return False

        out = []
        mtimes = {}
        to_scan = []
        queued = set()
        checked = 0
        self.phase = "check"

        for d, mt in known.items():
            if not under_roots(d):
                continue
            cur = dir_mtime_ns(d)
            if cur is None:
                continue                      # 目录已被删除
            if cur == mt:
                files = by_dir.get(d)
                if files:
                    out.extend(files)         # 没变，直接复用
                mtimes[d] = mt
            else:
                to_scan.append(d)             # 变了，整目录重扫
                queued.add(d)
            checked += 1
            if checked % 2000 == 0:
                self.checked = checked

        for r in roots:
            r = os.path.abspath(r)
            if r not in known and os.path.isdir(r) and r not in queued:
                to_scan.append(r)
                queued.add(r)

        done = 0
        self.checked = checked
        self.phase = "scan"
        while to_scan:
            d = to_scan.pop()
            queued.discard(d)
            mt, files, subs = scan_one(d)
            mtimes[d] = mt
            if files:
                out.extend(files)
            for s in subs:
                if s in mtimes or s in queued:
                    continue
                to_scan.append(s)
                queued.add(s)
            done += 1
            if done % 200 == 0:
                self.scanned = len(out)
        self.scanned = len(out)
        return out, mtimes

    def build(self, roots, mode="incremental"):
        tmp = INDEX_FILE + ".tmp"
        start = time.time()
        self.scanned = 0
        try:
            os.makedirs(APP_DIR, exist_ok=True)
            use_full = (mode == "full") or (not os.path.exists(DIRS_FILE)) or (not os.path.exists(INDEX_FILE))
            if use_full:
                self.mode = "full"
                self.phase = "scan"
                paths, mtimes = self.scan_full(roots)
            else:
                self.mode = "incremental"
                known = load_dir_snapshot()
                paths, mtimes = self.scan_incremental(roots, iter_prev_paths(), known)
                known = None

            self.phase = "sort"
            paths.sort()                      # 根目录 → 目录 → 子目录 → 文件名
            self.phase = "stats"
            save_stats(make_stats(paths, len(roots)))
            self.phase = "write"
            write_index(paths, tmp)           # 分块写，不再一次性拼 190MB 的大字符串
            paths = None
            os.replace(tmp, INDEX_FILE)
            drop_vis_sidecar()                # 索引变了，可见表缓存作废
            save_dir_snapshot(mtimes)
            dir_count = len(mtimes or ())
            mtimes = None
            self.load_index()
            self.phase = "idle"
            self.error = ""
            self.cfg["lastBuild"] = time.strftime("%Y-%m-%d")
            save_config(self.cfg)
            log("索引重建成功：模式=%s 文件数=%d 目录数=%d 耗时=%.1fs，%s"
                % (self.mode, self.count, dir_count, time.time() - start, mem_report()))
            # 重建后后台预热可见表与统计，避免下一次打开页面卡几秒
            threading.Thread(target=lambda: (self.visible_offsets(), self.get_stats()),
                             daemon=True).start()
        except Exception as ex:
            self.error = str(ex)
            log_exc("重建索引失败（模式=%s 根目录=%s）" % (self.mode, ",".join(roots or [])))
        finally:
            self.duration = time.time() - start
            if self.error:
                log("索引任务结束但未成功：耗时=%.1fs 错误=%s" % (self.duration, self.error), "WARN")
            self.building = False

    def start_build(self, roots=None, mode="incremental"):
        if self.building:
            log("忽略重建请求：已有任务在跑（当前阶段=%s）" % self.phase, "WARN")
            return False
        roots = roots or list(self.cfg["roots"])
        self.building = True
        self.scanned = 0
        self.checked = 0
        self.phase = "check" if mode == "incremental" else "scan"
        self.started = time.time()
        self.error = ""
        self.mode = mode
        log("开始重建索引：模式=%s 根目录=%s" % (mode, ",".join(roots)))
        t = threading.Thread(target=self.build, args=(roots, mode), name="indexer")
        t.daemon = True
        t.start()
        return True

    # ---------- 行读取 ----------
    def line_at(self, snap, i):
        offs = snap.offsets
        s = offs[i]
        e = offs[i + 1] - 1 if i + 1 < len(offs) else len(snap.data)
        return snap.data[s:e]

    @staticmethod
    def suffix_of(data, s, e):
        dot = data.rfind(b".", s, e)
        if dot <= s:
            return ""
        if dot < data.rfind(b"\\", s, e):
            return ""
        return data[dot:e].decode("utf-8", "replace").lower()

    @staticmethod
    def make_item(line):
        full = line.decode("utf-8", "replace")
        cut = full.rfind("\\")
        if cut > 0:
            folder = full[:cut]
            name = full[cut + 1:]
        else:
            folder = full
            name = full
        dot = name.rfind(".")
        return {
            "path": full,
            "name": name,
            "dir": folder,
            "ext": name[dot:].lower() if dot > 0 else "",
        }

    def reset_caches(self):
        """设置变化后，丢掉按设置算出来的缓存。"""
        snap = self.snap
        snap.vis = None
        snap.kinds.clear()
        snap.stats = None

    # ---------- 可见表 ----------
    def _visible(self, snap):
        """索引里去掉日志/缓存后的偏移表，浏览与统计都基于它。"""
        if not self.cfg.get("hideNoise", True):
            return snap.offsets
        if snap.vis is not None:
            return snap.vis
        with self.lock:
            if snap.vis is not None:
                return snap.vis
            if snap is not self.snap:         # 算的过程中换代了，别写进旧的一代
                return snap.offsets
            data = snap.data
            arr = array("I")
            append = arr.append
            for s in snap.offsets:
                e = data.find(b"\n", s)
                if e < 0:
                    e = len(data)
                if not is_noise(data[s:e]):
                    append(s)
            snap.vis = arr
        save_vis_sidecar(arr, snap.count)     # 下次启动直接读，省掉这 3.5 秒
        return arr

    def visible_offsets(self):
        return self._visible(self.snap)

    def _kind_offsets(self, snap, kind):
        base = self._visible(snap)
        if kind in ("", "all"):
            return base
        cached = snap.kinds.get(kind)
        if cached is not None:
            return cached
        allowed = GROUPS.get(kind)
        other = kind == "other"
        if (not allowed and not other) or snap is not self.snap:
            return base
        data = snap.data
        ln = len(data)
        n = len(base)
        arr = array("I")
        append = arr.append
        for i in range(n):
            s = base[i]
            # 行尾一定要按 \n 现找：拿「下一条可见记录」当行尾会把后面
            # 被隐藏的行也算进来，取到别人的扩展名
            e = data.find(b"\n", s)
            if e < 0:
                e = ln
            dot = data.rfind(b".", s, e)
            if dot <= s or dot < data.rfind(b"\\", s, e):
                # 没有扩展名的一律算「其他」（文件夹、无后缀的可执行配置）
                if other:
                    append(s)
                continue
            ext = data[dot:e].decode("utf-8", "replace").lower()
            if other:
                if ext in EXT_KIND:
                    continue
            elif ext not in allowed:
                continue
            append(s)
        snap.kinds[kind] = arr
        return arr

    def kind_offsets(self, kind):
        return self._kind_offsets(self.snap, kind)

    # ---------- 类型占比 ----------
    def get_stats(self):
        snap = self.snap
        if snap.stats is not None:
            return snap.stats
        offs = self._visible(snap)             # 统计只看「看得到」的文件
        data = snap.data
        total = len(offs)
        all_count = snap.count
        st = load_stats()
        # v=2：扩展名按真实行尾取（1.1.0 修掉的老 bug），旧缓存直接不用
        if st and st.get("v") == 2 and st.get("total") == total and st.get("indexTotal") == all_count:
            snap.stats = st
            return st

        kinds = dict((k, 0) for k in KIND_ORDER)
        ln = len(data)
        n = len(offs)
        for i in range(n):
            s = offs[i]
            e = data.find(b"\n", s)
            if e < 0:
                e = ln
            dot = data.rfind(b".", s, e)
            if dot > s and dot > data.rfind(b"\\", s, e):
                kinds[EXT_KIND.get(data[dot:e].decode("utf-8", "replace").lower(), "other")] += 1
            else:
                kinds["other"] += 1
        st = {"total": total, "kinds": kinds, "roots": len(self.cfg["roots"]), "built": "",
              "indexTotal": all_count, "v": 2,
              "noiseHidden": all_count - total if total != all_count else 0}
        try:
            st["built"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(INDEX_FILE)))
        except Exception:
            pass
        snap.stats = st
        save_stats(st)
        return st

    # ---------- 浏览（无关键字） ----------
    def browse(self, kind, offset, limit):
        snap = self.snap
        arr = self._kind_offsets(snap, kind)
        data = snap.data
        total = len(arr)
        hide = self.cfg.get("hideBlocked", True)
        items = []
        i = offset
        ln = len(data)
        budget = limit * 6 if hide else limit
        checked = 0
        t0 = time.perf_counter()
        while i < total and len(items) < limit and budget > 0:
            s = arr[i]
            e = data.find(b"\n", s)
            if e < 0:
                e = ln
            i += 1
            budget -= 1
            it = self.make_item(data[s:e])
            if hide:
                checked += 1
                if not snap.openable(snap.line_no(s), it["path"]):
                    continue                  # 打不开的文件不进列表，但仍在索引里
            items.append(it)
            # 遇到个别慢盘/被杀软扫的文件时，不让整页卡住：先给已凑到的
            if time.perf_counter() - t0 > 0.7:
                break
        return items, total, i, checked - len(items)

    # ---------- 搜索 ----------
    def search(self, query, limit=1500, kind="all"):
        snap = self.snap
        data = snap.data
        empty = ([], 0, False)
        if not data or not query.strip():
            return empty
        terms = [t for t in re.split(r"\s+", query.strip()) if t]
        if not terms:
            return empty
        try:
            pats = [compile_term(t) for t in terms]
        except re.error:
            return empty

        p0 = pats[0]
        rest = pats[1:]
        allowed = GROUPS.get(kind) if kind not in ("", "all", "other") else None
        exclude_known = kind == "other"
        hide_blocked = self.cfg.get("hideBlocked", True)
        hide_noise = self.cfg.get("hideNoise", True)

        # 1) 先扫出所有命中行，这一步不做可读性探测。
        #    1.1.0 是边扫边探测，探测次数有上限，而索引按路径排序：
        #    上限耗尽时还没走到用户目录，就会漏掉确实存在的文件
        #    （搜「TO DO LIST.txt」返回 0 就是这么来的）。整库扫一遍
        #    大约 0.03~1 秒，先扫完再按优先级探测才不会有假阴性。
        t0 = time.perf_counter()
        n = len(data)
        cap = max(limit, 4000)
        cand = []
        truncated = False
        pos = 0

        while pos < n:
            m = p0.search(data, pos)
            if not m:
                break
            start = m.start()
            s = data.rfind(b"\n", 0, start) + 1
            e = data.find(b"\n", start)
            if e < 0:
                e = n
            pos = e + 1                       # 一行只算一次，不用再拿 set 去重
            line = data[s:e]
            if rest:
                ok = True
                for p in rest:
                    if not p.search(line):
                        ok = False
                        break
                if not ok:
                    continue
            if allowed is not None or exclude_known:
                suf = self.suffix_of(data, s, e)
                if exclude_known:
                    if suf in EXT_KIND:
                        continue
                elif suf not in allowed:
                    continue
            if hide_noise and is_noise(line):
                continue
            cand.append(s)
            if len(cand) >= cap:
                truncated = True
                break

        total = len(cand)
        if not cand:
            return [], 0, truncated

        # 2) 排序：文件名含全部关键字的排前面，整个名字就对的更前；
        #    然后用户目录优先、路径浅的优先，最后按路径排（稳定）。
        #    1.1.0 完全按索引顺序，Recent 快捷方式和程序目录会压在
        #    自己的文件前面。
        q_low = query.strip().lower()
        q_terms = [t.lower() for t in terms]
        hints = SYS_HINTS

        def rank(off):
            end = data.find(b"\n", off)
            low = data[off:end].decode("utf-8", "replace").lower()
            name = low[low.rfind("\\") + 1:]
            in_name = all(t in name for t in q_terms)
            stem = name.rsplit(".", 1)[0] if "." in name else name
            exact = 1 if q_low not in (name, stem) else 0
            sys_dir = 1 if any(h in low for h in hints) else 0
            return (0 if in_name else 1, exact, sys_dir, low.count("\\"), low)

        cand.sort(key=rank)

        # 3) 按排好的顺序探测可读性并出结果。
        items = []
        tested = 0
        deadline = t0 + 3.0
        for off in cand:
            if len(items) >= limit:
                truncated = True
                break
            line = data[off:data.find(b"\n", off)]
            if hide_blocked:
                if tested >= 4000 or time.perf_counter() > deadline:
                    truncated = True
                    break
                tested += 1
                if not snap.openable(snap.line_no(off), line.decode("utf-8", "replace")):
                    continue
            items.append(self.make_item(line))
        return items, total, truncated


STATE = State()


class Handler(SimpleHTTPRequestHandler):
    server_version = "FileFinder/1.1"

    def __init__(self, *args, **kwargs):
        kwargs["directory"] = WEB_DIR
        SimpleHTTPRequestHandler.__init__(self, *args, **kwargs)

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        try:
            return self._do_GET()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            log_exc("处理请求失败 GET %s" % self.path)
            try:
                return self._json({"ok": False, "error": "服务内部错误"}, 500)
            except Exception:
                return

    def _do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        def one(name, default=""):
            return (qs.get(name) or [default])[0]

        if path == "/api/status":
            st = STATE
            return self._json({
                "app": "filefinder",
                "version": VERSION,
                "logFile": _log_path(),
                "building": st.building,
                "scanned": st.scanned,
                "count": st.count,
                "elapsed": round((time.time() - st.started) if st.building else st.duration, 1),
                "indexed": st.count > 0,
                "error": st.error,
                "mode": st.mode,
                "phase": st.phase,
                "checked": st.checked,
                "lastBuild": st.cfg.get("lastBuild", ""),
                "roots": st.cfg["roots"],
                "auto": st.cfg["auto"],
                "hideBlocked": st.cfg.get("hideBlocked", True),
                "hideNoise": st.cfg.get("hideNoise", True),
                "visible": len(st.vis) if st.vis is not None else st.count,
                "indexFile": INDEX_FILE,
                "mem": mem_report(),
            })

        if path == "/api/open-log":
            try:
                os.makedirs(LOG_HOME, exist_ok=True)
                target = _log_path()
                if os.path.exists(target):
                    subprocess.Popen('explorer.exe /select,"%s"' % target)
                else:
                    os.startfile(LOG_HOME)
                log("打开日志位置：%s" % target)
                return self._json({"ok": True, "logFile": target})
            except Exception as ex:
                return self._json({"ok": False, "error": str(ex)}, 500)

        if path == "/api/search":
            q = one("q")
            kind = one("kind", "all")
            try:
                limit = max(1, min(3000, int(one("limit", "1500"))))
            except ValueError:
                limit = 1500
            t0 = time.time()
            items, total, truncated = STATE.search(q, limit, kind)
            return self._json({
                "items": items, "total": total, "truncated": truncated,
                "ms": int((time.time() - t0) * 1000),
            })

        if path == "/api/browse":
            kind = one("kind", "all")
            try:
                offset = max(0, int(one("offset", "0")))
                limit = max(1, min(1000, int(one("limit", "200"))))
            except ValueError:
                offset, limit = 0, 200
            t0 = time.time()
            items, total, nxt, hidden = STATE.browse(kind, offset, limit)
            return self._json({
                "items": items, "total": total, "offset": offset, "next": nxt,
                "hidden": hidden,
                "ms": int((time.time() - t0) * 1000),
            })

        if path == "/api/stats":
            return self._json(STATE.get_stats())

        if path == "/api/roots":
            roots = []
            try:
                mask = ctypes.windll.kernel32.GetLogicalDrives()
                for i in range(26):
                    if mask & (1 << i):
                        drive = chr(65 + i) + ":\\"
                        if ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive)) == 3:
                            roots.append(drive)
            except Exception:
                pass
            return self._json({"drives": roots, "roots": STATE.cfg["roots"], "auto": STATE.cfg["auto"],
                               "hideBlocked": STATE.cfg.get("hideBlocked", True),
                               "hideNoise": STATE.cfg.get("hideNoise", True)})

        if path in ("/", ""):
            self.path = "/index.html"

        return SimpleHTTPRequestHandler.do_GET(self)

    def do_POST(self):
        try:
            return self._do_POST()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            log_exc("处理请求失败 POST %s" % self.path)
            try:
                return self._json({"ok": False, "error": "服务内部错误"}, 500)
            except Exception:
                return

    def _do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._body()

        if path == "/api/rebuild":
            mode = str(body.get("mode") or "incremental").lower()
            if mode not in ("incremental", "full"):
                mode = "incremental"
            log("界面请求刷新索引：模式=%s" % mode)
            started = STATE.start_build(mode=mode)
            return self._json({"ok": True, "started": started, "mode": mode})

        if path == "/api/roots":
            roots = [r for r in (body.get("roots") or []) if isinstance(r, str) and r.strip()]
            if not roots:
                return self._json({"ok": False, "error": "至少要保留一个索引位置"}, 400)
            STATE.cfg["roots"] = roots
            STATE.cfg["auto"] = bool(body.get("auto", True))
            STATE.cfg["hideBlocked"] = bool(body.get("hideBlocked", True))
            STATE.cfg["hideNoise"] = bool(body.get("hideNoise", True))
            STATE.reset_caches()
            save_config(STATE.cfg)
            log("索引位置已更新：%s（自动刷新=%s 隐藏打不开=%s 隐藏日志缓存=%s）"
                % (", ".join(roots), STATE.cfg["auto"], STATE.cfg["hideBlocked"], STATE.cfg["hideNoise"]))
            if body.get("rebuild", True):
                STATE.start_build(roots, mode="incremental")
            return self._json({"ok": True})

        if path == "/api/reveal":
            target = body.get("path") or ""
            if not os.path.exists(target):
                log("定位失败（文件已不存在）：%s" % target, "WARN")
                return self._json({"ok": False, "error": "文件不存在，索引可能过期，建议重建索引"}, 404)
            try:
                r = reveal_in_explorer(target)
                log("定位文件：%s（复用窗口=%s）" % (target, r.get("reused")))
                return self._json(r)
            except Exception as ex:
                log_exc("定位文件失败：%s" % target)
                return self._json({"ok": False, "error": str(ex)}, 500)

        if path == "/api/open":
            target = body.get("path") or ""
            if not os.path.exists(target):
                log("打开失败（文件已不存在）：%s" % target, "WARN")
                return self._json({"ok": False, "error": "文件不存在，索引可能过期"}, 404)
            try:
                os.startfile(target)
                log("用默认程序打开：%s" % target)
                return self._json({"ok": True})
            except Exception as ex:
                log_exc("打开文件失败：%s" % target)
                return self._json({"ok": False, "error": str(ex)}, 500)

        if path == "/api/quit":
            log("界面点击了「退出」，服务即将关闭")
            threading.Timer(0.4, lambda: os._exit(0)).start()
            return self._json({"ok": True})

        return self._json({"ok": False, "error": "not found"}, 404)


RUNNING_PORTS = range(DEFAULT_PORT, DEFAULT_PORT + 10)


def running_port():
    """已有实例监听在哪个端口（8765~8774）；没有则返回 0。

    先用 50ms 的 socket 连接探一下端口活没活，再对活着的端口查 /api/status：
    这台机器上连一个没人监听的本地端口会一直等到超时（不是立刻 refused），
    直接 urlopen 十次就是 4 秒起步，所以不能上来就发 HTTP。
    """
    import json as _json
    import socket
    import urllib.request
    for p in RUNNING_PORTS:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.05)
        try:
            s.connect(("127.0.0.1", p))
        except OSError:
            s.close()
            continue
        s.close()
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/api/status" % p, timeout=1.0) as r:
                data = _json.loads(r.read().decode("utf-8"))
            if data.get("app") == "filefinder":
                return p
        except Exception:
            continue
    return 0


def already_running():
    """本程序是否已在运行（按端口查，慢一点，只给网页兜底模式用）。"""
    return running_port() != 0


_MUTEX = None
MUTEX_NAME = "Local\\FileFinder.SingleInstance"


def single_instance():
    """占一个命名互斥体；True = 本进程是第一个实例。

    比端口探测快得多（这台机器连没人监听的本地端口要等超时），
    第二个实例拿到的句柄会带 ERROR_ALREADY_EXISTS，立刻就知道有人在跑。
    """
    global _MUTEX
    if _MUTEX is not None:
        return True
    try:
        k32 = ctypes.windll.kernel32
        _MUTEX = k32.CreateMutexW(None, False, MUTEX_NAME)
        return k32.GetLastError() != 183      # ERROR_ALREADY_EXISTS
    except Exception:
        return True                            # 拿不到互斥体就当自己是第一个，别把程序卡死


def prepare():
    """建服务、载索引、判断要不要建库。桌面版和网页版共用这一段。

    返回 (httpd, port)：
      - 已有实例在运行 → (None, 0)，由调用方去唤起已有实例
      - 端口全被占用   → (None, -1)
    """
    clean_old_logs()
    slim_log()
    log_startup("启动")

    if not single_instance():
        log("已有实例在运行，本次启动不新开服务", "INFO")
        return None, 0

    port = DEFAULT_PORT
    httpd = None
    for p in range(DEFAULT_PORT, DEFAULT_PORT + 10):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            port = p
            break
        except OSError:
            continue
    if httpd is None:
        log("绑定端口失败：%d~%d 全部被占用，程序退出" % (DEFAULT_PORT, DEFAULT_PORT + 9), "ERROR")
        return None, -1
    log("服务已监听 127.0.0.1:%d" % port)

    STATE.load_index()
    log("索引载入完成：%d 条（%.1f MB），可见表%s，%s"
        % (STATE.count, len(STATE.data) / 1048576.0,
           "来自缓存" if STATE.vis is not None else "待计算", mem_report()))
    # 后台预热：把「可见文件表 + 类型占比」先算好，页面打开时不用等
    threading.Thread(target=lambda: (STATE.visible_offsets(), STATE.get_stats()), daemon=True).start()

    today = time.strftime("%Y-%m-%d")
    last = str(STATE.cfg.get("lastBuild", "") or "")
    if STATE.count == 0:
        log("索引为空，直接全量建库")
        STATE.start_build(mode="full")            # 没有索引，全量建库
    elif STATE.cfg.get("auto", True) and last != today:
        log("距上次建库（%s）已跨天，自动增量刷新" % (last or "未知"))
        STATE.start_build(mode="incremental")     # 每天首次启动增量刷新一次
    else:
        log("索引为今日最新（%s），跳过自动刷新" % (last or today))

    return httpd, port


def serve_forever(httpd):
    """服务主循环：桌面版把它放到后台线程里跑。"""
    httpd.serve_forever()


def main():
    """没有 GUI 时的兜底入口：仍然拉起默认浏览器。"""
    httpd, port = prepare()
    if httpd is None:
        if port == 0:
            p = running_port() or DEFAULT_PORT
            log("已有实例在运行，已唤起浏览器，本次启动不新开服务", "INFO")
            webbrowser.open("http://127.0.0.1:%d/" % p)
        return

    url = "http://127.0.0.1:%d/" % port
    print("文件快找 服务已启动：" + url)
    print("索引文件：" + INDEX_FILE)
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        serve_forever(httpd)
    except KeyboardInterrupt:
        log("收到 Ctrl+C，服务退出")
    except Exception:
        log_exc("服务主循环异常退出")
    finally:
        log("进程结束")


def bootstrap():
    """无控制台启动时（exe / pythonw）stdout 是 None，重定向到日志文件，避免 print 报错。"""
    try:
        os.makedirs(LOG_HOME, exist_ok=True)
        sys.stdout = open(_log_path(), "a", encoding="utf-8", buffering=1)
        sys.stderr = sys.stdout
    except Exception:
        try:
            sys.stdout = open(os.path.join(APP_DIR, "server.log"), "a", encoding="utf-8", buffering=1)
            sys.stderr = sys.stdout
        except Exception:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
            sys.stderr = sys.stdout


if __name__ == "__main__":
    if sys.stdout is None:
        bootstrap()
    main()