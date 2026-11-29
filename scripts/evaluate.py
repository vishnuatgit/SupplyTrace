"""
Evaluates the deterministic parts of SupplyTrace against ground truth known by
construction, and the risk model on its holdout. Offline and deterministic; it
prints Markdown and writes nothing.

    python -m scripts.evaluate
"""

import logging
import os
import tempfile

import pandas as pd

from src.evaluation.duplicates_eval import evaluate_duplicates, render_duplicates
from src.evaluation.rules_eval import evaluate_rules, render_rules
from src.pipeline.orchestrator import PipelineOrchestrator
from src.pipeline.synthetic import generate_dataset
from src.prediction.model_card import holdout_evaluation


def model_holdout() -> dict:
    """The model card's holdout numbers, computed on a fresh default synthetic dataset."""
    with tempfile.TemporaryDirectory() as tmp:
        raw_dir = os.path.join(tmp, "raw_xml")
        results_csv = os.path.join(tmp, "results", "results.csv")
        generate_dataset(raw_dir)
        PipelineOrchestrator(raw_dir, results_csv).run()
        return holdout_evaluation(pd.read_csv(results_csv))


def render_model(holdout: dict) -> str:
    rows = []
    for label, key in (("risk model", "model"), ("rules-only baseline", "rules_baseline")):
        m = holdout[key]
        rows.append(
            f"| {label} | {m['accuracy']:.2f} | {m['precision']:.2f} | {m['recall']:.2f} "
            f"| {m['roc_auc']:.2f} |"
        )
    return "\n".join(
        [
            f"Stratified holdout: {holdout['train_rows']} training rows, {holdout['test_rows']} "
            f"test rows ({holdout['test_failed']} failed). Same calls as the rules: "
            f"{holdout['same_calls_as_rules']}.",
            "",
            "| | accuracy | precision | recall | ROC AUC |",
            "|---|---|---|---|---|",
            *rows,
        ]
    )


def main():
    logging.disable(logging.CRITICAL)  # rejected test files are expected; keep the output clean
    print("## Validation rules\n")
    print(render_rules(evaluate_rules()))
    print("\n## Duplicate detection\n")
    print(render_duplicates(evaluate_duplicates()))
    print("\n## Risk model holdout\n")
    print(render_model(model_holdout()))


if __name__ == "__main__":
    main()
