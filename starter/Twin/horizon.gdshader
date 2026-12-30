shader_type canvas_item;
render_mode unshaded;
// Two worlds on the two sides of one line. Over it stands the world that is picked, under it lies the other one, upside down in water.
// When the player changes to the other world, a drop falls into the picture, and behind its ring the other world is there.
// The line itself is the loading bar.
uniform sampler2D top_old : filter_linear, repeat_disable;   // over the line, outside the ring of the drop
uniform sampler2D top_new : filter_linear, repeat_disable;   // over the line, inside it
uniform sampler2D low_old : filter_linear, repeat_disable;   // the same in the water
uniform sampler2D low_new : filter_linear, repeat_disable;
uniform sampler2D sunny : filter_linear, repeat_disable;     // the day that the petals show in the water
uniform vec4 nights = vec4(0.0, 0.0, 1.0, 1.0);              // which of the four are the night
uniform vec4 wipe = vec4(0.0, 0.0, 1000000.0, 0.0);          // the drop: place in pixels, radius of its ring in pixels of a window 1080 high, strength of the waves
uniform vec2 view = vec2(1920.0, 1080.0);
uniform vec2 pivot = vec2(960.0, 540.0);
uniform vec2 world = vec2(2496.0, 1242.0);
uniform float dream = 0.0;       // how much the change moves the line
uniform vec4 glimpse[4];         // places where it is day in the water: middle in pixels, width in pixels of a window 1080 high, strength
uniform float alpha = 1.0;
uniform float life = 1.0;        // how much the line moves as water
uniform float curtain = 0.0;     // 1: black over all of it
uniform float zoom = 1.0;
uniform float soft = 30.0;       // width of the edge of these places
uniform float haze = 1.0;        // the light mist on both sides of the line; 0: nothing tells of the line
uniform float open = 0.0;        // how far the worlds have opened from the line, in heights of the window
uniform float progress = 0.0;    // lit part of the line
uniform float glow = 1.0;
uniform float flash = 0.0;       // 1: only light
uniform float clock = 0.0;
uniform vec3 touch = vec3(0.0, 0.0, -1.0);  // a ring in the water: place in pixels, age in seconds (negative: none)

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }

vec3 stars(vec2 p) {
	vec2 cell = floor(p / 46.0), in_cell = fract(p / 46.0) - 0.5;
	float h = hash(cell);
	vec2 at = vec2(hash(cell + 7.0), hash(cell + 19.0)) - 0.5;
	float d = length(in_cell - at * 0.8);
	return vec3(0.55, 0.5, 1.0) * step(0.72, h) * smoothstep(0.05, 0.0, d) * (0.35 + 0.65 * abs(sin(clock * (0.4 + h) + h * 40.0)));
}

// A world by its own frame: its ground is y = 0, up is negative.
vec3 see(sampler2D which, vec2 q) {
	return texture(which, vec2(q.x / (zoom * world.x) + 0.5, 1.0 + min(q.y, -0.5) / (zoom * world.y))).rgb;
}

// The line is the surface of water: long swells that cross each other, short ones on them, stronger in some places than in others. Pixels of a window 1080 high.
// Intro.Swell has the same sum for the star on the line.
float swell(float x) {
	float far = sin(x * 0.0042 + clock * 0.55) * 6.0 + sin(x * 0.0097 - clock * 0.83 + 1.7) * 3.6;
	float close = sin(x * 0.021 + clock * 1.31 + sin(x * 0.003 - clock * 0.4) * 2.0) * 1.9 + sin(x * 0.052 - clock * 2.1) * 0.7;
	return (far + close) * (0.70 + 0.30 * sin(x * 0.0017 - clock * 0.23));
}

vec3 mist_of(float which) { return mix(vec3(1.0, 0.74, 0.52), vec3(0.42, 0.30, 1.0), which); }

