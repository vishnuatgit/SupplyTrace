"""
Evaluation of duplicate detection against pairs whose relationship is known by construction.

Each pair is an original invoice and a later file, checked in that order through the
real pipeline (analyze_document, then InvoiceStore.record on an in-memory database).
Every pair uses its own supplier, so pairs cannot match each other. The truth is
decided when the pair is built:

- exact:  the same bytes were sent again;
- likely: the same invoice sent again as a different file (re-formatted, with an
          extra element, a spelling variant of the supplier name, or re-issued
          under the same invoice number);
- none:   two different invoices that merely look alike.

Two pair kinds are deliberate trade-offs of the "likely" rule, not mistakes: a
different invoice with the same supplier and amount a few days apart is flagged
(a resend under a new number looks exactly like it), and a resend that leaves out
the supplier cannot be matched (likely duplicates need a supplier).
"""

import hashlib
import random
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import create_engine

from src.api.analysis import analyze_document
from src.evaluation.metrics import binary_counts, confusion_table, fmt, markdown_table, prf
from src.invoices.store import DATE_WINDOW_DAYS, InvoiceStore
from src.prediction.model import RiskPredictor
from src.storage.schema import metadata

PAIRS_PER_SCENARIO = 40
SEED = 2026
KINDS = ["exact", "likely", "none"]


@dataclass(frozen=True)
class Pair:
    scenario: str
    truth: str  # exact, likely or none
    original: bytes
    later: bytes
    note: str = ""  # why the truth is what it is, for the deliberate trade-offs


def invoice_xml(txn, supplier, amount, issued, style="compact", extra="") -> bytes:
    """A small invoice. Pass None to leave out the supplier or the date."""
    sep = "\n    " if style == "pretty" else ""
    parts = [f"<DocumentReference><TransactionID>{txn}</TransactionID></DocumentReference>"]
    if issued:
        parts.append(f"<IssueDate>{issued}</IssueDate>")
        parts.append("<DocumentCurrencyCode>USD</DocumentCurrencyCode>")
    if supplier:
        parts.append(
            "<AccountingSupplierParty><Party><PartyName>"
            f"<Name>{supplier}</Name></PartyName></Party></AccountingSupplierParty>"
        )
    parts.append(
        "<LegalMonetaryTotal>"
        f'<PayableAmount currencyID="USD">{amount}</PayableAmount></LegalMonetaryTotal>'
    )
    parts.append(extra)
    head = '<?xml version="1.0" encoding="UTF-8"?>\n' if style == "pretty" else ""
    return f"{head}<Invoice>{sep}{sep.join(parts)}\n</Invoice>\n".encode()


def build_pairs() -> list[Pair]:
    rng = random.Random(SEED)
    pairs = []
    index = 0

    def scenario(name, truth, make, note=""):
        nonlocal index
        for _ in range(PAIRS_PER_SCENARIO):
            index += 1
            supplier = f"Supplier {index:04d} Ltd"
            txn = f"INV-{index:04d}"
            amount = f"{rng.uniform(50, 90_000):.2f}"
            issued = date(2026, 1, 1) + timedelta(days=rng.randrange(250))
            original, later = make(supplier, txn, amount, issued)
            pairs.append(Pair(name, truth, original, later, note))

    def xml(supplier, txn, amount, issued, **kw):
        return invoice_xml(txn, supplier, amount, issued.isoformat() if issued else None, **kw)

    def plus_cents(amount, cents):
        return f"{float(amount) + cents / 100:.2f}"

    # exact
    scenario("same bytes sent again", "exact", lambda s, t, a, d: (xml(s, t, a, d),) * 2)
    scenario("same bytes, no supplier", "exact", lambda s, t, a, d: (xml(None, t, a, d),) * 2)
    # likely
    scenario(
        "re-formatted, same content",
        "likely",
        lambda s, t, a, d: (xml(s, t, a, d), xml(s, t, a, d, style="pretty")),
    )
    scenario(
        "extra element added",
        "likely",
        lambda s, t, a, d: (xml(s, t, a, d), xml(s, t, a, d, extra="<Note>resent</Note>")),
    )
    scenario(
        "supplier name case and spacing differ",
        "likely",
        lambda s, t, a, d: (xml(s, t, a, d), xml(s.upper().replace(" ", "  "), t, a, d)),
    )
    scenario(
        "same supplier and number, amount and date corrected",
        "likely",
        lambda s, t, a, d: (
            xml(s, t, a, d),
            xml(s, t, plus_cents(a, 1000), d + timedelta(days=40)),
        ),
        "the same number from the same supplier is taken to be the same invoice",
    )
    scenario(
        "resent without a supplier",
        "likely",
        lambda s, t, a, d: (xml(s, t, a, d), xml(None, t, a, d, style="pretty")),
        "likely matches need a supplier, so these cannot be found",
    )
    # none
    scenario(
        "different number, amount and date",
        "none",
        lambda s, t, a, d: (
            xml(s, t, a, d),
            xml(s, t + "-B", plus_cents(a, 12345), d + timedelta(days=rng.randint(20, 90))),
        ),
    )
    scenario(
        "same number, different supplier",
        "none",
        lambda s, t, a, d: (xml(s, t, a, d), xml(s + " Intl", t, a, d)),
    )
    scenario(
        "amount one cent off, different number",
        "none",
        lambda s, t, a, d: (xml(s, t, a, d), xml(s, t + "-B", plus_cents(a, 1), d)),
    )
    scenario(
        "same amount, different number, a month apart",
        "none",
        lambda s, t, a, d: (
            xml(s, t, a, d),
            xml(s, t + "-B", a, d + timedelta(days=DATE_WINDOW_DAYS + 23)),
        ),
    )
    scenario(
        "same amount, different number, no dates",
        "none",
        lambda s, t, a, d: (xml(s, t, a, None), xml(s, t + "-B", a, None)),
    )
    scenario(
        "same amount, different number, within the window",
        "none",
        lambda s, t, a, d: (
            xml(s, t, a, d),
            xml(s, t + "-B", a, d + timedelta(days=rng.randint(0, DATE_WINDOW_DAYS))),
        ),
        "a resend under a new number looks the same, so these are flagged on purpose",
    )
    return pairs


