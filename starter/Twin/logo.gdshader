shader_type canvas_item;
render_mode unshaded;
// One half of the logo: TWIN above the cut, HORIZONS below it (Logo.cs). "break_up" lets it fall into the bars that the logo is made of.
uniform float side = -1.0;      // -1: the upper half, 1: the lower one
uniform vec2 cut = vec2(0.57025);  // height of the cut at the left and at the right edge
uniform float whole = 1.0;      // 1: no cut to see
uniform float break_up = 0.0;
uniform float arrive = 1.0;     // 0: not there, 1: complete
uniform float clock = 0.0;
uniform vec4 tint = vec4(1.0);
uniform float water = 0.0;      // 1: the half under the cut has the colour of the water; for places where no water is drawn ("side" 0: both halves)
uniform vec4 sunk = vec4(1.0);  // that colour near the line
uniform float high = 572.0;     // height of the logo, pixels of a window 1080 high
float hash(float n) { return fract(sin(n * 91.7) * 47453.5); }
void fragment() {
	float bar = floor(UV.y * 34.0), h = hash(bar), late = clamp(arrive * 1.7 - h * 0.7, 0.0, 1.0);
	float away = (1.0 - late) * (1.0 - late);
	vec2 at = UV + vec2((h > 0.5 ? 1.0 : -1.0) * (away * 0.9 + break_up * break_up * (0.2 + h) * 1.1), 0.0);
	float edge = (UV.y - mix(cut.x, cut.y, UV.x)) * side;
	if (edge < 0.0 && side != 0.0 || at.x < 0.0 || at.x > 1.0) discard;
	vec4 t = texture(TEXTURE, at);
	t.rgb += vec3(1.0, 0.8, 0.6) * exp(-edge * 90.0) * (1.0 - whole) * t.a * 2.0;
	float deep = (UV.y - mix(cut.x, cut.y, UV.x)) * high;
	if (deep > 0.0) t.rgb *= mix(vec3(1.0), sunk.rgb * (1.0 - min(deep * 0.0008, 0.35) / 0.78), water);
	t.a *= late * clamp(1.0 - break_up * (0.6 + h), 0.0, 1.0);
	COLOR = t * tint;
}
