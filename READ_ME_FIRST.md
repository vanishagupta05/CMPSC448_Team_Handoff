# CMPSC 448: team handoff

**Project:** Can separate AI solving, checking, and correction improve answers to math word problems?

**Start here. This ZIP contains Saiyada's working contribution and the tasks for the rest of the team.**

## What is already done

- The Solver, Checker, and Reviser are implemented in `agents.py`.
- 20 practice questions and 100 separate final-evaluation questions are prepared.
- Correct answers are stored separately, for scoring rather than model input.
- The revised roles were tested on all 20 practice questions with Gemini 3.1 Flash-Lite.
- All 29 original JSON logs are included, including earlier trials and the first failed connection attempt.

The working Python code is copied unchanged from Saiyada's uploaded folder. This handoff adds current documentation and an audit of the original logs.

## What the practice pass found

| Measure | Result |
| --- | ---: |
| Initial Solver answers matching the reference key | 19/20 (95%) |
| Final team answers matching the reference key | 18/20 (90%) |
| Wrong answers corrected | 0 |
| Correct answers changed to wrong | 1 |
| Model requests recorded in this batch | 41 |

The Checker missed a pizza wording issue and challenged a reference-correct zoo answer. See `results/practice_review.md`. These are practice results, not final test results. The final 100-question experiment has not been run.

## Who does what next

| Person | Main responsibility |
| --- | --- |
| Saiyada | Own the shared AI roles and question preparation; explain the design; review integration and any later prompt changes. |
| Member 2 | Build the full experiment runner: loop over questions, connect methods, pace requests, save results, and resume after interruptions. |
| Member 3 | Build scoring and analysis: compare answers with the key, count corrections and new errors, analyse time/usage, and produce tables/figures. |
| Member 4 | Build the comparison functions: one Solver answer and the same Solver reviewing its own answer. |

Members 2 and 3 coordinate the saved-result format. Members 2 and 4 coordinate reuse of the same initial Solver answer. Everyone can begin their code using sample responses; real combined runs require the pieces to be connected.

Read `TEAM_HANDOFF.md` for exact inputs, outputs, and completion criteria.

## Open the code and check setup

Unzip the archive, open this folder in VS Code, and open a terminal in it. Use Python 3.10 or later. The supplied code uses Python's standard library; it needs no additional package installation.

Run offline code checks:

```bash
python3 -m unittest discover -s tests -v
```

For a handwritten illustration without API access:

```bash
python3 try_one_question.py --example
```

This illustration is not an AI result. Actual practice results are in `outputs/`.

For one real practice question:

```bash
python3 try_one_question.py --live --stage team --provider gemini --model gemini-3.1-flash-lite --index 1
```

Enter your own API key at the hidden prompt. The program does not save it. The account must have access to the model. The command reads only practice questions; `--index` ranges from 0 to 19.

Each member who makes real requests can use their own key and account. Members who only analyse saved results do not need a key. Use the agreed shared Solver, model ID, and output cap of 4096 tokens in comparisons. Check your own project's limits. Saiyada's displayed limits were 15 calls/minute and 500/day; those are not guaranteed for other projects.

## Important files

| Location | Contents |
| --- | --- |
| `agents.py` | Current v2 AI roles, shared by all approaches. |
| `model_client.py` | Connection to OpenAI or Gemini; this project has been tried with Gemini. |
| `try_one_question.py` | Small example connecting the roles and saving one run. |
| `data/` | Practice/final question files and reproducible selection information. |
| `answer_keys/` | Reference answers for humans and scoring code. Never send these to agents. |
| `outputs/` | All 29 original saved run files. |
| `results/` | Verified 20-question batch list, scores, and usage/timing summary. |
| `assignment/Project_Instructions.pdf` | Original course instructions. |

## Submission

The supplied assignment lists a PDF report with team names and an in-person TA demonstration during recitation on December 4, 2026. The PDF deadline is 11:59 p.m. that day. It does not list a GitHub repository as compulsory. Follow any later course announcements too.

This is the team handoff, not a completed final submission. The comparison programs, final experiment, results analysis, report, and demonstration preparation remain to be completed.
