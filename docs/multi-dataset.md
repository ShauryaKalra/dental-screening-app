# Training on several datasets

`ml/datasets.json` lists every training dataset. Train on all enabled ones with:

```
python -m ml.retrain --datasets --from-imagenet --head-epochs 5 --epochs 12
```

`--datasets` alone uses `ml/datasets.json`; give a path to use another file. `--data-root <folder>` still trains on one dataset. It produces a challenger only, never promoted.

## One entry per dataset

| field | meaning |
|---|---|
| `name`, `url`, `licence` | required, so the source and terms of every dataset are written down |
| `kind` | `folders` (class folders, like the Kaggle set) or `yolo_boxes` (images plus YOLO label files) |
| `root` | folder, relative to the project |
| `label` | `yolo_boxes` only: the class every boxed image gets. An image with no boxes is never used and never called healthy |
| `max_per_class` | most images this dataset may add to any one class, chosen with a seeded shuffle |
| `enabled` | false to keep the entry without using it |

A bad entry (missing licence, missing folder, repeated name, bad cap) stops the run before training starts.

## What it guards against

A dataset that holds one class in one camera style can teach the model the style instead of the finding. The first Zenodo trial (2,164 caries photos, uncapped) lowered calculus recall from 0.82 to 0.75 and made caries over-called. So:

- `max_per_class` limits how much one dataset can supply (Zenodo is capped at 500).
- Each dataset's held-out test photos are scored separately. The result is in `run.json` (`test_report.per_source`) and in the gate report under "Held-out photos from each training dataset". One dataset scoring far below the rest, or all its photos answered with one class, is the warning sign.
- Near-duplicates are still grouped across datasets, so the same picture in two datasets cannot land in both train and test.

## Adding a dataset

1. Download it under `external-datasets/` (git-ignored) with its licence text.
2. Add an entry with an honest `licence` and `url`.
3. Train a challenger, read the per-dataset table, and only then consider the gate result.

Current entries: the Kaggle oral-diseases set (`ANN data/`) and the Zenodo caries photos (CC BY 4.0, 6,313 images of which 2,164 have caries boxes).