void fragment() {
	float u = view.y / 1080.0;
	// The drop: rings run out from it over the whole picture; behind the first one the worlds have changed places.
	vec2 px = UV * view, away_from = px - wipe.xy;
	float behind = length(away_from) / u - wipe.z, inside = smoothstep(14.0, -14.0, behind);
	float waves = wipe.w * (sin(behind * 0.050) * exp(-behind * behind / 24000.0) + 0.45 * sin(behind * 0.082) * exp(min(behind, 0.0) / 230.0) * step(behind, 0.0));
	px += away_from / max(length(away_from), 1.0) * waves * 19.0 * u;
	vec2 p = px - pivot;
	float strong = life * (1.0 + 1.3 * dream), high = 14.0 * strong * u;
	if (touch.z >= 0.0) {    // a ring that reaches the line lifts it
		float gone = (abs(px.x - touch.x) / u - touch.z * 420.0);
		p.y += exp(-gone * gone / 5000.0) * exp(-touch.z * 1.6) * exp(-abs(touch.y - pivot.y) / (260.0 * u)) * 16.0 * u;
	}
	p.y -= swell(p.x / u) * strong * u;
	float deep = abs(p.y) / u;
	vec3 col;
	if (p.y < 0.0) {
		vec2 q = vec2(p.x, min(px.y - pivot.y - high, -0.5));    // the world stands still, only its edge is water
		col = mix(see(top_old, q), see(top_new, q), inside);
		col = mix(col, mist_of(mix(nights.x, nights.y, inside)), exp(-deep * 0.028) * 0.62 * haze);
	} else {
		float wave = sin(deep * 0.11 - clock * 2.1 + sin(p.x * 0.004 / u) * 2.0) * (1.2 + deep * 0.016) + sin(deep * 0.043 + clock * 1.3) * (1.0 + deep * 0.012);
		vec2 shift = vec2(wave, sin(p.x * 0.018 / u + clock * 1.7) * 1.4) * u * min(life, 1.0);
		float ring = 0.0;
		if (touch.z >= 0.0) {
			vec2 away = px - touch.xy;
			away.y *= 2.2;
			float r = length(away) / u, w = r - touch.z * 420.0;
			ring = exp(-w * w / 900.0) * exp(-touch.z * 2.2);
			shift += normalize(away + vec2(0.001)) * ring * 16.0 * u;
		}
		float sun = 0.0, rim = 0.0;
		for (int i = 0; i < 4; i++) {
			if (glimpse[i].w <= 0.0) continue;
			vec2 off = (px - glimpse[i].xy) * vec2(1.0, 2.2) / u;
			float r = length(off) + sin(off.x * 0.021 + clock * 1.9) * 12.0 + sin(off.y * 0.034 - clock * 1.4) * 10.0, w = r - glimpse[i].z;
			sun = max(sun, smoothstep(soft, -soft, w) * glimpse[i].w);
			rim += exp(-w * w / 1400.0) * glimpse[i].w * smoothstep(0.0, 90.0, glimpse[i].z) * smoothstep(1700.0, 700.0, glimpse[i].z) * min(1.0, 30.0 / soft);
		}
		float world_in = mix(nights.z, nights.w, inside) * (1.0 - sun);
		vec3 tint = mix(vec3(0.42, 0.62, 0.86), vec3(0.50, 0.42, 0.95), mix(nights.z, nights.w, inside));
		float streak = pow(max(0.0, sin(deep * 0.35 - clock * 1.5 + sin(p.x * 0.01 / u + clock) * 3.0)), 14.0) * exp(-deep * 0.02);
		vec2 q = vec2(p.x, -p.y) + shift;
		vec3 image = mix(see(low_old, q), see(low_new, q), inside) * tint;    // each world has its own colour in the water, also where one goes over into the other
		if (sun > 0.0) image = mix(image, see(sunny, q) * vec3(0.80, 0.84, 0.92), sun);
		image *= (0.78 - min(deep * 0.0008, 0.35));
		col = image + streak * 0.25 * min(life, 1.0) + ring * 0.5 + vec3(1.0, 0.80, 0.52) * rim * 0.42;
		col = mix(col, mist_of(world_in), exp(-deep * 0.028) * 0.62 * haze);
	}

	col += vec3(1.0, 0.97, 0.92) * wipe.w * (exp(-behind * behind / 90.0) * 0.30 + max(waves, 0.0) * 0.10);

	// Closed: ink and stars. The worlds open from the line.
	float edge = open * view.y - abs(p.y);
	vec3 ink = vec3(0.0075, 0.006, 0.022) + stars(vec2(p.x, abs(p.y)) / u) * (p.y > 0.0 ? 0.35 : 1.0) + vec3(0.05, 0.03, 0.16) * exp(-abs(p.y) / (150.0 * u)) * glow;
	col = mix(ink, col, smoothstep(0.0, 3.0 * u, edge));
	col += vec3(1.0, 0.86, 0.7) * exp(-abs(edge) / (9.0 * u)) * 1.6 * step(0.0005, open) * step(open, 1.5);

	// The line: lit from the middle outwards as far as the loading is.
	float along = abs(p.x) / (0.5 * view.x);
	float lit = smoothstep(progress + 0.004, progress - 0.004, along);
	float head = exp(-pow((along - progress) * view.x * 0.5 / (26.0 * u), 2.0)) * step(0.002, progress) * step(progress, 0.999);
	vec3 warm = mix(vec3(0.62, 0.50, 1.0), vec3(1.0, 0.80, 0.55), 0.5 + 0.5 * sin(p.x / (420.0 * u) + clock * 0.6));
	// The light on the water: thicker and thinner, with glints that run along it, and a second thin crest that parts from the line and comes back.
	float x = p.x / u, body = 0.62 + 0.38 * sin(x * 0.0061 - clock * 0.7 + sin(x * 0.0023 + clock * 0.31) * 2.4);
	float glint = pow(max(0.0, sin(x * 0.0125 - clock * 1.15 + sin(x * 0.0047 + clock * 0.5) * 2.2)), 18.0) + pow(max(0.0, sin(x * 0.0173 + clock * 0.9)), 30.0) * 0.7;
	float crest = p.y / u - (4.0 + 7.0 * sin(x * 0.0083 + clock * 0.62) + 4.0 * sin(x * 0.019 - clock * 1.05)) * life;
	col += warm * glow * lit * life * (exp(-deep * 0.28) * glint * 0.9 + exp(-abs(crest) * 0.95) * (0.10 + 0.32 * (1.0 - body) + 0.3 * glint));
	col += warm * glow * (exp(-deep * mix(1.35, 0.55, body)) * (0.10 + 1.7 * lit) + exp(-deep * 0.055) * 0.20 * lit + head * exp(-deep * 0.09) * 2.2);
	col = mix(col, vec3(1.0, 0.965, 0.93), clamp(flash, 0.0, 1.0));
	COLOR = vec4(col * (1.0 - curtain), alpha);
}
