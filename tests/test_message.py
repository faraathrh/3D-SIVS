"""Automated checks for the secret-message feature.   Run:  python -m unittest tests.test_message -v"""
import hashlib
import os
import tempfile
import unittest

from core import stego_codec
from core.evaluation import compare_messages, similarity_report
from core.mesh_loader import compute_diff, load_obj_mesh
from embedding.embed import EmbeddingModule
from extraction.extract import ExtractionModule
from tests.synthetic import make_sphere_obj
from verification.verify import VerificationModule


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class MessageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.src = os.path.join(cls.tmp.name, "model.obj")
        make_sphere_obj(cls.src, rings=40, segments=60)       # 2,460 vertices

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def embed(self, message, key="k1", name="stego.obj", signature=False):
        out = os.path.join(self.tmp.name, name)
        e = EmbeddingModule()
        for step in (lambda: e.load_obj(self.src),
                     *([lambda: e.generate_signature("sig-key"), e.embed_signature] if signature else []),
                     lambda: e.embed_message(message, key), lambda: e.save_embedded(out)):
            ok, msg = step()
            self.assertTrue(ok, msg)
        return out, e

    def extract(self, path, key="k1"):
        x = ExtractionModule()
        self.assertTrue(x.load_obj(path)[0])
        ok, _ = x.extract_message(key)
        return ok, x.message_result

    def test_round_trip_various_messages(self):
        for m in ["Hi", "Meet me at noon", "Code: 4821-XZ, ok! (2026)", "Café ☕ 日本", "A" * 500]:
            out, _ = self.embed(m)
            ok, r = self.extract(out)
            self.assertTrue(ok and r.message == m, m)
            self.assertEqual(compare_messages(m, r.message).accuracy_pct, 100.0)

    def test_original_file_is_never_modified(self):
        before = sha(self.src)
        self.embed("secret")
        self.assertEqual(before, sha(self.src))

    def test_cannot_overwrite_original(self):
        e = EmbeddingModule()
        e.load_obj(self.src)
        e.embed_message("x", "k")
        ok, msg = e.save_embedded(self.src)
        self.assertFalse(ok)
        self.assertIn("overwrite", msg)

    def test_wrong_key_finds_nothing(self):
        out, _ = self.embed("secret")
        ok, r = self.extract(out, key="wrong")
        self.assertFalse(ok)
        self.assertEqual(r.status, "no_message")

    def test_clean_model_has_no_message(self):
        ok, r = self.extract(self.src)
        self.assertFalse(ok)
        self.assertEqual(r.status, "no_message")

    def test_capacity_limit(self):
        e = EmbeddingModule()
        e.load_obj(self.src)
        cap = e.message_capacity()
        self.assertEqual(cap, stego_codec.capacity_bytes(2460))
        self.assertTrue(e.embed_message("A" * cap, "k")[0])          # exactly at the limit
        ok, msg = e.embed_message("A" * (cap + 1), "k")              # one byte over
        self.assertFalse(ok)
        self.assertIn("too long", msg)

    def test_invalid_input_rejected(self):
        e = EmbeddingModule()
        e.load_obj(self.src)
        self.assertFalse(e.embed_message("", "k")[0])
        self.assertFalse(e.embed_message("hi", "")[0])

    def test_imperceptible(self):
        out, _ = self.embed("hello world")
        base, stego = load_obj_mesh(self.src), load_obj_mesh(out)
        rep = similarity_report(base, compute_diff(base, stego))
        self.assertTrue(rep.imperceptible, rep)
        self.assertFalse(rep.topology_changed)

    def test_signature_and_message_coexist(self):
        out, e = self.embed("both", signature=True)
        ok, r = self.extract(out)
        self.assertTrue(ok and r.message == "both")
        x = ExtractionModule()
        x.load_obj(out)
        x.extract_signature()
        v = VerificationModule()
        v.set_extracted_signature(x.extracted_signature)
        self.assertTrue(v.verify(x.geometry, "sig-key")[0])

    def test_re_embedding_leaves_no_stale_bits(self):
        out = os.path.join(self.tmp.name, "twice.obj")
        e = EmbeddingModule()
        e.load_obj(self.src)
        e.embed_message("first message", "k")
        e.embed_message("second", "k")
        e.save_embedded(out)
        ok, r = self.extract(out, "k")
        self.assertEqual(r.message, "second")

    def test_damage_is_detected(self):
        out, _ = self.embed("secret message")
        with open(out, newline="") as fh:
            lines = fh.readlines()
        ex = ExtractionModule()
        ex.load_obj(out)
        idx = 512 + stego_codec.positions("k1", ex.vertices.size - 512, 120)[100]   # a payload coordinate
        v, c = divmod(int(idx), 3)
        ln = [i for i, l in enumerate(lines) if l.startswith("v ")][v]
        p = lines[ln].split()
        p[1 + c] = f"{float(p[1 + c]) + 0.000001:.6f}"                             # flip one bit
        lines[ln] = " ".join(p) + "\r\n"
        bad = os.path.join(self.tmp.name, "damaged.obj")
        with open(bad, "w", newline="") as fh:
            fh.writelines(lines)
        ok, r = self.extract(bad)
        self.assertFalse(ok)
        self.assertEqual(r.status, "crc_failed")


if __name__ == "__main__":
    unittest.main()
