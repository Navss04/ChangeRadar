# ChangeRadar GitHub Integration & CI/CD Guide

Comprehensive guide for configuring, running, and integrating ChangeRadar's deterministic change-impact analysis and RiskPolicy gates with GitHub Pull Requests and GitHub Actions.

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [Prerequisites & Local Setup](#prerequisites--local-setup)
3. [Running Backend & Frontend Services](#running-backend--frontend-services)
4. [GitHub Authentication & Token Configuration](#github-authentication--token-configuration)
5. [Required GitHub Permissions](#required-github-permissions)
6. [Webhook Integration & HMAC-SHA256 Setup](#webhook-integration--hmac-sha256-setup)
7. [Pull Request Analysis Workflow](#pull-request-analysis-workflow)
8. [Standalone CI Runner CLI](#standalone-ci-runner-cli)
9. [GitHub Action Configuration](#github-action-configuration)
   - [Same Repository Usage](#same-repository-usage)
   - [External Consumer Repository Usage](#external-consumer-repository-usage)
10. [Exit Code Reference](#exit-code-reference)
11. [Security & Isolation Design](#security--isolation-design)
12. [Known Limitations & Best Practices](#known-limitations--best-practices)

---

## 1. Architecture Overview

ChangeRadar provides deterministic code-change impact analysis for GitHub pull requests. Unlike LLM-based code reviewers that may hallucinate non-existent symbols or miss breaking changes, ChangeRadar relies on:

- **Static AST Parsing:** Accurate detection of modified functions, classes, and exported symbols.
- **Dependency Call Graph:** BFS traversal computing the exact blast radius of affected components across the codebase.
- **RiskPolicy Evaluation:** Configurable rule gates evaluating blast radius, breaking API changes, and critical component sensitivity.
- **Automated PR Publishing:** Idempotent sticky markdown comments and official GitHub commit status checks (`success`, `failure`, `error`).

```
GitHub PR Opened / Synchronized
         │
         ├──► Webhook: POST /api/v1/github/webhook (HMAC-SHA256 verified)
         │       │
         │       ▼
         │    PullRequest Synchronized (DB) ──► Deterministic Impact Engine
         │                                              │
         │                                              ▼
         │                                      RiskPolicy Evaluated
         │                                              │
         │                                      ┌───────┴────────┐
         │                                      ▼                ▼
         │                                 PR Comment     Commit Status
         │
         └──► Standalone CI Runner / GitHub Action
                 (Runs directly in CI workflow without server dependency)
```

---

## 2. Prerequisites & Local Setup

- **Python:** 3.11+
- **Node.js:** 18+ and npm (for frontend dashboard)
- **Git:** 2.30+ installed and available on PATH
- **Operating System:** Linux, macOS, or Windows (WSL or native PowerShell)

### Installation

Clone the repository and install dependencies:

```bash
# Clone ChangeRadar
git clone https://github.com/your-org/changeradar.git
cd changeradar

# Install backend dependencies
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

---

## 3. Running Backend & Frontend Services

### Starting the FastAPI Backend

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

The API documentation and Swagger UI will be accessible at:
- **Swagger Docs:** `http://localhost:8000/docs`
- **Health Check:** `http://localhost:8000/api/v1/health`

### Starting the Next.js Frontend Dashboard

```bash
cd frontend
npm install
npm run dev
```

The dashboard will be available at `http://localhost:3000`.

---

## 4. GitHub Authentication & Token Configuration

ChangeRadar interacts securely with the GitHub REST API using token-based authentication.

### Environment Variables

Configure these settings in your `.env` file or CI environment:

| Variable | Description | Default |
|---|---|---|
| `GITHUB_TOKEN` | GitHub Personal Access Token or Actions token | *None* |
| `GITHUB_API_URL` | Base URL for GitHub API (for Enterprise Server) | `https://api.github.com` |
| `GITHUB_WEBHOOK_SECRET` | Secret key used to sign and verify webhook payloads | *None* |
| `GITHUB_TIMEOUT_SECONDS` | HTTP request timeout in seconds | `15` |
| `GITHUB_MAX_RETRIES` | Max exponential backoff retry attempts | `3` |

> **Security Note:** GitHub credentials are used exclusively on the backend and in CI runner environments. Tokens are never exposed to browser clients, stored in localStorage, or printed in plain text to logs.

---

## 5. Required GitHub Permissions

### For GitHub Actions (`${{ secrets.GITHUB_TOKEN }}`)

When running within GitHub Actions, configure the workflow job permissions:

```yaml
permissions:
  contents: read          # To check out code and inspect commit tree
  pull-requests: write   # To create/update PR analysis comment
  statuses: write        # To publish commit status check on head SHA
```

### For Personal Access Tokens (Classic PAT)

- `repo` (Full control of private repositories) or `public_repo` (For public repositories).

### For Fine-Grained Personal Access Tokens

- **Repository Permissions:**
  - `Pull requests`: Read & Write
  - `Commit statuses`: Read & Write
  - `Contents`: Read-only

---

## 6. Webhook Integration & HMAC-SHA256 Setup

ChangeRadar can automatically analyze PRs whenever developers open or update them.

### 1. Webhook Endpoint

- **URL:** `https://your-domain.com/api/v1/github/webhook`
- **Content type:** `application/json`
- **Secret:** Use the exact string set in `GITHUB_WEBHOOK_SECRET`
- **Events to trigger:** Select `Let me select individual events` -> `Pull requests`.

### 2. Security Verification

- The webhook endpoint verifies the `X-Hub-Signature-256` header using constant-time HMAC-SHA256 comparison (`hmac.compare_digest`).
- Payloads missing a valid signature are rejected with HTTP 401 Unauthorized.
- Duplicate deliveries are idempotently recognized and dropped via `X-GitHub-Delivery` caching.

---

## 7. Pull Request Analysis Workflow

When a PR event occurs:

1. **Ref Resolution:** Base commit and Head commit SHAs are identified.
2. **Deterministic Diff & AST Parsing:** AST nodes are extracted before and after the change; modified symbols and signatures are identified.
3. **Graph Impact Traversal:** Downstream components calling the modified symbols are collected up to configured search depths.
4. **Risk Scoring (0–100):** Multi-factor deterministic scoring:
   - Changed files & modified symbols.
   - Downstream blast radius.
   - Breaking API changes (signature modifications or removed public exports).
   - Component criticality weight (e.g., `core`, `auth`, `api` modules).
5. **RiskPolicy Gate:** Verdict is assigned:
   - `PASSED`: Risk score below warning threshold, zero blocking policy violations.
   - `WARNING`: Moderate risk detected; manual review recommended.
   - `FAILED`: Breaking changes detected or risk score exceeds critical failure threshold.
6. **Publishing:**
   - Sticky Markdown comment updated via marker `<!-- ChangeRadar Analysis -->`.
   - Commit status check posted on the exact head SHA:
     - `PASSED` -> `success`
     - `WARNING` -> `success` (description: review recommended)
     - `FAILED` -> `failure`
     - Analysis error -> `error`

---

## 8. Standalone CI Runner CLI

ChangeRadar includes a standalone CLI runner (`app.cli.ci_runner`) that can execute inside any CI runner without needing a running server or persistent database.

### Command-Line Arguments

```bash
python -m app.cli.ci_runner [OPTIONS]
```

| Argument | Description | Default |
|---|---|---|
| `--repo-path` | Path to checked out Git repository | `.` |
| `--base-sha`, `--base-ref` | Base commit SHA or branch ref to compare against | `HEAD~1` |
| `--head-sha`, `--head-ref` | Head commit SHA to analyze | `HEAD` |
| `--risk-threshold` | Optional numeric risk score threshold (0-100 pts) | *None* |
| `--fail-on` | Policy gate threshold: `FAILED` (default), `WARNING`, or `NEVER` | `FAILED` |
| `--publish` | Publish PR comment and commit status check to GitHub | `False` |
| `--github-token` | GitHub API token (reads `GITHUB_TOKEN` env var if omitted) | *None* |
| `--github-repository` | Target repository coordinates in `owner/repo` format | *None* |
| `--pr-number` | Pull Request number for comment publishing | *None* |
| `--output-json` | Path to save JSON report file | `changeradar-report.json` |
| `--output-markdown` | Path to save Markdown summary report file | `changeradar-summary.md` |

### Example CLI Invocations

#### Basic local analysis:
```bash
python -m app.cli.ci_runner --base-sha main --head-sha HEAD
```

#### Strict CI gate (fail on warnings) with JSON report output:
```bash
python -m app.cli.ci_runner \
  --base-sha origin/main \
  --head-sha HEAD \
  --fail-on WARNING \
  --output-json ./reports/impact.json
```

---

## 9. GitHub Action Configuration

ChangeRadar provides a composite GitHub Action defined in `action.yml`.

### Same Repository Usage

When using the action within the ChangeRadar repository itself:

```yaml
name: ChangeRadar Impact Analysis

on:
  pull_request:
    types: [opened, synchronize, reopened]

permissions:
  contents: read
  pull-requests: write
  statuses: write

jobs:
  impact-analysis:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: Run ChangeRadar Analysis
        uses: ./
        with:
          base-sha: ${{ github.event.pull_request.base.sha }}
          head-sha: ${{ github.event.pull_request.head.sha }}
          publish: true
          github-token: ${{ secrets.GITHUB_TOKEN }}
          pr-number: ${{ github.event.pull_request.number }}
```

### External Consumer Repository Usage

External repositories can reference ChangeRadar directly without needing to clone the ChangeRadar codebase or manually install its dependencies:

```yaml
name: ChangeRadar Gate

on:
  pull_request:
    types: [opened, synchronize, reopened]

permissions:
  contents: read
  pull-requests: write
  statuses: write

jobs:
  change-impact-gate:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4
        with:
          fetch-depth: 0   # Essential: ensures both base and head commits exist locally

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: Run ChangeRadar Impact Analysis
        id: changeradar
        uses: your-org/changeradar@v1
        with:
          base-sha: ${{ github.event.pull_request.base.sha }}
          head-sha: ${{ github.event.pull_request.head.sha }}
          fail-on: 'FAILED'
          publish: 'true'
          github-token: ${{ secrets.GITHUB_TOKEN }}
          pr-number: ${{ github.event.pull_request.number }}
          install-deps: 'true'   # Automatically installs lightweight CI requirements

      - name: Inspect Outputs
        run: |
          echo "Verdict: ${{ steps.changeradar.outputs.verdict }}"
          echo "Risk Score: ${{ steps.changeradar.outputs.risk-score }}"
          echo "Blast Radius: ${{ steps.changeradar.outputs.blast-radius }}"
          echo "Breaking Changes: ${{ steps.changeradar.outputs.breaking-changes }}"
```

---

## 10. Exit Code Reference

The CI runner exits with deterministic process codes:

| Exit Code | Name | Meaning | Behavior |
|---|---|---|---|
| `0` | `PASSED` / `WARNING` | Analysis completed and policy gate passed. | CI job succeeds. |
| `1` | `FAILED` | Policy gate failed (e.g. breaking changes detected or risk score breached threshold). | CI job fails and blocks PR merge if required. |
| `2` | `ERROR` / `INVALID_ARGS` | Execution error (e.g. invalid commit SHA, shallow clone missing base commit, or corrupted Git index). | CI job fails with diagnostic explanation. |

---

## 11. Security & Isolation Design

1. **Zero LLM / Hallucination-Free:**
   - Analysis uses deterministic AST parsing and static call graphs.
   - No external AI API calls (Gemini/OpenAI/Anthropic) are made during PR analysis or CI runs.

2. **Ephemeral Database Isolation:**
   - The CI runner operates against an isolated in-memory SQLite database (`sqlite:///:memory:`).
   - Analysis leaves zero persistent database state and avoids cross-job contamination.

3. **Secret Redaction:**
   - All tokens and webhook secrets are sanitized (`***`) prior to printing to console or writing to reports.

4. **Constant-Time Verification:**
   - Webhook signatures are validated using `hmac.compare_digest` to prevent timing side-channel attacks.

5. **Commit Status Check Standards:**
   - The GitHub REST API accepts only `error`, `failure`, `pending`, and `success`. ChangeRadar strictly enforces this enum on the client, eliminating HTTP 422 Unprocessable Entity errors.

---

## 12. Known Limitations & Best Practices

- **Shallow Clones:**
  - Always configure `fetch-depth: 0` in `actions/checkout@v4`. If the base commit SHA is missing due to a shallow checkout, the CI runner will fail with exit code 2 and a clear diagnostic prompt.
- **Dynamic Imports:**
  - Highly dynamic imports (e.g., `importlib.import_module(var)`) cannot be statically resolved via AST; ChangeRadar focuses on deterministic static dependency analysis.
- **Language Support:**
  - Static AST and call graph parsing is fully supported for Python and TypeScript/JavaScript.
