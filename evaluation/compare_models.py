"""Head-to-head comparative benchmark of pretrained PaddleOCR models (PP-OCRv4 mobile vs PP-OCRv6 medium)."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone

from evaluation.generate_samples import generate_all_samples
from evaluation.metrics import evaluate_sample
from formpilot.config import configure_logging, settings
from formpilot.ocr_engine import PaddleOCREngine
from formpilot.pipeline import process_document


def benchmark_model(ocr_version: str, manifests: list[dict]) -> dict:
    engine = PaddleOCREngine(ocr_version=ocr_version)
    per_sample: list[dict] = []
    total_time = 0.0

    for entry in manifests:
        sample_file = settings.samples_dir / entry["sample_name"]
        t0 = time.perf_counter()
        result = process_document(
            file_path=sample_file,
            original_filename=entry["sample_name"],
            engine=engine,
            save_previews=False,
        )
        elapsed = round(time.perf_counter() - t0, 2)
        total_time += elapsed
        pred_dicts = [f.model_dump(mode="json") for f in result.fields]
        metrics = evaluate_sample(entry["expected_fields"], pred_dicts)
        per_sample.append(
            {
                "sample_name": entry["sample_name"],
                "category": entry["document_category"],
                "latency_sec": elapsed,
                "cer": metrics["cer"],
                "precision": metrics["precision"],
                "recall": metrics["recall"],
                "f1": metrics["f1"],
                "required_accuracy": metrics["required_accuracy"],
            }
        )

    n = max(1, len(per_sample))
    return {
        "ocr_version": ocr_version,
        "device": engine.device_used,
        "mean_cer": round(sum(s["cer"] for s in per_sample) / n, 4),
        "mean_f1": round(sum(s["f1"] for s in per_sample) / n, 4),
        "mean_precision": round(sum(s["precision"] for s in per_sample) / n, 4),
        "mean_recall": round(sum(s["recall"] for s in per_sample) / n, 4),
        "mean_required_accuracy": round(sum(s["required_accuracy"] for s in per_sample) / n, 4),
        "total_latency_sec": round(total_time, 2),
        "mean_latency_sec": round(total_time / n, 2),
        "samples": per_sample,
    }


def run_comparison() -> dict:
    configure_logging()
    manifests = generate_all_samples(settings.samples_dir)
    results = [
        benchmark_model("PP-OCRv4", manifests),
        benchmark_model("default", manifests),  # PP-OCRv6_medium
    ]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "models": results,
    }
    settings.eval_results_dir.mkdir(parents=True, exist_ok=True)
    out = settings.eval_results_dir / "model_comparison.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = run_comparison()
    print("\n=== Pretrained OCR Model Comparison ===")
    for m in rep["models"]:
        label = "PP-OCRv4 (mobile)" if m["ocr_version"] == "PP-OCRv4" else "PP-OCRv6 (medium)"
        print(
            f"{label:20s} | CER: {m['mean_cer']*100:5.2f}% | F1: {m['mean_f1']*100:5.1f}% | "
            f"ReqAcc: {m['mean_required_accuracy']*100:5.1f}% | Total: {m['total_latency_sec']:5.1f}s "
            f"(avg {m['mean_latency_sec']:.1f}s/doc)"
        )
