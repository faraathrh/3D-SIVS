# ================================================================================================
# FILE: core/mesh_loader.py
# PURPOSE: load an .obj for DISPLAY and compare two models. Vertex order equals the order of 'v'
# lines in the file, so a vertex index here
# is the same index the embedding/extraction modules use. Also reads colours: per-vertex
# colours, material colours (.mtl) and textures.
# Nothing here changes geometry or vertex order.
# ================================================================================================
"""Shared OBJ loading + geometry comparison used by the viewer and the UI.

Vertex order is identical to the order of 'v' lines in the file, so a vertex
index here is the same index the embedding/extraction modules use.

Colour information is read too, so the viewer can show the model the way its author made it:
  * per-vertex colours   ->  'v x y z r g b'
  * material colours     ->  'usemtl' + the .mtl file next to the .obj  (Kd)
  * texture images       ->  'vt' coordinates + 'map_Kd' in the .mtl file
Nothing here changes the geometry or the vertex order.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import numpy as np

from core.fbx_materials import read_fbx_materials
from core.materials import FileFinder, texture_reference


# One material of the model: colour, texture path, texture name wanted, opacity, and texture
# status (found / missing / unreadable).
@dataclass
class Material:
    name: str
    kd: tuple | None = None         # diffuse colour (r, g, b) in 0..1, None if the .mtl was not found
    texture: str | None = None      # full path of the texture image, None if missing / unreadable
    texture_name: str | None = None # the image name the .mtl asks for (for the "what is missing" message)
    opacity: float = 1.0            # 1 = solid, < 1 = see-through (glass)
    texture_status: str = ""        # "" (colour only) | "found" | "missing" | "unreadable"


# Everything the viewer needs: vertices, triangulated faces, optional colours, materials,
# texture coordinates and a plain-language colour summary.
@dataclass
class MeshData:
    path: str
    name: str
    vertices: np.ndarray            # (N, 3) float64, file order
    faces: np.ndarray               # (M, 3) int64, fan-triangulated
    raw_face_count: int             # faces as written in the file (quads etc.)
    _polydata: object = field(default=None, repr=False, compare=False)
    # ---- colour data (all optional) ----
    vertex_colors: np.ndarray | None = None   # (N, 3) uint8
    materials: list = field(default_factory=list)          # list[Material]
    face_material: np.ndarray | None = None   # (M,) int, index into materials, -1 = none
    uvs: np.ndarray | None = None             # (K, 2) float texture coordinates
    face_uv: np.ndarray | None = None         # (M, 3) int, index into uvs, -1 = none
    _cache: dict = field(default_factory=dict, repr=False, compare=False)
    texture_images: dict = field(default_factory=dict, repr=False, compare=False)   # path -> RGB(A) uint8 array
    colour_summary: str = ""        # plain-language note on what colour data was (not) found

    # How many materials want a texture and how many were found / missing / unreadable;
    # 'minor' means the missing ones affect 1 % of triangles or less.
    def texture_counts(self) -> dict:
        """How many materials need a texture image, and how many of those were found / missing / unreadable."""
        wanted = [m for m in self.materials if m.texture_name]
        tris = self.triangles_per_material()
        bad = sum(t for m, t in zip(self.materials, tris) if m.texture_status in ("missing", "unreadable"))
        return dict(materials=len(self.materials), wanted=len(wanted),
                    found=sum(m.texture_status == "found" for m in wanted),
                    missing=sum(m.texture_status == "missing" for m in wanted),
                    unreadable=sum(m.texture_status == "unreadable" for m in wanted),
                    affected_triangles=bad, minor=bad <= 0.01 * max(self.n_triangles, 1))

    # Number of triangles that use each material.
    def triangles_per_material(self) -> list:
        if self.face_material is None:
            return [0] * len(self.materials)
        return [int((self.face_material == i).sum()) for i in range(len(self.materials))]

    # True if the file carries colours or textures the viewer can show.
    @property
    def has_colour(self) -> bool:
        """True if the file carries colours or textures that the viewer can show."""
        if self.vertex_colors is not None:
            return True
        if self.face_material is None:
            return False
        return any(m.kd is not None or m.texture for m in self.materials)

    # Number of vertices.
    @property
    def n_vertices(self) -> int:
        return int(self.vertices.shape[0])

    # Number of triangles (after fan triangulation).
    @property
    def n_triangles(self) -> int:
        return int(self.faces.shape[0])

    # Bounding box (min and max corner).
    @property
    def bounds(self):
        return self.vertices.min(axis=0), self.vertices.max(axis=0)

    # Length of the bounding-box diagonal: the model's size, used for percentages.
    @property
    def diagonal(self) -> float:
        lo, hi = self.bounds
        return float(np.linalg.norm(hi - lo))


# Result of comparing two meshes: how many vertices moved, largest and average displacement,
# per-vertex distances and whether the structure changed.
@dataclass
class MeshDiff:
    disp: np.ndarray                # per-vertex displacement (N,)
    max_disp: float
    mean_disp: float
    modified: int                   # vertices with displacement > tol
    tol: float
    topology_changed: bool


# Decode a texture with Pillow (reads many more formats than VTK: jpg, png, bmp, tga, tif, webp,
# dds).
def _load_image(path: str):
    """Decode a texture with Pillow, which reads far more formats than VTK (jpg, png, bmp, tga, tif, webp, dds...)."""
    from PIL import Image
    with Image.open(path) as im:
        im.load()
        im = im.convert("RGBA" if ("A" in im.getbands() or im.mode in ("P", "LA")) else "RGB")
        im.thumbnail((4096, 4096))                      # protect memory on huge textures
        return np.asarray(im)


# Read the .mtl file(s) next to the model. Returns the materials, loaded texture images, a list
# of problems for the user and the .mtl files used.
# Falls back to colours in a matching .fbx when no .mtl exists.
def _parse_mtl(obj_path: str, mtllibs: list, names: list):
    """Read the .mtl file(s) next to the model. Returns (materials, images, problems, mtl_files_used)."""
    finder = FileFinder(os.path.dirname(os.path.abspath(obj_path)))
    found: dict[str, Material] = {}
    problems: list[str] = []
    used: list[str] = []

    for lib in mtllibs:
        mtl = finder.find_mtl(lib, obj_path, names)
        if mtl is None:
            problems.append(f"the material file '{lib}' was not found")
            continue
        used.append(os.path.basename(mtl))
        cur = None
        with open(mtl, "r", errors="replace") as fh:
            for raw in fh:
                line = raw.strip()
                low = line.lower()
                if low.startswith("newmtl"):
                    cur = Material(line[6:].strip())
                    found[cur.name] = cur
                elif cur is None:
                    continue
                elif low.startswith("kd "):
                    try:
                        cur.kd = tuple(float(t) for t in line.split()[1:4])
                    except ValueError:
                        pass
                elif low.startswith("d ") or low.startswith("tr "):
                    try:
                        v = float(line.split()[-1])
                        v = (1.0 - v) if low.startswith("tr ") else v
                        cur.opacity = v if 0.05 <= v < 0.99 else 1.0     # 0 or 1 = ignore (exporter quirks)
                    except ValueError:
                        pass
                elif low.startswith("map_kd") or (low.startswith("map_ka") and not cur.texture_name):
                    ref = texture_reference(line)
                    if ref:
                        cur.texture_name = ref
                        cur.texture = finder.find(ref)

    note = ""
    lacking = [n for n in names if n not in found]
    fbx = finder.find_fbx(obj_path, names) if lacking else None
    if fbx:                                         # no .mtl (or not all materials in it): try the matching .fbx
        try:
            from_fbx = read_fbx_materials(fbx)
        except ValueError:
            from_fbx = {}
        hits = 0
        for n in lacking:
            f = from_fbx.get(n)
            if f is not None and f.kd:
                mat = Material(n, tuple(f.kd), opacity=f.opacity if 0.05 <= f.opacity < 0.99 else 1.0)
                if f.texture:
                    mat.texture_name, mat.texture = f.texture, finder.find(f.texture)
                found[n] = mat
                hits += 1
        if hits:
            used.append(os.path.basename(fbx))
            note = f"read from {os.path.basename(fbx)} because the .mtl file was not found"
            if hits == len(lacking):
                problems = [p for p in problems if "material file" not in p]

    images: dict[str, np.ndarray] = {}
    missing, unreadable = [], []
    for m in found.values():
        if m.texture_name and not m.texture:
            m.texture_status = "missing"
            missing.append(os.path.basename(m.texture_name.replace("\\", "/")))
        elif m.texture:
            if m.texture not in images:
                try:
                    images[m.texture] = _load_image(m.texture)
                except Exception:
                    images[m.texture] = None
            if images[m.texture] is None:
                unreadable.append(os.path.basename(m.texture))
                m.texture, m.texture_status = None, "unreadable"
            else:
                m.texture_status = "found"
    images = {k: v for k, v in images.items() if v is not None}
    if missing:
        problems.append("texture image(s) not found: " + ", ".join(sorted(set(missing))[:6])
                        + (" ..." if len(set(missing)) > 6 else ""))
    if unreadable:
        problems.append("texture image(s) could not be read: " + ", ".join(sorted(set(unreadable))[:6]))
    return [found.get(n, Material(n)) for n in names], images, problems, used, note


# Parse an .obj: 'v' = vertices (and optional colours), 'f' = faces (fan-triangulated), 'vt' =
# texture coordinates, 'usemtl' = current material, 'mtllib' = material file.
# Then attach colour data and build the colour summary.
def load_obj_mesh(path: str) -> MeshData:
    """Parse an OBJ file into vertices, triangulated faces and (if present) colour data."""
    if not os.path.exists(path):
        raise FileNotFoundError(path)

    verts: list[tuple[float, float, float]] = []
    vcols: list[tuple[float, float, float]] = []
    uvs: list[tuple[float, float]] = []
    tris: list[tuple[int, int, int]] = []
    tri_uv: list[tuple[int, int, int]] = []
    tri_mat: list[int] = []
    mtllibs: list[str] = []
    mat_index: dict[str, int] = {}
    cur_mat = -1
    raw_faces = 0

    with open(path, "r", errors="replace") as fh:
        # Read the file line by line and branch on the first word of each line: v, f,
        # vt, usemtl, mtllib.
        for line in fh:
            if line.startswith("v "):
                p = line.split()
                verts.append((float(p[1]), float(p[2]), float(p[3])))
                if len(p) >= 7:
                    vcols.append((float(p[4]), float(p[5]), float(p[6])))
            elif line.startswith("f "):
                idx, tidx = [], []
                for tok in line.split()[1:]:
                    part = tok.split("/")
                    i = int(part[0])
                    idx.append(i - 1 if i > 0 else len(verts) + i)           # negative = relative
                    t = int(part[1]) if len(part) > 1 and part[1] else 0
                    tidx.append(t - 1 if t > 0 else (len(uvs) + t if t < 0 else -1))
                raw_faces += 1
                # Fan triangulation: a polygon with n corners becomes n-2
                # triangles that share the first corner.
                for k in range(1, len(idx) - 1):                             # fan triangulation
                    tris.append((idx[0], idx[k], idx[k + 1]))
                    tri_uv.append((tidx[0], tidx[k], tidx[k + 1]))
                    tri_mat.append(cur_mat)
            elif line.startswith("vt "):
                p = line.split()
                uvs.append((float(p[1]), float(p[2]) if len(p) > 2 else 0.0))
            elif line.startswith("usemtl"):
                name = line[6:].strip()
                cur_mat = mat_index.setdefault(name, len(mat_index))
            elif line.startswith("mtllib"):
                mtllibs.append(line[6:].strip())

    if not verts:
        raise ValueError("No vertices found in OBJ file")

    v = np.asarray(verts, dtype=np.float64)
    f = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
    # Sanity check: a face may not refer to a vertex that does not exist.
    if f.size and (f.min() < 0 or f.max() >= len(v)):
        raise ValueError("OBJ contains face indices that reference missing vertices")

    mesh = MeshData(path=path, name=os.path.basename(path), vertices=v, faces=f,
                    raw_face_count=raw_faces)

    # Per-vertex colours only count if EVERY vertex has one.
    if len(vcols) == len(verts):                                             # per-vertex colours
        c = np.asarray(vcols, dtype=np.float64)
        if c.max() <= 1.0:
            c = c * 255.0
        mesh.vertex_colors = np.clip(np.rint(c), 0, 255).astype(np.uint8)
    problems: list[str] = []
    used: list[str] = []
    note = ""
    if mat_index:                                                            # material colours / textures
        names = sorted(mat_index, key=mat_index.get)
        mesh.materials, mesh.texture_images, problems, used, note = _parse_mtl(path, mtllibs, names)
        mesh.face_material = np.asarray(tri_mat, dtype=np.int64)
    if uvs and tri_uv:
        fu = np.asarray(tri_uv, dtype=np.int64).reshape(-1, 3)
        if fu.max() >= 0 and fu.max() < len(uvs):
            mesh.uvs = np.asarray(uvs, dtype=np.float64)
            mesh.face_uv = fu
    mesh.colour_summary = _summarise(mesh, bool(mat_index), mtllibs, used, problems, note)
    return mesh


# One or two plain sentences telling the user what colour data the file had (and what is
# missing).
def _summarise(mesh: MeshData, uses_materials: bool, mtllibs: list, used: list, problems: list,
               note: str = "") -> str:
    """One plain sentence (or two) telling the user what colour data the file had."""
    if mesh.vertex_colors is not None:
        return "Colours: the file stores a colour for every vertex."
    if not uses_materials:
        return "Colours: none. The file has no materials or vertex colours, so it is shown in one solid colour."
    n = len(mesh.materials)
    # NOTE: 'textured' is calculated but never used afterwards (harmless leftover).
    textured = sum(1 for m in mesh.materials if m.texture)
    if not mesh.has_colour:
        why = "; ".join(problems) if problems else "the material file lists no colours"
        return (f"Colours: the model uses {n} material(s) but none could be shown: {why}. "
                "Put the .mtl file and the texture images in the same folder as the .obj.")
    text = (f"Colours: {n} material(s) {note}" if note
            else f"Colours: {n} material(s) from {', '.join(used) or 'the .mtl file'}")
    c = mesh.texture_counts()
    if c["wanted"]:
        text += f". {c['wanted']} use a texture image: {c['found']} found"
        if c["missing"]:
            text += f", {c['missing']} MISSING" + ("" if c["minor"] else " (surfaces shown grey)")
        if c["unreadable"]:
            text += f", {c['unreadable']} unreadable"
        if (c["missing"] or c["unreadable"]) and c["minor"]:
            text += (f". The missing image affects only {c['affected_triangles']:,} of {mesh.n_triangles:,} triangles, "
                     "so the model looks complete")
        elif c["missing"] or c["unreadable"]:
            text += ". See the Materials tab to fix this"
    other = [p for p in problems if "texture image" not in p]
    if other:
        text += ". " + "; ".join(other)
    return text + "."


# Per-vertex displacement between two meshes with the SAME vertex order: counts moved vertices
# and gives max / mean displacement.
def compute_diff(base: MeshData, other: MeshData, tol: float = 1e-9) -> MeshDiff:
    """Per-vertex displacement between two meshes with identical vertex order."""
    if base.n_vertices != other.n_vertices:
        raise ValueError(
            f"Vertex counts differ ({base.n_vertices:,} vs {other.n_vertices:,}); "
            "models cannot be compared vertex-by-vertex")
    disp = np.linalg.norm(other.vertices - base.vertices, axis=1)
    topo = not (base.faces.shape == other.faces.shape and np.array_equal(base.faces, other.faces))
    return MeshDiff(disp=disp, max_disp=float(disp.max()), mean_disp=float(disp.mean()),
                    modified=int((disp > tol).sum()), tol=tol, topology_changed=topo)
