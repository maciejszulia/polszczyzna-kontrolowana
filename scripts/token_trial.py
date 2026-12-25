"""Token trial: does an order in PK cost fewer tokens than the same order in ordinary Polish?

The model plays a worker. It gets the text of an order, a situation and a question
(the gray-zone question of measurement P4). It answers Tak or Nie, or it asks one
question back when the text does not settle the case. Each of the 44 items is asked
in five texts: ordinary Polish (nat), the two PK texts (pk1, pk2) and two texts in
ordinary Polish that name the reading (plain1, plain2), one for each reading the author
may intend. A PK text carries its legend where the item has one. The plain texts are the
nat text plus the column r1 or r2 of data/items.csv, joined by a fixed pattern: they carry
the information of the PK text without its rules, so they separate the two effects.

Usage:  python scripts/token_trial.py MODEL [--run NAME] [--samples N] [--workers K] [--limit N]
Raw answers go to results/trial_<model>.jsonl, or to results/trial_<model>_<run>.jsonl; reruns skip
what is there. The program ends with the summary of the file. Compare only texts of 1 run: the names
haiku and sonnet point to a newer model from time to time, so every record keeps the model id.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

from scripts.field_note import kind, trial_summary  # noqa: E402
from scripts.probe import OPPOSITE, load_items  # noqa: E402

SYSTEM = ("Wykonujesz polecenia z tekstu. Dostajesz tekst, opis sytuacji i pytanie. "
          "Jeżeli tekst rozstrzyga pytanie, to odpowiedz jednym słowem: Tak albo Nie. "
          "Jeżeli tekst nie rozstrzyga pytania, to napisz słowo PYTANIE i zadaj dokładnie "
          "1 pytanie do autora tekstu.")


def plain(item, reading):
    """Ordinary Polish with the information of the PK text: the sentence and the reading the author means."""
    return f"{item['nat']} (Chodzi o to: {item[f'r{reading}']}.)"


def prompts(items):
    """(pid, prompt) for every item and text variant."""
    for it in items:
        for variant, text, legend in (("nat", it["nat"], ""), ("pk1", it["pk1"], it["legend"]),
                                      ("pk2", it["pk2"], it["legend"]),
                                      ("plain1", plain(it, 1), ""), ("plain2", plain(it, 2), "")):
            lines = [f"Tekst: „{text}”"] + ([legend] if legend else []) + [it["probe_gray"]]
            yield f"{it['id']}:{variant}", "\n".join(lines)


def ask(model, prompt):
    """One isolated call of the Claude CLI: no project files, no settings, no tools."""
    with tempfile.TemporaryDirectory() as empty:
        for attempt in range(4):
            try:
                cp = subprocess.run(
                    ["claude", "-p", prompt, "--model", model, "--system-prompt", SYSTEM,
                     "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
                     "--tools", "", "--no-session-persistence", "--output-format", "json"],
                    capture_output=True, text=True, timeout=180, cwd=empty)
                if cp.returncode == 0:
                    break
                error = f"claude rc={cp.returncode}: {(cp.stderr or cp.stdout).strip()[:300]}"
            except (FileNotFoundError, subprocess.TimeoutExpired) as err:
                error = f"claude: {err}"
            if attempt == 3:
                raise RuntimeError(error)
            time.sleep(20)
    r = json.loads(cp.stdout)
    u = r.get("usage") or {}
    return {"model_id": " ".join(r.get("modelUsage") or {}),
            "answer": " ".join(str(r.get("result", "")).split())[:500],
            "in_tokens": sum(int(u.get(k) or 0) for k in
                             ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")),
            "out_tokens": int(u.get("output_tokens") or 0)}


def rules_effect(path, draws=10_000):
    """Correct decisions with PK minus with the plain text, in percentage points: mean and 95 % interval.

    The bootstrap draws the 44 items, not the answers: answers about 1 sentence are not independent.
    """
    recs = {}
    with open(path, encoding="utf-8") as fh:
        for r in map(json.loads, fh):
            recs.setdefault(r["pid"], []).append(kind(r["answer"]))
    diffs = []
    for it in load_items():
        share = {arm: statistics.mean(k == key for n, key in ((1, it["gray1"]), (2, OPPOSITE[it["gray1"]]))
                                      for k in recs[f"{it['id']}:{arm}{n}"]) for arm in ("plain", "pk")}
        diffs.append(100 * (share["pk"] - share["plain"]))
    rng = random.Random(1)
    means = sorted(statistics.mean(rng.choices(diffs, k=len(diffs))) for _ in range(draws))
    return tuple(round(x, 1) for x in (statistics.mean(diffs), means[draws // 40], means[-draws // 40]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--run", default="", help="name of a separate measurement, for example its date")
    ap.add_argument("--samples", type=int, default=2)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--limit", type=int, default=0, help="first N items only (smoke test)")
    args = ap.parse_args()
    name = f"{args.model}_{args.run}" if args.run else args.model
    path = os.path.join(ROOT, "results", f"trial_{name}.jsonl")
    done = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            done = {(r["pid"], r["sample"]) for r in map(json.loads, fh)}
    items = load_items()
    todo = [(pid, prompt, s) for pid, prompt in prompts(items[:args.limit] if args.limit else items)
            for s in range(args.samples) if (pid, s) not in done]
    print(f"{args.model}: {len(todo)} calls to make, {len(done)} already in {os.path.basename(path)}", flush=True)

    def work(job):
        pid, prompt, s = job
        return {"pid": pid, "sample": s, "model": args.model, **ask(args.model, prompt)}

    with ThreadPoolExecutor(args.workers) as pool, open(path, "a", encoding="utf-8") as fh:
        for n, rec in enumerate(pool.map(work, todo), 1):
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            if n % 20 == 0:
                print(f"  {n} of {len(todo)}", flush=True)
    print(json.dumps(trial_summary(name), indent=1), flush=True)
    if not args.limit:
        print("PK minus plain, correct decisions in pp (mean, 95 % interval):", *rules_effect(path), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
