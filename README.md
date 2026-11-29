# ChangeRadar

> Deterministic Code Change Impact Analysis

ChangeRadar analyzes code changes across software repositories, maps symbol dependencies, and identifies potential impact before pull requests are merged. By evaluating deterministic risk policies against static dependency graphs, it provides engineering teams with consistent, repeatable change intelligence without relying on probabilistic LLMs.

---

## Key Features

- **Multi-Language AST Parsing**: Extracts symbol-level definitions, imports, and function calls using native AST and Tree-sitter grammars (Python, TypeScript, JavaScript, Go, Java, Rust, C/C++).
- **Interactive Dependency Graph & Blast Radius**: Constructs directed dependency graphs with NetworkX and visualizes immediate and transitive downstream impacts.
- **Repository Architecture & Quality Metrics**: Evaluates cyclomatic complexity, maintainability index, and common code smells across repository revisions.
- **Security & Vulnerability Scanning**: Inspects codebase diffs for static security patterns, hardcoded secrets, and known vulnerable package dependencies.
- **PR Impact Analysis & Risk Policy Gates**: Enforces customizable risk thresholds, flags breaking API contract modifications, and alerts on sensitive component changes.
- **GitHub Integration**: Publishes sticky, idempotent Markdown analysis summaries and native commit status checks directly to pull requests.
- **GitHub Actions CI Workflow**: Packaged as a standalone GitHub Action (`action.yml`) and CLI runner for lightweight CI enforcement.

---

## Tech Stack

- **Backend**: Python 3.11, FastAPI, SQLAlchemy, SQLite / PostgreSQL, Pydantic, NetworkX
- **Frontend**: Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS, @xyflow/react, Lucide Icons
- **Code Analysis**: Tree-sitter multi-language grammars, Python `ast`, static call-graph traversal
- **GitHub Integration**: GitHub REST API, Webhooks (HMAC-SHA256), GitHub Actions (`action.yml`)

---

## How It Works

ChangeRadar executes a deterministic, 5-step analysis pipeline:

1. **Change Detection**: Analyzes Git diffs between commits or pull request branches to map modified lines to concrete functions, classes, and symbols.
2. **Graph Construction**: Parses source files into abstract syntax trees to build a directed call and import dependency graph.
3. **Impact Propagation**: Performs breadth-first traversal from modified symbols to compute the identified downstream impact.
4. **Risk Policy Evaluation**: Evaluates calculated metrics (blast radius depth, breaking changes, critical paths) against configured risk policies.
5. **Reporting & CI Enforcement**: Generates structured JSON/Markdown reports, updates dashboard visualizations, and sets GitHub status check verdicts.

---

## Getting Started

### Prerequisites

- **Python**: 3.11 or higher
- **Node.js**: 20.9.0 or higher (LTS recommended)
- **Git**

### 1. Clone the Repository

```bash
git clone https://github.com/Navss04/ChangeRadar.git
cd ChangeRadar
```

### 2. Backend Setup

```bash
# Create virtual environment
python -m venv .venv

# Activate virtual environment
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# Windows (CMD):
.venv\Scripts\activate.bat
# Linux/macOS:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Configure environment variables
# Windows (PowerShell):
Copy-Item .env.example .env
# Linux/macOS:
cp .env.example .env

# Start the FastAPI server
uvicorn app.main:app --reload
```

The API service starts at `http://localhost:8000` (interactive documentation at `/docs`).

> **Database Note**: For local development, ChangeRadar automatically initializes its SQLite schema on startup (`init_db()`), requiring zero manual database configuration. PostgreSQL can be configured via `DATABASE_URL` in `.env`.

### 3. Frontend Setup

In a separate terminal:

```bash
cd frontend
npm install
npm run dev
```

The web dashboard starts at `http://localhost:3000`.

---

## GitHub Actions Integration

ChangeRadar includes a reusable GitHub Action (`action.yml`) that runs in CI workflows without external server dependencies:

```yaml
name: ChangeRadar CI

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
        uses: Navss04/ChangeRadar@backend-development
        with:
          base-sha: ${{ github.event.pull_request.base.sha }}
          head-sha: ${{ github.event.pull_request.head.sha }}
          fail-on: 'FAILED'
          publish: 'true'
          github-token: ${{ secrets.GITHUB_TOKEN }}
          pr-number: ${{ github.event.pull_request.number }}
```

> **Note**: This example references the active development branch (`backend-development`). For production workflows, pin to a stable release tag once one is published.

For complete setup instructions, webhook configuration, and CLI options, see [docs/GITHUB_INTEGRATION_AND_CI.md](docs/GITHUB_INTEGRATION_AND_CI.md).

---

## Testing

```bash
# Run backend test suite
pytest

# Run frontend typecheck and production build
cd frontend
npm run typecheck
npm run build
```

---

## License

ChangeRadar is released under the [MIT License](LICENSE).
