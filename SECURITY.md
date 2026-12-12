# Security policy

SupplyTrace is a portfolio project and a public demo on synthetic data, not a production service. Reports are still welcome.

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use GitHub's private reporting instead: on this repository, go to the **Security** tab and choose **Report a vulnerability**. If that option is not available, open an issue that says only that you have a security report (no details), and a private channel will be arranged.

Useful reports include the request or file that triggers the problem, what you expected and what happened. I will reply as soon as I can; this is a one-person project with no service-level promise.

## What the public demo does and does not protect

Does:

- XML is parsed with `defusedxml`: DTDs, entity expansion and external entities are refused, nesting is limited to 100 levels, and uploads are capped at 1 MB (20 files in a batch). Uploads are analysed in memory and never written to disk.
- The write endpoints are rate-limited per client address (30 requests a minute, 6 for batch checks), in memory.
- Every response carries a strict Content-Security-Policy (including `frame-ancestors 'none'`), `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options: DENY`, a restrictive `Permissions-Policy`, and same-origin opener and resource policies (only the health check at `/healthz` can be loaded by other sites), and `Strict-Transport-Security` over HTTPS.
- The Docker image runs as a non-root user, its base image is pinned by digest, every dependency is locked by hash, GitHub Actions are pinned to commit SHAs, CI runs `pip-audit`, and Dependabot proposes updates weekly. CodeQL, dependency review and OpenSSF Scorecard run on the repository.

Does not:

- **There are no accounts or authentication.** Anyone who can reach the demo can check files, send them to review, approve or reject reviews and edit vendor notes. The names typed into "actor" fields are not verified and are not an identity.
- **The data is shared.** Every visitor sees the same audit log, dashboard, review queue and vendor directory, so do not upload real invoices or anything confidential. On Render's free tier the data is also wiped on every restart.
- The rate limit is per process and in memory, so it resets on restart and would not be shared between several instances. It limits casual abuse, not a determined attacker with many addresses.
- No penetration test or independent security review has been done.

A real deployment would need authentication, per-user roles (so an approver is not the person who raised the review), a shared rate-limit store, persistent audit storage and a security review first.

## Supported versions

Only the latest commit on `main` (the live demo) is maintained.
