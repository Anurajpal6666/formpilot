"""Evaluation metrics for FormPilot Phase 1: CER, field precision/recall/F1, required-field accuracy."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any


def levenshtein_distance(a: str, b: str) -> int:
    """Compute exact character-level Levenshtein edit distance."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ch_a in enumerate(a, start=1):
        curr = [i]
        for j, ch_b in enumerate(b, start=1):
            cost = 0 if ch_a == ch_b else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def character_error_rate(reference: str, hypothesis: str) -> float:
    """Compute Character Error Rate (CER = edit_distance / len(reference))."""
    ref = re.sub(r"\s+", " ", reference.strip())
    hyp = re.sub(r"\s+", " ", hypothesis.strip())
    if not ref:
        return 0.0 if not hyp else 1.0
    return round(levenshtein_distance(ref, hyp) / float(len(ref)), 4)


def normalize_label(label: str) -> str:
    cleaned = re.sub(r"\(\s*(?:required|optional)\s*\)", "", label, flags=re.I)
    cleaned = cleaned.replace("*", " ").replace(":", " ")
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def label_similarity(a: str, b: str) -> float:
    na, nb = normalize_label(a), normalize_label(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def evaluate_sample(
    expected_fields: list[dict[str, Any]],
    predicted_fields: list[dict[str, Any]],
    match_threshold: float = 0.72,
) -> dict[str, Any]:
    """Match predicted fields to ground truth and compute CER, precision, recall, F1, required accuracy."""
    used_pred_indices: set[int] = set()
    matches: list[tuple[dict[str, Any], dict[str, Any]]] = []
    missed_expected: list[str] = []

    for exp in expected_fields:
        best_idx = -1
        best_sim = 0.0
        for idx, pred in enumerate(predicted_fields):
            if idx in used_pred_indices:
                continue
            sim = label_similarity(exp["label"], pred.get("original_label", ""))
            if sim > best_sim:
                best_sim = sim
                best_idx = idx
        if best_idx >= 0 and best_sim >= match_threshold:
            used_pred_indices.add(best_idx)
            matches.append((exp, predicted_fields[best_idx]))
        else:
            missed_expected.append(exp["label"])

    extra_predicted = [
        pred.get("original_label", "")
        for idx, pred in enumerate(predicted_fields)
        if idx not in used_pred_indices
    ]

    tp = len(matches)
    fp = len(extra_predicted)
    fn = len(missed_expected)

    precision = round(tp / float(tp + fp), 4) if (tp + fp) > 0 else 0.0
    recall = round(tp / float(tp + fn), 4) if (tp + fn) > 0 else 0.0
    f1 = (
        round(2 * precision * recall / (precision + recall), 4)
        if (precision + recall) > 0
        else 0.0
    )

    # CER across all matched field values (and reference texts)
    total_edits = 0
    total_ref_chars = 0
    req_correct = 0
    per_field_errors: list[dict[str, Any]] = []

    for exp, pred in matches:
        ref_val = str(exp.get("extracted_text", "")).strip()
        hyp_val = str(pred.get("extracted_text", "")).strip()
        edits = levenshtein_distance(ref_val, hyp_val)
        total_edits += edits
        total_ref_chars += max(len(ref_val), 1 if hyp_val else 0)

        exp_req = str(exp.get("required_status", "uncertain")).lower()
        pred_req = str(pred.get("required_status", "uncertain")).lower()
        if exp_req == pred_req:
            req_correct += 1

        if edits > 0 or exp_req != pred_req:
            per_field_errors.append(
                {
                    "expected_label": exp["label"],
                    "predicted_label": pred.get("original_label", ""),
                    "expected_text": ref_val,
                    "predicted_text": hyp_val,
                    "expected_required": exp_req,
                    "predicted_required": pred_req,
                    "edit_distance": edits,
                }
            )

    cer = round(total_edits / float(total_ref_chars), 4) if total_ref_chars > 0 else 0.0
    req_acc = round(req_correct / float(tp), 4) if tp > 0 else 0.0

    return {
        "expected_fields": len(expected_fields),
        "predicted_fields": len(predicted_fields),
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "cer": cer,
        "required_accuracy": req_acc,
        "missed_expected_labels": missed_expected,
        "extra_predicted_labels": extra_predicted,
        "field_discrepancies": per_field_errors,
    }
