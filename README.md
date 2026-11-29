# ChangeRadar 📡

> **Deterministic Code Change Impact Analysis & Developer Intelligence Platform**

ChangeRadar analyzes code changes in software repositories and identifies potentially affected components, dependent functions, API endpoints, and test cases before developers merge pull requests. It combines multi-language static AST parsing, dependency call graph construction, change-impact blast radius calculation, risk policy evaluation, and official GitHub Actions CI integration with strictly zero LLM hallucinations.

---

## Architecture Overview

ChangeRadar executes a 6-stage orchestrated pipeline:

```
Code Change (Git Diff)
         │
         ▼
[ Stage 1: Detect Changes ] ──── Multi-language AST symbol line-range matching
         │
         ▼
[ Stage 2: Dependency Graph ] ── NetworkX BFS blast-radius & caller call chains
         │
         ▼
[ Stage 3: Impact Propagation ] ─ Blast-radius traversal & transitive caller chains
         │
         ▼
[ Stage 4: Risk Scoring ] ────── Multi-factor mathematical risk assessment & policy gates
         │
         ▼
[ Stage 5: Target Validation ] ── Code citation & confirmed targeted test suite mapping
         │
         ▼
[ Stage 6: Change Impact Report ] ─ Risk tiers (High/Medium/Low) + Verification plans
```

---

## Supported Languages

ChangeRadar provides static AST analysis and dependency call-graph extraction across major software ecosystems via standard library AST and Tree-sitter grammars:

- **Python** (native AST & Tree-sitter: functions, classes, decorators, imports)
- **JavaScript** (`.js`, `.jsx`, `.mjs`, `.cjs`: ESM/CJS exports, imports, arrow functions)
- **TypeScript / TSX** (`.ts`, `.tsx`, `.mts`, `.cts`: types, interfaces, classes, barrel exports)
- **Go** (`.go`: package-level functions, structs, receiver methods, interface implementations)
- **Java** (`.java`: package declarations, classes, methods, interface contracts)
- **Rust** (`.rs`: modules, structs, traits, impl blocks, pub fn declarations)
- **C & C++** (`.c`, `.cpp`, `.cc`, `.cxx`, `.h`, `.hpp`: functions, classes, namespaces)

---

## 3-Way Comparative Benchmark Results (Section 10)

Evaluation across verified repository modification scenarios:

| Architecture / Pipeline | Precision@3 | Precision@5 | Recall@3 | Recall@5 | Evidence Validity | Unsupported Claim Rate | Latency |
|---|---|---|---|---|---|---|---|
| **1. Static Dependency Only** | 1.00 | 1.00 | 0.68 | 1.00 | 100.0% | 0.0% | ~0.14 ms |
| **2. Semantic Retrieval Only** | 1.00 | 1.00 | 0.55 | 0.75 | 100.0% | 0.0% | ~125 ms |
| **3. Hybrid (Static + RAG + Reasoner)** | **1.00** | **0.90** | **0.68** | **0.90** | **100.0%** | **0.0%** | **~17 ms** |

To reproduce the benchmark:
```bash
python scripts/run_benchmark.py
```

---

## Project Structure

```
changeradar/
├── .github/
│   └── workflows/
│       └── changeradar.yml           # Sample GitHub Actions CI workflow
├── action.yml                        # Composite GitHub Action for ChangeRadar
├── alembic/                          # Database migrations for schema management
├── app/
│   ├── api/v1/endpoints/             # REST endpoints (analysis, repos, PRs, security, architecture)
│   ├── cli/
│   │   └── ci_runner.py              # Standalone deterministic CI runner CLI
│   ├── core/                         # Custom error types and exception handlers
│   ├── models/                       # SQLAlchemy ORM models (Repository, Symbol, Dependency, PR, etc.)
│   ├── schemas/                      # Pydantic v2 validation models
│   ├── services/                     # AST parsers, tree-sitter, dependency graph, PR analysis
│   └── main.py                       # FastAPI application entrypoint
├── docs/
│   └── GITHUB_INTEGRATION_AND_CI.md  # Comprehensive GitHub Integration & CI guide
├── frontend/                         # Next.js 16 (App Router) + Tailwind CSS + Lucide Icons
│   ├── app/                          # Dashboard pages and route layouts
│   ├── components/                   # UI primitives and shared components
│   ├── features/                     # Feature modules (dashboard, security, graph, etc.)
│   ├── public/                       # Static branding assets
│   ├── next.config.ts                # Next.js configuration
│   └── package.json                  # Frontend dependencies
├── scripts/
│   ├── test_integration.py          # Standalone integration verification script
│   └── run_benchmark.py             # 3-way benchmark evaluation runner
├── tests/                            # Automated unit, integration, and CI contract tests (303 tests)
├── docker-compose.yml                # PostgreSQL 16 & API container definitions
├── Dockerfile                        # Backend API Docker build configuration
├── pytest.ini                        # Pytest configuration
├── requirements.txt                  # Full backend dependencies
├── requirements-ci.txt               # Lightweight CI runner dependencies (zero external AI deps)
├── .env.example                      # Environment template (no secrets)
├── .gitignore                        # Multi-runtime exclusion rules
└── README.md
```

