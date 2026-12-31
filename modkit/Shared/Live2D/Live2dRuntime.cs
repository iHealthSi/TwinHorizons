// Live2dRuntime: drives a Moc3Model from model files (motions,
// expressions, pose, physics) plus eye blink and breath, in the
// Cubism Framework update order:
//   motions -> expressions -> external sets -> eye blink -> breath
//   -> physics -> pose -> moc3 evaluation.
// No Godot types; file text comes from a resolver delegate.
using System;
using System.Collections.Generic;
using System.Linq;

namespace TwinHorizons.Live2D;

public sealed class Live2dRuntime
{
    public Moc3Model Moc { get; }
    public Model3Data Model3 { get; }
    public float[] ParamValues { get; }
    public float[] PartOpacities { get; }
    /// <summary>The state before any motion: the moc3 defaults, or the values saved in the game's prefab.</summary>
    public float[] BaseValues { get; }
    public float[] BasePartOpacities { get; }
    /// <summary>Overall model opacity from motion "Model" curves (drawing layer multiplies).</summary>
    public float ModelOpacity { get; private set; } = 1f;
    public DrawableFrame[]? Frames { get; private set; }
    public IReadOnlyList<HitAreaData> HitAreas => Model3.HitAreas;
    public bool HasPhysics => physics != null;
    // Phase S3 audit fix: proof renders can freeze the simulation extras so
    // exe and oracle captures share identical parameters (default pose).
    public bool BreathEnabled { get; set; } = true;
    /// <summary>Blinks between the ones of the clips. No model of the game has the component for it.</summary>
    public bool BlinkEnabled { get; set; }
    public bool PhysicsEnabled { get; set; } = true;

    private readonly Dictionary<string, List<MotionClip>> motions = new();
    // Motion file stems (e.g. "Mgirl07_stand_a") -> clip, across all
    // groups. The cartoon story DSL names motions by file stem
    // (`set stand l2d_ailin Mgirl07_stand_a`), not by group/index.
    private readonly Dictionary<string, MotionClip> motionsByName = new();
    private readonly Dictionary<string, ExpressionClip> expressions = new();
    private readonly PhysicsRuntime? physics;
    private readonly PoseRuntime? pose;
    private readonly Dictionary<string, int> paramIndex = new();
    private readonly Dictionary<string, int> partIndex = new();
    private readonly Dictionary<int, float> externalSets = new();
    private readonly Dictionary<int, float> externalAdds = new();

    private MotionClip? currentMotion;
    private float motionTime;
    private bool motionLoop;
    /// <summary>Seconds the present motion has run, rounds of a loop and a later start included: the clock of the game's Animator.</summary>
    public float MotionClock { get; private set; }
    // As the Animator of the game: a clip starts at once and keeps its last pose at its end; only a cross fade
    // blends two clips, over the length that the caller gives. The fade times in the motion files mean nothing.
    private MotionClip? outgoingMotion;
    private float outgoingTime;
    private bool outgoingLoop;
    private float crossFade, blend = 1f;
    private readonly float[] otherParams, otherParts;

    private ExpressionClip? currentExpression;
    private float expressionWeight;
    private bool expressionFadingOut;

    // Eye blink state (Framework CubismEyeBlink timings).
    private readonly List<int> eyeBlinkParams = new();
    private enum BlinkState { First, Interval, Closing, Closed, Opening }
    private BlinkState blinkState = BlinkState.First;
    private float blinkUserTime;
    private float blinkStateStart;
    private float blinkNextTime;
    private const float BlinkInterval = 4.0f;
    private const float BlinkClosing = 0.1f;
    private const float BlinkClosed = 0.05f;
    private const float BlinkOpening = 0.15f;
    private readonly Random rng = new(20261211);

    // Breath: the game's own Live2DBreath (dump.cs Game.Live2DBreath;
    // disasm work/logs/phaseS3/dis-breath.txt): Awake finds the single
    // parameter "PARAM_BREATH"; CustomLateUpdate ramps it 0..1 as a
    // triangle at breathMult/s (ctor defaults sign=+1, mult=0.75).
    // NOT the Cubism sample breath table (which also drives ANGLE_*):
    // driving PARAM_ANGLE_X revealed the head-turn eye-shadow
    // drawables (girl07 D_PSD9_00/01) at front pose (phase S3).
    private int breathParamIndex = -1;
    private float breathValue;
    private int breathSign = 1;
    private const float BreathMult = 0.75f;

