# Dental screening app: project summary

**Shaurya Kalra.** A screening aid for the general public. It is not a diagnosis tool.

## What it does
A person photographs their teeth and gets: what the model noticed ("possible signs of ..."), how strongly the model favours that result ("model confidence"), a heatmap of where it looked, how urgent it seems (routine, soon, urgent), general care tips, and a list of nearby dentists. If they choose, they can let their photo help improve the model.

## How it was built
- **Model:** MobileNetV2 fine-tuned on a public Kaggle dental photo dataset, five classes (tartar, tooth decay, discoloration, gum inflammation, mouth ulcer). Class names are read from the saved model, never typed into the code. Grad-CAM draws the heatmap.
- **Backend:** FastAPI. **Frontend:** React and TypeScript, with accessibility checks at phone and desktop width.
- **Learning loop:** opted-in photos are reviewed by a person, then used to retrain a candidate model. A frozen test set and a gate decide whether it is any better, and a human promotes it. The model never updates itself and never trains on its own predictions.
- **Testing:** 266 backend tests, 72 frontend tests and 28 browser tests. They cover the quality gate, privacy rules, security headers, rate limits and the wording rules.

## Rules the app keeps
- Copy never says "diagnosis" (except to say it is not one) or "you have".
- "Urgent" comes only from the person's own red-flag answer, never from the model alone.
- No photo is stored unless a separate, unticked box is ticked. Photos, locations and addresses are never logged. There are no trackers, analytics or third-party fonts.
- A dentist reviewed the care wording. If the text is edited later, the app shows a "draft wording" label again until it is re-reviewed.

## What I found: an honest limit
The model confuses **tartar and gum inflammation**. A real tartar photo was first shown as tooth decay at 100%.
1. **Cause found:** the course notebook's duplicate removal grouped 2,354 look-alike photos into one blob and threw them away, leaving only 91 distinct tartar pictures.
2. **Fix built:** a corrected data split and confidence calibration, then a retrained challenger. On 264 photos the old model never saw, it scored 0.953 against 0.896 (macro-F1), and tartar recall rose from 0.71 to 0.89.
3. **Still not solved:** the dataset files hundreds of tartar photos under gum inflammation. Of 3,645 photos, 133 distinct pictures are ones both models disagree with the label on, mostly labelled tartar but read as gingivitis. A dentist should settle those labels.
4. **What the app does now:** results for these two findings carry a note that they often look alike and a dentist can tell them apart. That better-trained model was promoted on 2026-10-21 and is the one in service.

Other known limits: the model in service has no "healthy" class, a non-tooth picture can still get a confident finding (a pie chart was read as an ulcer), and it was trained on web and hospital photos, not phone photos.

## Training on more datasets (2026-10-28)
Eight datasets (seven public, one drawn for this project) are wired in through one config file, each with its licence, a cap per class, and its own score in the report: the original Kaggle set, Kaggle hypodontia (missing teeth), real-camera caries photos (Zenodo), healthy and gingivitis photos (MIO, Zenodo), gingivitis photos (Mendeley), and non-tooth pictures (drawn charts and patterns, plus pet photos). A combined model with eight classes was trained three times. It was no better than the current model overall (worse on gum inflammation) and unreliable at "healthy", so **the current model stays in service**. No open dataset with tartar labels exists, so tartar versus gum inflammation can only improve with dentist-labelled photos. A dentist approved the wording for the missing-teeth finding, so a model with that class can be promoted when it is good enough. Details: docs/multi-dataset.md.

## Not done yet
Legal review of the privacy text (still marked DRAFT), a real dentist-labelled test set, hosting, and a Hindi translation.

Code: private repository `dental-screening-app`.
