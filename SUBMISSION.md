**Submission Header:** Problem 5 – Autonomous Portfolio Management System (WealthPilot)
**Candidate Name:** Arindam Banerjee
**Institution & Roll Identifier:** VIT Vellore | 23BKT0034
**GitHub Repository Link:** https://github.com/arindam199/wealthpilot
**Vercel Live Project Link:** https://wealthpilot-jp35gqrly-arindam6.vercel.app/
**Backend API Link:** https://wealthpilot-api-production.up.railway.app
**Target Commit Hash:** 03e51accfab2214faef148a2ba9e3e0fd9e57f74

## 1. Problem Definition
WealthPilot autonomously manages 50 distinct client accounts over a simulated two-year horizon (504 trading days). Rather than recommending stocks via chat, it acts as a full portfolio engine: ingesting prices, sizing allocations, monitoring risk, modeling fees and slippage, and executing simulated trades. Each client has an Investment Policy Statement (IPS) defining capital, risk tolerance, equity caps, bond/cash floors, single-asset and sector limits, banned sectors (Tobacco, Gambling, Alcohol, Weapons, Fossil Fuel), and restricted assets. The core challenge is guaranteeing zero compliance breaches despite market crashes, agent errors, missing prices, or concurrent trades.

## 2. Solution Approach with Use Case
WealthPilot executes four stages:
1. **Client Setup:** Manage profiles and IPS limits via the UI or `clients.csv`.
2. **Market Processing:** Deduplicate prices, quarantine missing ticks, and compute returns and covariance.
3. **Multi-Agent Loop:** Every 21 days (or near drift/drawdown limits), `ResearchAgent` estimates returns/trends, `PortfolioAgent` checks drift/drawdowns, `OptimizationAgent` optimizes weights, and `RiskAgent` checks volatility, VaR, and concentration.
4. **Compliance Gate:** Orders pass through `TradeGate` and `ComplianceValidator` before persistence.

Deterministic math solvers replace LLMs in trading and compliance to eliminate hallucinations and guarantee fast, reproducible, auditable decisions over a safe four-regime synthetic market.

## 3. User Interface Design
An 8-page React, Vite, Tailwind CSS, and Recharts console backed by FastAPI (live on Vercel and Railway):
- **Overview:** AUM, clients, trade counts, Sharpe, drawdown, breaches, AUM curve, and profile breakdown.
- **Clients:** Searchable client and IPS CRUD.
- **Portfolios:** Holdings vs. target weights, IPS guardrails, and live optimize/rebalance actions.
- **Agents:** Agent execution status and failure logs.
- **Risk:** Volatility, drawdown, 95% VaR, HHI concentration, and sector exposure.
- **Trades:** Manual order testing through `TradeGate` and CSV export.
- **Compliance:** Approved/rejected/quarantined audit ledger with CSV/JSON exports.
- **Simulation:** Live start, pause, resume, and reset controls.

## 4. System Architecture & Technical Approach
`OptimizationAgent` solves constrained Mean-Variance Optimization maximizing expected return minus risk-adjusted variance subject to: weights sum to 100%, no shorting, 0% on banned sectors/assets, single-asset and sector caps, tighter drawdown equity limits, bond/cash floors, and volatility ceilings (with safety buffers). `RiskAgent` verifies volatility, HHI concentration, and 95% daily VaR.

`MarketDataProcessor` uses Pandas, NumPy, and `scikit-learn` Ledoit-Wolf shrinkage (126-day lookback). `OptimizationAgent` runs SciPy SLSQP with exact analytical Jacobians and a baseline fallback. Thirteen SQLAlchemy tables store state (PostgreSQL in Docker, SQLite locally) with optional Redis caching.

## 5. Invariants, Concurrency & Edge Conditions
Six invariants hold: zero compliance breaches; weights sum to 100% with non-negative cash and no shorting; zero restricted assets/sectors in holdings; every executed order has an `APPROVED` compliance log; duplicate order IDs are rejected; and per-client thread locks serialize concurrent cash spending.

Automated `pytest` and `Hypothesis` suites verify missing prices and compliance outages (`QUARANTINED`), duplicates, banned assets/sectors, concentration/equity breaches, low cash, 4-thread race contention, crashed agents, and 80 fuzz cases.

## 6. Empirical Benchmarks & Performance Metrics
**Environment:** Windows 11, Python 3.14.7, 12 logical CPUs, SQLite WAL, pinned dependencies, 50 clients, 19 assets, 504 days (`seed=42`, four market regimes).
**Results:** Completed in **9.29s** (**185.76 ms/portfolio**) with **8,127** approved trades, **1,593** rejections, **0 compliance breaches**, **+2.71%** return (**1.35% CAGR**), **7.34%** volatility, **10.12%** max drawdown, **0.762%** daily 95% VaR, **-0.598** Sharpe (vs. 6% risk-free hurdle across defensive bond-heavy accounts), ₹10.06L fees, and ₹10.50L slippage. `pytest -q`: **9/9 passed** in **13.08s**.

## 7. Trade-Off Analysis & Scalability Limits
Trade-offs: batched performance commits cut disk I/O; optimizer safety margins plus a 0.25% fee cushion stop drift breaches; in-memory price matrices avoid repeated DB reads.

At 10× scale (500+ clients), single-process optimization saturates CPU and SQLite limits concurrent writes. Remediation: shard tasks across Celery + Redis workers, use Redis distributed locks, and run partitioned PostgreSQL behind PgBouncer with Redis caching.

## 8. AI Assistance Audit Log
Antigravity AI (Gemini) scaffolded FastAPI routes, ORM models, React views, Docker files, and tests, with math and compliance logic manually audited.

Two AI-generated bugs were fixed: (1) missing analytical Jacobians forced slow finite-difference gradients (`31.0s` for 25 days → exact matrix Jacobians cut 504 days to `9.29s`); (2) alphabetical buys bought stocks before bonds without a fee buffer, draining cash (`INSUFFICIENT_CASH` on bond floors) → bond-first ordering with a 25 bps fee buffer and drift triggers achieved `0` breaches.
