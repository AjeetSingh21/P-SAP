# Training Kit

Train a model on **your** data, on your machine. The data never leaves it — you send back
only `build/audit.json` and `build/metrics.json`, which contain counts and rates, no rows.

## Run it

```
pip install -r requirements.txt

# 1. edit config.py  — point DATA_PATH at your file, map your column names
python audit.py     # <- do not skip this
python prep.py
python train.py
```

## Why the audit exists

`sample1000.xlsx` — the dataset the current MTP-1 model was re-tuned on — produced a
held-out score of **0.966 nature accuracy**. It looked like a strong result. It was not,
and nothing in the training run said so: the loss fell, the held-out number was high, and
the model was quietly cheating.

Point this kit's audit at that same file and it says:

```
[LEAK]  nature      LEAKY       label appears verbatim in the input text in 46% of rows
[DEGEN] count       DEGENERATE  87% of rows are '1'
[LEAK]  vehicles    LEAKY       label appears verbatim in the input text in 92% of rows
        repeated-opening rate: 97.1%   <-- text looks templated/generated

TRAIN AND REPORT ON : nothing — no target survived the audit.
```

The descriptions had been generated *from* the labels, so the answer was sitting inside
the question: *"There is an accident at **EGL** involving a **quarrel**"* → label
`QUARREL`, vehicle `EGL`. The model was copying, not reasoning. The tell only appeared
later, when it was run on real Delhi FIR text and the vehicle field collapsed.

That is a silent failure, and it is the expensive kind — you find out in the viva. So the
audit runs first, and `prep.py` **refuses to build a split** on a dataset where no target
survived. `--force` overrides it, and says out loud that the resulting score is inflated.

## What the audit checks

| Check | Fails when | Why it matters |
|---|---|---|
| **Leakage** | the label text appears inside the input in ≥20% of rows | the model can score by copying; the number is a lie |
| **Degeneracy** | one value covers ≥60% of rows | always guessing it already scores that well; accuracy is meaningless |
| **Templating** | the same opening words repeat across rows | the text is machine-generated, so it won't behave like real calls |
| **Duplicates** | identical inputs recur | they straddle the split and inflate the held-out score |
| **Evaluability** | a class has <5 rows | it cannot be both trained and scored |

It also reports whether you have `unit_id`, `timestamp`, `latitude`, `longitude`,
`hospital`. Those aren't for the model — they're for the coverage optimizer, and
**`unit_id` is the one to hope for**: the vehicle a human actually sent is a real expert
decision, and a few thousand of those are worth far more than waiting for operator
overrides to accumulate one at a time.

## What the training does differently

The original PSAP fine-tune emitted valid output on **0.7%** of its own training data. It
had learned to imitate the *style* of the reports rather than perform the task. Four fixes,
all applied here by default:

1. **Prompt-token masking** — loss on the response only (`labels=-100` across the prompt).
   This is the big one. Training on prompt+response teaches the model to continue the
   narrative instead of emitting the schema.
2. **A real held-out test set** the model never sees.
3. **LoRA r=16 across attention *and* MLP projections** — r=8 on attention alone couldn't
   override gemma-it's strong prose prior.
4. **Macro-F1 and the majority baseline printed next to accuracy** — an accuracy of 0.87 on
   a target that is 87% one value means the model learned nothing, and `train.py` says so.

## Sending results back

`build/audit.json` and `build/metrics.json` contain only aggregate numbers. Neither
contains any row of your data. Those two files are enough to tell you what the model can
honestly claim.
