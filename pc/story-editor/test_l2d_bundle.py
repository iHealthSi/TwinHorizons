"""Tests of l2d_bundle.py that need no game data:  python -I -m unittest tools/story-editor/test_l2d_bundle.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import l2d_bundle as lb  # noqa: E402


class Unscramble(unittest.TestCase):
    def test_swaps_the_documented_bytes(self):
        n = 4082 + 8154 * 3 + 4072 + 5
        data = bytes(i % 251 for i in range(n))
        out = lb.unscramble_moc(data)
        a = bytearray(data)
        for k in range(4):
            p = 4082 + 8154 * k
            if p + 4072 < n:
                a[p], a[p + 4072] = data[p + 4072], data[p]
        self.assertEqual(out, bytes(a))
        self.assertNotEqual(out, data)

    def test_is_its_own_inverse(self):
        data = bytes((i * 7) % 256 for i in range(40000))
        self.assertEqual(lb.unscramble_moc(lb.unscramble_moc(data)), data)

    def test_leaves_a_short_file_alone(self):
        data = bytes(range(200))
        self.assertEqual(lb.unscramble_moc(data), data)


class Idle(unittest.TestCase):
    ACTION = "id\taction\tdressId\tactivate\t[26,55]\n1\tloop_day\t\t\tseq_a,x,x\n"
    SEQ = "key\tn\tc1\tc2\ntype\ttype\ttype\ttype\nseq_a_normal\t0\tstand,500;wave,500\twave\n"
    MOT = "GirlId\tSuitId\tName\tMotion\n1\t\tstand\tMgirl01_stand\n1\t[2]\twave\tMgirl01_wave\n"

    def tables(self):
        return {"action": self.ACTION, "sequence": self.SEQ, "motions": self.MOT}

    def test_steps_come_from_the_tables(self):
        # seq_a is the first cell of the band; its steps are the cells of the sequence row
        st = lb.idle_steps(1, 2, {"Mgirl01_stand", "Mgirl01_wave"}, self.tables())
        self.assertEqual(st, [[{"clip": "Mgirl01_stand", "weight": 500.0}, {"clip": "Mgirl01_wave", "weight": 500.0}],
                              [{"clip": "Mgirl01_wave", "weight": 1.0}]])

    def test_a_clip_the_suit_row_lacks_is_dropped(self):
        st = lb.idle_steps(1, 3, {"Mgirl01_stand", "Mgirl01_wave"}, self.tables())
        self.assertEqual(st, [[{"clip": "Mgirl01_stand", "weight": 500.0}]])

    def test_without_tables_the_stand_clip(self):
        self.assertEqual(lb.idle_steps(1, 2, {"Mgirl01_b", "Mgirl01_stand"}, None), [[{"clip": "Mgirl01_stand", "weight": 1.0}]])
        self.assertEqual(lb.idle_steps(1, 2, {"Mgirl01_b"}, None), [])


if __name__ == "__main__":
    unittest.main()
