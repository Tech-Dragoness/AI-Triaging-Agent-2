"""
evaluation/main.py — Evaluate the pipeline on dataset/sample_claims.csv
and produce evaluation/evaluation_report.md.

Usage:
    python code/evaluation/main.py
    python code/evaluation/main.py --dataset-dir dataset --report-out evaluation/evaluation_report.md
"""

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

# Make code/ importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from config import SAMPLE_CLAIMS_CSV, DATASET_DIR
from data_loader import DataLoader
from gemini_client import GeminiClient
from utils import (
    Metrics,
    logger,
    print_banner,
    print_claim_header,
    print_claim_result,
    print_pipeline_summary,
    print_error,
    _progress_bar,
    _hr,
    green,
    yellow,
    red,
    cyan,
    magenta,
    dim,
    bold,
    white,
    _center,
)

OUTPUT_COLUMNS = [
    "user_id", "image_paths", "user_claim", "claim_object",
    "evidence_standard_met", "evidence_standard_met_reason",
    "risk_flags", "issue_type", "object_part", "claim_status",
    "claim_status_justification", "supporting_image_ids", "valid_image", "severity",
]

EVAL_FIELDS = ["claim_status", "issue_type", "object_part", "severity"]


def _accuracy(predicted: list, actual: list) -> float:
    if not actual:
        return 0.0
    return sum(p == a for p, a in zip(predicted, actual)) / len(actual)


