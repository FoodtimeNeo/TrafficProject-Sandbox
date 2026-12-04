# TRANS_SANDBOX 依赖、配置与运行指南

> 本文档面向开源社区与首次部署用户，提供从零开始在 **Windows 10/11** 环境下完成依赖安装、参数配置、启动运行、流媒体对接、自动化验收及故障排查的完整指南。

---

## 目录

1. [硬件与系统要求](#1-硬件与系统要求)
2. [外部与语言依赖清单](#2-外部与语言依赖清单)
3. [首次部署与初始化流程](#3-首次部署与初始化流程)
4. [核心配置文件详解](#4-核心配置文件详解)
5. [启动、停止与运行模式](#5-启动停止与运行模式)
6. [下游检测系统接入示例](#6-下游检测系统接入示例)
7. [自动化测试与验收](#7-自动化测试与验收)
8. [常见问题排查 (FAQ)](#8-常见问题排查-faq)

---

## 1. 硬件与系统要求

`TRANS_SANDBOX` 会在单机同时渲染 **30 路独立 3D 监控视角** 并实时编码推送 **30 路 H.264 RTSP/WebRTC 视频流**，对 GPU 显存与 CPU 多核编码能力有一定要求：

| 资源项 | 最低运行配置（降载模式） | 推荐标准配置（30 路全开） |
| :--- | :--- | :--- |
| **操作系统** | Windows 10 64-bit (21H2+) | Windows 10 / 11 64-bit |
| **图形 API / 显卡** | 支持 Vulkan 1.3 的独立显卡（≥ 6 GB 显存） | NVIDIA RTX 3060 / 4060 Ti 及以上（≥ 8 GB 显存） |
| **处理器 (CPU)** | 6 核 12 线程 | 8 核 16 线程及以上（需并行运行 30 路 x264 编码） |
| **内存 (RAM)** | 16 GB | 32 GB（30 路全开稳态总占用约 3~5 GB，Godot 约 1.15 GB） |
| **磁盘空间** | 5 GB 可用空间 | 10 GB 可用空间（含 3D 资产、烘焙缓存与日志） |
| **PowerShell** | Windows PowerShell 5.1 / PowerShell 7+ | Windows PowerShell 5.1+ |

> **低配机器提示**：若显存或 CPU 核数有限，可在 `config/runtime_paths.json` 中降低 `stream.target_fps`（如 `15 → 6`）或缩小分辨率（如 `960×540`），参见 [第 4.1 节性能调优](#41-configruntime_pathsjson)。

---

## 2. 外部与语言依赖清单

### 2.1 外部独立软件（推荐独立安装，路径通过配置引用）

请前往各自官方渠道下载并解压到本地目录（路径**不要包含中文或空格**，示例以 `D:\Tools\` 或 `D:\` 根目录为例）：

| 软件 | 推荐版本 | 用途 | 官方下载渠道 |
| :--- | :--- | :--- | :--- |
| **Godot Engine** | `4.7.2-stable` (Standard 非 .NET 版) | Layer 1：Vulkan Forward+ 3D 写实交通沙盘渲染与微观仿真 | https://godotengine.org/download/windows/ |
| **MediaMTX** | `v1.22.1` 及以上 | Layer 3：30 路 RTSP / WebRTC WHEP / LL-HLS 媒体转发服务器 | https://github.com/bluenviron/mediamtx/releases |
| **FFmpeg** | Full Build（含 `ffmpeg.exe` 与 `ffprobe.exe`） | Layer 3：接收 Godot 帧总线并并行编码推送 30 路 H.264 RTSP 流 | https://www.gyan.dev/ffmpeg/builds/ |

### 2.2 运行时语言环境

| 运行时 | 推荐版本 | 用途 | 官方下载渠道 |
| :--- | :--- | :--- | :--- |
| **Python** | `3.11` ~ `3.13`（测试基准 `3.13.9`） | Layer 2：FastAPI 控制后端、30 路推流网关、路网/纹理生成与测试 | https://www.python.org/downloads/ |
| **Node.js & npm** | `Node 20 LTS` / `22 LTS`（测试基准 `v22.21.0`） | Layer 4：React + TypeScript + Vite Web 指挥控制台 | https://nodejs.org/ |

### 2.3 Python 依赖包（[`backend/requirements.txt`](../backend/requirements.txt)）

| 包名 | 最低版本 | 用途 |
| :--- | :--- | :--- |
| `fastapi` | `>=0.115.0` | 控制面 REST API 与 WebSocket 网关 |
| `uvicorn[standard]` | `>=0.32.0` | ASGI 高性能异步 Web 服务（含 `websockets` 支持） |
| `websockets` | `>=13.1` | Godot 3D 沙盘与 Web 控制台实时双向通信 |
| `pydantic` | `>=2.9.0` | 请求参数强类型校验 |
| `httpx` | `>=0.27.2` | 异步 HTTP 客户端与自动化测试支持 |
| `pillow` | `>=10.4.0` | 程序化道路标线/标志牌贴图生成与快照 JPEG 编码 |
| `numpy` | `>=2.1.0` | 路网蓝图绘图、图像亮度校验与像素处理 |
| `pyyaml` | `>=6.0.2` | 解析 `data/scenarios/*.yaml` 自动化交通压测剧本 |
| `pytest` | `>=8.3.0` | 路网拓扑完整性与后端接口自动化回归测试 |
| `opencv-python-headless` | `>=4.10.0` | 30 路 RTSP 并发解码探活校验（`scripts/verify_streams.py`） |

### 2.4 前端控制台依赖（[`console/package.json`](../console/package.json)）

- 运行依赖：`react@^18.3.1`、`react-dom@^18.3.1`、`lucide-react@^0.468.0`
- 构建工具：`vite@^5.4.11`、`typescript@^5.6.3`、`@vitejs/plugin-react@^4.3.4`

---

## 3. 首次部署与初始化流程

### Step 1：获取源码并进入项目目录

```powershell
git clone <your-repo-url> TRANS_SANDBOX
cd TRANS_SANDBOX
```

### Step 2：创建 Python 虚拟环境并安装后端依赖

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -r backend\requirements.txt
```

### Step 3：安装 Web 指挥控制台依赖

```powershell
cd console
npm install
cd ..
```

### Step 4：配置外部软件路径（关键步骤）

复制公开配置模板并按本机实际安装路径修改：

```powershell
# 若 config\runtime_paths.json 尚不存在，可从模板复制：
Copy-Item config\runtime_paths.example.json config\runtime_paths.json
```

打开 [`config/runtime_paths.json`](../config/runtime_paths.json)，将以下 5 个可执行文件路径修改为你本机的真实路径（注意 JSON 中反斜杠需双写 `\\`）：

```json
{
  "godot_exe": "D:\\Godot_v4.7.2-stable\\Godot_v4.7.2-stable_win64.exe",
  "godot_console_exe": "D:\\Godot_v4.7.2-stable\\Godot_v4.7.2-stable_win64_console.exe",
  "mediamtx_exe": "D:\\MediaMTX_v1.22.1\\mediamtx.exe",
  "ffmpeg_exe": "D:\\ffmpeg\\bin\\ffmpeg.exe",
  "ffprobe_exe": "D:\\ffmpeg\\bin\\ffprobe.exe"
}
```

### Step 5：验证外部二进制可执行性

```powershell
$cfg = Get-Content config\runtime_paths.json -Raw | ConvertFrom-Json
& $cfg.godot_console_exe --version
& $cfg.mediamtx_exe --version
& $cfg.ffmpeg_exe -version | Select-Object -First 1
```

### Step 6：初始化 3D 资产、程序化贴图与模型烘焙（首次克隆必做）

> 为保持 Git 仓库轻量，`.gitignore` 默认不提交大型 3D 资产包（`assets/models/`、`assets/models_opt/`、`assets/textures/`、`assets/hdri/`）。**首次从 Git 克隆后必须按顺序执行一次以下命令**完成开源资产拉取、程序化标线生成与 LOD 烘焙：

```powershell
# 1. 拉取开源 CC0 3D 车辆/树木/街景模型、HDRI 天空盒与 PBR 材质（需联网）
.\.venv\Scripts\python.exe scripts\fetch_assets.py

# 2. 生成 GB 5768 道路标线、限速字样、伸缩缝、龙门架情报板与底商招牌贴图
.\.venv\Scripts\python.exe scripts\generate_road_textures.py

# 3. 生成 900m×640m 路网拓扑、四相位红绿灯配时、30 路监控标定与建筑群
#    自动同步输出至 data/road_network.json 与 godot_sandbox/assets/road_network.json
.\.venv\Scripts\python.exe scripts\generate_road_network.py

# 4. 让 Godot 首次导入资源缓存（生成 .godot/ 索引）
$cfg = Get-Content config\runtime_paths.json -Raw | ConvertFrom-Json
& $cfg.godot_console_exe --headless --path godot_sandbox --import

# 5. 使用 Godot C++ meshoptimizer 将原始 GLB/GLTF 烘焙为单网格 LOD 加速模型 (.res)
& $cfg.godot_console_exe --headless --path godot_sandbox --script res://scripts/bake_optimized_models.gd
```

---

## 4. 核心配置文件详解

### 4.1 `config/runtime_paths.json`

统一管理外部可执行文件路径、服务监听端口与 30 路视频流编码参数：

| 配置节 | 字段 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| **路径** | `godot_exe` / `godot_console_exe` | 本机 Godot 路径 | `start_all.ps1` 默认使用 `godot_console_exe` 以便采集完整日志 |
| | `mediamtx_exe` | 本机 MediaMTX 路径 | 负责 RTSP / WebRTC / HLS 分发 |
| | `ffmpeg_exe` / `ffprobe_exe` | 本机 FFmpeg 路径 | 推流编码与流探活校验 |
| **端口 (`ports`)** | `mediamtx_rtsp` | `8554` | 30 路 RTSP 输出端口（`rtsp://127.0.0.1:8554/cam01..30`） |
| | `mediamtx_webrtc` | `8889` | 30 路 WebRTC WHEP 端口（`http://127.0.0.1:8889/cam01/whep`） |
| | `mediamtx_hls` | `8888` | 低延迟 HLS 端口 |
| | `mediamtx_api` | `9997` | MediaMTX 内部管理 API |
| | `backend_http` | `8000` | FastAPI 控制面 HTTP / WebSocket / Swagger 端口 |
| | `frame_bus_tcp` | `9100` | Godot → Python 内部二进制帧总线 (`TSB1` 协议) 端口 |
| | `console_http` | `5173` | React Web 指挥控制台端口 |
| **视频流 (`stream`)** | `camera_count` | `30` | 监控通道总数（与 `road_network.json` 对齐） |
| | `width` / `height` | `1280` / `720` | 每路视频分辨率 |
| | `target_fps` | `15` | 每路推流目标帧率（可按算力调为 `6~15`） |
| | `video_codec` | `libx264` | 默认 CPU 软编（无 NVENC 并发会话数限制）；可选 `h264_nvenc` |
| | `preset` | `ultrafast` | 编码速度档位，确保 30 路零积压 |
| | `bitrate_kbps` | `1400` | 单路 H.264 码率（kbps） |
| | `nvenc_focus_cameras` | `[]` | 可指定少量重点镜头（如 `["cam06","cam26"]`）改走 NVENC 硬编 |

> **端口冲突提醒**：启动前请确保 `5173`、`8000`、`8189(UDP)`、`8554`、`8888`、`8889`、`9100`、`9997` 未被其他程序占用。

### 4.2 `config/mediamtx.yml`

控制 MediaMTX 流媒体服务器行为：
- 默认开启 RTSP（TCP/UDP `:8554`）、WebRTC（HTTP `:8889` + UDP `:8189`，允许跨域 `webrtcAllowOrigin: '*'`）与低延迟 HLS（`:8888`）。
- 若需局域网跨机拉流，保持 `:8554` / `:8889` 监听全部网卡，并在 Windows 防火墙放行对应端口即可。

### 4.3 `godot_sandbox/project.godot`

- `renderer/rendering_method="forward_plus"`：启用 Vulkan Forward+（支持 SSR 雨夜水面/湿滑路面反射与多光源）。
- `driver/threads/thread_model=1`：**强烈建议保持为 `1`（安全模式）**，配合原生 `RenderingDevice.texture_get_data_async()` 异步 DMA 即可稳定跑满 30 路，避免实验性线程模式导致退出异常。
- `window/vsync/vsync_mode=0`：关闭垂直同步以释放后台多视口调度吞吐上限。

### 4.4 路网与自动化剧本配置

- **路网与信号配时单一真相源**：[`scripts/generate_road_network.py`](../scripts/generate_road_network.py) → 生成 `data/road_network.json` 与 `godot_sandbox/assets/road_network.json`。内置 `I1`/`I2`/`T1`/`T2` 四处国标 GB 14886 四相位自适应红绿灯（含保护左转、黄格清空联锁）。
- **压测剧本目录**：`data/scenarios/*.yaml`（已内置早高峰多事故、雨夜复合险情、大雾桥隧三套剧本，可直接复制模板编写自定义时间轴剧本）。

---

## 5. 启动、停止与运行模式

### 5.1 一键启动与停止（推荐）

```powershell
# 一键启动全部 4 层服务（MediaMTX + FastAPI 网关 + Godot 3D 沙盘 + React 控制台）
.\scripts\start_all.ps1

# 仅启动无头数据流服务（不启动 React 控制台，适合纯对接下游 CV 系统）
.\scripts\start_all.ps1 -NoConsole

# 仅启动流媒体与后端控制面（适合在 Godot 编辑器内手动调试场景）
.\scripts\start_all.ps1 -NoGodot

# 一键安全停止全部服务（含进程树、FFmpeg 推流子进程与端口孤儿进程兜底清理）
.\scripts\stop_all.ps1
```

启动成功后可访问：
- **Web 指挥控制台**：http://127.0.0.1:5173
- **后端交互式 API 文档 (Swagger)**：http://127.0.0.1:8000/docs
- **30 路 RTSP 视频流**：`rtsp://127.0.0.1:8554/cam01` ~ `rtsp://127.0.0.1:8554/cam30`
- **30 路 WebRTC 播放/WHEP**：`http://127.0.0.1:8889/cam01` ~ `http://127.0.0.1:8889/cam30`
- **运行日志目录**：`logs/`（`mediamtx.*.log`、`backend.*.log`、`godot.*.log`、`console.*.log`）

### 5.2 分层手动启动（开发调试用）

如需单独排查某一层输出，可在 4 个独立 PowerShell 终端中按顺序启动：

```powershell
# 终端 1：启动 MediaMTX
& "D:\MediaMTX_v1.22.1\mediamtx.exe" ".\config\mediamtx.yml"

# 终端 2：启动 FastAPI 控制面与 30 路帧总线网关
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000

# 终端 3：启动 Godot 3D 沙盘
& "D:\Godot_v4.7.2-stable\Godot_v4.7.2-stable_win64_console.exe" --path .\godot_sandbox

# 终端 4：启动 React Web 控制台
cd console; npm run dev
```

### 5.3 Godot 3D 窗口交互快捷键

| 按键 | 功能 |
| :--- | :--- |
| `0` | 切换回全局上帝俯瞰视角 |
| `Tab` | 在 `C01` ~ `C30` 监控机位之间循环预览 |
| `W / A / S / D` + `Q / E` | 上帝视角自由移动与升降高度 |
| `F1` / `F2` | 快捷注入演示事件（`C06` 大桥车辆起火 / `C26` 路口碰撞翻车） |
| `F3` / `F4` | 快捷切换雨夜（21:30 小雨湿滑反光） / 白天晴朗（10:30） |

### 5.4 离线巡检与压测 CLI 模式

Godot 沙盘内置三种自动化命令行模式（无需启动后端，执行完毕自动退出）：

```powershell
$godot = (Get-Content config\runtime_paths.json -Raw | ConvertFrom-Json).godot_console_exe

# 1. 抓取全部 30 路监控实机画面（用于画质与模型穿模审查）
& $godot --path godot_sandbox -- --audit-all-30 "$PWD\snapshots\audit_all30"

# 2. 180 秒高密度（1.45×）四相位十字路口无死锁压测 + 路口截图与指标报告
& $godot --path godot_sandbox -- --stress-intersections "$PWD\snapshots\stress_signals"

# 3. 白天/雨夜多事件综合视觉验证 + Ground Truth JSON 样例导出
& $godot --path godot_sandbox -- --snapshot-verify "$PWD\snapshots\verify_showcase"
```

---

## 6. 下游检测系统接入示例

### 6.1 Python OpenCV / YOLO 拉取 RTSP 流与实时真值

```python
import cv2
import httpx

# 1. 拉取任意一路 RTSP 流（推荐使用 TCP 传输避免丢包花屏）
url = "rtsp://127.0.0.1:8554/cam26"
cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
ok, frame = cap.read()  # 1280x720 BGR ndarray，可直接送入 YOLO / DeepSORT / VLM

# 2. 读取实时事件 Ground Truth（用于自动计算 Precision / Recall / MTTD）
gt = httpx.get("http://127.0.0.1:8000/api/ground-truth/active").json()

# 3. 读取 30 路断面车流量真值（车辆数 / 均速 / 占有率 / 每分钟流量）
cams = httpx.get("http://127.0.0.1:8000/api/cameras").json()

# 4. 读取或远程接管四相位交通信号灯（I1 / I2 / T1 / T2）
signals = httpx.get("http://127.0.0.1:8000/api/signals").json()
httpx.post(
    "http://127.0.0.1:8000/api/signals/I1",
    json={"mode": "manual", "phase": "NS_LEFT"},
)
# 恢复队列感应自适应配时
httpx.post("http://127.0.0.1:8000/api/signals/I1", json={"mode": "actuated"})
```

### 6.2 FFplay / VLC 快速人工看流

```powershell
# 使用 ffplay 低延迟预览 cam06
ffplay -rtsp_transport tcp -fflags nobuffer -flags low_delay rtsp://127.0.0.1:8554/cam06
```

完整接口参数规范见 [`docs/API_SPEC.md`](API_SPEC.md)。

---

## 7. 自动化测试与验收

请在停止运行中服务（避免 `pytest` 与运行中网关争抢 `:9100` 端口）后执行全套验收：

```powershell
# 1. 路网 3D 拓扑 + 后端 API 契约单元测试（8/8 PASS）
.\scripts\stop_all.ps1
.\.venv\Scripts\pytest.exe tests -v

# 2. 全场景 3D 建筑/街景设施/30机位穿模与环岛流向审计（0 critical issues）
.\.venv\Scripts\python.exe scripts\audit_sandbox_full.py

# 3. Web 指挥控制台 TypeScript 类型检查与生产构建
cd console; npm run build; cd ..

# 4. 全栈拉起并并发探测全部 30 路 RTSP（ffprobe + OpenCV 解码 30/30 PASS）
.\scripts\start_all.ps1
Start-Sleep -Seconds 14
.\.venv\Scripts\python.exe scripts\verify_streams.py
```

---

## 8. 常见问题排查 (FAQ)

| 现象 | 可能原因 | 解决方法 |
| :--- | :--- | :--- |
| 运行 `.ps1` 提示「无法加载脚本，因为在此系统上禁止运行脚本」 | Windows PowerShell 默认执行策略限制 | 在当前终端执行 `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` 后重试 |
| `start_all.ps1` 报错 `Backend failed to start on port 8000` 或 `pytest` 报 `[WinError 10048]` 端口占用 | 端口 `8000` 或 `9100` 被残留进程占用 | 先执行 `.\scripts\stop_all.ps1` 清理端口占用，或查看 `logs\backend.err.log` |
| Godot 启动即闪退或提示 Vulkan 初始化失败 | 显卡驱动过旧或无支持 Vulkan 1.3 的 GPU | 升级 NVIDIA/AMD 官方最新显卡驱动；确保未在纯核显/无显卡的远程 RDP 会话下运行 |
| 30 路 RTSP 画面卡顿或 CPU 占用 100% | CPU 核数不足以支撑 30 路 `720p@15fps` 软编 | 编辑 `config\runtime_paths.json`，将 `stream.target_fps` 降至 `6`~`10`，或将 `width/height` 调整为 `960×540`，重启生效 |
| 首次运行报错找不到 `.res` 模型或贴图 | 精简源码仓尚未执行资产拉取与烘焙 | 按 [Step 6](#step-6初始化-3d-资产程序化贴图与路网数据如仓库未包含二进制资产包) 顺序执行一次资产拉取与烘焙脚本 |
| Web 控制台 `:5173` 显示未连接或画面黑屏 | Godot 尚未启动完成或防火墙拦截本地端口 | 访问 `http://127.0.0.1:8000/api/health` 确认 `godot_control_connected` 与 `godot_frame_bus_connected` 均为 `true`，并检查 `logs\godot.err.log` |
| 长期 7×24 运行需要注意什么？ | `data/ground_truth_*.jsonl` 与 `logs/` 日志随时间增长 | Godot 已采用对象池零 GC 与异步 DMA 零泄漏设计（稳态内存 ~1.15 GB）；建议定期轮转 `logs/` 与历史 `.jsonl` 归档文件 |
