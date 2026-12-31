// Moc3Reader: read-only parser for Live2D moc3 v3.0 files.
//
// Ported from py-moc3 (moc3_core.py, MIT, Copyright (c) 2026 Ludentes -
// see the licence text in the header of that file; the section layout
// below follows its SECTION_LAYOUT table, which matches the moc3 file
// order). Only the read path is ported; the runtime needs no writer.
//
// One correction to py-moc3, proven against Cubism Core (csmGetDrawable-
// VertexCounts / csmGetDrawableIndexCounts): in the art-mesh section
// group, the array py-moc3 names "position_index_counts" (file order,
// right after drawable_flags) actually holds the per-drawable VERTEX
// counts, and the array it names "vertex_counts" (after the position
// index begin indices) actually holds the per-drawable INDEX counts.
// The slots are read in file order under their true names below.
//
// moc3 versions 3.0 (header version byte 1) and 3.3 (byte 2) are
// supported; 45 of the game's 340 models are 3.3. 3.3 adds one section
// after all others: a "quad transform" flag for each warp deformer.
// Unsupported versions produce a clear error.
using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using System.IO;
using System.Text;

namespace TwinHorizons.Live2D;

/// <summary>Parsed moc3 v3.0 data (typed struct-of-arrays sections).</summary>
public sealed class Moc3Data
{
    public int Version;
    public int[] Counts = Array.Empty<int>();
    public float CanvasPixelsPerUnit;
    public float CanvasOriginX;
    public float CanvasOriginY;
    public float CanvasWidth;
    public float CanvasHeight;
    public int CanvasFlag;

    // Parts
    public string[] PartIds = Array.Empty<string>();
    public int[] PartKeyformBindingBandIndices = Array.Empty<int>();
    public int[] PartKeyformBeginIndices = Array.Empty<int>();
    public int[] PartKeyformCounts = Array.Empty<int>();
    public bool[] PartVisibles = Array.Empty<bool>();
    public bool[] PartEnables = Array.Empty<bool>();
    public int[] PartParentPartIndices = Array.Empty<int>();

    // Deformers (generic list; types 0 = warp, 1 = rotation)
    public string[] DeformerIds = Array.Empty<string>();
    public int[] DeformerKeyformBindingBandIndices = Array.Empty<int>();
    public bool[] DeformerVisibles = Array.Empty<bool>();
    public bool[] DeformerEnables = Array.Empty<bool>();
    public int[] DeformerParentPartIndices = Array.Empty<int>();
    public int[] DeformerParentDeformerIndices = Array.Empty<int>();
    public int[] DeformerTypes = Array.Empty<int>();
    public int[] DeformerSpecificIndices = Array.Empty<int>();

    // Warp deformers (specific)
    public int[] WarpKeyformBindingBandIndices = Array.Empty<int>();
    public int[] WarpKeyformBeginIndices = Array.Empty<int>();
    public int[] WarpKeyformCounts = Array.Empty<int>();
    public int[] WarpVertexCounts = Array.Empty<int>();
    public int[] WarpRows = Array.Empty<int>();
    public int[] WarpCols = Array.Empty<int>();
    /// <summary>moc3 3.3: the warp interpolates a cell as a quad, not as two triangles. Empty in 3.0.</summary>
    public bool[] WarpQuadTransforms = Array.Empty<bool>();

    // Rotation deformers (specific)
    public int[] RotationKeyformBindingBandIndices = Array.Empty<int>();
    public int[] RotationKeyformBeginIndices = Array.Empty<int>();
    public int[] RotationKeyformCounts = Array.Empty<int>();
    public float[] RotationBaseAngles = Array.Empty<float>();

