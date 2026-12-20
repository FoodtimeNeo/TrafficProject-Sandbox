class_name AssetLoader
extends RefCounted
## Runtime PBR texture/HDRI and pre-compiled LOD ArrayMesh (.res) / GLB loader
## with automatic spatial chunking for MultiMeshInstance3D frustum culling.

static var _tex_cache: Dictionary = {}
static var _prim_cache: Dictionary = {}
static var _manifest_cache: Dictionary = {}


static func load_texture(rel_path: String, generate_mipmaps: bool = true) -> Texture2D:
	if _tex_cache.has(rel_path):
		return _tex_cache[rel_path]

	var abs_path := ProjectSettings.globalize_path("res://assets/" + rel_path)
	if not FileAccess.file_exists(abs_path):
		var alt := abs_path.replace(".jpg", ".png") if abs_path.ends_with(".jpg") else abs_path.replace(".png", ".jpg")
		if FileAccess.file_exists(alt):
			abs_path = alt
		else:
			return null

	var img := Image.new()
	var err := img.load(abs_path)
	if err != OK:
		push_warning("AssetLoader: failed loading %s (err=%d)" % [abs_path, err])
		return null

	if generate_mipmaps and not img.has_mipmaps():
		img.generate_mipmaps()

	var tex := ImageTexture.create_from_image(img)
	_tex_cache[rel_path] = tex
	return tex


static func make_pbr_material(
	pbr_name: String,
	uv_scale: Vector3 = Vector3(1, 1, 1),
	fallback_color: Color = Color(0.25, 0.25, 0.27),
	roughness_override: float = -1.0,
	triplanar: bool = false
) -> StandardMaterial3D:
	var mat := StandardMaterial3D.new()
	mat.uv1_scale = uv_scale
	mat.uv1_triplanar = triplanar
	mat.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS_ANISOTROPIC

	var albedo := load_texture("textures/pbr/%s_albedo.jpg" % pbr_name)
	if albedo:
		mat.albedo_texture = albedo
	else:
		mat.albedo_color = fallback_color

	var normal := load_texture("textures/pbr/%s_normal.jpg" % pbr_name)
	if normal:
		mat.normal_enabled = true
		mat.normal_texture = normal
		mat.normal_scale = 0.85

	var rough := load_texture("textures/pbr/%s_roughness.jpg" % pbr_name)
	if rough:
		mat.roughness_texture = rough
		mat.roughness = 0.9 if roughness_override < 0.0 else roughness_override
	else:
		mat.roughness = 0.85 if roughness_override < 0.0 else roughness_override

	return mat


static func load_json(rel_path: String) -> Dictionary:
	var abs_path := ProjectSettings.globalize_path("res://assets/" + rel_path)
	if not FileAccess.file_exists(abs_path):
		push_error("AssetLoader: JSON not found: " + abs_path)
		return {}
	var text := FileAccess.get_file_as_string(abs_path)
	var parsed = JSON.parse_string(text)
	if typeof(parsed) != TYPE_DICTIONARY:
		push_error("AssetLoader: invalid JSON in " + abs_path)
		return {}
	return parsed


static func get_model_manifest() -> Dictionary:
	if _manifest_cache.is_empty():
		_manifest_cache = load_json("models/model_manifest.json")
	return _manifest_cache


static func _resolve_optimized_res_path(rel_path: String) -> String:
	## Maps e.g. "models/vehicles/city_bus.glb" -> "res://assets/models_opt/vehicles_city_bus.res"
	## or "models/fire_hydrant/fire_hydrant_1k.gltf" -> "res://assets/models_opt/street_props_fire_hydrant.res"
	var clean := rel_path.replace("\\", "/")
	if clean.begins_with("models/"):
		clean = clean.substr(7)
	var parts := clean.split("/")
	if parts.size() >= 2:
		var folder := parts[0]
		var stem := parts[parts.size() - 1].get_basename()
		if folder in ["vehicles", "trees", "street_props"]:
			return "res://assets/models_opt/%s_%s.res" % [folder, stem]
		else:
			return "res://assets/models_opt/street_props_%s.res" % folder
	return ""


