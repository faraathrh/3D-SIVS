"""Converting an .fbx into .obj + .mtl, and finding a complete .fbx next to a cut-down .obj.
Run:  python -m unittest tests.test_fbx_import -v"""
import os
import tempfile
import unittest
import zipfile

import numpy as np

from core import fbx_import, package
from core.mesh_loader import load_obj_mesh
from tests.fbx_writer import write_ascii_fbx, write_mesh_fbx

CUBE = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], float)
QUADS = [[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4], [2, 3, 7, 6], [1, 2, 6, 5], [3, 0, 4, 7]]
MATS = {"Paint": (0.5, 0.4, 0.3, 1.0), "Glass": (0.1, 0.1, 0.1, 0.4)}
SLOTS = [0, 0, 0, 1, 1, 1]


class FbxImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "out")

    def tearDown(self):
        self.tmp.cleanup()

    def fbx(self, name="car.fbx", **kw):
        path = os.path.join(self.tmp.name, name)
        write_mesh_fbx(path, CUBE, QUADS, SLOTS, MATS, **kw)
        return path

    def test_every_polygon_and_material_is_converted(self):
        res = fbx_import.convert_fbx_to_obj(self.fbx(), self.out)
        m = load_obj_mesh(res.obj_path)
        self.assertEqual((res.vertices, res.polygons, res.materials_used), (8, 6, 2))
        self.assertEqual((m.n_vertices, m.raw_face_count, m.n_triangles), (8, 6, 12))
        self.assertEqual([x.name for x in m.materials], ["Paint", "Glass"])
        self.assertEqual(m.triangles_per_material(), [6, 6])
        self.assertAlmostEqual(m.materials[0].kd[0], 0.5)
        self.assertAlmostEqual(m.materials[1].opacity, 0.4)

    def test_placement_matches_an_independent_calculation(self):
        # mesh: scale 0.5 then move by T; parent: scale 2.54, rotate -90 degrees about X; units: centimetres
        T = np.array([10.0, 20.0, 0.0])
        res = fbx_import.convert_fbx_to_obj(self.fbx(mesh_t=tuple(T), mesh_s=0.5, parent_r=(-90, 0, 0), parent_s=2.54), self.out)
        got = load_obj_mesh(res.obj_path).vertices
        p = 2.54 * (0.5 * CUBE + T)                        # scale, translate, parent scale
        expected = 0.01 * np.c_[p[:, 0], p[:, 2], -p[:, 1]]   # rotate -90 deg about X: (x, y, z) -> (x, z, -y); cm -> m
        self.assertLess(np.abs(got - expected).max(), 1e-5)

    def test_zlib_compressed_arrays_are_read(self):
        res = fbx_import.convert_fbx_to_obj(self.fbx(compress=True), self.out)
        self.assertEqual((res.vertices, res.polygons), (8, 6))

    def test_z_up_files_become_y_up_and_unit_scale_is_applied(self):
        res = fbx_import.convert_fbx_to_obj(self.fbx(up=2, unit=100.0), self.out)     # already metres, Z up
        got = load_obj_mesh(res.obj_path).vertices
        self.assertLess(np.abs(got - np.c_[CUBE[:, 0], CUBE[:, 2], -CUBE[:, 1]]).max(), 1e-5)

    def test_summary_counts_without_converting(self):
        s = fbx_import.summarise(self.fbx())
        self.assertEqual((s.vertices, s.polygons, s.materials_used), (8, 6, 2))

    def test_converting_again_reuses_the_result_and_never_overwrites(self):
        f = self.fbx()
        first = fbx_import.convert_fbx_to_obj(f, self.out)
        with open(first.obj_path, "a") as fh:
            fh.write("# edited\n")
        again = fbx_import.convert_fbx_to_obj(f, self.out)
        self.assertTrue(again.reused)
        self.assertIn("# edited", open(again.obj_path).read())

    def test_a_cut_down_obj_is_detected_next_to_its_complete_fbx(self):
        self.fbx("car.fbx")
        obj = os.path.join(self.tmp.name, "car.obj")
        with open(obj, "w") as fh:                                  # only 3 of the 6 polygons, like the real download
            fh.write("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nusemtl Paint\nf 1 2 3 4\nf 1 2 3 4\nf 1 2 3 4\n")
        hit = fbx_import.better_fbx(obj, obj_faces=3)
        self.assertIsNotNone(hit)
        self.assertEqual((os.path.basename(hit[0]), hit[1].polygons), ("car.fbx", 6))
        self.assertIsNone(fbx_import.better_fbx(obj, obj_faces=6))      # an equally complete .obj is left alone

    # ------------------------------------------------ an .fbx must really belong to the model
    def obj(self, name, material, faces=3):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w") as fh:
            fh.write("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nusemtl %s\n" % material + "f 1 2 3 4\n" * faces)
        return path

    def test_a_lone_fbx_of_another_model_is_never_offered(self):
        # the real bug: a glasses model sitting next to someone else's complete .fbx was offered that .fbx
        self.fbx("mercedes.fbx")
        glasses = self.obj("oculos_stego.obj", "oculos")
        self.assertIsNone(fbx_import.better_fbx(glasses, obj_faces=1))

    def test_our_own_suffixes_do_not_break_the_pairing(self):
        self.fbx("car.fbx")
        for name in ("car_stego.obj", "car_embedded.obj", "car_stego_scaled_1.1.obj", "Car.obj"):
            hit = fbx_import.better_fbx(self.obj(name, "Other"), obj_faces=1)
            self.assertIsNotNone(hit, name)

    def test_pairing_by_material_names_needs_specific_names(self):
        self.fbx("completely_different_name.fbx")                      # defines Paint and Glass
        self.assertIsNotNone(fbx_import.better_fbx(self.obj("a.obj", "Paint"), obj_faces=1))
        write_mesh_fbx(os.path.join(self.tmp.name, "completely_different_name.fbx"), CUBE, QUADS, SLOTS,
                       {"Material": (1, 1, 1, 1), "material": (1, 1, 1, 1)})
        self.assertIsNone(fbx_import.better_fbx(self.obj("b.obj", "Material"), obj_faces=1))   # generic names prove nothing

    def test_an_fbx_in_a_subfolder_is_not_used(self):
        os.makedirs(os.path.join(self.tmp.name, "sub"))
        write_mesh_fbx(os.path.join(self.tmp.name, "sub", "car.fbx"), CUBE, QUADS, SLOTS, MATS)
        self.assertIsNone(fbx_import.better_fbx(self.obj("car.obj", "Paint"), obj_faces=1))

    def test_ascii_fbx_gives_a_clear_message(self):
        p = os.path.join(self.tmp.name, "a.fbx")
        write_ascii_fbx(p, {"x": (1, 1, 1, 1)})
        with self.assertRaises(ValueError) as cm:
            fbx_import.convert_fbx_to_obj(p, self.out)
        self.assertIn("binary", str(cm.exception))

    def test_a_package_with_only_an_fbx_is_accepted(self):
        z = os.path.join(self.tmp.name, "pkg.zip")
        f = self.fbx("model.fbx")
        with zipfile.ZipFile(z, "w") as zf:
            zf.write(f, "model/model.fbx")
        info = package.extract_package(z, os.path.join(self.tmp.name, "ws"))
        self.assertEqual((info.objs, [os.path.basename(x) for x in info.fbxs]), ([], ["model.fbx"]))
        empty = os.path.join(self.tmp.name, "empty.zip")
        with zipfile.ZipFile(empty, "w") as zf:
            zf.writestr("readme.txt", "x")
        with self.assertRaises(ValueError):
            package.extract_package(empty, os.path.join(self.tmp.name, "ws"))


if __name__ == "__main__":
    unittest.main()
