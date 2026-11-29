# Quick start

Read READ_ME_FIRST.md, then TEAM_HANDOFF.md. The working code and all 29 original run files are included.

## Run offline code checks

From this folder, using Python 3.10 or later:

```bash
python3 -m unittest discover -s tests -v
```

The source code uses only the standard library. No API key is needed for these tests.

## Inspect a handwritten example

```bash
python3 try_one_question.py --example
```

This is a fixed illustration, not an AI run or evaluation result.

## Run one real practice example

```bash
python3 try_one_question.py --live --stage team --provider gemini --model gemini-3.1-flash-lite --index 1
```

Enter a key at the hidden prompt, or set GEMINI_API_KEY privately in your own terminal. The program does not save the key. Your account must have access to the requested model and enough quota. This command reads a practice question, never a reference answer.

Use --stage solver for one Solver call; --stage checker for a new Solver call followed by checking; --stage team for Solver, Checker, and at most one Reviser call. Each invocation starts a new run and saves a new JSON record. Index 0 through 19 selects a practice question.

## If Python on a Mac cannot verify a certificate

For Python installed from python.org, run Install Certificates.command in the Applications/Python folder matching the interpreter used by python3. See the official instructions: https://docs.python.org/3/using/mac.html . Keep HTTPS certificate verification enabled.

This package preserves Saiyada's original working connection client. It has the earlier general network-error message and a 90-second request timeout; it does not include the later --timeout option or diagnostic helper. No code update is needed to reproduce the successful runs. Diagnose any new failure before changing the model or experiment settings.

## Where to inspect the practice results

- results/practice_summary.json: verified counts and native usage/timing totals.
- results/practice_review.csv: the 20 paired answers and Checker decisions.
- results/practice_batch_manifest.json: exactly which 20 raw logs form the full v2 pass.
- outputs/: all original logs, including earlier pilots and the initial connection failure.

The earlier trials are history, not additional independent test questions. Do not pool different prompt versions into one accuracy score. All completed runs in this handoff are development runs; the final 100-question experiment remains for the team.

Dataset source: https://github.com/openai/grade-school-math . The MIT source license is included in GSM8K_LICENSE.txt. Data files are already prepared; prepare_questions.py reproduces their pinned selection if needed.
