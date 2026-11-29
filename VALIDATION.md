# Handoff validation

Prepared November 26, 2026 from Saiyada's uploaded working ZIP.

- The five Python source/test files listed in results/working_code_sha256.json are byte-identical to the upload.
- All 29 original JSON logs are preserved byte for byte, including the first failed connection attempt.
- The prepared question files, reference keys, selection information, and source license are preserved.
- The packaged code passed its 12 offline unittest methods.
- The handwritten --example command ran successfully without a model request.
- The 20-run v2 batch was independently checked against the original JSON logs and reference key: Solver 19/20, final team 18/20.
- Recorded model settings and actual prompts match the supplied agents for every call in that batch.
- Reference-answer fields were absent from model inputs in those records.
- Batch native token totals and per-call timers were recomputed from the logs; detailed values are in results/practice_summary.json.
- Text files were checked for common API-key/private-key patterns; no matches were found. No private key file is part of this handoff.
- No authenticated live model request was made while preparing this handoff.

The program is a working starting contribution, with documented model errors. The complete comparison runner, scoring/analysis implementation, final 100-question experiment, report, and demonstration preparation remain team tasks.
