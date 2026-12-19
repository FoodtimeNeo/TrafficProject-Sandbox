import React, { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Camera,
  CloudFog,
  CloudRain,
  CloudSun,
  Copy,
  Flame,
  Grid,
  Map as MapIcon,
  Play,
  Square,
  Sun,
  Trash2,
  Video,
} from 'lucide-react';
import { api } from './api';
import { CameraFeed } from './components/CameraFeed';
import { TacticalMap } from './components/TacticalMap';
import { CameraMeta, RoadNetwork, SandboxState, ScenarioInfo } from './types';

const EVENT_PRESETS = [
  { type: 'vehicle_fire', label: '车辆起火', desc: '明火+黑烟+动态火光', color: '#f97316' },
  { type: 'collision', label: '碰撞翻车', desc: '翻车/侧撞+碎片+次生拥堵', color: '#f43f5e' },
  { type: 'congestion', label: '道路拥堵', desc: '施工锥桶占道+刹车灯长龙', color: '#eab308' },
  { type: 'stopped_vehicle', label: '抛锚违停', desc: '双闪+水箱白烟+三角牌', color: '#a855f7' },
  { type: 'wrong_way', label: '车辆逆行', desc: '逆向高速大灯切入', color: '#ec4899' },
  { type: 'road_debris', label: '道路抛洒物', desc: '木托盘/纸箱/轮胎占道', color: '#14b8a6' },
  { type: 'pedestrian_intrusion', label: '行人闯入', desc: '行人横穿机动车道逼停', color: '#38bdf8' },
];

