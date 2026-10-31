# ChangeRadar 📡

> **AI-Assisted Code Change Impact Analysis & Risk Assessment Platform**

ChangeRadar analyzes code changes in software repositories and identifies potentially affected components, dependent functions, API endpoints, and test cases before developers merge their changes. It combines static code analysis, dependency graph construction, semantic code retrieval (RAG), and LLM reasoning with an evidence validation gate.

---

## Architecture Overview

ChangeRadar executes a 6-stage orchestrated pipeline:

```
Code Change (Git Diff)
         │
         ▼
[ Stage 1: Detect Changes ] ──── AST line-range symbol matching
         │
         ▼
[ Stage 2: Dependency Graph ] ── NetworkX BFS blast-radius & call chains
         │
         ▼
[ Stage 3: Semantic Retrieval ] ─ Vector similarity search (RAG) for implicit deps
         │
         ▼
[ Stage 4: LLM Reasoning ] ───── Structured risk explanations & test suggestions
         │
         ▼
[ Stage 5: Evidence Validation ] ─ Audits AI citations to eliminate hallucinations
         │
         ▼
[ Stage 6: Change Impact Report ] ─ Risk tiers (High/Medium/Low) + Verification plans
```

---

## 3-Way Comparative Benchmark Results (Section 10)

Evaluation across verified repository modification scenarios:

| Architecture / Pipeline | Precision@3 | Precision@5 | Recall@3 | Recall@5 | Evidence Validity | Unsupported Claim Rate | Latency |
|---|---|---|---|---|---|---|---|
| **1. Static Dependency Only** | 1.00 | 1.00 | 0.68 | 1.00 | 100.0% | 0.0% | ~0.14 ms |
| **2. Semantic Retrieval Only** | 1.00 | 1.00 | 0.55 | 0.75 | 100.0% | 0.0% | ~125 ms |
| **3. Hybrid (Static + RAG + LLM)** | **1.00** | **0.90** | **0.68** | **0.90** | **100.0%** | **0.0%** | **~17 ms** |

To reproduce the benchmark:
```bash
python scripts/run_benchmark.py
```

---

## Project Structure

```
changeradar/
├── app/
│   ├── api/v1/                  # FastAPI REST endpoints (/health, /repositories, /analysis)
│   ├── core/                    # Custom exceptions & error handlers
│   ├── evaluation/              # Precision@K, Recall@K, Evidence Validity metrics & Benchmark
│   ├── models/                  # 8 SQLAlchemy ORM models (User, Repo, Symbol, Dependency, etc.)
│   ├── schemas/                 # Pydantic v2 validation models
│   ├── services/                # Core engines
│   │   ├── parser_service.py    # Python AST code symbol & call extraction
│   │   ├── diff_service.py      # Unified diff hunk parser & symbol line matching
│   │   ├── graph_service.py     # NetworkX directed dependency graph
│   │   ├── impact_engine.py     # Deterministic blast-radius & risk classifier
│   │   ├── embedding_service.py # Vector embedding generation (local subword & sentence-transformers)
│   │   ├── chunking_service.py  # Code chunking with contextual headers
│   │   ├── retrieval_service.py # Cosine vector search & implicit dependency finder
│   │   ├── llm_service.py       # Structured LLM reasoning engine
│   │   └── validator_service.py # Hallucination auditor & citation validator
│   ├── workflows/               # Orchestrated multi-stage state transition pipeline
│   ├── database.py              # SQLAlchemy engine & session dependency
│   └── main.py                  # FastAPI application entrypoint
├── alembic/                     # Database migrations for all 8 tables
├── scripts/
│   ├── test_integration.py      # Standalone integration verification script
│   └── run_benchmark.py         # 3-way benchmark evaluation runner
├── tests/                       # 47 automated unit & integration tests
├── docker-compose.yml           # PostgreSQL 16 & API container definitions
├── requirements.txt             # Project dependencies
└── README.md
```

---

## Quickstart

### 1. Run Automated Test Suite
```bash
python -m pytest tests/ -v
```
*(47 unit & integration tests passing)*

### 2. Run Comparative Evaluation Benchmark
```bash
python scripts/run_benchmark.py
```

### 3. Run with Docker & PostgreSQL
```bash
# Start PostgreSQL database
docker compose up -d db

# Apply database migrations
alembic upgrade head

# Start API server
docker compose up api
```

### 4. Run API Locally with Uvicorn
```bash
uvicorn app.main:app --reload --port 8000
```
Interactive API documentation available at `http://localhost:8000/docs`.
