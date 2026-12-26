"""The catalog's tables come from the player's game folder (data/ and extra/pc/cards.json).

    TH_GAME=<game folder> python -m unittest test_game_data.py

The tests on real data are skipped without TH_GAME; the card table tests use a small made-up cards.json.
"""
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import catalog  # noqa: E402
import game_data  # noqa: E402

DATA = os.path.join(os.environ["TH_GAME"], "data") if os.environ.get("TH_GAME") else ""
HAS_DATA = bool(DATA) and os.path.isfile(os.path.join(DATA, "setting.u")) and os.path.isfile(os.path.join(DATA, "lang.u"))


class Swap(unittest.TestCase):
    def test_bundle_encrypt_is_its_own_inverse(self):
        data = bytes(range(256)) * 64
        self.assertEqual(game_data.swap(game_data.swap(data)), data)
        self.assertNotEqual(game_data.swap(data), data)


@unittest.skipUnless(HAS_DATA, "TH_GAME (game folder with data/setting.u and data/lang.u) not set")
class FromDataFolder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.notes = []
        cls.out = game_data.materialize(DATA, os.path.join(cls.tmp.name, "tables"), log=cls.notes.append)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_text_tables_and_lang(self):
        for rel in game_data.TEXT_TABLES:
            p = os.path.join(self.out, *rel.split("/"))
            self.assertTrue(os.path.isfile(p), rel)
        with open(os.path.join(self.out, "lang.json"), encoding="utf-8") as f:
            lang = json.load(f)
        self.assertGreater(len(lang), 10000)
        self.assertTrue(lang.get("_GirlInfo.4.GirlName"))
        rows = catalog.read_table(catalog.find_ci(self.out, "live2d/action.txt"), must="action")
        self.assertGreater(len(rows), 100)

    def test_without_cards_no_card_table_and_a_note(self):
        self.assertFalse(os.path.exists(os.path.join(self.out, "item", "charactercard.txt")))
        self.assertTrue(any("cards.json" in n for n in self.notes), self.notes)
        nm = catalog.names(self.out)
        self.assertTrue(nm.get("girl04", {}).get("name"))                 # girl names still come from lang.u

    def test_second_run_skips_the_work(self):
        stamp = os.path.join(self.out, "stamp.json")
        before = os.path.getmtime(stamp)
        time.sleep(0.05)
        game_data.materialize(DATA, self.out)
        self.assertEqual(os.path.getmtime(stamp), before)

    def test_torn_clothes_rows(self):
        """The five dress-up skins with the home screen's brush (girl/spinesuit.txt's PoYiId rows)."""
        py = catalog.po_yi(self.out)
        for key in ("girl06/l2d7001", "girl12/l2d7002", "girl07/2da7001", "girl10/2da7001", "girl16/2da7001"):
            self.assertIn(key, py)
        info = py["girl06/l2d7001"]
        self.assertEqual(info["replace"], "texture_01.png")
        self.assertEqual(info["time"], 5.0)          # the cell is empty: the default
        self.assertEqual(info["animation"], "Lgirl06_dapo")
        self.assertEqual(py["girl10/2da7001"]["replace"], "girl10_2da7001_1.png")