    public Live2dRuntime(Moc3Model moc, Model3Data model3, Func<string, string?> readText)
    {
        Moc = moc;
        Model3 = model3;
        ParamValues = (float[])moc.ParameterDefaultValues.Clone();
        PartOpacities = new float[moc.PartCount];
        Array.Fill(PartOpacities, 1f);
        BaseValues = (float[])moc.ParameterDefaultValues.Clone();
        BasePartOpacities = (float[])PartOpacities.Clone();
        otherParams = new float[ParamValues.Length];
        otherParts = new float[PartOpacities.Length];
        for (int i = 0; i < moc.ParameterIds.Length; i++) paramIndex[moc.ParameterIds[i]] = i;
        for (int i = 0; i < moc.PartIds.Length; i++) partIndex[moc.PartIds[i]] = i;

        foreach (var (group, files) in model3.MotionFiles)
        {
            var clips = new List<MotionClip>();
            foreach (string file in files)
            {
                string? text = readText(file);
                if (text != null)
                {
                    var clip = MotionClip.Parse(text);
                    clips.Add(clip);
                    string stem = System.IO.Path.GetFileNameWithoutExtension(file);
                    if (stem.EndsWith(".motion3", StringComparison.OrdinalIgnoreCase))
                        stem = stem[..^".motion3".Length];
                    motionsByName[stem] = clip;
                    motionsByName[group + "/" + stem] = clip;
                }
            }
            motions[group] = clips;
        }
        foreach (string file in model3.ExpressionFiles)
        {
            string? text = readText(file);
            if (text == null) continue;
            string key = System.IO.Path.GetFileNameWithoutExtension(file);
            if (key.EndsWith(".exp3", StringComparison.OrdinalIgnoreCase)) key = key[..^".exp3".Length];
            expressions[key] = ExpressionClip.Parse(text);
        }
        if (model3.PhysicsFile != null)
        {
            string? text = readText(model3.PhysicsFile);
            if (text != null)
                physics = new PhysicsRuntime(Physics3Data.Parse(text), moc.ParameterIds);
        }
        if (model3.PoseFile != null)
        {
            string? text = readText(model3.PoseFile);
            if (text != null)
                pose = new PoseRuntime(Pose3Data.Parse(text), moc.PartIds);
        }

        // Eye blink targets: model3 Groups when present, else the
        // conventional eye-open parameter names of this game.
        var eyeIds = model3.EyeBlinkParameterIds.Count > 0
            ? model3.EyeBlinkParameterIds
            : new List<string> { "PARAM_EYE_L_OPEN", "PARAM_EYE_R_OPEN", "ParamEyeLOpen", "ParamEyeROpen" };
        foreach (string id in eyeIds)
            if (paramIndex.TryGetValue(id, out int pi) && !eyeBlinkParams.Contains(pi))
                eyeBlinkParams.Add(pi);

        // Breath target: exactly "PARAM_BREATH" (Live2DBreath.Awake).
        if (paramIndex.TryGetValue("PARAM_BREATH", out int breathPi))
            breathParamIndex = breathPi;

    }

    public bool TryGetMotionCount(string group, out int count)
    {
        count = motions.TryGetValue(group, out var clips) ? clips.Count : 0;
        return count > 0;
    }

    /// <summary>Play a motion by file stem (any group). Returns its
    /// duration in seconds (0 when the model has no such motion).</summary>
    public bool TryPlayMotionByName(string name, bool loop, out float duration, float fade = 0f, float start = 0f)
    {
        duration = 0f;
        if (!motionsByName.TryGetValue(name, out var clip)) return false;
        (outgoingMotion, outgoingTime, outgoingLoop) = fade > 0f && currentMotion != null ? (currentMotion, motionTime, motionLoop) : (null, 0f, false);
        crossFade = fade;
        blend = 0f;
        currentMotion = clip;
        motionTime = MotionClock = start;
        motionLoop = loop || clip.Loop;
        duration = clip.Duration;
        return true;
    }

