"""Tests of game_audio.py on hand-made Wwise data (no game files needed).

Run: python -I test_game_audio.py
"""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import game_audio as ga  # noqa: E402


def u32(v):
    return struct.pack("<I", v)


def chunk(tag, body):
    return tag + u32(len(body)) + body


def obj(typ, oid, body):
    return bytes([typ]) + u32(len(body) + 4) + u32(oid) + body


def hirc(*objects):
    return u32(len(objects)) + b"".join(objects)


def track_body(sources, tail=b""):
    recs = b"".join(u32(0x00040001) + bytes([2]) + u32(s) + u32(0) + bytes([0]) for s in sources)
    return bytes([0]) + u32(len(sources)) + recs + tail


def sound_body(src, tail=b""):
    return u32(0x00040001) + bytes([0]) + u32(src) + u32(0) + bytes([0]) + tail


def unity_string(s):
    b = s.encode("utf-8")
    pad = (-(4 + len(b))) % 4
    return struct.pack("<i", len(b)) + b + b"\0" * pad


class Fnv(unittest.TestCase):
    def test_known_event(self):
        self.assertEqual(ga.fnv1("Play_UI_Bgm_Main"), 1992107145)

    def test_lower_case(self):
        self.assertEqual(ga.fnv1("play_ui_bgm_main"), 1992107145)

    def test_empty(self):
        self.assertEqual(ga.fnv1(""), 2166136261)


class Sections(unittest.TestCase):
    def test_chunks(self):
        raw = chunk(b"BKHD", b"\x86\0\0\0") + chunk(b"DATA", b"abc") + chunk(b"HIRC", b"\0\0\0\0")
        self.assertEqual(ga.bank_sections(raw), {"BKHD": b"\x86\0\0\0", "DATA": b"abc", "HIRC": b"\0\0\0\0"})

    def test_later_tag_wins_and_tail_ignored(self):
        raw = chunk(b"DATA", b"old") + chunk(b"DATA", b"new") + b"12345"
        self.assertEqual(ga.bank_sections(raw), {"DATA": b"new"})

    def test_short_body_kept(self):
        raw = chunk(b"BKHD", b"ab") + b"DATA" + u32(10) + b"xyz"
        self.assertEqual(ga.bank_sections(raw), {"BKHD": b"ab", "DATA": b"xyz"})


class Hirc(unittest.TestCase):
    def test_objects(self):
        h = hirc(obj(4, 100, b"\x00"), obj(3, 200, b"\x03\x04" + u32(300)))
        self.assertEqual(ga.hirc_objects(h), {100: (4, b"\x00"), 200: (3, b"\x03\x04" + u32(300))})

    def test_truncated_object_dropped(self):
        h = u32(2) + obj(2, 7, b"abcd") + bytes([2]) + u32(50) + u32(8) + b"short"
        self.assertEqual(ga.hirc_objects(h), {7: (2, b"abcd")})

    def test_size_below_four_stops(self):
        """A size under 4 would give a negative body length and move pos back into the header."""
        for size in (0, 3):
            h = u32(3) + obj(2, 7, b"abcd") + bytes([2]) + u32(size) + u32(8) + obj(2, 9, b"zzzz")
            self.assertEqual(ga.hirc_objects(h), {7: (2, b"abcd")})


class Media(unittest.TestCase):
    def test_didx_data(self):
        data = b"AAAABBBBBB"
        didx = u32(11) + u32(0) + u32(4) + u32(22) + u32(4) + u32(6)
        self.assertEqual(ga.bank_media({"DIDX": didx, "DATA": data}), {11: b"AAAA", 22: b"BBBBBB"})

    def test_none(self):
        self.assertEqual(ga.bank_media({"HIRC": b""}), {})

    def test_record_past_data_skipped(self):
        data = b"AAAABBBBBB"
        didx = u32(11) + u32(0) + u32(4) + u32(22) + u32(8) + u32(6) + u32(33) + u32(20) + u32(1) \
            + u32(44) + u32(4) + u32(6)
        self.assertEqual(ga.bank_media({"DIDX": didx, "DATA": data}), {11: b"AAAA", 44: b"BBBBBB"})


