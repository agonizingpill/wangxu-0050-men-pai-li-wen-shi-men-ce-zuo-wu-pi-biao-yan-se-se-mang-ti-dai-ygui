"""ReliefF feature weighting, local reference vote and leave-one-coupon-out acceptance.

校准试片（coupon）上的同一条物理印面可能被读好几遍；这些读样必须整体留在
同一折里，否则训练集和验收集共享同一试片，识别率会被虚报。``loco`` 因此按
``coupon`` 整组留出，而不是按单条读样随机拆分。
"""
from hashlib import sha256
import json

import numpy as np

from core.errors import DomainError
from domain.calibration_reads import features
from domain.designs import FEATURES

VOTE_THRESHOLD = .5
PUBLISH_THRESHOLD = .6
MIN_FIT_SAMPLES = 24


def corpus_hash(records):
    return sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()


def fit(records, k=5):
    """Fit ReliefF weights on the given training reads only."""
    y = np.array([row["recognized"] for row in records], dtype=bool)
    if len(y) < MIN_FIT_SAMPLES or min(int(y.sum()), int((~y).sum())) <= k:
        raise DomainError(409, "Recognition corpus needs both outcomes and at least 24 measurements")
    raw = np.array([features(row) for row in records], dtype=float)
    smallest = raw.min(axis=0)
    span = np.where(np.ptp(raw, axis=0) > 1e-8, np.ptp(raw, axis=0), 1)
    baseline = (raw - smallest) / span
    totals = np.zeros(len(FEATURES))
    for index, outcome in enumerate(y):
        difference = np.abs(baseline - baseline[index])
        neighbor = np.argsort(difference.sum(axis=1), kind="stable")
        hits = [i for i in neighbor if y[i] == outcome and i != index][:k]
        misses = [i for i in neighbor if y[i] != outcome][:k]
        totals += difference[misses].mean(axis=0) - difference[hits].mean(axis=0)
    weights = totals / len(records)
    positive = np.maximum(0, weights)
    if positive.sum() <= 1e-9:
        raise DomainError(409, "Measured variables do not support a recognition screen")
    return {
        "weights": weights, "positive": positive, "smallest": smallest, "span": span,
        "baseline": baseline, "y": y, "raw": raw,
    }


def design_baseline(design, fitted):
    return (np.array(features(design)) - fitted["smallest"]) / fitted["span"]


def vote(design, fitted, k=5):
    """k-nearest-neighbour vote against the fitted training corpus for one print."""
    distances = np.abs(fitted["baseline"] - design_baseline(design, fitted)) @ (
        fitted["positive"] / fitted["positive"].sum()
    )
    neighbors = np.argsort(distances, kind="stable")[:k]
    return float(np.mean(fitted["y"][neighbors]))


def predict(design, fitted, k=5):
    return vote(design, fitted, k) >= VOTE_THRESHOLD


def screen(design, records, k=5):
    """Original whole-corpus screen used by the legacy baseline flow."""
    fitted = fit(records, k)
    return {
        "weights": {name: round(float(value), 6) for name, value in zip(FEATURES, fitted["weights"], strict=True)},
        "neighborhood_vote": vote(design, fitted, k),
        "eligible": vote(design, fitted, k) >= PUBLISH_THRESHOLD,
        "sample_count": len(records),
        "training_sha256": corpus_hash(records),
    }


def loco(records, k=5):
    """Leave-one-coupon-out acceptance: each coupon is held out as a whole.

    用其余试片学权重，再判完留出试片的每一条读样；两类（能认 / 不能认）
    各自判对至少六成，验收才算通过。
    """
    coupons = sorted({row["coupon"] for row in records if row.get("coupon")})
    if len(coupons) < 2:
        raise DomainError(409, "Leave-one-coupon-out acceptance needs reads from at least two coupons")
    grouped = {coupon: [row for row in records if row.get("coupon") == coupon] for coupon in coupons}
    folds = []
    totals = {True: [0, 0], False: [0, 0]}  # outcome -> [correct, total]
    for coupon in coupons:
        holdout = grouped[coupon]
        training = [row for other in coupons if other != coupon for row in grouped[other]]
        fitted = fit(training, k)
        correct = 0
        for row in holdout:
            predicted = predict(row, fitted, k)
            actual = bool(row["recognized"])
            totals[actual][1] += 1
            if predicted == actual:
                totals[actual][0] += 1
                correct += 1
        folds.append({
            "coupon": coupon, "training_samples": len(training), "holdout_samples": len(holdout),
            "holdout_correct": correct,
        })
    recognized_recall = totals[True][0] / totals[True][1] if totals[True][1] else 0.0
    unrecognized_recall = totals[False][0] / totals[False][1] if totals[False][1] else 0.0
    if not totals[True][1] or not totals[False][1]:
        raise DomainError(409, "Held-out coupons must contain both recognized and unrecognized reads")
    passed = recognized_recall >= PUBLISH_THRESHOLD and unrecognized_recall >= PUBLISH_THRESHOLD
    return {
        "corpus_sha256": corpus_hash(records),
        "sample_count": len(records),
        "coupon_count": len(coupons),
        "folds": folds,
        "recognized_recall": round(recognized_recall, 6),
        "unrecognized_recall": round(unrecognized_recall, 6),
        "passed": passed,
    }
