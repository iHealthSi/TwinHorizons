// Moc3Model: Live2D moc3 v3.0 evaluator (no Godot types).
//
// Semantics derived from the moc3 format and verified against Cubism
// Core oracle dumps (tests/golden/l2d, Live2DGoldenTests, tolerance
// 1e-4). In short:
//  - Parameters drive keyforms through bindings: each entity (part,
//    warp/rotation deformer, art mesh) has a binding band; a band is a
//    list of bindings; each binding belongs to one parameter (the
//    parameter section partitions the binding list) and carries the
//    parameter keys for that entity. Per binding, the parameter value
//    gives piecewise-linear weights over its keys; keyform weights are
//    the tensor product (first binding fastest). A parameter value
//    outside a binding's key range makes the entity INACTIVE.
//  - Deformers compose root-first: a warp deformer's blended grid
//    points and a rotation deformer's blended origin are transformed
//    by the composed parent deformer (so they end up in model space),
//    a rotation's angle gains the parent angle (measured by probing
//    the composed parent with a small step) and its scale gains the
//    accumulated parent scale. A drawable is then transformed by its
//    composed immediate parent deformer only. An inactive deformer
//    makes its subtree inactive.
//  - Warp deformers work in a normalized local space: for point (x,y)
//    the grid coordinates are (x*cols, y*rows); inside the unit square
//    the value interpolates over the cell's two triangles (diagonal
//    from top-right to bottom-left corner), outside it follows the
//    virtual-cell extrapolation (near) / corner-affine plane (far)
//    used by Cubism. (Verified against the oracle: bilinear inside
//    cells gives ~1e-3 errors at non-default parameters, triangle
//    interpolation matches to ~1e-6.)
//  - Rotation deformer (composed): p' = M*p + originWorld with
//    M = scale * R(angle) * flip-signs.
//  - Opacity: art opacity * accumulated deformer opacity along the
//    chain * opacity of every part above it. DrawOrder = (int)(blended art draw
//    order + 0.001f) (nested-lerp blend; the +0.001f matches Cubism
//    Core's conversion on every oracle case - values landing just
//    below an integer, e.g. 658.999, report as the integer above).
//    RenderOrder: see Order(); checked for all models of the game with
//    tools/l2d-oracle/dump.mjs and Live2DCoreTests.
//  - Inactive (a parameter outside a binding's key range, beyond the
//    0.001 snapping tolerance) is STICKY, as in Cubism Core: a
//    deformer that is inactive this call keeps its previous composed
//    transform, and a drawable whose own band or immediate parent
//    deformer is inactive this call keeps its previous frame
//    (vertices, opacity, draw order) untouched - verified against
//    oracle update sequences. Both start at zero state, so a drawable
//    that was never active reads as zero vertices/opacity/draw order.
//    Evaluate calls are therefore stateful and order-dependent,
//    exactly like csmUpdateModel.
//  - Coordinates: file positions are y-down; evaluator output flips Y
//    to match Cubism Core model coordinates (y up), like the oracle.
//
// The warp outside-grid extrapolation and the rotation-parent probe
// follow the behaviour described by the vetted open reimplementation
// Mocari (MIT, Eatgrapes/Mocari); this code is an independent C#
// implementation of those format semantics.
using System;
using System.Collections.Generic;
using System.IO;

namespace TwinHorizons.Live2D;

public enum Live2DBlendMode
{
    Normal = 0,
    Additive = 1,
    Multiply = 2,
}

public sealed class DrawableFrame
{
    /// <summary>Flat [x0,y0,x1,y1,...] in Cubism model coordinates (y up).</summary>
    public float[] Vertices = Array.Empty<float>();
    public float Opacity;
    public int DrawOrder;
    public int RenderOrder;
    /// <summary>False while a parameter is outside the range of this mesh: it keeps its last shape, but the game does not draw it.</summary>
    public bool Active;
}

public sealed class Moc3Model
{
    private readonly Moc3Data data;
    private readonly int[] bindingOwner;
    private readonly int[][] bandBindings;
    private readonly int[] deformerOrder;
    private readonly DrawableFrame[] frames;

    // Static per-drawable info for the drawing layer.
    public string[] DrawableIds { get; }
    public int[] DrawableTextureIndices { get; }
    public Live2DBlendMode[] DrawableBlendModes { get; }
    public byte[] DrawableConstantFlags { get; }
    public int[] DrawableParentPartIndices { get; }
    public int[] DrawableVertexCounts { get; }
    public int[][] DrawableIndices { get; }
    public float[][] DrawableUvs { get; }
    public int[][] DrawableMasks { get; }

