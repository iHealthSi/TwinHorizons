// The picture behind the data screen (DataScreen.cs), in the manner of the title: the same line and the same water (horizon.gdshader, where the line itself is the loading bar), TWIN over it and
// HORIZONS floating in it. Where the girl stands on the title, the Bad Hedgehog of our studio comes up before the moon as the unpacking gets on: first his hat, then his eyes.
// It needs nothing of the game data, which is not there yet: only the logo and what lies in the program.
using System;
using Godot;

namespace TwinHorizons.Twin
{
    internal sealed partial class NightWater : Node
    {
        private readonly ShaderMaterial water = Look("horizon"); private readonly ColorRect picture = new() { MouseFilter = Control.MouseFilterEnum.Ignore };
        private readonly World over, under; private double clock; private float stand;
        /// <summary>The lit part of the line, 0 to 1; how much of the hedgehog is over it.</summary>
        public float Share, Stand;

        private static ShaderMaterial Look(string name) => new() { Shader = GD.Load<Shader>($"res://Twin/{name}.gdshader") };

        /// <summary>One side of the line, seen from its own ground; the shader turns the lower one over.</summary>
        private sealed partial class World : SubViewport
        {
            public readonly ShaderMaterial Night = Look("night"), Him = Look("hedgehog"); private readonly ColorRect sky = new(); private readonly Sprite2D hedgehog = new() { Centered = false }, sign = new(); private readonly Node2D sparks = new(); private readonly bool below;
            private readonly (Vector2 At, float Size, float Speed, float Phase)[] motes = new (Vector2, float, float, float)[34]; private float u; private double clock;
            public World(Texture2D logo, bool below)
            {
                this.below = below; (TransparentBg, UseHdr2D, Disable3D, RenderTargetUpdateMode, CanvasItemDefaultTextureFilter) = (false, true, true, UpdateMode.Always, DefaultCanvasItemTextureFilter.LinearWithMipmaps);
                sky.Material = Night; hedgehog.Texture = GD.Load<Texture2D>("res://Twin/bad-hedgehog-night.png"); hedgehog.Material = Him; sign.Texture = logo; sign.Material = Logo.Look(below ? 1 : -1);
                foreach (var n in new CanvasItem[] { sky, hedgehog, sparks, sign }) AddChild(n); sparks.Draw += Sparks; if (below) ((ShaderMaterial)sign.Material).SetShaderParameter("tint", Logo.ForWater);
                var r = new Random(20); for (int i = 0; i < motes.Length; i++) motes[i] = (new((float)r.NextDouble(), (float)r.NextDouble()), 4 + 8 * (float)r.NextDouble(), 0.5f + (float)r.NextDouble(), 6.28f * (float)r.NextDouble());
            }
            public void Step(Vector2 view, double clock, float stand, float share)
            {
                u = view.Y / 1080; this.clock = clock; Size = SizeFor(view); float ground = Size.Y, mid = Size.X / 2f; sky.Size = Size;
                // His place is the girl's on the title. The picture leans and breathes a little.
                float high = 590 * u, s = high / hedgehog.Texture.GetHeight(), wide = hedgehog.Texture.GetWidth() * s, x = mid + Math.Min(420 * u, view.X * 0.215f);
                hedgehog.Scale = new(s, s); hedgehog.Rotation = Mathf.DegToRad((float)Math.Sin(clock * 0.6) * 0.7f - 2); hedgehog.Position = new(x - wide * 0.50f, ground - high * stand + (float)Math.Sin(clock * 1.1) * 4 * u);
                Him.SetShaderParameter("lit", share); Him.SetShaderParameter("glint", (float)(clock % 5 / 1.2 - 0.1));
                Night.SetShaderParameter("size", (Vector2)Size); Night.SetShaderParameter("u", u); Night.SetShaderParameter("clock", (float)clock); Night.SetShaderParameter("moon", new Vector3(x + 10 * u, ground - 400 * u, 300 * u));
                var (at, w) = Logo.At(view); if (sign.Visible = sign.Texture != null)
                { float k = w / sign.Texture.GetWidth(), up = (0.5f - Logo.Cut) * sign.Texture.GetHeight() * k, way = below ? -1 : 1; sign.Scale = new(k, k * way); sign.Position = new(mid + at, ground + up * way - (below ? 0 : 8 * u)); }
                sparks.QueueRedraw();
            }
            // The sparks of the city, as in the night of the title (TwinWorld.DrawWind).
            private void Sparks()
            {
                foreach (var p in motes)
                {
                    float time = (float)clock * p.Speed * 0.03f, size = p.Size * u, x = Mathf.PosMod(p.At.X + time * 0.35f, 1), y = Mathf.PosMod(p.At.Y + time * 1.3f, 1), beat = Math.Max(0, 0.45f + 0.55f * (float)Math.Sin(clock * 2 * p.Speed + p.Phase));
                    var c = p.Phase > 4 ? new Color("ffd23c") : new Color("8c6bff"); sparks.DrawSetTransform(new(x * Size.X + (float)Math.Sin(clock * p.Speed + p.Phase) * 30 * u, Size.Y - y * Size.Y * 0.8f), 0.785f, Vector2.One);
                    sparks.DrawRect(new(-size * 0.2f, -size * 0.2f, size * 0.4f, size * 0.4f), new Color(c.R * 2.2f, c.G * 2.2f, c.B * 2.2f, beat)); sparks.DrawRect(new(-size * 0.6f, -size * 0.6f, size * 1.2f, size * 1.2f), new Color(c, beat * 0.18f));
                }
                sparks.DrawSetTransform(Vector2.Zero, 0, Vector2.One);
            }
        }

        /// <summary>The picture of one side is larger than the window, as TwinWorld.SizeFor.</summary>
        private static Vector2I SizeFor(Vector2 view) => new((int)(view.X * 1.3f), (int)(view.Y * 1.15f));

        public NightWater(Texture2D logo)
        {
            over = new World(logo, false); under = new World(logo, true); AddChild(over); AddChild(under); picture.Material = water; AddChild(picture);
            foreach (string n in new[] { "top_old", "top_new" }) water.SetShaderParameter(n, over.GetTexture()); foreach (string n in new[] { "low_old", "low_new", "sunny" }) water.SetShaderParameter(n, under.GetTexture());
            water.SetShaderParameter("nights", new Vector4(1, 1, 1, 1)); water.SetShaderParameter("open", 2f); water.SetShaderParameter("glow", 0.85f);
        }

        public override void _Process(double delta)
        {
            double dt = Math.Min(delta, 0.05); clock += dt; stand += (Stand - stand) * (float)Math.Min(1, dt * 2.5); if (Start.Args.ContainsKey("setup-shot")) stand = Stand;
            var view = GetViewport().GetVisibleRect().Size; picture.Size = view; foreach (var w in new[] { over, under }) w.Step(view, clock, stand, Share);
            water.SetShaderParameter("view", view); water.SetShaderParameter("world", (Vector2)SizeFor(view)); water.SetShaderParameter("pivot", new Vector2(view.X / 2, view.Y * Logo.Line));
            water.SetShaderParameter("progress", Share); water.SetShaderParameter("clock", (float)clock);
        }
    }
}
