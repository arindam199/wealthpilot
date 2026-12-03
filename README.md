# WealthPilot — Multi-Agent Autonomous Portfolio Management System

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](#one-command-execution)
[![React + Vite](https://img.shields.io/badge/Frontend-React%2018%20%2B%20Tailwind%20%2B%20Recharts-38BDF8)](#dashboard-pages)
[![FastAPI + SQLAlchemy](https://img.shields.io/badge/Backend-FastAPI%20%2B%20PostgreSQL%2FSQLite-10B981)](#database-schema-13-tables)
[![Tests](https://img.shields.io/badge/Tests-9%20Passed%20(Hypothesis)-22C55E)](#testing--system-invariants)
[![Compliance Breaches](https://img.shields.io/badge/Compliance%20Breaches-0-22C55E)](#verified-24-month-benchmark)

**Yubi Engineering Campus Challenge — Problem Statement 5:** A full-stack autonomous multi-agent portfolio management platform managing **50 distinct client accounts** over a **simulated two-year (504-trading-day) horizon** with **zero compliance breaches** and **zero unsuitable trades**.

---

## System Architecture

```mermaid
flowchart LR
    M["Market Data Engine<br/>(504 Days &bull; Ledoit-Wolf Cov)"] --> R["Research Agent<br/>(Returns, Vol, Momentum)"]
    C["50 Client IPS Profiles<br/>(PostgreSQL / SQLite)"] --> P["Portfolio Agent<br/>(Drift & Drawdown Guards)"]
    R --> O["Optimization Agent<br/>(SciPy SLSQP MVO)"]
    P --> O
    O --> K["Risk Agent<br/>(Vol, VaR 95%, HHI, Drawdown)"]
    K -->|Proposed Orders| G["Independent Fail-Closed<br/>Compliance TradeGate"]
    G -->|APPROVED| E["Simulated Execution Engine<br/>(Tx Costs, Slippage, Locks)"]
    G -->|REJECTED / QUARANTINED| L["Compliance & Order Audit Logs"]
    E --> DB["13-Table SQL Ledger +<br/>FastAPI REST + React UI"]
```

---

## Verified 24-Month Benchmark

Measured across **50 distinct client accounts × 504 trading days** (`2024-01-02` to `2025-12-05`) via `python -m src.main simulate --days 504`:

| Metric | Observed Result |
|---|---|
| **Active Clients / Horizon** | `50` distinct IPS mandates &bull; `504` trading days (`24` months) |
| **Total Proposed / Approved / Rejected** | `9,720` proposed &bull; **`8,127` approved** &bull; `1,593` safely rejected |
| **Compliance Breaches** | **`0`** across all 25,200 client-days |
| **Aggregate Return / Volatility / Max DD** | **`+2.71%`** (`1.35%` CAGR) &bull; `7.34%` ann. vol &bull; `10.12%` max DD |
| **Runtime & Throughput** | **`9.29s`** end-to-end (**`185.76 ms/portfolio`**) |

---

## One-Command Execution

### Automated Evaluation Routine (Completes End-to-End in ~25s)
```bash
# Using Make (Linux / macOS)
make run

# Or using Docker (runs full pytest invariant suite + 50-client 24-month simulation)
docker build -t wealthpilot . && docker run --rm wealthpilot
```

### Full-Stack Web App (PostgreSQL + Redis + FastAPI + React UI)
```bash
docker compose up --build
```
Then open `http://localhost:8000` in your browser.

### Option 2 — Local Virtual Environment (Windows / macOS / Linux)
```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
cd dashboard && npm install && npm run build && cd ..
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m src.main simulate --days 504
.\.venv\Scripts\python.exe -m src.main serve --host 127.0.0.1 --port 8000
```

---

### Option 3 — Vercel Frontend (`dashboard/`) + Hosted FastAPI Backend
Deploy `dashboard/` on Vercel (configured via `dashboard/vercel.json` with SPA rewrites) and set `VITE_API_URL` to your deployed FastAPI backend URL (e.g., Render/Railway/Docker). Leave `VITE_API_URL` unset when serving locally or via Docker Compose.

## Database Schema (13 Tables)

Configured via `DATABASE_URL` in `.env` (PostgreSQL via `psycopg` in Docker Compose, automatic SQLite WAL fallback for local/CI):
`clients`, `investment_policies`, `assets`, `market_prices`, `portfolios`, `holdings`, `proposed_orders`, `executed_orders`, `transactions`, `compliance_logs`, `agent_execution_logs`, `portfolio_performance`, `simulation_runs`.

## Backend REST APIs

- **Clients CRUD:** `GET /api/clients`, `POST /api/clients`, `PUT /api/clients/{client_id}`, `DELETE /api/clients/{client_id}`
- **Portfolios & Risk:** `GET /api/portfolios/{client_id}`, `POST /api/portfolios/{client_id}/optimize`, `POST /api/portfolios/{client_id}/rebalance`, `GET /api/risk/{client_id}`
- **Trades & Compliance:** `POST /api/trades`, `GET /api/trades`, `GET /api/compliance/logs`, `GET /api/agents/logs`, `GET /api/assets`
- **Simulation & Overview:** `POST /api/simulation/start`, `POST /api/simulation/pause`, `POST /api/simulation/resume`, `POST /api/simulation/reset`, `GET /api/simulation/status`, `GET /api/analytics/overview`

## Dashboard Pages

Built with **React 18 + Vite + Tailwind CSS + Recharts** (`dashboard/`), connected live to backend APIs:
1. **Overview** &bull; 2. **Clients (CRUD)** &bull; 3. **Portfolios (Holdings + MVO/Rebalance)** &bull; 4. **Agents** &bull; 5. **Risk** &bull; 6. **Trades (Manual Gate Test + History)** &bull; 7. **Compliance** &bull; 8. **Simulation (Start/Pause/Resume/Reset)**

## Testing & System Invariants

```bash
pytest -v
```
Verifies market data missing-price quarantine, all 50 clients' MVO feasibility, Risk/Orchestrator fail-closed behavior, restricted sector/asset/cash/concentration rejections, concurrent race-condition locking, FastAPI CRUD, full 50-client × 504-day `compliance_breaches == 0`, and Hypothesis property proofs.
