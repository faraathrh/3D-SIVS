# ================================================================================================
# FILE: core/fbx_import.py
# PURPOSE: build a complete .obj + .mtl from an .fbx. Some sites ship an .obj that has LOST
# polygons and materials next to an .fbx that
# holds the whole model (for example a car without tyres or glass). The .fbx is only an INPUT:
# it is converted once into a normal .obj
# (+ .mtl) in the workspace folder and everything else in the system works on that .obj.
# Converted: vertices, polygons, per-polygon materials, texture coordinates and the model's own
# placement (rotation, scale, units).
# ================================================================================================
"""Builds a complete .obj + .mtl from an .fbx file.

Why: some free-model sites ship an .obj that is INCOMPLETE (the converter dropped polygons and
materials) next to an .fbx that holds the whole model. Example: a car whose .obj has 193,000 faces
and 4 materials, while its .fbx has 361,000 polygons and 17 materials (tyres, glass, lights...).

The .fbx is only an INPUT here. It is converted once into a normal .obj + .mtl (written into the
workspace folder) and the rest of the system works on that .obj exactly as before.

What is converted: vertices, polygons, per-polygon materials (colour, opacity, texture name) and,
for textured materials, the texture coordinates. The model's own placement (rotation, scale and
units) is applied, and the result is Y-up in metres like a normal .obj.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import struct
from dataclasses import dataclass

import numpy as np

from core.fbx_materials import FbxMaterial, _read_binary


# Counts used to compare an .fbx with an .obj: vertices, polygons, materials in use.
@dataclass
class FbxSummary:
    vertices: int
    polygons: int
    materials_used: int


# Where the converted files are, their counts, and whether an earlier conversion was reused.
@dataclass
class ConvertResult:
    obj_path: str
    mtl_path: str
    vertices: int
    polygons: int
    materials_used: int
    reused: bool


# ------------------------------------------------------------------------------ reading
# First child node with the given name.
def _child(node, name):
    return next((c for c in node[2] if c[0] == name), None)


# Read the 'Properties70' list of a node into a dictionary.
def _props70(node) -> dict:
    out = {}
    p70 = _child(node, "Properties70")
    for p in (p70[2] if p70 else []):
        if p[0] == "P" and len(p[1]) >= 5:
            out[p[1][0]] = p[1][4:]
    return out


# Read a binary .fbx and return its nodes (objects, connections, global settings). Refuses ASCII
# or damaged files with a plain message.
def _load(path: str):
    with open(path, "rb") as fh:
        data = fh.read()
    if not data.startswith(b"Kaydara FBX Binary"):
        raise ValueError("Only binary .fbx files can be converted (this one is ASCII or damaged).")
    try:
        top = _read_binary(data, arrays=True)
    except (struct.error, IndexError, ValueError) as exc:
        raise ValueError(f"The .fbx file could not be read: {exc}") from exc
    objects = next((n[2] for n in top if n[0] == "Objects"), None)
    if objects is None:
        raise ValueError("This .fbx file contains no objects.")
    conns = next((n[2] for n in top if n[0] == "Connections"), [])
    settings = next((n for n in top if n[0] == "GlobalSettings"), None)
    return top, objects, conns, (_props70(settings) if settings else {})


# Find the main mesh (the biggest geometry), its Model node and the ordered list of its material
# slots using the connection list.
def _geometry_parts(objects, conns):
    """The main mesh: its Geometry node, its Model node, and its material slots in order."""
    geos = [n for n in objects if n[0] == "Geometry" and _child(n, "PolygonVertexIndex") is not None]
    if not geos:
        raise ValueError("This .fbx file contains no mesh.")
    geo = max(geos, key=lambda n: len(_child(n, "PolygonVertexIndex")[1][0]))
    geo_id = geo[1][0]
    models = {n[1][0]: n for n in objects if n[0] == "Model"}
    materials = {n[1][0]: n for n in objects if n[0] == "Material"}
    model_id = next((c[1][2] for c in conns if c[0] == "C" and c[1][0] == "OO" and c[1][1] == geo_id and c[1][2] in models), None)
    slots = [c[1][1] for c in conns if c[0] == "C" and c[1][0] == "OO" and c[1][2] == model_id and c[1][1] in materials]
    return geo, models, model_id, slots, materials


# Rotation matrix from FBX Euler angles (X, then Y, then Z). The order_code argument is accepted
# but never used: only the default order is implemented.
def _euler_matrix(deg, order_code=0):
    """Rotation matrix from FBX Euler angles (default order XYZ: applied X first, then Y, then Z)."""
    rx, ry, rz = np.radians(deg)
    cx, sx, cy, sy, cz, sz = np.cos(rx), np.sin(rx), np.cos(ry), np.sin(ry), np.cos(rz), np.sin(rz)
    mx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    my = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    mz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return mz @ my @ mx


# 4x4 matrix that places the mesh in the world: its own transform, then each parent's.
def _world_matrix(model_id, models, conns) -> np.ndarray:
    """4x4 matrix placing the mesh in the world: its own transform, then each parent's."""
    parent = {c[1][1]: c[1][2] for c in conns if c[0] == "C" and c[1][0] == "OO" and c[1][1] in models and c[1][2] in models}
    chain, cur = [], model_id
    while cur in models and cur not in chain:
        chain.append(cur)
        cur = parent.get(cur)
    world = np.eye(4)
    for mid in chain:                                    # mesh first, then parents (outermost last)
        pr = _props70(models[mid])
        t = np.array(pr.get("Lcl Translation", [0, 0, 0])[:3], float)
        r = np.array(pr.get("Lcl Rotation", [0, 0, 0])[:3], float)
        s = np.array(pr.get("Lcl Scaling", [1, 1, 1])[:3], float)
        pre = np.array(pr.get("PreRotation", [0, 0, 0])[:3], float)
        local = np.eye(4)
        local[:3, :3] = _euler_matrix(pre) @ _euler_matrix(r) @ np.diag(s)
        local[:3, 3] = t
        world = local @ world
    return world