class CardsFile(unittest.TestCase):
    """The card table comes from cards.json, a JSON list of rows."""

    ROWS = [{"Genre": 1, "Detail": 2, "ModelId": "girl02/l2d02", "DescriptionIndex": 7, "ClothName": "Test Suit"},
            {"Genre": 1, "Detail": 3, "ModelId": "girl02/l2d03", "DescriptionIndex": 8, "ClothName": "Other Suit"}]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cards = os.path.join(self.tmp.name, "cards.json")
        with open(self.cards, "w", encoding="utf-8") as f:
            json.dump(self.ROWS, f)

    def test_card_rows_reads_the_list(self):
        self.assertEqual(game_data.card_rows(self.cards), self.ROWS)

    def test_a_file_that_is_not_a_list_is_refused(self):
        with open(self.cards, "w", encoding="utf-8") as f:
            json.dump({"rows": []}, f)
        with self.assertRaises(ValueError):
            game_data.card_rows(self.cards)

    def test_write_rows_makes_a_table_the_catalog_reads(self):
        table = os.path.join(self.tmp.name, "charactercard.txt")
        game_data.write_rows(table, game_data.card_rows(self.cards))
        rows = catalog.read_table(table, must="ModelId")
        self.assertEqual([r["ClothName"] for r in rows], ["Test Suit", "Other Suit"])
        self.assertEqual(rows[0]["ModelId"], "girl02/l2d02")

    def test_materialize_without_setting_makes_no_card_table_and_says_so(self):
        data = os.path.join(self.tmp.name, "data")
        os.makedirs(data)
        notes = []
        out = game_data.materialize(data, os.path.join(self.tmp.name, "tables"), self.cards, log=notes.append)
        self.assertTrue(any("setting.u" in n for n in notes), notes)
        self.assertTrue(os.path.isfile(os.path.join(out, "stamp.json")))

    def test_a_changed_cards_file_is_read_again(self):
        data = os.path.join(self.tmp.name, "data")
        os.makedirs(data)
        out = os.path.join(self.tmp.name, "tables")
        game_data.materialize(data, out)
        stamp = os.path.join(out, "stamp.json")
        with open(stamp, encoding="utf-8") as f:
            before = f.read()
        game_data.materialize(data, out, self.cards)
        with open(stamp, encoding="utf-8") as f:
            self.assertNotEqual(f.read(), before)


class OutfitName(unittest.TestCase):
    def test_the_girl_is_left_off(self):
        self.assertEqual(catalog.outfit_name("Casual - Cornelia", "Cornelia"), "Casual")
        self.assertEqual(catalog.outfit_name("Moon-viewing·Cornelia", "Cornelia"), "Moon-viewing")
        self.assertEqual(catalog.outfit_name("Fairytale - Shi Wuxia", "Shi Wuxia"), "Fairytale")

    def test_the_short_name_of_a_full_name(self):
        self.assertEqual(catalog.outfit_name("Casual - Juno", "Juno Emmons"), "Casual")
        self.assertEqual(catalog.outfit_name("Otherland Travelogue·Yuki", "Kikuri Yuki"), "Otherland Travelogue")
        self.assertEqual(catalog.outfit_name("Casual - Gigi", "Giselle Marsh", "Gigi"), "Casual")     # the nick name

    def test_another_girl_or_none_keeps_the_title(self):
        self.assertEqual(catalog.outfit_name("Official Dress - Rococo", "Cornelia"), "Official Dress - Rococo")
        self.assertEqual(catalog.outfit_name("Casual - Cornelia", ""), "Casual - Cornelia")
        self.assertEqual(catalog.outfit_name("Cornelia", "Cornelia"), "Cornelia")      # no outfit part left


CARDS = os.path.join(os.environ["TH_GAME"], "extra", "pc", "cards.json") if os.environ.get("TH_GAME") else ""


@unittest.skipUnless(HAS_DATA and CARDS and os.path.isfile(CARDS), "TH_GAME with extra/pc/cards.json missing")
class CardTable(unittest.TestCase):
    def test_card_names_with_the_cards_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = game_data.materialize(DATA, os.path.join(tmp, "tables"), CARDS)
            rows = catalog.read_table(os.path.join(out, "item", "charactercard.txt"), must="ModelId")
            self.assertGreater(len(rows), 200)
            self.assertTrue({"Genre", "Detail", "ModelId", "DescriptionIndex", "ClothName"} <= set(rows[0]))
            nm = catalog.names(out)
            cards = [v for v in nm.values() if v.get("kind") == "Card"]
            self.assertGreater(len(cards), 150)
            # the in-game Fashion tab of Cornelia (girl 2): Training Suit = l2d02, Maid = l2d04 (textures checked)
            self.assertEqual(nm["girl02/l2d02"]["outfit"], "Training Suit")
            self.assertEqual(nm["girl02/l2d04"]["outfit"], "Maid")
            listed = {m["key"]: m["name"] for m in catalog.build(DATA, os.path.join(tmp, "cache"), out)["models"]}
            self.assertEqual([listed["girl02/l2d%02d" % i] for i in (1, 2, 3, 4)],
                             ["Casual", "Training Suit", "Cheerleader", "Maid"])


if __name__ == "__main__":
    unittest.main()
