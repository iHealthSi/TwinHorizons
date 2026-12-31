// Expression3Json: Cubism exp3.json parser + blend application.
// Pose3Json: Cubism pose3.json parser + group opacity fading
// (Framework CubismPose algorithm: within a group the first part
// whose current opacity is visible fades in, linked parts copy its
// opacity model as in the vetted Mocari implementation).
using System;
using System.Collections.Generic;
using System.Text.Json;

namespace TwinHorizons.Live2D;

public enum ExpressionBlend { Add, Multiply, Overwrite }

public sealed class ExpressionParameterData
{
    public string Id = "";
    public float Value;
    public ExpressionBlend Blend = ExpressionBlend.Add;
}

public sealed class ExpressionClip
{
    public float FadeInTime = 1.0f;
    public float FadeOutTime = 1.0f;
    public List<ExpressionParameterData> Parameters = new();

    public static ExpressionClip Parse(string json)
    {
        var clip = new ExpressionClip();
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        clip.FadeInTime = MotionClip.GetFloat(root, "FadeInTime", 1.0f);
        clip.FadeOutTime = MotionClip.GetFloat(root, "FadeOutTime", 1.0f);
        if (root.TryGetProperty("Parameters", out var ps))
        {
            foreach (var p in ps.EnumerateArray())
            {
                string blend = MotionClip.GetStr(p, "Blend");
                clip.Parameters.Add(new ExpressionParameterData
                {
                    Id = MotionClip.GetStr(p, "Id"),
                    Value = MotionClip.GetFloat(p, "Value", 0f),
                    Blend = blend == "Multiply" ? ExpressionBlend.Multiply
                        : blend == "Overwrite" ? ExpressionBlend.Overwrite
                        : ExpressionBlend.Add,
                });
            }
        }
        return clip;
    }

    public static float ApplyBlend(float current, float value, ExpressionBlend blend, float weight)
    {
        return blend switch
        {
            ExpressionBlend.Multiply => current * (1.0f + (value - 1.0f) * weight),
            ExpressionBlend.Overwrite => current * (1.0f - weight) + value * weight,
            _ => current + value * weight,
        };
    }
}

public sealed class PosePartData
{
    public string Id = "";
    public List<string> Links = new();
}

public sealed class Pose3Data
{
    public float FadeInTime = 0.5f;
    public List<List<PosePartData>> Groups = new();

    public static Pose3Data Parse(string json)
    {
        var data = new Pose3Data();
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        data.FadeInTime = MotionClip.GetFloat(root, "FadeInTime", 0.5f);
        if (root.TryGetProperty("Groups", out var groups))
        {
            foreach (var g in groups.EnumerateArray())
            {
                var group = new List<PosePartData>();
                foreach (var part in g.EnumerateArray())
                {
                    var pd = new PosePartData { Id = MotionClip.GetStr(part, "Id") };
                    if (part.TryGetProperty("Link", out var links))
                        foreach (var l in links.EnumerateArray())
                            pd.Links.Add(l.GetString() ?? "");
                    group.Add(pd);
                }
                data.Groups.Add(group);
            }
        }
        return data;
    }
}

/// <summary>
/// Pose fading state: per-part opacities (independent of the motion
/// part opacities the pose reads each frame).
/// </summary>
public sealed class PoseRuntime
{
    private readonly Pose3Data data;
    private readonly Dictionary<string, int> partIndex;
    private readonly float[] poseOpacities;

    public PoseRuntime(Pose3Data data, IReadOnlyList<string> partIds)
    {
        this.data = data;
        partIndex = new Dictionary<string, int>();
        for (int i = 0; i < partIds.Count; i++) partIndex[partIds[i]] = i;
        poseOpacities = new float[partIds.Count];
        Array.Fill(poseOpacities, 1f);
    }

    /// <summary>
    /// Advance pose fading using the frame's motion part opacities as
    /// input visibility, then write final part opacities.
    /// </summary>
    public void Apply(float[] partOpacities, float dt)
    {
        float fadeTime = data.FadeInTime;
        foreach (var group in data.Groups)
        {
            // Find first visible part in the group.
            int visibleIndex = -1;
            float newOpacity = 1f;
            for (int gi = 0; gi < group.Count; gi++)
            {
                if (!partIndex.TryGetValue(group[gi].Id, out int pi)) continue;
                if (partOpacities[pi] <= 0.001f) continue;
                visibleIndex = pi;
                if (fadeTime != 0f)
                    newOpacity = Math.Min(poseOpacities[pi] + dt / fadeTime, 1f);
                break;
            }
            if (visibleIndex < 0 && group.Count > 0 && partIndex.TryGetValue(group[0].Id, out int first))
                visibleIndex = first;

            // Copy link opacities from each source part to its linked parts.
            foreach (var part in group)
            {
                if (!partIndex.TryGetValue(part.Id, out int src)) continue;
                foreach (string linkId in part.Links)
                    if (partIndex.TryGetValue(linkId, out int dst))
                        partOpacities[dst] = partOpacities[src];
            }

            // Fade group members toward target based on the visible part.
            foreach (var part in group)
            {
                if (!partIndex.TryGetValue(part.Id, out int pi)) continue;
                if (pi == visibleIndex)
                {
                    poseOpacities[pi] = newOpacity;
                    continue;
                }
                float targetOpacity = newOpacity < 0.5f
                    ? newOpacity * (0.5f - 1.0f) / 0.5f + 1.0f
                    : (1.0f - newOpacity) * 0.5f / (1.0f - 0.5f);
                float backOpacity = (1.0f - targetOpacity) * (1.0f - newOpacity);
                if (backOpacity > 0.15f && newOpacity != 1f)
                    targetOpacity = 1.0f - 0.15f / (1.0f - newOpacity);
                if (poseOpacities[pi] > targetOpacity)
                    poseOpacities[pi] = targetOpacity;
            }
        }
        for (int i = 0; i < partOpacities.Length; i++)
            partOpacities[i] *= poseOpacities[i];
    }
}