    public Moc3Data Data => data;
    public int ParameterCount => data.ParameterIds.Length;
    public int DrawableCount => data.ArtMeshIds.Length;
    public int PartCount => data.PartIds.Length;
    public string[] ParameterIds => data.ParameterIds;
    public float[] ParameterMinValues => data.ParameterMinValues;
    public float[] ParameterMaxValues => data.ParameterMaxValues;
    public float[] ParameterDefaultValues => data.ParameterDefaultValues;
    public string[] PartIds => data.PartIds;

    public Moc3Model(Moc3Data data)
    {
        this.data = data;

        // Binding -> owning parameter (parameter sections partition the
        // binding list in our files; refuse anything else loudly).
        int bindingCount = data.KeyformBindingKeysBeginIndices.Length;
        bindingOwner = new int[bindingCount];
        Array.Fill(bindingOwner, -1);
        for (int p = 0; p < data.ParameterIds.Length; p++)
        {
            int begin = data.ParameterKeyformBindingBeginIndices[p];
            int count = data.ParameterKeyformBindingCounts[p];
            for (int k = begin; k < begin + count; k++)
            {
                if (k < 0 || k >= bindingCount)
                    throw new InvalidDataException($"Parameter {data.ParameterIds[p]} binding index {k} out of range");
                if (bindingOwner[k] >= 0)
                    throw new InvalidDataException($"Binding {k} claimed by two parameters");
                bindingOwner[k] = p;
            }
        }
        for (int k = 0; k < bindingCount; k++)
            if (bindingOwner[k] < 0)
                throw new InvalidDataException($"Binding {k} has no owning parameter");

        // Bands -> binding indices (through the binding-index pool).
        int bandCount = data.KeyformBindingBandCounts.Length;
        bandBindings = new int[bandCount][];
        for (int b = 0; b < bandCount; b++)
        {
            int begin = data.KeyformBindingBandBeginIndices[b];
            int count = data.KeyformBindingBandCounts[b];
            var list = new int[count];
            for (int i = 0; i < count; i++)
                list[i] = data.KeyformBindingIndexIndices[begin + i];
            bandBindings[b] = list;
        }

        deformerOrder = ComputeDeformerOrder(data);

        // Static drawable info.
        int n = DrawableCount;
        DrawableIds = data.ArtMeshIds;
        DrawableTextureIndices = data.ArtMeshTextureIndices;
        DrawableConstantFlags = data.ArtMeshDrawableFlags;
        DrawableParentPartIndices = data.ArtMeshParentPartIndices;
        DrawableVertexCounts = data.ArtMeshVertexCounts;
        DrawableBlendModes = new Live2DBlendMode[n];
        DrawableIndices = new int[n][];
        DrawableUvs = new float[n][];
        DrawableMasks = new int[n][];
        for (int i = 0; i < n; i++)
        {
            byte flags = data.ArtMeshDrawableFlags[i];
            DrawableBlendModes[i] = (flags & 1) != 0 ? Live2DBlendMode.Additive
                : (flags & 2) != 0 ? Live2DBlendMode.Multiply
                : Live2DBlendMode.Normal;
            int icount = data.ArtMeshIndexCounts[i];
            int ibegin = data.ArtMeshPositionIndexBeginIndices[i];
            var idx = new int[icount];
            for (int j = 0; j < icount; j++)
                idx[j] = data.PositionIndexIndices[ibegin + j];
            DrawableIndices[i] = idx;
            int vcount = data.ArtMeshVertexCounts[i];
            int ubegin = data.ArtMeshUvBeginIndices[i];
            var uv = new float[vcount * 2];
            Array.Copy(data.UvXys, ubegin, uv, 0, vcount * 2);
            DrawableUvs[i] = uv;
            int mbegin = data.ArtMeshMaskBeginIndices[i];
            int mcount = data.ArtMeshMaskCounts[i];
            var masks = new List<int>();
            for (int j = 0; j < mcount; j++)
            {
                int mi = data.DrawableMaskArtMeshIndices[mbegin + j];
                if (mi >= 0) masks.Add(mi);
            }
            DrawableMasks[i] = masks.ToArray();
        }

        frames = new DrawableFrame[n];
        for (int i = 0; i < n; i++)
            frames[i] = new DrawableFrame { Vertices = new float[data.ArtMeshVertexCounts[i] * 2] };
    }

    private static int[] ComputeDeformerOrder(Moc3Data d)
    {
        int count = d.DeformerTypes.Length;
        var order = new List<int>(count);
        var done = new bool[count];
        var todo = new List<int>();
        for (int i = 0; i < count; i++) todo.Add(i);
        while (todo.Count > 0)
        {
            var next = new List<int>();
            foreach (int idx in todo)
            {
                int parent = d.DeformerParentDeformerIndices[idx];
                if (parent < 0 || done[parent])
                {
                    order.Add(idx);
                    done[idx] = true;
                }
                else next.Add(idx);
            }
            if (next.Count == todo.Count)
                throw new InvalidDataException("Deformer hierarchy has a cycle");
            todo = next;
        }
        return order.ToArray();
    }