    // Art meshes (drawables). VertexCounts/IndexCounts: see header note.
    public string[] ArtMeshIds = Array.Empty<string>();
    public int[] ArtMeshKeyformBindingBandIndices = Array.Empty<int>();
    public int[] ArtMeshKeyformBeginIndices = Array.Empty<int>();
    public int[] ArtMeshKeyformCounts = Array.Empty<int>();
    public bool[] ArtMeshVisibles = Array.Empty<bool>();
    public bool[] ArtMeshEnables = Array.Empty<bool>();
    public int[] ArtMeshParentPartIndices = Array.Empty<int>();
    public int[] ArtMeshParentDeformerIndices = Array.Empty<int>();
    public int[] ArtMeshTextureIndices = Array.Empty<int>();
    public byte[] ArtMeshDrawableFlags = Array.Empty<byte>();
    public int[] ArtMeshVertexCounts = Array.Empty<int>();
    public int[] ArtMeshUvBeginIndices = Array.Empty<int>();
    public int[] ArtMeshPositionIndexBeginIndices = Array.Empty<int>();
    public int[] ArtMeshIndexCounts = Array.Empty<int>();
    public int[] ArtMeshMaskBeginIndices = Array.Empty<int>();
    public int[] ArtMeshMaskCounts = Array.Empty<int>();

    // Parameters
    public string[] ParameterIds = Array.Empty<string>();
    public float[] ParameterMaxValues = Array.Empty<float>();
    public float[] ParameterMinValues = Array.Empty<float>();
    public float[] ParameterDefaultValues = Array.Empty<float>();
    public bool[] ParameterRepeats = Array.Empty<bool>();
    public int[] ParameterDecimalPlaces = Array.Empty<int>();
    public int[] ParameterKeyformBindingBeginIndices = Array.Empty<int>();
    public int[] ParameterKeyformBindingCounts = Array.Empty<int>();

    // Keyform property arrays
    public float[] PartKeyformDrawOrders = Array.Empty<float>();
    public float[] WarpKeyformOpacities = Array.Empty<float>();
    public int[] WarpKeyformPositionBeginIndices = Array.Empty<int>();
    public float[] RotationKeyformOpacities = Array.Empty<float>();
    public float[] RotationKeyformAngles = Array.Empty<float>();
    public float[] RotationKeyformOriginXs = Array.Empty<float>();
    public float[] RotationKeyformOriginYs = Array.Empty<float>();
    public float[] RotationKeyformScales = Array.Empty<float>();
    public bool[] RotationKeyformReflectXs = Array.Empty<bool>();
    public bool[] RotationKeyformReflectYs = Array.Empty<bool>();
    public float[] ArtMeshKeyformOpacities = Array.Empty<float>();
    public float[] ArtMeshKeyformDrawOrders = Array.Empty<float>();
    public int[] ArtMeshKeyformPositionBeginIndices = Array.Empty<int>();

    // Shared pools
    public float[] KeyformPositionXys = Array.Empty<float>();
    public int[] KeyformBindingIndexIndices = Array.Empty<int>();
    public int[] KeyformBindingBandBeginIndices = Array.Empty<int>();
    public int[] KeyformBindingBandCounts = Array.Empty<int>();
    public int[] KeyformBindingKeysBeginIndices = Array.Empty<int>();
    public int[] KeyformBindingKeysCounts = Array.Empty<int>();
    public float[] KeysValues = Array.Empty<float>();
    public float[] UvXys = Array.Empty<float>();
    public short[] PositionIndexIndices = Array.Empty<short>();
    public int[] DrawableMaskArtMeshIndices = Array.Empty<int>();

    // Draw order groups (present in the file; the evaluator recomputes
    // render order from draw orders, see Moc3Model)
    public int[] DrawOrderGroupObjectBeginIndices = Array.Empty<int>();
    public int[] DrawOrderGroupObjectCounts = Array.Empty<int>();
    public int[] DrawOrderGroupObjectTotalCounts = Array.Empty<int>();
    public int[] DrawOrderGroupMinDrawOrders = Array.Empty<int>();
    public int[] DrawOrderGroupMaxDrawOrders = Array.Empty<int>();
    public int[] DrawOrderGroupObjectTypes = Array.Empty<int>();
    public int[] DrawOrderGroupObjectIndices = Array.Empty<int>();
    public int[] DrawOrderGroupObjectGroupIndices = Array.Empty<int>();

