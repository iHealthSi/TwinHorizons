// Physics3Json: Cubism physics3.json parser + pendulum runtime.
// The simulation follows the Cubism Framework physics algorithm
// (input normalization, particle strands with delay/mobility/
// acceleration, output normalization) as also implemented by the
// vetted Mocari runtime; this is an independent C# implementation.
using System;
using System.Collections.Generic;
using System.Text.Json;

namespace TwinHorizons.Live2D;

public enum PhysicsValueKind { X, Y, Angle }

public sealed class PhysicsInputData
{
    public string SourceTarget = "";
    public string SourceId = "";
    public float Weight;
    public PhysicsValueKind Kind;
    public bool Reflect;
}

public sealed class PhysicsOutputData
{
    public string DestTarget = "";
    public string DestId = "";
    public int VertexIndex;
    public float Scale;
    public float Weight;
    public PhysicsValueKind Kind;
    public bool Reflect;
}

public sealed class PhysicsVertexData
{
    public float X, Y, Mobility, Delay, Acceleration, Radius;
}

public sealed class PhysicsSettingData
{
    public string Id = "";
    public List<PhysicsInputData> Inputs = new();
    public List<PhysicsOutputData> Outputs = new();
    public List<PhysicsVertexData> Vertices = new();
    public float PosNormMin, PosNormDefault, PosNormMax;
    public float AngleNormMin, AngleNormDefault, AngleNormMax;
}

public sealed class Physics3Data
{
    public float GravityX, GravityY = -1f;
    public float WindX, WindY;
    public float Fps;
    public List<PhysicsSettingData> Settings = new();

    public static Physics3Data Parse(string json)
    {
        var data = new Physics3Data();
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        if (root.TryGetProperty("Meta", out var meta))
        {
            data.Fps = MotionClip.GetFloat(meta, "Fps", 0f);
            if (meta.TryGetProperty("EffectiveForces", out var forces))
            {
                if (forces.TryGetProperty("Gravity", out var g))
                {
                    data.GravityX = MotionClip.GetFloat(g, "X", 0f);
                    data.GravityY = MotionClip.GetFloat(g, "Y", -1f);
                }
                if (forces.TryGetProperty("Wind", out var w))
                {
                    data.WindX = MotionClip.GetFloat(w, "X", 0f);
                    data.WindY = MotionClip.GetFloat(w, "Y", 0f);
                }
            }
        }
        if (root.TryGetProperty("PhysicsSettings", out var settings))
        {
            foreach (var s in settings.EnumerateArray())
            {
                var setting = new PhysicsSettingData { Id = MotionClip.GetStr(s, "Id") };
                if (s.TryGetProperty("Input", out var inputs))
                {
                    foreach (var inp in inputs.EnumerateArray())
                    {
                        var src = inp.GetProperty("Source");
                        setting.Inputs.Add(new PhysicsInputData
                        {
                            SourceTarget = MotionClip.GetStr(src, "Target"),
                            SourceId = MotionClip.GetStr(src, "Id"),
                            Weight = MotionClip.GetFloat(inp, "Weight", 0f),
                            Kind = ParseKind(MotionClip.GetStr(inp, "Type")),
                            Reflect = GetBool(inp, "Reflect"),
                        });
                    }
                }
                if (s.TryGetProperty("Output", out var outputs))
                {
                    foreach (var outp in outputs.EnumerateArray())
                    {
                        var dst = outp.GetProperty("Destination");
                        setting.Outputs.Add(new PhysicsOutputData
                        {
                            DestTarget = MotionClip.GetStr(dst, "Target"),
                            DestId = MotionClip.GetStr(dst, "Id"),
                            VertexIndex = outp.TryGetProperty("VertexIndex", out var vi) ? vi.GetInt32() : 0,
                            Scale = MotionClip.GetFloat(outp, "Scale", 1f),
                            Weight = MotionClip.GetFloat(outp, "Weight", 0f),
                            Kind = ParseKind(MotionClip.GetStr(outp, "Type")),
                            Reflect = GetBool(outp, "Reflect"),
                        });
                    }
                }
                if (s.TryGetProperty("Vertices", out var verts))
                {
                    foreach (var v in verts.EnumerateArray())
                    {
                        var pos = v.GetProperty("Position");
                        setting.Vertices.Add(new PhysicsVertexData
                        {
                            X = MotionClip.GetFloat(pos, "X", 0f),
                            Y = MotionClip.GetFloat(pos, "Y", 0f),
                            Mobility = MotionClip.GetFloat(v, "Mobility", 0f),
                            Delay = MotionClip.GetFloat(v, "Delay", 0f),
                            Acceleration = MotionClip.GetFloat(v, "Acceleration", 0f),
                            Radius = MotionClip.GetFloat(v, "Radius", 0f),
                        });
                    }
                }
                if (s.TryGetProperty("Normalization", out var norm))
                {
                    if (norm.TryGetProperty("Position", out var pn))
                    {
                        setting.PosNormMin = MotionClip.GetFloat(pn, "Minimum", 0f);
                        setting.PosNormDefault = MotionClip.GetFloat(pn, "Default", 0f);
                        setting.PosNormMax = MotionClip.GetFloat(pn, "Maximum", 0f);
                    }
                    if (norm.TryGetProperty("Angle", out var an))
                    {
                        setting.AngleNormMin = MotionClip.GetFloat(an, "Minimum", 0f);
                        setting.AngleNormDefault = MotionClip.GetFloat(an, "Default", 0f);
                        setting.AngleNormMax = MotionClip.GetFloat(an, "Maximum", 0f);
                    }
                }
                data.Settings.Add(setting);
            }
        }
        return data;
    }

