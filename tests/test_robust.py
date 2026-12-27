"""Robust message hiding (survives resize / rotate / move).   Run:  python -m unittest tests.test_robust -v"""
import os
import tempfile
import unittest

import numpy as np

from core import attack, crypto, robust_codec as R, stego_codec
from core.integrity import read_geometry
from core.mesh_loader import compute_diff, load_obj_mesh
from core.evaluation import similarity_report
from embedding.embed import EmbeddingModule
from extraction.extract import ExtractionModule
from tests.synthetic import make_sphere_obj
from verification.verify import VerificationModule

MSG = "Meet me at the gate at noon"
KEY = "k-robust"


def rd(a):
    return np.round(a, 6)                                  # what an .obj with 6 decimals holds


class RobustTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.src = os.path.join(cls.tmp.name, "m.obj")
        make_sphere_obj(cls.src, rings=60, segments=80)            # 4,880 vertices, radius 2.5

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def make(self, name, encrypt=False, robust=True, signature=False, message=MSG, src=None):
        out = os.path.join(self.tmp.name, name)
        e = EmbeddingModule()
        steps = [lambda: e.load_obj(src or self.src)]
        if signature:
            steps += [e.generate_signature, e.embed_signature]
        steps += [lambda: e.embed_message(message, KEY, encrypt, robust), lambda: e.save_embedded(out)]
        for step in steps:
            ok, msg = step()
            self.assertTrue(ok, msg)
        x = ExtractionModule()
        x.load_obj(out)
        return out, x, e

    def read(self, vertices, x, key=KEY):
        return R.extract(rd(vertices), np.unique(x.geometry.face_idx), key)

    # ------------------------------------------------------------------ round trip
    def test_round_trip_plain_and_encrypted_with_auto_detection(self):
        for enc in (False, True):
            if enc and not crypto.AVAILABLE:
                continue
            out, x, e = self.make(f"rt{enc}.obj", encrypt=enc)
            ok, text = x.extract_message(KEY)                      # the normal Extract: no mode chosen by the user
            self.assertEqual((ok, text), (True, MSG))
            self.assertEqual((x.message_result.mode, x.message_result.copies), ("robust", e.robust_copies))
            self.assertEqual(x.message_result.encrypted, enc)

    def test_a_fragile_file_is_still_read_as_fragile(self):
        out, x, _ = self.make("frag.obj", robust=False)
        self.assertEqual(x.extract_message(KEY), (True, MSG))
        self.assertEqual(x.message_result.mode, "fragile")

    # ------------------------------------------------- the point: similarity transforms
    def test_survives_resize_rotation_translation_and_all_together(self):
        out, x, _ = self.make("inv.obj")
        V = x.vertices
        cases = {
            "x2": V * 2, "x0.5": V * 0.5, "x1.01": V * 1.01, "x1.000001": V * 1.000001, "x3": V * 3,
            "rotate 37": V @ R.rotation([1, 2, 3], 37).T, "rotate 180": V @ R.rotation([0, 0, 1], 180).T,
            "move": V + np.array([10.0, -5.0, 3.0]), "move far": V + np.array([1000.0, 2000.0, -3000.0]),
            "all together": (V * 1.7) @ R.rotation([0, 1, 0], 123).T + np.array([-4.0, 8.0, 1.0]),
        }
        for name, W in cases.items():
            r = self.read(W, x)
            self.assertEqual((r.status, r.message), ("ok", MSG), name)

    def test_the_same_attacks_destroy_the_fragile_message(self):
        out, x, _ = self.make("frag2.obj", robust=False)
        self.assertFalse(stego_codec.extract_from(rd(x.vertices * 1.01).reshape(-1), KEY).status == "ok")

    def test_survives_real_file_round_trips_through_the_scaling_tool(self):
        out, x, _ = self.make("filescale.obj")
        for factor in (1.3, 0.6, 2.0):
            dst = os.path.join(self.tmp.name, f"scaled_{factor}.obj")
            attack.save_scaled_model(out, dst, factor)             # writes a real .obj with 6 decimals
            y = ExtractionModule()
            y.load_obj(dst)
            self.assertEqual(y.extract_message(KEY), (True, MSG), factor)

    def test_small_noise_is_tolerated_large_noise_is_not(self):
        out, x, _ = self.make("noise.obj")
        rng = np.random.default_rng(1)
        r = x.vertices.copy()
        self.assertEqual(self.read(r + rng.normal(0, 1e-5, r.shape), x).status, "ok")       # 0.01 mm
        self.assertNotEqual(self.read(r + rng.normal(0, 5e-3, r.shape), x).status, "ok")    # 5 mm

    def test_what_it_does_not_survive_is_reported_honestly(self):
        out, x, _ = self.make("nonuniform.obj")
        self.assertNotEqual(self.read(x.vertices * np.array([1.0, 1.05, 1.0]), x).status, "ok")   # stretch one axis
        shuffled = x.vertices[np.random.default_rng(2).permutation(len(x.vertices))]
        self.assertNotEqual(self.read(shuffled, x).status, "ok")                                  # vertex order changed

    # --------------------------------------------------------------------- keys, limits
    def test_wrong_key_finds_nothing(self):
        out, x, _ = self.make("key.obj")
        self.assertEqual(self.read(x.vertices, x, key="wrong").status, "no_message")
        self.assertFalse(x.extract_message("wrong")[0])

    def test_a_model_without_a_message_has_none(self):
        x = ExtractionModule()
        x.load_obj(self.src)
        self.assertFalse(x.extract_message(KEY)[0])

    def test_capacity_is_enforced_and_limits_differ_by_mode(self):
        e = EmbeddingModule()
        e.load_obj(self.src)
        cap = e.message_capacity(False, True)
        self.assertGreater(e.message_capacity(False, False), cap)             # robust holds less (many copies)
        self.assertTrue(e.embed_message("A" * cap, KEY, False, True)[0])
        ok, msg = e.embed_message("A" * (cap + 1), KEY, False, True)
        self.assertFalse(ok)
        self.assertIn("robust mode", msg)

    def test_tiny_and_low_vertex_models_are_refused_with_a_reason(self):
        tiny = os.path.join(self.tmp.name, "tiny.obj")
        make_sphere_obj(tiny, rings=60, segments=80, radius=0.01)             # 2 cm model: digits would be lost
        e = EmbeddingModule()
        e.load_obj(tiny)
        self.assertFalse(e.robust_assessment()["ok"])
        ok, msg = e.embed_message("hi", KEY, False, True)
        self.assertFalse(ok)
        self.assertIn("too small", msg)
        few = os.path.join(self.tmp.name, "few.obj")
        make_sphere_obj(few, rings=12, segments=24)
        e.load_obj(few)
        self.assertIn("too few", e.robust_assessment()["reason"])
        self.assertTrue(e.embed_message("hi", KEY, False, False)[0])           # fragile still works there

    # ---------------------------------------------------------------- invisibility
    def test_the_model_looks_the_same(self):
        out, x, _ = self.make("look.obj")
        a, b = load_obj_mesh(self.src), load_obj_mesh(out)
        rep = similarity_report(a, compute_diff(a, b))
        self.assertTrue(rep.imperceptible, rep)
        self.assertLess(rep.max_pct, 0.01)

    # ------------------------------------------------- duplicates and the signature
    def test_vertices_at_the_same_position_move_together(self):
        geo = read_geometry(open(self.src))
        n = len(geo.vertices)
        p = os.path.join(self.tmp.name, "dups.obj")
        with open(p, "w") as fh:
            for v in list(geo.vertices) * 2:
                fh.write("v %.7f %.7f %.7f\n" % tuple(v))
            f = geo.face_idx.reshape(-1, 3) if (geo.face_sizes == 3).all() else None
            for tri in f:
                fh.write("f %d %d %d\n" % tuple(tri + 1))
            for tri in f:
                fh.write("f %d %d %d\n" % tuple(tri + 1 + n))
        out, x, _ = self.make("dups_out.obj", src=p)
        self.assertEqual(np.abs(x.vertices[:n] - x.vertices[n:]).max(), 0.0)    # no cracks between the copies
        self.assertEqual(x.extract_message(KEY), (True, MSG))

    def test_integrity_signature_describes_the_final_geometry(self):
        out, x, _ = self.make("signed.obj", signature=True)
        x.extract_signature()
        v = VerificationModule()
        v.set_extracted_signature(x.extracted_signature)
        self.assertTrue(v.verify(x.geometry)[0])                               # AUTHENTIC straight after embedding
        self.assertEqual(x.extract_message(KEY), (True, MSG))
        dst = os.path.join(self.tmp.name, "signed_scaled.obj")
        attack.save_scaled_model(out, dst, 1.2)                                # now resize it
        y = ExtractionModule()
        y.load_obj(dst)
        y.extract_signature()
        v2 = VerificationModule()
        v2.set_extracted_signature(y.extracted_signature)
        self.assertFalse(v2.verify(y.geometry)[0])                             # the signature says: this was changed
        self.assertEqual(y.extract_message(KEY), (True, MSG))                  # and the message still survives

    def test_embedding_again_replaces_the_first_message(self):
        e = EmbeddingModule()
        e.load_obj(self.src)
        e.embed_message("first message", KEY, False, True)
        e.embed_message("second", KEY, False, True)
        out = os.path.join(self.tmp.name, "twice.obj")
        e.save_embedded(out)
        x = ExtractionModule()
        x.load_obj(out)
        self.assertEqual(x.extract_message(KEY), (True, "second"))

    # ---------------------------------------------------------- the attack tool
    def test_scaling_test_on_a_robust_file_survives_every_factor(self):
        out, x, _ = self.make("att.obj")
        used = np.unique(x.geometry.face_idx)
        rows = attack.evaluate_scaling(x.vertices, KEY, None, None, used)
        self.assertTrue(all(r.extractable for r in rows))
        self.assertTrue(all(r.bits_intact_pct == 100.0 for r in rows))
        with self.assertRaises(ValueError):                                    # robust mode needs the face data
            attack.read_reference(x.vertices, KEY)

    def test_self_test_helper(self):
        out, x, _ = self.make("selft.obj")
        used = np.unique(x.geometry.face_idx)
        self.assertTrue(R.self_test(x.vertices, used, KEY, MSG))
        self.assertFalse(R.self_test(x.vertices, used, "wrong-key", MSG))


if __name__ == "__main__":
    unittest.main()
