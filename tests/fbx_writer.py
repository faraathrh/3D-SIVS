"""Writes tiny FBX files (binary and ASCII) containing only materials, to test the .fbx colour fallback."""
import struct


def _prop(p):
    if isinstance(p, str):
        raw = p.encode("latin-1")
        return b"S" + struct.pack("<I", len(raw)) + raw
    if isinstance(p, int):
        return b"L" + struct.pack("<q", p)
    return b"D" + struct.pack("<d", float(p))


def _node(name, props, children, offset):
    pb = b"".join(_prop(p) for p in props)
    head = 13 + len(name)
    body, pos = b"", offset + head + len(pb)
    for child in children:
        b = _node(*child, pos)
        body += b
        pos += len(b)
    if children:
        body += b"\0" * 13
    end = offset + head + len(pb) + len(body)
    return struct.pack("<III", end, len(props), len(pb)) + bytes([len(name)]) + name.encode() + pb + body


def write_binary_fbx(path, materials, texture_on=None):
    """materials = {name: (r, g, b, opacity)}.  texture_on = (material name, 'image.png') adds a texture link."""
    objs, conns, mid = [], [], 1000
    ids = {}
    for name, (r, g, b, op) in materials.items():
        mid += 1
        ids[name] = mid
        p70 = [("P", ["DiffuseColor", "Color", "", "A", r, g, b], []),
               ("P", ["Opacity", "double", "Number", "", op], [])]
        objs.append(("Material", [mid, name + "\x00\x01Material", ""], [("Properties70", [], p70)]))
    if texture_on:
        objs.append(("Texture", [5000, "tex\x00\x01Texture", ""], [("FileName", ["C:\\x\\" + texture_on[1]], []),
                                                                  ("RelativeFilename", ["model\\" + texture_on[1]], [])]))
        conns.append(("C", ["OP", 5000, ids[texture_on[0]], "DiffuseColor"], []))
    top = [("Objects", [], objs), ("Connections", [], conns)]
    data = b"Kaydara FBX Binary  \x00\x1a\x00" + struct.pack("<I", 7400)
    for n in top:
        data += _node(*n, len(data))
    data += b"\0" * 13 + b"\0" * 120                   # end marker + footer padding
    with open(path, "wb") as fh:
        fh.write(data)


def write_ascii_fbx(path, materials):
    lines = ["; FBX 7.4.0 project file", "Objects:  {"]
    for i, (name, (r, g, b, op)) in enumerate(materials.items()):
        lines += [f'\tMaterial: {2000 + i}, "Material::{name}", "" {{', "\t\tVersion: 102", '\t\tShadingModel: "phong"',
                  "\t\tProperties70:  {",
                  f'\t\t\tP: "DiffuseColor", "Color", "", "A",{r},{g},{b}',
                  f'\t\t\tP: "Opacity", "double", "Number", "",{op}', "\t\t}", "\t}"]
    lines.append("}")
    with open(path, "w") as fh:
        fh.write("\n".join(lines) + "\n")


# --------------------------------------------------------------------- a small FBX with real geometry
import zlib

import numpy as np


def _arr_prop(a, compress):
    kind = {"float64": b"d", "int32": b"i"}[str(a.dtype)]
    raw = a.tobytes()
    if compress:
        z = zlib.compress(raw)
        return kind + struct.pack("<III", a.size, 1, len(z)) + z
    return kind + struct.pack("<III", a.size, 0, len(raw)) + raw


_orig_prop = _prop


def _prop(p):                                              # noqa: F811  (adds array support to the writer above)
    if isinstance(p, tuple) and isinstance(p[0], np.ndarray):
        return _arr_prop(*p)
    return _orig_prop(p)


def write_mesh_fbx(path, vertices, polygons, poly_materials, materials, *, mesh_t=(0, 0, 0), mesh_s=1.0,
                   parent_r=(0, 0, 0), parent_s=1.0, unit=1.0, up=1, compress=False):
    """A binary .fbx with one mesh, its two-level transform (mesh -> parent), materials and global settings.

    polygons       list of vertex-index lists          poly_materials  one slot index per polygon
    materials      {name: (r, g, b, opacity)} in SLOT order
    """
    vtx = np.asarray(vertices, dtype="float64").ravel()
    pvi = []
    for poly in polygons:
        pvi += list(poly[:-1]) + [~poly[-1]]               # the last corner of a polygon is stored as ~index
    pvi = np.asarray(pvi, dtype="int32")
    slots = np.asarray(poly_materials, dtype="int32")
    geo_id, mesh_id, par_id, base = 11, 12, 13, 100
    p = lambda key, *v: ("P", [key, key, "", "A", *v], [])
    objs = [
        ("Geometry", [geo_id, "mesh\x00\x01Geometry", "Mesh"], [
            ("Vertices", [(vtx, compress)], []),
            ("PolygonVertexIndex", [(pvi, compress)], []),
            ("LayerElementMaterial", [0], [("MappingInformationType", ["ByPolygon"], []),
                                           ("ReferenceInformationType", ["IndexToDirect"], []),
                                           ("Materials", [(slots, compress)], [])])]),
        ("Model", [mesh_id, "cube\x00\x01Model", "Mesh"], [("Properties70", [], [
            p("Lcl Translation", *[float(x) for x in mesh_t]), p("Lcl Scaling", mesh_s, mesh_s, mesh_s)])]),
        ("Model", [par_id, "root\x00\x01Model", "Null"], [("Properties70", [], [
            p("Lcl Rotation", *[float(x) for x in parent_r]), p("Lcl Scaling", parent_s, parent_s, parent_s)])]),
    ]
    conns = [("C", ["OO", geo_id, mesh_id], []), ("C", ["OO", mesh_id, par_id], []), ("C", ["OO", par_id, 0], [])]
    for i, (name, (r, g, b, op)) in enumerate(materials.items()):
        objs.append(("Material", [base + i, name + "\x00\x01Material", ""], [("Properties70", [], [
            ("P", ["DiffuseColor", "Color", "", "A", r, g, b], []), ("P", ["Opacity", "double", "Number", "", op], [])])]))
        conns.append(("C", ["OO", base + i, mesh_id], []))
    settings = ("GlobalSettings", [], [("Properties70", [], [("P", ["UpAxis", "int", "Integer", "", up], []),
                                                              ("P", ["UnitScaleFactor", "double", "Number", "", float(unit)], [])])])
    data = b"Kaydara FBX Binary  \x00\x1a\x00" + struct.pack("<I", 7400)
    for n in (settings, ("Objects", [], objs), ("Connections", [], conns)):
        data += _node(*n, len(data))
    data += b"\0" * 13 + b"\0" * 120
    with open(path, "wb") as fh:
        fh.write(data)
