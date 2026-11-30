from copy import deepcopy

from agents import (ANSWER_SCHEMA, CHECK_SCHEMA, SOLVER_INSTRUCTIONS,
                    validate_answer, validate_check)

REVIEW_ADDENDUM = """

TASK: self-review. Check your earlier solution below. Work out the correct
answer yourself first, and don't accept it just because it's yours. Return
JSON with needs_revision (true or false) and feedback."""

REVISE_ADDENDUM = """

TASK: revise using your own review feedback. If the feedback is wrong, keep
your original answer. Return JSON with explanation first and answer last."""


def answer_once(initial_solution):
    return deepcopy(validate_answer(initial_solution))


def self_review(question, initial_solution, model):
    initial = validate_answer(initial_solution)

    # Extra call 1: review
    review = validate_check(model.complete_json(
        "solver", SOLVER_INSTRUCTIONS + REVIEW_ADDENDUM,
        {"question": question, "your_earlier_solution": initial},
        CHECK_SCHEMA))
    if not review["needs_revision"]:
        return deepcopy(initial)

    # Extra call 2: revision
    return validate_answer(model.complete_json(
        "solver", SOLVER_INSTRUCTIONS + REVISE_ADDENDUM,
        {"question": question, "your_earlier_solution": initial,
         "your_review_feedback": review},
        ANSWER_SCHEMA))