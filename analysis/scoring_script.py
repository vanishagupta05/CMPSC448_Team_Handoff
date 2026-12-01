"""
Analyzes the experiment results for Answer Once, Self-review, and Team.

The script:
- Loads the experiment results and answer key.
- Compares each approach's final answers against the correct answers.
- Calculates accuracy, including correct, incorrect, and unscored responses.
- Tracks whether Self-review and Team corrected or introduced errors.
- Evaluates the Team Checker using true positives, false positives,
  false negatives, true negatives, precision, and recall.
- Summarizes API usage, including calls, tokens, and response time.
- Compares accuracy across the same set of questions.
- Generates a text summary report, a CSV with question-level results,
  and charts comparing the three approaches.

The generated files are saved in analysis/results_<split>/ (for example
analysis/results_evaluation/).
"""
import argparse
import csv
import json
import re
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

METHODS = ["answer_once", "self_review", "team"]
LABELS = {"answer_once": "Answer Once", "self_review": "Self-review", "team": "Team"}
ALIASES = {"answeronce": "answer_once", "once": "answer_once", "solver": "answer_once",
           "single": "answer_once", "selfreview": "self_review", "self": "self_review",
           "three_agent_team": "team", "threeagentteam": "team"}
COLUMNS = {
    "initial_answer": "initial_solution.answer",
    "initial": "initial_solution.answer",
    "final_answer": "final_solution.answer",
    "final": "final_solution.answer",
    "total_tokens": "token_usage",
    "tokens": "token_usage",
    "approach": "method",
    "api_calls": "call_count",
    "api_seconds": "seconds",
}
RENAMES = {"call_count": "api_calls", "seconds": "api_seconds", "token_usage": "total_tokens"}
OUTCOMES = {(0, 1): "corrected", (0, 0): "stayed_wrong",
            (1, 0): "introduced_error", (1, 1): "stayed_correct"}


def warn(*args):
    print(*args, file=sys.stderr)


# ---------------- 1. load ----------------

def to_num(v):
    try:
        return int(v) if str(v).lstrip("-").isdigit() else float(v)
    except (TypeError, ValueError):
        return v


def flatten_row(row):
    """One flat CSV row -> the nested shape of the JSON results."""
    out = {}
    for k, v in row.items():
        if k is None:
            continue
        k = k.strip().lower()
        k = COLUMNS.get(k, k)
        v = (v or "").strip()
        v = None if v in ("", "null", "None") else v
        parent, _, child = k.partition(".")
        if child:
            out.setdefault(parent, {})[child] = v
        else:
            out[k] = v
    if "needs_revision" in out:
        out["needs_revision"] = {"true": True, "false": False}.get(str(out["needs_revision"]).lower())
    for k in ("token_usage", "call_count", "seconds"):
        if k in out:
            out[k] = to_num(out[k])
    final = out.get("final_solution")
    if not out.get("status") and isinstance(final, dict) and final.get("answer") is not None:
        out["status"] = "completed"
    return out