def run_pairs(pairs: list[Pair]) -> list[dict]:
    engine = create_engine("sqlite://")
    metadata.create_all(engine)
    store = InvoiceStore(engine)
    predictor = RiskPredictor()  # untrained: scoring plays no part

    def record(name, content):
        result = analyze_document(name, content, predictor)
        return store.record(result, hashlib.sha256(content).hexdigest(), "web")

    rows = []
    for number, pair in enumerate(pairs):
        first = record(f"orig_{number}.xml", pair.original)
        flag = record(f"later_{number}.xml", pair.later)
        rows.append(
            {
                "pair": pair,
                "original_flagged": first is not None,
                "kind": flag["kind"] if flag else "none",
                "points_at_original": bool(flag) and flag["of"]["filename"] == f"orig_{number}.xml",
            }
        )
    return rows


def evaluate_duplicates() -> dict:
    rows = run_pairs(build_pairs())

    def metrics(kind):
        tp, fp, fn, tn = binary_counts((r["pair"].truth == kind, r["kind"] == kind) for r in rows)
        return {**prf(tp, fp, fn), "tn": tn}

    tp, fp, fn, tn = binary_counts((r["pair"].truth != "none", r["kind"] != "none") for r in rows)
    caught = [r for r in rows if r["pair"].truth != "none" and r["kind"] == r["pair"].truth]
    scenarios = {}
    for r in rows:
        entry = scenarios.setdefault(
            r["pair"].scenario,
            {"truth": r["pair"].truth, "note": r["pair"].note, "got": Counter()},
        )
        entry["got"][r["kind"]] += 1
    return {
        "pairs": len(rows),
        "originals_flagged": sum(r["original_flagged"] for r in rows),
        "exact": metrics("exact"),
        "likely": metrics("likely"),
        "any": {**prf(tp, fp, fn), "tn": tn},
        "points_at_original": sum(r["points_at_original"] for r in caught),
        "caught": len(caught),
        "confusion": [(r["pair"].truth, r["kind"]) for r in rows],
        "scenarios": scenarios,
    }


def render_duplicates(report: dict) -> str:
    def row(label, m):
        cells = [m["tp"], m["fp"], m["fn"], m["tn"], fmt(m["precision"]), fmt(m["recall"])]
        return [label, *cells, fmt(m["f1"])]

    summary = [
        row("exact duplicate", report["exact"]),
        row("likely duplicate", report["likely"]),
        row("either kind", report["any"]),
    ]
    scenario_rows = [
        [
            name,
            e["truth"],
            sum(e["got"].values()),
            ", ".join(f"{k} {v}" for k, v in sorted(e["got"].items())),
            e["note"],
        ]
        for name, e in report["scenarios"].items()
    ]
    return "\n".join(
        [
            f"{report['pairs']} pairs ({PAIRS_PER_SCENARIO} per scenario, seed {SEED}); "
            f"{report['points_at_original']} of {report['caught']} correct flags point at the "
            "right earlier invoice.",
            "",
            markdown_table(["flag", "TP", "FP", "FN", "TN", "precision", "recall", "F1"], summary),
            "",
            "Confusion matrix (rows: truth, columns: flag given):",
            "",
            confusion_table(KINDS, KINDS, report["confusion"]),
            "",
            "By scenario:",
            "",
            markdown_table(["scenario", "truth", "pairs", "flags given", "note"], scenario_rows),
        ]
    )
