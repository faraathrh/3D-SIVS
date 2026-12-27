# ================================================================================================
# FILE: core/package.py
# PURPOSE: what files the system accepts, and unpacking a model delivered as a .zip package.
# Supported: .obj, .fbx (converted), .mtl, texture images, .zip. Zips are unpacked into
# workspace/<name>_<id>/.
# Security: junk files are ignored, paths that try to escape the folder ('..') are refused, and
# nothing is ever overwritten.
# ================================================================================================
"""What the system can read, and opening a model that arrives as a .zip package.

SUPPORTED INPUT
  model            .obj                                              (the geometry), or
                   .fbx                                              (converted to .obj + .mtl when opened)
  materials        .mtl                                              (colours; sits next to the .obj)
  texture images   .png .jpg .jpeg .bmp .tga .tif .tiff .webp .dds  (referenced by the .mtl)
  colour fallback  .fbx beside an .obj                               (colours if there is no .mtl; also offered
                                                                     as the complete model if the .obj is cut down)
  package          .zip containing the files above (folders inside the zip are fine)

NOT READ: .blend .max .3ds .dae .glb/.gltf .stl .ply ...  (export them to .obj + .mtl first)

A .zip is unpacked into  <project>/workspace/<zip name>_<id>/  and the .obj inside is opened.
Unpacking never overwrites an existing file and ignores junk (the __MACOSX folder, '._' files).
"""
from __future__ import annotations

import hashlib
import os
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

MODEL_EXTS = (".obj",)
FBX_EXTS = (".fbx",)
PACKAGE_EXTS = (".zip",)
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".tga", ".tif", ".tiff", ".webp", ".dds")

SUPPORT_TEXT = (
    "The system reads:\n"
    "  • .obj  - the 3D model\n"
    "  • .fbx  - also a model: it is converted to .obj + .mtl when opened. Next to an .obj it is used for colours\n"
    "            and offered as the complete model if the .obj has been cut down\n"
    "  • .mtl  - its materials / colours, in the same folder\n"
    "  • texture images (png, jpg, jpeg, bmp, tga, tif, webp, dds) that the .mtl refers to\n"
    "  • .zip  - a package containing the files above\n"
    "Other formats (.blend, .max, .3ds, .dae, .glb, .stl ...) must be exported to .obj + .mtl first."
)

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT / "workspace"

# Safety limits against zip bombs: at most 20,000 files and 4 GB.
MAX_FILES = 20000
MAX_BYTES = 4 * 1024 ** 3


# What was found after unpacking: the folder, the .obj files and .fbx files found, how many
# files were written and which names were skipped.
@dataclass
class PackageInfo:
    folder: str                     # where the package was unpacked
    objs: list                      # full paths of the .obj files found, largest first
    fbxs: list                      # full paths of the .fbx files found, largest first
    extracted: int                  # files written now
    skipped: list                   # names ignored (junk or unsafe)


# True for operating-system clutter (__MACOSX, '._' files, .DS_Store, Thumbs.db).
def is_junk(name: str) -> bool:
    parts = name.replace("\\", "/").split("/")
    base = parts[-1]
    return ("__MACOSX" in parts or base.startswith("._") or base in (".DS_Store", "Thumbs.db", "desktop.ini")
            or base == "")


# Reject absolute paths, drive letters and '..' so a malicious zip cannot write outside the
# workspace (zip-slip protection).
def _safe_name(name: str) -> bool:
    n = name.replace("\\", "/")
    return not (n.startswith("/") or re.match(r"^[A-Za-z]:", n) or ".." in n.split("/"))


# All real .obj files under a folder, largest first.
def find_objs(folder: str) -> list:
    """All real .obj files under a folder, largest first (ignores junk files)."""
    found = []
    for root, _dirs, files in os.walk(folder):
        for f in files:
            full = os.path.join(root, f)
            if f.lower().endswith(MODEL_EXTS) and not is_junk(os.path.relpath(full, folder)):
                found.append(full)
    return sorted(found, key=lambda p: os.path.getsize(p), reverse=True)