    private static PhysicsValueKind ParseKind(string t) => t switch
    {
        "X" => PhysicsValueKind.X,
        "Y" => PhysicsValueKind.Y,
        _ => PhysicsValueKind.Angle,
    };

    private static bool GetBool(JsonElement el, string name) =>
        el.TryGetProperty(name, out var v) && v.GetBoolean();
}

/// <summary>Pendulum physics simulation over resolved parameter indices.</summary>
public sealed class PhysicsRuntime
{
    private struct Particle
    {
        public float PosX, PosY, LastPosX, LastPosY, VelX, VelY, ForceX, ForceY, LastGravX, LastGravY;
        public float Mobility, Delay, Acceleration, Radius;
    }

    private sealed class Setting
    {
        public List<(int ParamIndex, PhysicsValueKind Kind, bool Reflect, float Weight)> Inputs = new();
        public List<(int ParamIndex, int VertexIndex, float Scale, float Weight, PhysicsValueKind Kind, bool Reflect)> Outputs = new();
        public List<Particle> Particles = new();
        public float PosNormMin, PosNormDefault, PosNormMax;
        public float AngleNormMin, AngleNormDefault, AngleNormMax;
        public float[] CurrentOutputs = Array.Empty<float>();
        public float[] PreviousOutputs = Array.Empty<float>();
    }

    private readonly List<Setting> settings = new();
    private readonly float gravityY;
    private readonly float windX, windY;
    private readonly float fps;
    private float remainTime;
    private float[] paramCache = Array.Empty<float>();
    private float[] paramInputCache = Array.Empty<float>();

    public PhysicsRuntime(Physics3Data data, IReadOnlyList<string> parameterIds)
    {
        gravityY = data.GravityY;
        windX = data.WindX;
        windY = data.WindY;
        fps = data.Fps;
        var indexById = new Dictionary<string, int>();
        for (int i = 0; i < parameterIds.Count; i++) indexById[parameterIds[i]] = i;
        foreach (var s in data.Settings)
        {
            var setting = new Setting
            {
                PosNormMin = s.PosNormMin, PosNormDefault = s.PosNormDefault, PosNormMax = s.PosNormMax,
                AngleNormMin = s.AngleNormMin, AngleNormDefault = s.AngleNormDefault, AngleNormMax = s.AngleNormMax,
            };
            foreach (var inp in s.Inputs)
            {
                int idx = inp.SourceTarget == "Parameter" && indexById.TryGetValue(inp.SourceId, out int pi) ? pi : -1;
                setting.Inputs.Add((idx, inp.Kind, inp.Reflect, inp.Weight));
            }
            foreach (var outp in s.Outputs)
            {
                int idx = outp.DestTarget == "Parameter" && indexById.TryGetValue(outp.DestId, out int pi) ? pi : -1;
                setting.Outputs.Add((idx, outp.VertexIndex, outp.Scale, outp.Weight, outp.Kind, outp.Reflect));
            }
            float px = 0f, py = 0f;
            for (int i = 0; i < s.Vertices.Count; i++)
            {
                var v = s.Vertices[i];
                if (i != 0) py += v.Radius;
                setting.Particles.Add(new Particle
                {
                    PosX = px, PosY = py, LastPosX = px, LastPosY = py,
                    LastGravX = 0f, LastGravY = 1f,
                    Mobility = v.Mobility, Delay = v.Delay, Acceleration = v.Acceleration, Radius = v.Radius,
                });
            }
            setting.CurrentOutputs = new float[setting.Outputs.Count];
            setting.PreviousOutputs = new float[setting.Outputs.Count];
            settings.Add(setting);
        }
    }

