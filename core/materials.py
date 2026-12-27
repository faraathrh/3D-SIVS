# ================================================================================================
# FILE: core/materials.py
# PURPOSE: find and keep a model's COLOUR files. An .obj points to a .mtl, which points to
# texture images.
# Downloaded models are messy (different spellings, sub-folders, '+' or '%20' in names), so
# FileFinder tolerates that.
# When the system saves a new .obj it also copies the .mtl and textures so colours are not lost.
# Nothing is overwritten.
# ================================================================================================
"""Finding and keeping a model's colour files.

An OBJ model refers to its colours through side files:   model.obj -> model.mtl -> texture.png
Downloaded models are often messy: the .mtl has a different spelling than the .obj says, textures
sit in a sub-folder, names contain '+' or '%20' instead of spaces. FileFinder copes with these.

copy_material_files() also keeps colours when the system saves a new .obj somewhere else.
Nothing is overwritten: a file that already exists in the destination is left alone.
"""
from __future__ import annotations

import os
import re
import shutil
from urllib.parse import unquote

_MAP_PREFIXES = ("map_", "bump", "disp", "decal", "refl")
_SKIP_DIRS = {"__pycache__", ".git", "node_modules"}


# Normalise a file name (decode %20, unify slashes, lower-case, treat '+', '_' and spaces alike)
# so different spellings match.
def _norm(name: str) -> str:
    """'My+Model_01.JPG', 'my%20model 01.jpg' ... all become the same key."""
    n = unquote(name.replace("\\", "/")).strip().strip('"').lower()
    return re.sub(r"[+_\s]+", " ", n)


# Material names that many different models share, so they say nothing about WHICH model a file belongs to.
GENERIC_MATERIALS = {"material", "default", "defaultmaterial", "none", "mat", "lambert1", "standard", "initialshadinggroup",
                     "material 001", "material.001", "dots stroke"}
_NOISE = re.compile(r"\b(stego|embedded|signed|tampered|copy|from fbx)\b|\bscaled\b[\d. ]*")


# The MODEL's own name without our suffixes (_stego, _scaled_1.1 ...), so
# 'Car_stego_scaled_1.1.obj' matches 'car.fbx'.
def _stem_key(name: str) -> str:
    """'Car_stego_scaled_1.1.obj' and 'car.fbx' -> 'car': the name of the MODEL without our own suffixes."""
    stem = os.path.splitext(os.path.basename(name))[0]
    return re.sub(r"\s+", " ", _NOISE.sub(" ", _norm(stem))).strip()


# Keep only material names that say something about the model (drop generic names such as
# 'material' or 'default').
def _specific(names) -> list:
    return [n for n in names if _norm(n) not in GENERIC_MATERIALS]


# List the material names ('newmtl ...') defined inside a .mtl file.
def mtl_material_names(path: str) -> set:
    try:
        with open(path, "r", errors="replace") as fh:
            return {line[6:].strip() for line in fh if line.startswith("newmtl")}
    except OSError:
        return set()


# Finds a file the model refers to. Order: exact relative path -> same name in the model's
# folder -> case/space/'+'-insensitive match up to 5 folders deep.
class FileFinder:
    """Finds a file that a model refers to, tolerating the usual download mess.

    Order: exact relative path -> same file name in the model's folder -> case/space/'+'-insensitive
    match anywhere inside the model's folder (up to 5 levels deep).
    """

    # Remember the model folder and the search limits (depth 5, at most 20,000 files).
    def __init__(self, folder: str, depth: int = 5, max_files: int = 20000):
        self.folder = os.path.abspath(folder)
        self._depth, self._max = depth, max_files
        self._index: dict | None = None

    # Walk the folder once and map every normalised file name to its path (shallowest match
    # wins).
    def _build_index(self) -> dict:
        index: dict[str, str] = {}
        base_depth = self.folder.rstrip(os.sep).count(os.sep)
        seen = 0
        for root, dirs, files in os.walk(self.folder):
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
            if root.rstrip(os.sep).count(os.sep) - base_depth >= self._depth:
                dirs[:] = []
            for f in sorted(files):
                index.setdefault(_norm(f), os.path.join(root, f))          # shallowest match wins
                seen += 1
                if seen >= self._max:
                    return index
        return index

    # Look for a named file using the order above.
    def find(self, name: str):
        name = (name or "").strip().strip('"')
        if not name:
            return None
        rel = name.replace("\\", "/")
        for cand in (os.path.join(self.folder, rel), os.path.join(self.folder, os.path.basename(rel))):
            if os.path.isfile(cand):
                return cand
        if self._index is None:
            self._index = self._build_index()
        return self._index.get(_norm(os.path.basename(rel)))

    # Find the .fbx that belongs to this model: same model name, or it defines every
    # material the .obj uses. A lone unrelated .fbx is never assumed to belong.
    def find_fbx(self, obj_path: str, material_names=None):
        """The .fbx that belongs to this model, or None. It must be in the SAME folder and either

          * have the same model name as the .obj (ignoring our own suffixes such as _stego), or
          * define every material the .obj uses (at least one of them with a specific, non-generic name).

        A lone .fbx in the folder is NOT assumed to belong to the model: it may be another model's file.
        """
        folder = os.path.dirname(os.path.abspath(obj_path))
        try:
            fbxs = sorted(f for f in os.listdir(folder) if f.lower().endswith(".fbx"))
        except OSError:
            return None
        key = _stem_key(obj_path)
        for f in fbxs:
            if key and _stem_key(f) == key:
                return os.path.join(folder, f)
        names = list(material_names or [])
        if _specific(names):
            from core.fbx_materials import read_fbx_materials
            for f in fbxs:
                try:
                    have = set(read_fbx_materials(os.path.join(folder, f)))
                except (ValueError, OSError):
                    continue
                if all(n in have for n in names):
                    return os.path.join(folder, f)
        return None

    # Resolve a 'mtllib' line; fall back to a .mtl with the same model name or one that
    # defines the materials this .obj uses.
    def find_mtl(self, mtllib_line: str, obj_path: str, material_names=None):
        """Resolve a 'mtllib' line. Falls back to a .mtl with the same model name, or to a .mtl in the same folder
        that defines the materials this .obj uses. A .mtl that defines none of them is never adopted."""
        for name in [mtllib_line] + mtllib_line.split():
            hit = self.find(name)
            if hit:
                return hit
        folder = os.path.dirname(os.path.abspath(obj_path))
        try:
            mtls = sorted(f for f in os.listdir(folder) if f.lower().endswith(".mtl"))
        except OSError:
            return None
        key = _stem_key(obj_path)
        for f in mtls:
            if key and _stem_key(f) == key:
                return os.path.join(folder, f)
        wanted = set(material_names or [])
        if _specific(wanted):
            for f in mtls:
                if wanted & mtl_material_names(os.path.join(folder, f)):
                    return os.path.join(folder, f)
        return None