def read_file(path):
    if path.suffix.lower() == ".csv":
        with open(path, encoding="utf-8-sig", newline="") as f:
            return [flatten_row(r) for r in csv.DictReader(f)]
    with open(path, encoding="utf-8") as f:
        if path.suffix.lower() != ".jsonl":
            data = json.load(f)
            return data if isinstance(data, list) else [data]
        rows = []
        for n, line in enumerate(f, 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    warn(f"WARNING: {path.name} line {n} skipped (bad JSON)")
        return rows


def load_results(path):
    path = Path(path)
    files = sorted(f for e in ("json", "jsonl", "csv") for f in path.glob(f"*.{e}")) if path.is_dir() else [path]
    rows = []
    for f in files:
        try:
            rows += read_file(f)
        except (OSError, ValueError, csv.Error) as err:
            warn(f"WARNING: could not read {f.name}: {err}")
    rows = [r for r in rows if isinstance(r, dict) and r.get("question_id") is not None]
    for r in rows:  # accept api_calls / api_seconds / total_tokens as well
        for new, old in RENAMES.items():
            if r.get(new) is None and r.get(old) is not None:
                r[new] = to_num(r[old])
    return rows


def find_results(root, runs, split):
    """--runs if given; else the first location that has results for this split."""
    if runs:
        return runs, load_results(runs)
    final = root / "results" / "final_experiment"
    for c in (final / "results.jsonl", final / "results.csv", root / "outputs",
              root / "results.jsonl", root / "results.csv"):
        rows = load_results(c) if c.exists() else []
        if any(r.get("split") in (None, split) for r in rows):
            return str(c), rows
    return str(root / "outputs"), []


def fill_tokens_from_records(rows, records):
    """Some rows have a blank token total (a rejected API call returns no usage).
    Recompute it from the raw log: the shared Solver calls plus the method's own calls."""
    cache, filled = {}, 0
    for r in rows:
        m, q = method_of(r), r["question_id"]
        if r.get("token_usage") is not None or not m or not (records / f"{q}.json").exists():
            continue
        if q not in cache:
            try:
                cache[q] = json.loads((records / f"{q}.json").read_text(encoding="utf-8")).get("stages", {})
            except (OSError, ValueError):
                cache[q] = {}
        calls = (cache[q].get("solver", {}).get("calls") or []) + (cache[q].get(m, {}).get("calls") or [])
        if calls:
            r["token_usage"] = sum(tokens(c.get("usage")) for c in calls)
            filled += 1
    if filled:
        warn(f"NOTE: {filled} rows had blank token counts; filled from {records.parent.name}/records/.")


def load_answer_key(path):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, list):
        raw = {x["question_id"]: x for x in raw}
    return {q: v if isinstance(v, dict) else {"correct_answer": v} for q, v in raw.items()}


# ---------------- 2. score ----------------

def method_of(run):
    label = str(run.get("method") or run.get("approach") or run.get("stage") or "").lower().replace("-", "_").replace(" ", "_")
    label = ALIASES.get(label, label)
    return label if label in METHODS else None


def keep_best(runs):
    """One run per question: completed beats failed, then the latest created_at."""
    best = {}
    for r in runs:
        rank = (r.get("status") == "completed", r.get("created_at") or "")
        if r["question_id"] not in best or rank > best[r["question_id"]][0]:
            best[r["question_id"]] = (rank, r)
    return [r for _, r in best.values()]


def number(x):
    text = "" if x is None else str(x).strip().replace(",", "")
    try:
        n = Decimal(text)
        return n if n.is_finite() else None
    except InvalidOperation:
        pass
    found = re.findall(r"-?\d+(?:\.\d+)?", text)  # "$5", "5 apples", "45%"
    return Decimal(found[0]) if len(found) == 1 else None


def is_correct(a, b):
    na, nb = number(a), number(b)
    if na is not None and nb is not None:
        return na == nb  # numeric: "8" == "8.0"
    return str(a).strip().casefold() == str(b).strip().casefold()


def answer(run, field, method=None):
    """Answer Once has one answer, so its initial and final fall back to each other."""
    other = "final_solution" if field == "initial_solution" else "initial_solution"
    for f in ([field, other] if method == "answer_once" else [field]):
        sol = run.get(f)
        if isinstance(sol, dict) and sol.get("answer") is not None:
            return sol["answer"]


def score(run, key, field, method=None):
    """True / False, or None if the run failed or cannot be scored."""
    ref = key.get(run.get("question_id"), {}).get("correct_answer")
    ans = answer(run, field, method)
    if run.get("status") != "completed" or ref is None or ans is None:
        return None
    return is_correct(ans, ref)


def vote(run):
    """Checker decision: True = asked for revision, False = accepted, None = no valid vote."""
    fb = run.get("checker_feedback")
    v = run["needs_revision"] if "needs_revision" in run else (fb.get("needs_revision") if isinstance(fb, dict) else None)
    return v if isinstance(v, bool) else None


def outcome(i, f):
    return "missing" if i is None or f is None else OUTCOMES[(i, f)]


def accuracy(runs, key, m):
    res = [score(r, key, "final_solution", m) for r in runs]
    c, i = res.count(True), res.count(False)
    failed = sum(r.get("status") != "completed" for r in runs)
    return {"total_runs": len(runs), "correct": c, "incorrect": i, "failed": failed,
            "missing": len(runs) - failed - c - i,
            "accuracy": round(c / (c + i) * 100, 2) if c + i else 0}


