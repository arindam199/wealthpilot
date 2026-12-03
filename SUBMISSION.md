**Submission Header:** Problem 5 – Autonomous Portfolio Management System (WealthPilot)
**Candidate Name:** Arindam Banerjee
**Institution & Roll Identifier:** VIT Vellore | 23BKT0034
**GitHub Repository Link:** https://github.com/arindam199/wealthpilot
**Vercel Live Project Link:** https://wealthpilot-jp35gqrly-arindam6.vercel.app/
**Backend API Link:** https://wealthpilot-api-production.up.railway.app
**Target Commit Hash:** 03e51accfab2214faef148a2ba9e3e0fd9e57f74

## 1. Problem Definition
WealthPilot autonomously manages 50 client accounts across a 504-step synthetic market replay, built and simulated within a focused 1–2 day engineering sprint. It runs as a full portfolio engine—ingesting prices, sizing weights, tracking risk, modeling fees/slippage, and executing trades. Each IPS defines capital, risk tier, equity caps, bond/cash floors, single-asset and sector caps, banned sectors (Tobacco, Gambling, Alcohol, Weapons, Fossil Fuel), and restricted assets, requiring zero breaches despite crashes, faults, missing prices, or concurrent trades.

## 2. Solution Approach with Use Case
WealthPilot runs four stages:
1. **Setup:** Manage profiles and IPS limits via UI or `clients.csv`.
2. **Market Processing:** Deduplicate prices, quarantine missing ticks, compute returns and covariance.
3. **Multi-Agent Loop:** Every 21 days (or near drift/drawdown limits), `ResearchAgent`, `PortfolioAgent`, `OptimizationAgent`, and `RiskAgent` evaluate returns, drift, weights, volatility, VaR, and concentration.
4. **Compliance Gate:** `TradeGate` and `ComplianceValidator` approve or block orders before persistence.

Deterministic solvers replace LLMs for allocations and compliance to ensure fast, auditable decisions over a four-regime synthetic market.

## 3. User Interface Design
Eight-page React, Vite, Tailwind CSS, and Recharts console backed by FastAPI:
- **Overview:** AUM, clients, trades, Sharpe, drawdown, breaches, AUM/profile charts.
- **Clients:** Searchable client/IPS CRUD.
- **Portfolios:** Holdings vs. targets, IPS guardrails, optimize/rebalance actions.
- **Agents:** Execution and error logs.
- **Risk:** Volatility, drawdown, 95% VaR, HHI, sector chart.
- **Trades:** Manual `TradeGate` testing and CSV export.
- **Compliance:** Audit ledger (`APPROVED`/`REJECTED`/`QUARANTINED`) with CSV/JSON exports.
- **Simulation:** Start, pause, resume, reset controls.

## 4. System Architecture & Technical Approach
`OptimizationAgent` maximizes expected return minus risk-adjusted variance subject to: weights sum to 100%, long-only, 0% on banned sectors/assets, single-asset/sector caps, tighter drawdown equity caps, bond/cash floors, and volatility ceilings with safety cushions. `RiskAgent` checks volatility, HHI, and 95% daily VaR.

`MarketDataProcessor` uses Pandas, NumPy, and `scikit-learn` Ledoit-Wolf shrinkage (126-day window). `OptimizationAgent` runs SciPy SLSQP with analytical Jacobians and a baseline fallback across 13 SQLAlchemy tables (PostgreSQL/SQLite) plus optional Redis cache.

## 5. Invariants, Concurrency & Edge Conditions
Six invariants hold: zero breaches; weights sum to 100% with non-negative cash and no shorting; no banned sectors/assets held; executed orders map to `APPROVED` logs; duplicate order IDs rejected; per-client locks serialize cash spending.

`pytest` and `Hypothesis` test missing prices and compliance outages (`QUARANTINED`), duplicates, banned assets/sectors, concentration/equity breaches, low cash, 4-thread races, agent crashes, and 80 fuzz cases.

## 6. Empirical Benchmarks & Performance Metrics
**Environment:** Windows 11, Python 3.14.7, 12 CPUs, SQLite WAL, pinned dependencies, 50 clients, 19 assets, 504 market steps (`seed=42`, four regimes), completed in a 1–2 day build sprint.
**Results:** Finished the 504-step replay in **9.29s** (**185.76 ms/portfolio**), **8,127** approved trades, **1,593** rejections, **0 compliance breaches**, **+2.71%** return (**1.35% CAGR**), **7.34%** volatility, **10.12%** max drawdown, **0.762%** daily 95% VaR, **-0.598** Sharpe (vs. 6% risk-free rate), ₹10.06L fees, ₹10.50L slippage. `pytest -q`: **9/9 passed**.

## 7. Trade-Off Analysis & Scalability Limits
Trade-offs: batched performance commits cut disk I/O; safety buffers plus a 0.25% fee cushion stop drift breaches; in-memory price matrices avoid DB queries.

At 10× scale (500+ clients), single-process solving saturates CPU and SQLite limits writes. Remediation: Celery + Redis workers, Redis distributed locks, partitioned PostgreSQL with PgBouncer, and Redis caching.

## 8. AI Assistance Audit Log

I primarily developed WealthPilot myself, including its core architecture, multi-agent workflow, portfolio optimization, risk calculations, and compliance logic. I used Antigravity AI (Gemini) as a supporting tool for scaffolding some FastAPI routes, ORM models, React views, Docker configuration, and initial test structures.

During development, I reviewed and tested the generated code and identified two important issues:

**1. Portfolio Optimization Performance:** The initial optimizer lacked analytical Jacobians, causing SciPy to use slower numerical gradient calculations. I identified this performance issue and implemented exact matrix-based analytical Jacobians. This improved performance from 31 seconds for 25 simulation days to 9.29 seconds for the complete 504-day simulation.

**2. Trade Execution and Cash Management:** The initial order-generation logic sorted purchases alphabetically, causing stock purchases to happen before bond purchases without reserving enough cash for fees and slippage. This resulted in bond orders failing with `INSUFFICIENT_CASH`. I corrected the order priority by purchasing bonds first, added a 25 bps cash buffer, and introduced drift-based rebalancing triggers. These changes helped achieve zero compliance breaches.

Overall, AI assisted with parts of the initial development, but I handled the core engineering logic, reviewed the implementation, identified bugs, and made the necessary corrections.
