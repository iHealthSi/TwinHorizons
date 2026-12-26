// Bakes clips of the classic client's Live2D (Cubism 2) models: the client's own Live2D library computes every pose,
// and this program writes the meshes of each frame to a file that web/classic-model.js plays.
//
// Usage: ClassicPose <job.json>
// job: {"moc": file, "physics": file or null, "defaults": [["PARAM_ID", value], ...], "base": file or null,
//       "clips": [{"motion": file, "expression": file or null, "out": file}]}
// base (JSON): canvas size; per mesh its id, texture page, blend (0 normal, 1 add, 2 multiply), uv, triangles.
// clip (binary, little endian): "CLP2", then int32 meshes, points, frames, loops (1: the end meets the start, 0: the
//       end is another pose); float32 seconds, scale. Then per frame:
//       u16[meshes] place in the draw order (0xFFFF: not there), u16[meshes] opacity * 65535,
//       int16[2 * points] x, y in canvas pixels * scale, y down.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.Json;
using live2d;

sealed class Mesh { public string Id; public int Texture, Blend, Points; public float[] Uv; public ushort[] Triangles; }

sealed class Catcher : DrawParam
{
    public readonly List<(string id, float opacity)> Seen = new();
    public readonly Dictionary<string, Mesh> Meshes = new();
    private string id;

    public override void setCurrentDDID(DrawDataID d) => id = d?.ToString();

    public override void drawTexture(int texture, int vertices, ushort[] triangles, float[] points, float[] uv, float opacity, int blend)
    {
        if (id == null || triangles == null || points == null)
            return;
        if (!Meshes.ContainsKey(id))
            Meshes[id] = new Mesh { Id = id, Texture = texture, Blend = blend, Points = points.Length / 2,
                                    Uv = (float[])uv.Clone(), Triangles = (ushort[])triangles.Clone() };
        Seen.Add((id, opacity));
    }

    public override void drawLast() { }
}

sealed class Model : ALive2DModel
{
    public readonly Catcher Out = new();
    /// <summary>The parameters before any clip.</summary>
    public (string id, float value)[] Rest;
    public override DrawParam getDrawParam() => Out;
    public override void draw() => getModelContext().draw(Out);
}

/// <summary>One change an expression makes to a parameter.</summary>
readonly record struct Change(string Id, string How, float Value);

/// <summary>A wave the client adds to the pose: seconds of one turn, parameter, size (added at half weight).</summary>
readonly record struct Sway(float Period, string Id, float Size);

static class Program
{
    const int Fps = 30, Steps = 2;               // stored frames in a second; motion and physics steps in a frame
    const float WarmUp = 8;                      // seconds of the loop before the first stored frame: the hair settles
    const float Breath = 3.2345f;
    static readonly Sway[] Sways = { new(6.5345f, "PARAM_ANGLE_X", 15), new(3.5345f, "PARAM_ANGLE_Y", 8),
                                     new(5.5345f, "PARAM_ANGLE_Z", 10), new(15.5345f, "PARAM_BODY_ANGLE_X", 5) };
    static readonly FieldInfo Clock = typeof(UtSystem).GetField("userTimeMSec", BindingFlags.NonPublic | BindingFlags.Static);

    static int Main(string[] args)
    {
        if (args.Length != 1) { Console.Error.WriteLine("usage: ClassicPose <job.json>"); return 2; }
        // the library would hand masked meshes to its Unity part. The models of the client have no masks; Ignore keeps every mesh plain
        typeof(DrawParam).GetField("CLIP_METHOD", BindingFlags.NonPublic | BindingFlags.Static).SetValue(null, DrawParam.ClippingMethod.Ignore);
        using var doc = JsonDocument.Parse(File.ReadAllText(args[0]));
        var job = doc.RootElement;
        var model = Load(job, out var meshes);
        if (Text(job, "base") is string path) WriteBase(path, model, meshes);
        foreach (var clip in job.GetProperty("clips").EnumerateArray())
            Bake(model, meshes, Text(job, "physics"), Text(clip, "motion"), Text(clip, "expression"), Text(clip, "out"));
        Console.WriteLine("OK");
        return 0;
    }