def matched(runs_by, key):
    """Accuracy on questions scored for every method that has runs."""
    present = [m for m in METHODS if runs_by[m]]
    maps = {m: {r["question_id"]: s for r in runs_by[m] if (s := score(r, key, "final_solution", m)) is not None}
            for m in METHODS}
    common = set.intersection(*(set(maps[m]) for m in present)) if present else set()
    out = {}
    for m in METHODS:
        n = len(common) if m in present else 0
        c = sum(maps[m][q] for q in common) if m in present else 0
        out[m] = {"questions": n, "correct": c, "accuracy": round(c / n * 100, 2) if n else 0}
    return out, [m for m in METHODS if m not in present]


def changes(runs, key):
    out = dict.fromkeys(["corrected", "introduced_error", "stayed_correct", "stayed_wrong", "missing"], 0)
    for r in runs:
        out[outcome(score(r, key, "initial_solution"), score(r, key, "final_solution"))] += 1
    return out


def checker(runs, key):
    """Checker decision vs. whether the initial Solver answer was actually wrong."""
    n, revisions, excluded = Counter(), 0, 0
    for r in runs:
        if r.get("status") != "completed":
            continue
        v, i = vote(r), score(r, key, "initial_solution")
        revisions += v is True
        if v is None or i is None:
            excluded += 1
        else:
            n[(v, i)] += 1
    tp, fp, fn, tn = n[(True, False)], n[(True, True)], n[(False, False)], n[(False, True)]
    return {"revisions": revisions, "tp": tp, "fp": fp, "fn": fn, "tn": tn, "excluded": excluded,
            "precision": round(tp / (tp + fp) * 100, 2) if tp + fp else None,
            "recall": round(tp / (tp + fn) * 100, 2) if tp + fn else None}


def tokens(u):
    if isinstance(u, (int, float)):
        return u
    if not isinstance(u, dict):
        return 0
    return u.get("totalTokenCount") or u.get("total_tokens") or sum(u.get(k) or 0 for k in (
        "promptTokenCount", "candidatesTokenCount", "input_tokens", "output_tokens",
        "prompt_tokens", "completion_tokens"))


def usage(runs):
    """Calculate API usage, keeping missing token counts separate."""
    done = [r for r in runs if r.get("status") == "completed"]
    n = len(done)

    calls = sum(
        r["call_count"] if r.get("call_count") is not None
        else len(r.get("calls") or [])
        for r in done
    )

    secs = sum(
        r["seconds"] if r.get("seconds") is not None
        else sum(c.get("seconds") or 0 for c in r.get("calls") or [])
        for r in done
    )

    token_rows = [
        r for r in done
        if r.get("token_usage") is not None
        or any(c.get("usage") is not None for c in r.get("calls") or [])
    ]

    toks = sum(
        tokens(r["token_usage"]) if r.get("token_usage") is not None
        else sum(tokens(c.get("usage")) for c in r.get("calls") or [])
        for r in token_rows
    )

    avg = lambda x: round(x / n, 2) if n else 0

    return {
        "questions": n,
        "calls": calls,
        "tokens": toks,
        "token_questions": len(token_rows),
        "missing_token_questions": n - len(token_rows),
        "seconds": round(secs, 2),
        "avg_calls": avg(calls),
        "avg_tokens": round(toks / len(token_rows), 2) if token_rows else 0,
        "avg_seconds": avg(secs),
    }


# ---------------- 3. report, csv, charts ----------------