def music_bank():
    """Event 100: play 300 (music playlist), stop 400. Playlist 300 -> segments 310, 311 -> tracks 320, 321."""
    return ga.hirc_objects(hirc(
        obj(4, 100, bytes([2]) + u32(200) + u32(201)),
        obj(3, 200, struct.pack("<H", 0x0403) + u32(300) + b"\0\0"),
        obj(3, 201, struct.pack("<H", 0x0102) + u32(400) + b"\0\0"),
        obj(7, 999, b"\0" * 8),
        # parent 999 (actor-mixer: not followed), own id, then children at odd offsets
        obj(13, 300, b"\x00\x01" + u32(999) + u32(300) + b"\x07" + u32(310) + b"\x01" + u32(311) + b"\0\0"),
        obj(10, 310, b"\x00" + u32(300) + u32(320) + b"\0"),
        obj(10, 311, b"\x00" + u32(321)),
        obj(11, 320, track_body([5001, 5002], tail=u32(330))),
        obj(11, 321, track_body([5001])),
        obj(2, 330, sound_body(6000)),
        obj(2, 400, sound_body(7000)),
    ))


class EventSources(unittest.TestCase):
    def test_music_walk(self):
        got = ga.event_sources(music_bank(), 100)
        self.assertEqual(got, [{"id": 5001, "type": 11, "obj": 320, "embedded": False},
                               {"id": 5002, "type": 11, "obj": 320, "embedded": False}])

    def test_sounds_and_embedded(self):
        objs = ga.hirc_objects(hirc(
            obj(4, 101, bytes([1]) + u32(202)),
            obj(3, 202, struct.pack("<H", 0x0403) + u32(500)),
            obj(5, 500, b"\x00\x00\x00" + u32(0) + u32(0) + u32(510) + u32(511) + b"\x00"),   # no FX, bus 0, parent 0, children
            obj(2, 510, sound_body(8001)),
            obj(2, 511, sound_body(8002, tail=u32(500))),
        ))
        self.assertEqual(ga.event_sources(objs, 101, media_ids={8001}),
                         [{"id": 8001, "type": 2, "obj": 510, "embedded": True},
                          {"id": 8002, "type": 2, "obj": 511, "embedded": False}])

    def test_depth_first(self):
        objs = ga.hirc_objects(hirc(
            obj(4, 1, bytes([1]) + u32(2)),
            obj(3, 2, struct.pack("<H", 0x0403) + u32(10)),
            obj(12, 10, u32(11) + u32(12)),
            obj(13, 11, u32(13)),
            obj(10, 12, u32(15)),
            obj(10, 13, u32(14)),
            obj(11, 14, track_body([1111])),
            obj(11, 15, track_body([2222])),
        ))
        self.assertEqual([s["id"] for s in ga.event_sources(objs, 1)], [1111, 2222])

    def test_parent_not_followed(self):
        """Two fight events play two playlists of one music switch; each playlist names the switch as its parent
        (offset 8). Each event must play only its own track, not its siblings' (bank data of General_Fight.bnk)."""
        head = lambda parent: b"\x00\x00\x00\x00" + u32(0) + u32(parent) + b"\x00"
        objs = ga.hirc_objects(hirc(
            obj(4, 1, bytes([1]) + u32(2)),
            obj(3, 2, struct.pack("<H", 0x0403) + u32(20)),
            obj(4, 3, bytes([1]) + u32(4)),
            obj(3, 4, struct.pack("<H", 0x0403) + u32(21)),
            obj(12, 10, head(0) + u32(20) + u32(21)),
            obj(13, 20, head(10) + u32(30)),
            obj(13, 21, head(10) + u32(31)),
            obj(10, 30, head(20) + u32(40)),
            obj(10, 31, head(21) + u32(41)),
            obj(11, 40, track_body([4000])),
            obj(11, 41, track_body([4100])),
        ))
        self.assertEqual([s["id"] for s in ga.event_sources(objs, 1)], [4000])
        self.assertEqual([s["id"] for s in ga.event_sources(objs, 3)], [4100])

    def test_parent_offset(self):
        self.assertEqual(ga.parent_id(13, b"\x00\x00\x00\x00" + u32(0) + u32(77) + b"\x00"), 77)
        self.assertEqual(ga.parent_id(5, b"\x00\x00\x00" + u32(0) + u32(66)), 66)
        fx = b"\x00\x01\x02\x00" + b"F" * 14 + b"\x00" + u32(0) + u32(55)  # two FX
        self.assertEqual(ga.parent_id(10, fx), 55)
        self.assertIsNone(ga.parent_id(10, b"\x00"))

    def test_short_bodies(self):
        self.assertEqual(ga.hirc_objects(b""), {})
        objs = ga.hirc_objects(hirc(
            obj(4, 1, bytes([1]) + u32(2)),
            obj(3, 2, struct.pack("<H", 0x0403) + u32(10)),
            obj(13, 10, u32(0) * 3 + u32(11) + u32(12) + u32(13)),
            obj(2, 11, b"\x01\x02"),
            obj(11, 12, b"\x00"),
            obj(11, 13, track_body([7001])[:5 + 14] + b"\x00" * 3),   # count 1, one whole record: kept
        ))
        objs[13] = (11, b"\x00" + u32(3) + track_body([7002])[5:])       # count 3, one record there
        self.assertEqual([s["id"] for s in ga.event_sources(objs, 1)], [7002])

    def test_unknown_or_not_event(self):
        objs = music_bank()
        self.assertEqual(ga.event_sources(objs, 12345), [])
        self.assertEqual(ga.event_sources(objs, 300), [])