    public bool HasMotion(string name) => motionsByName.ContainsKey(name);

    public bool StartExpression(string name)
    {
        if (!expressions.TryGetValue(name, out var clip)) return false;
        currentExpression = clip;
        expressionWeight = 0f;
        expressionFadingOut = false;
        return true;
    }

    public void StopExpression()
    {
        if (currentExpression != null) expressionFadingOut = true;
    }

    public void SetParameterById(string id, float value)
    {
        if (paramIndex.TryGetValue(id, out int pi)) externalSets[pi] = value;
    }

    /// <summary>What the look at the pointer adds to the parameters, on top of the clip.</summary>
    public IReadOnlyDictionary<string, float>? Look;
    /// <summary>Parameters that have this value whatever the clip and the physics say: the mouth of a girl who speaks.</summary>
    public IReadOnlyDictionary<string, float>? Fixed;

    public void AddParameterValueById(string id, float delta, float weight = 1f)
    {
        if (paramIndex.TryGetValue(id, out int pi))
            externalAdds[pi] = externalAdds.TryGetValue(pi, out float cur) ? cur : 0f;
        if (paramIndex.TryGetValue(id, out int pi2))
            externalAdds[pi2] += delta * weight;
    }

    private void ClampParams()
    {
        var mins = Moc.ParameterMinValues;
        var maxs = Moc.ParameterMaxValues;
        for (int i = 0; i < ParamValues.Length; i++)
            ParamValues[i] = Math.Clamp(ParamValues[i], mins[i], maxs[i]);
    }

    private static float Advance(MotionClip clip, float time, bool loop, float dt)
    {
        time += dt;
        if (time < clip.Duration || clip.Duration <= 0f) return time;
        return loop ? time % clip.Duration : clip.Duration;
    }

    private void ApplyMotion(MotionClip clip, float time)
    {
        foreach (var curve in clip.Curves)
        {
            float v = curve.Evaluate(time);
            if (curve.Target == "Parameter") { if (paramIndex.TryGetValue(curve.Id, out int pi)) ParamValues[pi] = v; }
            else if (curve.Target == "PartOpacity") { if (partIndex.TryGetValue(curve.Id, out int pa)) PartOpacities[pa] = v; }
            else if (curve.Target == "Model" && curve.Id == "Opacity") ModelOpacity = v;
        }
    }

    private void Rest()
    {
        Array.Copy(BaseValues, ParamValues, ParamValues.Length);
        Array.Copy(BasePartOpacities, PartOpacities, PartOpacities.Length);
        ModelOpacity = 1f;
    }

    private float UpdateBlink(float dt)
    {
        blinkUserTime += dt;
        float factor;
        switch (blinkState)
        {
            case BlinkState.Closing:
            {
                float t = (blinkUserTime - blinkStateStart) / BlinkClosing;
                if (t >= 1f) { t = 1f; blinkState = BlinkState.Closed; blinkStateStart = blinkUserTime; }
                factor = 1f - t;
                break;
            }
            case BlinkState.Closed:
            {
                float t = (blinkUserTime - blinkStateStart) / BlinkClosed;
                if (t >= 1f) { blinkState = BlinkState.Opening; blinkStateStart = blinkUserTime; }
                factor = 0f;
                break;
            }
            case BlinkState.Opening:
            {
                float t = (blinkUserTime - blinkStateStart) / BlinkOpening;
                if (t >= 1f) { t = 1f; blinkState = BlinkState.Interval; blinkNextTime = DetermineNextBlink(); }
                factor = t;
                break;
            }
            case BlinkState.Interval:
                if (blinkNextTime < blinkUserTime) { blinkState = BlinkState.Closing; blinkStateStart = blinkUserTime; }
                factor = 1f;
                break;
            default: // First
                blinkState = BlinkState.Interval;
                blinkNextTime = DetermineNextBlink();
                factor = 1f;
                break;
        }
        return factor;
    }

    private float DetermineNextBlink() =>
        blinkUserTime + (float)rng.NextDouble() * (2f * BlinkInterval - 1f);

    /// <summary>The motion stays at its present pose; blinking, breath and physics go on.</summary>
    public bool Held;

