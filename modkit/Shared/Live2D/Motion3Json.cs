// Motion3Json: parser + curve evaluation for Cubism motion3.json.
// Segment types: 0 linear, 1 bezier (two control points), 2 stepped,
// 3 inverse-stepped. Targets: Parameter, PartOpacity, Model.
// Fade times default to 1.0s when absent (Cubism convention).
using System;
using System.Collections.Generic;
using System.Text.Json;

namespace TwinHorizons.Live2D;

public sealed class MotionSegment
{
    public float StartTime;
    public float StartValue;
    public int Type; // 0 linear, 1 bezier, 2 stepped, 3 inverse-stepped
    public float C1Time, C1Value, C2Time, C2Value;
    public float EndTime;
    public float EndValue;
}

public sealed class MotionCurve
{
    public string Target = "";
    public string Id = "";
    public List<MotionSegment> Segments = new();

    public float Evaluate(float time)
    {
        if (Segments.Count == 0) return 0f;
        if (time <= Segments[0].StartTime) return Segments[0].StartValue;
        foreach (var seg in Segments)
        {
            if (time <= seg.EndTime)
            {
                switch (seg.Type)
                {
                    case 2: // stepped: hold start value
                        return seg.StartValue;
                    case 3: // inverse-stepped: end value until end time
                        return seg.EndValue;
                    case 1: // bezier
                        return EvaluateBezier(seg, time);
                    default: // linear
                        if (seg.EndTime <= seg.StartTime) return seg.EndValue;
                        float t = (time - seg.StartTime) / (seg.EndTime - seg.StartTime);
                        return seg.StartValue + (seg.EndValue - seg.StartValue) * t;
                }
            }
        }
        return Segments[^1].EndValue;
    }

    private static float EvaluateBezier(MotionSegment seg, float time)
    {
        // Cubic bezier in (time,value) space; solve x(u)=time by
        // bisection + Newton refinement (x is monotonic for the
        // restricted beziers used in these files).
        float x0 = seg.StartTime, y0 = seg.StartValue;
        float x1 = seg.C1Time, y1 = seg.C1Value;
        float x2 = seg.C2Time, y2 = seg.C2Value;
        float x3 = seg.EndTime, y3 = seg.EndValue;
        float lo = 0f, hi = 1f, u = 0.5f;
        for (int iter = 0; iter < 40; iter++)
        {
            float mu = 1f - u;
            float x = mu * mu * mu * x0 + 3f * mu * mu * u * x1 + 3f * mu * u * u * x2 + u * u * u * x3;
            float err = x - time;
            if (Math.Abs(err) < 1e-7f) break;
            if (err > 0) hi = u; else lo = u;
            float dx = 3f * mu * mu * (x1 - x0) + 6f * mu * u * (x2 - x1) + 3f * u * u * (x3 - x2);
            float next = dx > 1e-9f ? u - err / dx : (lo + hi) * 0.5f;
            if (next <= lo || next >= hi) next = (lo + hi) * 0.5f;
            u = next;
        }
        float m = 1f - u;
        return m * m * m * y0 + 3f * m * m * u * y1 + 3f * m * u * u * y2 + u * u * u * y3;
    }
}

public sealed class MotionClip
{
    public float Duration;
    public float Fps = 30f;
    public bool Loop;
    public float FadeInTime = 1.0f;
    public float FadeOutTime = 1.0f;
    public List<MotionCurve> Curves = new();

    public static MotionClip Parse(string json)
    {
        var clip = new MotionClip();
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        if (root.TryGetProperty("Meta", out var meta))
        {
            clip.Duration = GetFloat(meta, "Duration", 1f);
            clip.Fps = GetFloat(meta, "Fps", 30f);
            clip.Loop = meta.TryGetProperty("Loop", out var lp) && lp.GetBoolean();
            clip.FadeInTime = GetFloat(meta, "FadeInTime", 1.0f);
            clip.FadeOutTime = GetFloat(meta, "FadeOutTime", 1.0f);
        }
        if (root.TryGetProperty("Curves", out var curves))
        {
            foreach (var c in curves.EnumerateArray())
            {
                var curve = new MotionCurve
                {
                    Target = GetStr(c, "Target"),
                    Id = GetStr(c, "Id"),
                };
                if (c.TryGetProperty("Segments", out var segs))
                {
                    var arr = new List<float>();
                    foreach (var s in segs.EnumerateArray()) arr.Add(s.GetSingle());
                    ParseSegments(arr, curve.Segments);
                }
                clip.Curves.Add(curve);
            }
        }
        return clip;
    }

    private static void ParseSegments(List<float> arr, List<MotionSegment> output)
    {
        if (arr.Count < 2) return;
        float t = arr[0], v = arr[1];
        int i = 2;
        while (i < arr.Count)
        {
            int type = (int)arr[i++];
            var seg = new MotionSegment { StartTime = t, StartValue = v, Type = type };
            if (type == 1)
            {
                seg.C1Time = arr[i]; seg.C1Value = arr[i + 1];
                seg.C2Time = arr[i + 2]; seg.C2Value = arr[i + 3];
                seg.EndTime = arr[i + 4]; seg.EndValue = arr[i + 5];
                i += 6;
            }
            else
            {
                seg.EndTime = arr[i]; seg.EndValue = arr[i + 1];
                i += 2;
            }
            output.Add(seg);
            t = seg.EndTime;
            v = seg.EndValue;
        }
    }

    internal static float GetFloat(JsonElement el, string name, float fallback) =>
        el.TryGetProperty(name, out var v) ? v.GetSingle() : fallback;

    internal static string GetStr(JsonElement el, string name) =>
        el.TryGetProperty(name, out var v) ? v.GetString() ?? "" : "";
}
