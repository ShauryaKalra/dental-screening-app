# The learning loop

The model improves from new photos, but never on its own. New photos have no ground truth, so training on the model's own guesses would only reinforce its mistakes, and a bad or malicious upload could poison it. So the loop is controlled, and a person decides what ships.

```
opt-in photo -> reviewer labels it -> manifest -> retrain (challenger) -> gate on golden set -> YOU promote -> monitor
```

## What each step does, and what stops it going wrong

| Step | Command or place | Guard |
|---|---|---|
| Collect | the app, only with the separate opt-in | no consent record with `model_improvement`, no photo is kept |
| Review | `/reviewer` (needs `REVIEWER_PASSWORD`) | `REVIEWERS_REQUIRED` reviewers must agree (1 now, 2 later). `unclear` rejects a photo. The model's guess is shown but never used as a label |
| Manifest | `python -m ml.build_manifest` | only agreed, consented, undeleted photos. Near-duplicates and one contributor's photos stay on one side of the split. Look-alikes of golden images are dropped. Same picture with two labels is dropped |
| Retrain | `python -m ml.retrain --data-root "ANN data"` | fine-tunes from the champion on the original dataset plus the manifest. Seeded. Can add classes such as `healthy`. Records every photo id it used. Produces a challenger only |
| Golden set | `python -m ml.golden seed <folder> --checkpoint ml/artifacts/mobilenetv2_dental.pt` | add-only, versioned, hash-chained. `python -m ml.golden verify` detects any edit, removal or swap |
| Gate | `python -m ml.gate <version>` (also run after retrain) | challenger must beat the champion's macro-F1 and no class recall may drop by more than `GATE_MAX_RECALL_DROP` (0.05). Under 100 golden photos it can only recommend |
| Promote | `python -m ml.registry promote <version>` | refuses unless the gate passed, or you give `--override-gate "reason"` (recorded). Refuses a model the API cannot serve |
| Roll back | `python -m ml.registry rollback`, or set `ACTIVE_MODEL=<version>` | one change, then restart the API |
| Monitor | the reviewer page overview, or `python -m backend.app.monitor` | aggregate counts only. Flags a shift in class mix, inconclusive rate or mean confidence |

A retrain is **due** after `RETRAIN_MIN_NEW` new reviewed photos (100) or `RETRAIN_MAX_AGE_DAYS` (30) since the last model if there is anything new. `python -m ml.retrain --data-root ... --if-due` exits quietly when it is not due, so it can run on a schedule. It still only ever produces a challenger.

## Seeding the golden set (do this before the first retrain)

Put 30 to 50 of your own phone photos in folders named by label:

```
golden-seed/caries/*.jpg   golden-seed/calculus/*.jpg   golden-seed/healthy/*.jpg   golden-seed/not_a_teeth_photo/*.jpg ...
```

The labels must come from a dentist. Then `python -m ml.golden seed golden-seed --checkpoint ml/artifacts/mobilenetv2_dental.pt`. Photos are re-encoded, so EXIF and GPS are removed. Grow it later with the same command (a new version). The images live in `ml/golden/images/` (git-ignored); the version files in `ml/golden/versions/` record hashes and labels. **Until there are 100 golden photos the gate can only recommend**, so your promotion would be an override with a written reason.

## The data protocol (why the original model was weak on calculus)

A real calculus photo was shown as "tooth decay, 100%". Tracing it back found a data problem, not a bug in the app:

- The dataset is full of near-duplicate copies: 1,296 calculus photos are only 151 distinct pictures, and 2,349 gingivitis photos are 270.
- The course notebook grouped near-duplicates with single-link at 6 bits. Single-link chains look-alike photos together (A is close to B, B to C, so A, B and C become "the same"), and at 6 bits that produced **one group of 2,354 images, 17% of the dataset, spanning all five classes**. Because that group had several labels, it was dropped as a "label conflict", along with 710 calculus and 1,212 gingivitis photos. The model was left with **91 distinct calculus pictures** to learn from.
- The notebook also kept one image per group and discarded the other copies.

