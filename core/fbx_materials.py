# ================================================================================================
# FILE: core/fbx_materials.py
# PURPOSE: read material colours from an .fbx. Many free-model sites ship .obj + .fbx + .blend
# but NO .mtl, so the .obj names
# its materials without saying their colours. This module reads colour, opacity and texture NAME
# from the .fbx.
# The .fbx geometry is ignored here; the .obj stays the model that is shown, embedded and
# verified. Binary and ASCII FBX supported.
# ================================================================================================
"""Reads material colours from an .fbx file.

Why: many free-model sites ship  model.obj + model.fbx + model.blend  but NO .mtl file. The .obj then
names its materials (usemtl Polar_White ...) without saying what colour they are, while the .fbx
stores the colours. If the .mtl is missing, the system reads the colours from a matching .fbx.

Only material colours, opacity and texture names are read. The geometry in the .fbx is ignored,
and the .obj stays the model that is displayed, embedded and verified.
Supports binary FBX (the usual kind) and ASCII FBX.
"""
from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass


# One material: name, diffuse colour (0..1), opacity and texture image name.
@dataclass
class FbxMaterial:
    name: str
    kd: tuple | None = None        # diffuse colour, 0..1
    opacity: float = 1.0
    texture: str | None = None     # image name, e.g. 'texture.png'


# ---------------------------------------------------------------------------- binary FBX
# Parse the binary FBX node tree (version-dependent 32/64-bit offsets). Properties can be
# numbers, strings or (optionally) compressed arrays.
def _read_binary(data: bytes, arrays: bool = False):
    version = struct.unpack_from("<I", data, 23)[0]
    wide = version >= 7500                              # 64-bit offsets from version 7.5
    head = 24 if wide else 12

    def node(pos):
        if wide:
            end, nprops, _ = struct.unpack_from("<QQQ", data, pos)
        else:
            end, nprops, _ = struct.unpack_from("<III", data, pos)
        pos += head
        nlen = data[pos]
        pos += 1
        if end == 0:
            return None, pos
        name = data[pos:pos + nlen].decode("latin-1")
        pos += nlen
        props = []
        for _ in range(nprops):
            t = chr(data[pos])
            pos += 1
            if t in "YCIFDL":
                fmt = {"Y": "<h", "C": "<?", "I": "<i", "F": "<f", "D": "<d", "L": "<q"}[t]
                props.append(struct.unpack_from(fmt, data, pos)[0])
                pos += struct.calcsize(fmt)
            elif t in "SR":
                n = struct.unpack_from("<I", data, pos)[0]
                pos += 4
                raw = data[pos:pos + n]
                pos += n
                props.append(raw.decode("latin-1") if t == "S" else raw)
            elif t in "fdilb":                          # arrays (vertices...): skipped unless `arrays` is set
                n, enc, clen = struct.unpack_from("<III", data, pos)
                pos += 12
                if arrays:
                    raw = data[pos:pos + clen]
                    if enc == 1:
                        raw = zlib.decompress(raw)
                    import numpy as np
                    props.append(np.frombuffer(raw, dtype={"f": "<f4", "d": "<f8", "i": "<i4", "l": "<i8", "b": "u1"}[t], count=n))
                else:
                    props.append(None)
                pos += clen
            else:
                raise ValueError("unknown FBX property type")
        children = []
        while pos < end:
            child, pos = node(pos)
            if child is None:
                break
            children.append(child)
        return (name, props, children), end

    pos, top = 27, []
    while pos + 13 <= len(data):
        n, pos = node(pos)
        if n is None:
            break
        top.append(n)
    return top


# Walk the parsed tree and collect every Material node into FbxMaterial objects.
def _from_binary(data: bytes) -> dict:
    top = _read_binary(data)
    objects = next((n[2] for n in top if n[0] == "Objects"), [])
    conns = next((n[2] for n in top if n[0] == "Connections"), [])
    materials, textures = {}, {}                        # id -> ...
    for n in objects:
        if n[0] == "Material":
            m = FbxMaterial(str(n[1][1]).split("\x00")[0])
            transparency = None
            for ch in n[2]:
                if ch[0] != "Properties70":
                    continue
                for p in ch[2]:
                    if p[0] != "P" or len(p[1]) < 5:
                        continue
                    key, vals = p[1][0], p[1][4:]
                    if key == "DiffuseColor" and len(vals) >= 3:
                        m.kd = tuple(float(v) for v in vals[:3])
                    elif key == "Opacity":
                        m.opacity = float(vals[0])
                    elif key == "TransparencyFactor":
                        transparency = float(vals[0])
            if transparency is not None and m.opacity == 1.0:
                m.opacity = 1.0 - transparency
            materials[n[1][0]] = m
        elif n[0] == "Texture":
            for ch in n[2]:
                if ch[0] in ("RelativeFilename", "FileName") and ch[1]:
                    textures[n[1][0]] = str(ch[1][0]).replace("\\", "/").split("/")[-1]
                    break
    for c in conns:                                     # texture -> material on the DiffuseColor slot
        v = c[1]
        if c[0] == "C" and len(v) >= 4 and v[0] == "OP" and v[1] in textures and v[2] in materials \
                and "Diffuse" in str(v[3]):
            materials[v[2]].texture = textures[v[1]]
    return {m.name: m for m in materials.values()}


# ------------------------------------------------------------------------------ ASCII FBX
# Same for the ASCII variant of FBX, using text patterns.
def _from_ascii(text: str) -> dict:
    out = {}
    for m in re.finditer(r'Material:\s*\d+,\s*"Material::([^"]+)"[^{]*\{(.*?)\n\t\}', text, re.S):
        mat = FbxMaterial(m.group(1))
        body = m.group(2)
        d = re.search(r'P:\s*"DiffuseColor"[^\n]*?,\s*([-\d.eE+]+),\s*([-\d.eE+]+),\s*([-\d.eE+]+)', body)
        if d:
            mat.kd = tuple(float(x) for x in d.groups())
        o = re.search(r'P:\s*"Opacity"[^\n]*?,\s*([-\d.eE+]+)', body)
        if o:
            mat.opacity = float(o.group(1))
        out[mat.name] = mat
    return out


# Public function: name -> FbxMaterial for every material in the file. Raises ValueError if the
# file cannot be read.
def read_fbx_materials(path: str) -> dict:
    """name -> FbxMaterial for every material in the file. Raises ValueError if it cannot be read."""
    with open(path, "rb") as fh:
        data = fh.read()
    try:
        if data.startswith(b"Kaydara FBX Binary"):
            return _from_binary(data)
        return _from_ascii(data.decode("latin-1"))
    except (struct.error, IndexError, ValueError, KeyError) as exc:
        raise ValueError(f"could not read FBX materials: {exc}") from exc


# Produce standard .mtl text for the given material names (a texture is written only if its
# image was found).
def to_mtl_text(materials: dict, names: list) -> str:
    """A standard .mtl file for the given material names (textures only if their image was found)."""
    lines = ["# generated from the colours in the .fbx file", ""]
    for name in names:
        m = materials.get(name)
        if m is None:
            continue
        lines.append(f"newmtl {name}")
        if m.kd:
            lines.append("Kd {:.6f} {:.6f} {:.6f}".format(*m.kd))
        if m.opacity < 0.999:
            lines.append(f"d {m.opacity:.6f}")
        lines.append("")
    return "\n".join(lines)
