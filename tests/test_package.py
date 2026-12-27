"""Opening a model package (.zip), the Materials report and adding textures.
Run:  python -m unittest tests.test_package -v"""
import os
import tempfile
import unittest
import zipfile

from PIL import Image

from core import package
from core.mesh_loader import load_obj_mesh

OBJ = """mtllib room.mtl
v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
vt 0 0
vt 1 0
vt 1 1
vt 0 1
usemtl Floor
f 1/1 2/2 3/3 4/4
usemtl Plain
f 1 2 3
"""
MTL = """newmtl Floor
Kd 0.8 0.8 0.8
map_Kd Texture\\\\Parquet Wood\\\\floor_color.png

newmtl Plain
Kd 0.2 0.4 0.6
"""


def make_zip(path, entries):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)


def png_bytes(path):
    Image.new("RGB", (8, 8), (200, 50, 50)).save(path)
    return open(path, "rb").read()


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = os.path.join(self.tmp.name, "ws")

    def tearDown(self):
        self.tmp.cleanup()

    def zip(self, entries, name="room.zip"):
        p = os.path.join(self.tmp.name, name)
        make_zip(p, entries)
        return p

    # ------------------------------------------------------------------ unpacking
    def test_zip_is_unpacked_and_mac_junk_is_ignored(self):
        z = self.zip({"room/room.obj": OBJ, "room/room.mtl": MTL,
                      "__MACOSX/room/._room.obj": "junk", "room/.DS_Store": "junk"})
        info = package.extract_package(z, self.ws)
        self.assertEqual([os.path.basename(p) for p in info.objs], ["room.obj"])     # not '._room.obj'
        self.assertEqual(info.extracted, 2)
        self.assertEqual(len(info.skipped), 2)

    def test_unpacking_twice_reuses_the_folder_and_never_overwrites(self):
        z = self.zip({"room.obj": OBJ, "room.mtl": MTL})
        first = package.extract_package(z, self.ws)
        with open(first.objs[0], "a") as fh:
            fh.write("# my own edit\n")
        again = package.extract_package(z, self.ws)
        self.assertEqual((again.folder, again.extracted), (first.folder, 0))
        self.assertIn("my own edit", open(again.objs[0]).read())

    def test_unsafe_paths_are_refused(self):
        z = self.zip({"room.obj": OBJ, "../evil.txt": "x", "/abs.txt": "x", "C:/win.txt": "x", "a/../../up.txt": "x"})
        info = package.extract_package(z, self.ws)
        self.assertEqual(len(info.skipped), 4)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "evil.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "up.txt")))

    def test_several_models_are_listed_largest_first(self):
        z = self.zip({"a/small.obj": OBJ, "b/big.obj": OBJ * 5})
        names = [os.path.basename(p) for p in package.extract_package(z, self.ws).objs]
        self.assertEqual(names, ["big.obj", "small.obj"])

    def test_zip_without_a_model_and_non_zip_give_plain_errors(self):
        with self.assertRaises(ValueError) as cm:
            package.extract_package(self.zip({"readme.txt": "hi", "tex.png": "x"}), self.ws)
        self.assertIn(".obj", str(cm.exception))
        bad = os.path.join(self.tmp.name, "bad.zip")
        open(bad, "w").write("not a zip")
        with self.assertRaises(ValueError):
            package.extract_package(bad, self.ws)

    # ---------------------------------------------------------- materials report + fixing it
    def test_missing_textures_are_reported_then_found_after_adding_them(self):
        z = self.zip({"room/room.obj": OBJ, "room/room.mtl": MTL})
        obj = package.extract_package(z, self.ws).objs[0]
        m = load_obj_mesh(obj)
        c = m.texture_counts()
        self.assertEqual({k: c[k] for k in ("materials", "wanted", "found", "missing", "unreadable")},
                         dict(materials=2, wanted=1, found=0, missing=1, unreadable=0))
        self.assertFalse(c["minor"])                              # the missing image covers half of this tiny model
        self.assertEqual([x.texture_status for x in m.materials], ["missing", ""])
        self.assertIn("MISSING", m.colour_summary)
        self.assertIn("Materials tab", m.colour_summary)

        # the user chooses a folder called 'Texture' that holds the images (different sub-folder spelling is fine)
        src = os.path.join(self.tmp.name, "downloads", "Texture", "Parquet_Wood")
        os.makedirs(src)
        Image.new("RGB", (8, 8), (10, 200, 10)).save(os.path.join(src, "floor_color.png"))
        copied, already = package.copy_textures([os.path.join(self.tmp.name, "downloads", "Texture")], os.path.dirname(obj))
        self.assertEqual((copied, already), (1, 0))
        m = load_obj_mesh(obj)
        self.assertEqual(m.texture_counts()["found"], 1)
        self.assertEqual(m.materials[0].texture_status, "found")
        self.assertNotIn("MISSING", m.colour_summary)
        self.assertEqual(package.copy_textures([os.path.join(self.tmp.name, "downloads", "Texture")], os.path.dirname(obj)), (0, 1))

    def test_a_broken_image_is_reported_as_unreadable(self):
        z = self.zip({"room/room.obj": OBJ, "room/room.mtl": MTL.replace("Texture\\\\Parquet Wood\\\\floor_color.png", "bad.png"),
                      "room/bad.png": "this is not an image"})
        m = load_obj_mesh(package.extract_package(z, self.ws).objs[0])
        self.assertEqual(m.materials[0].texture_status, "unreadable")
        self.assertEqual(m.texture_counts()["unreadable"], 1)

    def test_individual_image_files_can_be_added(self):
        d = os.path.join(self.tmp.name, "model")
        os.makedirs(d)
        img = os.path.join(self.tmp.name, "pic.jpg")
        Image.new("RGB", (4, 4)).save(img)
        txt = os.path.join(self.tmp.name, "notes.txt")
        open(txt, "w").write("x")
        self.assertEqual(package.copy_textures([img, txt], d), (1, 0))                 # the .txt is not an image
        self.assertTrue(os.path.exists(os.path.join(d, "pic.jpg")))

    def test_supported_types_are_stated(self):
        for word in (".obj", ".mtl", ".zip", "texture"):
            self.assertIn(word, package.SUPPORT_TEXT)


if __name__ == "__main__":
    unittest.main()
