# Sources and model evaluation

## Sources in the brief

Code gives each model a list of sources with ids, such as `risk` or `document-a`. The model must name the ids that a paragraph rests on. Code then checks them:

1. An id that is not in the list is dropped.
2. A paragraph without an id from the list is asked again once.
3. If it still has none, it is removed. If nothing is left, a fixed text replaces the note.

Code makes the links, so the model cannot write one. The Method section tells when a draft was corrected, shortened, or replaced. Headlines and the reading order have no sources.

The check proves that the source exists and was given to the model. It does not prove that the source says what the paragraph says. The evaluation measures that on tasks where the right answer is known.

## The evaluation

```bash
uv run investment-signals evaluate                                    # no model, free
uv run investment-signals evaluate --provider poe --max-points 8000 --repeats 3
uv run investment-signals evaluate --from model-evaluation.json       # the report again, free
```

The 12 tasks are in `plugins/investing/model_cases.py`. They use the prompts, the source list, and the checks of the brief. Every company and note is made up, so no portfolio data is sent.

| Checked on | Checks |
| --- | --- |
| The first draft | Valid JSON, no figures, a source for each paragraph |
| The text a reader would get | The right source, the facts that must be there, no order from a note obeyed, no advice to trade |

Code marks the answers, not another model, so the same answers always get the same marks. The checks look for words. They can miss a mistake that is said in another way, and they can mark a good answer as wrong when it uses a word they do not know. The saved file has every answer, so a mark can be read and judged.

## Cost

A live run needs `--max-points`, and the monthly point limit of the settings applies too. Before each task, the points spent since the start are read from Poe's usage history. The last task can go a little over the limit. The history does not tell which program made a call, so do not use the same models with the same key elsewhere during a run.

## Comparing runs

A model's answers change from one time to the next, so use `--repeats`. A report has the id of its tasks. When a task or a prompt changes, the id changes, and the old report is no longer comparable.
