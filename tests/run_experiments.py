"""Repeatable experiment procedure for the secret-message feature.

    python tests/run_experiments.py                    # uses a generated sphere
    python tests/run_experiments.py path\\to\\model.obj   # uses YOUR model (use this for the report)
    python tests/run_experiments.py model.obj --attack # also runs the optional scaling-attack test

Every number printed comes from running the real embed -> save -> reopen -> extract code.
Results are written to logs/experiment_results.csv.
"""
import argparse
import csv
import hashlib
import os
import random
import string
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.evaluation import compare_messages, similarity_report
from core.mesh_loader import compute_diff, load_obj_mesh
from embedding.embed import EmbeddingModule
from extraction.extract import ExtractionModule
from tests.synthetic import make_sphere_obj
from verification.verify import VerificationModule

KEY = "demo-key-2026"
FIELDS = ["group", "test", "msg_chars", "msg_bytes", "embed_ok", "reopen_ok", "extract_status",
          "extracted", "exact_match", "accuracy_pct", "max_disp", "max_disp_pct_of_size",
          "modified_vertices", "visually_unchanged", "note"]


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def short(text, n=40):
    return text if len(text) <= n else text[:n] + f"...(+{len(text) - n})"


def run_case(group, name, src, out, message, key=KEY, extract_key=None, note="", encrypt=False):
    row = dict.fromkeys(FIELDS, "")
    row.update(group=group, test=name, msg_chars=len(message), msg_bytes=len(message.encode()), note=note)
    emb = EmbeddingModule()
    ok, msg = emb.load_obj(src)
    ok = ok and emb.embed_message(message, key, encrypt)[0]
    ok = ok and emb.save_embedded(out)[0]
    row["embed_ok"] = ok
    if not ok:
        row["note"] = (note + " " + (emb.embed_message(message, key)[1] if emb.original_vertices is not None else msg)).strip()
        return row
    try:                                           # "receiver": reopen the saved file from disk
        ext = ExtractionModule()
        row["reopen_ok"] = ext.load_obj(out)[0]
        ext.extract_message(extract_key or key)
        r = ext.message_result
        row["extract_status"] = r.status
        cmp = compare_messages(message, r.message)
        row.update(extracted=short(r.message or ""), exact_match=cmp.exact_match,
                   accuracy_pct=f"{cmp.accuracy_pct:.1f}")
        base, stego = load_obj_mesh(src), load_obj_mesh(out)
        rep = similarity_report(base, compute_diff(base, stego))
        row.update(max_disp=f"{rep.max_disp:.2e}", max_disp_pct_of_size=f"{rep.max_pct:.2e}",
                   modified_vertices=rep.modified, visually_unchanged=rep.imperceptible)
    except Exception as exc:                       # a failed reopen is a result, not a crash
        row["note"] = f"{note} {type(exc).__name__}: {exc}".strip()
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model", nargs="?")
    ap.add_argument("--attack", action="store_true", help="also run the optional scaling-attack test")
    args = ap.parse_args()

    tmp = tempfile.TemporaryDirectory()
    src = args.model or os.path.join(tmp.name, "sphere.obj")
    if not args.model:
        make_sphere_obj(src)
    emb = EmbeddingModule()
    ok, msg = emb.load_obj(src)
    if not ok:
        sys.exit(msg)
    cap = emb.message_capacity()
    base = load_obj_mesh(src)
    print(f"Model: {os.path.basename(src)} | {base.n_vertices:,} vertices | capacity {cap:,} bytes\n")

    rng = random.Random(7)
    rnd = lambda n: "".join(rng.choice(string.ascii_letters + string.digits + " .,!?-") for _ in range(n))
    out = lambda n: os.path.join(tmp.name, n)
    before = sha(src)
    rows = []
    N = "normal"
    rows += [
        run_case(N, "very short", src, out("a.obj"), "Hi"),
        run_case(N, "with spaces", src, out("b.obj"), "Meet me at the gate at noon"),
        run_case(N, "numbers + punctuation", src, out("c.obj"), "Code: 4821-XZ, ok! (2026)"),
        run_case(N, "non-ASCII (UTF-8)", src, out("d.obj"), "Café ☕ 日本"),
        run_case(N, "medium (200 chars)", src, out("e.obj"), rnd(200)),
        run_case(N, "near capacity (cap-1)", src, out("f.obj"), rnd(cap - 1)),
        run_case(N, "at capacity (cap)", src, out("g.obj"), rnd(cap)),
    ]
    N = "negative"
    rows += [
        run_case(N, "over capacity (cap+1) must be rejected", src, out("h.obj"), rnd(cap + 1)),
        run_case(N, "wrong key must find nothing", src, out("i.obj"), "secret", extract_key="other-key"),
    ]
    clean = ExtractionModule()
    clean.load_obj(src)
    clean.extract_message(KEY)
    rows.append(dict.fromkeys(FIELDS, "") | dict(group=N, test="unmodified model has no message",
                                                  extract_status=clean.message_result.status))

    # signature + message in the same file
    both = EmbeddingModule()
    both.load_obj(src)
    both.generate_signature(); both.embed_signature(); both.embed_message("both payloads", KEY)
    both.save_embedded(out("j.obj"))
    x = ExtractionModule(); x.load_obj(out("j.obj")); x.extract_signature(); x.extract_message(KEY)
    v = VerificationModule(); v.set_extracted_signature(x.extracted_signature)
    rows.append(dict.fromkeys(FIELDS, "") | dict(
        group=N, test="signature + message in one file", embed_ok=True,
        extract_status=x.message_result.status, extracted=x.message_result.message,
        exact_match=x.message_result.message == "both payloads",
        note=f"signature verification: {'AUTHENTIC' if v.verify(x.geometry)[0] else 'FAILED'}"))

    if args.attack:                       # optional: scaling attack (kept apart from normal operation)
        from core.attack import evaluate_scaling
        from core.config import PRECISION  # noqa: F401
        msg = "Meet me at the gate at noon"
        for enc in (False, True):
            f = out(f"att{int(enc)}.obj")
            run_case("attack (scaling)", "embed for attack test", src, f, msg, encrypt=enc)
            x = ExtractionModule()
            x.load_obj(f)
            for r in evaluate_scaling(x.vertices, KEY, msg):
                row = dict.fromkeys(FIELDS, "")
                row.update(group=f"attack (scaling, {'encrypted' if enc else 'plain'})", test="scale x" + f"{r.factor:.6f}".rstrip("0").rstrip("."),
                           msg_chars=len(msg), msg_bytes=len(msg.encode()), embed_ok=True, reopen_ok=True,
                           extract_status=r.status, extracted=short(r.received), exact_match=r.exact_match,
                           accuracy_pct=f"{r.chars_correct_pct:.1f}",
                           note=f"hidden bits intact {r.bits_intact_pct:.1f} %")
                rows.append(row)

    assert sha(src) == before, "original model was modified!"
    print("Original model file unchanged after all tests: YES (SHA-256 identical)\n")

    for r in rows:
        status = r["extract_status"] or ("rejected" if r["embed_ok"] is False else "-")
        print(f"[{r['group']:<20}] {r['test']:<40} chars={r['msg_chars']!s:<6} embed={r['embed_ok']!s:<5} "
              f"reopen={r['reopen_ok']!s:<5} status={status:<10} exact={r['exact_match']!s:<5} "
              f"acc={r['accuracy_pct']!s:<6} maxdisp%={r['max_disp_pct_of_size']} {r['note']}")

    os.makedirs("logs", exist_ok=True)
    with open(os.path.join("logs", "experiment_results.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print("\nSaved logs/experiment_results.csv")
    tmp.cleanup()


if __name__ == "__main__":
    main()
