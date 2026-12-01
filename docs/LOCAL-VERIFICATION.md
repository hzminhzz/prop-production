# Commit-bound local verification

GitHub owns reviewed source and history. Local checks establish deterministic
engineering evidence; they do not create an independent G2 certificate, provider
qualification or trading authority. The authoritative engineering gate for
this program is the credential-free `scripts/verify-local.sh all` on the VPS,
using clean, pinned copies of all three repositories. Record the exact commit
SHAs, full terminal output, test counts and compatibility digest in private
evidence. GitHub Actions remains an optional manual diagnostic only; hosted
runner failures are not substitutes for, or failures of, local verification.
Respect every separately enforced repository protection.

## One compatibility authority

[compatibility.json](../src/prop_production/compatibility.json) pins the exact
copytrade-pm and trading-connector revisions, CCXT version and contract/sizing
schemas. The application revision is the Git commit containing that file.
Runtime research access, qualification output, deployment and this verifier consume
that same manifest. Package constraints are checked against it; uv.lock records the
resolved dependency artifacts. No README SHA or historical worktree path overrides it.

Inspect the pins before choosing clean worktrees:

```bash
PYTHONPATH=src python3 -m prop_production.compatibility
export PROP_RESEARCH_ROOT=/absolute/path/to/clean/pinned-copytrade-pm
export PROP_CONNECTOR_ROOT=/absolute/path/to/clean/pinned-trading-connector
bash scripts/verify-local.sh all
```

The script requires a clean reviewed application commit and exact clean companion
commits. It verifies source, tests, docs, lockfiles and untracked project files.
Ignored private runtime/cache paths are not source authority.

The existing entrypoint runs:

1. Python 3.13 and 3.14 application suites, including actual signed SQLite exports
   from the pinned research producer for both fixed-k with absent leader NAV and
   explicit legacy NAV sizing; Ruff, ty, complementary strict mypy, status and synthetic smoke.
2. Application wheel/sdist build and whitespace check.
3. All connector provider tests with the pinned research source available, plus
   connector lint/build. The legacy prospective Combo2 canary is explicitly optional
   when its separate unmerged capture extension is absent.
4. Native Guardian/Propr and Bybit adapter tests in the pinned connector environment.
5. The complete research suite with every extra installed, lint/format, capability
   validation and package build.

The pinned research suite includes a read-only HTTP frontend contract test.
The verifier first runs `npm ci` and `npm run build` in the pinned research
checkout's `ops/control-center` directory. Keep companion Python environments
prewarmed and package builds offline for reproducible VPS verification.

The final receipt binds application, research and connector SHAs plus the SHA-256
of the compatibility manifest. Record exact Python/uv versions and pass/skip counts.
Keep the full terminal receipt and its digest in owner-only evidence storage outside
Git. Review the actual diff before merging and repeat relevant gates after changes.

`bash scripts/verify-local.sh app` is useful for application-only checks and does
not establish cross-repository compatibility. `GATE_CLEAN=0` is development-only;
its output cannot be called clean-revision acceptance. Missing gates stay visible.

## Static source coverage and checker conditions

The root uv lock pins ty 1.0.0. Run the locked static checks before focused tests:

```bash
uv run --frozen --group dev ruff check src tests scripts
uv run --frozen --group dev --extra connector ty check --output-format concise -v
uv run --frozen --group dev mypy
uv run --frozen --group dev pytest -q tests/test_type_contracts.py
```

The positive ty scope in `pyproject.toml` covers every Python file in
`src/`, `packages/copytrade-kernel/src/`, `scripts/`, and `tests/`.
New files in those directories join the gate automatically. Application, Guardian,
execution, reconciliation, and all ten shared-kernel modules are checked without
diagnostic exclusions. `scripts/verify-local.sh` runs ty for Python 3.13 and
3.14 and refuses an empty indexed scope even when ty itself returns zero.
It prints the actual indexed count in `LOCAL_TYPES_DONE`.

One file has a separate environment disposition:
`tests/checkpoint_paper_producer.py` imports the exact pinned research producer
and its fixtures. It is excluded only from the application-only check; the
`all` gate checks it explicitly with the pinned research source and tests on
ty's search path. It is not a production dependency or an unchecked acceptance helper.

Narrow checker limitations with ty 1.0.0 and pytest 8.4.2:

- `tests/test_checkpoint_crash.py` uses pytest's dynamically assigned
  `FixtureFunctionDefinition.__wrapped__` to execute the fixture in a subprocess.
  Only that attribute diagnostic is suppressed.
- The existing `pytest.skip` calls in `test_checkpoint_crosstree.py`,
  `test_execution_capability_contract.py`, and `test_v4_market_identity.py`,
  plus `pytest.fail` in `test_release_integrity.py`, trigger incorrect implicit
  receiver diagnostics on pytest's `_WithException` callable protocol. Only
  those argument diagnostics are suppressed at the affected calls. Runtime tests
  retain their original skip/fail behavior.

The adoption is **conditional** on retaining strict mypy 1.18.2 for the existing
application/kernel scope. ty 1.0.0 has no equivalent to `no-untyped-call`; Ruff
annotation rules cannot check whether a typed caller invokes an untyped function.
The executable regression in `tests/test_type_contracts.py` demonstrates both
ty's limitation and mypy's retained rejection of untyped definitions/calls.
The same suite proves rejection of argument, return, optional, assignment,
attribute, protocol, dataclass, and shared-kernel violations. Remove the
complementary checker only after those guarantees have an equivalent passing gate.

References: [ty migration guide](https://docs.astral.sh/ty/reference/migration/),
[untyped-call tracking](https://github.com/astral-sh/ty/issues/4381).
No benchmark or production deployment is part of these engineering checks.

## Scope and safety

Tests use invented identities, fixture signatures and synthetic broker responses.
The release activation tests exercise content drift, startup/heartbeat failure,
exact pointer/unit restoration, SIGKILL recovery and SQLite WAL-safe backup in
isolated temporary directories. They do not establish a protected systemd deployment.

An Actions billing/job-start failure is not a source failure. A separately required
external check still cannot be bypassed. No test, mode flag or signature permits
broker mutations. Authenticated read-only observation remains a distinct protected
operation with dedicated credentials.

Follower equity/headroom, selected source identity and scope, causal clocks,
reconciliation, actual follower economics, four-week paper evidence and independent
G0–G4 attestations retain their owning gates. Sizing comes only from the signed
`FIXED_K_NATIVE_QUANTITY` member `k`; the retired `ALLOCATION_OVER_LIVE_NAV` mode is
refused by the live release verifier. Pre-cutover `portfolio_release_v1` archives stay
auditable only through `scripts/verify_legacy_v1_journal.py`, which needs the original
signed envelope and trusted public key supplied explicitly.