---

## Quickstart & Setup Guide

### 1. Environment Configuration

Copy the template environment file:

```bash
cp .env.example .env
```

Configure your environment settings in `.env`:
- `DATABASE_URL`: PostgreSQL connection string (defaults to `postgresql://changeradar:changeradar@localhost:5432/changeradar` or local SQLite).
- `APP_ENV`: `development` or `production`.
- `GITHUB_TOKEN`: (Optional) GitHub Personal Access Token or Actions token for PR comment publishing.
- `GITHUB_WEBHOOK_SECRET`: (Optional) HMAC secret used to verify incoming GitHub webhook events.

---

### 2. Backend Setup (Python 3.11+)

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# 2. Install backend dependencies
pip install --upgrade pip
pip install -r requirements.txt

# 3. Apply database migrations
alembic upgrade head

# 4. Start the FastAPI development server
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- **Interactive API Documentation (Swagger):** `http://localhost:8000/docs`
- **Health Check Endpoint:** `http://localhost:8000/api/v1/health`

---

### 3. Frontend Setup (Node.js 18+)

```bash
# 1. Navigate to the frontend directory
cd frontend

# 2. Install Node.js dependencies
npm install

# 3. Start the Next.js development server
npm run dev
```

- **ChangeRadar Dashboard:** Open `http://localhost:3000` in your browser.

---

### 4. Running with Docker & PostgreSQL

```bash
# 1. Start PostgreSQL database container
docker compose up -d db

# 2. Apply database migrations
alembic upgrade head

# 3. Start API container
docker compose up api
```

---

### 5. Running Automated Test Suites

```bash
# Run the full automated test suite (303 tests passing)
pytest

# Run dedicated CI runner and GitHub Actions contract tests (22 tests)
pytest tests/test_ci_runner.py tests/test_github_action.py

# Run frontend typecheck
cd frontend
npm run typecheck
```

*(303 automated unit & integration tests passing)*

---

## GitHub Actions & CI/CD Integration (Phase 19.6)

ChangeRadar provides official GitHub Actions integration and a standalone CI runner for deterministic change-impact analysis and RiskPolicy evaluation with **strictly zero LLM hallucinations or external AI API dependencies**.

### Key Capabilities
- **Official Composite Action (`action.yml`):** Works out of the box in your repository or in external consumer repositories (`uses: your-org/changeradar@v1` or `uses: ./`).
- **Standalone CI Runner:** Executes AST code parsing, dependency blast-radius calculation, and policy evaluation via `python -m app.cli.ci_runner` without requiring a running server or persistent database.
- **Configurable Risk Gates:** Block pull requests automatically on breaking API changes or when the computed multi-factor risk score exceeds your chosen `--risk-threshold`.
- **Automated PR Feedback:** Posts idempotent sticky Markdown comments on GitHub Pull Requests and sets official commit status checks (`success`, `failure`, `error`).
- **Step Summary & Annotations:** Automatically appends detailed analysis tables to `$GITHUB_STEP_SUMMARY` and creates native GitHub workflow annotations (`::notice::`, `::warning::`, `::error::`).
- **Secret Redaction:** Automatically sanitizes GitHub tokens and sensitive credentials from logs and outputs.

---

### Quick Example Workflow (`.github/workflows/changeradar.yml`)

