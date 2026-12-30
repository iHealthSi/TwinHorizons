// The logo lies across the line of the water: TWIN stands on it, and where its reflection would be, HORIZONS can be read. It is one picture
// (pipeline/twin_logo.py); logo.gdshader shows the half over the cut or the half under it. On the title and in the film each half is drawn into the picture of its world
// (TwinWorld.Sign), so the water moves it, and what flies there flies before it.
using System;
using Godot;

namespace TwinHorizons.Twin
{
    internal static class Logo
    {
        /// <summary>The height of the line in the picture: LINE / HIGH in pipeline/twin_logo.py.</summary>
        public const float Cut = 690f / 1210;
        /// <summary>The line of the water in the window, on the title, in the film and on the first screen.</summary>
        public const float Line = 0.72f;
        /// <summary>Its width in the middle of the window, while the program loads; pixels of a window 1080 high.</summary>
        public const float Large = 1180;
        /// <summary>The colour of the half in the water, near the line; the shader makes it darker with the depth.</summary>
        public static readonly Color Sunk = new(0.86f, 0.80f, 1.0f);
        /// <summary>horizon.gdshader colours whatever lies in the water of the night. White times this has the colour Sunk there. In linear light: a shader gets a Vector4 as it is, a Color not.</summary>
        public static readonly Vector4 ForWater = new(Sunk.SrgbToLinear().R / (0.50f * 0.78f), Sunk.SrgbToLinear().G / (0.42f * 0.78f), Sunk.SrgbToLinear().B / (0.95f * 0.78f), 1);

        /// <summary>Its place on the title and at the start of the film: how far its middle is from the middle of the window, and its width.</summary>
        public static (float X, float Wide) At(Vector2 view)
        {
            float u = view.Y / 1080, wide = Math.Min(1010 * u, view.X * 0.525f);
            return (Math.Max(20 * u, view.X * 0.012f) + wide / 2 - view.X / 2, wide);
        }

        public static ShaderMaterial Look(float side)
        {
            var m = new ShaderMaterial { Shader = GD.Load<Shader>("res://Twin/logo.gdshader") };
            m.SetShaderParameter("side", side); m.SetShaderParameter("cut", new Vector2(Cut, Cut)); return m;
        }
    }
}
