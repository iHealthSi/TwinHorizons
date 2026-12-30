shader_type canvas_item;
render_mode unshaded;
// The Bad Hedgehog before the moon of the unpacking screen (NightWater.cs). Picture: pipeline/hedgehog_night.py (red his shape, green the light on his edge, blue the eyes).
uniform vec4 high : source_color = vec4(0.13, 0.09, 0.26, 1.0);
uniform vec4 low : source_color = vec4(0.035, 0.025, 0.08, 1.0);
uniform vec4 light : source_color = vec4(0.86, 0.80, 1.0, 1.0);
uniform float lit = 0.5;     // how far the bar is: its light falls on him
uniform float glint = -1.0;  // where a gleam goes over the glasses, 0 to 1
void fragment() {
	vec4 t = texture(TEXTURE, UV);
	vec3 c = mix(high.rgb, low.rgb, smoothstep(0.0, 0.95, UV.y));
	// only on the brim: the crown stands before the moon
	c = mix(c, light.rgb, t.g * (0.45 + 0.55 * lit) * smoothstep(0.42, 0.66, UV.y));
	float gleam = exp(-pow((UV.x + UV.y * 0.3 - glint) * 22.0, 2.0));
	c = mix(c, light.rgb * (0.75 + 0.45 * gleam), t.b);
	COLOR = vec4(c, t.a);
}