    private static float NormalizeParameter(float value, float pMin, float pMax, float nMin, float nDefault, float nMax, bool reflect)
    {
        float maximum = Math.Max(pMin, pMax);
        float minimum = Math.Min(pMin, pMax);
        float clamped = Math.Clamp(value, minimum, maximum);
        float nMin2 = Math.Min(nMin, nMax);
        float nMax2 = Math.Max(nMin, nMax);
        float middle = minimum + Math.Abs(maximum - minimum) / 2f;
        float pv = clamped - middle;
        float result;
        if (pv > 0f)
        {
            float len = maximum - middle;
            result = len == 0f ? 0f : pv * ((nMax2 - nDefault) / len) + nDefault;
        }
        else if (pv < 0f)
        {
            float len = minimum - middle;
            result = len == 0f ? 0f : pv * ((nMin2 - nDefault) / len) + nDefault;
        }
        else result = nDefault;
        return reflect ? result : -result;
    }

    private static float DirectionToRadian(float fromX, float fromY, float toX, float toY)
    {
        float r = MathF.Atan2(toY, toX) - MathF.Atan2(fromY, fromX);
        while (r < -MathF.PI) r += 2f * MathF.PI;
        while (r > MathF.PI) r -= 2f * MathF.PI;
        return r;
    }

    private (float Tx, float Ty, float Angle) Accumulate(Setting s, float[] values, float[] mins, float[] maxs, float[] defaults)
    {
        float tx = 0f, ty = 0f, angle = 0f;
        foreach (var (pi, kind, reflect, weight) in s.Inputs)
        {
            if (pi < 0) continue;
            float w = weight / 100f;
            if (kind == PhysicsValueKind.X)
                tx += NormalizeParameter(values[pi], mins[pi], maxs[pi], s.PosNormMin, s.PosNormDefault, s.PosNormMax, reflect) * w;
            else if (kind == PhysicsValueKind.Y)
                ty += NormalizeParameter(values[pi], mins[pi], maxs[pi], s.PosNormMin, s.PosNormDefault, s.PosNormMax, reflect) * w;
            else
                angle += NormalizeParameter(values[pi], mins[pi], maxs[pi], s.AngleNormMin, s.AngleNormDefault, s.AngleNormMax, reflect) * w;
            _ = defaults;
        }
        return (tx, ty, angle);
    }

    private static void UpdateOutputParameter(float[] values, int pi, float minimum, float maximum, float translation, float scale, float weightPercent)
    {
        float value = Math.Clamp(translation * scale, minimum, maximum);
        float weight = weightPercent / 100f;
        values[pi] = weight >= 1f ? value : values[pi] * (1f - weight) + value * weight;
    }

