export interface CameraMeta {
  id: string;
  code: string;
  index: number;
  zone: 'north' | 'tunnel' | 'south' | 'urban';
  name: string;
  primary_road: string;
  blueprint_xy: [number, number];
  position: [number, number, number];
  look_at: [number, number, number];
  yaw_bp_deg: number;
  pitch_deg: number;
  hfov_deg: number;
  range_m: number;
  rtsp_url: string;
  webrtc_url: string;
}

export interface RoadMeta {
  id: string;
  name: string;
  type: string;
  lanes_per_dir: number;
  lane_width: number;
  bidirectional: boolean;
  points: [number, number, number][];
}

export interface NodeMeta {
  id: string;
  name: string;
  kind: string;
  position: [number, number, number];
}

export interface RoadNetwork {
  name: string;
  dimensions_m: [number, number];
  camera_count: number;
  nodes: NodeMeta[];
  roads: RoadMeta[];
  cameras: CameraMeta[];
}

export interface StreamStatus {
  cam_id: string;
  rtsp_url: string;
  webrtc_url: string;
  ffmpeg_alive: boolean;
  receiving_frames: boolean;
  fps: number;
  frames_received: number;
  frames_pushed: number;
  restarts: number;
}

export interface CameraFlowStats {
  cam_id: string;
  vehicles_in_view: number;
  avg_speed_kmh: number;
  occupancy_pct: number;
  flow_veh_per_min: number;
}

export interface ActiveEventGT {
  event_id: string;
  type: string;
  subtype: string;
  target_camera: string;
  segment_id: string;
  description: string;
  world_pos: [number, number, number];
  blueprint_xy: [number, number];
  started_at_sim_s: number;
  duration_s: number;
  visible_cameras: string[];
  bboxes_norm: Record<string, [number, number, number, number]>;
}

export interface VehicleDot {
  id: number;
  type: string;
  x: number;
  y_bp: number;
  speed_kmh: number;
  anomaly: boolean;
}

export interface SandboxState {
  godot_connected: boolean;
  frame_bus_connected: boolean;
  telemetry: {
    fps: number;
    frames_sent: number;
    frames_dropped: number;
    stream_target_fps: number;
    osd_enabled: boolean;
    environment: {
      time_of_day: number;
      weather: 'clear' | 'overcast' | 'rain' | 'fog';
      auto_cycle: boolean;
    };
    traffic: {
      sim_time_s?: number;
      active_vehicles: number;
      avg_network_speed_kmh: number;
      traffic_density?: number;
      signals?: Record<string, { ns: string; ew: string }>;
      camera_flows: Record<string, CameraFlowStats>;
      vehicles: VehicleDot[];
    };
    active_events: ActiveEventGT[];
  };
  streams: Record<string, StreamStatus>;
  scenario: {
    active_scenario: string | null;
    current_step: number;
    total_steps: number;
  };
}

export interface ScenarioInfo {
  id: string;
  name: string;
  description: string;
  steps: number;
}
