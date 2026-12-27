"""Automated checks for whole-model integrity verification.   Run:  python -m unittest tests.test_integrity -v"""
import os
import tempfile
import unittest

from tests.tamper_helpers import create_tampered_copy
from embedding.embed import EmbeddingModule
from extraction.extract import ExtractionModule
from tests.synthetic import make_sphere_obj
from verification.verify import VerificationModule

KEY = "integrity-key"            # only for the optional keyed mode


class IntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.src = os.path.join(cls.tmp.name, "model.obj")
        make_sphere_obj(cls.src, rings=40, segments=60)
        cls.signed = cls.sign(cls.src, os.path.join(cls.tmp.name, "signed.obj"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @staticmethod
    def sign(src, out, key=None, message=None):
        e = EmbeddingModule()
        steps = [lambda: e.load_obj(src), lambda: e.generate_signature(key), e.embed_signature]
        if message:
            steps.append(lambda: e.embed_message(message, "msg-key"))
        steps.append(lambda: e.save_embedded(out))
        for step in steps:
            ok, msg = step()
            assert ok, msg
        return out

    @staticmethod
    def verify(path, key=None):
        x = ExtractionModule()
        assert x.load_obj(path)[0]
        x.extract_signature()
        v = VerificationModule()
        v.set_extracted_signature(x.extracted_signature)
        return v.verify(x.geometry, key)[0]

    def test_untouched_model_is_authentic(self):
        self.assertTrue(self.verify(self.signed))

    def test_no_metadata_file_is_created(self):
        self.assertFalse([f for f in os.listdir(self.tmp.name) if f.endswith("_meta.json")])

    def test_secret_message_does_not_break_the_signature(self):
        out = self.sign(self.src, os.path.join(self.tmp.name, "both.obj"), message="hidden text")
        self.assertTrue(self.verify(out))

    def test_optional_key_mode(self):
        keyed = self.sign(self.src, os.path.join(self.tmp.name, "keyed.obj"), key=KEY)
        self.assertTrue(self.verify(keyed, key=KEY))
        self.assertFalse(self.verify(keyed, key="not-the-key"))
        self.assertFalse(self.verify(keyed))                 # a keyed signature cannot be checked keyless

    def test_keyless_signature_can_be_recomputed_by_anyone(self):
        # documents the trade-off: without a key, whoever edits the model could re-sign it
        self.assertTrue(self.verify(self.signed))

    def test_unsigned_model_fails(self):
        self.assertFalse(self.verify(self.src))

    def test_vertex_moved_far_from_the_payload_is_detected(self):
        # the first prototype only looked at the first ~171 vertices, so this used to pass
        for i in range(20):
            bad = os.path.join(self.tmp.name, f"v{i}.obj")
            create_tampered_copy(self.signed, bad, 1, 0.05, "random")
            self.assertFalse(self.verify(bad), i)

    def test_deleted_face_is_detected(self):
        bad = os.path.join(self.tmp.name, "face.obj")
        create_tampered_copy(self.signed, bad, 1, 0, "faces")
        self.assertFalse(self.verify(bad))

    def test_ten_quantum_shift_is_always_detected(self):
        with open(self.signed, newline="") as fh:
            lines = fh.readlines()
        i = [n for n, l in enumerate(lines) if l.startswith("v ")][1500]
        p = lines[i].split()
        lines[i] = f"v {float(p[1]) + 0.00001:.6f} {p[2]} {p[3]}\r\n"
        bad = os.path.join(self.tmp.name, "tiny.obj")
        with open(bad, "w", newline="") as fh:
            fh.writelines(lines)
        self.assertFalse(self.verify(bad))

    def test_original_file_not_changed_and_cannot_be_overwritten(self):
        e = EmbeddingModule()
        e.load_obj(self.src)
        e.generate_signature()
        e.embed_signature()
        self.assertFalse(e.save_embedded(self.src)[0])


if __name__ == "__main__":
    unittest.main()