    private readonly struct AxisInfo
    {
        public readonly int Count;
        public readonly int Left;
        public readonly float T;
        public AxisInfo(int count, int left, float t) { Count = count; Left = left; T = t; }
    }

    // Every mesh and deformer asks in every frame of every girl, so the answers are written into buffers of the model: no garbage.
    // What one call gives is good until the next call.
    private AxisInfo[] axisBuffer = new AxisInfo[8];
    private float[] orderNow = new float[16], orderNext = new float[16];
    private (int Key, int At)[]?[]? groupLists;

    /// <summary>
    /// Per-binding key intervals for a band in axisBuffer: their number, or -1 when inactive.
    /// Band 0 (empty) yields an empty axis list.
    /// </summary>
    private int TryAxes(int band, float[] paramValues)
    {
        if (band == 0 || band < 0 || band >= bandBindings.Length)
            return 0;
        int[] bindings = bandBindings[band];
        if (axisBuffer.Length < bindings.Length) axisBuffer = new AxisInfo[bindings.Length];
        var axes = axisBuffer;
        for (int i = 0; i < bindings.Length; i++)
        {
            int bi = bindings[i];
            int keysBegin = data.KeyformBindingKeysBeginIndices[bi];
            int keysCount = data.KeyformBindingKeysCounts[bi];
            float v = paramValues[bindingOwner[bi]];
            if (!TryInterval(keysBegin, keysCount, v, out int j, out float t)) return -1;
            axes[i] = new AxisInfo(keysCount, j, t);
        }
        return bindings.Length;
    }

    /// <summary>
    /// Keyform slots for a band in slotsNow, as (flat keyform index, weight) pairs: their number, or
    /// -1 when inactive (a parameter outside a binding's key range).
    /// Band 0 (empty) is a single keyform with weight 1.
    /// </summary>
    private (int Index, float Weight)[] slotsNow = new (int, float)[16], slotsNext = new (int, float)[16];

    private int TrySlots(int band, float[] paramValues) => TrySlots(band, paramValues, out _);

    private int TrySlots(int band, float[] paramValues, out int axisCount)
    {
        axisCount = TryAxes(band, paramValues);
        if (axisCount < 0) return -1;
        var ax = axisBuffer.AsSpan(0, axisCount);
        // Two slots for each axis at most; this runs for every mesh and deformer in every frame, so it works in two buffers.
        if (slotsNow.Length < 1 << ax.Length) (slotsNow, slotsNext) = (new (int, float)[1 << ax.Length], new (int, float)[1 << ax.Length]);
        slotsNow[0] = (0, 1f);
        int count = 1, stride = 1;
        foreach (var axis in ax)
        {
            int n = 0;
            for (int s = 0; s < count; s++)
            {
                var (index, weight) = slotsNow[s];
                if (axis.T < 1f) slotsNext[n++] = (index + axis.Left * stride, weight * (1f - axis.T));
                if (axis.T > 0f && axis.Left + 1 < axis.Count) slotsNext[n++] = (index + (axis.Left + 1) * stride, weight * axis.T);
                else if (axis.T > 0f) slotsNext[n++] = (index + axis.Left * stride, weight * axis.T);
            }
            (slotsNow, slotsNext, count) = (slotsNext, slotsNow, n);
            stride *= axis.Count;
        }
        var slots = slotsNow;
        for (int i = 1; i < count; i++)
            for (int k = i; k > 0 && slots[k].Index < slots[k - 1].Index; k--) (slots[k], slots[k - 1]) = (slots[k - 1], slots[k]);
        return count;
    }

    /// <summary>
    /// Nested-lerp blend of keyform draw orders: collapse one binding
    /// axis at a time with a + (b-a)*t in float arithmetic. This is
    /// how Cubism computes the blended draw order (verified: weighted
    /// summation lands just below integers and truncates wrong on
    /// ~1-3% of drawable-cases; nested lerp matches exactly).
    /// </summary>
    private float BlendDrawOrderNested(int axisCount, int kfBegin, float[] orders)
    {
        var axes = axisBuffer.AsSpan(0, axisCount);
        int total = 1;
        foreach (var ax in axes) total *= ax.Count;
        if (orderNow.Length < total) (orderNow, orderNext) = (new float[total], new float[total]);
        var cur = orderNow;
        for (int i = 0; i < total; i++)
            cur[i] = orders[kfBegin + i];
        // Collapse axes in band order; the first remaining axis is the
        // fastest-varying in the current packing.
        var buf = orderNext;
        int size = total;
        for (int a = 0; a < axes.Length; a++)
        {
            var ax = axes[a];
            int newSize = size / ax.Count;
            for (int i = 0; i < newSize; i++)
            {
                float va = cur[i * ax.Count + ax.Left];
                float vb = ax.Left + 1 < ax.Count ? cur[i * ax.Count + ax.Left + 1] : va;
                buf[i] = va + (vb - va) * ax.T;
            }
            (cur, buf) = (buf, cur);
            size = newSize;
        }
        return cur[0];
    }

