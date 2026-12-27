"""Checks for the scaling attack and for message encryption.   Run:  python -m unittest tests.test_attack -v"""
import os
import tempfile
import unittest

import numpy as np

from core import attack, crypto, stego_codec
from embedding.embed import EmbeddingModule
from extraction.extract import ExtractionModule
from tests.synthetic import make_sphere_obj

MSG = "Meet me at the gate at noon"
KEY = "k-attack"


class AttackAndCryptoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.src = os.path.join(cls.tmp.name, "m.obj")
        make_sphere_obj(cls.src, rings=60, segments=80)           # 4,880 vertices

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def stego(self, encrypt, name):
        out = os.path.join(self.tmp.name, name)
        e = EmbeddingModule()
        for step in (lambda: e.load_obj(self.src), lambda: e.embed_message(MSG, KEY, encrypt),
                     lambda: e.save_embedded(out)):
            ok, msg = step()
            self.assertTrue(ok, msg)
        x = ExtractionModule()
        x.load_obj(out)
        return out, x

    # ---------------------------------------------------------------- encryption
    @unittest.skipUnless(crypto.AVAILABLE, "cryptography package not installed")
    def test_encrypted_round_trip_and_marker(self):
        out, x = self.stego(True, "enc.obj")
        ok, text = x.extract_message(KEY)
        self.assertTrue(ok and text == MSG)
        self.assertTrue(x.message_result.encrypted)

    @unittest.skipUnless(crypto.AVAILABLE, "cryptography package not installed")
    def test_plain_text_is_not_visible_in_an_encrypted_payload(self):
        e = EmbeddingModule()
        e.load_obj(self.src)
        e.embed_message(MSG, KEY, True)
        self.assertNotIn(MSG.encode(), e._payload)               # scrambled bytes
        e.embed_message(MSG, KEY, False)
        self.assertIn(MSG.encode(), e._payload)                  # plain mode really is plain

    @unittest.skipUnless(crypto.AVAILABLE, "cryptography package not installed")
    def test_encrypted_capacity_is_44_bytes_lower(self):
        n = 4880
        self.assertEqual(stego_codec.capacity_bytes(n) - stego_codec.capacity_bytes(n, True), crypto.OVERHEAD)
        e = EmbeddingModule()
        e.load_obj(self.src)
        cap = e.message_capacity(True)
        self.assertTrue(e.embed_message("A" * cap, KEY, True)[0])
        self.assertFalse(e.embed_message("A" * (cap + 1), KEY, True)[0])

    @unittest.skipUnless(crypto.AVAILABLE, "cryptography package not installed")
    def test_wrong_key_finds_nothing_when_encrypted(self):
        out, x = self.stego(True, "enc2.obj")
        self.assertFalse(x.extract_message("wrong")[0])
        self.assertEqual(x.message_result.status, "no_message")

    # ------------------------------------------------------------ scaling attack
    def test_no_scaling_gives_a_full_recovery(self):
        out, x = self.stego(False, "plain.obj")
        r = attack.evaluate_scaling(x.vertices, KEY, MSG, [1.0])[0]
        self.assertTrue(r.extractable and r.exact_match)
        self.assertEqual((r.bits_intact_pct, r.chars_correct_pct), (100.0, 100.0))

    def test_scaling_damages_the_message(self):
        out, x = self.stego(False, "plain2.obj")
        for r in attack.evaluate_scaling(x.vertices, KEY, MSG, [1.01, 1.1, 0.9, 2.0]):
            self.assertFalse(r.extractable, r.factor)
            self.assertLess(r.bits_intact_pct, 80.0)             # about chance level (50 %)

    @unittest.skipUnless(crypto.AVAILABLE, "cryptography package not installed")
    def test_encrypted_message_is_all_or_nothing_after_scaling(self):
        out, x = self.stego(True, "enc3.obj")
        base, hit = attack.evaluate_scaling(x.vertices, KEY, MSG, [1.0, 1.05])
        self.assertEqual(base.chars_correct_pct, 100.0)
        self.assertEqual((hit.chars_correct_pct, hit.received), (0.0, ""))

    def test_in_memory_scaling_matches_saving_and_reopening_a_file(self):
        out, x = self.stego(False, "plain3.obj")
        for factor in (1.0003, 0.97, 1.5):
            dst = os.path.join(self.tmp.name, f"scaled_{factor}.obj")
            attack.write_scaled_obj(out, dst, factor)
            y = ExtractionModule()
            y.load_obj(dst)
            mem = attack.scale_flat(x.vertices.reshape(-1), factor)
            self.assertTrue(np.array_equal(np.rint(y.vertices.reshape(-1) * 1e6), np.rint(mem * 1e6)), factor)

    def test_wrong_key_or_wrong_message_is_refused(self):
        out, x = self.stego(False, "plain4.obj")
        with self.assertRaises(ValueError):
            attack.evaluate_scaling(x.vertices, "wrong", MSG, [1.0])
        with self.assertRaises(ValueError):
            attack.evaluate_scaling(x.vertices, KEY, "another message", [1.0])

    # ------------------------------------------ any stego file, and saving the attacked model
    def test_a_stego_file_from_an_earlier_session_can_be_attacked_without_knowing_the_message(self):
        out, x = self.stego(False, "earlier_session.obj")
        rows = attack.evaluate_scaling(x.vertices, KEY)                      # no message passed in
        self.assertEqual(rows[0].received, MSG)                              # the reference came from the file itself
        self.assertTrue(rows[0].extractable)
        self.assertFalse(rows[5].extractable)

    def test_wrong_key_gives_a_plain_reason(self):
        out, x = self.stego(False, "wrongkey.obj")
        with self.assertRaises(ValueError) as cm:
            attack.read_reference(x.vertices, "not-the-key")
        self.assertIn("nothing to measure", str(cm.exception))

    def test_a_model_without_a_message_cannot_be_attacked(self):
        x = ExtractionModule()
        x.load_obj(self.src)
        with self.assertRaises(ValueError):
            attack.evaluate_scaling(x.vertices, KEY)

    def test_saved_attacked_model_is_a_new_file_with_its_colours(self):
        src = os.path.join(self.tmp.name, "coloured")
        os.makedirs(src)
        obj = os.path.join(src, "m.obj")
        make_sphere_obj(obj, rings=40, segments=60, colour="material")
        out = os.path.join(src, "stego.obj")
        e = EmbeddingModule()
        for step in (lambda: e.load_obj(obj), lambda: e.embed_message(MSG, KEY, False), lambda: e.save_embedded(out)):
            self.assertTrue(step()[0])
        dst_dir = os.path.join(self.tmp.name, "elsewhere")
        os.makedirs(dst_dir)
        dst = os.path.join(dst_dir, "attacked.obj")
        before = open(out, "rb").read()
        copied = attack.save_scaled_model(out, dst, 1.1)
        self.assertEqual(open(out, "rb").read(), before)                    # the original is untouched
        self.assertTrue(os.path.exists(dst))
        self.assertIn("m.mtl", copied)                                      # colours travel with it
        from core.mesh_loader import load_obj_mesh
        self.assertTrue(load_obj_mesh(dst).has_colour)
        y = ExtractionModule()                                              # and the attack really damaged the message
        y.load_obj(dst)
        self.assertFalse(y.extract_message(KEY)[0])

    def test_saving_never_overwrites_the_source_and_checks_the_factor(self):
        out, x = self.stego(False, "guard.obj")
        with self.assertRaises(ValueError):
            attack.save_scaled_model(out, out, 1.1)
        with self.assertRaises(ValueError):
            attack.save_scaled_model(out, os.path.join(self.tmp.name, "z.obj"), 0.0)
        with self.assertRaises(ValueError):
            attack.save_scaled_model(out, os.path.join(self.tmp.name, "z.obj"), 1000)

    def test_factor_one_saves_an_identical_model_that_still_carries_the_message(self):
        out, x = self.stego(False, "one.obj")
        dst = os.path.join(self.tmp.name, "one_copy.obj")
        attack.save_scaled_model(out, dst, 1.0)
        y = ExtractionModule()
        y.load_obj(dst)
        self.assertEqual(y.extract_message(KEY), (True, MSG))

    def test_csv_export(self):
        out, x = self.stego(False, "plain5.obj")
        rows = attack.evaluate_scaling(x.vertices, KEY, MSG, [1.0, 1.1])
        path = os.path.join(self.tmp.name, "r.csv")
        attack.export_csv(path, rows, "plain5.obj")
        text = open(path, encoding="utf-8-sig").read().splitlines()
        self.assertEqual(len(text), 3)
        self.assertIn("scale_factor", text[0])


if __name__ == "__main__":
    unittest.main()
