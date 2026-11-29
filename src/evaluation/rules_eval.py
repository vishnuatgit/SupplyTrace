"""
Evaluation of the validation rules against ground truth known by construction.

Every invoice in the corpus is built from a specification, so what the rules
should say about it is decided before the code under test sees it:

- generated: random invoices from the synthetic generator (a seed other than the
  one the risk model trains on), each made as valid or with one injected defect;
- edge cases: hand-written invoices for tricky inputs (whitespace and comma
  decimals, zero and exact-limit amounts, exotic digits, wrappers nested deep,
  amounts under other tag names, files with only the required fields, several
  defects at once, files that cannot be read at all).

The whole pipeline is run on the bytes (analyze_document), so parsing, field
lookup and the rules are evaluated together. A file that is refused before any
rule runs counts as REJECTED. When other rules are broken the review-limit rule
is not checked (see Validator.checklist), so it is not expected either.
"""

from dataclasses import dataclass

from src.api.analysis import REJECTED, AnalysisError, analyze_document
from src.evaluation.metrics import binary_counts, confusion_table, fmt, markdown_table, prf
from src.pipeline.synthetic import labelled_invoices
from src.prediction.model import RiskPredictor
from src.validation.rules import BROKEN, RULES, Status

GENERATED_COUNT = 1000
GENERATED_SEED = 2026  # the risk model is trained with seed 42

STATUSES = [s.value for s in Status]
OUTCOMES = [*STATUSES, REJECTED]

GENERATED_EXPECTED = {
    "valid": ("VALID", frozenset()),
    "missing_id": ("INVALID", frozenset({"missing_id"})),
    "missing_amount": ("INVALID", frozenset({"missing_amount"})),
    "bad_amount": ("INVALID", frozenset({"amount_not_numeric"})),
    "negative_amount": ("INVALID", frozenset({"amount_negative"})),
    "high_value": ("REQUIRES_REVIEW", frozenset({"amount_above_review_limit"})),
}


@dataclass(frozen=True)
class Case:
    name: str
    group: str  # "generated" or "edge"
    xml: bytes
    status: str  # expected status (or REJECTED)
    rules: frozenset  # expected broken rule codes
    note: str = ""  # for a design decision: why this is the expected answer


def invoice(txn="TXN-1", amount="120.00", amount_tag="PayableAmount", id_tag="TransactionID"):
    """A minimal invoice; pass None to leave the ID or the amount out."""
    parts = []
    if txn is not None:
        parts.append(f"<{id_tag}>{txn}</{id_tag}>")
    if amount is not None:
        parts.append(f"<{amount_tag}>{amount}</{amount_tag}>")
    return "<Invoice>" + "".join(parts) + "</Invoice>"


def wrapped(inner: str, levels: int) -> str:
    for i in range(levels):
        inner = f"<Wrap{i}>{inner}</Wrap{i}>"
    return inner


