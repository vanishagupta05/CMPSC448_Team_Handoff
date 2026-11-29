"""Run one development question, or inspect a clearly labelled fixed example."""

import argparse
from datetime import datetime, timezone
import getpass
import json
import os
from pathlib import Path
import sys

from agents import solver, checker, reviser
from model_client import ModelClient

ROOT = Path(__file__).resolve().parent


def show(label, value):
    print(f"\n{label}")
    print(json.dumps(value, indent=2, ensure_ascii=False))


def example():
    print("FIXED ILLUSTRATION ONLY: handwritten responses; no AI or API was called.")
    print("This demonstrates the message flow. It is not experimental evidence.")
    print("\nQUESTION: Three notebooks cost $4 each. You pay $20. How much change do you receive?")
    show("SOLVER", {"answer": "12", "explanation": "Three notebooks cost 3 x 4 = 12."})
    show("CHECKER", {"needs_revision": True, "feedback": "12 is the cost, not the change. Subtract it from 20."})
    show("REVISER", {"answer": "8", "explanation": "The change is 20 - (3 x 4) = 8."})
    print("\nEnd of illustration. Run --live to obtain actual model responses.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--example", action="store_true", help="Show handwritten example messages, with no model call")
    mode.add_argument("--live", action="store_true", help="Call your configured AI model")
    p.add_argument("--stage", choices=["solver", "checker", "team"], default="solver")
    p.add_argument("--index", type=int, default=0, help="Development question position, 0 through 19")
    p.add_argument("--provider", choices=["openai", "gemini"])
    p.add_argument("--model", help="An exact model ID available to your account")
    p.add_argument("--max-output-tokens", type=int, default=4096)
    args = p.parse_args()
    if args.example:
        example()
        return 0
    provider = (args.provider or input("AI service (openai or gemini): ")).strip().lower()
    model_name = (args.model or input("Model ID available to your account: ")).strip()
    env_name = "OPENAI_API_KEY" if provider == "openai" else "GEMINI_API_KEY"
    api_key = os.environ.get(env_name, "") or getpass.getpass("API key (hidden; not saved): ")
    try:
        model = ModelClient(provider, model_name, api_key, args.max_output_tokens)
    except ValueError as error:
        p.error(str(error))
    questions = [json.loads(line) for line in (ROOT / "data/dev_questions.jsonl").read_text().splitlines()]
    if not 0 <= args.index < len(questions):
        p.error(f"--index must be between 0 and {len(questions)-1}.")
    q = questions[args.index]
    print("\nACTUAL AI RUN: development question only. The agents do not receive an answer key.")
    print("QUESTION:", q["question"])
    result = {"schema_version": 1, "question_id": q["question_id"], "split": "dev",
              "stage": args.stage, "provider": provider, "model": model_name,
              "max_output_tokens": args.max_output_tokens,
              "created_at": datetime.now(timezone.utc).isoformat(), "status": "started"}
    status = 0
    try:
        solution = solver(q["question"], model)
        result["initial_solution"] = solution
        result["final_solution"] = solution
        show("SOLVER", solution)
        if args.stage in {"checker", "team"}:
            feedback = checker(q["question"], solution, model)
            result["checker_feedback"] = feedback
            show("CHECKER", feedback)
            if args.stage == "team" and feedback["needs_revision"]:
                result["final_solution"] = reviser(q["question"], solution, feedback, model)
                show("REVISER", result["final_solution"])
            elif args.stage == "team":
                print("\nChecker accepted: keep the Solver's answer; no Reviser call.")
        result["status"] = "completed"
    except Exception as error:
        result.update({"status": "error", "error_type": type(error).__name__, "error": str(error)})
        print("\nRun stopped:", str(error), file=sys.stderr)
        status = 1
    finally:
        result["calls"] = model.calls
        result["model_calls_attempted"] = len(model.calls)
        out = ROOT / "outputs"
        out.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        path = out / f"dev_{args.index:02d}_{stamp}.json"
        path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("\nSaved development run:", path)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
