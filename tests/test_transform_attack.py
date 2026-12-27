"""Rotation and translation attack.   Run:  python -m unittest tests.test_transform_attack -v"""
import os
import tempfile
import unittest

import numpy as np

from core import attack
from embedding.embed import EmbeddingModule
from extraction.extract import ExtractionModule
from tests.synthetic import make_sphere_obj

MSG = "Meet me at the gate at noon"
KEY = "k-transform"


class TransformAttackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.src = os.path.join(cls.tmp.name, "m.obj")
        make_sphere_obj(cls.src, rings=60, segments=80)
        cls.robust = cls.stego("robust.obj", True)
        cls.fragile = cls.stego("fragile.obj", False)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def stego(cls, name, robust):
        out = os.path.join(cls.tmp.name, name)
        e = EmbeddingModule()
        for step in (lambda: e.load_obj(cls.src), lambda: e.embed_message(MSG, KEY, False, robust),
                     lambda: e.save_embedded(out)):
            ok, msg = step()
            assert ok, msg
        return out

    @staticmethod
    def load(path):
        x = ExtractionModule()
        x.load_obj(path)
        return x, np.unique(x.geometry.face_idx)

    def test_standard_set_sizes(self):
        self.assertEqual(len(attack.standard_transforms("rotation")), 15)
        self.assertEqual(len(attack.standard_transforms("translation")), 9)

    def test_robust_survives_every_standard_rotation_and_translation(self):
        x, used = self.load(self.robust)
        tests = attack.standard_transforms("rotation") + attack.standard_transforms("translation")
        res = attack.evaluate_transforms(x.vertices, KEY, tests, used)
        self.assertEqual(len(res), len(tests) + 1)                       # baseline first
        self.assertEqual(res[0].kind, "none")
        for r in res:
            self.assertTrue(r.extractable, r.label)
            self.assertEqual(r.chars_correct_pct, 100.0, r.label)

    def test_fragile_is_lost_by_a_rotation_and_a_shift(self):
        x, used = self.load(self.fragile)
        res = attack.evaluate_transforms(x.vertices, KEY, [("rotation", "X", 45.0), ("translation", "Y", 10.0)], used)
        self.assertTrue(res[0].extractable)                              # untouched model still reads
        self.assertFalse(res[1].extractable)
        self.assertFalse(res[2].extractable)

    def test_saved_file_matches_the_in_memory_attack_exactly(self):
        x, used = self.load(self.robust)
        for kind, axis, value in (("rotation", "Z", 90.0), ("translation", "X", 100.0)):
            out = os.path.join(self.tmp.name, f"{kind}.obj")
            attack.save_transformed_model(self.robust, out, kind, axis, value)
            y, used2 = self.load(out)
            expected = attack.apply_transform(x.vertices, kind, axis, value)
            self.assertTrue(np.array_equal(np.asarray(y.vertices).reshape(-1, 3), expected))
            ok, text = y.extract_message(KEY)                            # a real receiver reads the saved file
            self.assertEqual((ok, text), (True, MSG))

    def test_source_is_never_overwritten_and_non_vertex_lines_are_kept(self):
        with self.assertRaises(ValueError):
            attack.save_transformed_model(self.robust, self.robust, "rotation", "X", 10.0)
        out = os.path.join(self.tmp.name, "keep.obj")
        attack.save_transformed_model(self.robust, out, "translation", "Z", 10.0)
        with open(self.robust) as fa, open(out) as fb:
            a = [ln for ln in fa if not ln.startswith("v ")]
            b = [ln for ln in fb if not ln.startswith("v ")]
        self.assertEqual(a, b)

    def test_translation_is_a_share_of_the_model_diagonal(self):
        V = np.array([[0.0, 0.0, 0.0], [3.0, 4.0, 0.0]])                 # diagonal 5
        moved = attack.apply_transform(V, "translation", "X", 10.0)
        self.assertTrue(np.allclose(moved[:, 0], V[:, 0] + 0.5))
        self.assertTrue(np.array_equal(moved[:, 1:], V[:, 1:]))

    def test_rotation_keeps_distances_and_bad_input_is_refused(self):
        V = np.random.default_rng(1).normal(size=(50, 3))
        R = attack.apply_transform(V, "rotation", "Y", 37.0)
        self.assertTrue(np.allclose(np.linalg.norm(R, axis=1), np.linalg.norm(V, axis=1), atol=2e-6))
        with self.assertRaises(ValueError):
            attack.apply_transform(V, "rotation", "W", 10.0)
        with self.assertRaises(ValueError):
            attack.save_transformed_model(self.robust, os.path.join(self.tmp.name, "x.obj"), "rotation", "X", 999.0)


if __name__ == "__main__":
    unittest.main()