export default function App() {
  const [network, setNetwork] = useState<RoadNetwork | null>(null);
  const [state, setState] = useState<SandboxState | null>(null);
  const [scenarios, setScenarios] = useState<ScenarioInfo[]>([]);
  const [tab, setTab] = useState<'tactical' | 'wall' | 'gt'>('tactical');
  const [selectedCamId, setSelectedCamId] = useState('cam06');
  const [wallCols, setWallCols] = useState<2 | 3 | 4 | 5>(3);
  const [zoneFilter, setZoneFilter] = useState<string>('all');
  const [showBBox, setShowBBox] = useState(true);
  const [collisionSubtype, setCollisionSubtype] = useState<'rollover' | 'side_impact' | 'rear_end'>('rollover');
  const [eventTtl, setEventTtl] = useState<number>(0);
  const [toast, setToast] = useState<string>('');

  const showToast = (msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast(''), 2800);
  };

  // Load road network & scenarios
  useEffect(() => {
    api.getNetwork().then(setNetwork).catch(console.error);
    api.getScenarios().then(setScenarios).catch(console.error);
  }, []);

  // Auto-reconnecting WebSocket to FastAPI live state hub
  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: number | null = null;
    const connect = () => {
      const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
      ws = new WebSocket(`${proto}://${window.location.host}/ws/console`);
      ws.onmessage = (evt) => {
        try {
          const msg = JSON.parse(evt.data);
          if (msg.kind === 'state') setState(msg);
        } catch {
          // ignore
        }
      };
      ws.onclose = () => {
        timer = window.setTimeout(connect, 2000);
      };
    };
    connect();
    return () => {
      if (timer) window.clearTimeout(timer);
      if (ws) ws.close();
    };
  }, []);

  const selectedCam: CameraMeta | undefined = useMemo(
    () => network?.cameras.find((c) => c.id === selectedCamId) ?? network?.cameras[0],
    [network, selectedCamId]
  );

  const filteredCams = useMemo(() => {
    if (!network) return [];
    if (zoneFilter === 'all') return network.cameras;
    return network.cameras.filter((c) => c.zone === zoneFilter);
  }, [network, zoneFilter]);

  const liveStreamCount = useMemo(() => {
    if (!state?.streams) return 0;
    return Object.values(state.streams).filter((s) => s.ffmpeg_alive).length;
  }, [state]);

  const copyText = (txt: string, label: string) => {
    navigator.clipboard?.writeText(txt);
    showToast(`已复制 ${label}`);
  };

  const handleTrigger = async (evType: string) => {
    try {
      await api.triggerEvent({
        type: evType,
        camera_id: selectedCamId,
        subtype: collisionSubtype,
        duration_s: eventTtl,
      });
      showToast(`已在 ${selectedCam?.code ?? selectedCamId} 注入事件: ${evType}`);
    } catch (e) {
      showToast(`触发失败: ${(e as Error).message}`);
    }
  };

  const handleEnv = async (patch: Partial<{ time_of_day: number; weather: string; auto_cycle: boolean }>) => {
    const cur = state?.telemetry.environment ?? { time_of_day: 10.5, weather: 'clear', auto_cycle: false };
    try {
      await api.setEnvironment({ ...cur, ...patch });
    } catch (e) {
      showToast(`环境切换失败: ${(e as Error).message}`);
    }
  };

  const copyAllRtsp = () => {
    if (!network) return;
    const list = network.cameras.map((c) => `${c.code} (${c.name}): ${c.rtsp_url}`).join('\n');
    copyText(list, '全部 30 路 RTSP 地址清单');
  };

  const events = state?.telemetry.active_events ?? [];
  const env = state?.telemetry.environment ?? { time_of_day: 10.5, weather: 'clear', auto_cycle: false };
  const density = state?.telemetry.traffic.traffic_density ?? 1.0;

  return (
    <div style={{ minHeight: '100vh', display: 'flex', flexDirection: 'column', background: '#070b14' }}>
      {/* Top Status Header */}
      <header
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '10px 18px',
          background: '#0b1222',
          borderBottom: '1px solid #1e2d4a',
          flexWrap: 'wrap',
          gap: 12,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <div
            style={{
              width: 34,
              height: 34,
              borderRadius: 8,
              background: 'linear-gradient(135deg, #0ea5e9, #6366f1)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <Video size={18} color="#fff" />
          </div>
          <div>
            <div style={{ fontWeight: 800, fontSize: 15, letterSpacing: 0.4 }}>
              TRANS_SANDBOX · 30路交通仿真沙盘指挥控制台
            </div>
            <div style={{ fontSize: 11, color: '#94a3b8' }}>
              Godot 4.7 Vulkan 写实引擎 · 30× RTSP (:8554) & WebRTC (:8889) · 实时 Ground Truth 真值评测
            </div>
          </div>
        </div>

        {/* Live Health Badges */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 12, flexWrap: 'wrap' }}>
          <Badge ok={!!state?.godot_connected} label={state?.godot_connected ? `Godot ${state.telemetry.fps} FPS` : 'Godot 离线'} />
          <Badge ok={liveStreamCount === 30} label={`RTSP 流 ${liveStreamCount}/30`} />
          <span style={{ color: '#94a3b8' }}>
            在途车辆 <b style={{ color: '#38bdf8' }}>{state?.telemetry.traffic.active_vehicles ?? 0}</b>
          </span>
          <span style={{ color: '#94a3b8' }}>
            均速 <b style={{ color: '#34d399' }}>{state?.telemetry.traffic.avg_network_speed_kmh ?? 0} km/h</b>
          </span>
          <button onClick={copyAllRtsp} style={btnStyle('#0f2744', '#38bdf8')}>
            <Copy size={13} /> 复制30路RTSP
          </button>
          <button
            onClick={() => api.clearAllEvents().then(() => showToast('已清空所有活跃事件'))}
            style={btnStyle('#331222', '#fb7185')}
          >
            <Trash2 size={13} /> 一键清障 ({events.length})
          </button>
        </div>
      </header>

      {/* Navigation Bar */}
      <nav
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '8px 18px',
          background: '#090f1d',
          borderBottom: '1px solid #17233b',
          gap: 12,
        }}
      >
        <div style={{ display: 'flex', gap: 8 }}>
          <TabBtn active={tab === 'tactical'} onClick={() => setTab('tactical')} icon={<MapIcon size={14} />} label="态势地图 & 事件注入" />
          <TabBtn active={tab === 'wall'} onClick={() => setTab('wall')} icon={<Grid size={14} />} label="30路监控电视墙" />
          <TabBtn active={tab === 'gt'} onClick={() => setTab('gt')} icon={<Activity size={14} />} label={`事件真值 & 压测剧本 (${events.length})`} />
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 12, fontSize: 12 }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: 5, color: '#cbd5e1', cursor: 'pointer' }}>
            <input type="checkbox" checked={showBBox} onChange={(e) => setShowBBox(e.target.checked)} />
            叠加 GT 真值框
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 5, color: '#cbd5e1', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={state?.telemetry.osd_enabled ?? true}
              onChange={(e) => api.setStreamConfig({ osd_enabled: e.target.checked })}
            />
            监控 OSD 水印
          </label>
          <select
            value={Math.round(state?.telemetry.stream_target_fps ?? 10)}
            onChange={(e) => {
              const fps = Number(e.target.value);
              api
                .setStreamConfig({ target_fps: fps })
                .then(() => showToast(`已切换输出帧率为 ${fps} FPS`))
                .catch((err) => showToast(`切换失败: ${(err as Error).message}`));
            }}
            style={selectStyle}
          >
            <option value={5}>输出 5 FPS</option>
            <option value={10}>输出 10 FPS (推荐)</option>
            <option value={15}>输出 15 FPS</option>
            <option value={20}>输出 20 FPS</option>
            <option value={25}>输出 25 FPS</option>
            <option value={30}>输出 30 FPS</option>
          </select>
        </div>
      </nav>

      {/* Main Content Workspace */}
      <main style={{ flex: 1, padding: 14, display: 'grid', gridTemplateColumns: tab === 'wall' ? '1fr' : '1fr 370px', gap: 14 }}>
        {/* Left Main Area */}
        <div style={{ minWidth: 0, display: 'flex', flexDirection: 'column', gap: 14 }}>
          {tab === 'tactical' && network && (
            <>
              <TacticalMap
                network={network}
                vehicles={state?.telemetry.traffic.vehicles ?? []}
                events={events}
                signals={state?.telemetry.traffic.signals}
                selectedCameraId={selectedCamId}
                onSelectCamera={(cam) => setSelectedCamId(cam.id)}
              />
              {/* Bottom Quick 4-Cam Focus Strip around Selected Camera */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 10 }}>
                {network.cameras
                  .slice(Math.max(0, (selectedCam?.index ?? 0) - 1), Math.max(4, (selectedCam?.index ?? 0) + 3))
                  .slice(0, 4)
                  .map((cam) => (
                    <CameraFeed
                      key={cam.id}
                      camera={cam}
                      stream={state?.streams?.[cam.id]}
                      flow={state?.telemetry.traffic.camera_flows?.[cam.id]}
                      events={events}
                      useWebRTC={false}
                      showBBox={showBBox}
                      selected={cam.id === selectedCamId}
                      onSelect={() => setSelectedCamId(cam.id)}
                      onCopyRtsp={(u) => copyText(u, `${cam.code} RTSP`)}
                    />
                  ))}
              </div>
            </>
          )}

          {tab === 'wall' && network && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                <div style={{ display: 'flex', gap: 6 }}>
                  {[
                    ['all', '全部 30 路'],
                    ['north', '北快速&大桥 (C01-C09)'],
                    ['tunnel', '东山隧道 (C10-C14)'],
                    ['south', '环岛&立交 (C15-C22)'],
                    ['urban', '城区路口 (C23-C30)'],
                  ].map(([k, lbl]) => (
                    <button
                      key={k}
                      onClick={() => setZoneFilter(k)}
                      style={btnStyle(zoneFilter === k ? '#1e3a5f' : '#0f172a', zoneFilter === k ? '#38bdf8' : '#94a3b8')}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 12, color: '#94a3b8' }}>
                  分屏列数:
                  {([2, 3, 4, 5] as const).map((c) => (
                    <button
                      key={c}
                      onClick={() => setWallCols(c)}
                      style={btnStyle(wallCols === c ? '#1e3a5f' : '#0f172a', wallCols === c ? '#38bdf8' : '#cbd5e1')}
                    >
                      {c}列
                    </button>
                  ))}
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: `repeat(${wallCols}, 1fr)`, gap: 10 }}>
                {filteredCams.map((cam) => (
                  <CameraFeed
                    key={cam.id}
                    camera={cam}
                    stream={state?.streams?.[cam.id]}
                    flow={state?.telemetry.traffic.camera_flows?.[cam.id]}
                    events={events}
                    useWebRTC={wallCols <= 2}
                    showBBox={showBBox}
                    selected={cam.id === selectedCamId}
                    onSelect={() => {
                      setSelectedCamId(cam.id);
                      setTab('tactical');
                    }}
                    onCopyRtsp={(u) => copyText(u, `${cam.code} RTSP`)}
                  />
                ))}
              </div>
            </div>
          )}

          {tab === 'gt' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              {/* Automated Stress-Test Scenarios */}
              <div style={cardStyle}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
                  <h3 style={{ margin: 0, fontSize: 14 }}>自动化压测剧本 (YAML Scenarios)</h3>
                  {state?.scenario.active_scenario && (
                    <button onClick={() => api.stopScenario()} style={btnStyle('#3b1222', '#fb7185')}>
                      <Square size={12} /> 停止剧本 ({state.scenario.current_step}/{state.scenario.total_steps})
                    </button>
                  )}
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 10 }}>
                  {scenarios.map((sc) => (
                    <div key={sc.id} style={{ background: '#091020', border: '1px solid #1e2d4a', borderRadius: 8, padding: 12 }}>
                      <div style={{ fontWeight: 700, fontSize: 13, color: '#e2e8f0' }}>{sc.name}</div>
                      <div style={{ fontSize: 11, color: '#94a3b8', margin: '6px 0 10px', lineHeight: 1.5 }}>{sc.description}</div>
                      <button
                        onClick={() => api.startScenario(sc.id).then(() => showToast(`已启动剧本: ${sc.name}`))}
                        style={btnStyle('#0d2d44', '#38bdf8')}
                      >
                        <Play size={12} /> 运行剧本 ({sc.steps} 步)
                      </button>
                    </div>
                  ))}
                </div>
              </div>

              {/* Active Ground Truth Events Table */}
              <div style={cardStyle}>
                <h3 style={{ margin: '0 0 10px', fontSize: 14 }}>
                  实时事件真值流 (Ground Truth API: <code>GET /api/ground-truth/active</code>)
                </h3>
                {events.length === 0 ? (
                  <div style={{ color: '#64748b', fontSize: 13, padding: 20, textAlign: 'center' }}>
                    当前无活跃交通事件。可在右侧面板选择监控点位一键注入。
                  </div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    {events.map((ev) => (
                      <div
                        key={ev.event_id}
                        style={{
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          padding: 10,
                          background: '#11192e',
                          border: '1px solid #3f1d2e',
                          borderRadius: 8,
                          fontSize: 12,
                        }}
                      >
                        <div>
                          <div style={{ fontWeight: 700, color: '#fda4af' }}>
                            {ev.event_id} · {ev.description}
                          </div>
                          <div style={{ color: '#94a3b8', marginTop: 4 }}>
                            目标镜头: <b>{ev.target_camera}</b> | 实测可见镜头:{' '}
                            <b style={{ color: '#38bdf8' }}>{ev.visible_cameras.join(', ') || '无'}</b> | 世界坐标:{' '}
                            <code>({ev.world_pos.join(', ')})</code>
                          </div>
                        </div>
                        <button
                          onClick={() => api.clearEvent(ev.event_id).then(() => showToast(`已清除 ${ev.event_id}`))}
                          style={btnStyle('#331222', '#fb7185')}
                        >
                          清除
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Right Command Dock */}
        {tab !== 'wall' && (
          <aside style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            {/* Selected Camera Live Preview (WebRTC WHEP!) */}
            {selectedCam && (
              <div style={cardStyle}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 700, fontSize: 13 }}>
                    <Camera size={14} color="#38bdf8" />
                    {selectedCam.code} · {selectedCam.name}
                  </div>
                  <button
                    onClick={() => api.focusWindow(selectedCam.index)}
                    style={btnStyle('#13223b', '#93c5fd')}
                    title="同步切换 Godot 3D 窗口至此镜头"
                  >
                    3D聚焦
                  </button>
                </div>

                <CameraFeed
                  camera={selectedCam}
                  stream={state?.streams?.[selectedCam.id]}
                  flow={state?.telemetry.traffic.camera_flows?.[selectedCam.id]}
                  events={events}
                  useWebRTC={true}
                  showBBox={showBBox}
                  onCopyRtsp={(u) => copyText(u, `${selectedCam.code} RTSP`)}
                />

                <div style={{ marginTop: 8, display: 'flex', gap: 6, alignItems: 'center' }}>
                  <select
                    value={selectedCamId}
                    onChange={(e) => setSelectedCamId(e.target.value)}
                    style={{ ...selectStyle, flex: 1 }}
                  >
                    {network?.cameras.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.code} - {c.name} ({c.id})
                      </option>
                    ))}
                  </select>
                  <button
                    onClick={() => copyText(selectedCam.rtsp_url, selectedCam.rtsp_url)}
                    style={btnStyle('#0f2744', '#38bdf8')}
                  >
                    <Copy size={12} /> RTSP
                  </button>
                </div>
              </div>
            )}

            {/* 7-Category Event Injection Console */}
            <div style={cardStyle}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 700, fontSize: 13, marginBottom: 8 }}>
                <Flame size={14} color="#f97316" /> 交通事件实时注入 (目标: {selectedCam?.code})
              </div>

              <div style={{ display: 'flex', gap: 6, marginBottom: 8, fontSize: 11 }}>
                <select
                  value={collisionSubtype}
                  onChange={(e) => setCollisionSubtype(e.target.value as any)}
                  style={{ ...selectStyle, flex: 1 }}
                >
                  <option value="rollover">碰撞子类型: 翻车事故</option>
                  <option value="side_impact">碰撞子类型: 侧面猛撞</option>
                  <option value="rear_end">碰撞子类型: 追尾碰撞</option>
                </select>
                <select
                  value={eventTtl}
                  onChange={(e) => setEventTtl(Number(e.target.value))}
                  style={selectStyle}
                >
                  <option value={0}>常驻(手动清障)</option>
                  <option value={60}>60秒自动清障</option>
                  <option value={180}>180秒自动清障</option>
                </select>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 7 }}>
                {EVENT_PRESETS.map((ev) => (
                  <button
                    key={ev.type}
                    onClick={() => handleTrigger(ev.type)}
                    style={{
                      textAlign: 'left',
                      padding: '8px 10px',
                      borderRadius: 7,
                      background: '#0a1222',
                      border: `1px solid ${ev.color}55`,
                      color: '#f1f5f9',
                    }}
                  >
                    <div style={{ fontWeight: 700, fontSize: 12, color: ev.color }}>{ev.label}</div>
                    <div style={{ fontSize: 10, color: '#94a3b8', marginTop: 2 }}>{ev.desc}</div>
                  </button>
                ))}
              </div>
            </div>

            {/* Weather, Time-of-Day & Traffic Density */}
            <div style={cardStyle}>
              <div style={{ fontWeight: 700, fontSize: 13, marginBottom: 8 }}>现实环境、光影与车流控制</div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 6, marginBottom: 10 }}>
                {[
                  ['clear', '晴朗', <Sun size={13} />],
                  ['overcast', '阴天', <CloudSun size={13} />],
                  ['rain', '降雨', <CloudRain size={13} />],
                  ['fog', '大雾', <CloudFog size={13} />],
                ].map(([w, lbl, ic]) => (
                  <button
                    key={String(w)}
                    onClick={() => handleEnv({ weather: String(w) })}
                    style={btnStyle(
                      env.weather === w ? '#163554' : '#0a1222',
                      env.weather === w ? '#38bdf8' : '#cbd5e1'
                    )}
                  >
                    {ic} {lbl}
                  </button>
                ))}
              </div>

              <div style={{ fontSize: 12, marginBottom: 10 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                  <span style={{ color: '#94a3b8' }}>昼夜时间: <b style={{ color: '#e2e8f0' }}>{env.time_of_day.toFixed(1)} 时</b></span>
                  <label style={{ color: '#94a3b8', fontSize: 11, cursor: 'pointer' }}>
                    <input
                      type="checkbox"
                      checked={env.auto_cycle}
                      onChange={(e) => handleEnv({ auto_cycle: e.target.checked })}
                    />{' '}
                    自动昼夜循环
                  </label>
                </div>
                <input
                  type="range"
                  min={0}
                  max={23.9}
                  step={0.5}
                  value={env.time_of_day}
                  onChange={(e) => handleEnv({ time_of_day: Number(e.target.value) })}
                  style={{ width: '100%' }}
                />
                <div style={{ display: 'flex', gap: 6, marginTop: 4 }}>
                  {[
                    [7.0, '黎明'],
                    [11.0, '正午'],
                    [17.8, '黄昏'],
                    [22.0, '深夜'],
                  ].map(([h, lbl]) => (
                    <button
                      key={String(lbl)}
                      onClick={() => handleEnv({ time_of_day: Number(h) })}
                      style={{ ...btnStyle('#0a1222', '#94a3b8'), flex: 1, justifyContent: 'center', fontSize: 11 }}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
              </div>

              <div style={{ fontSize: 12 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                  <span style={{ color: '#94a3b8' }}>全局车流密度倍率</span>
                  <b style={{ color: '#34d399' }}>{density.toFixed(1)}x</b>
                </div>
                <input
                  type="range"
                  min={0.3}
                  max={2.5}
                  step={0.1}
                  value={density}
                  onChange={(e) => api.setDensity(Number(e.target.value))}
                  style={{ width: '100%' }}
                />
              </div>
            </div>

            {/* Quick Active Events Mini-List */}
            {events.length > 0 && (
              <div style={cardStyle}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 700, fontSize: 12, color: '#fda4af', marginBottom: 6 }}>
                  <AlertTriangle size={13} /> 当前活跃事件 ({events.length})
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 5, maxHeight: 150, overflowY: 'auto' }}>
                  {events.map((ev) => (
                    <div
                      key={ev.event_id}
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        fontSize: 11,
                        background: '#161124',
                        padding: '5px 8px',
                        borderRadius: 5,
                      }}
                    >
                      <span>
                        <b>{ev.target_camera}</b> · {ev.type}
                      </span>
                      <button
                        onClick={() => api.clearEvent(ev.event_id)}
                        style={{ background: 'none', border: 'none', color: '#fb7185', fontSize: 11 }}
                      >
                        清除
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </aside>
        )}
      </main>

      {toast && (
        <div
          style={{
            position: 'fixed',
            bottom: 20,
            right: 20,
            background: '#0f172a',
            border: '1px solid #38bdf8',
            color: '#e0f2fe',
            padding: '10px 16px',
            borderRadius: 8,
            fontSize: 13,
            boxShadow: '0 8px 30px rgba(0,0,0,0.6)',
            zIndex: 100,
          }}
        >
          {toast}
        </div>
      )}
    </div>
  );
}

const cardStyle: React.CSSProperties = {
  background: '#0d1424',
  border: '1px solid #1e2d4a',
  borderRadius: 10,
  padding: 12,
};

const selectStyle: React.CSSProperties = {
  background: '#081020',
  color: '#e2e8f0',
  border: '1px solid #26395c',
  borderRadius: 6,
  padding: '5px 8px',
  fontSize: 12,
};

function btnStyle(bg: string, color: string): React.CSSProperties {
  return {
    display: 'inline-flex',
    alignItems: 'center',
    gap: 5,
    background: bg,
    color,
    border: `1px solid ${color}44`,
    borderRadius: 6,
    padding: '5px 10px',
    fontSize: 12,
    fontWeight: 600,
  };
}

const Badge: React.FC<{ ok: boolean; label: string }> = ({ ok, label }) => (
  <span
    style={{
      display: 'inline-flex',
      alignItems: 'center',
      gap: 6,
      padding: '3px 9px',
      borderRadius: 99,
      background: ok ? 'rgba(16,185,129,0.14)' : 'rgba(245,158,11,0.14)',
      border: `1px solid ${ok ? '#10b98166' : '#f59e0b66'}`,
      color: ok ? '#6ee7b7' : '#fcd34d',
      fontWeight: 700,
      fontSize: 11,
    }}
  >
    <span style={{ width: 6, height: 6, borderRadius: '50%', background: ok ? '#10b981' : '#f59e0b' }} />
    {label}
  </span>
);

const TabBtn: React.FC<{ active: boolean; onClick: () => void; icon: React.ReactNode; label: string }> = ({
  active,
  onClick,
  icon,
  label,
}) => (
  <button
    onClick={onClick}
    style={{
      display: 'inline-flex',
      alignItems: 'center',
      gap: 6,
      padding: '6px 12px',
      borderRadius: 7,
      fontSize: 12,
      fontWeight: 700,
      background: active ? '#152946' : 'transparent',
      color: active ? '#38bdf8' : '#94a3b8',
      border: active ? '1px solid #38bdf866' : '1px solid transparent',
    }}
  >
    {icon} {label}
  </button>
);