    private void UpdateParticles(Setting s, float transX, float transY, float totalAngle, float dt)
    {
        var strand = s.Particles;
        if (strand.Count == 0) return;
        strand[0] = WithPos(strand[0], transX, transY);
        float rad = totalAngle * (MathF.PI / 180f);
        float gravX = MathF.Sin(rad), gravY = MathF.Cos(rad);
        float glen = MathF.Sqrt(gravX * gravX + gravY * gravY);
        if (glen != 0f) { gravX /= glen; gravY /= glen; }
        float prevX = transX, prevY = transY;
        float threshold = 0.001f * s.PosNormMax;
        for (int i = 1; i < strand.Count; i++)
        {
            var p = strand[i];
            p.ForceX = gravX * p.Acceleration + windX;
            p.ForceY = gravY * p.Acceleration + windY;
            p.LastPosX = p.PosX; p.LastPosY = p.PosY;
            float delay = p.Delay * dt * 30f;
            float dirX = p.PosX - prevX, dirY = p.PosY - prevY;
            float radian = DirectionToRadian(p.LastGravX, p.LastGravY, gravX, gravY) / 5f;
            float cos = MathF.Cos(radian), sin = MathF.Sin(radian);
            float ndx = cos * dirX - sin * dirY;
            float ndy = sin * ndx + cos * dirY; // sequential, as in Framework
            dirX = ndx; dirY = ndy;
            p.PosX = prevX + dirX + p.VelX * delay + p.ForceX * delay * delay;
            p.PosY = prevY + dirY + p.VelY * delay + p.ForceY * delay * delay;
            float ndxx = p.PosX - prevX, ndyy = p.PosY - prevY;
            float nl = MathF.Sqrt(ndxx * ndxx + ndyy * ndyy);
            if (nl != 0f) { ndxx /= nl; ndyy /= nl; }
            p.PosX = prevX + ndxx * p.Radius;
            p.PosY = prevY + ndyy * p.Radius;
            if (Math.Abs(p.PosX) < threshold) p.PosX = 0f;
            if (delay != 0f)
            {
                p.VelX = (p.PosX - p.LastPosX) / delay * p.Mobility;
                p.VelY = (p.PosY - p.LastPosY) / delay * p.Mobility;
            }
            p.ForceX = 0f; p.ForceY = 0f;
            p.LastGravX = gravX; p.LastGravY = gravY;
            strand[i] = p;
            prevX = p.PosX; prevY = p.PosY;
        }
    }

    private static Particle WithPos(Particle p, float x, float y) { p.PosX = x; p.PosY = y; return p; }

    private float ComputeOutput(Setting s, (int ParamIndex, int VertexIndex, float Scale, float Weight, PhysicsValueKind Kind, bool Reflect) output)
    {
        int vi = output.VertexIndex;
        if (vi <= 0 || vi >= s.Particles.Count) return 0f;
        var cur = s.Particles[vi];
        var prev = s.Particles[vi - 1];
        float tx = cur.PosX - prev.PosX;
        float ty = cur.PosY - prev.PosY;
        switch (output.Kind)
        {
            case PhysicsValueKind.X: return output.Reflect ? -tx : tx;
            case PhysicsValueKind.Y: return output.Reflect ? -ty : ty;
            default:
                float pgx, pgy;
                if (vi >= 2)
                {
                    var pp = s.Particles[vi - 2];
                    pgx = prev.PosX - pp.PosX; pgy = prev.PosY - pp.PosY;
                }
                else { pgx = 0f; pgy = -gravityY; }
                float v = DirectionToRadian(pgx, pgy, tx, ty);
                return output.Reflect ? -v : v;
        }
    }

    private void EvaluateSetting(Setting s, float[] cache, float[] mins, float[] maxs, float[] defaults, float dt)
    {
        var (tx, ty, angle) = Accumulate(s, cache, mins, maxs, defaults);
        float rad = -angle * (MathF.PI / 180f);
        float cos = MathF.Cos(rad), sin = MathF.Sin(rad);
        float ntx = tx * cos - ty * sin;
        float nty = ntx * sin + ty * cos; // sequential, as in Framework
        UpdateParticles(s, ntx, nty, angle, dt);
        for (int i = 0; i < s.Outputs.Count; i++)
        {
            var output = s.Outputs[i];
            float value = ComputeOutput(s, output);
            s.CurrentOutputs[i] = value;
            if (output.ParamIndex >= 0)
                UpdateOutputParameter(cache, output.ParamIndex, mins[output.ParamIndex], maxs[output.ParamIndex], value, output.Scale, output.Weight);
        }
    }