def _edge_cases() -> list[Case]:
    cases = []

    def add(name, xml, status, rules=(), note=""):
        data = xml.encode() if isinstance(xml, str) else xml
        cases.append(Case(name, "edge", data, status, frozenset(rules), note))

    valid, invalid, review = "VALID", "INVALID", "REQUIRES_REVIEW"
    bad = ("amount_not_numeric",)
    over = ("amount_above_review_limit",)

    # Amount formats
    add("whitespace around amount", invoice(amount="  \n 120.00\t "), valid)
    add("whitespace inside amount", invoice(amount="12 0.00"), invalid, bad)
    add("integer amount", invoice(amount="120"), valid)
    add("leading-dot amount .50", invoice(amount=".50"), valid)
    add("zero amount 0", invoice(amount="0"), valid, note="zero is not below zero")
    add("zero amount 0.00", invoice(amount="0.00"), valid, note="zero is not below zero")
    add("negative zero -0.00", invoice(amount="-0.00"), valid, note="-0.00 is not below zero")
    add("comma decimal 120,50", invoice(amount="120,50"), invalid, bad)
    add("thousands separator 1,200.00", invoice(amount="1,200.00"), invalid, bad)
    add("European 1.200,00", invoice(amount="1.200,00"), invalid, bad)
    add("currency code in amount", invoice(amount="USD 120.00"), invalid, bad)
    add("currency symbol in amount", invoice(amount="$120.00"), invalid, bad)
    add("letter O for zero", invoice(amount="1O0.00"), invalid, bad)
    add("scientific notation 1e3", invoice(amount="1e3"), invalid, bad)
    add("explicit plus sign", invoice(amount="+120.00"), invalid, bad, "only plain decimals pass")
    add("NaN", invoice(amount="NaN"), invalid, bad, "float() accepts it, the rule must not")
    add(
        "Infinity",
        invoice(amount="Infinity"),
        invalid,
        bad,
        "float() accepts it, the rule must not",
    )
    add("Arabic-Indic digits", invoice(amount="١٢٠.00"), invalid, bad)
    add("full-width digits", invoice(amount="１２０.00"), invalid, bad)
    add("double minus", invoice(amount="--5"), invalid, bad)
    add("lone minus", invoice(amount="-"), invalid, bad)
    add("lone dot", invoice(amount="."), invalid, bad)
    add("negative amount", invoice(amount="-0.01"), invalid, ("amount_negative",))
    add("negative with whitespace", invoice(amount=" -120.00 "), invalid, ("amount_negative",))

    # The review limit (1,000,000; "above" means strictly above)
    add("amount exactly at limit", invoice(amount="1000000.00"), valid)
    add("one cent above limit", invoice(amount="1000000.01"), review, over)
    add("one cent below limit", invoice(amount="999999.99"), valid)
    add("huge amount", invoice(amount="99999999999.99"), review, over)

    # Missing or empty fields
    add("empty amount element", invoice(amount=""), invalid, ("missing_amount",))
    add("whitespace-only amount", invoice(amount="   "), invalid, ("missing_amount",))
    add("amount element absent", invoice(amount=None), invalid, ("missing_amount",))
    add("empty ID element", invoice(txn=""), invalid, ("missing_id",))
    add("whitespace-only ID", invoice(txn="   "), invalid, ("missing_id",))
    add("ID absent", invoice(txn=None), invalid, ("missing_id",))
    both = ("missing_id", "missing_amount")
    add("ID and amount absent", invoice(txn=None, amount=None), invalid, both)
    add("ID absent, amount bad", invoice(txn=None, amount="abc"), invalid, ("missing_id", *bad))
    add(
        "ID absent, amount negative",
        invoice(txn=None, amount="-5"),
        invalid,
        ("missing_id", "amount_negative"),
    )
    add(
        "ID absent, amount high",
        invoice(txn=None, amount="2000000"),
        invalid,
        ("missing_id",),
        "the review limit is only checked when every other rule passes",
    )
    add("bad amount that looks high", invoice(amount="2,000,000.00"), invalid, bad)

    # Where the ID and the amount may sit
    for tag in ("InvoiceID", "DocumentID"):
        add(f"ID in <{tag}>", invoice(id_tag=tag), valid)
    add("generic <ID> at the top", invoice(id_tag="ID"), valid)
    for tag in ("TotalAmount", "InvoiceAmount", "Amount", "Total"):
        add(f"amount in <{tag}>", invoice(amount_tag=tag), valid)
    add(
        "lower-case tags",
        "<invoice><transactionid>X1</transactionid><payableamount>9.99</payableamount></invoice>",
        valid,
    )
    add(
        "only a line amount",
        "<Invoice><TransactionID>T</TransactionID><InvoiceLine>"
        "<LineExtensionAmount>5.00</LineExtensionAmount></InvoiceLine></Invoice>",
        invalid,
        ("missing_amount",),
        "a line total is not the amount to pay",
    )
    add(
        "bank account ID is not the invoice ID",
        "<Invoice><PaymentMeans><PayeeFinancialAccount><ID>IBAN-1</ID></PayeeFinancialAccount>"
        "</PaymentMeans><PayableAmount>5.00</PayableAmount></Invoice>",
        invalid,
        ("missing_id",),
        "a nested account ID must not stand in for the transaction ID",
    )
    for container in ("InvoiceLine", "PaymentMeans", "AccountingSupplierParty"):
        add(
            f"only a <{container}> ID, root is <Invoice>",
            f"<Invoice><{container}><ID>X9</ID></{container}>"
            "<PayableAmount>5.00</PayableAmount></Invoice>",
            invalid,
            ("missing_id",),
            "a line, payment or party ID is not the transaction ID",
        )
    add(
        "generic <ID> directly under <Invoice> in a wrapper",
        "<Doc><Invoice><ID>INV-1</ID><PayableAmount>5.00</PayableAmount></Invoice></Doc>",
        valid,
    )
    add(
        "specific tag beats generic ID",
        "<Invoice><ID>GENERIC</ID><TransactionID>TXN-9</TransactionID>"
        "<PayableAmount>5.00</PayableAmount></Invoice>",
        valid,
    )
    add(
        "PayableAmount beats other amounts",
        "<Invoice><TransactionID>T</TransactionID><TotalAmount>-1</TotalAmount>"
        "<PayableAmount>5.00</PayableAmount></Invoice>",
        valid,
        note="the first tag in the priority list wins",
    )
    add(
        "namespaced document",
        '<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2">'
        "<TransactionID>T</TransactionID><PayableAmount>5.00</PayableAmount></Invoice>",
        valid,
    )
    add(
        "namespace prefixes",
        '<inv:Invoice xmlns:inv="urn:x"><inv:TransactionID>T</inv:TransactionID>'
        "<inv:PayableAmount>5.00</inv:PayableAmount></inv:Invoice>",
        valid,
    )
    add(
        "CDATA and character references",
        "<Invoice><TransactionID><![CDATA[T&1]]></TransactionID>"
        "<PayableAmount>&#49;20.00</PayableAmount></Invoice>",
        valid,
    )
    add("only the required fields (no optional ones)", invoice(), valid)

    # Wrappers
    add("transaction ID under 20 wrappers", wrapped(invoice(), 20), valid)
    add("transaction ID under 90 wrappers", wrapped(invoice(), 90), valid)
    add(
        "generic <ID> under 2 wrappers",
        wrapped(invoice(id_tag="ID"), 2),
        invalid,
        ("missing_id",),
        "a bare <ID> only counts within 3 levels of the root",
    )
    add("nesting over the depth limit", wrapped(invoice(), 120), REJECTED, note="over 100 levels")

    # Files that cannot be read
    add("empty file", b"", REJECTED)
    add("whitespace only", b"  \n ", REJECTED)
    add("not XML", b"hello", REJECTED)
    add("mismatched tag", "<Invoice><TransactionID>T</Invoice>", REJECTED)
    add(
        "DTD with an entity",
        '<!DOCTYPE i [<!ENTITY x "y">]><Invoice><TransactionID>&x;</TransactionID>'
        "<PayableAmount>5</PayableAmount></Invoice>",
        REJECTED,
    )
    add(
        "entity expansion (billion laughs, small)",
        '<!DOCTYPE l [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]><Invoice>'
        "<TransactionID>&b;</TransactionID><PayableAmount>5</PayableAmount></Invoice>",
        REJECTED,
    )
    return cases


