import { RoadNetwork, ScenarioInfo } from './types';

async function reqJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`${res.status} ${txt}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getNetwork: () => reqJson<RoadNetwork>('/api/network'),
  getScenarios: () => reqJson<ScenarioInfo[]>('/api/scenarios'),
  triggerEvent: (body: {
    type: string;
    camera_id: string;
    subtype?: string;
    duration_s?: number;
  }) => reqJson('/api/events/trigger', { method: 'POST', body: JSON.stringify(body) }),
  clearEvent: (eventId: string) => reqJson(`/api/events/${eventId}`, { method: 'DELETE' }),
  clearAllEvents: () => reqJson('/api/events', { method: 'DELETE' }),
  setEnvironment: (body: { time_of_day: number; weather: string; auto_cycle: boolean }) =>
    reqJson('/api/environment', { method: 'POST', body: JSON.stringify(body) }),
  setDensity: (density: number) =>
    reqJson('/api/traffic/density', { method: 'POST', body: JSON.stringify({ density }) }),
  setStreamConfig: (body: { osd_enabled?: boolean; target_fps?: number }) =>
    reqJson('/api/stream/config', { method: 'POST', body: JSON.stringify(body) }),
  focusWindow: (index: number) =>
    reqJson('/api/window/focus', { method: 'POST', body: JSON.stringify({ index }) }),
  startScenario: (id: string) => reqJson(`/api/scenarios/${id}/start`, { method: 'POST' }),
  stopScenario: () => reqJson('/api/scenarios/stop', { method: 'POST' }),
};