    // Key interval for a parameter value, with Cubism's key snapping:
    // a value within 0.001 of a key counts as exactly at that key;
    // a value more than 0.001 outside [first,last] keys is inactive.
    // (Mocari's compute_active_keyform_axis_interval describes the
    // same rule; verified against the oracle.)
    private bool TryInterval(int keysBegin, int keysCount, float v, out int leftIndex, out float t)
    {
        const float tol = 0.001f;
        const float minSpacing = 0.0015f;
        leftIndex = 0;
        t = 0f;
        if (keysCount <= 0) return false;
        float first = data.KeysValues[keysBegin];
        float last = data.KeysValues[keysBegin + keysCount - 1];
        if (v < first - tol || (keysCount == 1 && v == first - tol) || v >= last + tol)
            return false;
        if (v < first + tol)
        {
            leftIndex = 0;
            t = 0f;
            return true;
        }
        for (int j = 0; j < keysCount - 1; j++)
        {
            float left = data.KeysValues[keysBegin + j];
            float right = data.KeysValues[keysBegin + j + 1];
            if (v < right + tol)
            {
                if (v > right - tol || right - left < minSpacing)
                {
                    leftIndex = j + 1;
                    t = 0f;
                }
                else
                {
                    leftIndex = j;
                    t = (v - left) / (right - left);
                }
                return true;
            }
        }
        return false;
    }

    // ---- composed deformer state (persistent across Evaluate calls;
    // compActive means "composed during the current call") ----
    private bool[] compActive = Array.Empty<bool>();
    private float[] compOpacityAccum = Array.Empty<float>();
    private float[] compScaleAccum = Array.Empty<float>();
    private float[]?[] compWarpGrids = Array.Empty<float[]?>(); // per deformer, warp only
    private float[] compRotM00 = Array.Empty<float>();
    private float[] compRotM01 = Array.Empty<float>();
    private float[] compRotM10 = Array.Empty<float>();
    private float[] compRotM11 = Array.Empty<float>();
    private float[] compRotOriginWorldX = Array.Empty<float>();
    private float[] compRotOriginWorldY = Array.Empty<float>();
    private float[] compRotAngleTotal = Array.Empty<float>();
    private bool[] computedThisCall = Array.Empty<bool>();

