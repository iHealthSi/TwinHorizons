"""Minimal moc3 v3.0 reader: the art meshes (drawables) with id, blend flags, texture index, UVs and triangles.

The file has a 64-byte header, then a table of 160 little-endian section offsets, then at byte 1984 the count table
(23 int32). Section k of the body sits at offset table entry k + 2; its element count is one of the counts. Only
the sections this module needs are read. Layout source: the moc3 section order of py-moc3 (moc3_core.py,
SECTION_LAYOUT), with the art-mesh vertex/index count slots in their true order, measured against Cubism Core
(csmGetDrawableVertexCounts / IndexCounts): the slot after drawable_flags holds vertex counts, the slot after
position_index_begin_indices holds index counts.

UVs are as stored in the file: v counts from the top row of the texture (pixel row = v * height). Cubism Core
reports 1 - v. Checked 2026-12-12 on girl16 l2d00: blend flags of D_PSD_634/635 = 6 (multiply + double-sided) and
the UV box of D_PSD_634 (u 0.2643-0.3174, v 0.0183-0.0601) equal what Cubism Core reports in the viewer page
(u 0.2643-0.3174, v 0.9399-0.9817).
"""
import struct

HEADER = 64
OFFSETS = 160
BODY = 1984

# (entry index in the section table, count slot) of the sections read here
ART_IDS = (31, 4)
ART_TEXTURE = (39, 4)
ART_FLAGS = (40, 4)
ART_VERTEX_COUNTS = (41, 4)
ART_UV_BEGIN = (42, 4)
ART_INDEX_BEGIN = (43, 4)
ART_INDEX_COUNTS = (44, 4)
UV_XYS = (76, 15)
POSITION_INDEX = (77, 16)

# version byte 1 = moc3 3.0, 2 = 3.3. A 3.3 file appends sections after the 3.0 ones; the sections read here keep
# their table entries (checked 2026-12-12: girl16 l2d01, version 2, gives the same D_PSD_634 flags and UV box as
# Cubism Core). Later versions are refused.
VERSIONS = (1, 2)

BLEND_ADDITIVE = 1
BLEND_MULTIPLY = 2


class Moc3Error(ValueError):
    pass


def read(data):
    """[{id, flags, texture, uvs: [(u, v)], triangles: [(a, b, c)]}] per art mesh, in file order."""
    if data[:4] != b"MOC3":
        raise Moc3Error("not a moc3 file")
    if data[4] not in VERSIONS:
        raise Moc3Error("moc3 version byte %d; only 3.0 (1) and 3.3 (2) are read" % data[4])
    if len(data) < BODY + 128:
        raise Moc3Error("moc3 file too short")
    offsets = struct.unpack_from("<%dI" % OFFSETS, data, HEADER)
    counts = struct.unpack_from("<23i", data, BODY)

    def section(entry, fmt, size):
        k, c = entry
        n = counts[c]
        pos = offsets[k + 2]
        if pos + n * size > len(data):
            raise Moc3Error("section %d runs past the end of the file" % k)
        if fmt == "s64":
            return [data[pos + 64 * i:pos + 64 * (i + 1)].split(b"\0", 1)[0].decode("utf-8") for i in range(n)]
        return list(struct.unpack_from("<%d%s" % (n, fmt), data, pos))

    ids = section(ART_IDS, "s64", 64)
    tex = section(ART_TEXTURE, "i", 4)
    flags = section(ART_FLAGS, "B", 1)
    vcount = section(ART_VERTEX_COUNTS, "i", 4)
    uvb = section(ART_UV_BEGIN, "i", 4)
    ib = section(ART_INDEX_BEGIN, "i", 4)
    ic = section(ART_INDEX_COUNTS, "i", 4)
    uv = section(UV_XYS, "f", 4)
    pi = section(POSITION_INDEX, "h", 2)
    out = []
    for i, name in enumerate(ids):
        u0 = uvb[i]          # an index into the float array (u, v pairs), not a vertex index
        uvs = [(uv[u0 + 2 * j], uv[u0 + 2 * j + 1]) for j in range(vcount[i])]
        idx = pi[ib[i]:ib[i] + ic[i]]
        tris = [tuple(idx[k:k + 3]) for k in range(0, len(idx) - 2, 3)]
        out.append({"id": name, "flags": flags[i], "texture": tex[i], "uvs": uvs, "triangles": tris})
    return out


def is_multiply(mesh):
    return bool(mesh["flags"] & BLEND_MULTIPLY)


def uv_box(mesh):
    us = [u for u, _ in mesh["uvs"]]
    vs = [v for _, v in mesh["uvs"]]
    return (min(us), min(vs), max(us), max(vs))