def build_report(acc, chg, use, chk, same):
    bar, rule = "=" * 85, "-" * 85
    L = [bar, " " * 20 + "PROJECT EVALUATION RESULTS", bar]

    def table(width, rows):
        L.append(f"{'Metric':<{width}}" + "".join(f"{LABELS[m]:>17}" for m in METHODS))
        L.extend(f"{name:<{width}}" + "".join(f"{v:>17}" for v in vals) for name, vals in rows)

    L += ["\n1. FINAL ANSWER ACCURACY", rule]
    rows = [(name, [acc[m][k] for m in METHODS]) for name, k in [
        ("Total runs", "total_runs"), ("Correct answers", "correct"), ("Incorrect answers", "incorrect"),
        ("Failed runs", "failed"), ("Unscored completed", "missing")]]
    table(30, rows + [("Accuracy (%)", [f"{acc[m]['accuracy']:.2f}%" for m in METHODS])])

    L += ["\n2. ACCURACY ON THE SAME QUESTIONS", rule]
    for m in METHODS:
        s = same[m]
        L.append(f"{m:<20}Questions: {s['questions']:<10}Correct: {s['correct']:<10}Accuracy: {s['accuracy']:.2f}%")

    L += ["\n3. INITIAL-TO-FINAL ANSWER CHANGES", rule]
    for m in ("self_review", "team"):
        L.append(f"\n{m.upper()}")
        L += [f"{name}: {chg[m][k]}" for name, k in [
            ("Corrected answers", "corrected"), ("Introduced errors", "introduced_error"),
            ("Stayed correct", "stayed_correct"), ("Stayed wrong", "stayed_wrong"),
            ("Missing comparisons", "missing")]]

    L += ["\n4. API USAGE AND EFFICIENCY", rule]
    table(32, [(name, [use[m][k] for m in METHODS]) for name, k in [
        ("Total API calls", "calls"),
        ("Total tokens recorded", "tokens"),
        ("Questions with token data", "token_questions"),
        ("Questions missing token data", "missing_token_questions"),
        ("Total time (seconds)", "seconds"),
        ("Average calls/question", "avg_calls"),
        ("Average tokens (recorded only)", "avg_tokens"),
        ("Average time/question", "avg_seconds")]])

    pct = lambda v: "n/a" if v is None else f"{v:.2f}"
    L += ["\n5. TEAM CHECKER EVALUATION", rule,
          f"Revisions requested: {chk['revisions']}", f"True positives: {chk['tp']}",
          f"False positives: {chk['fp']}", f"False negatives: {chk['fn']}",
          f"True negatives: {chk['tn']}", f"Excluded decisions: {chk['excluded']}",
          f"Precision (%): {pct(chk['precision'])}", f"Recall (%): {pct(chk['recall'])}", "\n" + bar]
    return "\n".join(L) + "\n"


def write_csv(path, runs_by, key):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["method", "question_id", "status", "reference_answer", "initial_answer", "final_answer",
                    "initial_correct", "final_correct", "outcome", "needs_revision"])
        for m in METHODS:
            for r in sorted(runs_by[m], key=lambda r: str(r["question_id"])):
                i, f_ = score(r, key, "initial_solution", m), score(r, key, "final_solution", m)
                w.writerow([m, r["question_id"], r.get("status"),
                            key.get(r["question_id"], {}).get("correct_answer"),
                            answer(r, "initial_solution", m), answer(r, "final_solution", m),
                            i, f_, outcome(i, f_), vote(r)])


def make_charts(acc, chg, out):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.ticker import MaxNLocator
    except ImportError:
        warn("NOTE: matplotlib is not installed, so no charts were made.")
        return []

    fig, ax = plt.subplots(figsize=(6, 4.5))
    vals = [acc[m]["accuracy"] for m in METHODS]
    ax.bar([LABELS[m] for m in METHODS], vals)
    ax.set(ylim=(0, 100), ylabel="Accuracy (%)", title="Final answer accuracy by approach")
    for i, v in enumerate(vals):
        ax.text(i, v + 1, f"{v:.1f}%", ha="center")
    fig.tight_layout()
    fig.savefig(out / "accuracy_by_method.png", dpi=150)
    plt.close(fig)

    ms = ["self_review", "team"]
    good, bad = [chg[m]["corrected"] for m in ms], [chg[m]["introduced_error"] for m in ms]
    top = max(good + bad + [1])
    fig, ax = plt.subplots(figsize=(6, 4.5))
    for dx, vals, label in ((-0.2, good, "Corrected (wrong to right)"), (0.2, bad, "Introduced errors (right to wrong)")):
        ax.bar([i + dx for i in range(2)], vals, width=0.4, label=label)
        for i, v in enumerate(vals):
            ax.text(i + dx, v + top * 0.02, str(v), ha="center")
    ax.set(xticks=[0, 1], xticklabels=[LABELS[m] for m in ms], ylim=(0, top * 1.4),
           ylabel="Number of questions", title="Answer changes after review")
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.legend(loc="upper right", fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "answer_changes.png", dpi=150)
    plt.close(fig)
    return ["accuracy_by_method.png", "answer_changes.png"]