    public DrawableFrame[] Evaluate(float[] paramValues, float[]? partOpacities = null)
    {
        int deformerCount = data.DeformerTypes.Length;
        if (compActive.Length != deformerCount)
        {
            compActive = new bool[deformerCount];
            compOpacityAccum = new float[deformerCount];
            compScaleAccum = new float[deformerCount];
            compWarpGrids = new float[]?[deformerCount];
            compRotM00 = new float[deformerCount];
            compRotM01 = new float[deformerCount];
            compRotM10 = new float[deformerCount];
            compRotM11 = new float[deformerCount];
            compRotOriginWorldX = new float[deformerCount];
            compRotOriginWorldY = new float[deformerCount];
            compRotAngleTotal = new float[deformerCount];
        }
        Array.Clear(compActive, 0, compActive.Length);
        if (computedThisCall.Length != DrawableCount)
            computedThisCall = new bool[DrawableCount];
        else
            Array.Clear(computedThisCall, 0, computedThisCall.Length);
        // compOpacityAccum / compScaleAccum / grids / matrices keep
        // their previous values: inactive deformers freeze (see header).

        foreach (int d in deformerOrder)
        {
            int parent = data.DeformerParentDeformerIndices[d];
            bool parentActive = parent < 0 || compActive[parent];
            int type = data.DeformerTypes[d];
            int si = data.DeformerSpecificIndices[d];
            if (type == 0)
            {
                int used = TrySlots(data.WarpKeyformBindingBandIndices[si], paramValues);
                if (used < 0 || !parentActive)
                {
                    continue; // frozen: keep previous composed grid
                }
                int vcount = data.WarpVertexCounts[si];
                var grid = compWarpGrids[d];
                if (grid == null || grid.Length != vcount * 2)
                {
                    grid = new float[vcount * 2];
                    compWarpGrids[d] = grid;
                }
                else Array.Clear(grid, 0, grid.Length);
                int kfBegin = data.WarpKeyformBeginIndices[si];
                float opacity = 0f;
                foreach (var (kf, w) in slotsNow.AsSpan(0, used))
                {
                    opacity += data.WarpKeyformOpacities[kfBegin + kf] * w;
                    int posBegin = data.WarpKeyformPositionBeginIndices[kfBegin + kf];
                    for (int i = 0; i < vcount * 2; i++)
                        grid[i] += data.KeyformPositionXys[posBegin + i] * w;
                }
                if (parent >= 0)
                {
                    int rows = data.WarpRows[si], cols = data.WarpCols[si];
                    for (int i = 0; i < vcount; i++)
                    {
                        ApplyComposed(parent, grid[i * 2], grid[i * 2 + 1], out float ox, out float oy);
                        grid[i * 2] = ox; grid[i * 2 + 1] = oy;
                    }
                }
                compActive[d] = true;
                compOpacityAccum[d] = opacity * (parent >= 0 ? compOpacityAccum[parent] : 1f);
                compScaleAccum[d] = parent >= 0 ? compScaleAccum[parent] : 1f;
            }
            else
            {
                int used = TrySlots(data.RotationKeyformBindingBandIndices[si], paramValues);
                if (used < 0 || !parentActive) continue;
                int kfBegin = data.RotationKeyformBeginIndices[si];
                float angle = data.RotationBaseAngles[si];
                float ox = 0f, oy = 0f, scale = 0f, opacity = 0f, flipXSum = 0f, flipYSum = 0f;
                foreach (var (kf, w) in slotsNow.AsSpan(0, used))
                {
                    int g = kfBegin + kf;
                    angle += data.RotationKeyformAngles[g] * w;
                    ox += data.RotationKeyformOriginXs[g] * w;
                    oy += data.RotationKeyformOriginYs[g] * w;
                    scale += data.RotationKeyformScales[g] * w;
                    opacity += data.RotationKeyformOpacities[g] * w;
                    if (data.RotationKeyformReflectXs[g]) flipXSum += w;
                    if (data.RotationKeyformReflectYs[g]) flipYSum += w;
                }
                bool flipX = (int)(flipXSum + 0.001f) != 0;
                bool flipY = (int)(flipYSum + 0.001f) != 0;
                float originWorldX = ox, originWorldY = oy;
                float parentAngle = 0f;
                float parentScaleAccum = 1f;
                if (parent >= 0)
                {
                    ApplyComposed(parent, ox, oy, out originWorldX, out originWorldY);
                    parentAngle = data.DeformerTypes[parent] == 1
                        ? compRotAngleTotal[parent]
                        : ProbeParentAngle(parent, ox, oy, originWorldX, originWorldY);
                    parentScaleAccum = compScaleAccum[parent];
                }
                float angleTotal = angle + parentAngle;
                compRotAngleTotal[d] = angleTotal;
                float scaleTotal = scale * parentScaleAccum;
                float th = angleTotal * (MathF.PI / 180f);
                float cos = MathF.Cos(th), sin = MathF.Sin(th);
                float signX = flipX ? -1f : 1f;
                float signY = flipY ? -1f : 1f;
                compRotM00[d] = cos * scaleTotal * signX;
                compRotM01[d] = -sin * scaleTotal * signY;
                compRotM10[d] = sin * scaleTotal * signX;
                compRotM11[d] = cos * scaleTotal * signY;
                compRotOriginWorldX[d] = originWorldX;
                compRotOriginWorldY[d] = originWorldY;
                compActive[d] = true;
                compOpacityAccum[d] = opacity * (parent >= 0 ? compOpacityAccum[parent] : 1f);
                compScaleAccum[d] = scaleTotal;
            }
        }

        for (int ai = 0; ai < DrawableCount; ai++)
        {
            var frame = frames[ai];
            int vcount = data.ArtMeshVertexCounts[ai];
            int used = TrySlots(data.ArtMeshKeyformBindingBandIndices[ai], paramValues, out int axes);
            int parent = data.ArtMeshParentDeformerIndices[ai];
            bool active = used >= 0 && (parent < 0 || compActive[parent]);
            if (!active)
            {
                frame.Active = false;
                continue; // frozen: keep previous frame (initial zeros)
            }
            frame.Active = true;
            int kfBegin = data.ArtMeshKeyformBeginIndices[ai];
            float opacity = 0f;
            float drawOrder = BlendDrawOrderNested(axes, kfBegin, data.ArtMeshKeyformDrawOrders);
            var verts = frame.Vertices;
            Array.Clear(verts, 0, verts.Length);
            foreach (var (kf, w) in slotsNow.AsSpan(0, used))
            {
                opacity += data.ArtMeshKeyformOpacities[kfBegin + kf] * w;
                int posBegin = data.ArtMeshKeyformPositionBeginIndices[kfBegin + kf];
                for (int i = 0; i < vcount * 2; i++)
                    verts[i] += data.KeyformPositionXys[posBegin + i] * w;
            }
            if (parent >= 0)
            {
                for (int i = 0; i < vcount; i++)
                {
                    ApplyComposed(parent, verts[i * 2], verts[i * 2 + 1], out float ox, out float oy);
                    verts[i * 2] = ox; verts[i * 2 + 1] = oy;
                }
                opacity *= compOpacityAccum[parent];
            }
            // Every part above it takes its share.
            if (partOpacities != null)
                for (int part = data.ArtMeshParentPartIndices[ai]; part >= 0 && part < partOpacities.Length; part = data.PartParentPartIndices[part])
                    opacity *= partOpacities[part];
            for (int i = 0; i < vcount; i++)
                verts[i * 2 + 1] = -verts[i * 2 + 1];
            frame.Opacity = opacity;
            frame.DrawOrder = (int)(drawOrder + 0.001f);
            computedThisCall[ai] = true;
        }

        Glue(paramValues);
        Order(paramValues);
        return frames;
    }

