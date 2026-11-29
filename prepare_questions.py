"""Recreate the supplied 20 practice and 100 evaluation questions."""

import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import random
import urllib.request

ROOT = Path(__file__).resolve().parent
REVISION = "3101c7d5072418e28b9008a6636bde82a006892c"
SOURCE = f"https://raw.githubusercontent.com/openai/grade-school-math/{REVISION}/"
HASHES = {
    "train.jsonl": "17f347dc51477c50d4efb83959dbb7c56297aba886e5544ee2aaed3024813465",
    "test.jsonl": "3730d312f6e3440559ace48831e51066acaca737f6eabec99bccb9e4b3c39d14",
    "LICENSE": "86bbb73e855821d7c401912fd4bf82e34313e6e3b6fd6f909f2b6cc9e209a53b",
}


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def prepare(source_dir=None):
    raw = {}
    for name, checksum in HASHES.items():
        remote = "LICENSE" if name == "LICENSE" else "grade_school_math/data/" + name
        if source_dir:
            blob = (Path(source_dir) / name).read_bytes()
        else:
            with urllib.request.urlopen(SOURCE + remote, timeout=30) as response:
                blob = response.read()
        if hashlib.sha256(blob).hexdigest() != checksum:
            raise ValueError(f"Source checksum mismatch: {name}. No selection was made.")
        raw[name] = blob

    selections = {}
    seen = set()
    for label, source_split, count, seed in [("dev", "train", 20, 448), ("evaluation", "test", 100, 449)]:
        rows = [json.loads(line) for line in raw[source_split + ".jsonl"].splitlines()]
        indices = sorted(random.Random(seed).sample(range(len(rows)), count))
        questions, keys = [], {}
        for index in indices:
            row = rows[index]
            normalized = " ".join(row["question"].split()).casefold()
            if normalized in seen:
                raise ValueError("Duplicate selected question; investigate before changing the selection.")
            seen.add(normalized)
            question_id = f"gsm8k_{source_split}_{index:05d}"
            answer = row["answer"].rsplit("####", 1)[-1].strip().replace(",", "")
            if "####" not in row["answer"] or not Decimal(answer).is_finite():
                raise ValueError(f"Cannot parse reference answer for {question_id}.")
            questions.append({"question_id": question_id, "question": row["question"]})
            keys[question_id] = {"correct_answer": answer, "reference_solution": row["answer"],
                                 "source_split": source_split, "source_row_zero_based": index}
        target = ROOT / "data" / (label + "_questions.jsonl")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("".join(json.dumps(q, ensure_ascii=False) + "\n" for q in questions), encoding="utf-8")
        write_json(ROOT / "answer_keys" / (label + "_answers.json"), keys)
        heading = ("PRACTICE QUESTIONS: use these while developing your agents."
                   if label == "dev" else
                   "FINAL EVALUATION QUESTIONS: reserve these until code and instructions are fixed.")
        readable = heading + "\n\n" + "\n\n".join(
            f"{i+1}. {q['question_id']}\n{q['question']}" for i, q in enumerate(questions)) + "\n"
        (ROOT / "data" / (label + "_questions.txt")).write_text(readable, encoding="utf-8")
        selections[label] = {"source_split": source_split, "source_count": len(rows),
                             "selected_count": count, "random_seed": seed,
                             "selected_source_rows_zero_based": indices,
                             "question_file_sha256": hashlib.sha256(target.read_bytes()).hexdigest()}
    (ROOT / "GSM8K_LICENSE.txt").write_bytes(raw["LICENSE"])
    write_json(ROOT / "data" / "selection_manifest.json", {
        "dataset": "GSM8K, original main-format data",
        "repository": "https://github.com/openai/grade-school-math",
        "revision": REVISION, "source_sha256": HASHES, "selections": selections,
        "sampling": "Uniform random row sampling before observing model outputs; sorted by source row for display.",
        "cross_selection_normalized_question_overlap": 0,
        "answer_key_rule": "Only evaluation code and human review receive answer keys; AI agents receive question text only.",
        "scope": "20 development questions and 100 held-out evaluation questions; a small classroom study, not a full benchmark.",
    })
    print("Prepared 20 practice questions and 100 evaluation questions.")
    print("Verified source checksums; question sets are disjoint; answer keys are separate.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, help="Optional directory with the three pinned source files")
    prepare(parser.parse_args().source_dir)
