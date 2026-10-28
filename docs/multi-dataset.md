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
| `kind` | `folders` (class folders, like the Kaggle set), `yolo_boxes` (images plus YOLO label files) or `single_label` (every image under the folder gets one `label`) |
| `root` | folder, relative to the project |
| `label` | `yolo_boxes` and `single_label`: the class every boxed image gets. An image with no boxes is never used and never called healthy |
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

## What is in `ml/datasets.json`

| dataset | adds | licence | state |
|---|---|---|---|
| kaggle-oral-diseases | calculus, caries, gingivitis, discoloration, ulcer | see Kaggle page | on |
| kaggle-hypodontia | hypodontia (missing teeth), a new class | see Kaggle page | on, capped at 600 |
| zenodo-caries-photos | caries, real camera photos | CC BY 4.0 | on, capped at 500 |
| mio-healthy | healthy gums and teeth (765-photo MIO set, Canon camera) | CC BY 4.0 | needs extracting, see below |
| mio-gingivitis | gingivitis, same camera as mio-healthy | CC BY 4.0 | needs extracting |
| mendeley-gingivitis | periodontist-labelled gingivitis | CC BY 4.0 | large download (6.5 GB), optional |
| synthetic-non-tooth | not_a_teeth_photo: charts, patterns, screens, noise | made here | on |
| oxford-pets | not_a_teeth_photo: real photos of pets | CC BY-SA 4.0 | needs extracting |

Why healthy sits next to gingivitis: both MIO folders come from one camera, so "clean gums" and "inflamed gums" differ in the finding, not the photo style. Without that pairing, healthy would be learned as "Canon-style photo".

## Known gaps, stated plainly

- **Calculus.** No open dataset with calculus labels exists that could be downloaded and used here. Searches of Zenodo, Mendeley, Figshare, the GitHub dental dataset catalog and Roboflow found only the Kaggle set we already use, and Roboflow's downloads need an account key. Calculus versus gingivitis stays the weakest point, and the app says so ("often look alike"). The route forward is dentist-labelled photos: the suspect-label sheet (`ml/reports/suspect_labels.html`) and the app's reviewer page.
- **Kaggle YOLO folder.** Skipped on purpose. Its `data.yaml` says `nc: 1` yet lists four names, and the label files do not say which class a box is, so class labels cannot be trusted. Most of its pictures are likely copies of the folders already used.
- **AlphaDent** (CC BY 4.0, 4.9 GB) has abrasion, filling, crown and six caries classes: nothing the app reports, so not added.
- **Hypodontia advice.** The wording is drafted in `docs/pending-advice-hypodontia.json` and is NOT in `advice.json`: adding it would cancel the dentist's approval of the existing text. A model trained with hypodontia cannot be promoted until a dentist reviews that text and it is added and re-stamped.

## Getting the data (all kept under `external-datasets/`, git-ignored)

- MIO: `https://zenodo.org/records/21140854/files/SANO.zip` and `GINGIVITIS.zip`. Unzip into `external-datasets/mio-intraoral/extracted/`, then set `"enabled": true` for `mio-healthy` and `mio-gingivitis`.
- Mendeley gingivitis: DOI 10.17632/3253gj88rr.1 (one 6.5 GB `.rar`). Extract to `external-datasets/mendeley-gingivitis/extracted/`, then enable.
- Oxford pets: `https://thor.robots.ox.ac.uk/~vgg/data/pets/images.tar.gz`. Extract to `external-datasets/oxford-pets/extracted/`, then enable.
- Synthetic non-tooth: `python scripts/make_non_tooth.py external-datasets/synthetic-non-tooth/not_a_teeth_photo 630`.

## Results of training on all of them (2026-10-28)

Same setup, three random seeds (dev golden set of 147 photos, original five classes; the current model scores macro-F1 0.944, recall calculus 0.82, gingivitis 0.97, caries 0.97):

| seed | macro-F1 | calculus | gingivitis | caries | gate | MIO gingivitis / healthy (own test photos) |
|---|---|---|---|---|---|---|
| 42 | 0.929 | 0.68 | 0.93 | 1.00 | reject | 0.43 / 0.85 |
| 7 | 0.968 | 1.00 | 0.83 | 0.97 | reject | 0.28 / 0.97 |
| 123 | 0.951 | 0.79 | 0.97 | 1.00 | recommend | 0.62 / 0.68 |
| mean | 0.949 | 0.82 | 0.91 | 0.99 | | |

(An earlier run before the MIO duplicate-check fix scored macro-F1 0.969 and was the first "recommend", but one run is within the noise below.)

**What this shows**
- Averaged over seeds, the combined model equals the current one on calculus (0.82), is slightly better on caries, discoloration and the non-tooth check, and is **worse on gingivitis** (0.91 against 0.97). Macro-F1 is 0.949 against 0.944: no real difference.
- Calculus recall swings between 0.68 and 1.00 from seed to seed. The dev set holds 28 calculus photos, so one photo is worth about 3.6 points. A single run cannot rank two models here.
- **Healthy is not reliable.** On the MIO photos, between 3% and 72% of the gingivitis photos were called healthy, depending on the seed. Telling a person with inflamed gums that "no clear signs were found" is the wrong direction to be wrong in, so this class is not ready.
- Non-tooth pictures (pets, charts, patterns) are rejected about 100% of the time, and hypodontia photos about 94% to 99%. Both look very different from teeth, so these are easy and say little about hard real-world photos.

**Decision.** The current model stays in service. The combined model is registered (not promoted) for comparison. What would change that: a dentist-labelled test set of a few hundred phone photos (so differences of a few points become measurable), and more healthy and gingivitis photos from more than one source.
