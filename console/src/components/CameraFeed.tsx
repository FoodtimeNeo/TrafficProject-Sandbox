import React, { useEffect, useRef, useState } from 'react';
import { ActiveEventGT, CameraFlowStats, CameraMeta, StreamStatus } from '../types';

interface Props {
  camera: CameraMeta;
  stream?: StreamStatus;
  flow?: CameraFlowStats;
  events: ActiveEventGT[];
  useWebRTC: boolean;
  showBBox: boolean;
  selected?: boolean;
  onSelect?: () => void;
  onCopyRtsp?: (url: string) => void;
}

export const CameraFeed: React.FC<Props> = ({
  camera,
  stream,
  flow,
  events,
  useWebRTC,
  showBBox,
  selected,
  onSelect,
  onCopyRtsp,
}) => {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [webrtcOk, setWebrtcOk] = useState(false);
  const [snapTick, setSnapTick] = useState(0);
  const [imgErr, setImgErr] = useState(false);

  // Low-latency MediaMTX WebRTC WHEP playback when enabled (for focused & 4/9 grid views)
  useEffect(() => {
    if (!useWebRTC) {
      setWebrtcOk(false);
      return;
    }
    let cancelled = false;
    let pc: RTCPeerConnection | null = null;

    const connect = async () => {
      try {
        pc = new RTCPeerConnection();
        pc.addTransceiver('video', { direction: 'recvonly' });
        pc.ontrack = (evt) => {
          if (!cancelled && videoRef.current && evt.streams[0]) {
            videoRef.current.srcObject = evt.streams[0];
            setWebrtcOk(true);
          }
        };
        const offer = await pc.createOffer();
        await pc.setLocalDescription(offer);
        const res = await fetch(camera.webrtc_url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/sdp' },
          body: offer.sdp,
        });
        if (!res.ok) throw new Error('WHEP rejected');
        const answerSdp = await res.text();
        if (!cancelled) {
          await pc.setRemoteDescription({ type: 'answer', sdp: answerSdp });
        }
      } catch {
        if (!cancelled) setWebrtcOk(false);
      }
    };

    connect();
    return () => {
      cancelled = true;
      if (pc) pc.close();
    };
  }, [camera.webrtc_url, useWebRTC]);

  // Efficient JPEG snapshot polling fallback (used for 16/30 full video wall & before WebRTC locks)
  useEffect(() => {
    if (useWebRTC && webrtcOk) return;
    const intervalMs = useWebRTC ? 800 : 1200;
    const id = window.setInterval(() => {
      setSnapTick((t) => t + 1);
      setImgErr(false);
    }, intervalMs);
    return () => window.clearInterval(id);
  }, [useWebRTC, webrtcOk]);

  const camEvents = events.filter((e) => e.visible_cameras.includes(camera.id));
  const hasAlert = camEvents.length > 0;

  return (
    <div
      onClick={onSelect}
      style={{
        position: 'relative',
        background: '#050810',
        border: hasAlert
          ? '2px solid #f43f5e'
          : selected
            ? '2px solid #38bdf8'
            : '1px solid #1e2d4a',
        borderRadius: 8,
        overflow: 'hidden',
        aspectRatio: '16 / 9',
        cursor: onSelect ? 'pointer' : 'default',
        boxShadow: hasAlert ? '0 0 14px rgba(244,63,94,0.45)' : 'none',
      }}
    >
      {useWebRTC && webrtcOk ? (
        <video
          ref={videoRef}
          autoPlay
          muted
          playsInline
          style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }}
        />
      ) : (
        !imgErr && (
          <img
            src={`/api/cameras/${camera.id}/snapshot.jpg?t=${snapTick}`}
            alt={camera.name}
            onError={() => setImgErr(true)}
            style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }}
          />
        )
      )}

      {imgErr && !(useWebRTC && webrtcOk) && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            color: '#64748b',
            fontSize: 12,
          }}
        >
          <div style={{ fontWeight: 700, color: '#94a3b8' }}>{camera.code} · {camera.name}</div>
          <div style={{ marginTop: 4 }}>等待 Godot 沙盘推流…</div>
        </div>
      )}

      {/* Optional Ground Truth 2D Bounding Boxes */}
      {showBBox &&
        camEvents.map((ev) => {
          const box = ev.bboxes_norm[camera.id];
          if (!box) return null;
          const [x1, y1, x2, y2] = box;
          return (
            <div
              key={ev.event_id}
              style={{
                position: 'absolute',
                left: `${x1 * 100}%`,
                top: `${y1 * 100}%`,
                width: `${Math.max(4, (x2 - x1) * 100)}%`,
                height: `${Math.max(4, (y2 - y1) * 100)}%`,
                border: '2px solid #f43f5e',
                background: 'rgba(244,63,94,0.12)',
                pointerEvents: 'none',
              }}
            >
              <span
                style={{
                  position: 'absolute',
                  top: -18,
                  left: 0,
                  background: '#f43f5e',
                  color: '#fff',
                  fontSize: 10,
                  padding: '1px 5px',
                  borderRadius: 3,
                  whiteSpace: 'nowrap',
                  fontWeight: 700,
                }}
              >
                GT: {ev.type}
              </span>
            </div>
          );
        })}

      {/* Bottom Telemetry Strip */}
      <div
        style={{
          position: 'absolute',
          left: 0,
          right: 0,
          bottom: 0,
          padding: '4px 8px',
          background: 'linear-gradient(transparent, rgba(4,8,18,0.92))',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          fontSize: 11,
          gap: 6,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
          <span
            style={{
              width: 7,
              height: 7,
              borderRadius: '50%',
              background: stream?.ffmpeg_alive ? '#10b981' : '#f59e0b',
              flexShrink: 0,
            }}
          />
          <span style={{ fontWeight: 700, color: '#e2e8f0', whiteSpace: 'nowrap' }}>{camera.code}</span>
          <span style={{ color: '#94a3b8', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {camera.name}
          </span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
          {flow && (
            <span style={{ color: '#7dd3fc', fontVariantNumeric: 'tabular-nums' }}>
              {flow.vehicles_in_view}车 · {flow.avg_speed_kmh}km/h
            </span>
          )}
          <span style={{ color: '#a7f3d0', fontVariantNumeric: 'tabular-nums' }}>
            {(stream?.fps ?? 0).toFixed(0)}fps
          </span>
          {onCopyRtsp && (
            <button
              onClick={(e) => {
                e.stopPropagation();
                onCopyRtsp(camera.rtsp_url);
              }}
              title={`复制 ${camera.rtsp_url}`}
              style={{
                background: 'rgba(56,189,248,0.16)',
                border: '1px solid rgba(56,189,248,0.45)',
                color: '#7dd3fc',
                borderRadius: 4,
                padding: '1px 5px',
                fontSize: 10,
              }}
            >
              RTSP
            </button>
          )}
        </div>
      </div>

      {hasAlert && (
        <div
          style={{
            position: 'absolute',
            top: 8,
            right: 8,
            background: '#e11d48',
            color: '#fff',
            fontSize: 10,
            fontWeight: 700,
            padding: '2px 7px',
            borderRadius: 4,
          }}
        >
          事件告警 ({camEvents.length})
        </div>
      )}
    </div>
  );
};