    /// <summary>
    /// Pulls the seams of two meshes together: each pair of points moves
    /// towards the other by its weight times the blended intensity.
    /// </summary>
    private void Glue(float[] paramValues)
    {
        for (int g = 0; g < data.GlueArtMeshIndexAs.Length; g++)
        {
            int a = data.GlueArtMeshIndexAs[g], b = data.GlueArtMeshIndexBs[g];
            if (!computedThisCall[a] || !computedThisCall[b]) continue;
            int used = TrySlots(data.GlueKeyformBindingBandIndices[g], paramValues);
            if (used < 0) continue;
            float intensity = 0f;
            foreach (var (kf, w) in slotsNow.AsSpan(0, used)) intensity += data.GlueKeyformIntensities[data.GlueKeyformBeginIndices[g] + kf] * w;
            float[] va = frames[a].Vertices, vb = frames[b].Vertices;
            for (int i = data.GlueInfoBeginIndices[g], end = i + data.GlueInfoCounts[g]; i < end; i += 2)
            {
                int pa = 2 * data.GlueInfoPositionIndices[i], pb = 2 * data.GlueInfoPositionIndices[i + 1];
                for (int c = 0; c < 2; c++)
                {
                    float between = vb[pb + c] - va[pa + c];
                    va[pa + c] += between * data.GlueInfoWeights[i] * intensity;
                    vb[pb + c] -= between * data.GlueInfoWeights[i + 1] * intensity;
                }
            }
        }
    }

    /// <summary>
    /// The place of each drawable in the picture. A part with a draw order
    /// group is one object among its neighbours: all it holds stays together.
    /// Within a group: by draw order, then in the order of the group's list.
    /// Objects without a value of this call count as 0, and no value lies
    /// outside the range of the group.
    /// </summary>
    private void Order(float[] paramValues)
    {
        int rank = 0;
        void Group(int g)
        {
            int begin = data.DrawOrderGroupObjectBeginIndices[g], count = data.DrawOrderGroupObjectCounts[g];
            var lists = groupLists ??= new (int Key, int At)[]?[data.DrawOrderGroupObjectBeginIndices.Length];
            var list = lists[g] ??= new (int Key, int At)[count];
            for (int i = 0; i < count; i++)
            {
                int o = data.DrawOrderGroupObjectIndices[begin + i], key = 0;
                if (data.DrawOrderGroupObjectTypes[begin + i] == 0) key = computedThisCall[o] ? frames[o].DrawOrder : 0;
                else if (TryAxes(data.PartKeyformBindingBandIndices[o], paramValues) is >= 0 and var axes) key = (int)(BlendDrawOrderNested(axes, data.PartKeyformBeginIndices[o], data.PartKeyformDrawOrders) + 0.001f);
                list[i] = (Math.Clamp(key, data.DrawOrderGroupMinDrawOrders[g], data.DrawOrderGroupMaxDrawOrders[g]), begin + i);
            }
            Array.Sort(list);
            foreach (var (_, at) in list)
                if (data.DrawOrderGroupObjectTypes[at] == 0) frames[data.DrawOrderGroupObjectIndices[at]].RenderOrder = rank++;
                else Group(data.DrawOrderGroupObjectGroupIndices[at]);
        }
        Group(0);
    }

    private void ApplyComposed(int deformer, float x, float y, out float ox, out float oy)
    {
        if (data.DeformerTypes[deformer] == 0)
        {
            int si = data.DeformerSpecificIndices[deformer];
            WarpTarget(x, y, compWarpGrids[deformer]!, data.WarpRows[si], data.WarpCols[si], out ox, out oy,
                si < data.WarpQuadTransforms.Length && data.WarpQuadTransforms[si]);
        }
        else
        {
            ox = compRotM00[deformer] * x + compRotM01[deformer] * y + compRotOriginWorldX[deformer];
            oy = compRotM10[deformer] * x + compRotM11[deformer] * y + compRotOriginWorldY[deformer];
        }
    }

