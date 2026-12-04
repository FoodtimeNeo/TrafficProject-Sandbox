shader_type spatial;
render_mode blend_mix, depth_draw_opaque, cull_disabled, diffuse_burley, specular_schlick_ggx;

uniform vec3 shallow_color : source_color = vec3(0.07, 0.24, 0.34);
uniform vec3 deep_color : source_color = vec3(0.02, 0.10, 0.18);
uniform float wave_speed = 0.45;
uniform float roughness_val : hint_range(0.0, 1.0) = 0.10;

varying vec3 world_pos;

void vertex() {
    world_pos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

float hash21(vec2 p) {
    p = fract(p * vec2(234.34, 435.345));
    p += dot(p, p + 34.23);
    return fract(p.x * p.y);
}

float noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = hash21(i);
    float b = hash21(i + vec2(1.0, 0.0));
    float c = hash21(i + vec2(0.0, 1.0));
    float d = hash21(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

void fragment() {
    vec2 wp = world_pos.xz * 0.16;
    float t = TIME * wave_speed;
    float n1 = noise(wp * 1.4 + vec2(t * 0.3, t * 0.9));
    float n2 = noise(wp * 3.1 + vec2(-t * 0.5, t * 0.6));
    float h = (n1 + n2) * 0.5;

    float fresnel = pow(1.0 - clamp(dot(NORMAL, VIEW), 0.0, 1.0), 3.0);
    ALBEDO = mix(deep_color, shallow_color, clamp(h * 0.55 + fresnel * 0.55, 0.0, 1.0));
    METALLIC = 0.12;
    ROUGHNESS = roughness_val + 0.07 * h;
    SPECULAR = 0.72;
}