    // Glues: seams between two meshes.
    public string[] GlueIds = Array.Empty<string>();
    public int[] GlueKeyformBindingBandIndices = Array.Empty<int>();
    public int[] GlueKeyformBeginIndices = Array.Empty<int>();
    public int[] GlueKeyformCounts = Array.Empty<int>();
    public int[] GlueArtMeshIndexAs = Array.Empty<int>();
    public int[] GlueArtMeshIndexBs = Array.Empty<int>();
    public int[] GlueInfoBeginIndices = Array.Empty<int>();
    public int[] GlueInfoCounts = Array.Empty<int>();
    public float[] GlueInfoWeights = Array.Empty<float>();
    public short[] GlueInfoPositionIndices = Array.Empty<short>();
    public float[] GlueKeyformIntensities = Array.Empty<float>();
}

public static class Moc3Reader
{
    private const int HeaderSize = 64;
    private const int SotCount = 160;
    private const int CountInfoSize = 128;
    private const int CountInfoMax = 23;
    private const int BodyOffset = 1984;
    private const int RuntimeUnitSize = 8;

    private enum ElemType { I32, F32, I16, U8, Bool, Str64, Runtime }

    // (name, elem type, count index) in file order. Count indices are the
    // Count Info table slots (see py-moc3 CountIdx).
    private static readonly (string Name, ElemType Type, int CountIdx)[] Layout =
    {
        ("part.runtime", ElemType.Runtime, 0),
        ("part.ids", ElemType.Str64, 0),
        ("part.keyform_binding_band_indices", ElemType.I32, 0),
        ("part.keyform_begin_indices", ElemType.I32, 0),
        ("part.keyform_counts", ElemType.I32, 0),
        ("part.visibles", ElemType.Bool, 0),
        ("part.enables", ElemType.Bool, 0),
        ("part.parent_part_indices", ElemType.I32, 0),

        ("deformer.runtime", ElemType.Runtime, 1),
        ("deformer.ids", ElemType.Str64, 1),
        ("deformer.keyform_binding_band_indices", ElemType.I32, 1),
        ("deformer.visibles", ElemType.Bool, 1),
        ("deformer.enables", ElemType.Bool, 1),
        ("deformer.parent_part_indices", ElemType.I32, 1),
        ("deformer.parent_deformer_indices", ElemType.I32, 1),
        ("deformer.types", ElemType.I32, 1),
        ("deformer.specific_indices", ElemType.I32, 1),

        ("warp.keyform_binding_band_indices", ElemType.I32, 2),
        ("warp.keyform_begin_indices", ElemType.I32, 2),
        ("warp.keyform_counts", ElemType.I32, 2),
        ("warp.vertex_counts", ElemType.I32, 2),
        ("warp.rows", ElemType.I32, 2),
        ("warp.cols", ElemType.I32, 2),

        ("rotation.keyform_binding_band_indices", ElemType.I32, 3),
        ("rotation.keyform_begin_indices", ElemType.I32, 3),
        ("rotation.keyform_counts", ElemType.I32, 3),
        ("rotation.base_angles", ElemType.F32, 3),

        ("art.runtime0", ElemType.Runtime, 4),
        ("art.runtime1", ElemType.Runtime, 4),
        ("art.runtime2", ElemType.Runtime, 4),
        ("art.runtime3", ElemType.Runtime, 4),
        ("art.ids", ElemType.Str64, 4),
        ("art.keyform_binding_band_indices", ElemType.I32, 4),
        ("art.keyform_begin_indices", ElemType.I32, 4),
        ("art.keyform_counts", ElemType.I32, 4),
        ("art.visibles", ElemType.Bool, 4),
        ("art.enables", ElemType.Bool, 4),
        ("art.parent_part_indices", ElemType.I32, 4),
        ("art.parent_deformer_indices", ElemType.I32, 4),
        ("art.texture_indices", ElemType.I32, 4),
        ("art.drawable_flags", ElemType.U8, 4),
        // True vertex counts (py-moc3 calls this slot position_index_counts).
        ("art.vertex_counts", ElemType.I32, 4),
        ("art.uv_begin_indices", ElemType.I32, 4),
        ("art.position_index_begin_indices", ElemType.I32, 4),
        // True index counts (py-moc3 calls this slot vertex_counts).
        ("art.index_counts", ElemType.I32, 4),
        ("art.mask_begin_indices", ElemType.I32, 4),
        ("art.mask_counts", ElemType.I32, 4),

        ("param.runtime", ElemType.Runtime, 5),
        ("param.ids", ElemType.Str64, 5),
        ("param.max_values", ElemType.F32, 5),
        ("param.min_values", ElemType.F32, 5),
        ("param.default_values", ElemType.F32, 5),
        ("param.repeats", ElemType.Bool, 5),
        ("param.decimal_places", ElemType.I32, 5),
        ("param.keyform_binding_begin_indices", ElemType.I32, 5),
        ("param.keyform_binding_counts", ElemType.I32, 5),

        ("part_keyform.draw_orders", ElemType.F32, 6),

        ("warp_keyform.opacities", ElemType.F32, 7),
        ("warp_keyform.keyform_position_begin_indices", ElemType.I32, 7),

        ("rotation_keyform.opacities", ElemType.F32, 8),
        ("rotation_keyform.angles", ElemType.F32, 8),
        ("rotation_keyform.origin_xs", ElemType.F32, 8),
        ("rotation_keyform.origin_ys", ElemType.F32, 8),
        ("rotation_keyform.scales", ElemType.F32, 8),
        ("rotation_keyform.reflect_xs", ElemType.Bool, 8),
        ("rotation_keyform.reflect_ys", ElemType.Bool, 8),

        ("art_keyform.opacities", ElemType.F32, 9),
        ("art_keyform.draw_orders", ElemType.F32, 9),
        ("art_keyform.keyform_position_begin_indices", ElemType.I32, 9),

        ("keyform_position.xys", ElemType.F32, 10),
        ("keyform_binding_index.indices", ElemType.I32, 11),
        ("keyform_binding_band.begin_indices", ElemType.I32, 12),
        ("keyform_binding_band.counts", ElemType.I32, 12),
        ("keyform_binding.keys_begin_indices", ElemType.I32, 13),
        ("keyform_binding.keys_counts", ElemType.I32, 13),
        ("keys.values", ElemType.F32, 14),
        ("uv.xys", ElemType.F32, 15),
        ("position_index.indices", ElemType.I16, 16),
        ("drawable_mask.art_mesh_indices", ElemType.I32, 17),

        ("dog.object_begin_indices", ElemType.I32, 18),
        ("dog.object_counts", ElemType.I32, 18),
        ("dog.object_total_counts", ElemType.I32, 18),
        ("dog.max_draw_orders", ElemType.I32, 18),
        ("dog.min_draw_orders", ElemType.I32, 18),
        ("dog_object.types", ElemType.I32, 19),
        ("dog_object.indices", ElemType.I32, 19),
        ("dog_object.group_indices", ElemType.I32, 19),

        ("glue.runtime", ElemType.Runtime, 20),
        ("glue.ids", ElemType.Str64, 20),
        ("glue.keyform_binding_band_indices", ElemType.I32, 20),
        ("glue.keyform_begin_indices", ElemType.I32, 20),
        ("glue.keyform_counts", ElemType.I32, 20),
        ("glue.art_mesh_index_as", ElemType.I32, 20),
        ("glue.art_mesh_index_bs", ElemType.I32, 20),
        ("glue.info_begin_indices", ElemType.I32, 20),
        ("glue.info_counts", ElemType.I32, 20),
        ("glue_info.weights", ElemType.F32, 21),
        ("glue_info.position_indices", ElemType.I16, 21),
        ("glue_keyform.intensities", ElemType.F32, 22),
    };