`ml/retrain.py` now uses the corrected protocol (`ml/data.py`: `clean_group_ids`, `group_split`, `leak_mask`):
1. Group copies of the same picture tightly (2 bits), so nothing chains. The biggest group is 161 images, not 2,354.
2. Drop a group only if its members truly carry different labels (the same picture filed under two classes). That is 1,639 images, about half of what the chained blob took.
3. Keep every image of every other group. Split whole groups into train, validation and test, keeping each class's share.
4. Keep held-out data clean without merging: anything in train or validation within 6 bits of a held-out image is removed from training.

Effect on distinct training pictures: calculus 91 to 178, gingivitis 206 to 503, and 1,246 images come back from the discarded blob. What stays hard is real: 757 of the 1,296 calculus photos are the same pictures filed under gingivitis too. A photo with tartar and inflamed gums genuinely is both, and a single-label classifier has to pick one.

**Calibration.** The original model reports near-100% confidence even when wrong. `ml/retrain.py` now fits one temperature on the validation set and stores it in the checkpoint. The API and the gate divide the logits by it before the softmax, which softens over-confident answers and never changes which class wins. The original model has no temperature (1.0), so it is served exactly as before.

`python scripts/compare_champion.py <checkpoint>` compares a challenger with the champion on the same held-out photos, and also on the images the champion cannot have trained on (the ones the notebook threw away), so a win is not an accident of who trained on what.

## The dev golden set (for testing the gate before real photos exist)

`ml/golden-dev/` holds 134 images (30 per class, fewer for the two rare classes: 14 calculus, 30 gingivitis of 31 available) sampled from the original dataset's retraining test split: `make golden-dev` (or `python scripts/seed_dev_golden.py`). Use it by setting `GOLDEN_DIR=ml/golden-dev` for `ml.gate`, `ml.build_manifest` and `ml.retrain`.

It is **not** a real golden set, and a gate result on it must not be used to judge a model:
- the labels come from the dataset, not a dentist, and the images are not phone photos;
- it is held out from retraining but **not proven held out from the original champion**, because the course notebook used a different split (scikit-learn, unsorted file order), so some images may have been in the champion's training data. That can inflate the champion's score;
- it has no `healthy` or `not_a_teeth_photo` images (the dataset has none), so it cannot test those classes.

Because the real golden set is add-only, the dev set lives in its own folder and can be deleted and re-seeded freely, while `ml/golden/` stays clean for dentist-labelled phone photos. Reports name the golden set and its note, so a dev run is always labelled as one.

On this set the gate has been run for real: a one-epoch retrain with no new photos scored macro-F1 0.945 against the champion's 0.987 and was rejected (calculus recall fell 0.14). That is the intended outcome, and it is the first end-to-end proof that the gate rejects a worse model.

## Which model the API serves

`ACTIVE_MODEL` (a version id) wins, then `ml/artifacts/active_model.json` (written by promote and rollback), then the original checkpoint. A wrong id stops the API at startup instead of silently serving something else. Every response carries `model_version`.

## New classes

A retrained model may have `healthy` and `not_a_teeth_photo`. The API handles both: `healthy` shows "No clear signs found" (routine, with draft advice that never claims good health), and a confident `not_a_teeth_photo` returns the retake screen with "this does not look like a photo of teeth", never a finding. Every other class needs an entry in `backend/app/content/advice.json`, and `promote` refuses a model without one. The `healthy` advice was in the file when the dentist approved the wording on 2026-10-21; any new class's advice is unreviewed, and editing `advice.json` brings the draft label back until it is re-stamped.

## Deletions carry forward

A deleted or withdrawn photo leaves a tombstone (id only), so the next manifest excludes it. A model already trained on it cannot be un-trained: the reviewer overview lists any model version trained on photos that were later deleted, so you can decide whether to retrain and promote a clean one.

## Reviewer area security (MVP)

One admin password from the environment, compared in constant time. A signed cookie (HttpOnly, SameSite=Strict, Secure unless `COOKIE_SECURE=false` for local http, 8 hours). Login is limited to 5 attempts a minute. Photos are served only to signed-in reviewers with `Cache-Control: no-store`, and the page is `noindex`. Upgrade to real accounts and two-factor before a larger team uses it.
