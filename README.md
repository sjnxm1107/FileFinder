# 文件快找 · FileFinder

给 Windows 用的本地文件检索工具。它把你几块硬盘上的文件名收进一张索引，之后输入关键字，
在几十毫秒里把文件找出来——不用逐层翻目录，不用等 Windows 搜索索引慢慢爬。

不联网、不上传、不装驱动、不写注册表，**单文件 exe，双击就能用**。

- 当前版本：**v2.2.2**（2026-12-04）
- 平台：Windows 10 / 11 x64
- 界面语言：中文

![文件快找界面](docs/images/ui-search.png)

*宣纸主题，搜「中东铁路」，命中 73 项，62 ms。*

---

## 它是什么

一个自用的小工具，做了三天，从"能搜到"一路改到"用着顺手"。核心只有两件事：

1. **索引**：启动时扫一遍你指定的目录，把路径按字典序写成 `index.txt`；之后靠目录修改时间做增量扫描，
   只重扫变过的目录。
2. **检索**：在索引上跑一次正则，先扫完整份索引再判可读性，按相关度排序后返回。

界面是一个单文件 HTML（CSS/JS 全内联），窗口用 pywebview + 系统自带 WebView2 承载。
窗口是自绘的：没有 Windows 原生标题栏和边框，标题栏、三个窗钮、1px 墨线外框、左侧书脊都由界面画。

## 特性

**检索**

- 空格分开的多个关键字要**同时**出现在同一行路径里，大小写不敏感
- 先扫完整份索引再出结果，不会因为探测预算在系统目录里耗光而漏掉后面的文件
- 排序：文件名含全部关键字 → 整个文件名（去扩展名）就是关键字的 → 不在系统目录里的
  （`\AppData\`、`\Program Files`、`\ProgramData\`、`\Windows\`、回收站、`Users\Public` 排后面）
  → 路径浅的 → 按路径
- 命中总数是真实命中数（上限 4000），不是"返回了几条"
- 类型筛选：文档 / 图片 / 视频 / 音频 / 代码 / 压缩包 / 其他，占比条可直接点选
- 日志、缓存这类噪音文件默认隐藏，可在设置里关掉

**窗口**

- 单文件 exe，双击开原生窗口；第二次双击不会起第二份，会把已开的窗口顶到最前
- 无边框自绘窗口：46px 自绘标题栏（方章「快」+ 版本牌 + 主题点 / 刷新 / 设置 + 三枚窗钮）
- 18px 圆角，用系统窗口区域（`SetWindowRgn`）真正裁掉四角，角外直接是桌面
- 拖动只认标题栏；贴边 8 个热区 + 右下角抓手可缩放，最小 860×600，中途按 Esc 放弃
- 最大化不盖任务栏（`MaximizedBounds` 取显示器工作区）
- 三套主题：宣纸 / 素白 / 墨夜，记在配置里，重开不闪白
- 查询超过 180ms 时，搜索框底部扫过一条 2px 墨线，放大镜明暗呼吸

**其他**

- 索引和配置放在 `%LOCALAPPDATA%\FileFinder\`，不污染程序目录
- 单个日志文件，超过 8MB 只保留最近 4000 行，永远不膨胀
- 关窗口 = 退出，进程和 8765 端口一起释放
- 只监听 `127.0.0.1`，局域网内其他机器访问不到

## 实测数据

同一台机器（华硕天选 6 Pro，Win11 26100 / AMD64 / 150% 缩放，Python 3.11.5），
索引 87.23 万条 / 97.4 MB，隐藏日志缓存后可见 80.17 万条：

| 项目 | 数值 |
| --- | --- |
| 单文件 exe | 16.9 MB（版本资源 2.2.2.0） |
| 常见关键字查询 | 30–60 ms |
| 极端情况（整库扫完才找到唯一一条） | 0.9 s |
| 索引载入后常驻 / 峰值内存 | 139.5 / 142.6 MB |
| 冷启动到窗口出现 | 1.66–2.24 s |
| 进程内到界面可交互 | 1.40 s |
| 增量刷新 | 11–15 s |

这些数字是那台机器上的实测值，换硬盘、换索引规模都会变。别把它当基准承诺。

## 下载与使用

到 [Releases](../../releases) 下载，三种都行：

- **`FileFinder-2.2.2-setup.exe`** —— 安装版：建开始菜单项和控制面板卸载项，推荐给一般用户
- **`FileFinder-v2.2.2.exe`** —— 单文件，下载后直接双击运行，不用解压
- **`FileFinder-v2.2.2-win64.zip`** —— 便携包，里面是同一个 exe，另加使用说明和 LICENSE

安装版默认装到 `%LOCALAPPDATA%\Programs\FileFinder`，不弹 UAC，没有管理员权限也能装。
卸载时会问一句要不要连索引数据一起删（默认保留）。

运行前注意：

- 需要 **Microsoft WebView2 Runtime**。Win11 和近两年的 Win10 自带；没有会弹提示并给微软官方下载页。
- 首次启动会扫一遍索引（87 万条约一两分钟），之后启动直接读。
- 想换扫描目录：设置（齿轮）→ 添加路径 → 保存并更新。

## 从源码运行

需要 Python 3.11+。

```bat
:: 网页版（改界面时最快）：静默起服务并打开浏览器
启动.vbs