    public static Moc3Data Read(byte[] bytes)
    {
        if (bytes.Length < BodyOffset)
            throw new InvalidDataException($"moc3 file too short ({bytes.Length} bytes)");
        if (bytes[0] != (byte)'M' || bytes[1] != (byte)'O' || bytes[2] != (byte)'C' || bytes[3] != (byte)'3')
            throw new InvalidDataException("Not a MOC3 file (bad magic)");
        int version = bytes[4];
        if (version is not (1 or 2 or 3))
            throw new NotSupportedException(
                $"Unsupported moc3 version byte {version}: only versions 3.0, 3.3 and 4.0 (bytes 1 to 3) are supported");
        if (bytes[5] != 0)
            throw new NotSupportedException("Big-endian moc3 is not supported");

        var sot = new uint[SotCount];
        for (int i = 0; i < SotCount; i++)
            sot[i] = BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(HeaderSize + i * 4, 4));

        var data = new Moc3Data { Version = version };
        var sections = new Dictionary<string, object>();
        int pos = BodyOffset;

        data.Counts = ReadI32(bytes, ref pos, CountInfoMax);
        pos = BodyOffset + CountInfoSize;

        data.CanvasPixelsPerUnit = ReadF32(bytes, ref pos);
        data.CanvasOriginX = ReadF32(bytes, ref pos);
        data.CanvasOriginY = ReadF32(bytes, ref pos);
        data.CanvasWidth = ReadF32(bytes, ref pos);
        data.CanvasHeight = ReadF32(bytes, ref pos);
        data.CanvasFlag = bytes[pos++];
        pos = BodyOffset + CountInfoSize + 64;

