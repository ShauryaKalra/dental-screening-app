# Model comparison: the calculus fix (2026-10-21)

**Trigger:** a real calculus photo was shown as "possible signs of tooth decay, model confidence 100%".

**Verdict so far:** a better-trained challenger exists, `mobilenetv2-imagenet-r20261021-4d5038`. It is registered as a challenger with gate verdict `recommend` (see below). **It was promoted by the owner on 2026-10-21** with a gate override (the gate could only recommend on a dev set). Undo with `python -m ml.registry rollback`.

## Why the old model was weak on calculus

A data problem, not an app bug (details in [learning-loop.md](learning-loop.md)):

- The dataset's 1,296 calculus photos are only 151 distinct pictures. The notebook's duplicate grouping chained look-alike photos into one 2,354-image group (17% of the data, all five classes), which was dropped as a "label conflict". **The model learned calculus from 91 distinct pictures.**
- 757 of the 1,296 calculus photos are also filed under gingivitis in the dataset, so some calculus photos are inherently ambiguous.

## What changed in the challenger

- Corrected data protocol: tight duplicate grouping (no chaining), all copies of each group kept, group-level split, leak exclusion instead of merging. Calculus: 91 to 178 distinct training pictures. Gingivitis: 206 to 503.
- Trained from ImageNet weights with the notebook's two stages (5 head epochs, then 12 full, early stopping), seed 42.
- Calibrated: one temperature (1.4) fitted on validation data and stored in the checkpoint. The API divides logits by it. It never changes which class wins.

## Results (held-out photos from the original dataset)

Same test split for both models: 1,425 images, no look-alike of any of them was trained on by the challenger.

| | champion | challenger |
|---|---|---|
| **All test images**, macro-F1 | 0.949 | 0.952 |
| calculus recall | 0.753 | 0.790 |
| gingivitis recall | 0.945 | 0.975 |
| caries recall | 0.992 | 0.972 |
| discoloration recall | 0.993 | 0.980 |
| ulcer recall | 1.000 | 0.998 |
| confidence when wrong | 0.79 | 0.73 |

**Only images the champion cannot have trained on** (264 images the notebook discarded, so this is the fair comparison):

| | champion | challenger |
|---|---|---|
| macro-F1 | 0.896 | 0.953 |
| calculus recall (45 images) | 0.711 | 0.889 |
| gingivitis recall (138 images) | 0.957 | 0.986 |
| discoloration recall (39 images) | 1.000 | 0.949 |
| expected calibration error | 0.045 | 0.017 |

Reproduce with `python scripts/compare_champion.py ml/artifacts/versions/mobilenetv2-imagenet-r20261021-4d5038/model.pt`.

## Honest caveats

- **Trade-off:** caries and discoloration recall are 1 to 2 points lower on the full test set (a 5-point dip on the small fair subset, 2 images).
- **Gate:** on the DEV golden set (147 images) the gate says `recommend`, macro-F1 0.944 against 0.943, largest recall drop 0.033 (caries). A dev set is capped at `recommend` by design, and the margin is razor thin. That set is not dentist-labelled, not phone photos, and some of its images may have been in the champion's training data.
- **Through the API on that set**, most dataset thumbnails are rejected by the 224px minimum-size check in both runs, so only 19 calculus photos reach the model there. On those, the champion got 17 and the challenger 15 right (plus one "inconclusive"). That is a small, champion-friendly sample, and it disagrees with the larger comparison above. Treat the question as open until it is tested on real phone photos.
- **Non-tooth images** (a pie chart, a checkerboard) now come out as "inconclusive" because calibrated confidence falls below `MIN_CONFIDENCE`, where the old model gave confident findings. That is a side effect, not a real out-of-distribution check: a differently confident chart can still slip through.
- **Not a diagnosis, and no model here can fully resolve calculus vs gingivitis:** the dataset itself files the same pictures under both.

## To promote, or not

```
python -m ml.registry promote mobilenetv2-imagenet-r20261021-4d5038 --override-gate "your reason"
python -m ml.registry rollback        # one command to undo
```
