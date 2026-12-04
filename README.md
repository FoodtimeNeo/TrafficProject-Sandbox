# TRANS_SANDBOX — 高真实度 3D 交通仿真沙盘与 30 路监控视频流靶场

> 专为**交通事件检测系统（CV / YOLO / 多目标追踪 / VLM）**与**基于监控视频的车流量仿真校准**打造的 7×24 无限运行写实 3D 交通仿真沙盘，稳定输出 **30 路标准 H.264 RTSP (`720p @ 10~15 fps`)**、**30 路 WebRTC** 及**实时事件 Ground Truth 真值 API**。

![紧凑高密度路网与 30 路重叠覆盖监控布设总图](docs/assets/road_network_blueprint.png)

---

## 核心特性

1. **写实 3D 渲染与环境建模（Godot 4.7.2 Vulkan Forward+）**
   - **真实天光与反光**：接入 Poly Haven 360° HDRI 天空贴图（`sky_day.hdr` / `sky_dusk.hdr`）+ ACES Filmic + SSAO + **SSR 屏幕空间反射**（雨夜湿滑路面真实倒映车灯、红绿灯、商铺霓虹与火光）。
   - **流线多车型建模**：6 大类异质车型（三厢快背轿车、SUV、皮卡、厢式货车、带 LED 线路牌城市公交、危化品不锈钢油罐车），均采用曲面放样车身、Clearcoat 金属车漆、五辐合金轮毂、动态刹车灯/转向灯/双闪/夜间大灯与蓝/绿车牌。
   - **全要素复合路网（900m × 640m）**：双向 6 车道城市快速路、170m 双塔斜拉跨河大桥、160m 白瓷砖护墙双洞山体隧道（含拱肋、逃生绿牌、消防箱）、东南大型环岛、西南全互通立交、商业区/科技园双十字信号路口、中央枢纽与下穿通道；配套底商裙房写字楼天际线、人行道、公交候车亭、LED 情报板与多簇枝叶自然树木。
2. **30 路密集重叠监控与标准视频流**
   - 30 个摄像头（`C01`~`C30`）平均间距 **60m~85m**，相邻视场重叠 **25%~40%**，支持跨镜车流统计与拥堵传播追踪。
   - 统一输出标准 RTSP：`rtsp://127.0.0.1:8554/cam01` ~ `rtsp://127.0.0.1:8554/cam30`。
   - 同时由 MediaMTX 自动转出 30 路超低延迟 WebRTC WHEP：`http://127.0.0.1:8889/cam01/whep` ~ `cam30/whep`。
3. **7×24 无限微观交通仿真**
   - 预分配 210 辆异质车对象池（零 GC 内存增长）、IDM 跟驰 + MOBIL 换道避障 + 4 相位红绿灯 + 7 个边界出入口动态流控均衡 + 防死锁看门狗。
4. **7 大类可注入交通事件与实时 Ground Truth**
   - 一键或按 YAML 剧本注入：**车辆起火（明火+黑烟+火星+动态火光）、碰撞翻车/侧撞/追尾（碎片+漏油+次生拥堵）、道路拥堵、抛锚违停（双闪+白烟+三角警示牌）、车辆逆行、道路抛洒物、行人闯入**。
   - 同步输出所有活跃事件的精确 `visible_cameras`、世界坐标、2D 归一化边界框（`bboxes_norm`）与逐镜头断面车流量/平均车速/占有率真值，并落盘至 `data/ground_truth_YYYYMMDD.jsonl`。

---

## 快速启动

> 完整的依赖下载、环境初始化、端口与编码调优、离线资产烘焙及常见问题排查，请参阅面向公开部署的 [**依赖、配置与运行指南 (`docs/SETUP_AND_RUN.md`)**](docs/SETUP_AND_RUN.md)。

### 1. 准备依赖与配置路径
1. 安装基础依赖：**Godot 4.7.2 (Standard)**、**MediaMTX v1.22+**、**FFmpeg Full Build**、**Python 3.11–3.13**、**Node.js 20+/22 LTS**。
2. 安装项目依赖并配置外部软件路径：
```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r backend\requirements.txt
cd console; npm install; cd ..

# 复制配置模板并将 godot_exe / mediamtx_exe / ffmpeg_exe 修改为本机安装路径
Copy-Item config\runtime_paths.example.json config\runtime_paths.json
```

### 2. 一键启动全部服务
```powershell
.\scripts\start_all.ps1
```
启动后访问：
- **Web 指挥控制台**：http://127.0.0.1:5173
- **Swagger / OpenAPI 文档**：http://127.0.0.1:8000/docs
- **30 路 RTSP 视频流**：`rtsp://127.0.0.1:8554/cam01` ~ `rtsp://127.0.0.1:8554/cam30`
- **30 路 WebRTC 播放/WHEP**：`http://127.0.0.1:8889/cam01` ~ `http://127.0.0.1:8889/cam30`

### 3. 一键停止全部服务
```powershell
.\scripts\stop_all.ps1
```

### 4. 下游检测系统接入示例（Python OpenCV / YOLO）
```python
import cv2
import httpx

# 1. 拉取任意一路或并发拉取 30 路 RTSP 流
cap = cv2.VideoCapture("rtsp://127.0.0.1:8554/cam06", cv2.CAP_FFMPEG)
ok, frame = cap.read()  # 1280x720 BGR 图像，直接送入 YOLO / VLM 检测模型

# 2. 获取实时事件真值 (Ground Truth) 与单路车流量统计用于自动评测
gt = httpx.get("http://127.0.0.1:8000/api/ground-truth/active").json()
cams = httpx.get("http://127.0.0.1:8000/api/cameras").json()
```

---

## 目录结构与工程文档

```text
TRANS_SANDBOX/
├── config/                   # 运行时路径配置模板 (runtime_paths.example.json)、本地配置与 MediaMTX 配置
├── data/
│   ├── road_network.json     # 900m×640m 路网拓扑、四相位红绿灯与 30 路监控标定单一真相源
│   └── scenarios/            # 自动化压测剧本 (YAML)
├── docs/
│   ├── SETUP_AND_RUN.md      # 面向公开用户的完整依赖安装、配置、启动与排查手册
│   ├── ARCHITECTURE.md       # 四层架构、算力预算、TSB1 帧协议与 7×24 稳定性设计
│   ├── CAMERA_LAYOUT.md      # 30 路监控精确标定坐标、覆盖链路与 RTSP/WebRTC 清单
│   └── API_SPEC.md           # REST / WebSocket / 信号灯控制 / Ground Truth 接口规范
├── godot_sandbox/            # Layer 1: Godot 4.7.2 Vulkan 3D 沙盘工程
├── backend/                  # Layer 2 & 3: FastAPI 控制面 + 30 路 FFmpeg 推流网关
├── console/                  # Layer 4: React + TypeScript 指挥控制台
├── scripts/                  # 资产拉取、路网/纹理生成、一键启停、穿模审计与 30 路探活脚本
└── tests/                    # pytest 路网完整性与后端 API 自动化测试
```

- 依赖、配置与运行手册：[docs/SETUP_AND_RUN.md](docs/SETUP_AND_RUN.md)
- 详细系统架构说明：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- 30 路摄像头点位手册：[docs/CAMERA_LAYOUT.md](docs/CAMERA_LAYOUT.md)
- 控制与真值 API 规范：[docs/API_SPEC.md](docs/API_SPEC.md)