def run_evaluation(
    dataset_dir: str,
    report_out: str,
    *,
    throttle_s: float = 1.0,
) -> None:
    print_banner(subtitle="Evaluation — Sample Claims")

    sample_csv = str(Path(dataset_dir) / "sample_claims.csv")
    metrics    = Metrics()
    loader     = DataLoader(dataset_dir=dataset_dir)
    client     = GeminiClient(metrics=metrics)

    sample_df  = loader.load_claims(sample_csv)
    total      = len(sample_df)
    results:   list[dict] = []
    run_start  = time.perf_counter()

    logger.info("Evaluating %d sample claims", total)

    for idx, row in sample_df.iterrows():
        user_id         = row.get("user_id",      "")
        image_paths_raw = row.get("image_paths",  "")
        user_claim      = row.get("user_claim",   "")
        claim_object    = row.get("claim_object", "")

        print_claim_header(idx + 1, total, user_id, claim_object, image_paths_raw)

        history_text  = loader.get_user_history_text(user_id)
        evidence_text = loader.get_evidence_requirements_text(claim_object, user_claim)

        t_start = time.perf_counter()
        try:
            llm_result = client.analyze_claim(
                user_claim=user_claim,
                claim_object=claim_object,
                image_paths_raw=image_paths_raw,
                user_history_text=history_text,
                evidence_requirements_text=evidence_text,
                dataset_root=dataset_dir,
            )
        except Exception as exc:
            print_error(f"Unexpected error: {exc}")
            llm_result = {
                "evidence_standard_met": False,
                "evidence_standard_met_reason": "Unexpected error",
                "risk_flags": "manual_review_required",
                "issue_type": "unknown",
                "object_part": "unknown",
                "claim_status": "not_enough_information",
                "claim_status_justification": str(exc),
                "supporting_image_ids": "none",
                "valid_image": False,
                "severity": "unknown",
            }
            metrics.errors += 1

        elapsed = time.perf_counter() - t_start

        print_claim_result(
            idx=idx + 1,
            total=total,
            claim_status=llm_result.get("claim_status", "not_enough_information"),
            issue_type=llm_result.get("issue_type", "unknown"),
            object_part=llm_result.get("object_part", "unknown"),
            severity=llm_result.get("severity", "unknown"),
            risk_flags=llm_result.get("risk_flags", "none"),
            elapsed=elapsed,
        )

        print(f"  {_progress_bar(idx + 1, total)}")

        results.append({
            "user_id":      user_id,
            "image_paths":  image_paths_raw,
            "user_claim":   user_claim,
            "claim_object": claim_object,
            **llm_result,
            # keep expected values for eval
            "_expected_claim_status": row.get("claim_status", ""),
            "_expected_issue_type":   row.get("issue_type",   ""),
            "_expected_object_part":  row.get("object_part",  ""),
            "_expected_severity":     row.get("severity",     ""),
        })

        if idx < total - 1:
            time.sleep(throttle_s)

    elapsed_total = time.perf_counter() - run_start
    s = metrics.summary()
    print_pipeline_summary(s, elapsed_total, report_out)

    # ── Accuracy report ───────────────────────────────────────────────────
    _hr("═")
    _center(bold("  Evaluation Accuracy  "))
    _hr("─")

    acc_rows = []
    for field in EVAL_FIELDS:
        pred    = [r.get(field,                 "") for r in results]
        actual  = [r.get(f"_expected_{field}",  "") for r in results]
        # Only compare where expected is not empty
        pairs   = [(p, a) for p, a in zip(pred, actual) if a]
        if not pairs:
            continue
        p_list, a_list = zip(*pairs)
        acc = _accuracy(list(p_list), list(a_list))
        acc_color = green if acc >= 0.8 else yellow if acc >= 0.5 else red
        print(f"  {white(field):<30} {acc_color(f'{acc:.1%}')}  {dim(f'({sum(p==a for p,a in zip(p_list,a_list))}/{len(a_list)})')}")
        acc_rows.append((field, acc, len(a_list)))

    _hr("─")

    # ── Write markdown report ────────────────────────────────────────────
    Path(report_out).parent.mkdir(parents=True, exist_ok=True)

    with open(report_out, "w", encoding="utf-8") as f:
        f.write("# Evaluation Report — Multi-Modal Evidence Review\n\n")
        f.write(f"**Sample size:** {total} claims\n\n")
        f.write(f"**Total runtime:** {elapsed_total:.1f}s\n\n")
        f.write(f"**Model calls:** {s['total_calls']}\n\n")
        f.write(f"**Images processed:** {s['total_images']}\n\n")
        f.write(f"**Errors:** {s['errors']}\n\n")
        f.write(f"**Average latency per call:** {s['avg_latency_s']}s\n\n")
        f.write(f"**Model used:** {s['model_used']}\n\n")
        f.write("\n## Token Usage\n\n")
        f.write(f"| Metric | Value |\n|---|---|\n")
        f.write(f"| Input tokens  | {s['input_tokens']:,} |\n")
        f.write(f"| Output tokens | {s['output_tokens']:,} |\n\n")
        f.write("> Using free-tier Gemini API — no cost incurred.\n\n")
        f.write("\n## Accuracy\n\n")
        f.write("| Field | Accuracy | Correct/Total |\n|---|---|---|\n")
        for field, acc, n in acc_rows:
            correct = int(acc * n)
            f.write(f"| {field} | {acc:.1%} | {correct}/{n} |\n")
        f.write("\n## Operational Notes\n\n")
        f.write("- Round-robin key rotation across up to 5 `GEMINI_API_KEY*` env vars.\n")
        f.write("- 1-second throttle between calls; exponential backoff (5→10→20s) on errors.\n")
        f.write("- Auto-fallback to `gemini-2.5-flash-lite` on quota exhaustion.\n")
        f.write("- Up to 3 retries per claim before returning a safe fallback row.\n")
        f.write("- `temperature=0` for deterministic outputs.\n")

    logger.info("Evaluation report written to %s", report_out)


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Evaluation Pipeline")
    p.add_argument("--dataset-dir", default=DATASET_DIR)
    p.add_argument("--report-out",  default="evaluation/evaluation_report.md")
    p.add_argument("--throttle",    type=float, default=1.0)
    return p.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    run_evaluation(
        dataset_dir=args.dataset_dir,
        report_out=args.report_out,
        throttle_s=args.throttle,
    )
