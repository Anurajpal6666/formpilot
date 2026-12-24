"""Run the end-to-end FormPilot Phase 1 evaluation benchmark on dummy forms."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from evaluation.generate_samples import generate_all_samples
from evaluation.metrics import evaluate_sample
from formpilot.config import configure_logging, settings
from formpilot.pipeline import process_document


def build_recommendation(aggregate: dict[str, float]) -> dict[str, str]:
    """Generate an evidence-based model sufficiency & fine-tuning recommendation."""
    cer = aggregate["mean_cer"]
    f1 = aggregate["field_f1"]
    req_acc = aggregate["required_field_accuracy"]

    meets_targets = cer <= 0.05 and f1 >= 0.85 and req_acc >= 0.85

    if meets_targets:
        return {
            "decision": "Pretrained PaddleOCR + Layout Pipeline is sufficient for Phase 1 baseline.",
            "rationale": (
                f"Measured mean CER is {cer * 100:.2f}% (target <= 5.0%), field extraction F1 is "
                f"{f1 * 100:.1f}% (target >= 85.0%), and required-field accuracy is "
                f"{req_acc * 100:.1f}% (target >= 85.0%). No custom OCR model training is justified yet."
            ),
            "fine_tuning_guidance": (
                "Before fine-tuning, expand evaluation to 150-300 real-world noisy scans "
                "(handwriting, multi-column tables, low-DPI camera captures). Only if domain CER exceeds 5% "
                "or F1 drops below 85% on real forms: (1) fine-tune PaddleOCR PP-OCRv4 recognition head on "
                "5,000-20,000 cropped field-line text patches, and/or (2) fine-tune LayoutLMv3 on 500-1,500 "
                "BIO-tagged form pages (label, value, checkbox, required-marker spans) with an 80/10/10 split."
            ),
        }

    weak_areas: list[str] = []
    if cer > 0.05:
        weak_areas.append(f"CER ({cer * 100:.2f}% > 5.0%)")
    if f1 < 0.85:
        weak_areas.append(f"Field F1 ({f1 * 100:.1f}% < 85.0%)")
    if req_acc < 0.85:
        weak_areas.append(f"Required-field accuracy ({req_acc * 100:.1f}% < 85.0%)")

    return {
        "decision": "Pretrained baseline below target thresholds; targeted tuning recommended.",
        "rationale": (
            f"Measured gaps on: {', '.join(weak_areas)}. Inspect per-sample discrepancies before "
            "committing to model retraining—verify whether errors stem from preprocessing, layout rules, "
            "or OCR character recognition."
        ),
        "fine_tuning_guidance": (
            "1) If CER > 5%: Fine-tune PaddleOCR PP-OCRv4 recognition model using 5,000+ cropped text-line "
            "images paired with exact UTF-8 transcripts covering target fonts, checkboxes, and scan artifacts. "
            "2) If Field F1 < 85%: Fine-tune LayoutLMv3 (token classification + relation extraction) on "
            "500-1,500 annotated form pages with bounding boxes and key-value links (70% train / 15% val / 15% test). "
            "3) If Required-field accuracy < 85%: Add LLM interpretation with few-shot form examples or train "
            "a lightweight classifier on annotated label+context pairs."
        ),
    }


def run_evaluation() -> dict:
    configure_logging()
    samples_dir = settings.samples_dir
    gt_path = samples_dir / "ground_truth.json"
    if not gt_path.exists():
        generate_all_samples(samples_dir)

    manifests = json.loads(gt_path.read_text(encoding="utf-8"))
    sample_reports: list[dict] = []

    for entry in manifests:
        sample_file = samples_dir / entry["sample_name"]
        result = process_document(
            file_path=sample_file,
            original_filename=entry["sample_name"],
            save_previews=False,
        )
        predicted_dicts = [f.model_dump(mode="json") for f in result.fields]
        metrics = evaluate_sample(entry["expected_fields"], predicted_dicts)
        sample_reports.append(
            {
                "sample_name": entry["sample_name"],
                "document_category": entry["document_category"],
                "interpretation_mode": result.interpretation_mode,
                "pages_summary": [
                    {"page": p.page_number, "type": p.page_type.value, "method": p.extraction_method}
                    for p in result.pages
                ],
                **metrics,
            }
        )

    n = max(1, len(sample_reports))
    total_tp = sum(r["true_positives"] for r in sample_reports)
    total_fp = sum(r["false_positives"] for r in sample_reports)
    total_fn = sum(r["false_negatives"] for r in sample_reports)

    micro_prec = round(total_tp / float(total_tp + total_fp), 4) if (total_tp + total_fp) > 0 else 0.0
    micro_rec = round(total_tp / float(total_tp + total_fn), 4) if (total_tp + total_fn) > 0 else 0.0
    micro_f1 = (
        round(2 * micro_prec * micro_rec / (micro_prec + micro_rec), 4)
        if (micro_prec + micro_rec) > 0
        else 0.0
    )

    aggregate = {
        "samples_evaluated": len(sample_reports),
        "mean_cer": round(sum(r["cer"] for r in sample_reports) / n, 4),
        "field_precision": micro_prec,
        "field_recall": micro_rec,
        "field_f1": micro_f1,
        "required_field_accuracy": round(
            sum(r["required_accuracy"] for r in sample_reports) / n, 4
        ),
    }

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "aggregate": aggregate,
        "samples": sample_reports,
        "recommendation": build_recommendation(aggregate),
    }

    settings.eval_results_dir.mkdir(parents=True, exist_ok=True)
    out_json = settings.eval_results_dir / "latest_report.json"
    out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = run_evaluation()
    agg = rep["aggregate"]
    print("\n=== FormPilot Phase 1 Evaluation Summary ===")
    print(f"Samples evaluated       : {agg['samples_evaluated']}")
    print(f"Mean CER                : {agg['mean_cer'] * 100:.2f}%")
    print(f"Field Precision         : {agg['field_precision'] * 100:.1f}%")
    print(f"Field Recall            : {agg['field_recall'] * 100:.1f}%")
    print(f"Field F1                : {agg['field_f1'] * 100:.1f}%")
    print(f"Required-Field Accuracy : {agg['required_field_accuracy'] * 100:.1f}%")
    print(f"Decision                : {rep['recommendation']['decision']}")
    print(f"Saved report to         : {settings.eval_results_dir / 'latest_report.json'}")
