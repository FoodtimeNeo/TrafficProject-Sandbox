class_name WeatherTimeController
extends Node3D
## High-Realism Dynamic Time-of-Day & Weather Engine (v2).
## Uses real Poly Haven 360-degree HDRI skyboxes (PanoramaSkyMaterial) for natural clouds
## and realistic metallic/glass/wet-asphalt IBL reflections, plus SSR, SSAO, ACES Filmic,
## GPU rain curtains, and Vulkan Volumetric Fog.

var time_of_day: float = 10.5
var auto_cycle: bool = false
var time_scale_h_per_min: float = 0.5
var weather_mode: String = "clear"

var _world_env: WorldEnvironment
var _env: Environment
var _pano_mat: PanoramaSkyMaterial
var _proc_mat: ProceduralSkyMaterial
var _sky: Sky
var _sun: DirectionalLight3D
var _road_builder: RoadBuilder
var _rain_particles: GPUParticles3D

var _hdri_day: Texture2D
var _hdri_dusk: Texture2D

var current_night_factor: float = 0.0
var current_wetness: float = 0.0


func initialize(road_builder: RoadBuilder) -> void:
	_road_builder = road_builder
	_hdri_day = AssetLoader.load_texture("hdri/sky_day.hdr", false)
	_hdri_dusk = AssetLoader.load_texture("hdri/sky_dusk.hdr", false)

	_world_env = WorldEnvironment.new()
	_world_env.name = "SandboxEnvironment"
	_env = Environment.new()
	_env.background_mode = Environment.BG_SKY
	_sky = Sky.new()

	_proc_mat = ProceduralSkyMaterial.new()
	_proc_mat.sky_top_color = Color(0.14, 0.38, 0.74)
	_proc_mat.sky_horizon_color = Color(0.62, 0.74, 0.86)
	_proc_mat.ground_bottom_color = Color(0.14, 0.16, 0.18)
	_proc_mat.ground_horizon_color = Color(0.45, 0.50, 0.54)

	if _hdri_day:
		_pano_mat = PanoramaSkyMaterial.new()
		_pano_mat.panorama = _hdri_day
		_sky.sky_material = _pano_mat
	else:
		_sky.sky_material = _proc_mat

	_env.sky = _sky

	# Cinematic PBR Post-Processing: ACES Filmic + SSR + SSAO + Subtle HDR Bloom
	_env.tonemap_mode = Environment.TONE_MAPPER_ACES
	_env.tonemap_exposure = 1.02
	_env.tonemap_white = 6.0
	_env.glow_enabled = true
	_env.glow_intensity = 0.52
	_env.glow_bloom = 0.14
	_env.glow_hdr_threshold = 1.25
	_env.ssao_enabled = true
	_env.ssao_radius = 1.8
	_env.ssao_intensity = 1.65
	_env.ssr_enabled = true
	_env.ssr_max_steps = 48
	_env.ssr_fade_in = 0.15
	_env.ssr_fade_out = 2.0
	_env.adjustment_enabled = true
	_env.adjustment_contrast = 1.08
	_env.adjustment_saturation = 1.06

	_env.fog_enabled = true
	_env.fog_mode = Environment.FOG_MODE_EXPONENTIAL
	_env.fog_density = 0.00048
	_env.fog_light_color = Color(0.68, 0.76, 0.86)
	_env.fog_aerial_perspective = 0.45
	_env.volumetric_fog_enabled = false
	_world_env.environment = _env
	add_child(_world_env)

	_sun = DirectionalLight3D.new()
	_sun.name = "SunLight"
	_sun.shadow_enabled = true
	_sun.directional_shadow_mode = DirectionalLight3D.SHADOW_PARALLEL_2_SPLITS
	_sun.directional_shadow_max_distance = 195.0
	_sun.directional_shadow_blend_splits = true
	_sun.shadow_bias = 0.04
	_sun.shadow_normal_bias = 1.1
	add_child(_sun)

	_build_rain_system()
	apply_state()


func _build_rain_system() -> void:
	_rain_particles = GPUParticles3D.new()
	_rain_particles.name = "GlobalRain"
	_rain_particles.position = Vector3(0.0, 52.0, 0.0)
	_rain_particles.amount = 7500
	_rain_particles.lifetime = 1.7
	_rain_particles.visibility_aabb = AABB(Vector3(-500, -70, -400), Vector3(1000, 120, 800))
	_rain_particles.emitting = false

	var pm := ParticleProcessMaterial.new()
	pm.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
	pm.emission_box_extents = Vector3(460.0, 10.0, 340.0)
	pm.direction = Vector3(0.08, -1.0, 0.04)
	pm.spread = 2.5
	pm.initial_velocity_min = 30.0
	pm.initial_velocity_max = 38.0
	pm.gravity = Vector3(0, -10.0, 0)
	_rain_particles.process_material = pm

	var q := QuadMesh.new()
	q.size = Vector2(0.045, 1.55)
	var rmat := StandardMaterial3D.new()
	rmat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	rmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	rmat.albedo_color = Color(0.76, 0.85, 0.96, 0.38)
	rmat.billboard_mode = BaseMaterial3D.BILLBOARD_FIXED_Y
	q.material = rmat
	_rain_particles.draw_pass_1 = q
	add_child(_rain_particles)