    private float ProbeParentAngle(int parent, float originLocalX, float originLocalY, float originWorldX, float originWorldY)
    {
        float step = data.DeformerTypes[parent] == 1 ? -10f : -0.1f;
        float scale = 1f;
        for (int iter = 0; iter < 10; iter++)
        {
            float off = step * scale;
            ApplyComposed(parent, originLocalX, originLocalY + off, out float fx, out float fy);
            float dx = fx - originWorldX, dy = fy - originWorldY;
            if (dx != 0f || dy != 0f)
                return WrapDegrees(MathF.Atan2(dy, dx) - MathF.Atan2(off, 0f));
            ApplyComposed(parent, originLocalX, originLocalY - off, out float bx, out float by);
            dx = bx - originWorldX; dy = by - originWorldY;
            if (dx != 0f || dy != 0f)
                return WrapDegrees(MathF.Atan2(-dy, -dx) - MathF.Atan2(off, 0f));
            scale *= 0.1f;
        }
        return 0f;
    }

    private static float WrapDegrees(float radians)
    {
        float deg = radians * (180f / MathF.PI);
        while (deg < -180f) deg += 360f;
        while (deg > 180f) deg -= 360f;
        return deg;
    }

    /// <summary>
    /// Warp deformer transform in normalized local space. Inside the
    /// unit square: triangle interpolation over the grid. Outside:
    /// virtual-cell extrapolation near the grid, corner-affine plane
    /// far away (outside [-2,3) in either axis).
    /// </summary>
    public static void WarpTarget(float x, float y, float[] grid, int rows, int cols, out float ox, out float oy, bool quad = false)
    {
        if (x >= 0f && x < 1f && y >= 0f && y < 1f)
        {
            float u = x * cols, v = y * rows;
            int i = (int)u, j = (int)v;
            float s = u - i, t = v - j;
            if (i >= cols) { i = cols - 1; s = 1f; }
            if (j >= rows) { j = rows - 1; t = 1f; }
            int stride = cols + 1;
            int p00 = (j * stride + i) * 2;
            int p10 = p00 + 2;
            int p01 = p00 + stride * 2;
            int p11 = p01 + 2;
            if (quad)
            {
                float a = (1f - s) * (1f - t), b = s * (1f - t), c = (1f - s) * t, d = s * t;
                ox = grid[p00] * a + grid[p10] * b + grid[p01] * c + grid[p11] * d;
                oy = grid[p00 + 1] * a + grid[p10 + 1] * b + grid[p01 + 1] * c + grid[p11 + 1] * d;
            }
            else if (s + t <= 1f)
            {
                float w0 = 1f - s - t;
                ox = grid[p00] * w0 + grid[p10] * s + grid[p01] * t;
                oy = grid[p00 + 1] * w0 + grid[p10 + 1] * s + grid[p01 + 1] * t;
            }
            else
            {
                float w11 = s + t - 1f, w01 = 1f - s, w10 = 1f - t;
                ox = grid[p11] * w11 + grid[p01] * w01 + grid[p10] * w10;
                oy = grid[p11 + 1] * w11 + grid[p01 + 1] * w01 + grid[p10 + 1] * w10;
            }
            return;
        }

        int st = cols + 1;
        int c00i = 0, c10i = cols * 2, c01i = rows * st * 2, c11i = c01i + cols * 2;
        float c00x = grid[c00i], c00y = grid[c00i + 1];
        float c10x = grid[c10i], c10y = grid[c10i + 1];
        float c01x = grid[c01i], c01y = grid[c01i + 1];
        float c11x = grid[c11i], c11y = grid[c11i + 1];
        float d11x = c11x - c00x, d11y = c11y - c00y;
        float d1001x = c10x - c01x, d1001y = c10y - c01y;
        float dpduX = (d11x - d1001x) * 0.5f, dpduY = (d11y - d1001y) * 0.5f;
        float dpdvX = (d1001x + d11x) * 0.5f, dpdvY = (d1001y + d11y) * 0.5f;
        float centerX = (c00x + c10x + c01x + c11x) * 0.25f - d11x * 0.5f;
        float centerY = (c00y + c10y + c01y + c11y) * 0.25f - d11y * 0.5f;

        if (x < -2f || x >= 3f || y < -2f || y >= 3f)
        {
            ox = centerX + dpdvX * x + dpduX * y;
            oy = centerY + dpdvY * x + dpduY * y;
            return;
        }

        float gu = x * cols, gv = y * rows;
        float fu, fv;
        float p00x, p00y, p10x, p10y, p01x, p01y, p11x, p11y;

        void GridPt(int idx, out float px, out float py) { px = grid[idx * 2]; py = grid[idx * 2 + 1]; }

        if (x <= 0f)
        {
            if (y <= 0f)
            {
                fu = (x + 2f) * 0.5f; fv = (y + 2f) * 0.5f;
                p00x = centerX - dpduX * 2f - dpdvX * 2f; p00y = centerY - dpduY * 2f - dpdvY * 2f;
                p10x = centerX - dpduX * 2f; p10y = centerY - dpduY * 2f;
                p01x = centerX - dpdvX * 2f; p01y = centerY - dpdvY * 2f;
                GridPt(0, out p11x, out p11y);
            }
            else if (y < 1f)
            {
                int cv = ClampCell((int)gv, rows);
                float vc = cv / (float)rows, vn = (cv + 1) / (float)rows;
                fu = (x + 2f) * 0.5f; fv = gv - cv;
                p00x = centerX - dpdvX * 2f + dpduX * vc; p00y = centerY - dpdvY * 2f + dpduY * vc;
                GridPt(cv * st, out p10x, out p10y);
                p01x = centerX - dpdvX * 2f + dpduX * vn; p01y = centerY - dpdvY * 2f + dpduY * vn;
                GridPt((cv + 1) * st, out p11x, out p11y);
            }
            else
            {
                fu = (x + 2f) * 0.5f; fv = (y - 1f) * 0.5f;
                p00x = centerX - dpdvX * 2f + dpduX; p00y = centerY - dpdvY * 2f + dpduY;
                GridPt(rows * st, out p10x, out p10y);
                p01x = centerX - dpdvX * 2f + dpduX * 3f; p01y = centerY - dpdvY * 2f + dpduY * 3f;
                p11x = centerX + dpduX * 3f; p11y = centerY + dpduY * 3f;
            }
        }
        else if (x < 1f)
        {
            int cu = ClampCell((int)gu, cols);
            float uc = cu / (float)cols, un = (cu + 1) / (float)cols;
            if (y <= 0f)
            {
                fu = gu - cu; fv = (y + 2f) * 0.5f;
                p00x = centerX - dpduX * 2f + dpdvX * uc; p00y = centerY - dpduY * 2f + dpdvY * uc;
                p10x = centerX - dpduX * 2f + dpdvX * un; p10y = centerY - dpduY * 2f + dpdvY * un;
                GridPt(cu, out p01x, out p01y);
                GridPt(cu + 1, out p11x, out p11y);
            }
            else
            {
                fu = gu - cu; fv = (y - 1f) * 0.5f;
                GridPt(rows * st + cu, out p00x, out p00y);
                GridPt(rows * st + cu + 1, out p10x, out p10y);
                p01x = centerX + dpdvX * uc + dpduX * 3f; p01y = centerY + dpdvY * uc + dpduY * 3f;
                p11x = centerX + dpdvX * un + dpduX * 3f; p11y = centerY + dpdvY * un + dpduY * 3f;
            }
        }
        else if (y <= 0f)
        {
            fu = (x - 1f) * 0.5f; fv = (y + 2f) * 0.5f;
            p00x = centerX - dpduX * 2f + dpdvX; p00y = centerY - dpduY * 2f + dpdvY;
            p10x = centerX - dpduX * 2f + dpdvX * 3f; p10y = centerY - dpduY * 2f + dpdvY * 3f;
            GridPt(cols, out p01x, out p01y);
            p11x = centerX + dpdvX * 3f; p11y = centerY + dpdvY * 3f;
        }
        else if (y < 1f)
        {
            int cv = ClampCell((int)gv, rows);
            float vc = cv / (float)rows, vn = (cv + 1) / (float)rows;
            fu = (x - 1f) * 0.5f; fv = gv - cv;
            GridPt(cols + cv * st, out p00x, out p00y);
            p10x = centerX + dpdvX * 3f + dpduX * vc; p10y = centerY + dpdvY * 3f + dpduY * vc;
            GridPt(cols + (cv + 1) * st, out p01x, out p01y);
            p11x = centerX + dpdvX * 3f + dpduX * vn; p11y = centerY + dpdvY * 3f + dpduY * vn;
        }
        else
        {
            fu = (x - 1f) * 0.5f; fv = (y - 1f) * 0.5f;
            GridPt(rows * st + cols, out p00x, out p00y);
            p10x = centerX + dpdvX * 3f + dpduX; p10y = centerY + dpdvY * 3f + dpduY;
            p01x = centerX + dpduX * 3f + dpdvX; p01y = centerY + dpduY * 3f + dpdvY;
            p11x = centerX + dpdvX * 3f + dpduX * 3f; p11y = centerY + dpdvY * 3f + dpduY * 3f;
        }

        if (fu + fv <= 1f)
        {
            float wa = 1f - fu - fv;
            ox = p00x * wa + p10x * fu + p01x * fv;
            oy = p00y * wa + p10y * fu + p01y * fv;
        }
        else
        {
            float wa = 1f - fv, wb = fu + fv - 1f, wc = 1f - fu;
            ox = p10x * wa + p11x * wb + p01x * wc;
            oy = p10y * wa + p11y * wb + p01y * wc;
        }
    }

    private static int ClampCell(int cell, int count) => cell == count ? cell - 1 : cell;
}
