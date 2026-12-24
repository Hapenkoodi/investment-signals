# ADR 0011: Checked sources and an evaluation without a judge model

## Status

Accepted, 24 December 2026.

## Context

The model writes prose and never figures (ADR 0001). A reader could still not see what a paragraph rested on, and the choice of the default model rested on one run per model.

## Decision

- The model returns the ids of its sources, and code checks them against the list it gave. Code writes the links.
- The evaluation uses the prompts and checks of the brief, with made-up tasks whose right answer is known. Code marks the answers.
- No evaluation library is added. Inspect and DeepEval would bring many packages, and their main gain here would be a judge model. That would cost points on each run and would itself need checking.

## Consequences

- A wrong source from the list passes in a brief. Only the evaluation catches it.
- Word checks are strict and simple. They are repeatable, but they do not understand a text.
- Models get longer prompts and answers, so a brief costs a little more than before.