class AudioTable(unittest.TestCase):
    def test_read_string(self):
        self.assertEqual(ga.read_string(unity_string("audio"), 0), ("audio", 12))
        self.assertEqual(ga.read_string(unity_string(""), 0), ("", 4))
        self.assertEqual(ga.read_string(b"xxxx" + unity_string("abcd"), 4), ("abcd", 12))

    def test_read_string_bad_length(self):
        for raw, p in ((struct.pack("<i", -1) + b"abcd", 0), (struct.pack("<i", 5) + b"abcd", 0),
                       (struct.pack("<i", 0x7fffffff), 0), (b"abc", 0), (b"abcd", 8), (b"abcd", -4)):
            with self.assertRaises(ValueError):
                ga.read_string(raw, p)

    def test_table_bad_counts(self):
        head = b"\0" * 28 + unity_string("audio")
        for tail in (struct.pack("<i", -1), struct.pack("<i", 0x7fffffff), b"", b"\1\0",
                     struct.pack("<i", 1) + unity_string("1") + struct.pack("<i", 1000) + unity_string("A"),
                     struct.pack("<i", 1) + struct.pack("<i", 50) + b"ab"):
            with self.assertRaises(ValueError):
                ga.audio_table(head + tail)
        with self.assertRaises(ValueError):
            ga.audio_table(b"\0" * 20)

    def test_table(self):
        raw = b"\0" * 28 + unity_string("audio") + struct.pack("<i", 2) + unity_string("1") + unity_string("1063") \
            + struct.pack("<i", 2) + unity_string("Play_Login_Voice") + unity_string("Play_Bgm_Fight_010")
        self.assertEqual(ga.audio_table(raw), {"1": "Play_Login_Voice", "1063": "Play_Bgm_Fight_010"})

    def test_extra_keys_ignored(self):
        raw = b"\0" * 28 + unity_string("audio") + struct.pack("<i", 3) + unity_string("1") + unity_string("2") \
            + unity_string("3") + struct.pack("<i", 2) + unity_string("A") + unity_string("B")
        self.assertEqual(ga.audio_table(raw), {"1": "A", "2": "B"})


if __name__ == "__main__":
    unittest.main()
