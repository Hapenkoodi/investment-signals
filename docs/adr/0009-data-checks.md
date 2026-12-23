# 0009. Data checks report and never repair

## Status

Accepted

## Context

A wrong or old input gives a wrong figure that looks like any other. One old price even moves the value of the whole portfolio to an earlier day, because every holding is valued on the last day that all prices reach. Nothing on the pages told this. Prices come from a free source, and trades from files that a person exports.

## Decision

The rules are named Pandera checks on tables, in one module with no file or network access. They read the same saved data as the dashboard and report findings. They do not change, fill in, or leave out anything, and no figure depends on them.

An error means that a figure can be wrong or missing. A warning is unusual but possible, and only the owner knows which. So a warning can be marked as correct and an error cannot. The mark is saved with the value it was given for, and another value is a new finding.

Each key figure has a page that reads its inputs from the saved data again, adds them up on their own, and compares the sum with the figure.

## Consequences

A finding stays until the data or the owner settles it. The limits are fixed in code, so a volatile share gives several warnings that have to be marked. pandas is now a direct dependency. The app takes about half a second longer to start.