    public DrawableFrame[] Update(float dt)
    {
        Move(dt);
        Frames = Moc.Evaluate(ParamValues, PartOpacities);
        return Frames;
    }

    private void Swing(float dt)
    {
        physics?.Evaluate(ParamValues, Moc.ParameterMinValues, Moc.ParameterMaxValues, Moc.ParameterDefaultValues, dt);
    }
    /// <summary>One step of the parameters: clip, expression, look, breath, physics. The meshes keep their places.</summary>
    public void Move(float dt)
    {
        Rest();
        if (currentMotion != null)
        {
            float step = Held ? 0f : dt;
            motionTime = Advance(currentMotion, motionTime, motionLoop, step);
            MotionClock += step;
            if (outgoingMotion != null && (blend += step / crossFade) >= 1f) outgoingMotion = null;
            if (outgoingMotion != null)
            {
                outgoingTime = Advance(outgoingMotion, outgoingTime, outgoingLoop, step);
                ApplyMotion(outgoingMotion, outgoingTime);
                Array.Copy(ParamValues, otherParams, otherParams.Length);
                Array.Copy(PartOpacities, otherParts, otherParts.Length);
                float opacity = ModelOpacity;
                Rest();
                ApplyMotion(currentMotion, motionTime);
                for (int i = 0; i < ParamValues.Length; i++) ParamValues[i] = otherParams[i] + (ParamValues[i] - otherParams[i]) * blend;
                for (int i = 0; i < PartOpacities.Length; i++) PartOpacities[i] = otherParts[i] + (PartOpacities[i] - otherParts[i]) * blend;
                ModelOpacity = opacity + (ModelOpacity - opacity) * blend;
            }
            else ApplyMotion(currentMotion, motionTime);
        }

        // Expressions.
        if (currentExpression != null)
        {
            if (!expressionFadingOut)
            {
                float fadeIn = currentExpression.FadeInTime;
                expressionWeight = fadeIn > 0f ? Math.Min(expressionWeight + dt / fadeIn, 1f) : 1f;
            }
            else
            {
                float fadeOut = currentExpression.FadeOutTime;
                expressionWeight = fadeOut > 0f ? Math.Max(expressionWeight - dt / fadeOut, 0f) : 0f;
                if (expressionWeight <= 0f) currentExpression = null;
            }
            if (currentExpression != null)
            {
                foreach (var p in currentExpression.Parameters)
                {
                    if (!paramIndex.TryGetValue(p.Id, out int pi)) continue;
                    float cur = ParamValues[pi];
                    float next = ExpressionClip.ApplyBlend(cur, p.Value, p.Blend, expressionWeight);
                    ParamValues[pi] = next;
                }
            }
        }

        // External sets/adds (gameplay code between updates).
        foreach (var (pi, v) in externalSets) ParamValues[pi] = v;
        foreach (var (pi, v) in externalAdds) ParamValues[pi] += v;
        if (Look != null) foreach (var (id, v) in Look) if (paramIndex.TryGetValue(id, out int pi)) ParamValues[pi] += v;

        // Eye blink (multiply eye-open parameters).
        if (BlinkEnabled && eyeBlinkParams.Count > 0)
        {
            float blink = UpdateBlink(dt);
            if (blink != 1f)
                foreach (int pi in eyeBlinkParams) ParamValues[pi] *= blink;
        }

        // Breath: Live2DBreath.CustomLateUpdate — triangle ramp on
        // PARAM_BREATH only (BlendToValue overwrite), flips at 0/1.
        if (BreathEnabled && breathParamIndex >= 0)
        {
            breathValue += dt * breathSign * BreathMult;
            if (breathValue >= 1f) { breathSign = -1; breathValue = 1f; }
            else if (breathValue <= 0f) { breathSign = 1; breathValue = 0f; }
            ParamValues[breathParamIndex] = breathValue;
        }

        // Physics sees the values as the clip left them: one outside its range counts as 0 there.
        if (PhysicsEnabled)
            Swing(dt);
        if (Fixed != null) foreach (var (id, v) in Fixed) if (paramIndex.TryGetValue(id, out int pi)) ParamValues[pi] = v;
        ClampParams();

        // Pose fading over part opacities.
        pose?.Apply(PartOpacities, dt);
    }
}