    static string Text(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String && v.GetString() != "" ? v.GetString() : null;

    static float Number(JsonElement e, string name, float other) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Number ? v.GetSingle() : other;

    static Model Load(JsonElement job, out Mesh[] meshes)
    {
        var model = new Model();
        using (var s = new MemoryStream(File.ReadAllBytes(Text(job, "moc")))) ALive2DModel.loadModel_exe(model, s);
        if (model.getModelImpl() == null) throw new InvalidDataException("not a Live2D model");
        model.init();
        foreach (var d in job.GetProperty("defaults").EnumerateArray()) model.setParamFloat(d[0].GetString(), d[1].GetSingle());
        model.saveParam();
        var ranges = model.getModelImpl().getParamDefSet().getParamDefFloatList();
        model.Rest = ranges.Select(p => p.getParamID().ToString()).Select(id => (id, model.getParamFloat(id))).ToArray();

        // a mesh out of the range of its parameters is not there: look at the ends of every parameter to find them all
        var c = model.getModelContext();
        var drawn = model.getModelImpl().getPartsDataList().SelectMany(p => p.getDrawData()).ToArray();
        void Look()
        {
            model.update();
            foreach (var d in drawn)
            {
                int i = c.getDrawDataIndex(d.getDrawDataID());
                if (i < 0 || !c.getDrawContext(i).isAvailable()) continue;
                model.Out.setCurrentDDID(d.getDrawDataID());
                d.draw(model.Out, c, c.getDrawContext(i));
            }
        }
        Look();
        foreach (var p in ranges)
            foreach (float v in new[] { p.getMinValue(), p.getMaxValue() })
            {
                model.loadParam();
                model.setParamFloat(p.getParamID().ToString(), v);
                Look();
            }
        model.loadParam();
        meshes = drawn.Select(d => d.getDrawDataID().ToString()).Distinct().Where(model.Out.Meshes.ContainsKey)
                                .Select(id => model.Out.Meshes[id]).ToArray();
        return model;
    }

    static void WriteBase(string path, Model model, Mesh[] meshes) => Save(path, s => JsonSerializer.Serialize(s, new
    {
        canvas = new[] { model.getCanvasWidth(), model.getCanvasHeight() },
        meshes = meshes.Select(m => new { id = m.Id, tex = m.Texture, blend = m.Blend, uv = m.Uv, idx = m.Triangles.Select(i => (int)i).ToArray() }),
    }));

    static void Save(string path, Action<Stream> write)
    {
        string part = path + "." + Environment.ProcessId + ".tmp";
        using (var s = File.Create(part)) write(s);
        File.Move(part, path, true);
    }

    static void Bake(Model model, Mesh[] meshes, string physicsFile, string motionFile, string expressionFile, string outFile)
    {
        var motion = Live2DMotion.loadMotion(File.ReadAllBytes(motionFile));
        motion.setFadeIn(0); motion.setFadeOut(0);                         // the page fades between clips
        float seconds = Math.Max(motion.getDurationMSec() / 1000f, 1f / Fps);
        int frames = Math.Max(1, (int)MathF.Round(seconds * Fps)), steps = frames * Steps;
        var hair = physicsFile == null ? new List<PhysicsHair>() : ReadPhysics(physicsFile);
        var changes = expressionFile == null ? new List<Change>() : ReadExpression(expressionFile);
        Rest(model);
        var context = model.getModelContext();
        int[] number = meshes.Select(m => context.getDrawDataIndex(DrawDataID.getID(m.Id))).ToArray();
        var index = meshes.Select((m, i) => (m.Id, i)).ToDictionary(x => x.Id, x => x.i);
        int size = meshes.Sum(m => m.Points) * 2;

        // a clip that ends in another pose than it starts in cannot settle the hair by looping: its first pose is held instead
        float[] Ends(float t)
        {
            var queue = new MotionQueueManager(); queue.startMotion(motion);
            foreach (long now in new[] { 1000L, 1000 + (long)(t * 1000) }) { Clock.SetValue(null, now); model.loadParam(); queue.updateParam(model); model.saveParam(); }
            return model.Rest.Select(r => model.getParamFloat(r.id)).ToArray();
        }
        float[] first = Ends(0), last = Ends(seconds - 1f / Fps);
        bool meets = !model.Rest.Where((r, i) => Math.Abs(last[i] - first[i]) > 0.1f * Range(context, model.getParamIndex(r.id))).Any();
        Rest(model);

        long start = 1000;
        int loops = Math.Max(2, (int)MathF.Ceiling(WarmUp / seconds));
        var stored = new List<(ushort[] order, ushort[] opacity, float[] at)>(); float far = 1;
        for (int loop = 0; loop <= loops; loop++)
        {
            var queue = new MotionQueueManager();
            queue.startMotion(motion);
            for (int k = 0; k < steps; k++)
            {
                float t = seconds * k / steps;
                long now = start + (long)MathF.Round(t * 1000);
                Clock.SetValue(null, meets || loop == loops ? now : start);
                model.loadParam();
                queue.updateParam(model);
                model.saveParam();
                foreach (var c in changes)
                {
                    if (c.How == "mult") model.multParamFloat(c.Id, c.Value, 1);
                    else if (c.How == "set") model.setParamFloat(c.Id, c.Value, 1);
                    else model.addToParamFloat(c.Id, c.Value, 1);
                }
                foreach (var s in Sways) model.addToParamFloat(s.Id, Wave(t, seconds, s.Period, s.Size), 0.5f);
                model.setParamFloat("PARAM_BREATH", 0.5f + Wave(t, seconds, Breath, 0.5f), 1);
                foreach (var h in hair) h.update(model, now);
                if (loop < loops || k % Steps != 0) continue;

                model.update();
                model.Out.Seen.Clear();
                model.draw();
                var order = new ushort[meshes.Length]; Array.Fill(order, ushort.MaxValue);
                var opacity = new ushort[meshes.Length];
                for (int i = 0; i < model.Out.Seen.Count; i++)
                    if (index.TryGetValue(model.Out.Seen[i].id, out int m))
                    {
                        order[m] = (ushort)i;
                        opacity[m] = (ushort)MathF.Round(Math.Clamp(model.Out.Seen[i].opacity, 0, 1) * 65535);
                    }
                var at = new float[size]; int p = 0;
                for (int m = 0; m < meshes.Length; m++)
                {
                    int n = meshes[m].Points * 2;
                    if (context.getDrawContext(number[m]).isAvailable() && model.getTransformedPoints(number[m]) is float[] v)
                        for (int i = 0; i < n; i++) { at[p + i] = v[i]; far = Math.Max(far, Math.Abs(v[i])); }
                    else if (stored.Count > 0) Array.Copy(stored[^1].at, p, at, p, n);
                    p += n;
                }
                stored.Add((order, opacity, at));
            }
            start += (long)MathF.Round(seconds * 1000);
        }

        float scale = Math.Min(16, 32000 / far);
        Save(outFile, s =>
        {
            using var w = new BinaryWriter(s, System.Text.Encoding.ASCII, true);
            w.Write("CLP2"u8); w.Write(meshes.Length); w.Write(size / 2); w.Write(stored.Count); w.Write(meets ? 1 : 0); w.Write(seconds); w.Write(scale);
            foreach (var (order, opacity, at) in stored)
            {
                foreach (ushort v in order) w.Write(v);
                foreach (ushort v in opacity) w.Write(v);
                foreach (float v in at) w.Write((short)MathF.Round(v * scale));
            }
        });
    }

    static void Rest(Model model)
    {
        foreach (var (id, value) in model.Rest) model.setParamFloat(id, value);
        model.saveParam();
    }

    static float Range(ModelContext c, int i) => c.getParamMax(i) - c.getParamMin(i);

    /// <summary>The client's waves run on its clock. Here each clip holds whole turns, so it loops and meets the next clip at rest; in a
    /// clip shorter than one turn the wave is smaller, at the same speed.</summary>
    static float Wave(float t, float seconds, float period, float size)
    {
        float turns = MathF.Max(1, MathF.Round(seconds / period));
        return size * MathF.Min(1, seconds / period) * MathF.Sin(2 * MathF.PI * turns * t / seconds);
    }

    /// <summary>Cubism 2 expression file: a value is given against its default ("add": the difference, "mult": the ratio, "set": the value).</summary>
    static List<Change> ReadExpression(string file)
    {
        var list = new List<Change>();
        using var doc = JsonDocument.Parse(File.ReadAllText(file));
        if (!doc.RootElement.TryGetProperty("params", out var items) || items.ValueKind != JsonValueKind.Array) return list;
        foreach (var p in items.EnumerateArray())
        {
            string how = Text(p, "calc") ?? "add";
            float v = Number(p, "val", 0), at = Number(p, "def", how == "mult" ? 1 : 0);
            list.Add(new Change(p.GetProperty("id").GetString(), how, how == "mult" ? v / (at == 0 ? 1 : at) : how == "set" ? v : v - at));
        }
        list.Reverse();                                                    // the client goes through them from the last one
        return list;
    }

    /// <summary>Cubism 2 physics file: pendulums that some parameters push and that move other parameters.</summary>
    static List<PhysicsHair> ReadPhysics(string file)
    {
        var list = new List<PhysicsHair>();
        using var doc = JsonDocument.Parse(File.ReadAllText(file));
        foreach (var e in doc.RootElement.GetProperty("physics_hair").EnumerateArray())
        {
            var hair = new PhysicsHair(); var setup = e.GetProperty("setup");
            hair.setup(Number(setup, "length", 0), Number(setup, "regist", 0), Number(setup, "mass", 0));
            foreach (var s in e.GetProperty("src").EnumerateArray())
                hair.addSrcParam(Text(s, "ptype") switch { "y" => PhysicsHair.Src.SRC_TO_Y, "angle" => PhysicsHair.Src.SRC_TO_G_ANGLE, _ => PhysicsHair.Src.SRC_TO_X },
                                 Text(s, "id"), Number(s, "scale", 0), Number(s, "weight", 0));
            foreach (var t in e.GetProperty("targets").EnumerateArray())
                hair.addTargetParam(Text(t, "ptype") == "angle_v" ? PhysicsHair.Target.TARGET_FROM_ANGLE_V : PhysicsHair.Target.TARGET_FROM_ANGLE,
                                    Text(t, "id"), Number(t, "scale", 0), Number(t, "weight", 0));
            list.Add(hair);
        }
        return list;
    }
}
