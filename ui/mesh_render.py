# ================================================================================================
# FILE: ui/mesh_render.py
# PURPOSE: turn the colour information of a MeshData (vertex colours, material colours,
# textures, transparency) into PyVista objects the viewer can draw.
# Results are cached on the mesh so redrawing is fast.
# ================================================================================================
"""Turns the colour information of a MeshData into pyvista objects the viewer can draw.

colour_items(mesh) returns a list of (polydata, add_mesh keyword arguments), or None when the
model carries no colour data (the viewer then draws it in the default solid colour).

Four kinds of colour data are supported:
  * per-vertex colours  -> one colour per point
  * material colours    -> one colour per face (Kd from the .mtl file)
  * see-through parts   -> glass etc. ('d' in the .mtl) is drawn with that opacity
  * textures            -> image mapped with the 'vt' coordinates. A texture needs the points to
                           be split along the texture seams, so these parts are built as separate
                           pieces that still use the smooth normals of the original mesh.
Geometry and vertex order of the MeshData are never changed.
"""
from __future__ import annotations

import warnings

import numpy as np
import pyvista as pv

from core.mesh_loader import MeshData

GREY = (200, 200, 200)


# Welded triangle mesh with one point per OBJ vertex (same order as the file). Cached on the
# mesh.
def geometry(mesh: MeshData) -> pv.PolyData:
    """Welded triangle mesh (one point per OBJ vertex, same order as the file). Cached."""
    if mesh._polydata is None:
        faces = np.hstack([np.full((len(mesh.faces), 1), 3, dtype=np.int64), mesh.faces]).ravel()
        mesh._polydata = pv.PolyData(mesh.vertices, faces)
    return mesh._polydata


# The list of drawable coloured parts for a mesh, or None if the file has no colours. Cached.
def colour_items(mesh: MeshData):
    if not mesh.has_colour:
        return None
    if "colour_items" not in mesh._cache:
        mesh._cache["colour_items"] = _build(mesh)
    return mesh._cache["colour_items"]


# ------------------------------------------------------------------------------------
# Build the parts: per-vertex colours, or per-triangle material colours grouped by opacity (so
# glass is see-through), plus textured parts.
def _build(mesh: MeshData):
    geo = geometry(mesh)

    if mesh.vertex_colors is not None:                              # per-vertex colours
        pd = geo.copy(deep=False)
        pd.point_data["RGB"] = mesh.vertex_colors
        return [(pd, dict(scalars="RGB", rgb=True))]

    mats = mesh.materials
    fm = mesh.face_material
    table = np.array([_rgb255(m.kd) for m in mats] + [GREY], dtype=np.uint8)
    cell_rgb = table[np.where(fm >= 0, fm, len(mats))]              # (M, 3) colour of every triangle
    opacity = np.array([m.opacity for m in mats] + [1.0])[np.where(fm >= 0, fm, len(mats))]
    bucket = np.round(opacity * 20) / 20                            # group see-through parts by opacity

    items = []
    textured = np.zeros(len(fm), dtype=bool)
    if mesh.uvs is not None and mesh.face_uv is not None:
        has_uv = (mesh.face_uv >= 0).all(axis=1)
        for mi, m in enumerate(mats):
            tex = _texture(mesh, m.texture) if m.texture else None
            sel = np.flatnonzero((fm == mi) & has_uv)
            if tex is None or sel.size == 0:
                continue
            textured[sel] = True
            pd, kw = _textured_part(mesh, sel, tex)
            if m.opacity < 1.0:
                kw["opacity"] = m.opacity
            items.append((pd, kw))

    rest = ~textured
    if rest.any():
        pd_all = geo.copy(deep=False)
        pd_all.cell_data["RGB"] = cell_rgb
        for b in np.unique(bucket[rest]):                           # solid first, then each see-through level
            sel = np.flatnonzero(rest & (bucket == b))
            if sel.size == len(fm):
                pd = pd_all
            else:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")             # pyvista version differences in extract_surface()
                    pd = pd_all.extract_cells(sel).extract_surface()
            kw = dict(scalars="RGB", rgb=True)
            if b < 0.99:
                kw["opacity"] = float(b)
            items.append((pd, kw))
    return items


# Convert a 0..1 colour to 0..255 (grey if missing).
def _rgb255(kd):
    if kd is None:
        return GREY
    return tuple(int(round(min(max(c, 0.0), 1.0) * 255)) for c in kd)


# Turn a loaded texture image into a PyVista texture (cached). If it cannot be drawn, None is
# returned and the material colour is shown instead.
def _texture(mesh: MeshData, path: str):
    cache = mesh._cache.setdefault("textures", {})
    if path not in cache:
        img = mesh.texture_images.get(path)
        try:
            cache[path] = pv.Texture(img) if img is not None else None
        except Exception:                                           # not drawable -> show the Kd colour instead
            cache[path] = None
    return cache[path]


# Build the triangles that use one texture: points split per triangle corner, texture
# coordinates (UV) and smooth normals for shading.
def _textured_part(mesh: MeshData, sel: np.ndarray, tex):
    tris = mesh.faces[sel]                                          # (T, 3) indices into mesh.vertices
    t = len(tris)
    pts = mesh.vertices[tris].reshape(-1, 3)                        # points split per triangle corner
    uv = mesh.uvs[mesh.face_uv[sel]].reshape(-1, 2)
    cells = np.hstack([np.full((t, 1), 3, dtype=np.int64),
                       np.arange(3 * t, dtype=np.int64).reshape(-1, 3)]).ravel()
    pd = pv.PolyData(pts, cells)
    try:
        pd.active_texture_coordinates = uv
    except AttributeError:                                          # older pyvista
        pd.active_t_coords = uv

    if "normals" not in mesh._cache:                                # smooth normals of the welded mesh
        mesh._cache["normals"] = np.asarray(
            geometry(mesh).compute_normals(cell_normals=False, point_normals=True,
                                           split_vertices=False, auto_orient_normals=False,
                                           consistent_normals=False).point_data["Normals"])
    pd.point_data["Normals"] = mesh._cache["normals"][tris].reshape(-1, 3)
    try:
        pd.point_data.active_normals_name = "Normals"
    except AttributeError:                                          # older pyvista
        pd.GetPointData().SetNormals(pd.GetPointData().GetArray("Normals"))
    return pd, dict(texture=tex, smooth_shading=False, interpolate_before_map=True)
