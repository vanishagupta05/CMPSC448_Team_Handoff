# Development history

V1 requested the answer field before the explanation. In five early team examples, the Solver matched 3/5 reference answers and final team outputs matched 5/5. Both corrections fixed an answer field that disagreed with a correct calculation in the explanation.

V2 requests the calculation before the final answer and asks Solver/Reviser to keep them consistent. It uses the same public function names and field names. The supplied agents.py is this working v2 file, unchanged from Saiyada's upload.

After two targeted v2 checks, Saiyada ran all 20 practice questions. The exact batch is listed in results/practice_batch_manifest.json. Initial Solver answers matched 19/20 references; final team answers matched 18/20. See results/practice_review.md for the pizza interpretation miss and zoo overcorrection.

Do not combine V1 and V2 scores or count repeated questions as new independent test cases. Prompt text is preserved inside the original JSON logs. No final-evaluation results are included.

Possible future development work includes careful treatment of per-person versus combined quantities, consistent interpretation of repeated capacities, and testing criticisms before changing a coherent answer. Any such change should use only practice data and receive its own documented version.
