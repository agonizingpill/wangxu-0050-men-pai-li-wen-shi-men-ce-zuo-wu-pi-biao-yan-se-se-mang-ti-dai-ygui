"""Leave-one-coupon-out acceptance math (pure ReliefF layer)."""
import pytest

from core.errors import DomainError
from domain import relieff


def make_records(n_per_coupon=9, coupons=8, noise=0.0):
    import random

    rng = random.Random(7)
    records = []
    total = n_per_coupon * coupons
    for n in range(total):
        texture = ((n * 7) % 23) / 22
        contrast = ((n * 13) % 37) / 36
        shape = ((n * 19) % 35) / 34
        saturation = ((n * 11) % 27) / 26
        score = contrast + shape * .82 + texture * .18
        recognized = score > .94
        if noise and rng.random() < noise:
            recognized = not recognized
        records.append({
            "serial": f"READ-{n:03}",
            "texture": texture, "contrast": contrast, "shape_separation": shape,
            "ink_saturation": saturation, "recognized": recognized,
            "coupon": f"COUPON-{n // n_per_coupon + 1:02d}",
        })
    return records


def test_loco_passes_with_separable_corpus():
    result = relieff.loco(make_records())
    assert result["coupon_count"] == 8
    assert result["sample_count"] == 72
    assert len(result["folds"]) == 8
    assert {f["coupon"] for f in result["folds"]} == {f"COUPON-{i:02d}" for i in range(1, 9)}
    # 每张试片整体留出：训练折不含该试片的任何读样。
    for fold in result["folds"]:
        assert fold["training_samples"] + fold["holdout_samples"] == 72
        assert fold["holdout_correct"] <= fold["holdout_samples"]
    assert result["recognized_recall"] >= .6
    assert result["unrecognized_recall"] >= .6
    assert result["passed"] is True


def test_loco_fails_below_threshold_with_noisy_labels():
    result = relieff.loco(make_records(noise=0.45))
    assert result["passed"] is False
    assert result["recognized_recall"] < .6 or result["unrecognized_recall"] < .6


def test_loco_requires_multiple_coupons():
    records = make_records()
    for row in records:
        row["coupon"] = "COUPON-01"
    with pytest.raises(DomainError, match="at least two coupons"):
        relieff.loco(records)


def test_loco_requires_both_outcomes():
    records = make_records()
    for row in records:
        row["recognized"] = True
    with pytest.raises(DomainError):
        relieff.loco(records)


def test_screen_remains_backward_compatible():
    records = make_records()
    marker = {"texture": .3, "contrast": .95, "shape_separation": .94, "ink_saturation": .7}
    result = relieff.screen(marker, records)
    assert result["sample_count"] == 72
    assert result["eligible"] is True
    assert set(result["weights"]) == {"texture", "contrast", "shape_separation", "ink_saturation"}
    assert len(result["training_sha256"]) == 64
