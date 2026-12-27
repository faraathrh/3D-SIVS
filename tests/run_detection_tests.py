"""Measured detection accuracy of integrity verification.

    python tests/run_detection_tests.py                     # generated sphere, 100 trials per test
    python tests/run_detection_tests.py model.obj --trials 30  # your model (slower: every trial re-reads the file)

For every trial the model is signed, saved, tampered with in a random place, re-opened and verified.
Two methods are scored on the SAME tampered files:
  previous prototype : compares the hidden bits with the signature that was embedded
                       (this is all the first prototype could see)
  current            : rebuilds the SHA-256 from the whole model and compares it
False-positive rate = clean (untampered) models that were wrongly reported TAMPERED.
Writes logs/detection_results.csv.
"""
import argparse
import csv
import os
import random
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.tamper_helpers import create_tampered_copy
from embedding.embed import EmbeddingModule
from extraction.extract import ExtractionModule
from tests.synthetic import make_sphere_obj
from verification.verify import VerificationModule



def shift_one_vertex(src, dst, delta, rng):
    """Add `delta` to the x coordinate of one random vertex."""
    with open(src, newline="") as fh:
        lines = fh.readlines()
    i = rng.choice([n for n, l in enumerate(lines) if l.startswith("v ")])
    body = lines[i].rstrip("\r\n")
    p = body.split()
    lines[i] = f"v {float(p[1]) + delta:.6f} {p[2]} {p[3]}" + "".join(" " + t for t in p[4:]) + lines[i][len(body):]
    with open(dst, "w", newline="") as fh:
        fh.writelines(lines)


def swap_face_corner(src, dst, rng):
    """Re-point one corner of one random face to another vertex."""
    with open(src, newline="") as fh:
        lines = fh.readlines()
    n_v = sum(l.startswith("v ") for l in lines)
    i = rng.choice([n for n, l in enumerate(lines) if l.startswith("f ")])
    body = lines[i].rstrip("\r\n")
    p = body.split()
    old = int(p[1].split("/")[0])
    new = (old + rng.randint(1, n_v - 1) - 1) % n_v + 1
    p[1] = str(new) + p[1][len(p[1].split("/")[0]):]
    lines[i] = " ".join(p) + lines[i][len(body):]
    with open(dst, "w", newline="") as fh:
        fh.writelines(lines)


def read_back(path, signed_hex):
    x = ExtractionModule()
    x.load_obj(path)
    x.extract_signature()
    old_detects = x.extracted_signature != signed_hex           # first prototype's only check
    v = VerificationModule()
    v.set_extracted_signature(x.extracted_signature)
    new_detects = not v.verify(x.geometry)[0]
    return old_detects, new_detects


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model", nargs="?")
    ap.add_argument("--trials", type=int, default=100)
    args = ap.parse_args()

    tmp = tempfile.TemporaryDirectory()
    src = args.model or os.path.join(tmp.name, "sphere.obj")
    if not args.model:
        make_sphere_obj(src, rings=60, segments=80)
    signed = os.path.join(tmp.name, "signed.obj")
    e = EmbeddingModule()
    for step in (lambda: e.load_obj(src), e.generate_signature, e.embed_signature,
                 lambda: e.save_embedded(signed)):
        ok, msg = step()
        if not ok:
            sys.exit(msg)
    n_v = len(e.original_vertices)
    diag = float(((e.original_vertices.max(0) - e.original_vertices.min(0)) ** 2).sum() ** 0.5)
    print(f"Model: {os.path.basename(src)} | {n_v:,} vertices | {args.trials} trials per test\n")

    rng = random.Random(2026)
    bad = os.path.join(tmp.name, "bad.obj")
    cases = [
        ("1 random vertex moved by 0.1 % of model size", lambda: shift_one_vertex(signed, bad, diag * 0.001, rng)),
        ("1 random vertex moved by 0.00001 (10 quanta)", lambda: shift_one_vertex(signed, bad, 0.00001, rng)),
        ("1 random vertex moved by 0.000002 (2 quanta)", lambda: shift_one_vertex(signed, bad, 0.000002, rng)),
        ("1 random vertex moved by 0.000001 (1 quantum)", lambda: shift_one_vertex(signed, bad, 0.000001, rng)),
        ("50 random vertices moved by 0.1 % of model size", lambda: create_tampered_copy(signed, bad, 50, diag * 0.001, "random")),
        ("1 random face deleted", lambda: create_tampered_copy(signed, bad, 1, 0, "faces")),
        ("1 face re-pointed to another vertex", lambda: swap_face_corner(signed, bad, rng)),
    ]
    rows = []
    for name, make in cases:
        old = new = 0
        for _ in range(args.trials):
            make()
            o, n = read_back(bad, e.signature)
            old += o
            new += n
        rows.append((name, args.trials, old, new))
        print(f"{name:<52} previous: {old / args.trials * 100:5.1f} %   current: {new / args.trials * 100:5.1f} %")

    fp = 0
    for i in range(args.trials):                       # clean models: no tampering at all
        out = os.path.join(tmp.name, "clean.obj")
        k = EmbeddingModule()
        k.load_obj(src)
        k.generate_signature()
        k.embed_signature()
        if i % 2:
            k.embed_message(f"hidden message {i}", f"key-{i}")
        k.save_embedded(out)
        fp += read_back(out, k.signature)[1]
    print(f"\nFalse positives on {args.trials} clean models (half carry a secret message): {fp} "
          f"= {fp / args.trials * 100:.1f} %")

    os.makedirs("logs", exist_ok=True)
    with open(os.path.join("logs", "detection_results.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["tamper", "trials", "detected_previous_method", "detected_current_method",
                    "rate_previous_pct", "rate_current_pct"])
        for name, t, o, n in rows:
            w.writerow([name, t, o, n, f"{o / t * 100:.1f}", f"{n / t * 100:.1f}"])
        w.writerow(["clean models (false positives)", args.trials, "", fp, "", f"{fp / args.trials * 100:.1f}"])
    print("Saved logs/detection_results.csv")
    tmp.cleanup()


if __name__ == "__main__":
    main()
