# 控制面与事件真值 API 规范 (API_SPEC)

基础地址：`http://127.0.0.1:8000`（交互式 Swagger 文档：`http://127.0.0.1:8000/docs`）

## 1. 系统状态与监控元数据

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/health` | 返回 Godot 控制/帧总线连接状态、30 路 FFmpeg 存活数与活跃剧本状态 |
| `GET` | `/api/network` | 返回完整 `data/road_network.json`（节点、33 路段、信号灯、30 相机） |
| `GET` | `/api/cameras` | 返回 30 路相机配置 + 实时流健康 (`stream`) + **断面车流量真值** (`flow`: `vehicles_in_view`, `avg_speed_kmh`, `occupancy_pct`, `flow_veh_per_min`) |
| `GET` | `/api/cameras/{cam_id}/snapshot.jpg` | 获取指定摄像头最新 1280×720 JPEG 实时抓拍帧 |
| `GET` | `/api/state` | 返回完整遥测快照（FPS、所有在途车位置/速度、红绿灯相位、活跃事件） |

## 2. 交通事件注入与清理

### `POST /api/events/trigger`
```json
{
  "type": "vehicle_fire",
  "camera_id": "cam06",
  "subtype": "rollover",
  "duration_s": 0
}
```
- `type` 支持：`vehicle_fire` | `collision` | `congestion` | `stopped_vehicle` | `wrong_way` | `road_debris` | `pedestrian_intrusion`
- `subtype`（仅 `collision` 生效）：`rollover` | `side_impact` | `rear_end`
- `duration_s`：`0` 表示常驻直到手动清除；`>0` 表示自动清障恢复的秒数。

### `DELETE /api/events/{event_id}` / `DELETE /api/events`
清除指定事件或一键清空所有活跃事件并恢复正常车流。

## 3. 事件评测真值 (Ground Truth)

### `GET /api/ground-truth/active`
返回所有活跃事件的实时多视角投影真值，可直接用于计算下游交通事件检测系统的 **Precision / Recall / MTTD**：
```json
{
  "count": 1,
  "events": [
    {
      "event_id": "EVT-0001",
      "type": "vehicle_fire",
      "target_camera": "cam06",
      "world_pos": [49.0, 2.5, -213.2],
      "visible_cameras": ["cam05", "cam06"],
      "bboxes_norm": {
        "cam06": [0.42, 0.48, 0.56, 0.65]
      },
      "updated_utc": "2026-12-04T01:25:10.312+00:00"
    }
  ]
}
```
同时所有触发与清理记录自动追加至 `data/ground_truth_YYYYMMDD.jsonl`。

## 4. 环境、车流、信号灯与自动化剧本

- `POST /api/environment`：`{"time_of_day": 21.5, "weather": "rain", "auto_cycle": false}`
- `POST /api/traffic/density`：`{"density": 1.6}`（范围 `0.3 ~ 2.5`）
- `POST /api/stream/config`：`{"osd_enabled": true, "target_fps": 15}`
- `GET /api/signals`：查询 `I1` / `I2` / `T1` / `T2` 四处国标 GB 14886 四相位信号灯的实时相位、倒计时、各方向排队数、黄格占用数与累计通行量
- `POST /api/signals/{node_id}`（`node_id` 支持 `I1` | `I2` | `T1` | `T2` | `all`）：
  ```json
  {
    "mode": "manual",
    "phase": "NS_LEFT",
    "ns_straight_s": 20,
    "ns_left_s": 11
  }
  ```
  - `mode` 支持：`actuated`（队列感应自适应，默认）| `auto_4phase`（定周期四相位）| `manual`（安全经黄灯+全红切至指定相位）| `all_red`（全红管控）| `flashing_yellow`（夜间黄闪）
  - `phase` 支持：`NS_STRAIGHT` | `NS_LEFT` | `EW_STRAIGHT` | `EW_LEFT`（或 `0..3`）
- `GET /api/scenarios` / `POST /api/scenarios/{id}/start` / `POST /api/scenarios/stop`

## 5. WebSocket 实时订阅

- `ws://127.0.0.1:8000/ws/console`：每 0.5s 推送完整沙盘遥测、30 路断面流量、活跃事件真值与流健康状态。