    /// <summary>Advance physics by dt and write outputs into parameterValues.</summary>
    public void Evaluate(float[] parameterValues, float[] mins, float[] maxs, float[] defaults, float dt)
    {
        if (dt <= 0f || !float.IsFinite(dt) || settings.Count == 0) return;
        int count = parameterValues.Length;
        remainTime += dt;
        if (remainTime > 5f) remainTime = 0f;
        if (paramCache.Length != count)
        {
            paramCache = new float[count];
            paramInputCache = (float[])parameterValues.Clone();
        }
        float physicsDt = fps > 0f && float.IsFinite(fps) ? 1f / fps : dt;
        if (!float.IsFinite(physicsDt) || physicsDt <= 0f) return;
        while (remainTime >= physicsDt)
        {
            float inputWeight = physicsDt / remainTime;
            for (int i = 0; i < count; i++)
            {
                paramCache[i] = paramInputCache[i] * (1f - inputWeight) + parameterValues[i] * inputWeight;
                paramInputCache[i] = paramCache[i];
            }
            foreach (var s in settings)
            {
                Array.Copy(s.CurrentOutputs, s.PreviousOutputs, s.CurrentOutputs.Length);
                EvaluateSetting(s, paramCache, mins, maxs, defaults, physicsDt);
            }
            remainTime -= physicsDt;
        }
        float alpha = remainTime / physicsDt;
        foreach (var s in settings)
        {
            for (int i = 0; i < s.Outputs.Count; i++)
            {
                var output = s.Outputs[i];
                if (output.ParamIndex < 0) continue;
                float interpolated = s.PreviousOutputs[i] * (1f - alpha) + s.CurrentOutputs[i] * alpha;
                UpdateOutputParameter(parameterValues, output.ParamIndex, mins[output.ParamIndex], maxs[output.ParamIndex], interpolated, output.Scale, output.Weight);
            }
        }
    }

    /// <summary>Settle particles immediately (used once at load).</summary>
    public void Stabilize(float[] parameterValues, float[] mins, float[] maxs, float[] defaults)
    {
        foreach (var s in settings)
        {
            var (tx, ty, angle) = Accumulate(s, parameterValues, mins, maxs, defaults);
            float rad = -angle * (MathF.PI / 180f);
            float cos = MathF.Cos(rad), sin = MathF.Sin(rad);
            float ntx = tx * cos - ty * sin;
            float nty = ntx * sin + ty * cos;
            // One stabilization pass: place particles along force direction.
            var strand = s.Particles;
            if (strand.Count == 0) continue;
            strand[0] = WithPos(strand[0], ntx, nty);
            float grad = angle * (MathF.PI / 180f);
            float gx = MathF.Sin(grad), gy = MathF.Cos(grad);
            float gl = MathF.Sqrt(gx * gx + gy * gy);
            if (gl != 0f) { gx /= gl; gy /= gl; }
            float prevX = ntx, prevY = nty;
            float threshold = 0.001f * s.PosNormMax;
            for (int i = 1; i < strand.Count; i++)
            {
                var p = strand[i];
                float fx = gx * p.Acceleration + windX;
                float fy = gy * p.Acceleration + windY;
                float fl = MathF.Sqrt(fx * fx + fy * fy);
                float ux = fl != 0f ? fx / fl : 0f;
                float uy = fl != 0f ? fy / fl : 0f;
                p.PosX = prevX + ux * p.Radius;
                p.PosY = prevY + uy * p.Radius;
                p.VelX = 0f; p.VelY = 0f;
                p.LastPosX = p.PosX; p.LastPosY = p.PosY;
                p.LastGravX = gx; p.LastGravY = gy;
                if (Math.Abs(p.PosX) < threshold) p.PosX = 0f;
                strand[i] = p;
                prevX = p.PosX; prevY = p.PosY;
            }
            for (int i = 0; i < s.Outputs.Count; i++)
            {
                var output = s.Outputs[i];
                float value = ComputeOutput(s, output);
                s.CurrentOutputs[i] = value;
                s.PreviousOutputs[i] = value;
                if (output.ParamIndex >= 0)
                    UpdateOutputParameter(parameterValues, output.ParamIndex, mins[output.ParamIndex], maxs[output.ParamIndex], value, output.Scale, output.Weight);
            }
        }
    }
}