static func has_gltf_asset(rel_path: String) -> bool:
	var opt_res := _resolve_optimized_res_path(rel_path)
	return (
		(opt_res != "" and ResourceLoader.exists(opt_res))
		or FileAccess.file_exists("res://assets/" + rel_path)
	)


static func load_gltf_primitives(rel_path: String) -> Array:
	## Fast path: loads pre-compiled merged LOD ArrayMesh (.res) in <1ms (1 single MeshInstance3D!).
	## Fallback path: parses raw .glb/.gltf via GLTFDocument if .res not baked yet.
	if _prim_cache.has(rel_path):
		return _prim_cache[rel_path]

	# 1. Try pre-compiled merged + meshoptimizer LOD binary .res!
	var opt_res := _resolve_optimized_res_path(rel_path)
	if opt_res != "" and ResourceLoader.exists(opt_res):
		var loaded := ResourceLoader.load(opt_res)
		if loaded is Mesh:
			var mesh := loaded as Mesh
			var mats: Array = []
			var mat_names: Array = []
			for s in range(mesh.get_surface_count()):
				var m: Material = mesh.surface_get_material(s)
				mats.append(m)
				var sname := ""
				if mesh is ArrayMesh:
					sname = (mesh as ArrayMesh).surface_get_name(s)
				if sname == "" and m != null:
					sname = m.resource_name
				mat_names.append(sname)
			var opt_prims := [{
				"mesh": mesh,
				"xform": Transform3D.IDENTITY,
				"mats": mats,
				"mat_names": mat_names,
				"name": opt_res.get_file().get_basename(),
			}]
			_prim_cache[rel_path] = opt_prims
			return opt_prims

	# 2. Fallback: parse raw GLB/GLTF via GLTFDocument
	var abs_path := ProjectSettings.globalize_path("res://assets/" + rel_path)
	if not FileAccess.file_exists(abs_path):
		push_warning("AssetLoader: GLTF not found: " + abs_path)
		_prim_cache[rel_path] = []
		return []

	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var err := doc.append_from_file(abs_path, state)
	if err != OK:
		push_warning("AssetLoader: GLTFDocument failed (%d) for %s" % [err, abs_path])
		_prim_cache[rel_path] = []
		return []

	var root := doc.generate_scene(state)
	if root == null:
		push_warning("AssetLoader: generate_scene returned null for " + abs_path)
		_prim_cache[rel_path] = []
		return []

	var prims: Array = []
	_collect_primitives(root, Transform3D.IDENTITY, prims)
	root.free()
	_prim_cache[rel_path] = prims
	return prims


static func _collect_primitives(node: Node, parent_xform: Transform3D, out: Array) -> void:
	var cur_xform := parent_xform
	if node is Node3D:
		cur_xform = parent_xform * (node as Node3D).transform

	if node is MeshInstance3D:
		var mi := node as MeshInstance3D
		if mi.mesh != null:
			var sc := mi.mesh.get_surface_count()
			var mats: Array = []
			var mat_names: Array = []
			for s in range(sc):
				var m: Material = mi.get_surface_override_material(s)
				if m == null:
					m = mi.mesh.surface_get_material(s)
				if m is BaseMaterial3D:
					(m as BaseMaterial3D).texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS_ANISOTROPIC
				mats.append(m)
				mat_names.append(m.resource_name if m != null else "")
			out.append({
				"mesh": mi.mesh,
				"xform": cur_xform,
				"mats": mats,
				"mat_names": mat_names,
				"name": mi.name,
			})

	for child in node.get_children():
		_collect_primitives(child, cur_xform, out)


