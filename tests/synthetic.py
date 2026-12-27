"""Builds test OBJ models (a UV sphere with normals and CRLF line ends).

colour=None        plain geometry
colour="vertex"    'v x y z r g b' vertex colours
colour="material"  .mtl file with three coloured materials (red / green / blue bands)
colour="texture"   .mtl file + texture image + 'vt' coordinates
"""
import math
import os


def make_sphere_obj(path: str, rings: int = 120, segments: int = 160, radius: float = 2.5,
                    colour: str | None = None) -> int:
    folder = os.path.dirname(os.path.abspath(path))
    stem = os.path.splitext(os.path.basename(path))[0]
    verts = []
    for i in range(rings + 1):
        phi = math.pi * i / rings
        for j in range(segments):
            theta = 2 * math.pi * j / segments
            verts.append((radius * math.sin(phi) * math.cos(theta),
                          radius * math.cos(phi),
                          radius * math.sin(phi) * math.sin(theta)))

    if colour in ("material", "texture"):
        with open(os.path.join(folder, stem + ".mtl"), "w", newline="") as fh:
            if colour == "material":
                for name, kd in (("red", "0.9 0.1 0.1"), ("green", "0.1 0.8 0.2"), ("blue", "0.1 0.3 0.9")):
                    fh.write(f"newmtl {name}\r\nKd {kd}\r\nKa 0 0 0\r\n\r\n")
            else:
                fh.write("newmtl skin\r\nKd 1 1 1\r\nmap_Kd texture.png\r\n")
        if colour == "texture":
            _make_texture(os.path.join(folder, "texture.png"))

    with open(path, "w", newline="") as fh:
        fh.write("# synthetic sphere\r\n")
        if colour in ("material", "texture"):
            fh.write(f"mtllib {stem}.mtl\r\n")
        for n, (x, y, z) in enumerate(verts):
            line = f"v {x:.7f} {y:.7f} {z:.7f}"
            if colour == "vertex":
                i = n // segments
                line += f" {i / rings:.3f} {1 - i / rings:.3f} {(n % segments) / segments:.3f}"
            fh.write(line + "\r\n")
        if colour == "texture":
            for i in range(rings + 1):
                for j in range(segments + 1):
                    fh.write(f"vt {j / segments:.5f} {1 - i / rings:.5f}\r\n")
        fh.write("vn 0 1 0\r\n")
        current = None
        for i in range(rings):
            if colour == "material":
                band = ("red", "green", "blue")[min(2, 3 * i // rings)]
                if band != current:
                    fh.write(f"usemtl {band}\r\n")
                    current = band
            elif colour == "texture" and current is None:
                fh.write("usemtl skin\r\n")
                current = "skin"
            for j in range(segments):
                a = i * segments + j
                b = i * segments + (j + 1) % segments
                c, d = a + segments, b + segments
                if colour == "texture":
                    ta, tb = i * (segments + 1) + j, i * (segments + 1) + j + 1
                    tc, td = ta + segments + 1, tb + segments + 1
                    fh.write(f"f {a+1}/{ta+1}/1 {c+1}/{tc+1}/1 {b+1}/{tb+1}/1\r\n"
                             f"f {b+1}/{tb+1}/1 {c+1}/{tc+1}/1 {d+1}/{td+1}/1\r\n")
                else:
                    fh.write(f"f {a+1}//1 {c+1}//1 {b+1}//1\r\nf {b+1}//1 {c+1}//1 {d+1}//1\r\n")
    return len(verts)


def _make_texture(path: str, size: int = 256):
    """Checkerboard with a colour gradient, so a correctly mapped texture is obvious on screen."""
    import numpy as np
    from PIL import Image
    y, x = np.mgrid[0:size, 0:size]
    check = ((x // 32 + y // 32) % 2).astype(float)
    img = np.stack([x / size, y / size, 1 - x / size], axis=-1) * (0.45 + 0.55 * check[..., None])
    Image.fromarray((img * 255).astype("uint8")).save(path)


def make_messy_model(folder: str, problem: str) -> str:
    """A textured model laid out the way real downloads often are. Returns the .obj path.

    problem = "ok" | "subfolder" | "caps" | "wrong_mtl_name" | "tga" | "no_mtl" | "no_texture" | "glass"
    """
    import shutil
    from PIL import Image
    os.makedirs(folder, exist_ok=True)
    obj = os.path.join(folder, "Mercedes+Benz+GLS+580.obj")
    make_sphere_obj(obj, 30, 40, colour="texture")
    stem = os.path.join(folder, "Mercedes+Benz+GLS+580")
    mtl = stem + ".mtl"
    shutil.move(os.path.join(folder, "Mercedes+Benz+GLS+580.mtl"), mtl) if os.path.exists(os.path.join(folder, "Mercedes+Benz+GLS+580.mtl")) else None
    tex = os.path.join(folder, "texture.png")
    if problem == "subfolder":
        os.makedirs(os.path.join(folder, "textures"))
        shutil.move(tex, os.path.join(folder, "textures", "texture.png"))
    elif problem == "caps":
        os.rename(mtl, os.path.join(folder, "MERCEDES+BENZ+GLS+580.MTL"))
        os.rename(tex, os.path.join(folder, "TEXTURE.PNG"))
    elif problem == "wrong_mtl_name":
        text = open(obj).read().replace("mtllib Mercedes+Benz+GLS+580.mtl", "mtllib Mercedes Benz GLS 580.mtl")
        with open(obj, "w", newline="") as fh:
            fh.write(text)
    elif problem == "tga":
        Image.open(tex).save(os.path.join(folder, "texture.tga"))
        os.remove(tex)
        text = open(mtl).read().replace("texture.png", "texture.tga")
        with open(mtl, "w") as fh:
            fh.write(text)
    elif problem == "no_mtl":
        os.remove(mtl)
        os.remove(tex)
    elif problem == "no_texture":
        os.remove(tex)
    elif problem == "glass":
        with open(mtl, "w") as fh:
            fh.write("newmtl skin\r\nKd 0.2 0.3 0.4\r\nd 0.35\r\n")
    return obj
