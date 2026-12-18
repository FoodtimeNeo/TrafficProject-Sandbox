import React from 'react';
import { ActiveEventGT, CameraMeta, RoadNetwork, VehicleDot } from '../types';

interface Props {
  network: RoadNetwork;
  vehicles: VehicleDot[];
  events: ActiveEventGT[];
  signals?: Record<string, { ns: string; ew: string }>;
  selectedCameraId: string;
  onSelectCamera: (cam: CameraMeta) => void;
}

const ZONE_COLORS: Record<string, string> = {
  north: '#22d3ee',
  tunnel: '#fb923c',
  south: '#34d399',
  urban: '#c084fc',
};

export const TacticalMap: React.FC<Props> = ({
  network,
  vehicles,
  events,
  signals,
  selectedCameraId,
  onSelectCamera,
}) => {
  // SVG world space: X in [-485, +485], Y_svg = -Y_bp = Z_godot in [-345, +345]
  const toSvg = (x: number, yBp: number) => ({ sx: x, sy: -yBp });

  const makeWedgePath = (cam: CameraMeta) => {
    const [x, yBp] = cam.blueprint_xy;
    const r = cam.range_m * 0.92;
    const half = (cam.hfov_deg * Math.PI) / 360;
    const yaw = (cam.yaw_bp_deg * Math.PI) / 180;
    const a1 = yaw - half;
    const a2 = yaw + half;
    const p0 = toSvg(x, yBp);
    const p1 = toSvg(x + r * Math.cos(a1), yBp + r * Math.sin(a1));
    const p2 = toSvg(x + r * Math.cos(a2), yBp + r * Math.sin(a2));
    return `M ${p0.sx} ${p0.sy} L ${p1.sx} ${p1.sy} A ${r} ${r} 0 0 0 ${p2.sx} ${p2.sy} Z`;
  };

  return (
    <div
      style={{
        background: '#080e1c',
        border: '1px solid #1e2d4a',
        borderRadius: 10,
        padding: 10,
        position: 'relative',
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6, fontSize: 12 }}>
        <span style={{ fontWeight: 700, color: '#e2e8f0' }}>
          实时路网态势图 (900m × 640m · 点击任意监控 C01~C30 切换视角与注入事件)
        </span>
        <span style={{ color: '#94a3b8' }}>
          在途车辆: <b style={{ color: '#38bdf8' }}>{vehicles.length}</b> · 活跃事件:{' '}
          <b style={{ color: events.length ? '#f43f5e' : '#10b981' }}>{events.length}</b>
        </span>
      </div>

      <svg
        viewBox="-480 -340 960 680"
        style={{ width: '100%', height: 'auto', display: 'block', background: '#0b1222', borderRadius: 6 }}
      >
        {/* Subtle 100m Grid */}
        {[-400, -300, -200, -100, 0, 100, 200, 300, 400].map((gx) => (
          <line key={`gx${gx}`} x1={gx} y1={-340} x2={gx} y2={340} stroke="#162238" strokeWidth={1} />
        ))}
        {[-300, -200, -100, 0, 100, 200, 300].map((gy) => (
          <line key={`gy${gy}`} x1={-480} y1={gy} x2={480} y2={gy} stroke="#162238" strokeWidth={1} />
        ))}

        {/* River Band (exact formula matching road_builder.gd & frontend roadNetwork.ts) */}
        <path
          d={(() => {
            const left: string[] = [];
            const right: string[] = [];
            for (let i = 0; i <= 72; i++) {
              const z = -345 + (690 * i) / 72;
              const yBp = -z;
              const cx = 85 + 28 * Math.sin(yBp / 150) + 10 * Math.cos(yBp / 75);
              const hw = 50 + 5 * Math.sin(yBp / 90);
              left.push(`${(cx - hw).toFixed(1)} ${z.toFixed(1)}`);
              right.unshift(`${(cx + hw).toFixed(1)} ${z.toFixed(1)}`);
            }
            return `M ${left.join(' L ')} L ${right.join(' L ')} Z`;
          })()}
          fill="#0f314e"
          opacity={0.78}
        />

        {/* East Mountain */}
        <ellipse cx={338} cy={-26} rx={82} ry={108} fill="#193026" stroke="#2f5e48" strokeWidth={2} opacity={0.85} />

        {/* Roads */}
        {network.roads.map((r) => {
          const d = r.points
            .map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${p[0]} ${p[2]}`)
            .join(' ');
          const w = (r.bidirectional ? r.lanes_per_dir * 2 : r.lanes_per_dir) * r.lane_width;
          return (
            <g key={r.id}>
              <path
                d={d}
                fill="none"
                stroke={r.type === 'tunnel' ? '#f59e0b' : '#334155'}
                strokeWidth={w + 3}
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeDasharray={r.type === 'tunnel' ? '8 5' : undefined}
                opacity={0.75}
              />
              <path
                d={d}
                fill="none"
                stroke="#1e293b"
                strokeWidth={w}
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              {r.bidirectional && (
                <path d={d} fill="none" stroke="#eab308" strokeWidth={1.2} opacity={0.7} />
              )}
            </g>
          );
        })}

        {/* Signalized Intersections */}
        {network.nodes
          .filter((n) => n.kind === 'signal')
          .map((n) => {
            const st = signals?.[n.id];
            const col = st?.ns === 'green' ? '#10b981' : st?.ns === 'yellow' ? '#f59e0b' : '#ef4444';
            return (
              <g key={n.id}>
                <rect x={n.position[0] - 11} y={n.position[2] - 11} width={22} height={22} fill="#253147" rx={3} />
                <circle cx={n.position[0]} cy={n.position[2]} r={5} fill={col} stroke="#0f172a" strokeWidth={1.5} />
              </g>
            );
          })}

        {/* Portals */}
        {network.nodes
          .filter((n) => n.kind === 'portal')
          .map((n) => (
            <g key={n.id}>
              <circle cx={n.position[0]} cy={n.position[2]} r={6} fill="#f43f5e" stroke="#ffe4e6" strokeWidth={1.5} />
              <text x={n.position[0]} y={n.position[2] - 10} fill="#fda4af" fontSize={10} textAnchor="middle" fontWeight={700}>
                {n.id}
              </text>
            </g>
          ))}

        {/* 30 Camera FOV Cones */}
        {network.cameras.map((cam) => {
          const isSel = cam.id === selectedCameraId;
          const col = ZONE_COLORS[cam.zone] || '#38bdf8';
          const hasEvt = events.some((e) => e.visible_cameras.includes(cam.id));
          return (
            <g key={cam.id} onClick={() => onSelectCamera(cam)} style={{ cursor: 'pointer' }}>
              <path
                d={makeWedgePath(cam)}
                fill={hasEvt ? '#f43f5e' : col}
                fillOpacity={isSel ? 0.34 : hasEvt ? 0.28 : 0.14}
                stroke={hasEvt ? '#f43f5e' : col}
                strokeWidth={isSel ? 2 : 0.8}
                strokeOpacity={isSel ? 0.95 : 0.45}
              />
            </g>
          );
        })}

        {/* Live Moving Vehicles */}
        {vehicles.map((v) => (
          <circle
            key={v.id}
            cx={v.x}
            cy={-v.y_bp}
            r={v.anomaly ? 4.8 : 2.7}
            fill={v.anomaly ? '#f43f5e' : v.speed_kmh < 8 ? '#fb923c' : '#e0f2fe'}
            opacity={0.92}
          />
        ))}

        {/* Active Incident Rings */}
        {events.map((ev) => (
          <g key={ev.event_id}>
            <circle
              cx={ev.blueprint_xy[0]}
              cy={-ev.blueprint_xy[1]}
              r={16}
              fill="rgba(244,63,94,0.22)"
              stroke="#f43f5e"
              strokeWidth={2.5}
            />
            <text
              x={ev.blueprint_xy[0]}
              y={-ev.blueprint_xy[1] - 20}
              fill="#fda4af"
              fontSize={11}
              fontWeight={700}
              textAnchor="middle"
            >
              {ev.type}
            </text>
          </g>
        ))}

        {/* 30 Clickable Camera Pin Badges */}
        {network.cameras.map((cam) => {
          const [x, yBp] = cam.blueprint_xy;
          const isSel = cam.id === selectedCameraId;
          const col = ZONE_COLORS[cam.zone] || '#38bdf8';
          return (
            <g key={`pin_${cam.id}`} onClick={() => onSelectCamera(cam)} style={{ cursor: 'pointer' }}>
              <circle
                cx={x}
                cy={-yBp}
                r={isSel ? 9.5 : 7}
                fill={isSel ? col : '#0b1222'}
                stroke={col}
                strokeWidth={2}
              />
              <text
                x={x}
                y={-yBp + 3.2}
                fill={isSel ? '#040812' : '#f8fafc'}
                fontSize={7.5}
                fontWeight={800}
                textAnchor="middle"
              >
                {cam.code.replace('C', '')}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
};
