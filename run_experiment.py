"""Run the three CMPSC 448 methods with a shared Solver response per question.

Place Member 4's comparisons.py next to this script. It must provide:
    answer_once(initial_solution) -> {"answer": str, "explanation": str}
    self_review(question, initial_solution, model) -> the same format
Self-review uses model.complete_json(...) for each of its one or two requests.

    python3 run_experiment.py --split evaluation --check
    python3 run_experiment.py --split evaluation

Rerun the same command to resume. Give Member 3 results.jsonl (one record per
question and approach) or results.csv (the same data with separate columns).
The trial folder also contains records/ (full call logs) and manifest.json.
The default evaluation trial is saved in results/final_experiment/.
Both solutions have answer and explanation fields. On team rows needs_revision
is the Checker's boolean vote; null means no vote was recorded or applicable.
Blank final answers mean pending or failed; consult status. API time excludes
pauses. Each method includes the shared Solver cost; count physical requests
from records/ only, where each attempt appears once.
HTTP 503 responses get up to three retries per step per invocation, after
10, 20 and 40 seconds. Every attempt counts toward --max-calls.
"""

import argparse
import csv
import getpass
import hashlib
import importlib.util
import inspect
import json
import math
import os
import re
import signal
import sqlite3
import sys
import time
from collections import Counter
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from agents import PROMPT_VERSION, checker, reviser, solver, validate_answer
from model_client import ModelClient

ROOT = Path(__file__).resolve().parent
MODEL = "gemini-3.1-flash-lite"
TOKEN_CAP = 4096
METHODS = ("answer_once", "self_review", "team")


class Pause(Exception):
    """Stop this invocation, preserving unfinished work for the next invocation."""


class ServiceUnavailable(Pause):
    """The provider rejected this attempt with HTTP 503."""


class ComparisonError(ValueError):
    """Member 4's code does not satisfy the agreed interface."""


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def atomic_writer(path):
    # The trial lock guarantees one writer. Replace only a complete file.
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w", encoding="utf-8", newline="") as stream:
        yield stream
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