# Count polygons/materials without converting (cheap check used to decide whether the .fbx is
# more complete).
def summarise(path: str) -> FbxSummary:
    """Polygon / material counts, without converting anything."""
    _top, objects, conns, _ = _load(path)
    geo, _models, _mid, slots, _mats = _geometry_parts(objects, conns)
    pvi = _child(geo, "PolygonVertexIndex")[1][0]
    verts = _child(geo, "Vertices")[1][0]
    polys = int((pvi < 0).sum())
    return FbxSummary(len(verts) // 3, polys, len(set(_poly_materials(geo, polys).tolist())))


# Material slot of every polygon (by mapping type: all the same, or by polygon).
def _poly_materials(geo, n_polys: int) -> np.ndarray:
    lem = _child(geo, "LayerElementMaterial")
    if lem is None:
        return np.zeros(n_polys, dtype=np.int64)
    mapping = _child(lem, "MappingInformationType")
    idx = _child(lem, "Materials")
    if idx is None or mapping is None:
        return np.zeros(n_polys, dtype=np.int64)
    arr = np.asarray(idx[1][0], dtype=np.int64)
    if mapping[1][0] == "AllSame" or len(arr) == 1:
        return np.full(n_polys, int(arr[0]), dtype=np.int64)
    return arr[:n_polys]


# ---------------------------------------------------------------------------- converting
# Read one Material node: diffuse colour and opacity.
def _material(node) -> FbxMaterial:
    pr = _props70(node)
    m = FbxMaterial(str(node[1][1]).split("\x00")[0])
    if "DiffuseColor" in pr:
        m.kd = tuple(float(v) for v in pr["DiffuseColor"][:3])
    if "Opacity" in pr:
        m.opacity = float(pr["Opacity"][0])
    elif "TransparencyFactor" in pr:
        m.opacity = 1.0 - float(pr["TransparencyFactor"][0])
    return m


# Make a name safe to use as a file name.
def _safe_name(name: str) -> str:
    return "".join(c if (c.isalnum() or c in "._-") else "_" for c in name) or "material"


# Write <name>_from_fbx.obj and .mtl. Steps: load -> find mesh -> apply world transform and unit
# scale -> triangulate/index faces ->
# resolve materials and textures -> write v / vt / usemtl / f lines. An existing result for the
# same .fbx is reused.
def convert_fbx_to_obj(fbx_path: str, out_dir: str) -> ConvertResult:
    """Write <out_dir>/<name>_from_fbx.obj and .mtl. An existing result for the same .fbx is reused."""
    st = os.stat(fbx_path)
    tag = hashlib.sha1(f"{os.path.abspath(fbx_path)}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:8]
    stem = "".join(c if (c.isalnum() or c in "._- ") else "_" for c in os.path.splitext(os.path.basename(fbx_path))[0]).strip() or "model"
    folder = os.path.join(out_dir, f"{stem}_{tag}")
    obj_path, mtl_path = os.path.join(folder, f"{stem}_from_fbx.obj"), os.path.join(folder, f"{stem}_from_fbx.mtl")

    top, objects, conns, settings = _load(fbx_path)
    geo, models, model_id, slots, materials = _geometry_parts(objects, conns)
    pvi = _child(geo, "PolygonVertexIndex")[1][0].astype(np.int64)
    verts = _child(geo, "Vertices")[1][0].reshape(-1, 3).astype(np.float64)
    ends = np.flatnonzero(pvi < 0)
    n_polys = len(ends)
    starts = np.concatenate([[0], ends[:-1] + 1])
    corner = np.where(pvi < 0, ~pvi, pvi)                    # vertex index of every polygon corner
    poly_mat = _poly_materials(geo, n_polys)

    if os.path.exists(obj_path) and os.path.exists(mtl_path):                 # converted before: reuse
        return ConvertResult(obj_path, mtl_path, len(verts), n_polys, len(set(poly_mat.tolist())), True)

    # ---- place the mesh: its own transform + parents, units to metres, Y up
    world = _world_matrix(model_id, models, conns) if model_id else np.eye(4)
    pts = verts @ world[:3, :3].T + world[:3, 3]
    unit = float(settings.get("UnitScaleFactor", [1.0])[0])                   # 1 = centimetre, 100 = metre
    pts *= unit / 100.0
    up = int(settings.get("UpAxis", [1])[0])
    if up == 2:                                                               # Z up -> Y up
        pts = np.c_[pts[:, 0], pts[:, 2], -pts[:, 1]]

    # ---- materials in use
    used_slots = sorted(set(poly_mat.tolist()))
    mats, names = {}, {}
    for slot in used_slots:
        node = materials.get(slots[slot]) if 0 <= slot < len(slots) else None
        m = _material(node) if node is not None else FbxMaterial(f"material_{slot}")
        base = _safe_name(m.name)
        name, k = base, 2
        while name in names.values():
            name, k = f"{base}_{k}", k + 1
        mats[slot], names[slot] = m, name

    # ---- texture coordinates, only if a used material has a texture
    tex_conn = {c[1][2]: c[1][1] for c in conns if c[0] == "C" and c[1][0] == "OP" and "Diffuse" in str(c[1][3])}
    textures = {n[1][0]: n for n in objects if n[0] == "Texture"}
    # NOTE: 'videos' is built but never used afterwards (harmless leftover).
    videos = {n[1][0]: n for n in objects if n[0] == "Video"}
    for slot, m in mats.items():
        tid = tex_conn.get(slots[slot]) if 0 <= slot < len(slots) else None
        if tid in textures:
            fn = _child(textures[tid], "RelativeFilename") or _child(textures[tid], "FileName")
            if fn and fn[1]:
                m.texture = os.path.basename(str(fn[1][0]).replace("\\", "/"))
    want_uv = any(m.texture for m in mats.values())
    uv_vals = uv_index = None
    if want_uv:
        lay = _child(geo, "LayerElementUV")
        if lay is not None:
            uvs, idx = _child(lay, "UV"), _child(lay, "UVIndex")
            kind = _child(lay, "MappingInformationType")
            if uvs is not None:
                uv_vals = np.asarray(uvs[1][0], float).reshape(-1, 2)
                if kind is not None and kind[1][0] == "ByVertice":
                    uv_index = corner
                else:
                    uv_index = np.asarray(idx[1][0], np.int64) if idx is not None else np.arange(len(pvi))

    # ---- write (never into a half-written file: temp name, then rename)
    os.makedirs(folder, exist_ok=True)
    tmp_obj = obj_path + ".part"
    with open(tmp_obj, "w", newline="\n") as fh:
        fh.write(f"# converted from {os.path.basename(fbx_path)} (every polygon and material of the .fbx)\n")
        fh.write(f"mtllib {os.path.basename(mtl_path)}\no {stem}\n")
        np.savetxt(fh, pts, fmt="v %.6f %.6f %.6f")
        if uv_vals is not None:
            np.savetxt(fh, uv_vals, fmt="vt %.6f %.6f")
        order = np.argsort(poly_mat, kind="stable")                           # polygons grouped by material
        current = None
        for pi in order:
            slot = int(poly_mat[pi])
            if slot != current:
                fh.write(f"usemtl {names[slot]}\n")
                current = slot
            a, b = starts[pi], ends[pi] + 1
            if uv_vals is not None and mats[slot].texture:
                fh.write("f " + " ".join(f"{corner[k] + 1}/{uv_index[k] + 1}" for k in range(a, b)) + "\n")
            else:
                fh.write("f " + " ".join(str(corner[k] + 1) for k in range(a, b)) + "\n")
    os.replace(tmp_obj, obj_path)

    src_dir = os.path.dirname(os.path.abspath(fbx_path))
    lines = ["# generated from the materials in the .fbx file", ""]
    for slot in used_slots:
        m = mats[slot]
        lines.append(f"newmtl {names[slot]}")
        if m.kd:
            lines.append("Kd {:.6f} {:.6f} {:.6f}".format(*m.kd))
        if m.opacity < 0.999:
            lines.append(f"d {m.opacity:.6f}")
        if m.texture:
            from core.materials import FileFinder
            found = FileFinder(src_dir).find(m.texture)
            if found:
                shutil.copy2(found, os.path.join(folder, os.path.basename(found)))
            lines.append(f"map_Kd {os.path.basename(m.texture)}")
        lines.append("")
    with open(mtl_path, "w", newline="\n") as fh:
        fh.write("\n".join(lines))
    return ConvertResult(obj_path, mtl_path, len(verts), n_polys, len(used_slots), False)


# If an .fbx beside the .obj holds clearly more polygons, return (path, summary) so the app can
# offer 'Use the complete .fbx model'.
def better_fbx(obj_path: str, obj_faces: int):
    """If an .fbx beside the .obj holds clearly more polygons, return (fbx_path, FbxSummary), else None.

    Some downloads ship an incomplete .obj (polygons and materials dropped) next to a complete .fbx.
    """
    from core.materials import FileFinder, used_material_names
    fbx = FileFinder(os.path.dirname(os.path.abspath(obj_path))).find_fbx(obj_path, used_material_names(obj_path))
    if not fbx:
        return None
    try:
        info = summarise(fbx)
    except (ValueError, OSError):
        return None
    return (fbx, info) if info.polygons > obj_faces * 1.15 else None
