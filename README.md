# SupplyTrace

**Catch invalid, duplicate and risky supplier invoices before they're paid.** It checks supplier XML invoices with deterministic rules, marks the failing lines, and adds an experimental ML risk score.

Validate nested supplier XML invoices (UBL-style) with deterministic rules that label each file `VALID`, `INVALID` or `REQUIRES_REVIEW`, point every rule at the line of the file behind it, add an experimental risk score from a small Random Forest, and track every result on a web dashboard backed by a JSON Lines audit log.

Bad invoice data rarely fails where it arrives. It fails later, several systems downstream, where it is hard to trace back to the file that caused it. SupplyTrace checks each file at the door.

[![CI](https://github.com/vishnuatgit/SupplyTrace/actions/workflows/ci.yml/badge.svg)](https://github.com/vishnuatgit/SupplyTrace/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/supplytrace)](https://pypi.org/project/supplytrace/)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](https://github.com/vishnuatgit/SupplyTrace/blob/main/LICENSE)

## Live demo

**[supplytrace-fkpq.onrender.com](https://supplytrace-fkpq.onrender.com)** (free hosting: the first visit can take about a minute to wake it up). Try **Batch → Check the 8 sample invoices**.

Pick one of the sample invoices (valid, sparse, missing ID, missing amount, bad amount, negative amount, high value, likely duplicate), drop your own XML file (up to 1 MB), edit XML in the sandbox, or check a batch of up to 20 files. The demo runs on Render's free tier, which puts the service to sleep after 15 minutes without traffic, so the first request after a quiet spell can take up to a minute.

Everything in the demo is synthetic: the dashboard starts from a batch of 400 generated invoices and the risk model is trained on them. Please don't upload real invoices.

![The SupplyTrace Payload Inspector checking an invoice whose amount is written as 12,50.00: the pipeline strip shows the time the server spent on each stage, the verdict is INVALID, and the rule checklist points at line 47](https://raw.githubusercontent.com/vishnuatgit/SupplyTrace/main/docs/screenshots/result.png)

More screenshots: [dashboard](https://github.com/vishnuatgit/SupplyTrace/blob/main/docs/screenshots/home.png), [batch check of the eight samples](https://github.com/vishnuatgit/SupplyTrace/blob/main/docs/screenshots/cover.png), [mobile result](https://github.com/vishnuatgit/SupplyTrace/blob/main/docs/screenshots/mobile.png).

## What it does

1. **Parse safely.** The upload is parsed in memory with `defusedxml` (no DTDs, so no entity expansion or external entities), documents nested more than 100 levels deep are rejected, and uploads over 1 MB get a `413` before the body is read. The nested XML is flattened into dot-notation keys such as `Invoice.LegalMonetaryTotal.PayableAmount`, and a second, lightweight `expat` pass records the line of every element.
2. **Validate with rules.** The transaction ID and the amount are found wherever they sit, and five deterministic rules decide the status. Every rule comes back as a checklist row (passed, failed, needs review or not checked) with the line that shows it.
3. **Score the risk (experimental).** Eight validation signals go to a Random Forest trained on the synthetic batch. The score comes with what drove it: the training base rate plus one contribution per feature.
4. **Log it.** One JSON line per file goes to a rotating audit log, which also feeds the dashboard.

Every user and system flow is written up, with diagrams, in **[docs/process-flows.md](https://github.com/vishnuatgit/SupplyTrace/blob/main/docs/process-flows.md)**.

## Features

- **Dashboard.** A KPI ribbon (files analysed, invalid rate, average risk, high-risk flags), a valid-share ring, a risk histogram split by flag, the most common reasons and a Recent Analyses feed, all computed by the server from the audit log. It refreshes every 30 seconds while it is on screen (a failed refresh keeps the last numbers and says how old they are), and the visitor's own checks are tagged **You** in the shared feed.
- **Payload Inspector.** One-click sample invoices, drag-and-drop upload, and a sandbox editor with line numbers and Ctrl+Enter to check.
- **Live "How it works" pipeline.** Parse, Validate, Score and Log light up while a check runs, in the panel at the top and in a compact strip inside the inspector where the result appears, and settle with the time the server measured for each stage.
- **Results you can act on.** A verdict banner, a rule-by-rule checklist where clicking a rule jumps to and highlights its line, the XML with syntax colours, line numbers and marked lines, the risk score with a waterfall of what drove it, and a JSON report download.
- **Malformed XML points at the break.** A file that is not well-formed gets the line, column and reason from the parser. The page marks that line, and Fix in sandbox opens the file with the caret on it, the reason above the editor and the line marked until the next edit.
- **Batch check.** Up to 20 files of up to 1 MB, streamed back one by one: each file's row fills in as soon as the server has checked it, with a real progress bar. Then summary tiles, a status bar, a risk strip plot, the rules broken, a sortable table, a drawer to drill into any file (previous and next follow the table's sort), and CSV or JSON downloads. A file that cannot be read is listed as `REJECTED` instead of failing the batch, and a batch cut off by the network can be retried as it was.
- **Review queue.** Invoices above the review limit and likely duplicates are queued automatically, and an invalid one can be sent from its result. Assign a reviewer, comment, approve or reject (a comment is required), and see the full append-only history per invoice, next to the rule checklist and risk explanation the check produced. Walkthrough: [docs/walkthroughs/01-review-workflow.md](https://github.com/vishnuatgit/SupplyTrace/blob/main/docs/walkthroughs/01-review-workflow.md); what is planned and what was dropped: [docs/roadmap.md](https://github.com/vishnuatgit/SupplyTrace/blob/main/docs/roadmap.md).
- **Duplicate detection.** Every analysed invoice is fingerprinted (SHA-256 of the file) and its supplier, ID, date and amount recorded. The same file again is an **exact** duplicate; a different file with the same supplier and ID, or the same supplier and amount within 7 days, is a **likely** duplicate and goes to the review queue. The flag, the reason and the earlier invoice show in single and batch results, the review page and the audit log. Walkthrough: [docs/walkthroughs/02-duplicate-detection.md](https://github.com/vishnuatgit/SupplyTrace/blob/main/docs/walkthroughs/02-duplicate-detection.md).
- **Vendor directory.** Every supplier seen in the checked invoices, with invoice count, status breakdown, total and average amount (per currency), duplicates flagged, average risk and last seen, a list of its invoices, editable notes and a **trusted** flag. The trusted flag is shown on results and written to the audit log, and never changes validation. Walkthrough: [docs/walkthroughs/03-vendor-directory.md](https://github.com/vishnuatgit/SupplyTrace/blob/main/docs/walkthroughs/03-vendor-directory.md).
- **Audit log.** Filter by status and source, search file names and transaction IDs, open and copy the exact JSON line, export what is shown.
- **Rules and model card.** Each rule with an example that breaks it (the tests run every example through the real pipeline), and a model card whose numbers the server computes at startup.
- **Dark and light themes**, keyboard access, visible focus, screen-reader announcements, reduced-motion support and no horizontal scrolling down to 360 px.

## Validation rules

| Rule | Broken when | Example | Result |
|:--|:--|:--|:--|
| Transaction ID is present | No non-empty `TransactionID`, `InvoiceID` or `DocumentID`, and no plain `ID` within 3 levels of the root and outside a line, payment or party element | an invoice with only a bank-account `ID` | `INVALID` |
| Amount is present | No non-empty `PayableAmount`, `TotalAmount`, `InvoiceAmount`, `Amount` or `Total` | `<PayableAmount/>` | `INVALID` |
| Amount is a number | The amount is not a plain decimal number | `12,50.00`, `USD 300.00`, `N/A` | `INVALID` |
| Amount is not negative | The amount is below zero | `-2867.70` | `INVALID` |
| Amount is within the review limit | The amount is above 1,000,000 (checked only when the others pass) | `4750000.00` | `REQUIRES_REVIEW` |

The rules are defined once in [`src/validation/rules.py`](https://github.com/vishnuatgit/SupplyTrace/blob/main/src/validation/rules.py), where `Validator.checklist()` decides every rule's state and the status is derived from it, and they are served by `GET /api/rules`.

## Risk model (experimental)

The status comes from the rules. The risk score is there to show a small ML component end to end, honestly: it is trained on synthetic data and says nothing about real suppliers.

- **Data.** [`src/pipeline/synthetic.py`](https://github.com/vishnuatgit/SupplyTrace/blob/main/src/pipeline/synthetic.py) writes 400 UBL-style invoices from a fixed seed: 65% valid and 7% each missing the ID, missing the amount, with a non-numeric amount, with a negative amount, or above the review limit. Independently, 40% may leave optional fields out and 20% are wrapped in a transport envelope.
- **Label.** A simulated downstream outcome. A file that breaks a rule or needs review always fails. Any other file fails with probability 2% + 4% per missing optional field + 3% if the amount is 100,000 or more + 3% if it is wrapped, capped at 20%.
- **Features.** Missing ID, missing amount, non-numeric amount, negative amount, amount above the review limit, amount of 100,000 or more, number of missing optional fields (issue date, currency, supplier, payment account) and nesting depth. File size is shown but deliberately not used. The pipeline compiles these into a standardized feature matrix (`results/results.csv`).
- **Model.** `RandomForestClassifier(n_estimators=100, max_features=None, min_samples_leaf=10, random_state=42)`, trained by the server at startup. A score above 50% is flagged `HIGH`.
- **Explanation.** `RiskPredictor.explain()` follows each tree from its root to the file's leaf and credits every split's change in failure rate to the feature it tested. Averaged over the forest, the base rate plus the contributions equals the score; the page draws it as a waterfall.
- **Holdout evaluation.** The server trains a fresh model on 300 of the 400 invoices and tests it on the other 100 (stratified split, seed 42), next to a rules-only baseline that says a file fails exactly when its status is not `VALID`. These are the numbers it computes (the live values are on the Rules & model page and at `GET /api/model`):

  | Metric (100 held-out files, 45 failed) | Model | Rules only |
  |:--|--:|--:|
  | Accuracy | 0.96 | 0.96 |
  | Precision (failed) | 1.00 | 1.00 |
  | Recall (failed) | 0.91 | 0.91 |
  | ROC AUC | 0.97 | 0.96 |

  At the 50% threshold the model makes the same call as the rules on every held-out file. Its only extra information is how it orders the files the rules pass: ROC AUC 0.70 on 59 valid test files, only 4 of which failed, which is too few to rely on. And because the labels are generated from the same signals the model sees, these numbers show that it recovers the simulation, not that it predicts real outcomes.

## Architecture

```mermaid
flowchart LR
    U[Browser<br/>frontend/] -->|XML file or batch| API[FastAPI<br/>src/api]
    API --> P[Parse<br/>defusedxml, flatten,<br/>expat line numbers]
    P --> V[Validate<br/>rule checklist:<br/>VALID / INVALID /<br/>REQUIRES_REVIEW]
    V --> F[Features<br/>8 validation signals]
    F --> M[Score<br/>Random Forest,<br/>experimental, explained]
    M --> LOG[(Audit log<br/>JSON Lines, rotating)]
    M --> DB[(SQLite or PostgreSQL<br/>reviews, invoices, vendors)]
    M -. result with checks, lines, risk, timings .-> U
    LOG -. /api/overview, /api/audit .-> U
```

A single check (`POST /api/analyze`), a batch (`POST /api/analyze/batch`) and a streamed batch (`POST /api/analyze/batch/stream`) call the same `analyze_document()`, so a file gets the same answer every way (tests compare them). On startup the server makes sure the synthetic batch exists, runs it through the same components (the batch pipeline writes `results.csv`, `powerbi_summary.csv` and audit entries) and trains the model on it. More detail: [docs/architecture.md](https://github.com/vishnuatgit/SupplyTrace/blob/main/docs/architecture.md) and [docs/process-flows.md](https://github.com/vishnuatgit/SupplyTrace/blob/main/docs/process-flows.md).

## Tech stack

| Layer | Choice |
|:--|:--|
| API | Python 3.11+, FastAPI, Uvicorn |
| XML | `defusedxml`, Python's `expat` (line numbers) |
| Data and model | pandas, NumPy, scikit-learn |
| Storage | SQLAlchemy Core: SQLite by default, PostgreSQL through `DATABASE_URL` |
| Frontend | HTML, CSS, JavaScript modules, hand-drawn SVG charts; Outfit and JetBrains Mono from Google Fonts |
| Quality | pytest, pytest-cov, Ruff, GitHub Actions (Python 3.11 and 3.12) |
| Hosting | Render (Blueprint in `render.yaml`) |

## Install the command-line tool

On PyPI as [`supplytrace`](https://pypi.org/project/supplytrace/), published from this repository's release workflow with signed provenance.

```bash
pipx install supplytrace            # or: pip install supplytrace
pipx install "supplytrace[risk]"    # adds the experimental risk score (numpy, pandas, scikit-learn)
```

`supplytrace validate` checks invoice XML files offline, with the same rules, line numbers and duplicate detection as the web app:

```console
$ supplytrace validate invoices/*.xml
invoices/a.xml: VALID (ID TXN-48180)
invoices/b.xml: INVALID (ID TXN-48184)
  - amount_not_numeric: Invalid format: AMOUNT must be numeric (line 47)
invoices/c.xml: VALID (ID TXN-48180)
  - likely duplicate of invoices/a.xml: Same supplier and the same invoice ID (TXN-48180).
3 file(s): 2 valid, 1 invalid, 0 need review, 0 unreadable, 1 duplicate(s).
```

| Option | What it does |
|:--|:--|
| `--json` | Machine-readable output: a summary and, per file, the verdict, the failing rules with lines, the duplicate flag |
| `--risk` | Adds the experimental risk score (needs `supplytrace[risk]`; trained on synthetic data, not for approving payments) |
| `--quiet` | Prints only files with a problem |
| `--allow-review` | Exits 0 when files only need review (high value) or are duplicates |
| `--version`, `--help` | |

Exit codes: `0` every file is `VALID`; `1` a file is `INVALID` or could not be read; `3` nothing is invalid but a file needs review or is a duplicate; `2` a usage error. Duplicates are looked for among the files given in one run: the same bytes (SHA-256) are an exact duplicate, the same supplier with the same invoice ID (or amount and date) a likely one.

Files are parsed through the same hardened path as the web app (`defusedxml`, DTDs refused, nesting limit) and must be under 1 MB. Nothing is uploaded; the command works offline. The base install needs only `defusedxml` and `SQLAlchemy`; the web app's dependencies are in the `server` extra and are meant for running from a checkout.

## Run locally

```bash
git clone https://github.com/vishnuatgit/SupplyTrace.git
cd SupplyTrace
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python -m src.api.server             # http://127.0.0.1:8000
```

Open http://127.0.0.1:8000 and click a sample, drag a file from `data/raw_xml/` onto the upload area, or use the **Sandbox editor** tab. Interactive API docs are at http://127.0.0.1:8000/docs.

On the first start the server generates the synthetic dataset and runs the batch pipeline, which takes a few seconds. The same two steps can be run by hand:

```bash
python -m scripts.generate_data      # 400 synthetic invoices + outcomes.csv in data/raw_xml/ (fixed seed)
python -m scripts.run_pipeline       # validates them, trains the model, writes results/
```

`generate_data` replaces any XML files already in `data/raw_xml/`.

### Run with Docker

The image mirrors the Render build: it installs `requirements.txt`, generates the synthetic batch and runs the pipeline at build time, then starts uvicorn as a non-root user.

```bash
docker compose up --build            # http://127.0.0.1:8000
# or, without Compose:
docker build -t supplytrace .
docker run --rm -p 8000:8000 supplytrace
```

The container listens on `$PORT` (default 8000) and has a health check on `/healthz`. Reviews, invoice records and the audit log live inside the container and reset when it is removed.

### Configuration

All settings are optional environment variables. Relative paths are resolved against the working directory.

A template with every variable is in `.env.example`.

| Variable | Default | Purpose |
|:--|:--|:--|
| `SUPPLYTRACE_RESULTS_DIR` | `results` | Batch results (`results.csv`, `powerbi_summary.csv`). |
| `SUPPLYTRACE_DATA_DIR` | `data/raw_xml` | Where the startup bootstrap writes the synthetic invoices. |
| `SUPPLYTRACE_AUDIT_DIR` | same as results | Directory for `audit_log.jsonl`. |
| `SUPPLYTRACE_AUDIT_MAX_BYTES` | `1000000` | Size at which the audit log is rotated to `audit_log.jsonl.1`. |
| `SUPPLYTRACE_MAX_UPLOAD_BYTES` | `1000000` | Largest accepted file, for single and batch checks. The frontend checks the same 1 MB limit before uploading. |
| `SUPPLYTRACE_BOOTSTRAP` | `1` | Set to `0` to skip generating the demo dataset (and the starter invoices and sample reviews) on startup. |
| `SUPPLYTRACE_DB_PATH` | `data/supplytrace.db` | SQLite file for the review queue, the invoice records behind duplicate detection and the vendor notes. |
| `SUPPLYTRACE_RATE_LIMIT` | `1` | Set to `0` to turn the per-address rate limit off. |
| `SUPPLYTRACE_TRUSTED_PROXIES` | `0` | How many proxies in front of the app add to `X-Forwarded-For`; the client address is then that many entries from the right. |
| `DATABASE_URL` | unset | Use another database instead, for example a free PostgreSQL on Neon (also install a driver such as `psycopg2-binary`). On Render's free tier the disk is ephemeral, so with SQLite the reviews, invoice records and vendor notes reset on every redeploy. |

The dev server (`python -m src.api.server`) listens on `127.0.0.1:8000` with auto-reload; in production run `uvicorn src.api.server:app --host 0.0.0.0 --port <port>`.

## Evaluation

The rules and the duplicate check are measured against files whose right answer is known by construction: each file is built from a specification, so what the system should say is decided before the code sees it. Everything is offline and deterministic (fixed seeds), and the tests in [`tests/test_evaluation.py`](https://github.com/vishnuatgit/SupplyTrace/blob/main/tests/test_evaluation.py) fail CI if a result gets worse.

- Date: 2026-11-29
- Command: `python -m scripts.evaluate` (prints these tables; about 10 seconds)

**Validation rules.** 1,069 files: 1,000 from the synthetic generator with a seed the model never trains on (2026), each valid or with one injected defect, and 69 hand-written edge cases: whitespace and comma decimals, zero and exactly-at-the-limit amounts, `NaN` and non-ASCII digits, an ID that is only a line, payment or party ID, amounts under other tag names, wrappers nested 20 and 90 levels deep, files with only the required fields, several defects at once, and files that must be refused (empty, malformed, DTD, entity expansion, nested over 100 levels). Positive means the rule is broken.

| Rule | TP | FP | FN | TN | Precision | Recall | F1 |
|:--|--:|--:|--:|--:|--:|--:|--:|
| `missing_id` | 85 | 0 | 0 | 984 | 1.000 | 1.000 | 1.000 |
| `missing_amount` | 68 | 0 | 0 | 1001 | 1.000 | 1.000 | 1.000 |
| `amount_not_numeric` | 83 | 0 | 0 | 986 | 1.000 | 1.000 | 1.000 |
| `amount_negative` | 75 | 0 | 0 | 994 | 1.000 | 1.000 | 1.000 |
| `amount_above_review_limit` | 74 | 0 | 0 | 995 | 1.000 | 1.000 | 1.000 |

Overall status, expected (rows) against actual (columns), where `REJECTED` is a file refused before any rule runs:

| | VALID | INVALID | REQUIRES_REVIEW | REJECTED |
|:--|--:|--:|--:|--:|
| **VALID** | 680 | 0 | 0 | 0 |
| **INVALID** | 0 | 308 | 0 | 0 |
| **REQUIRES_REVIEW** | 0 | 0 | 74 | 0 |
| **REJECTED** | 0 | 0 | 0 | 7 |

All 1,069 files got the expected status and the expected set of broken rules. The evaluation found one bug, now fixed (with a regression test): with `<Invoice>` as the root, an `ID` inside an `InvoiceLine`, `PaymentMeans` or a party sat three levels deep and was taken for the transaction ID, so an invoice with no real ID passed as `VALID` (3 of the first run's 1,069 files, `missing_id` recall 0.965). Two results are design decisions rather than checks of a standard: the review-limit rule is only checked when every other rule passes, and an amount with an explicit plus sign (`+120.00`) is not a plain decimal.

**Duplicate detection.** 520 pairs, 40 for each of 13 scenarios, checked in order against an in-memory database; each pair has its own supplier. Truth is *exact* (the same bytes), *likely* (the same invoice as a different file: re-formatted, an extra element, the supplier's name in other case and spacing, or the same number re-issued with a corrected amount and date) or *none* (two different invoices that look alike: a different number, amount and date; the same number from a different supplier; an amount one cent off; the same amount a month apart or with no dates).

| Flag | TP | FP | FN | TN | Precision | Recall | F1 |
|:--|--:|--:|--:|--:|--:|--:|--:|
| exact duplicate | 80 | 0 | 0 | 440 | 1.000 | 1.000 | 1.000 |
| likely duplicate | 160 | 40 | 40 | 280 | 0.800 | 0.800 | 0.800 |

Every correct flag pointed at the right earlier invoice (240 of 240). All 80 exact pairs and all five "must stay clear" near-miss scenarios came out right. The 40 false positives and 40 misses are two scenarios that follow from how the likely rule works, not from noise: a different invoice from the same supplier with the same amount within 7 days is flagged, because a resend under a new number looks identical (a person decides); and a resend that leaves out the supplier is not found, because a likely match needs a supplier. The 0.800 figures therefore depend on how many of those pairs the set holds; read the per-scenario table from the script, not just the totals.

**Risk model.** The holdout in the section above (300 train / 100 test, seed 42) is also a CI gate: the tests fail if the model's accuracy falls below 0.94, precision below 0.98, recall below 0.89 or ROC AUC below 0.95 (the measured values minus 0.02), or if it stops making the same calls as the rules.

Limits of all this: the data is synthetic and the labels come from the construction, written by the same person who wrote the rules, so it shows that the code does what its author intended (and catches slips like the bug above), not that the rules suit real invoices. The corpus has no real-world formats such as full UBL, Peppol or cXML documents, no line-total or tax checks (the rules do not have any), and the duplicate pairs are single pairs, not a long-running stream of invoices.

## Benchmarks

Processing time of `analyze_document()`, the function behind `POST /api/analyze`, over the 8 bundled samples and the 400 generated invoices (408 files; 1 warm-up pass, 5 timed passes, 2,040 timed invoices). The model is trained on a temporary synthetic batch; no network and no repository files are used.

| Metric | Value |
|:--|--:|
| Invoices per second | 28.9 |
| p50 ms per invoice | 32.32 |
| p95 ms per invoice | 47.72 |
| max ms per invoice | 109.84 |
| Batch of 20 files, median ms | 702.8 |

- Machine: Python 3.11.9, AMD64 Family 25 Model 80 Stepping 0 (AuthenticAMD), Windows-10-10.0.26300-SP0
- Date: 2026-11-10
- Command: `python -m scripts.benchmark --warmup 1 --runs 5`

This is an in-process measurement on a local laptop (single process, sequential), not a load test of the live demo. Results vary with hardware; the batch row is 20 sequential calls of the same function.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest                     # unit and integration tests, with coverage
ruff check . && ruff format --check .
```

The suite covers XML parsing and safety (DTDs, entity expansion, depth, size limits, empty files, parse-error positions), every validation rule, the rule checklist and every example on the rules page, line locating, the risk explanation (it must add up to the score), the single, batch and streamed endpoints (including that they agree and report the audit timestamp they wrote), the audit log, its filters and the dashboard overview, the review workflow (state transitions, API and an end-to-end run), duplicate detection with crafted invoices, the vendor statistics and the trusted flag (which must not change a result), the model card's holdout metrics, the evaluation gates above, the rate limits, and the frontend's security headers. The tests use FastAPI's `TestClient` and temporary directories; they need no network and never write to the repository's `data/` or `results/`. CI runs the same commands on every push.

## Deploy on Render

The repository includes a [Render Blueprint](https://github.com/vishnuatgit/SupplyTrace/blob/main/render.yaml) for a free web service:

1. Push the repository to GitHub.
2. In the Render dashboard choose **New > Blueprint**, select the repository and apply `render.yaml`.
3. When the deploy finishes, open the service URL and put it under [Live demo](#live-demo).

The Blueprint uses these settings, which can also be entered by hand for a plain web service:

| Setting | Value |
|:--|:--|
| Runtime | Python, `PYTHON_VERSION=3.11.9` |
| Plan / region | Free / Singapore |
| Build command | `pip install -r requirements.txt && python -m scripts.generate_data && python -m scripts.run_pipeline` |
| Start command | `uvicorn src.api.server:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/healthz` |

The environment variables in [Configuration](#configuration) can be added in the service's **Environment** settings; the defaults suit the demo. Render's free disk is ephemeral: the synthetic batch is generated during the build, the server regenerates it on startup if it is missing, and the audit log is reset on every restart or redeploy.

## API overview

| Method | Path | Description |
|:--|:--|:--|
| `POST` | `/api/analyze` | Multipart upload (`file`, must end in `.xml`, up to 1 MB). Returns `filename`, `id`, `status`, `errors`, `findings` (each broken rule with `line`, `end_line` and a `note`), `checks` (all five rules with `state`, `outcome`, `line` and `note`), `fields` (where the ID and amount were found), `features`, `prediction` (`risk_score`, `risk_flag`, or `"N/A"` without a model), `risk_drivers` (`base` and per-feature `contributions` in percentage points), `processing_ms`, `timings_ms` (`parse`, `validate`, `score`, `locate`), `logged` and `logged_at` (the audit entry's timestamp), plus `fingerprint`, `duplicate`, `vendor` and `review`. `400` for a non-XML name, an empty file, a DTD, too-deep nesting or malformed XML (the body then also has `line`, `column` and `reason`); `413` for a file over the limit. |
| `POST` | `/api/analyze/batch` | Multipart upload of up to 20 `files`. Returns `count`, a per-status `summary` and `results` in the same shape as `/api/analyze`; a file that cannot be read gets status `REJECTED` with the reason (and `parse_error` for malformed XML). `400` for more than 20 files; `413` for a request body over the batch limit. |
| `POST` | `/api/analyze/batch/stream` | The same batch as newline-delimited JSON: a `start` line, one `result` line per file as soon as it is checked, and a `summary` line. |
| `GET` | `/api/overview` | The dashboard, from the audit log: totals per status and source, valid share, invalid rate, average risk, a 10-bin risk histogram split by flag, the top reasons and the `recent` (1 to 50) newest entries. |
| `GET` | `/api/audit` | Audit log entries, newest first. Query: `status`, `origin` (`web`, `web-batch`, `pipeline`, `vendor`), `q` (searches file names and IDs) and `limit` (1 to 500, default 50). Returns `total`, `counts` per status, `matching` and `entries`, each with the parsed `entry` and its exact JSON `line`. |
| `GET` | `/api/vendors` | Vendors with statistics, notes and trusted flag. Query: `q`, `trusted`, `sort` (`name`, `invoices`, `total`, `duplicates`, `risk`, `last_seen`). |
| `GET` | `/api/vendors/{id}` | One vendor. `404` for an unknown id. |
| `GET` | `/api/vendors/{id}/invoices` | The vendor's invoices, newest first. Query: `status`, `duplicates`, `limit` (1 to 500, default 100). |
| `PUT` | `/api/vendors/{id}` | Save `notes` (up to 2,000 characters) and/or `trusted`, with the `actor` (1 to 60 characters). `422` if neither is sent; a real change is written to the audit log. |
| `GET` | `/api/reviews` | The review queue, newest first. Query: `state` (`open`, `approved`, `rejected`), `status`, `assignee` (a name or `unassigned`), `q`, `limit` (1 to 500, default 100). Returns `counts` per state, `matching`, `reviews` and `assignees`. |
| `GET` | `/api/reviews/{id}` | One review with its stored analysis and full `history`. `404` if it does not exist. |
| `POST` | `/api/reviews` | Multipart upload (`file`, optional `actor`): the file is analysed again and an `INVALID` or `REQUIRES_REVIEW` invoice is queued. `400` for a `VALID` one; `created` is false if the file is already queued. |
| `POST` | `/api/reviews/{id}/assign` | JSON `reviewer` and `actor` (1 to 60 characters each). `409` if the review is already decided. |
| `POST` | `/api/reviews/{id}/comments` | JSON `actor` and `comment` (1 to 2,000 characters), allowed in any state. |
| `POST` | `/api/reviews/{id}/approve`, `/reject` | JSON `actor` and `comment` (required). `409` if the review is already decided. |
| `GET` | `/api/rules` | The validation rules in plain language, with examples, and where the ID and amount are looked for. |
| `GET` | `/api/model` | The model card: settings, features with importances, training data and holdout metrics. |
| `GET` | `/api/samples` | The sample invoices (`id`, `label`, `filename`, `description`, `expected` status). |
| `GET` | `/api/samples/{id}` | One sample invoice as XML. |
| `GET` | `/api/stats` | Totals from the last batch run (`powerbi_summary.csv`), for BI tools. |
| `GET` | `/api/history` | The 15 most recent rows of `results/results.csv`, newest first. |
| `GET` | `/healthz` | Liveness check: `{"status": "ok"}`. |
| `GET` | `/docs` | Interactive API docs generated by FastAPI, grouped by tag. |
| `GET` | `/` | The web app (served with a strict Content-Security-Policy). |

## Project structure

```text
SupplyTrace/
├── setup.py               build hook: ships the command-line subset of src/ as the `supplytrace` package
├── frontend/
│   ├── index.html         the seven views: check (dashboard), batch, review, vendors, audit log, rules and model, about
│   ├── styles.css         dark and light themes
│   ├── favicon.svg
│   └── js/
│       ├── main.js        hash router, theme toggle, wiring between views
│       ├── theme.js       applies the saved theme before the page paints
│       ├── check.js       Payload Inspector: samples, upload, sandbox editor, checking
│       ├── pipeline.js    the live "How it works" panel and the inspector's pipeline strip
│       ├── result.js      verdict, rule checklist, XML panel, risk card, report download
│       ├── xml-view.js    XML with syntax colours, line numbers and marked lines
│       ├── overview.js    KPI ribbon, charts, Recent Analyses, 30-second refresh
│       ├── charts.js      SVG charts: ring, histogram, bars, strip plot, gauge, waterfall
│       ├── batch.js       streamed batch with live rows, summary, sortable table, drawer, CSV/JSON
│       ├── review.js      review queue and one review: assign, comment, approve, reject, history
│       ├── vendors.js     vendor directory and one vendor: statistics, notes, trusted flag, invoices
│       ├── reviewer.js    the reviewer name remembered in the browser
│       ├── audit.js       audit log filters, search, JSON lines, export
│       ├── reference.js   rules and model card
│       ├── api.js         requests, streaming, error messages, upload limits
│       └── ui.js          DOM helpers, formatting, toasts, tabs, drop zones
├── src/
│   ├── api/               server.py (endpoints, security headers), analysis.py (the single-file
│   │                      pipeline), security.py (rate limit, HSTS), upload_limit.py, samples/ (one-click sample invoices)
│   ├── ingestion/         xml_loader.py (safe parse, flatten), parser.py (find ID and amount),
│   │                      locator.py (line numbers)
│   ├── validation/        rules.py (the rules, the checklist and the validator)
│   ├── evaluation/        rules_eval.py, duplicates_eval.py, metrics.py (the evaluations)
│   ├── invoices/          fields.py (key fields), store.py (fingerprints and duplicate detection)
│   ├── reviews/           store.py (review queue, assignment, comments, history)
│   ├── vendors/           store.py (vendor statistics, notes, trusted flag)
│   ├── storage/           schema.py (tables), database.py (engine), demo.py (starter data)
│   ├── features/          extractor.py (risk signals)
│   ├── prediction/        model.py (RiskPredictor and its explanation), model_card.py (holdout evaluation)
│   ├── pipeline/          orchestrator.py (batch run), synthetic.py (data generator),
│   │                      bootstrap.py (startup data check)
│   ├── dashboard/         exporter.py (summary CSV for BI tools), overview.py (dashboard numbers)
│   └── utils/             audit.py (audit log writer and reader)
├── scripts/               generate_data.py, run_pipeline.py, evaluate.py, benchmark.py
├── tests/                 pytest suite
├── docs/                  architecture.md, process-flows.md, roadmap.md, sdlc.md, walkthroughs/, screenshots/
├── render.yaml            Render Blueprint for the live demo
├── requirements.txt       pinned runtime dependencies
└── requirements-dev.txt   test and lint tools
```

## Limitations

- The risk model is trained on synthetic invoices with simulated outcomes. Real use would need outcome data from the downstream system, and the scores are not calibrated probabilities.
- Five rules only: no checks on line totals, tax, dates or currencies. Duplicate detection is separate from the rules and compares only supplier, invoice ID, amount and issue date.
- Repeated elements, such as several invoice lines, collapse to the last one when flattened, and XML attributes are ignored.
- The audit log is one shared file: every visitor sees the same log and dashboard, and on Render's free tier it resets on every restart or redeploy.
- The model is retrained at every startup; there is no saved, versioned model.
- No accounts or authentication. It is a demo, not a multi-user service: anyone who can reach it can check files, approve or reject reviews and edit vendor notes, and the names typed as "actor" are not verified. See [SECURITY.md](https://github.com/vishnuatgit/SupplyTrace/blob/main/SECURITY.md) for what the demo does and does not protect and how to report a problem.
- Write requests are rate-limited per client address (30 a minute, 6 for batch checks) by an in-memory limiter, so the counts reset on restart and are not shared between instances. Behind a proxy the address comes from `X-Forwarded-For` only when `SUPPLYTRACE_TRUSTED_PROXIES` says how many proxies add to it (1 in `render.yaml`; 0, the default, ignores the header). I could not confirm from Render's documentation exactly what its proxy chain writes, so if all visitors share one limit, check that setting.
- The evaluations use synthetic data with answers known by construction (see Evaluation), so they do not show how the rules or the duplicate check do on real invoices.

## Contributing

Fixes and ideas are welcome: [CONTRIBUTING.md](https://github.com/vishnuatgit/SupplyTrace/blob/main/CONTRIBUTING.md) has the ground rules, the setup and the checks to run. Report security problems privately, as [SECURITY.md](https://github.com/vishnuatgit/SupplyTrace/blob/main/SECURITY.md) says.

## Author

Built by Chandana Vishnu Jayanth · [Portfolio](https://vishnuatgit.github.io) · [Case study](https://vishnuatgit.github.io/projects/supplytrace.html) ([PDF](https://vishnuatgit.github.io/pdf/supplytrace-case-study.pdf))

## License

[MIT](https://github.com/vishnuatgit/SupplyTrace/blob/main/LICENSE) © 2026 Chandana Vishnu Jayanth