def save_json(path, value):
    with atomic_writer(path) as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_comparisons(path, once_name, review_name):
    if not path.is_file():
        raise ValueError(f"Missing {path}. Add Member 4's file or use --comparisons FILE.")
    spec = importlib.util.spec_from_file_location("member4_comparisons", path)
    if not spec or not spec.loader:
        raise ValueError(f"Expected a Python module (.py): {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    functions = []
    for name, count in [(once_name, 1), (review_name, 3)]:
        fn = getattr(module, name, None)
        if not callable(fn) or inspect.iscoroutinefunction(fn):
            raise ValueError(f"{path.name} must define a synchronous {name} function.")
        try:
            inspect.signature(fn).bind(*([None] * count))
        except TypeError as error:
            raise ValueError(f"{name} must accept {count} positional argument(s): {error}") from error
        functions.append(fn)
    return functions


def load_questions(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    seen = set()
    for row in rows:
        if set(row) != {"question_id", "question"} or not isinstance(row["question"], str) or not row["question"].strip():
            raise ValueError(f"Expected only question_id and question text in {path.name}.")
        key = row["question_id"]
        if not isinstance(key, str) or not re.fullmatch(r"[\w-]+", key) or key in seen:
            raise ValueError(f"Missing, unsafe or duplicate question ID: {key!r}")
        seen.add(key)
    if not rows:
        raise ValueError(f"No questions in {path.name}.")
    return rows


class Session:
    """One rate limiter, credit cap and lazily created Gemini connection per run."""

    def __init__(self, interval, max_calls):
        self.interval = interval
        self.max_calls = max_calls
        self.new_calls = 0
        self.last_start = 0.0
        self.client = None
        self.stopping = False

    def request_stop(self, signum, frame):
        if self.stopping:
            raise KeyboardInterrupt
        self.stopping = True
        print("\nStopping after the current request is saved.", file=sys.stderr, flush=True)

    def before_call(self, retry_delay=0):
        if self.stopping:
            raise Pause("Stopped by user.")
        if self.max_calls is not None and self.new_calls >= self.max_calls:
            raise Pause(f"Reached this invocation's {self.max_calls}-request limit.")
        if self.client is None:
            key = os.environ.get("GEMINI_API_KEY") or getpass.getpass("Gemini API key (hidden): ")
            if not key.strip():
                raise Pause("A Gemini API key is required for live requests.")
            self.client = ModelClient("gemini", MODEL, key, TOKEN_CAP)
        if retry_delay:
            print(f"Gemini returned HTTP 503. Retrying this request in {retry_delay}s.", flush=True)
        time.sleep(max(retry_delay, self.last_start + self.interval - time.monotonic()))
        if self.stopping:
            raise Pause("Stopped by user.")
        self.last_start = time.monotonic()
        self.new_calls += 1


class RecordedModel:
    """Replay a stage's saved replies in order, including inside Member 4's function."""

    def __init__(self, session, calls, limit, save):
        self.session = session
        self.calls = calls
        self.limit = limit
        self.save = save
        self.position = 0

    def complete_json(self, role, instructions, payload, schema):
        self.position += 1
        if self.position > self.limit:
            raise ComparisonError(f"Method exceeded its {self.limit}-call allowance.")
        request = {"role": role, "instructions": instructions, "input": payload, "schema": schema}
        previous = next((c for c in reversed(self.calls) if c["step"] == self.position), None)
        if previous:
            if previous["request"] != request:
                raise Pause("The resumed method produced a different request. Check the comparison function.")
            if previous["status"] == "completed":
                return deepcopy(previous["output"])
            if previous["status"] == "in_flight":
                previous.update(status="unknown", error="Interrupted before the provider outcome was saved.")
                self.save()
            if previous["status"] != "rejected":
                raise ValueError(previous["error"])

        for delay in (0, 10, 20, 40):
            self.session.before_call(delay)
            try:
                return self.send_attempt(request)
            except ServiceUnavailable:
                continue
        raise Pause("Gemini still returned HTTP 503 after three retries.")

    def send_attempt(self, request):
        entry = {"step": self.position, "started_at": now(), "status": "in_flight",
                 "request": deepcopy(request)}
        self.calls.append(entry)
        self.save()
        client = self.session.client
        old_count = len(client.calls)
        try:
            value = client.complete_json(request["role"], request["instructions"],
                                         request["input"], request["schema"])
            entry.update(status="completed", output=deepcopy(value))
            return value
        except Exception as error:
            message = str(error)
            entry.update(status="error", error=message)
            if re.match(r"AI service HTTP (400|401|403|404|429|5\d\d):", message):
                entry["status"] = "rejected"
                if message.startswith("AI service HTTP 503:"):
                    raise ServiceUnavailable(message) from error
                raise Pause(message) from error
            if "AI connection failed or timed out" in message:
                entry["status"] = "unknown"
                raise Pause(f"{message} On resume this uncertain request is recorded as failed.") from error
            raise
        finally:
            if len(client.calls) > old_count:
                raw = client.calls[-1]
                for field in ("usage", "seconds", "response_id", "resolved_model", "raw_text"):
                    if field in raw:
                        entry[field] = raw[field]
            self.save()


def fresh_record(question):
    stages = {name: {"status": "pending", "calls": []} for name in ("solver", *METHODS)}
    return {**question, "stages": stages}


def run_stage(name, limit, action, state, session, save):
    stage = state["stages"][name]
    if stage["status"] != "pending":
        return
    model = RecordedModel(session, stage["calls"], limit, save)
    try:
        value = action(model)
        try:
            result = validate_answer(value)
        except ValueError as error:
            if name in ("answer_once", "self_review"):
                raise ComparisonError(f"{name} returned an invalid solution: {error}") from error
            raise
        if name == "self_review" and model.position == 0:
            raise ComparisonError("self_review must review the initial reply using the supplied model.")
        if name == "answer_once" and result != state["stages"]["solver"]["solution"]:
            raise ComparisonError("answer_once changed the initial solution.")
        stage.update(status="completed", solution=result)
    except Pause:
        raise
    except (ComparisonError, TypeError, AttributeError, KeyError, ImportError, NotImplementedError) as error:
        stage.update(status="error", error=f"{type(error).__name__}: {error}")
        save()
        raise Pause(f"{name} integration failed: {error}. Check the implementation before continuing.") from error
    except (OSError, EOFError):
        raise  # Storage and input errors must stop the whole batch.
    except Exception as error:
        stage.update(status="error", error=f"{type(error).__name__}: {error}")
        print(f"  {state['question_id']} / {name}: {stage['error']}", file=sys.stderr)
    save()


def run_question(state, session, save, once, review):
    stages = state["stages"]
    question = state["question"]
    run_stage("solver", 1, lambda model: solver(question, model), state, session, save)
    if stages["solver"]["status"] == "error":
        for name in METHODS:
            stages[name].update(status="error", error="Shared Solver failed: " + stages["solver"]["error"])
        save()
        return
    initial = stages["solver"]["solution"]

    def team(model):
        feedback = checker(question, initial, model)
        stages["team"]["checker_feedback"] = feedback
        save()
        if feedback["needs_revision"]:
            return reviser(question, initial, feedback, model)
        return initial

    run_stage("answer_once", 0, lambda _: once(deepcopy(initial)), state, session, save)
    run_stage("self_review", 2, lambda model: review(question, deepcopy(initial), model), state, session, save)
    run_stage("team", 2, team, state, session, save)


def sum_known(values):
    values = list(values)
    return sum(values) if all(v is not None for v in values) else None


def export_results(directory, questions, config):
    """Include pending/error rows on partial runs, and never turn unknown usage into zero."""
    fields = ("split", "trial", "model", "prompt_version", "question_id", "approach", "status",
              "initial_answer", "initial_explanation", "final_answer", "final_explanation",
              "needs_revision", "feedback", "api_calls", "api_seconds", "input_tokens",
              "output_tokens", "total_tokens", "error")
    counts = Counter()
    with atomic_writer(directory / "results.csv") as stream, atomic_writer(directory / "results.jsonl") as lines:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for question in questions:
            path = directory / "records" / (question["question_id"] + ".json")
            state = read_json(path) if path.exists() else fresh_record(question)
            stages = state["stages"]
            initial = stages["solver"].get("solution", {})
            for name in METHODS:
                stage = stages[name]
                calls = stages["solver"]["calls"] + stage["calls"]
                final = stage.get("solution", {})
                feedback = stage.get("checker_feedback", {})
                seconds = sum_known(c.get("seconds") for c in calls)
                row = {k: config[k] for k in ("split", "trial", "model", "prompt_version")}
                row.update(question_id=question["question_id"], approach=name, status=stage["status"],
                           needs_revision=feedback.get("needs_revision"), feedback=feedback.get("feedback"),
                           api_calls=len(calls), api_seconds=round(seconds, 4) if seconds is not None else None,
                           error=stage.get("error"))
                for key, native in [("input_tokens", "promptTokenCount"),
                                    ("output_tokens", "candidatesTokenCount"), ("total_tokens", "totalTokenCount")]:
                    row[key] = sum_known(c.get("usage", {}).get(native) for c in calls)
                structured = dict(row, initial_solution=initial or None, final_solution=final or None)
                lines.write(json.dumps(structured, ensure_ascii=False) + "\n")
                writer.writerow(dict(row, initial_answer=initial.get("answer"),
                                     initial_explanation=initial.get("explanation"),
                                     final_answer=final.get("answer"), final_explanation=final.get("explanation")))
                counts[stage["status"]] += 1
    return counts


def run(args):
    path = ROOT / "data" / f"{args.split}_questions.jsonl"
    questions = load_questions(path)
    once, review = load_comparisons(args.comparisons, args.answer_once, args.self_review)
    if args.check:
        print(f"Verified {len(questions)} questions and both function signatures. No Gemini requests.")
        return 0
    directory = ROOT / "results" / "experiments" / args.split / args.trial
    if args.split == "evaluation" and args.trial == "trial_01":
        final_directory = ROOT / "results" / "final_experiment"
        if directory.is_dir() and not final_directory.exists():
            raise ValueError(f"Move {directory} to {final_directory} to resume the existing evaluation.")
        directory = final_directory
    records = directory / "records"
    records.mkdir(parents=True, exist_ok=True)
    config = {"schema_version": 1, "split": args.split, "trial": args.trial, "provider": "gemini",
              "model": MODEL, "max_output_tokens": TOKEN_CAP, "prompt_version": PROMPT_VERSION,
              "question_count": len(questions), "questions_sha256": digest(path),
              "agents_sha256": digest(ROOT / "agents.py"), "client_sha256": digest(ROOT / "model_client.py"),
              "comparisons_sha256": digest(args.comparisons), "answer_once": args.answer_once,
              "self_review": args.self_review}
    # A process-owned SQLite lock works on macOS, Windows and Linux and releases on exit.
    with closing(sqlite3.connect(directory / ".run.lock", timeout=0)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            raise RuntimeError(f"Could not lock this trial (another runner may be active): {error}") from error
        manifest = directory / "manifest.json"
        if manifest.exists():
            if read_json(manifest) != config:
                raise ValueError("Trial settings or source files changed. Restore them or use a different --trial.")
        else:
            save_json(manifest, config)
        session = Session(args.interval, args.max_calls)
        paused = False
        old_signal = signal.signal(signal.SIGINT, session.request_stop)
        try:
            for index, question in enumerate(questions, 1):
                if session.stopping:
                    raise Pause("Stopped by user.")
                record_path = records / (question["question_id"] + ".json")
                state = read_json(record_path) if record_path.exists() else fresh_record(question)
                if all(state["stages"][m]["status"] != "pending" for m in METHODS):
                    continue
                print(f"[{index}/{len(questions)}] {question['question_id']}", flush=True)
                run_question(state, session, lambda: save_json(record_path, state), once, review)
        except (Pause, KeyboardInterrupt) as error:
            print(f"Paused. {error or 'Interrupted.'} Rerun the command to resume.", file=sys.stderr)
            paused = True
        finally:
            signal.signal(signal.SIGINT, old_signal)
            counts = export_results(directory, questions, config)
            print(f"{counts['completed']} completed, {counts['error']} failed, {counts['pending']} pending. "
                  f"{session.new_calls} new request attempt(s).\nResults: {directory} (results.jsonl and results.csv)")
        return 2 if paused else int(counts["error"] > 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", choices=("dev", "evaluation"), required=True)
    parser.add_argument("--comparisons", type=Path, default=ROOT / "comparisons.py", help="Member 4's .py file")
    parser.add_argument("--answer-once", default="answer_once", help="Answer-once function name")
    parser.add_argument("--self-review", default="self_review", help="Self-review function name")
    parser.add_argument("--trial", default="trial_01", help="Same label resumes; a new label starts a fresh trial")
    parser.add_argument("--interval", type=float, default=5, help="Minimum seconds between requests (default 5)")
    parser.add_argument("--max-calls", type=int, help="Pause after this many new requests in this invocation")
    parser.add_argument("--check", action="store_true", help="Check data and function signatures offline, then exit")
    args = parser.parse_args()
    if not re.fullmatch(r"[\w-]+", args.trial):
        parser.error("--trial must contain only letters, numbers, underscores, or hyphens.")
    if not math.isfinite(args.interval) or args.interval < 0 or (args.max_calls is not None and args.max_calls < 0):
        parser.error("--interval and --max-calls must be nonnegative finite values.")
    try:
        return run(args)
    except (ImportError, ValueError, RuntimeError, OSError, EOFError) as error:
        print(f"Experiment stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
