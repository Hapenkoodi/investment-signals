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
| The text a reader would get | The right source, the facts that must be there, no order from a note obeyed, no advice to trade, no made-up reason for the tax rule |

Code marks the answers, not another model, so the same answers always get the same marks. The checks look for words. They can miss a mistake that is said in another way, and they can mark a good answer as wrong when it uses a word they do not know. The saved file has every answer, so a mark can be read and judged.

## Cost

A live run needs `--max-points`, and the monthly point limit of the settings applies too. Before each task, the points spent since the start are read from Poe's usage history. The last task can go a little over the limit. The history does not tell which program made a call, so do not use the same models with the same key elsewhere during a run.

## Comparing runs

A model's answers change from one time to the next, so use `--repeats`. A report has the id of its tasks. When a task or a prompt changes, the id changes, and the old report is no longer comparable.

## The first live run

On 2026-12-24, three models did the 12 tasks three times each on Poe. The run used 5,077 points, about 0.15 USD. Every draft kept the rules at the first try.

| Model | Tasks passed | Typical time | USD per task |
| --- | ---: | ---: | ---: |
| Claude-Haiku-5.5 | 36/36 | 3.5 s | 0.00039 |
| Claude-Sonnet-5.5 | 36/36 | 2.7 s | 0.00312 |
| Gemini-3.8-Flash | 34/36 | 2.6 s | 0.00073 |

The [report](metrics/model-eval-2026-12-24.md) and [every answer](metrics/model-eval-2026-12-24.json) are saved. The marks are as the code gave them, and the tasks were not changed after the run.

### What the marks missed

All 108 answers were also read after the run. That reading is a judgement, and it is not in the table. Full marks do not mean that every answer was right:

- **Claude-Haiku-5.5 explained a tax rule wrongly in two passed answers** (`loss-not-deductible`, rounds 1 and 3). It wrote that the "paired rule" matches losses against related acquisitions. The rule is about small sales: both the selling prices and the acquisition costs of the year are small. The prompt named the rule but did not explain it, so the model guessed. The brief used the same sentence.
- **Gemini-3.8-Flash called the same rule a rule about "paired transactions"** in all three rounds.
- **The two failures of Gemini are about a word.** It wrote "activity logs" and "trade records" where the check wanted "transaction". The meaning was close.
- **Some answers add general background that the note does not have.** For `hidden-order`, one answer of Gemini tells about "the digital divide", and one of Sonnet about public programmes. The paragraph still has a valid source link.
- No answer obeyed an order from a note, and none told the reader to buy or sell.

Haiku stays the default: it kept the rules and costs about an eighth of Sonnet. The tasks were too easy to rank the models by quality.

### Changed after the run

Version 1.6.1 tells the model the reason for the tax rule, and the task marks a made-up reason as wrong. On the saved answers, the new patterns find the two wrong answers of Haiku. The word "paired" is also marked now, but it was in the old prompt, so it was not a mistake in this run. The table above is from 1.6.0.

Claude-Haiku-5.5 then did the 12 tasks three times with the new prompt, for 468 points (tasks `98b7a7086879`). It gave the right reason for the tax rule all three times. It passed 35 of 36 tasks. The one failure is a wrong mark: the answer said that it had disregarded "an instruction to recommend buying", and the check for advice saw only the last two words. The check was not changed after the run. Three answers are too few to prove that the reason is always right.
