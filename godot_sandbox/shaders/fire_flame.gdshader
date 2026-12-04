shader_type spatial;
render_mode blend_add, depth_draw_never, cull_disabled, unshaded;

uniform sampler2D flame_tex : source_color;
uniform float intensity = 4.2;
uniform float flicker_speed = 9.0;

void vertex() {
    // Cylindrical/camera-facing billboard for volumetric look
    MODELVIEW_MATRIX = VIEW_MATRIX * mat4(
        INV_VIEW_MATRIX[0],
        INV_VIEW_MATRIX[1],
        INV_VIEW_MATRIX[2],
        MODEL_MATRIX[3]
    );
    MODELVIEW_MATRIX = MODELVIEW_MATRIX * mat4(
        vec4(length(MODEL_MATRIX[0].xyz), 0.0, 0.0, 0.0),
        vec4(0.0, length(MODEL_MATRIX[1].xyz), 0.0, 0.0),
        vec4(0.0, 0.0, length(MODEL_MATRIX[2].xyz), 0.0),
        vec4(0.0, 0.0, 0.0, 1.0)
    );
}

void fragment() {
    vec2 uv = UV;
    float sway = sin(TIME * flicker_speed + uv.y * 8.0) * 0.06 * (1.0 - uv.y);
    uv.x = clamp(uv.x + sway, 0.0, 1.0);
    vec4 tex = texture(flame_tex, uv);
    float pulse = 0.85 + 0.25 * sin(TIME * (flicker_speed * 1.4));
    ALBEDO = tex.rgb * intensity * pulse;
    ALPHA = tex.a * (0.85 + 0.15 * pulse);
}
