# Contributing

Thanks for helping. SupplyTrace is small and run by one person, so short, focused pull requests are easiest to review. For anything bigger than a fix, open an issue first.

## Ground rules

- **Synthetic invoices only.** No real invoices, vendor names, GSTINs or bank details in issues, pull requests, tests or samples.
- **A person decides.** SupplyTrace flags and explains; it never approves or rejects an invoice by itself.
- **The history is append-only.** Nothing may edit or delete a past review entry.
- **The risk score stays labelled experimental.** It is trained on synthetic data.
- **XML is untrusted.** Parse it only with `defusedxml`, inside the size and depth limits.
- **Free only:** open-source packages with permissive licences, no paid services.
- **Security problems** go to private reporting (see [SECURITY.md](SECURITY.md)), never a public issue.

## Set up

Python 3.11 or 3.12:

```bash
git clone https://github.com/YOUR_USERNAME/SupplyTrace.git
cd SupplyTrace
python -m venv .venv
source .venv/bin/activate                # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt      # the same locked packages as CI
python -m src.api.server                 # http://127.0.0.1:8000
```

The first start makes the synthetic invoices and trains the model, which takes a few seconds.

## Before you open a pull request

```bash
ruff check . && ruff format --check .
python -m pytest
```

CI runs the same checks, a dependency audit and a Docker build with a smoke test; all must pass before a merge. Add a line to `CHANGELOG.md` for anything a user would notice, and update the README if you change what it describes.

## Adding or changing a validation rule

Each rule needs a passing and a failing example, its line number in the result, and a row in the README's [validation rules](README.md#validation-rules). Then run the [evaluation](README.md#evaluation) and put the before and after numbers in the pull request.

## Adding a dependency

Add it to the right `.in` file, then regenerate the locked `.txt` file with hashes (the command is at the top of it) and check that `pip-audit` finds nothing.