func set_environment_params(hour: float, weather: String, cycle: bool) -> void:
	time_of_day = fposmod(hour, 24.0)
	weather_mode = weather
	auto_cycle = cycle
	apply_state()


func step(delta: float) -> void:
	if auto_cycle:
		time_of_day = fposmod(time_of_day + delta * (time_scale_h_per_min / 60.0), 24.0)
		apply_state()


func apply_state() -> void:
	var sun_angle_deg := (time_of_day - 6.0) / 12.0 * 180.0
	var elev_rad := deg_to_rad(sun_angle_deg)
	var sun_sin := sin(elev_rad)

	_sun.rotation_degrees = Vector3(-clampf(sun_angle_deg, 10.0, 170.0), -36.0, 0.0)
	current_night_factor = clampf(1.0 - (sun_sin + 0.12) / 0.42, 0.0, 1.0)
	var dusk_factor := clampf(1.0 - absf(sun_sin - 0.12) / 0.28, 0.0, 1.0)

	# Switch between real HDRI Day / Dusk panoramas and dark night sky
	if _pano_mat:
		if dusk_factor > 0.45 and _hdri_dusk:
			_pano_mat.panorama = _hdri_dusk
		elif _hdri_day:
			_pano_mat.panorama = _hdri_day
		_pano_mat.energy_multiplier = lerpf(1.05, 0.14, current_night_factor)
		if weather_mode == "overcast":
			_pano_mat.energy_multiplier *= 0.65
		elif weather_mode == "rain":
			_pano_mat.energy_multiplier *= lerpf(0.48, 0.72, current_night_factor)
		elif weather_mode == "fog":
			_pano_mat.energy_multiplier *= 0.58

	var sun_col := Color(1.0, 0.96, 0.90).lerp(Color(1.0, 0.54, 0.26), dusk_factor)
	var day_energy := clampf(sun_sin * 1.55, 0.0, 1.48)
	var fog_col := Color(0.70, 0.78, 0.88).lerp(Color(0.84, 0.52, 0.34), dusk_factor * 0.7)
	fog_col = fog_col.lerp(Color(0.05, 0.07, 0.12), current_night_factor)

	var target_wet := 0.0
	var fog_d := 0.00042
	_rain_particles.emitting = false
	_env.volumetric_fog_enabled = false

	match weather_mode:
		"overcast":
			day_energy *= 0.48
			fog_d = 0.0014
			fog_col = Color(0.56, 0.60, 0.65).lerp(Color(0.05, 0.06, 0.10), current_night_factor)
		"rain":
			day_energy *= 0.35
			target_wet = 1.0
			fog_d = 0.0026
			fog_col = Color(0.42, 0.48, 0.55).lerp(Color(0.04, 0.06, 0.09), current_night_factor)
			_rain_particles.emitting = true
		"fog":
			day_energy *= 0.42
			target_wet = 0.35
			fog_d = 0.0110
			fog_col = Color(0.76, 0.79, 0.82).lerp(Color(0.08, 0.10, 0.14), current_night_factor)
			_env.volumetric_fog_enabled = true
			_env.volumetric_fog_density = 0.022
			_env.volumetric_fog_albedo = fog_col

	current_wetness = target_wet
	# Enable expensive Screen-Space Reflections dynamically when roads are wet for rain mirror realism
	_env.ssr_enabled = target_wet > 0.20
	_env.ssr_max_steps = 24
	_sun.light_color = sun_col
	_sun.light_energy = maxf(0.10, day_energy) if current_night_factor < 0.92 else 0.22
	if current_night_factor > 0.85:
		_sun.light_color = Color(0.52, 0.68, 0.95) # Crisp moonlight rim lighting

	_env.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	_env.ambient_light_color = Color(0.16, 0.22, 0.34)
	_env.ambient_light_sky_contribution = lerpf(0.88, 0.45, current_night_factor)
	_env.ambient_light_energy = lerpf(0.84, 0.52, current_night_factor)
	_env.reflected_light_source = Environment.REFLECTION_SOURCE_SKY
	_env.fog_density = fog_d
	_env.fog_light_color = fog_col

	if _road_builder:
		_road_builder.set_night_factor(current_night_factor, current_wetness)


func get_state() -> Dictionary:
	return {
		"time_of_day": snappedf(time_of_day, 0.05),
		"weather": weather_mode,
		"auto_cycle": auto_cycle,
		"night_factor": snappedf(current_night_factor, 0.02),
		"wetness": snappedf(current_wetness, 0.02),
	}