```yaml
name: ChangeRadar Impact Analysis

'on':
  pull_request:
    types: [opened, synchronize, reopened]
  push:
    branches: [main]

permissions:
  contents: read
  pull-requests: write   # Required to publish sticky PR comment
  statuses: write        # Required to publish commit status check

jobs:
  impact-analysis:
    name: Deterministic Change Impact Analysis
    runs-on: ubuntu-latest

    steps:
      - name: Checkout repository
        uses: actions/checkout@v4
        with:
          fetch-depth: 0   # Essential: ensures base and head commit history is available

      - name: Set up Python 3.11
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'
          cache: 'pip'

      - name: Run ChangeRadar Analysis & Policy Gate
        id: changeradar
        uses: ./   # Or 'your-org/changeradar@v1' when consumed externally
        with:
          base-sha: ${{ github.event.pull_request.base.sha || 'HEAD~1' }}
          head-sha: ${{ github.event.pull_request.head.sha || github.sha }}
          fail-on: 'FAILED'           # 'FAILED' (default), 'WARNING', or 'NEVER'
          risk-threshold: 75.0        # Optional: fail policy gate if risk score >= 75.0
          publish: ${{ github.event_name == 'pull_request' }}
          github-token: ${{ secrets.GITHUB_TOKEN }}
          pr-number: ${{ github.event.pull_request.number }}
          output-json: 'changeradar-report.json'
          output-markdown: 'changeradar-summary.md'

      - name: Inspect Outputs
        run: |
          echo "Verdict: ${{ steps.changeradar.outputs.verdict }}"
          echo "Risk Score: ${{ steps.changeradar.outputs.risk-score }}/100"
          echo "Blast Radius: ${{ steps.changeradar.outputs.blast-radius }} components"
          echo "Breaking Changes: ${{ steps.changeradar.outputs.breaking-changes }}"
```

---

### Action Inputs Reference (`action.yml`)

| Input | Description | Default |
|---|---|---|
| `base-sha` | Base commit SHA or branch ref to compare against | `${{ github.event.pull_request.base.sha }}` |
| `base-ref` | Alias for `base-sha`: branch name or commit ref (e.g. `main`, `origin/main`) | `""` |
| `head-sha` | Head commit SHA to analyze | `${{ github.event.pull_request.head.sha \|\| github.sha }}` |
| `head-ref` | Alias for `head-sha`: branch name or commit ref | `""` |
| `repo-path` | Path to checked out Git repository | `${{ github.workspace }}` |
| `risk-threshold` | Numeric risk score threshold (0.0 - 100.0). Blocks CI if risk score >= threshold | `""` |
| `fail-on` | Policy gate threshold: `FAILED` (default), `WARNING`, or `NEVER` | `FAILED` |
| `publish` | Whether to post sticky PR review comment and commit status check | `false` |
| `github-token` | GitHub token with `pull-requests:write` and `statuses:write` permissions | `${{ github.token }}` |
| `pr-number` | Pull Request number for review comment | `${{ github.event.pull_request.number }}` |
| `output-json` | File path to write structured JSON analysis report | `changeradar-report.json` |
| `output-markdown` | File path to write Markdown summary report | `changeradar-summary.md` |
| `install-deps` | Whether to automatically install ChangeRadar Python CI dependencies | `true` |

---

### Action Outputs Reference

| Output | Description |
|---|---|
| `verdict` | Policy gate verdict (`PASSED`, `WARNING`, or `FAILED`) |
| `risk-score` | Evaluated multi-factor risk score (0.0 - 100.0 points) |
| `changed-files` | Total number of changed source files |
| `blast-radius` | Total number of downstream affected components |
| `breaking-changes` | Number of breaking public API changes detected |
| `report-path` | Path to generated JSON report file on runner |
| `summary-path` | Path to generated Markdown summary file on runner |

---

### Exit Code Reference

The CI runner exits with deterministic Unix process exit codes:

| Exit Code | Constant | Meaning | Result in CI |
|---|---|---|---|
| `0` | `EXIT_PASSED` | Gate passed (`PASSED` or allowed `WARNING`) | CI step succeeds |
| `1` | `EXIT_FAILED` | Gate failed (breaking changes, policy failure, or risk threshold exceeded) | CI step fails & blocks PR merge |
| `2` | `EXIT_ERROR` | Execution error (missing commit SHA, shallow clone missing base commit) | CI step fails with diagnostic log |
| `3` | `EXIT_INVALID_ARGS` | Invalid CLI arguments or path is not a Git repository | CI step fails |

---

### Standalone CLI Execution

You can also run the CI runner directly without GitHub Actions:

```bash
# Basic deterministic analysis against main
python -m app.cli.ci_runner --base-ref main --head-ref HEAD

# Strict gating with risk threshold and report outputs
python -m app.cli.ci_runner \
  --base-sha origin/main \
  --head-sha HEAD \
  --risk-threshold 70.0 \
  --fail-on WARNING \
  --output-json ./reports/impact.json \
  --output-markdown ./reports/summary.md
```

For complete setup instructions, webhook configuration, and GitHub Actions workflow examples, see the [GitHub Integration & CI/CD Guide](docs/GITHUB_INTEGRATION_AND_CI.md).