def build_corpus() -> list[Case]:
    cases = []
    for index, (xml, kind) in enumerate(labelled_invoices(GENERATED_COUNT, GENERATED_SEED), 1):
        status, rules = GENERATED_EXPECTED[kind]
        name = f"generated {index:04d} ({kind})"
        cases.append(Case(name, "generated", xml.encode(), status, rules))
    return cases + _edge_cases()


def run_case(case: Case, predictor: RiskPredictor) -> tuple[str, frozenset]:
    """What the pipeline says about a file: (status, broken rule codes)."""
    try:
        result = analyze_document(case.name, case.xml, predictor)
    except AnalysisError:
        return REJECTED, frozenset()
    broken = frozenset(c["rule"] for c in result["checks"] if c["state"] == BROKEN)
    return result["status"], broken


def evaluate_rules() -> dict:
    predictor = RiskPredictor()  # untrained: the rules do not use it
    cases = build_corpus()
    rows = [(case, *run_case(case, predictor)) for case in cases]

    per_rule = {}
    for rule in RULES:
        pairs = [(rule.code in c.rules, rule.code in broken) for c, _, broken in rows]
        tp, fp, fn, tn = binary_counts(pairs)
        per_rule[rule.code] = {**prf(tp, fp, fn), "tn": tn}

    per_status = {}
    for status in STATUSES:
        tp, fp, fn, _ = binary_counts((c.status == status, got == status) for c, got, _ in rows)
        per_status[status] = prf(tp, fp, fn)

    disagreements = [
        {
            "case": c.name,
            "expected": (c.status, sorted(c.rules)),
            "got": (got, sorted(broken)),
            "note": c.note,
        }
        for c, got, broken in rows
        if (got, broken) != (c.status, c.rules)
    ]
    return {
        "cases": len(cases),
        "groups": {g: sum(c.group == g for c in cases) for g in ("generated", "edge")},
        "per_rule": per_rule,
        "per_status": per_status,
        "confusion": [(c.status, got) for c, got, _ in rows],
        "status_accuracy": sum(c.status == got for c, got, _ in rows) / len(rows),
        "exact_matches": sum((c.status, c.rules) == (got, broken) for c, got, broken in rows),
        "disagreements": disagreements,
    }


def render_rules(report: dict) -> str:
    rule_rows = [
        [f"`{code}`", m["tp"], m["fp"], m["fn"], m["tn"]]
        + [fmt(m["precision"]), fmt(m["recall"]), fmt(m["f1"])]
        for code, m in report["per_rule"].items()
    ]
    status_rows = [
        [s, m["tp"], m["fp"], m["fn"], fmt(m["precision"]), fmt(m["recall"]), fmt(m["f1"])]
        for s, m in report["per_status"].items()
    ]
    out = [
        f"{report['cases']} labelled files ({report['groups']['generated']} generated, "
        f"{report['groups']['edge']} hand-written edge cases). Overall status accuracy "
        f"{report['status_accuracy']:.3f}; {report['exact_matches']} of {report['cases']} files "
        "got exactly the expected status and set of broken rules.",
        "",
        "Per rule (positive = the rule is broken):",
        "",
        markdown_table(["rule", "TP", "FP", "FN", "TN", "precision", "recall", "F1"], rule_rows),
        "",
        "Per status:",
        "",
        markdown_table(["status", "TP", "FP", "FN", "precision", "recall", "F1"], status_rows),
        "",
        "Confusion matrix of the overall status (rows: expected, columns: got):",
        "",
        confusion_table(OUTCOMES, OUTCOMES, report["confusion"]),
    ]
    if report["disagreements"]:
        out += ["", "Disagreements:", ""]
        out += [
            f"- {d['case']}: expected {d['expected']}, got {d['got']}"
            for d in report["disagreements"]
        ]
    return "\n".join(out)
