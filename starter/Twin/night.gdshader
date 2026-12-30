shader_type canvas_item;
render_mode unshaded;
// The night over the water of the unpacking screen (NightWater.cs): sky, stars, and the moon in which the Bad Hedgehog stands, black on white as in the mark of the studio.
uniform vec2 size = vec2(2496.0, 1242.0);
uniform vec3 moon = vec3(1700.0, 800.0, 250.0);   // middle and radius, pixels
uniform float u = 1.0;
uniform float clock = 0.0;
uniform float rise = 1.0;                          // how bright it is
uniform vec4 up : source_color = vec4(0.045, 0.035, 0.12, 1.0);
uniform vec4 low : source_color = vec4(0.25, 0.17, 0.52, 1.0);
uniform vec4 pale : source_color = vec4(0.90, 0.85, 1.0, 1.0);
float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
void fragment() {
	vec2 p = UV * size; float high = (size.y - p.y) / u;
	vec3 c = mix(low.rgb, up.rgb, smoothstep(0.0, 620.0, high));
	vec2 cell = floor(p / (54.0 * u)), at = fract(p / (54.0 * u)) - 0.5; float h = hash(cell);
	c += vec3(0.55, 0.5, 1.0) * step(0.80, h) * smoothstep(0.045, 0.0, length(at - (vec2(hash(cell + 7.0), hash(cell + 19.0)) - 0.5) * 0.8)) * (0.3 + 0.7 * abs(sin(clock * (0.4 + h) + h * 40.0))) * smoothstep(120.0, 420.0, high);
	float r = length(p - moon.xy) / moon.z, away = max(r - 1.0, 0.0);
	float spots = 0.05 * sin(p.x / u * 0.021 + 1.3) * sin(p.y / u * 0.027) + 0.04 * sin((p.x + p.y) / u * 0.013);
	c += vec3(0.42, 0.28, 0.95) * exp(-away * 3.2) * 0.34 * rise * step(1.0, r);
	c = mix(c, pale.rgb * (0.90 + spots) * rise + c * (1.0 - rise), smoothstep(1.006, 0.994, r));
	COLOR = vec4(c, 1.0);
}
