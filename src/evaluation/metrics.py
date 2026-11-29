"""Small helpers shared by the evaluations: precision, recall, F1 and Markdown tables."""

from collections import Counter


def prf(tp: int, fp: int, fn: int) -> dict:
    """Precision, recall and F1 from counts. A ratio with an empty denominator is None."""
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def binary_counts(pairs) -> tuple[int, int, int, int]:
    """(tp, fp, fn, tn) from (truth, predicted) booleans."""
    counts = Counter((bool(t), bool(p)) for t, p in pairs)
    return (
        counts[(True, True)],
        counts[(False, True)],
        counts[(True, False)],
        counts[(False, False)],
    )


def fmt(value) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def markdown_table(headers: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def confusion_table(truth_labels, predicted_labels, pairs) -> str:
    """Rows are the ground truth, columns what the system said."""
    counts = Counter(pairs)
    rows = [
        [f"**{t}**"]
        + [counts[(t, p)] for p in predicted_labels]
        + [sum(counts[(t, p)] for p in predicted_labels)]
        for t in truth_labels
    ]
    return markdown_table([r"truth \ predicted", *predicted_labels, "total"], rows)
