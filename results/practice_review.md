# Verified review of the 20-question v2 practice pass

This review was recomputed from the original JSON logs supplied in Saiyada's uploaded ZIP, not just the pasted console output. The exact batch list and source-file hashes are in practice_batch_manifest.json.

| Measure | Result |
| --- | ---: |
| Completed development questions | 20/20 |
| Initial Solver answers matching the reference | 19/20 (95%) |
| Final team answers matching the reference | 18/20 (90%) |
| Initially wrong answers corrected | 0 |
| Initially correct answers changed to wrong | 1 |
| Checker requests / Reviser calls | 1 / 1 |
| Recorded model calls | 41 |

The final team answers matched one fewer reference than the initial Solver answers. This development pass does not establish a general performance difference or final held-out accuracy.

## Pizza, index 5

The reference solution reads nine slices eaten as nine per person: (22 - 9 - 9) / 2 = 2 slices remaining per person. The Solver instead treated nine as the combined amount eaten and returned 6.5. The Checker accepted that reading. This is a reference mismatch involving wording, not an arithmetic failure under the chosen reading.

## Zoo, index 18

The reference uses per-enclosure capacities: 16 tigers + 80 zebras + 48 giraffes = 144. The initial Solver answer was 144. The Checker treated four tigers as the collective total while retaining per-enclosure counts for the other species. The Reviser followed the criticism and returned 132. Against the reference, this is a harmful correction. Document the ambiguity and consistency issue rather than hiding the case.

## Recorded usage and time

The provider usage objects report 10,630 input tokens and 3,234 candidate-output tokens, for 13,864 total tokens across 41 calls. The sum of per-call client timers is 172.9775 seconds. This excludes between-question pauses and is not the batch wall-clock duration. It is not a billing statement.

All batch records request gemini-3.1-flash-lite with a 4096-token output cap. Every completed call reports the same resolved model ID. The recorded prompts match the supplied v2 agent file for each role. AI inputs contain the questions and model proposals/feedback, with no reference-answer fields.

## How to use these findings

The shared v2 roles and prepared data are ready for team integration. Member 2 builds complete runs, Member 4 adds comparison methods, and Member 3 scores the fixed set and analyses corrections, newly introduced errors, time, and usage.

Keep this pass as development evidence. If instructions are revised further, use a new version and apply the shared Solver change consistently. Fix the final configuration before using the untouched 100-question set. Keep original labels for the primary score and discuss ambiguous cases transparently.