:: 或者直接
py server.py
```

浏览器打开 <http://127.0.0.1:8765/>。`server.py` 只依赖 Python 标准库。

桌面版（和发布形态一致）：

```bat
py -m pip install -r requirements.txt
py desktop.py
```

## 打包成单文件 exe

```powershell
# 装好 PyInstaller 后，在仓库根目录：
powershell -ExecutionPolicy Bypass -File 打包.ps1
```

产物在 `dist\文件快找.exe`。脚本用 `--onefile --noconsole`，把 `web\` 一起塞进 exe，
并写入 `版本信息.txt` 里的版本资源。

## 打包安装程序

装 [Inno Setup 6](https://jrsoftware.org/isdl.php) 后，在仓库根目录：

```powershell
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer\文件快找.iss
```

产物在 `dist\FileFinder-2.2.2-setup.exe`（约 18.7 MB）。脚本是 `installer\文件快找.iss`：

- 默认装给当前用户（`%LOCALAPPDATA%\Programs\FileFinder`），**不弹 UAC**
- 开始菜单建「文件快找」文件夹，含程序本体和卸载入口；桌面图标是可选任务
- 注册标准卸载项，控制面板 / 设置里能看到「文件快找 2.2.2」
- 卸载时问一句要不要连 `%LOCALAPPDATA%\FileFinder\` 的索引一起删，默认保留

编译前要把简体中文语言文件放进 Inno 的 `Languages\` 目录（官方安装包只带英文等，
中文要单独下）：

```powershell
$dir = "$env:LOCALAPPDATA\Programs\Inno Setup 6\Languages"
Invoke-WebRequest "https://raw.githubusercontent.com/kira-96/Inno-Setup-Chinese-Simplified-Translation/main/ChineseSimplified.isl" -OutFile "$dir\ChineseSimplified.isl"
```

安装包里的 exe 取自 `dist\文件快找.exe`，所以要先跑一遍 `打包.ps1`。

## 目录结构

```
.
├─ server.py            后端：索引 / 检索 / 浏览 / 打开文件（也能单独跑成网页版）
├─ desktop.py           桌面版入口：无边框窗口 / 自绘窗钮 / 缩放 / 最大化
├─ web\
│  ├─ index.html        界面：CSS + JS 全内联，改这一个文件就能改样式和交互
│  ├─ favicon.ico
│  └─ apple-touch-icon.png
├─ icon.ico             exe 图标源文件（7 个尺寸，16–256）
├─ 版本信息.txt         打进 exe 的版本资源
├─ 打包.ps1             一键打包
├─ 启动.vbs             开发模式：不开黑框直接跑 server.py
├─ tools\
│  ├─ make_icon.py      把任意一张图转成 icon.ico / favicon.ico
│  └─ bench\            性能量具（常驻内存 / 检索耗时 / 重建峰值对比）
├─ installer\
│  └─ 文件快找.iss      Inno Setup 安装程序脚本（开始菜单 / 卸载项 / 中文向导）
├─ docs\
│  ├─ 开发说明.md       详细的开发与窗口机制说明
│  └─ 开发日志\         每个版本一篇：改了什么、为什么、前后数据
└─ requirements.txt
```

## 数据在哪

`%LOCALAPPDATA%\FileFinder\`：

| 文件 | 作用 |
| --- | --- |
| `index.txt` | 一行一个完整路径，根→目录→子目录天然排序 |
| `dirs.txt` | 目录修改时间快照，增量扫描用 |
| `vis.bin` | 「可见文件」偏移表缓存，索引没变时启动直接读 |
| `config.json` | 扫描根目录、是否自动刷新、是否隐藏噪音文件、窗口尺寸、主题 |
| `stats.json` | 类型占比缓存 |

想彻底重建：删掉这个文件夹，重新打开程序。

运行日志是 `文件快找.log`，在 exe 旁边。设置面板左下角的「运行日志」按钮会直接定位到它。

## 已知限制

- **只支持 Windows**。窗口部分大量用了 Win32 API（`SetWindowRgn`、`SetWindowPos`、DWM 属性）。
- 窗口圆角是二值裁剪，没有抗锯齿。150% 缩放下角边缘是 1px 阶梯，放大能看出来。
- 排序只看路径和文件名，**不看修改时间**。想找"最近改过的那个"还得自己看列表。
- 极常见的单字（`a`）命中 4000 条封顶，翻不到更后面的。
- 只在 150% 单屏、SSD 上测过；125% / 多显示器 / 机械盘没测。
- 索引是纯文本，几十万行的体量下重建峰值内存约 140MB。

## 开发日志

每个版本改了什么、为什么改、前后差多少，都在 [`docs/开发日志/`](docs/开发日志/) 里，
一个版本一篇。`00-说明.md` 有版本总表。

## 许可

MIT，见 [LICENSE](LICENSE)。