# Pull the image file name out of a map_Kd / map_Ka / bump... line, skipping options such as '-s
# 1 1 1'.
def texture_reference(line: str):
    """The image file name used by a map_Kd / map_Ka / bump ... line (options such as '-s 1 1 1' skipped)."""
    toks = line.split()[1:]
    i = 0
    while i < len(toks) and toks[i].startswith("-"):
        i += 1
        while i < len(toks) and not toks[i].startswith("-") and _is_number(toks[i]):
            i += 1
    return " ".join(toks[i:]) or None


# Helper: True if the text is a number (used to skip texture options).
def _is_number(t: str) -> bool:
    try:
        float(t)
        return True
    except ValueError:
        return False


# Materials the .obj actually uses ('usemtl' lines).
def used_material_names(obj_path: str) -> list:
    names: list[str] = []
    with open(obj_path, "r", errors="replace") as fh:
        for line in fh:
            if line.startswith("usemtl"):
                n = line[6:].strip()
                if n not in names:
                    names.append(n)
    return names


# The 'mtllib' lines of an .obj (which .mtl files it names).
def _mtllib_lines(obj_path: str):
    with open(obj_path, "r", errors="replace") as fh:
        return [line[6:].strip() for line in fh if line.startswith("mtllib")]


# Image names a .mtl refers to.
def _referenced_images(mtl_path: str):
    with open(mtl_path, "r", errors="replace") as fh:
        for raw in fh:
            line = raw.strip()
            if line.lower().startswith(_MAP_PREFIXES):
                ref = texture_reference(line)
                if ref:
                    yield ref


# Where to put a copied file so the reference inside the .obj/.mtl still resolves.
def _target(dst_dir: str, referenced: str, found: str) -> str:
    """Where to put a copied file so that the reference inside the .obj/.mtl still resolves."""
    rel = referenced.replace("\\", "/")
    if os.path.isabs(rel) or re.match(r"^[A-Za-z]:", rel) or ".." in rel.split("/"):
        rel = os.path.basename(found)                       # never copy outside the destination folder
    return os.path.join(dst_dir, *rel.split("/"))


# Copy the .mtl and texture images used by the source .obj next to the new .obj. Returns the
# names copied. Used by every 'save' action.
def copy_material_files(src_obj: str, dst_obj: str) -> list:
    """Copy the .mtl file(s) and texture images used by src_obj next to dst_obj.

    Returns the names of the files that were copied (empty if nothing was needed).
    """
    src_dir = os.path.dirname(os.path.abspath(src_obj))
    dst_dir = os.path.dirname(os.path.abspath(dst_obj))
    same_folder = src_dir == dst_dir
    finder = FileFinder(src_dir)
    copied = []

    def copy(found: str, referenced: str):
        target = _target(dst_dir, referenced, found)
        if not os.path.exists(target):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(found, target)
            copied.append(os.path.relpath(target, dst_dir).replace(os.sep, "/"))

    names = used_material_names(src_obj)
    for lib in _mtllib_lines(src_obj):
        mtl = finder.find_mtl(lib, src_obj, names)
        if mtl is None:
            made = _write_mtl_from_fbx(finder, src_obj, lib, dst_dir)       # colours only exist in a .fbx
            if made:
                copied.append(made)
            continue
        if same_folder:
            continue
        copy(mtl, lib)
        for ref in _referenced_images(mtl):
            img = finder.find(ref)
            if img:
                copy(img, ref)
    return copied


# The .obj names a .mtl that does not exist but a matching .fbx holds the colours: write a real
# .mtl from the .fbx.
def _write_mtl_from_fbx(finder: FileFinder, src_obj: str, lib: str, dst_dir: str):
    """The .obj names a .mtl that does not exist, but a matching .fbx has the colours: write the .mtl.

    Returns the new file's name, or None. An existing file is never overwritten.
    """
    from core.fbx_materials import read_fbx_materials, to_mtl_text
    fbx = finder.find_fbx(src_obj, used_material_names(src_obj))
    if fbx is None:
        return None
    target = os.path.join(dst_dir, os.path.basename(lib.replace("\\", "/")))
    if os.path.exists(target):
        return None
    try:
        mats = read_fbx_materials(fbx)
    except ValueError:
        return None
    text = to_mtl_text(mats, used_material_names(src_obj))
    if "newmtl" not in text:
        return None
    os.makedirs(dst_dir, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    return os.path.basename(target)