# All real .fbx files under a folder, largest first.
def find_fbxs(folder: str) -> list:
    found = []
    for root, _dirs, files in os.walk(folder):
        for f in files:
            full = os.path.join(root, f)
            if f.lower().endswith(FBX_EXTS) and not is_junk(os.path.relpath(full, folder)):
                found.append(full)
    return sorted(found, key=lambda p: os.path.getsize(p), reverse=True)


# Unpack a zip into workspace/<zip name>_<id>/ (same zip -> same folder, reused). Checks size
# limits, skips junk and unsafe paths,
# writes to a '.part' file first so an interrupted unpack never leaves half a file, and never
# overwrites an existing file.
def extract_package(zip_path: str, workspace: str | os.PathLike = WORKSPACE) -> PackageInfo:
    """Unpack a model package. Raises ValueError with a plain-language reason if it cannot be used."""
    if not zipfile.is_zipfile(zip_path):
        raise ValueError("This is not a valid .zip file.")
    st = os.stat(zip_path)
    # Short id from the zip's path, size and date: the same zip always maps to the same
    # folder.
    tag = hashlib.sha1(f"{os.path.abspath(zip_path)}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:8]
    stem = re.sub(r"[^\w.\- ]+", "_", os.path.splitext(os.path.basename(zip_path))[0]).strip() or "package"
    folder = os.path.join(str(workspace), f"{stem}_{tag}")        # same zip -> same folder, reused

    extracted, skipped = 0, []
    with zipfile.ZipFile(zip_path) as zf:
        members = [i for i in zf.infolist() if not i.is_dir()]
        if len(members) > MAX_FILES or sum(i.file_size for i in members) > MAX_BYTES:
            raise ValueError("This package is too large to open (more than 20,000 files or 4 GB).")
        os.makedirs(folder, exist_ok=True)
        root = os.path.realpath(folder)
        for info in members:
            name = info.filename
            if is_junk(name):
                skipped.append(name)
                continue
            if not _safe_name(name):
                skipped.append(name + "  (unsafe path)")
                continue
            target = os.path.realpath(os.path.join(folder, *name.replace("\\", "/").split("/")))
            if not target.startswith(root + os.sep):
                skipped.append(name + "  (unsafe path)")
                continue
            if os.path.exists(target):
                continue                                           # already unpacked (or edited by the user): never overwrite
            os.makedirs(os.path.dirname(target), exist_ok=True)
            part = target + ".part"                                # write under a temporary name, so an interrupted
            with zf.open(info) as src, open(part, "wb") as dst:    # unpack never leaves a half-written file behind
                while chunk := src.read(1 << 20):
                    dst.write(chunk)
            os.replace(part, target)
            extracted += 1

    objs, fbxs = find_objs(folder), find_fbxs(folder)
    if not objs and not fbxs:
        raise ValueError("No .obj or .fbx model was found inside the zip.\n\n" + SUPPORT_TEXT)
    return PackageInfo(folder, objs, fbxs, extracted, skipped)


# Copy texture images (a folder keeps its folder name, single files go straight in) next to the
# model. Never overwrites. Used by 'Add texture folder / files'.
def copy_textures(sources: list, dest_dir: str) -> tuple:
    """Copy texture images into a model's folder. Never overwrites. Returns (copied, already_there).

    A source that is a FOLDER is copied with its structure under  <dest_dir>/<folder name>/...
    (so a folder called 'Texture' becomes  <model folder>/Texture/..., which is what the .mtl asks for).
    A source that is a FILE is copied straight into <dest_dir>.
    """
    import shutil
    copied = already = 0
    for src in sources:
        src = os.path.abspath(src)
        if os.path.isdir(src):
            base = os.path.basename(src.rstrip(os.sep))
            for root, _dirs, files in os.walk(src):
                for f in files:
                    if not f.lower().endswith(IMAGE_EXTS) or is_junk(f):
                        continue
                    target = os.path.join(dest_dir, base, os.path.relpath(os.path.join(root, f), src))
                    if os.path.exists(target):
                        already += 1
                        continue
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    shutil.copy2(os.path.join(root, f), target)
                    copied += 1
        elif src.lower().endswith(IMAGE_EXTS):
            target = os.path.join(dest_dir, os.path.basename(src))
            if os.path.exists(target):
                already += 1
            else:
                shutil.copy2(src, target)
                copied += 1
    return copied, already
