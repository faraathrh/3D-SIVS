"""Checks that a model's colours are read, kept when saving, and do not disturb the hidden data.
Run:  python -m unittest tests.test_colour -v"""
import os
import tempfile
import unittest

from core.integrity import compute_signature, read_geometry
from core.materials import copy_material_files
from core.mesh_loader import load_obj_mesh
from embedding.embed import EmbeddingModule
from extraction.extract import ExtractionModule
from tests.fbx_writer import write_ascii_fbx, write_binary_fbx
from tests.synthetic import make_messy_model, make_sphere_obj
from verification.verify import VerificationModule


class ColourTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.a = os.path.join(self.tmp.name, "a")
        self.b = os.path.join(self.tmp.name, "b")
        os.makedirs(self.a)
        os.makedirs(self.b)

    def tearDown(self):
        self.tmp.cleanup()

    def model(self, kind):
        p = os.path.join(self.a, "robot.obj")
        make_sphere_obj(p, 30, 40, colour=kind)
        return p

    def test_plain_model_has_no_colour(self):
        self.assertFalse(load_obj_mesh(self.model(None)).has_colour)

    def test_vertex_colours_are_read(self):
        m = load_obj_mesh(self.model("vertex"))
        self.assertTrue(m.has_colour)
        self.assertEqual(m.vertex_colors.shape, (m.n_vertices, 3))

    def test_material_colours_are_read(self):
        m = load_obj_mesh(self.model("material"))
        self.assertEqual([x.name for x in m.materials], ["red", "green", "blue"])
        self.assertAlmostEqual(m.materials[0].kd[0], 0.9)
        self.assertEqual(len(m.face_material), m.n_triangles)

    def test_texture_and_uv_are_read(self):
        m = load_obj_mesh(self.model("texture"))
        self.assertTrue(m.materials[0].texture.endswith("texture.png"))
        self.assertIsNotNone(m.uvs)
        self.assertEqual(m.face_uv.shape, (m.n_triangles, 3))

    def test_missing_mtl_falls_back_to_no_colour(self):
        p = self.model("material")
        os.remove(os.path.join(self.a, "robot.mtl"))
        self.assertFalse(load_obj_mesh(p).has_colour)

    def test_colour_files_are_copied_next_to_a_saved_model(self):
        p = self.model("texture")
        out = os.path.join(self.b, "robot_embedded.obj")
        open(out, "w").close()
        copied = copy_material_files(p, out)
        self.assertEqual(sorted(copied), ["robot.mtl", "texture.png"])
        self.assertEqual(copy_material_files(p, out), [])         # nothing overwritten the second time

    def test_embedding_keeps_the_colours_and_the_hidden_data(self):
        p = self.model("texture")
        out = os.path.join(self.b, "robot_stego.obj")             # a DIFFERENT folder
        e = EmbeddingModule()
        for step in (lambda: e.load_obj(p), e.generate_signature, e.embed_signature,
                     lambda: e.embed_message("colour test", "k"), lambda: e.save_embedded(out)):
            ok, msg = step()
            self.assertTrue(ok, msg)
        m = load_obj_mesh(out)
        self.assertTrue(m.has_colour and m.materials[0].texture)  # colours survived the save
        x = ExtractionModule()
        x.load_obj(out)
        self.assertTrue(x.extract_message("k")[0])
        x.extract_signature()
        v = VerificationModule()
        v.set_extracted_signature(x.extracted_signature)
        self.assertTrue(v.verify(x.geometry)[0])

    def test_signature_covers_geometry_not_colour(self):
        # same shape -> same signature, whatever colours / textures it carries (documented limitation:
        # recolouring a model is not detected; moving a vertex or deleting a face is)
        sigs = set()
        for kind in (None, "vertex", "material", "texture"):
            with open(self.model(kind), errors="replace") as fh:
                sigs.add(compute_signature(read_geometry(fh)))
        self.assertEqual(len(sigs), 1)

    # ---------------------------------------------- messy real-world download layouts
    def test_messy_layouts_still_show_colour(self):
        for problem in ("ok", "subfolder", "caps", "wrong_mtl_name", "tga"):
            m = load_obj_mesh(make_messy_model(os.path.join(self.tmp.name, "m_" + problem), problem))
            self.assertTrue(m.has_colour, problem)
            self.assertTrue(m.materials[0].texture, problem)
            self.assertEqual(len(m.texture_images), 1, problem)

    def test_missing_files_are_explained_in_plain_words(self):
        m = load_obj_mesh(make_messy_model(os.path.join(self.tmp.name, "nm"), "no_mtl"))
        self.assertFalse(m.has_colour)
        self.assertIn("was not found", m.colour_summary)
        self.assertIn("same folder", m.colour_summary)
        m = load_obj_mesh(make_messy_model(os.path.join(self.tmp.name, "nt"), "no_texture"))
        self.assertIn("MISSING", m.colour_summary)                 # the short summary says it ...
        self.assertEqual((m.materials[0].texture_name, m.materials[0].texture_status), ("texture.png", "missing"))  # ... the Materials tab names it
        m = load_obj_mesh(self.model(None))
        self.assertIn("none", m.colour_summary.lower())

    def test_transparent_material_is_read(self):
        m = load_obj_mesh(make_messy_model(os.path.join(self.tmp.name, "gl"), "glass"))
        self.assertAlmostEqual(m.materials[0].opacity, 0.35)

    def test_saving_into_another_folder_keeps_colours_for_every_layout(self):
        for problem in ("ok", "subfolder", "caps", "wrong_mtl_name", "tga"):
            src = make_messy_model(os.path.join(self.tmp.name, "s_" + problem), problem)
            out_dir = os.path.join(self.tmp.name, "out_" + problem)
            os.makedirs(out_dir)
            out = os.path.join(out_dir, "stego.obj")
            e = EmbeddingModule()
            for step in (lambda: e.load_obj(src), lambda: e.embed_message("hi", "k"), lambda: e.save_embedded(out)):
                ok, msg = step()
                self.assertTrue(ok, msg)
            self.assertTrue(load_obj_mesh(out).has_colour, problem)

    # ------------------------------------- colours that only exist in a sibling .fbx (no .mtl shipped)
    def obj_without_mtl(self, fbx_name="robot.fbx", writer=write_binary_fbx, **kw):
        p = self.model("material")                            # robot.obj with usemtl red / green / blue
        os.remove(os.path.join(self.a, "robot.mtl"))
        text = open(p).read().replace("mtllib robot.mtl", "mtllib Robot Model.mtl")   # names a file that does not exist
        with open(p, "w", newline="") as fh:
            fh.write(text)
        mats = {"red": (0.6, 0.5, 0.4, 1.0), "green": (0.2, 0.2, 0.2, 0.25), "blue": (0.05, 0.05, 0.05, 1.0)}
        writer(os.path.join(self.a, fbx_name), mats, **kw)
        return p

    def test_colours_are_read_from_a_sibling_binary_fbx(self):
        m = load_obj_mesh(self.obj_without_mtl())
        self.assertTrue(m.has_colour)
        kd = {x.name: x.kd for x in m.materials}
        self.assertAlmostEqual(kd["red"][0], 0.6)
        self.assertAlmostEqual(kd["blue"][2], 0.05)
        self.assertAlmostEqual({x.name: x.opacity for x in m.materials}["green"], 0.25)   # glass-like
        self.assertIn("robot.fbx", m.colour_summary)
        self.assertNotIn("not found", m.colour_summary.replace("the .mtl file was not found", ""))

    def test_colours_are_read_from_an_ascii_fbx(self):
        m = load_obj_mesh(self.obj_without_mtl(fbx_name="whatever.fbx", writer=write_ascii_fbx))
        self.assertTrue(m.has_colour)                          # the only .fbx in the folder is used
        self.assertAlmostEqual({x.name: x.kd for x in m.materials}["red"][1], 0.5)

    def test_an_fbx_that_does_not_define_this_models_materials_is_not_used(self):
        p = self.obj_without_mtl(fbx_name="other_model.fbx")
        write_binary_fbx(os.path.join(self.a, "other_model.fbx"), {"engine": (1, 1, 1, 1), "wheel": (0, 0, 0, 1)})
        self.assertFalse(load_obj_mesh(p).has_colour)

    def test_a_foreign_mtl_in_the_same_folder_is_not_adopted(self):
        p = self.obj_without_mtl(fbx_name="x.fbx")
        os.remove(os.path.join(self.a, "x.fbx"))
        with open(os.path.join(self.a, "someone_else.mtl"), "w") as fh:        # another model's materials
            fh.write("newmtl wheel\nKd 1 0 0\n")
        self.assertFalse(load_obj_mesh(p).has_colour)

    def test_a_mtl_with_a_different_file_name_is_adopted_when_it_defines_the_materials(self):
        p = self.obj_without_mtl(fbx_name="x.fbx")
        os.remove(os.path.join(self.a, "x.fbx"))
        with open(os.path.join(self.a, "renamed.mtl"), "w") as fh:
            fh.write("newmtl red\nKd 0.9 0.1 0.1\nnewmtl green\nKd 0 1 0\nnewmtl blue\nKd 0 0 1\n")
        self.assertTrue(load_obj_mesh(p).has_colour)

    def test_fbx_texture_name_is_reported_when_the_image_is_missing(self):
        m = load_obj_mesh(self.obj_without_mtl(texture_on=("red", "paint.png")))
        red = next(x for x in m.materials if x.name == "red")
        self.assertEqual((red.texture_name, red.texture_status), ("paint.png", "missing"))
        self.assertIn("MISSING", m.colour_summary)

    def test_saving_writes_a_real_mtl_so_colours_survive_without_the_fbx(self):
        p = self.obj_without_mtl()
        out = os.path.join(self.b, "stego.obj")                # a different folder, no .fbx there
        e = EmbeddingModule()
        for step in (lambda: e.load_obj(p), lambda: e.embed_message("hi", "k"), lambda: e.save_embedded(out)):
            ok, msg = step()
            self.assertTrue(ok, msg)
        self.assertTrue(os.path.exists(os.path.join(self.b, "Robot Model.mtl")))
        m = load_obj_mesh(out)
        self.assertTrue(m.has_colour)
        self.assertIn("Robot Model.mtl", m.colour_summary)
        self.assertAlmostEqual({x.name: x.opacity for x in m.materials}["green"], 0.25)

    def test_an_existing_mtl_is_never_overwritten(self):
        p = self.obj_without_mtl()
        mtl = os.path.join(self.a, "Robot Model.mtl")
        with open(mtl, "w") as fh:
            fh.write("newmtl red\nKd 0.1 0.2 0.3\n")
        out = os.path.join(self.a, "stego.obj")                # same folder
        e = EmbeddingModule()
        for step in (lambda: e.load_obj(p), lambda: e.embed_message("hi", "k"), lambda: e.save_embedded(out)):
            self.assertTrue(step()[0])
        self.assertEqual(open(mtl).read(), "newmtl red\nKd 0.1 0.2 0.3\n")


if __name__ == "__main__":
    unittest.main()