# ---------------- 4. main ----------------

def main():
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", choices=["dev", "evaluation"], default="dev")
    ap.add_argument("--root", default=str(here.parent), help="project root (default: parent of this folder)")
    ap.add_argument("--runs", help="results folder or a results.jsonl / .csv / .json file")
    ap.add_argument("--key", help="answer key (default: <root>/answer_keys/<split>_answers.json)")
    ap.add_argument("--out", help="output folder (default: analysis/results_<split>)")
    a = ap.parse_args()

    root = Path(a.root)
    source, rows = find_results(root, a.runs, a.split)
    key_path = Path(a.key) if a.key else root / "answer_keys" / f"{a.split}_answers.json"
    if not key_path.exists():
        return warn(f"Answer key not found: {key_path}. Use --key or check --split.")
    key = load_answer_key(key_path)

    if any(r.get("split") is None for r in rows):
        warn("WARNING: some results have no 'split' field and were kept unfiltered.")
    rows = [r for r in rows if r.get("split") in (None, a.split)]
    if not rows:
        return warn(f"No results found in {source} for split '{a.split}'. Check --split and --runs.")
    base = Path(source) if Path(source).is_dir() else Path(source).parent
    if (base / "records").is_dir():
        fill_tokens_from_records(rows, base / "records")
    unmatched = sum(r["question_id"] not in key for r in rows)
    if unmatched:
        warn(f"WARNING: {unmatched} of {len(rows)} results are not in {key_path.name}. Is --split correct?")

    # Check that the results loaded correctly (stderr, so the report stays clean)
    warn("DATA LOADING CHECK")
    warn("=" * 50)
    warn("Total outcomes loaded:", len(rows))
    method_counts = Counter(method_of(r) for r in rows)
    for method in METHODS:
        warn(f"{LABELS[method]}: {method_counts[method]}")
    warn("Unique questions:", len(set(r["question_id"] for r in rows)))
    warn()

    # Group results by method
    grouped, unknown = {m: [] for m in METHODS}, set()
    for r in rows:
        m = method_of(r)
        grouped[m].append(r) if m else unknown.add(r.get("method") or r.get("stage"))
    if unknown:
        warn("WARNING: unrecognized method labels ignored:", unknown)
    runs_by = {m: keep_best(rs) for m, rs in grouped.items()}

    acc = {m: accuracy(runs_by[m], key, m) for m in METHODS}
    chg = {m: changes(runs_by[m], key) for m in ("self_review", "team")}
    use = {m: usage(runs_by[m]) for m in METHODS}
    same, missing = matched(runs_by, key)
    report = build_report(acc, chg, use, checker(runs_by["team"], key), same)
    print(report, end="")

    out = Path(a.out) if a.out else here / f"results_{a.split}"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"analysis_results_{a.split}.txt").write_text(report, encoding="utf-8")
    write_csv(out / "per_question_results.csv", runs_by, key)
    charts = make_charts(acc, chg, out)

    warn(f"NOTE: {len(rows)} results from {source}; split = {a.split}; {len(key)} questions in the key.")
    warn("NOTE: Accuracy = correct / (correct + incorrect); failed and unscored runs are excluded.")
    for m in METHODS:
        if 0 < acc[m]["total_runs"] < len(key):
            warn(f"NOTE: {m} has runs for only {acc[m]['total_runs']} of {len(key)} key questions.")
    if missing:
        warn(f"NOTE: no runs found for {missing}; left out of the same-question overlap.")
    warn(f"Saved to {out}: analysis_results_{a.split}.txt, per_question_results.csv" + "".join(", " + c for c in charts))


if __name__ == "__main__":
    main()