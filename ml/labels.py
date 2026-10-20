"""Label rules shared by the reviewer page, the manifest builder, the golden set and retraining.

The classes the model knows always come from its checkpoint. These constants only add what reviewers may say on top."""
EXTRA_LABELS = ("healthy", "not_a_teeth_photo")      # trainable classes the original model does not have
UNCLEAR = "unclear"                                  # a reviewer's "cannot tell": never used for training


def review_labels(model_classes: list[str]) -> list[str]:
    """What a reviewer may pick: the model's own classes, the extra classes, and unclear."""
    return [*model_classes, *[x for x in EXTRA_LABELS if x not in model_classes], UNCLEAR]


def trainable_labels(model_classes: list[str]) -> set[str]:
    return set(review_labels(model_classes)) - {UNCLEAR}


def merged_classes(base_classes: list[str], labels_in_use: set[str]) -> list[str]:
    """Alphabetical, like the original model. Adding a class (healthy) puts it in its sorted place, so the head is remapped."""
    return sorted(set(base_classes) | labels_in_use)

NO_ADVICE = {"not_a_teeth_photo"}        # a class that is answered with "this does not look like teeth", so it has no advice entry