        for (int i = 0; i < Layout.Length; i++)
        {
            var (name, type, countIdx) = Layout[i];
            int sotIdx = i + 2;
            if (sotIdx < sot.Length && sot[sotIdx] > pos)
                pos = (int)sot[sotIdx];
            int count = countIdx >= 0 && countIdx < data.Counts.Length ? data.Counts[countIdx] : 0;
            object value = ReadSection(bytes, ref pos, name, type, count);
            sections[name] = value;
        }

        Assign(data, sections);
        if (version >= 2)
        {
            pos = (int)sot[Layout.Length + 2];
            data.WarpQuadTransforms = (bool[])ReadSection(bytes, ref pos, "warp.quad_transforms", ElemType.Bool, data.Counts[2]);
        }
        return data;
    }

    public static Moc3Data ReadFile(string path) => Read(File.ReadAllBytes(path));

    private static object ReadSection(byte[] bytes, ref int pos, string name, ElemType type, int count)
    {
        try
        {
            switch (type)
            {
                case ElemType.Runtime:
                    pos += count * RuntimeUnitSize;
                    return Array.Empty<byte>();
                case ElemType.I32:
                    return ReadI32(bytes, ref pos, count);
                case ElemType.F32:
                    return ReadF32Array(bytes, ref pos, count);
                case ElemType.I16:
                    return ReadI16(bytes, ref pos, count);
                case ElemType.U8:
                    var u8 = new byte[count];
                    Array.Copy(bytes, pos, u8, 0, count);
                    pos += count;
                    return u8;
                case ElemType.Bool:
                    var raw = ReadI32(bytes, ref pos, count);
                    var b = new bool[count];
                    for (int i = 0; i < count; i++) b[i] = raw[i] == 1;
                    return b;
                case ElemType.Str64:
                    var s = new string[count];
                    for (int i = 0; i < count; i++)
                    {
                        int len = 0;
                        while (len < 64 && bytes[pos + len] != 0) len++;
                        s[i] = Encoding.UTF8.GetString(bytes, pos, len);
                        pos += 64;
                    }
                    return s;
                default:
                    throw new InvalidDataException($"Unknown moc3 element type for {name}");
            }
        }
        catch (IndexOutOfRangeException)
        {
            throw new InvalidDataException($"moc3 section {name} runs past end of file");
        }
    }

    private static int ReadI32Single(byte[] bytes, int pos) =>
        BinaryPrimitives.ReadInt32LittleEndian(bytes.AsSpan(pos, 4));

    private static float ReadF32Single(byte[] bytes, int pos) =>
        BinaryPrimitives.ReadSingleLittleEndian(bytes.AsSpan(pos, 4));

    private static int[] ReadI32(byte[] bytes, ref int pos, int count)
    {
        var v = new int[count];
        for (int i = 0; i < count; i++)
        {
            v[i] = ReadI32Single(bytes, pos);
            pos += 4;
        }
        return v;
    }

    private static float[] ReadF32Array(byte[] bytes, ref int pos, int count)
    {
        var v = new float[count];
        for (int i = 0; i < count; i++)
        {
            v[i] = ReadF32Single(bytes, pos);
            pos += 4;
        }
        return v;
    }

    private static short[] ReadI16(byte[] bytes, ref int pos, int count)
    {
        var v = new short[count];
        for (int i = 0; i < count; i++)
        {
            v[i] = BinaryPrimitives.ReadInt16LittleEndian(bytes.AsSpan(pos, 2));
            pos += 2;
        }
        return v;
    }

    private static float ReadF32(byte[] bytes, ref int pos)
    {
        float v = ReadF32Single(bytes, pos);
        pos += 4;
        return v;
    }

    private static void Assign(Moc3Data d, Dictionary<string, object> s)
    {
        string[] Str(string n) => (string[])s[n];
        int[] I(string n) => (int[])s[n];
        float[] F(string n) => (float[])s[n];
        bool[] B(string n) => (bool[])s[n];
        short[] H(string n) => (short[])s[n];
        byte[] U(string n) => (byte[])s[n];

        d.PartIds = Str("part.ids");
        d.PartKeyformBindingBandIndices = I("part.keyform_binding_band_indices");
        d.PartKeyformBeginIndices = I("part.keyform_begin_indices");
        d.PartKeyformCounts = I("part.keyform_counts");
        d.PartVisibles = B("part.visibles");
        d.PartEnables = B("part.enables");
        d.PartParentPartIndices = I("part.parent_part_indices");

        d.DeformerIds = Str("deformer.ids");
        d.DeformerKeyformBindingBandIndices = I("deformer.keyform_binding_band_indices");
        d.DeformerVisibles = B("deformer.visibles");
        d.DeformerEnables = B("deformer.enables");
        d.DeformerParentPartIndices = I("deformer.parent_part_indices");
        d.DeformerParentDeformerIndices = I("deformer.parent_deformer_indices");
        d.DeformerTypes = I("deformer.types");
        d.DeformerSpecificIndices = I("deformer.specific_indices");

        d.WarpKeyformBindingBandIndices = I("warp.keyform_binding_band_indices");
        d.WarpKeyformBeginIndices = I("warp.keyform_begin_indices");
        d.WarpKeyformCounts = I("warp.keyform_counts");
        d.WarpVertexCounts = I("warp.vertex_counts");
        d.WarpRows = I("warp.rows");
        d.WarpCols = I("warp.cols");

        d.RotationKeyformBindingBandIndices = I("rotation.keyform_binding_band_indices");
        d.RotationKeyformBeginIndices = I("rotation.keyform_begin_indices");
        d.RotationKeyformCounts = I("rotation.keyform_counts");
        d.RotationBaseAngles = F("rotation.base_angles");

        d.ArtMeshIds = Str("art.ids");
        d.ArtMeshKeyformBindingBandIndices = I("art.keyform_binding_band_indices");
        d.ArtMeshKeyformBeginIndices = I("art.keyform_begin_indices");
        d.ArtMeshKeyformCounts = I("art.keyform_counts");
        d.ArtMeshVisibles = B("art.visibles");
        d.ArtMeshEnables = B("art.enables");
        d.ArtMeshParentPartIndices = I("art.parent_part_indices");
        d.ArtMeshParentDeformerIndices = I("art.parent_deformer_indices");
        d.ArtMeshTextureIndices = I("art.texture_indices");
        d.ArtMeshDrawableFlags = U("art.drawable_flags");
        d.ArtMeshVertexCounts = I("art.vertex_counts");
        d.ArtMeshUvBeginIndices = I("art.uv_begin_indices");
        d.ArtMeshPositionIndexBeginIndices = I("art.position_index_begin_indices");
        d.ArtMeshIndexCounts = I("art.index_counts");
        d.ArtMeshMaskBeginIndices = I("art.mask_begin_indices");
        d.ArtMeshMaskCounts = I("art.mask_counts");

        d.ParameterIds = Str("param.ids");
        d.ParameterMaxValues = F("param.max_values");
        d.ParameterMinValues = F("param.min_values");
        d.ParameterDefaultValues = F("param.default_values");
        d.ParameterRepeats = B("param.repeats");
        d.ParameterDecimalPlaces = I("param.decimal_places");
        d.ParameterKeyformBindingBeginIndices = I("param.keyform_binding_begin_indices");
        d.ParameterKeyformBindingCounts = I("param.keyform_binding_counts");

        d.PartKeyformDrawOrders = F("part_keyform.draw_orders");
        d.WarpKeyformOpacities = F("warp_keyform.opacities");
        d.WarpKeyformPositionBeginIndices = I("warp_keyform.keyform_position_begin_indices");
        d.RotationKeyformOpacities = F("rotation_keyform.opacities");
        d.RotationKeyformAngles = F("rotation_keyform.angles");
        d.RotationKeyformOriginXs = F("rotation_keyform.origin_xs");
        d.RotationKeyformOriginYs = F("rotation_keyform.origin_ys");
        d.RotationKeyformScales = F("rotation_keyform.scales");
        d.RotationKeyformReflectXs = B("rotation_keyform.reflect_xs");
        d.RotationKeyformReflectYs = B("rotation_keyform.reflect_ys");
        d.ArtMeshKeyformOpacities = F("art_keyform.opacities");
        d.ArtMeshKeyformDrawOrders = F("art_keyform.draw_orders");
        d.ArtMeshKeyformPositionBeginIndices = I("art_keyform.keyform_position_begin_indices");

        d.KeyformPositionXys = F("keyform_position.xys");
        d.KeyformBindingIndexIndices = I("keyform_binding_index.indices");
        d.KeyformBindingBandBeginIndices = I("keyform_binding_band.begin_indices");
        d.KeyformBindingBandCounts = I("keyform_binding_band.counts");
        d.KeyformBindingKeysBeginIndices = I("keyform_binding.keys_begin_indices");
        d.KeyformBindingKeysCounts = I("keyform_binding.keys_counts");
        d.KeysValues = F("keys.values");
        d.UvXys = F("uv.xys");
        d.PositionIndexIndices = H("position_index.indices");
        d.DrawableMaskArtMeshIndices = I("drawable_mask.art_mesh_indices");

        d.DrawOrderGroupObjectBeginIndices = I("dog.object_begin_indices");
        d.DrawOrderGroupObjectCounts = I("dog.object_counts");
        d.DrawOrderGroupObjectTotalCounts = I("dog.object_total_counts");
        d.DrawOrderGroupMinDrawOrders = I("dog.min_draw_orders");
        d.DrawOrderGroupMaxDrawOrders = I("dog.max_draw_orders");
        d.DrawOrderGroupObjectTypes = I("dog_object.types");
        d.DrawOrderGroupObjectIndices = I("dog_object.indices");
        d.DrawOrderGroupObjectGroupIndices = I("dog_object.group_indices");

        d.GlueIds = Str("glue.ids");
        d.GlueKeyformBindingBandIndices = I("glue.keyform_binding_band_indices");
        d.GlueKeyformBeginIndices = I("glue.keyform_begin_indices");
        d.GlueKeyformCounts = I("glue.keyform_counts");
        d.GlueArtMeshIndexAs = I("glue.art_mesh_index_as");
        d.GlueArtMeshIndexBs = I("glue.art_mesh_index_bs");
        d.GlueInfoBeginIndices = I("glue.info_begin_indices");
        d.GlueInfoCounts = I("glue.info_counts");
        d.GlueInfoWeights = F("glue_info.weights");
        d.GlueInfoPositionIndices = H("glue_info.position_indices");
        d.GlueKeyformIntensities = F("glue_keyform.intensities");
    }
}
