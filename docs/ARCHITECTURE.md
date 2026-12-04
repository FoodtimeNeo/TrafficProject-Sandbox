# 系统架构与工程设计文档 (ARCHITECTURE)

## 1. 四层解耦架构

TRANS_SANDBOX 采用严格的四层松耦合设计，单一组件重启不会拖垮整体服务：

```text
+-------------------------------------------------------------------+
| Layer 1: Godot 4.7.2 Vulkan Forward+ 3D Sandbox                   |
|  - RoadBuilder (900x640m PBR city/roads/bridge/tunnel/foliage)    |
|  - TrafficManager (210-veh Pool, IDM+MOBIL, 4-phase signals)      |
|  - EventDirector (7 incident classes + Vulkan VFX + 3D->2D GT)    |
|  - CameraRigManager (30x 1280x720 SubViewport Round-Robin + OSD)  |
+-------------------+---------------------------+-------------------+
                    | Binary TCP "TSB1" (:9100) | WebSocket RPC (:8000/ws/godot)
                    v                           v
+-----------------------------------+   +---------------------------+
| Layer 2: StreamGateway + MediaMTX |   | Layer 3: FastAPI Control  |
|  - 30x Auto-Healing FFmpeg Pool   |   |  - REST & WS Hub (:8000)  |
|  - MediaMTX RTSP :8554 / WHEP :8889   |  - GroundTruth JSONL Log  |
+-------------------+---------------+   |  - YAML ScenarioRunner    |
                    |                   +-------------+-------------+
                    v                                 v
+-------------------------------------------------------------------+
| Layer 4: React Command Console (:5173) & Downstream CV Detector   |
+-------------------------------------------------------------------+
```

## 2. 单一真相源 (Single Source of Truth)

- 由 `scripts/generate_road_network.py` 生成 `data/road_network.json`（同步镜像至 `godot_sandbox/assets/road_network.json`）。
- 坐标系映射规范：
  - **2D 平面蓝图坐标**：`(X, Y_bp)`，单位米，`+X` 向东，`+Y_bp` 向北；
  - **Godot 3D 世界坐标**：`(X, Elevation, -Y_bp)`，`+Y` 向上，`-Z` 向北。
- 3D 路面、标线、红绿灯、交通寻路图、30 路监控姿态、Web 态势地图以及 Ground Truth 2D 框投影全部读取同一份拓扑，彻底杜绝坐标漂移。

## 3. 30 路实时渲染与推流性能设计

### 3.1 GPU 分时调度 + 异步离线程压缩
- 主循环 60 FPS，每帧轮询激活 **5 个 `SubViewport` (`UPDATE_ONCE`)**，下一帧读取上一批次已渲染完成的纹理，每路稳定输出 **10 FPS**（可在控制台动态调至 8~15 FPS）。
- 通过 Godot `WorkerThreadPool` 在 C++ 后台线程池异步编码为 JPEG（Q=80，单帧 ~75 KB），30 路 × 10 FPS 总带宽仅 **~22 MB/s**，完全避免 830 MB/s 原始 RGB 带宽阻塞主线程。

### 3.2 `TSB1` 二进制帧总线协议 (TCP 127.0.0.1:9100)
每帧数据封包采用小端序 18 字节定长包头：
| 偏移 | 长度 | 类型 | 说明 |
| :--- | :--- | :--- | :--- |
| `0` | 4B | `uint32` | Magic `0x54534231` (`"TSB1"`) |
| `4` | 2B | `uint16` | 摄像头索引 `0..29` (`cam01`..`cam30`) |
| `6` | 8B | `uint64` | 采样 Unix 毫秒时间戳 |
| `14` | 4B | `uint32` | JPEG 负载字节长度 `N` |
| `18` | `N` B | `bytes` | 标准 JPEG 帧字节流 |

### 3.3 异构算力分配（适配 RTX 4060 Ti 16GB + Ryzen 7 9700X）
- **RTX 4060 Ti 16GB**：100% 专注 3D Vulkan PBR + HDRI + SSR + SSAO + 阴影 + 粒子特效渲染。
- **Ryzen 7 9700X (16T)**：承担 30 路独立 `ffmpeg` (`libx264 -preset ultrafast -tune zerolatency -threads 1`) 推流至 MediaMTX，规避消费级 GeForce 驱动 8 路并发 NVENC 会话上限；若需将个别重点镜头切至硬件编码，仅需在 `config/runtime_paths.json` 的 `nvenc_focus_cameras` 中填入最多 6 个通道 ID（如 `["cam06", "cam26"]`）。

## 4. 7×24 无限仿真稳定性保障

1. **零 GC 对象池**：启动即预创建 210 辆多车型实例并复用，长时间运行无内存泄漏。
2. **动态源汇流控**：7 个边界出入口 (`P1`~`P7`) 按车流密度倍率自动补车与回收。
3. **防死锁看门狗**：非红灯、非事件障碍队列中的异常静止车辆超过 55 秒自动平滑回收。
4. **FFmpeg 进程自愈**：30 路编码协程独立监控子进程退出码，异常退出自动拉起并累计重启计数；无新帧期间以 1Hz 保活重推，防止下游 RTSP 客户端超时断流。
