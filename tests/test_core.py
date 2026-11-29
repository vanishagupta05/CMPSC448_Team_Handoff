"""Offline checks of contracts, branching, data separation, and API failures."""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agents import solver, checker, reviser, validate_answer, validate_check
from model_client import ModelClient
import try_one_question

ROOT = Path(__file__).resolve().parents[1]


class ScriptedModel:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def complete_json(self, role, instructions, payload, schema):
        self.calls.append({"role": role, "input": payload})
        return next(self.responses)


class RoleTests(unittest.TestCase):
    def test_roles_exchange_proposal_and_feedback_without_reference(self):
        model = ScriptedModel([
            {"answer": "12", "explanation": "Cost is 12."},
            {"needs_revision": True, "feedback": "The question asks for change."},
            {"answer": "8", "explanation": "20 - 12 = 8."},
        ])
        q = "Three notebooks cost $4 each; pay $20; find change."
        initial = solver(q, model)
        feedback = checker(q, initial, model)
        final = reviser(q, initial, feedback, model)
        self.assertEqual(final["answer"], "8")
        self.assertEqual([x["role"] for x in model.calls], ["solver", "checker", "reviser"])
        self.assertEqual(model.calls[1]["input"]["proposed_solution"], initial)
        self.assertEqual(model.calls[2]["input"]["checker_feedback"], feedback)
        self.assertNotIn("correct_answer", json.dumps(model.calls))

    def test_question_object_cannot_accidentally_pass_an_answer_key(self):
        with self.assertRaises(ValueError):
            solver({"question": "1+1?", "correct_answer": "2"}, ScriptedModel([]))

    def test_checker_rejects_text_boolean(self):
        with self.assertRaises(ValueError):
            validate_check({"needs_revision": "false", "feedback": "Looks fine."})

    def test_non_numeric_and_non_finite_answers_are_rejected(self):
        for answer in ["eight", "NaN", "Infinity", "$8"]:
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                validate_answer({"answer": answer, "explanation": "Example."})

    def test_answer_key_field_in_proposal_is_rejected(self):
        with self.assertRaises(ValueError):
            checker("Question?", {"answer": "8", "explanation": "Example.",
                                  "correct_answer": "8"}, ScriptedModel([]))


class ConnectionTests(unittest.TestCase):
    def test_openai_completed_json_is_extracted_and_key_not_logged(self):
        native = {"status": "completed", "id": "example-id", "model": "example-model",
                  "output": [{"content": [{"type": "output_text", "text": '{"answer":"8","explanation":"20-12=8"}'}]}],
                  "usage": {"input_tokens": 10, "output_tokens": 12}}
        client = ModelClient("openai", "example-model", "FAKE_TEST_KEY")
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(native).encode())):
            self.assertEqual(solver("Example question", client)["answer"], "8")
        self.assertNotIn("FAKE_TEST_KEY", json.dumps(client.calls))
        self.assertEqual(client.calls[0]["usage"]["output_tokens"], 12)

    def test_openai_refusal_and_incomplete_output_raise_errors(self):
        for native in [{"status": "incomplete"}, {"status": "completed", "output": [
            {"content": [{"type": "refusal", "refusal": "Example refusal"}]}]}]:
            with self.subTest(native=native), self.assertRaises(RuntimeError):
                ModelClient("openai", "example", "fake")._extract(native)

    def test_gemini_excludes_thought_blocks_and_records_usage(self):
        native = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
            {"thought": True, "text": "private thought"},
            {"text": '{"answer":"8","explanation":"20-12=8"}'}]}}],
                  "modelVersion": "example-version", "usageMetadata": {"totalTokenCount": 30}}
        client = ModelClient("gemini", "example", "FAKE_TEST_KEY")
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(native).encode())):
            self.assertEqual(solver("Example question", client)["answer"], "8")
        self.assertNotIn("private thought", json.dumps(client.calls))
        self.assertNotIn("FAKE_TEST_KEY", json.dumps(client.calls))

    def test_blocked_gemini_and_invalid_json_stop_run(self):
        with self.assertRaises(RuntimeError):
            ModelClient("gemini", "example", "fake")._extract({"candidates": []})
        native = {"status": "completed", "output": [{"content": [{"type": "output_text", "text": "not JSON"}]}]}
        client = ModelClient("openai", "example", "fake")
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(native).encode())):
            with self.assertRaises(ValueError):
                solver("Question", client)
        self.assertEqual(client.calls[0]["status"], "error")

    def test_incomplete_response_retains_usage_for_failure_accounting(self):
        native = {"status": "incomplete", "id": "example-id", "model": "example-model",
                  "usage": {"input_tokens": 10, "output_tokens": 100}}
        client = ModelClient("openai", "example-model", "fake")
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(native).encode())):
            with self.assertRaises(RuntimeError):
                solver("Question", client)
        self.assertEqual(client.calls[0]["usage"]["output_tokens"], 100)
        self.assertEqual(client.calls[0]["status"], "error")


class DataAndFlowTests(unittest.TestCase):
    def test_dataset_has_exact_counts_separate_keys_and_no_overlap(self):
        import hashlib
        manifest = json.loads((ROOT / "data/selection_manifest.json").read_text())
        seen = set()
        for split, count in [("dev", 20), ("evaluation", 100)]:
            path = ROOT / "data" / f"{split}_questions.jsonl"
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            keys = json.loads((ROOT / "answer_keys" / f"{split}_answers.json").read_text())
            self.assertEqual(len(rows), count)
            self.assertEqual(set(keys), {q["question_id"] for q in rows})
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),
                             manifest["selections"][split]["question_file_sha256"])
            for row in rows:
                self.assertEqual(set(row), {"question_id", "question"})
                text = " ".join(row["question"].split()).casefold()
                self.assertNotIn(text, seen)
                seen.add(text)

    def test_team_stops_after_accept_or_one_revision(self):
        for revise in [False, True]:
            with self.subTest(revise=revise), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / "data").mkdir()
                (root / "data/dev_questions.jsonl").write_text('{"question_id":"example","question":"Example question"}\n')
                responses = [{"answer": "12", "explanation": "Example initial."},
                             {"needs_revision": revise, "feedback": "Example feedback."}]
                if revise:
                    responses.append({"answer": "8", "explanation": "Example correction."})
                model = ScriptedModel(responses)
                with patch.object(try_one_question, "ROOT", root), \
                     patch.object(try_one_question, "ModelClient", return_value=model), \
                     patch.dict("os.environ", {"OPENAI_API_KEY": "FAKE_TEST_KEY"}), \
                     patch("sys.argv", ["try_one_question.py", "--live", "--stage", "team",
                                        "--provider", "openai", "--model", "example"]), \
                     contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(try_one_question.main(), 0)
                records = list((root / "outputs").glob("*.json"))
                self.assertEqual(len(records), 1)
                result = json.loads(records[0].read_text())
                self.assertEqual(result["model_calls_attempted"], 3 if revise else 2)
                self.assertEqual(result["final_solution"]["answer"], "8" if revise else "12")


if __name__ == "__main__":
    unittest.main()
