"""TEST HELPER (not part of the application): makes a deliberately modified copy of a model.

The application no longer has a 'Simulate tampering' tool. The automated tests still use this to prove that
Verify integrity catches a moved vertex or a deleted face."""
import random

MODES = ("random", "first", "faces")


def create_tampered_copy(src: str, dst: str, count: int, amplitude: float, mode: str = "random") -> int:
    """Modify a copy of `src`. Returns how many items were changed.

    random : move `count` random vertices by up to `amplitude` on each axis
    first  : move the first `count` vertices (where the old prototype hid its signature)
    faces  : delete `count` random faces (every vertex stays where it is)
    """
    if mode not in MODES:
        raise ValueError(f"Unknown tamper mode: {mode}")
    rng = random.Random()
    with open(src, "r", newline="") as fh:
        lines = fh.readlines()

    if mode == "faces":
        fidx = [i for i, l in enumerate(lines) if l.startswith("f ")]
        drop = set(rng.sample(fidx, min(count, len(fidx))))
        with open(dst, "w", newline="") as fh:
            fh.writelines(l for i, l in enumerate(lines) if i not in drop)
        return len(drop)

    vidx = [i for i, l in enumerate(lines) if l.startswith("v ")]
    chosen = vidx[:count] if mode == "first" else rng.sample(vidx, min(count, len(vidx)))
    for i in chosen:
        body = lines[i].rstrip("\r\n")
        ending = lines[i][len(body):]
        p = body.split()
        x, y, z = (float(p[1]) + rng.uniform(-amplitude, amplitude),
                   float(p[2]) + rng.uniform(-amplitude, amplitude),
                   float(p[3]) + rng.uniform(-amplitude, amplitude))
        lines[i] = " ".join(["v", f"{x:.6f}", f"{y:.6f}", f"{z:.6f}"] + p[4:]) + ending
    with open(dst, "w", newline="") as fh:
        fh.writelines(lines)
    return len(chosen)