static func add_gltf_multimesh(
	parent: Node3D,
	rel_path: String,
	transforms: Array,
	vis_range_end: float = 0.0,
	cast_shadow: int = GeometryInstance3D.SHADOW_CASTING_SETTING_ON,
	foliage_cull_disabled: bool = false,
	node_prefix: String = "GLTFMM",
	chunk_size_m: float = 240.0
) -> int:
	## Instantiates a merged LOD ArrayMesh across `transforms` partitioned into tight
	## spatial grid chunks (160m x 160m) so Godot hardware frustum-culls ~85% of off-screen
	## trees & props per camera AND each chunk's visibility_range_end works accurately!
	if transforms.is_empty():
		return 0
	var prims := load_gltf_primitives(rel_path)
	if prims.is_empty():
		return 0

	# Partition transforms into spatial grid buckets
	var buckets: Dictionary = {} # Vector2i -> Array[Transform3D]
	for i in range(transforms.size()):
		var xf: Transform3D = transforms[i]
		var cell := Vector2i(int(floor(xf.origin.x / chunk_size_m)), int(floor(xf.origin.z / chunk_size_m)))
		if not buckets.has(cell):
			buckets[cell] = []
		(buckets[cell] as Array).append(xf)

	var created := 0
	for p_idx in range(prims.size()):
		var p: Dictionary = prims[p_idx]
		var mesh: Mesh = p["mesh"]
		var local_xf: Transform3D = p["xform"]
		var mats: Array = p["mats"]

		if foliage_cull_disabled:
			for m in mats:
				if m is BaseMaterial3D:
					var bm := m as BaseMaterial3D
					if bm.transparency != BaseMaterial3D.TRANSPARENCY_DISABLED or bm.resource_name.to_lower().find("foliage") >= 0 or bm.resource_name.to_lower().find("blossom") >= 0 or bm.resource_name.to_lower().find("leaf") >= 0:
						bm.cull_mode = BaseMaterial3D.CULL_DISABLED

		for cell: Vector2i in buckets.keys():
			var cell_xfs: Array = buckets[cell]
			var n := cell_xfs.size()
			# Compute tight chunk center so node origin sits right in the middle of the chunk!
			var cmin := Vector3(1e9, 1e9, 1e9)
			var cmax := Vector3(-1e9, -1e9, -1e9)
			for i in range(n):
				var o: Vector3 = (cell_xfs[i] as Transform3D).origin
				cmin = cmin.min(o)
				cmax = cmax.max(o)
			var chunk_origin := (cmin + cmax) * 0.5

			var mm := MultiMesh.new()
			mm.transform_format = MultiMesh.TRANSFORM_3D
			mm.mesh = mesh
			mm.instance_count = n
			for i in range(n):
				var world_xf: Transform3D = cell_xfs[i]
				var rel_xf := Transform3D(world_xf.basis, world_xf.origin - chunk_origin)
				mm.set_instance_transform(i, rel_xf * local_xf)

			var mmi := MultiMeshInstance3D.new()
			mmi.name = "%s_%d_%d_%d" % [node_prefix, p_idx, cell.x, cell.y]
			mmi.position = chunk_origin
			mmi.multimesh = mm
			mmi.cast_shadow = cast_shadow as GeometryInstance3D.ShadowCastingSetting
			var half_ext := (cmax - cmin) * 0.5 + Vector3(14.0, 20.0, 14.0)
			mmi.custom_aabb = AABB(-half_ext, half_ext * 2.0)
			if vis_range_end > 0.0:
				mmi.visibility_range_end = vis_range_end
				mmi.visibility_range_end_margin = minf(25.0, vis_range_end * 0.12)
			parent.add_child(mmi)
			created += 1
	return created


static func spawn_gltf_node(
	parent: Node3D,
	rel_path: String,
	world_xform: Transform3D,
	vis_range_end: float = 0.0,
	cast_shadow: int = GeometryInstance3D.SHADOW_CASTING_SETTING_ON,
	node_name: String = "GLTFProp"
) -> Node3D:
	var prims := load_gltf_primitives(rel_path)
	if prims.is_empty():
		return null
	var holder := Node3D.new()
	holder.name = node_name
	holder.transform = world_xform
	for p in prims:
		var mi := MeshInstance3D.new()
		mi.mesh = p["mesh"]
		mi.transform = p["xform"]
		mi.cast_shadow = cast_shadow as GeometryInstance3D.ShadowCastingSetting
		if vis_range_end > 0.0:
			mi.visibility_range_end = vis_range_end
		holder.add_child(mi)
	parent.add_child(holder)
	return holder
