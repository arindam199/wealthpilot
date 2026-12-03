import React, { useEffect, useState, useCallback } from "react";
import {
  Activity,
  AlertTriangle,
  Bot,
  Briefcase,
  CheckCircle2,
  Download,
  LayoutDashboard,
  Pause,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Sliders,
  Trash2,
  Users,
  ArrowLeftRight,
} from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  Legend,
} from "recharts";
import { api, formatINR, getApiBaseUrl, setApiBaseUrl } from "./api.js";
import { KpiCard, StatusBadge } from "./components/UiParts.jsx";

const NAV_ITEMS = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "clients", label: "Clients", icon: Users },
  { id: "portfolio", label: "Portfolios", icon: Briefcase },
  { id: "agents", label: "Agents", icon: Bot },
  { id: "risk", label: "Risk", icon: AlertTriangle },
  { id: "trades", label: "Trades", icon: ArrowLeftRight },
  { id: "compliance", label: "Compliance", icon: ShieldCheck },
  { id: "simulation", label: "Simulation", icon: Activity },
];

export function downloadTextFile(filename, content, mime = "text/plain;charset=utf-8") {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function exportRowsCsv(filename, rows) {
  if (!rows || rows.length === 0) return;
  const cols = Object.keys(rows[0]);
  const esc = (v) => {
    const s = typeof v === "object" && v !== null ? JSON.stringify(v) : String(v ?? "");
    return `"${s.replace(/"/g, '""')}"`;
  };
  const lines = [cols.join(","), ...rows.map((r) => cols.map((c) => esc(r[c])).join(","))];
  downloadTextFile(filename, lines.join("\n"), "text/csv;charset=utf-8");
}

export default function App() {
  const [page, setPage] = useState("overview");
  const [overview, setOverview] = useState(null);
  const [clients, setClients] = useState([]);
  const [assets, setAssets] = useState([]);
  const [selectedClientId, setSelectedClientId] = useState("C001");
  const [portfolio, setPortfolio] = useState(null);
  const [riskData, setRiskData] = useState(null);
  const [trades, setTrades] = useState({ proposed: [], executed: [], transactions: [] });
  const [compliance, setCompliance] = useState({ summary: {}, logs: [] });
  const [agentLogs, setAgentLogs] = useState({ summary: {}, logs: [] });
  const [simStatus, setSimStatus] = useState(null);
  const [banner, setBanner] = useState(null);
  const [backendError, setBackendError] = useState("");
  const [apiUrlInput, setApiUrlInput] = useState(() => getApiBaseUrl());

  // Filters & Modals
  const [clientQuery, setClientQuery] = useState("");
  const [compFilter, setCompFilter] = useState("");
  const [agentFilter, setAgentFilter] = useState("");
  const [tradeTab, setTradeTab] = useState("executed");
  const [showAddClient, setShowAddClient] = useState(false);
  const [editingClient, setEditingClient] = useState(null);

  // Manual trade form
  const [tradeForm, setTradeForm] = useState({
    client_id: "C001",
    asset_id: "EQ_ITC_TOBC",
    side: "BUY",
    units: "10",
    rationale: "Compliance test order",
  });
  const [manualTradeResult, setManualTradeResult] = useState(null);

  const [newClient, setNewClient] = useState({
    client_id: "C051",
    name: "Devika Krishnan",
    initial_capital: 2000000,
    risk_profile: "Moderate",
    investment_horizon_years: 7,
    objective: "Balanced growth",
    max_equity_weight: 0.6,
    min_bond_weight: 0.25,
    min_cash_weight: 0.05,
    max_single_asset_weight: 0.2,
    max_sector_weight: 0.35,
    max_drawdown: 0.16,
    max_volatility: 0.16,
    max_var_95: 0.025,
    risk_aversion_lambda: 3.0,
    preferred_assets: ["Equity", "ETF", "GovBond", "CorpBond", "Gold", "Cash"],
    restricted_sectors: ["Tobacco", "Gambling"],
    restricted_assets: [],
  });

  const showToast = (msg, kind = "info") => {
    setBanner({ msg, kind });
    setTimeout(() => setBanner(null), 4500);
  };

  const refreshCore = useCallback(async () => {
    try {
      const [ov, cl, st, as] = await Promise.all([
        api.getOverview(),
        api.getClients(),
        api.getSimStatus(),
        api.getAssets(),
      ]);
      setBackendError("");
      setOverview(ov && typeof ov === "object" ? ov : null);
      setClients(Array.isArray(cl) ? cl : []);
      setSimStatus(st && typeof st === "object" ? st : null);
      setAssets(Array.isArray(as) ? as : []);
    } catch (err) {
      setBackendError(err.message || "Backend API unreachable");
      showToast(err.message, "bad");
    }
  }, []);

  const refreshClientDetails = useCallback(async (cid) => {
    if (!cid) return;
    try {
      const [pf, rk] = await Promise.all([api.getPortfolio(cid), api.getRisk(cid)]);
      setPortfolio(pf && typeof pf === "object" ? pf : null);
      setRiskData(rk && typeof rk === "object" ? rk : null);
    } catch (err) {
      if (err.isBackendUnavailable) setBackendError(err.message);
      showToast(err.message, "bad");
    }
  }, []);

  const refreshLedgers = useCallback(async () => {
    try {
      const [tr, cp, ag] = await Promise.all([
        api.getTrades(),
        api.getComplianceLogs(compFilter),
        api.getAgentLogs(agentFilter),
      ]);
      setTrades({
        proposed: Array.isArray(tr?.proposed) ? tr.proposed : [],
        executed: Array.isArray(tr?.executed) ? tr.executed : [],
        transactions: Array.isArray(tr?.transactions) ? tr.transactions : [],
      });
      setCompliance({
        summary: cp?.summary || {},
        logs: Array.isArray(cp?.logs) ? cp.logs : [],
      });
      setAgentLogs({
        summary: ag?.summary || {},
        logs: Array.isArray(ag?.logs) ? ag.logs : [],
      });
    } catch (err) {
      if (err.isBackendUnavailable) setBackendError(err.message);
      showToast(err.message, "bad");
    }
  }, [compFilter, agentFilter]);

  const handleConnectBackend = async (nextUrl) => {
    const applied = setApiBaseUrl(nextUrl);
    setApiUrlInput(applied);
    await Promise.all([refreshCore(), refreshClientDetails(selectedClientId), refreshLedgers()]);
  };

  useEffect(() => {
    refreshCore();
    refreshLedgers();
  }, [refreshCore, refreshLedgers]);

  useEffect(() => {
    refreshClientDetails(selectedClientId);
  }, [selectedClientId, refreshClientDetails]);

  useEffect(() => {
    if (simStatus?.status !== "RUNNING") return undefined;
    const timer = setInterval(() => {
      refreshCore();
      if (page === "portfolio" || page === "risk") refreshClientDetails(selectedClientId);
      if (page === "trades" || page === "compliance" || page === "agents") refreshLedgers();
    }, 800);
    return () => clearInterval(timer);
  }, [simStatus?.status, page, selectedClientId, refreshCore, refreshClientDetails, refreshLedgers]);

  const handleSimAction = async (fn, label) => {
    try {
      const res = await fn();
      setSimStatus(res);
      showToast(`Simulation ${label}`, "ok");
      await refreshCore();
      await refreshClientDetails(selectedClientId);
      await refreshLedgers();
    } catch (err) {
      showToast(err.message, "bad");
    }
  };

  const parseCsvField = (v) =>
    Array.isArray(v)
      ? v
      : String(v || "")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);

  const handleCreateClient = async (e) => {
    e.preventDefault();
    try {
      await api.createClient({
        ...newClient,
        initial_capital: Number(newClient.initial_capital),
        investment_horizon_years: Number(newClient.investment_horizon_years),
        max_equity_weight: Number(newClient.max_equity_weight),
        min_bond_weight: Number(newClient.min_bond_weight),
        max_single_asset_weight: Number(newClient.max_single_asset_weight),
        max_drawdown: Number(newClient.max_drawdown),
        preferred_assets: parseCsvField(newClient.preferred_assets),
        restricted_sectors: parseCsvField(newClient.restricted_sectors),
        restricted_assets: parseCsvField(newClient.restricted_assets),
      });
      setShowAddClient(false);
      showToast(`Created client ${newClient.client_id}`, "ok");
      await refreshCore();
    } catch (err) {
      showToast(err.message, "bad");
    }
  };

  const handleUpdateClient = async (e) => {
    e.preventDefault();
    if (!editingClient) return;
    try {
      await api.updateClient(editingClient.client_id, {
        name: editingClient.name,
        risk_profile: editingClient.risk_profile,
        objective: editingClient.objective,
        max_equity_weight: Number(editingClient.policy.max_equity_weight),
        min_bond_weight: Number(editingClient.policy.min_bond_weight),
        max_single_asset_weight: Number(editingClient.policy.max_single_asset_weight),
        max_drawdown: Number(editingClient.policy.max_drawdown),
        restricted_sectors: parseCsvField(editingClient.policy.restricted_sectors),
      });
      setEditingClient(null);
      showToast(`Updated ${editingClient.client_id}`, "ok");
      await refreshCore();
      await refreshClientDetails(selectedClientId);
    } catch (err) {
      showToast(err.message, "bad");
    }
  };

  const handleDeleteClient = async (cid) => {
    try {
      await api.deleteClient(cid);
      showToast(`Deleted client ${cid}`, "ok");
      if (selectedClientId === cid && clients.length > 1) {
        const next = clients.find((c) => c.client_id !== cid);
        if (next) setSelectedClientId(next.client_id);
      }
      await refreshCore();
    } catch (err) {
      showToast(err.message, "bad");
    }
  };

  const handleManualTrade = async (e) => {
    e.preventDefault();
    try {
      const res = await api.submitTrade({
        ...tradeForm,
        units: Number(tradeForm.units),
      });
      setManualTradeResult(res);
      showToast(
        res.approved ? `Order approved & executed (${res.transaction_id})` : `Compliance blocked: ${res.reason}`,
        res.approved ? "ok" : "warn"
      );
      await refreshCore();
      await refreshClientDetails(tradeForm.client_id);
      await refreshLedgers();
    } catch (err) {
      showToast(err.message, "bad");
    }
  };

  const filteredClients = (Array.isArray(clients) ? clients : []).filter((c) =>
    `${c.client_id} ${c.name} ${c.risk_profile} ${c.objective}`.toLowerCase().includes(clientQuery.toLowerCase())
  );

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex">
      {/* Sidebar */}
      <aside className="w-60 shrink-0 border-r border-slate-800/80 bg-slate-900/60 p-4 flex flex-col">
        <div className="mb-6 flex items-center gap-2.5 px-2">
          <div className="h-8 w-8 rounded-lg bg-gradient-to-br from-sky-400 to-indigo-500 flex items-center justify-center font-bold text-slate-950">
            W
          </div>
          <div>
            <div className="font-bold tracking-tight text-slate-50">WealthPilot</div>
            <div className="text-[11px] text-slate-400">Multi-Agent PMS</div>
          </div>
        </div>

        <nav className="space-y-1 flex-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = page === item.id;
            return (
              <button
                key={item.id}
                onClick={() => setPage(item.id)}
                className={`w-full flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition ${
                  active
                    ? "bg-sky-500/15 text-sky-300 border border-sky-500/30"
                    : "text-slate-400 hover:bg-slate-800/70 hover:text-slate-100"
                }`}
              >
                <Icon className="h-4 w-4" />
                {item.label}
              </button>
            );
          })}
        </nav>

        <div className="mt-6 rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-slate-400">Sim Status</span>
            <StatusBadge status={simStatus?.status || "IDLE"} />
          </div>
          <div className="text-slate-400 font-mono">
            Day {simStatus?.current_day_idx ?? 0} / {simStatus?.total_days ?? 504}
          </div>
          <div className="h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
            <div
              className="h-full bg-sky-400 transition-all"
              style={{ width: `${simStatus?.progress_pct ?? 0}%` }}
            />
          </div>
          <div className="text-emerald-400 font-mono">
            Breaches: {simStatus?.compliance_breaches ?? 0}
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 overflow-y-auto p-6">
        <header className="mb-6 flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-4">
          <div>
            <h1 className="text-xl font-bold text-slate-50">
              {NAV_ITEMS.find((n) => n.id === page)?.label}
            </h1>
            <p className="text-xs text-slate-400">
              Deterministic MVO Optimization &bull; Fail-Closed Compliance Gate &bull; Persistent SQL Ledger
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => {
                refreshCore();
                refreshClientDetails(selectedClientId);
                refreshLedgers();
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
            >
              <RefreshCw className="h-3.5 w-3.5" /> Refresh
            </button>
          </div>
        </header>

        {backendError && (
          <div className="mb-5 rounded-xl border border-amber-500/40 bg-amber-950/25 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-sm font-bold text-amber-200">
                  Backend API Not Connected
                </div>
                <p className="mt-0.5 text-xs text-slate-300">
                  {backendError}
                </p>
              </div>
              <StatusBadge status="DISCONNECTED" />
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="url"
                value={apiUrlInput}
                onChange={(e) => setApiUrlInput(e.target.value)}
                placeholder="https://your-fastapi-backend.up.railway.app or http://127.0.0.1:8000"
                className="flex-1 min-w-[240px] rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
              />
              <button
                type="button"
                onClick={() => handleConnectBackend(apiUrlInput)}
                className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
              >
                Connect API
              </button>
              <button
                type="button"
                onClick={() => handleConnectBackend("")}
                className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
              >
                Reset
              </button>
            </div>
            <p className="text-[11px] text-slate-400">
              Full local app: run FastAPI locally and open{" "}
              <code className="text-sky-300">http://localhost:8000</code>. For Vercel production, deploy the root{" "}
              <code className="text-sky-300">Dockerfile</code> to Railway/Render and set{" "}
              <code className="text-sky-300">VITE_API_URL</code> (or paste the HTTPS URL above).
            </p>
          </div>
        )}

        {banner && (
          <div
            className={`mb-4 rounded-lg border px-4 py-2.5 text-sm ${
              banner.kind === "bad"
                ? "border-rose-500/40 bg-rose-950/40 text-rose-200"
                : banner.kind === "warn"
                ? "border-amber-500/40 bg-amber-950/40 text-amber-200"
                : "border-emerald-500/40 bg-emerald-950/40 text-emerald-200"
            }`}
          >
            {banner.msg}
          </div>
        )}

        {/* PAGE 1: OVERVIEW */}
        {page === "overview" && !overview && (
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-6 text-sm text-slate-300">
            {backendError
              ? "Waiting for a connected FastAPI backend to load AUM, client portfolios, and simulation metrics."
              : "Loading WealthPilot overview analytics..."}
          </div>
        )}
        {page === "overview" && overview && (
          <div className="space-y-6">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
              <KpiCard
                label="Total AUM"
                value={formatINR(overview.total_aum ?? 0)}
                sub={`Init ${formatINR(overview.initial_total_capital ?? 0)} (${(overview.aggregate_return_pct ?? 0) >= 0 ? "+" : ""}${overview.aggregate_return_pct ?? 0}%)`}
              />
              <KpiCard
                label="Active Clients"
                value={overview.active_clients ?? 0}
                sub="Distinct IPS mandates"
              />
              <KpiCard
                label="Executed Trades"
                value={(overview.executed_trades ?? 0).toLocaleString()}
                sub={`Approved: ${overview.approved_trades ?? 0} • Rejected: ${overview.rejected_trades ?? 0}`}
              />
              <KpiCard
                label="Aggregate Sharpe / DD"
                value={`${overview.performance_summary?.sharpe_ratio ?? 0}`}
                sub={`Max DD: ${overview.performance_summary?.max_drawdown_pct ?? 0}% • Vol: ${overview.performance_summary?.volatility_ann_pct ?? 0}%`}
              />
              <KpiCard
                label="Compliance Breaches"
                value={overview.compliance_breaches ?? 0}
                sub={(overview.compliance_breaches ?? 0) === 0 ? "Zero Policy Violations" : "Violation Alert"}
                tone={(overview.compliance_breaches ?? 0) === 0 ? "ok" : "bad"}
              />
            </div>

            <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
              <div className="lg:col-span-2 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                <h2 className="mb-3 text-sm font-semibold text-slate-200">
                  Aggregate Portfolio AUM Over Simulated Horizon (24 Months)
                </h2>
                {overview.aum_curve?.length > 1 ? (
                  <div className="h-72">
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={overview.aum_curve}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                        <XAxis dataKey="date" tick={{ fill: "#94a3b8", fontSize: 11 }} minTickGap={40} />
                        <YAxis
                          tick={{ fill: "#94a3b8", fontSize: 11 }}
                          tickFormatter={(v) => `₹${(v / 1e7).toFixed(1)}Cr`}
                          domain={["auto", "auto"]}
                        />
                        <Tooltip
                          contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155" }}
                          formatter={(val) => [formatINR(val), "Total AUM"]}
                        />
                        <Area type="monotone" dataKey="total_aum" stroke="#38bdf8" fill="#0284c7" fillOpacity={0.25} />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                ) : (
                  <div className="flex h-72 flex-col items-center justify-center text-sm text-slate-400 gap-3">
                    <span>No simulation days recorded yet. Launch the 24-month simulation to populate time series.</span>
                    <button
                      onClick={() => handleSimAction(() => api.startSim({ max_days: 504 }), "started")}
                      className="rounded-lg bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-500"
                    >
                      Start 24-Month Simulation
                    </button>
                  </div>
                )}
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                <h2 className="mb-3 text-sm font-semibold text-slate-200">AUM by Risk Profile</h2>
                <div className="h-72">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={overview.profile_breakdown || []}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                      <XAxis dataKey="risk_profile" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                      <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} tickFormatter={(v) => `₹${(v / 1e7).toFixed(1)}Cr`} />
                      <Tooltip
                        contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155" }}
                        formatter={(val) => [formatINR(val), "AUM"]}
                      />
                      <Bar dataKey="aum" fill="#818cf8" radius={[6, 6, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* PAGE 2: CLIENT MANAGEMENT */}
        {page === "clients" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <input
                type="search"
                value={clientQuery}
                onChange={(e) => setClientQuery(e.target.value)}
                placeholder="Search by client ID, name, risk tolerance, or objective..."
                className="w-80 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100"
              />
              <button
                onClick={() => setShowAddClient(true)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-sky-500"
              >
                <Plus className="h-4 w-4" /> Add Client
              </button>
            </div>

            <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                  <tr>
                    <th className="p-3">Client</th>
                    <th className="p-3">Profile / Horizon</th>
                    <th className="p-3">Capital &rarr; Current</th>
                    <th className="p-3">IPS Limits</th>
                    <th className="p-3">Restricted</th>
                    <th className="p-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80">
                  {filteredClients.map((c) => (
                    <tr key={c.client_id} className="hover:bg-slate-800/40">
                      <td className="p-3">
                        <div className="font-semibold text-slate-100">{c.client_id} &bull; {c.name}</div>
                        <div className="text-xs text-slate-400">{c.objective}</div>
                      </td>
                      <td className="p-3">
                        <span className="font-medium text-sky-300">{c.risk_profile}</span>
                        <div className="text-xs text-slate-400">{c.investment_horizon_years} yrs</div>
                      </td>
                      <td className="p-3 font-mono text-xs">
                        <div>{formatINR(c.initial_capital)} &rarr; {formatINR(c.current_value)}</div>
                        <div className={c.return_pct >= 0 ? "text-emerald-400" : "text-rose-400"}>
                          {c.return_pct >= 0 ? "+" : ""}{c.return_pct}%
                        </div>
                      </td>
                      <td className="p-3 font-mono text-xs text-slate-300">
                        MaxEq {(c.policy.max_equity_weight * 100).toFixed(0)}% &bull; MinBond {(c.policy.min_bond_weight * 100).toFixed(0)}% &bull; MaxDD {(c.policy.max_drawdown * 100).toFixed(0)}%
                      </td>
                      <td className="p-3 text-xs text-amber-300">
                        {c.policy.restricted_sectors?.join(", ") || "None"}
                      </td>
                      <td className="p-3 text-right space-x-2">
                        <button
                          onClick={() => {
                            setSelectedClientId(c.client_id);
                            setPage("portfolio");
                          }}
                          className="rounded border border-slate-700 px-2.5 py-1 text-xs hover:bg-slate-800"
                        >
                          View
                        </button>
                        <button
                          onClick={() => setEditingClient(JSON.parse(JSON.stringify(c)))}
                          className="rounded border border-slate-700 px-2.5 py-1 text-xs hover:bg-slate-800"
                        >
                          Edit
                        </button>
                        <button
                          onClick={() => handleDeleteClient(c.client_id)}
                          className="rounded border border-rose-800/60 px-2 py-1 text-xs text-rose-300 hover:bg-rose-950/60"
                        >
                          <Trash2 className="inline h-3.5 w-3.5" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* PAGE 3: PORTFOLIO MANAGEMENT */}
        {page === "portfolio" && !portfolio && (
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-6 text-sm text-slate-300">
            Connect to the FastAPI backend to inspect client holdings, run MVO optimization, and trigger rebalances.
          </div>
        )}
        {page === "portfolio" && portfolio && (
          <div className="space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="flex items-center gap-3">
                <label className="text-xs font-semibold uppercase text-slate-400">Client Account</label>
                <select
                  value={selectedClientId}
                  onChange={(e) => setSelectedClientId(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm"
                >
                  {clients.map((c) => (
                    <option key={c.client_id} value={c.client_id}>
                      {c.client_id} — {c.name} ({c.risk_profile})
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex gap-2">
                <button
                  onClick={async () => {
                    const r = await api.optimizePortfolio(selectedClientId);
                    showToast(`Optimized via ${r.solver} (ExpRet ${(r.expected_return_ann * 100).toFixed(2)}%, Vol ${(r.expected_volatility_ann * 100).toFixed(2)}%)`, "ok");
                    await refreshClientDetails(selectedClientId);
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-600/20 px-3 py-1.5 text-xs font-semibold text-indigo-200 hover:bg-indigo-600/30"
                >
                  <Sliders className="h-3.5 w-3.5" /> Run MVO Optimization
                </button>
                <button
                  onClick={async () => {
                    const r = await api.rebalancePortfolio(selectedClientId);
                    showToast(`Rebalance complete: ${r.approved} approved, ${r.rejected} rejected`, "ok");
                    await refreshCore();
                    await refreshClientDetails(selectedClientId);
                    await refreshLedgers();
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
                >
                  <RefreshCw className="h-3.5 w-3.5" /> Trigger Rebalance
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
              <KpiCard label="Total Portfolio Value" value={formatINR(portfolio.total_value)} sub={`Init ${formatINR(portfolio.initial_capital)}`} />
              <KpiCard label="Cash Balance" value={formatINR(portfolio.cash_balance)} sub={`Min Cash ${(portfolio.policy.min_cash_weight * 100).toFixed(0)}%`} />
              <KpiCard label="Tx + Slippage Costs" value={formatINR(portfolio.total_tx_costs + portfolio.total_slippage_costs)} sub={`Tx ${formatINR(portfolio.total_tx_costs)}`} />
              <KpiCard label="Sharpe / Max DD" value={portfolio.performance_summary?.sharpe_ratio ?? 0} sub={`Max DD ${portfolio.performance_summary?.max_drawdown_pct ?? 0}%`} />
            </div>

            {riskData && (
              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                  <h2 className="text-sm font-semibold text-slate-100">
                    IPS Guardrails vs Actual Portfolio Exposure ({portfolio.client_id})
                  </h2>
                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-xs font-semibold text-emerald-300">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Policy Compliant
                  </span>
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-4 text-xs">
                  <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-slate-400">Equity Allocation</div>
                    <div className="mt-1 font-mono text-sm font-bold text-slate-100">
                      {riskData.equity_weight_pct}% <span className="text-slate-400 font-normal">/ Max {(portfolio.policy.max_equity_weight * 100).toFixed(0)}%</span>
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-slate-400">Bond Allocation</div>
                    <div className="mt-1 font-mono text-sm font-bold text-slate-100">
                      {riskData.bond_weight_pct}% <span className="text-slate-400 font-normal">/ Min {(portfolio.policy.min_bond_weight * 100).toFixed(0)}%</span>
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-slate-400">Total Cash Reserve</div>
                    <div className="mt-1 font-mono text-sm font-bold text-slate-100">
                      {riskData.cash_weight_pct}% <span className="text-slate-400 font-normal">/ Min {(portfolio.policy.min_cash_weight * 100).toFixed(0)}%</span>
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-slate-400">Max Single Asset</div>
                    <div className="mt-1 font-mono text-sm font-bold text-slate-100">
                      {riskData.max_single_asset_observed_pct}% <span className="text-slate-400 font-normal">/ Cap {(portfolio.policy.max_single_asset_weight * 100).toFixed(0)}%</span>
                    </div>
                  </div>
                </div>
                <div className="mt-3 flex flex-wrap gap-4 text-xs text-slate-300">
                  <span><strong className="text-slate-400">Permitted Classes:</strong> {portfolio.policy.preferred_assets?.join(", ") || "None"}</span>
                  <span><strong className="text-slate-400">Restricted Sectors:</strong> <span className="text-amber-300">{portfolio.policy.restricted_sectors?.join(", ") || "None"}</span></span>
                  <span><strong className="text-slate-400">Restricted Assets:</strong> <span className="text-amber-300">{portfolio.policy.restricted_assets?.join(", ") || "None"}</span></span>
                </div>
              </div>
            )}

            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                <h2 className="mb-3 text-sm font-semibold">Current vs Target Asset Weights (%)</h2>
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={portfolio.holdings.map((h) => ({
                        asset: h.asset_id,
                        current: Number((h.weight * 100).toFixed(2)),
                        target: Number((h.target_weight * 100).toFixed(2)),
                      }))}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                      <XAxis dataKey="asset" tick={{ fill: "#94a3b8", fontSize: 10 }} />
                      <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} />
                      <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155" }} />
                      <Legend />
                      <Bar dataKey="current" name="Current %" fill="#38bdf8" />
                      <Bar dataKey="target" name="Target %" fill="#818cf8" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                <h2 className="mb-3 text-sm font-semibold">Client Historical Portfolio Value</h2>
                <div className="h-64">
                  {portfolio.history?.length > 1 ? (
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={portfolio.history}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                        <XAxis dataKey="date" tick={{ fill: "#94a3b8", fontSize: 10 }} minTickGap={35} />
                        <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} domain={["auto", "auto"]} />
                        <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155" }} formatter={(v) => formatINR(v)} />
                        <Area type="monotone" dataKey="value" stroke="#22c55e" fill="#16a34a" fillOpacity={0.22} />
                      </AreaChart>
                    </ResponsiveContainer>
                  ) : (
                    <div className="flex h-full items-center justify-center text-sm text-slate-400">
                      Run simulation or rebalance to populate daily history.
                    </div>
                  )}
                </div>
              </div>
            </div>

            <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                  <tr>
                    <th className="p-3">Asset</th>
                    <th className="p-3">Type / Sector</th>
                    <th className="p-3">Units</th>
                    <th className="p-3">Price</th>
                    <th className="p-3">Market Value</th>
                    <th className="p-3">Weight (Target)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80 font-mono text-xs">
                  {portfolio.holdings.map((h) => (
                    <tr key={h.asset_id}>
                      <td className="p-3 font-sans font-semibold text-slate-100">{h.asset_id} &bull; {h.name}</td>
                      <td className="p-3 font-sans text-slate-300">{h.asset_type} / {h.sector}</td>
                      <td className="p-3">{h.units.toFixed(4)}</td>
                      <td className="p-3">{formatINR(h.market_price)}</td>
                      <td className="p-3">{formatINR(h.market_value)}</td>
                      <td className="p-3">{(h.weight * 100).toFixed(2)}% ({(h.target_weight * 100).toFixed(2)}%)</td>
                    </tr>
                  ))}
                  {portfolio.holdings.length === 0 && (
                    <tr><td colSpan="6" className="p-4 text-center text-slate-400 font-sans">100% Cash awaiting initial deployment.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* PAGE 4: AGENT MONITORING */}
        {page === "agents" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex gap-3">
                <KpiCard label="Agent Executions OK" value={agentLogs.summary?.success ?? 0} tone="ok" />
                <KpiCard label="Failed / Blocked Runs" value={agentLogs.summary?.failed ?? 0} tone={(agentLogs.summary?.failed ?? 0) > 0 ? "warn" : "default"} />
              </div>
              <select
                value={agentFilter}
                onChange={(e) => setAgentFilter(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm"
              >
                <option value="">All Statuses</option>
                <option value="SUCCESS">SUCCESS</option>
                <option value="FAILED">FAILED</option>
              </select>
            </div>

            <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 uppercase text-slate-400">
                  <tr>
                    <th className="p-3">Date</th>
                    <th className="p-3">Client</th>
                    <th className="p-3">Agent</th>
                    <th className="p-3">Status</th>
                    <th className="p-3">Decision / Error</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80 font-mono">
                  {agentLogs.logs.slice(0, 80).map((l) => (
                    <tr key={l.id}>
                      <td className="p-3">{l.date}</td>
                      <td className="p-3">{l.client_id}</td>
                      <td className="p-3 font-sans font-semibold text-sky-300">{l.agent_name}</td>
                      <td className="p-3"><StatusBadge status={l.status} /></td>
                      <td className="p-3 text-slate-300 max-w-xl break-all">
                        {l.error_message || JSON.stringify(l.decision)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* PAGE 5: RISK MANAGEMENT */}
        {page === "risk" && !riskData && (
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-6 text-sm text-slate-300">
            Connect to the FastAPI backend to view client volatility, drawdown, 95% VaR, and sector concentration metrics.
          </div>
        )}
        {page === "risk" && riskData && (
          <div className="space-y-6">
            <div className="flex items-center gap-3 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <label className="text-xs font-semibold uppercase text-slate-400">Inspect Client Risk</label>
              <select
                value={selectedClientId}
                onChange={(e) => setSelectedClientId(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm"
              >
                {clients.map((c) => (
                  <option key={c.client_id} value={c.client_id}>{c.client_id} — {c.name}</option>
                ))}
              </select>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
              <KpiCard label="Annual Volatility" value={`${riskData.volatility_ann_pct}%`} sub={`IPS Cap: ${riskData.max_volatility_pct}%`} />
              <KpiCard label="Max Drawdown" value={`${riskData.max_drawdown_observed_pct}%`} sub={`IPS Threshold: ${riskData.max_drawdown_limit_pct}%`} />
              <KpiCard label="Daily VaR (95%)" value={`${riskData.var_95_daily_pct}%`} sub="Ledoit-Wolf Parametric" />
              <KpiCard label="Concentration (HHI)" value={riskData.hhi_concentration} sub={`Max Single Asset: ${riskData.max_single_asset_observed_pct}%`} />
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 text-xs text-slate-300">
              <strong>VaR Model Assumption:</strong> {riskData.var_assumption}
              {riskData.alerts?.length > 0 && (
                <div className="mt-2 text-amber-300">Active Alerts: {riskData.alerts.join(" | ")}</div>
              )}
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <h2 className="mb-3 text-sm font-semibold">Sector Exposure (%)</h2>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={Object.entries(riskData.sector_exposure || {}).map(([sector, pct]) => ({
                      sector,
                      pct,
                    }))}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="sector" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                    <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} />
                    <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155" }} />
                    <Bar dataKey="pct" name="Weight %" fill="#f59e0b" radius={[6, 6, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>
        )}

        {/* PAGE 6: TRADE MANAGEMENT */}
        {page === "trades" && (
          <div className="space-y-6">
            <form
              onSubmit={handleManualTrade}
              className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3"
            >
              <div className="text-sm font-semibold text-slate-100">
                Submit Order Through Independent Compliance Gate (Live Test)
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-5 items-end">
                <label className="text-xs font-medium text-slate-400">
                  Client Account
                  <select
                    value={tradeForm.client_id}
                    onChange={(e) => setTradeForm({ ...tradeForm, client_id: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  >
                    {clients.map((c) => (
                      <option key={c.client_id} value={c.client_id}>{c.client_id} ({c.risk_profile})</option>
                    ))}
                  </select>
                </label>
                <label className="text-xs font-medium text-slate-400">
                  Asset (Sector)
                  <select
                    value={tradeForm.asset_id}
                    onChange={(e) => setTradeForm({ ...tradeForm, asset_id: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  >
                    {assets.map((a) => (
                      <option key={a.asset_id} value={a.asset_id}>{a.asset_id} ({a.sector})</option>
                    ))}
                  </select>
                </label>
                <label className="text-xs font-medium text-slate-400">
                  Order Side
                  <select
                    value={tradeForm.side}
                    onChange={(e) => setTradeForm({ ...tradeForm, side: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  >
                    <option value="BUY">BUY</option>
                    <option value="SELL">SELL</option>
                  </select>
                </label>
                <label className="text-xs font-medium text-slate-400">
                  Units / Quantity
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    value={tradeForm.units}
                    onChange={(e) => setTradeForm({ ...tradeForm, units: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                    placeholder="e.g. 10"
                  />
                </label>
                <button
                  type="submit"
                  className="h-[38px] rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold text-white hover:bg-sky-500"
                >
                  Validate &amp; Execute
                </button>
              </div>
              {manualTradeResult && (
                <div className="rounded-lg border border-slate-700 bg-slate-950 p-3 font-mono text-xs">
                  <StatusBadge status={manualTradeResult.validation_result} />{" "}
                  <span className="ml-2">{manualTradeResult.reason}</span>
                  <div className="mt-1 text-slate-400">Evidence: {JSON.stringify(manualTradeResult.evidence)}</div>
                </div>
              )}
            </form>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex gap-2">
                {["executed", "transactions", "proposed"].map((t) => (
                  <button
                    key={t}
                    onClick={() => setTradeTab(t)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-semibold uppercase ${
                      tradeTab === t ? "bg-sky-600 text-white" : "bg-slate-900 text-slate-400 border border-slate-800"
                    }`}
                  >
                    {t} ({trades[t]?.length ?? 0})
                  </button>
                ))}
              </div>
              <button
                onClick={() => exportRowsCsv(`wealthpilot_${tradeTab}_trades.csv`, trades[tradeTab] || [])}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-800"
              >
                <Download className="h-3.5 w-3.5" /> Export {tradeTab} CSV
              </button>
            </div>

            <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
              <table className="w-full text-left text-xs font-mono">
                <thead className="border-b border-slate-800 uppercase text-slate-400">
                  <tr>
                    <th className="p-3">Order / Tx ID</th>
                    <th className="p-3">Client / Date</th>
                    <th className="p-3">Asset / Side</th>
                    <th className="p-3">Units / Price</th>
                    <th className="p-3">Notional / Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80">
                  {(trades[tradeTab] || []).slice(0, 80).map((row, idx) => (
                    <tr key={row.tx_id || row.order_id || idx}>
                      <td className="p-3">{row.tx_id || row.order_id}</td>
                      <td className="p-3">{row.client_id} &bull; {row.date}</td>
                      <td className="p-3">{row.side} {row.asset_id}</td>
                      <td className="p-3">{row.units} @ {formatINR(row.exec_price || row.estimated_price)}</td>
                      <td className="p-3">
                        {formatINR(row.gross_notional || row.estimated_notional)}{" "}
                        {row.status && <StatusBadge status={row.status} />}
                        {row.tx_cost !== undefined && <span className="text-slate-400 ml-2">Fee {formatINR(row.tx_cost)}</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* PAGE 7: COMPLIANCE */}
        {page === "compliance" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex gap-3">
                <KpiCard label="Approved Checks" value={compliance.summary?.approved ?? 0} tone="ok" />
                <KpiCard label="Blocked / Rejected" value={compliance.summary?.rejected_or_quarantined ?? 0} tone="warn" />
                <KpiCard label="Portfolio Breaches" value={compliance.summary?.compliance_breaches ?? 0} tone="ok" />
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={compFilter}
                  onChange={(e) => setCompFilter(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm"
                >
                  <option value="">All Validation Results</option>
                  <option value="APPROVED">APPROVED</option>
                  <option value="REJECTED">REJECTED</option>
                  <option value="QUARANTINED">QUARANTINED</option>
                </select>
                <button
                  onClick={() => exportRowsCsv("wealthpilot_compliance_audit.csv", compliance.logs || [])}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800"
                >
                  <Download className="h-3.5 w-3.5" /> Export CSV
                </button>
                <button
                  onClick={() => downloadTextFile("wealthpilot_compliance_audit.json", JSON.stringify(compliance, null, 2), "application/json")}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800"
                >
                  <Download className="h-3.5 w-3.5" /> Export JSON
                </button>
              </div>
            </div>

            <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 uppercase text-slate-400">
                  <tr>
                    <th className="p-3">Trade ID</th>
                    <th className="p-3">Client</th>
                    <th className="p-3">Result</th>
                    <th className="p-3">Policy</th>
                    <th className="p-3">Reason &amp; Evidence</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80 font-mono">
                  {compliance.logs.slice(0, 80).map((log) => (
                    <tr key={log.id}>
                      <td className="p-3">{log.trade_id}</td>
                      <td className="p-3">{log.client_id}</td>
                      <td className="p-3"><StatusBadge status={log.validation_result} /></td>
                      <td className="p-3">{log.policy_version}</td>
                      <td className="p-3 font-sans text-slate-200 max-w-xl">
                        <div>{log.reason}</div>
                        <div className="font-mono text-[11px] text-slate-400">{JSON.stringify(log.evidence)}</div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* PAGE 8: SIMULATION */}
        {page === "simulation" && (
          <div className="space-y-6">
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 flex flex-wrap items-center justify-between gap-4">
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-base font-bold">24-Month Multi-Agent Portfolio Simulation</span>
                  <StatusBadge status={simStatus?.status || "IDLE"} />
                </div>
                <div className="mt-1 font-mono text-xs text-slate-400">
                  Day {simStatus?.current_day_idx ?? 0} / {simStatus?.total_days ?? 504} &bull; Date: {simStatus?.current_date || "-"} &bull; Elapsed: {simStatus?.elapsed_seconds ?? 0}s
                </div>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  onClick={() => handleSimAction(() => api.startSim({ max_days: 504 }), "started")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-500"
                >
                  <Play className="h-3.5 w-3.5" /> Start
                </button>
                <button
                  onClick={() => handleSimAction(() => api.pauseSim(), "paused")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-amber-500"
                >
                  <Pause className="h-3.5 w-3.5" /> Pause
                </button>
                <button
                  onClick={() => handleSimAction(() => api.resumeSim(), "resumed")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-sky-500"
                >
                  <Play className="h-3.5 w-3.5" /> Resume
                </button>
                <button
                  onClick={() => handleSimAction(() => api.resetSim(), "reset")}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-700 bg-rose-950/60 px-3.5 py-2 text-xs font-semibold text-rose-200 hover:bg-rose-900/60"
                >
                  <RotateCcw className="h-3.5 w-3.5" /> Reset
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
              <KpiCard label="Progress" value={`${simStatus?.progress_pct ?? 0}%`} sub={`${simStatus?.total_clients ?? 50} portfolios`} />
              <KpiCard label="Approved Trades" value={simStatus?.approved_trades ?? 0} tone="ok" />
              <KpiCard label="Rejected Orders" value={simStatus?.rejected_trades ?? 0} tone="warn" />
              <KpiCard label="Compliance Breaches" value={simStatus?.compliance_breaches ?? 0} tone={(simStatus?.compliance_breaches ?? 0) === 0 ? "ok" : "bad"} />
            </div>

            {overview?.aum_curve?.length > 1 && (
              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                <h2 className="mb-3 text-sm font-semibold">Historical Simulation AUM &amp; Average Drawdown</h2>
                <div className="h-72">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={overview.aum_curve}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                      <XAxis dataKey="date" tick={{ fill: "#94a3b8", fontSize: 11 }} minTickGap={40} />
                      <YAxis yAxisId="left" tick={{ fill: "#94a3b8", fontSize: 11 }} tickFormatter={(v) => `₹${(v / 1e7).toFixed(1)}Cr`} domain={["auto", "auto"]} />
                      <YAxis yAxisId="right" orientation="right" tick={{ fill: "#f43f5e", fontSize: 11 }} tickFormatter={(v) => `${v}%`} />
                      <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155" }} />
                      <Area yAxisId="left" type="monotone" dataKey="total_aum" name="Total AUM" stroke="#38bdf8" fill="#0284c7" fillOpacity={0.2} />
                      <Area yAxisId="right" type="monotone" dataKey="avg_drawdown_pct" name="Avg Drawdown %" stroke="#f43f5e" fill="#e11d48" fillOpacity={0.12} />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </div>
            )}
          </div>
        )}
      </main>

      {/* Add Client Modal */}
      {showAddClient && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 overflow-y-auto">
          <form onSubmit={handleCreateClient} className="w-full max-w-2xl rounded-xl border border-slate-700 bg-slate-900 p-6 space-y-4">
            <div>
              <h2 className="text-lg font-bold text-slate-50">Add New Client Portfolio &amp; Investment Policy</h2>
              <p className="text-xs text-slate-400">Weights use decimal fractions (0.60 = 60%, 0.25 = 25%).</p>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
              <label className="text-xs font-medium text-slate-300">
                Client ID (Unique, e.g. C051)
                <input required value={newClient.client_id} onChange={(e) => setNewClient({ ...newClient, client_id: e.target.value })} placeholder="C051" className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300">
                Client Full Name
                <input required value={newClient.name} onChange={(e) => setNewClient({ ...newClient, name: e.target.value })} placeholder="Full Name" className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300">
                Initial Capital (₹ INR)
                <input required type="number" min="10001" value={newClient.initial_capital} onChange={(e) => setNewClient({ ...newClient, initial_capital: e.target.value })} placeholder="2000000" className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300">
                Risk Profile
                <select value={newClient.risk_profile} onChange={(e) => setNewClient({ ...newClient, risk_profile: e.target.value })} className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100">
                  <option value="Conservative">Conservative</option>
                  <option value="Moderate">Moderate</option>
                  <option value="Aggressive">Aggressive</option>
                </select>
              </label>
              <label className="text-xs font-medium text-slate-300">
                Investment Objective
                <input required value={newClient.objective} onChange={(e) => setNewClient({ ...newClient, objective: e.target.value })} placeholder="Balanced growth" className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300">
                Investment Horizon (Years)
                <input required type="number" min="1" max="50" value={newClient.investment_horizon_years} onChange={(e) => setNewClient({ ...newClient, investment_horizon_years: e.target.value })} className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300">
                Max Equity Weight (0.00 – 1.00)
                <input required type="number" step="0.01" min="0" max="1" value={newClient.max_equity_weight} onChange={(e) => setNewClient({ ...newClient, max_equity_weight: e.target.value })} className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300">
                Min Bond Weight (0.00 – 1.00)
                <input required type="number" step="0.01" min="0" max="1" value={newClient.min_bond_weight} onChange={(e) => setNewClient({ ...newClient, min_bond_weight: e.target.value })} className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300">
                Max Single Asset Weight (0.01 – 1.00)
                <input required type="number" step="0.01" min="0.05" max="1" value={newClient.max_single_asset_weight} onChange={(e) => setNewClient({ ...newClient, max_single_asset_weight: e.target.value })} className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300">
                Max Drawdown Threshold (0.01 – 0.80)
                <input required type="number" step="0.01" min="0.01" max="0.8" value={newClient.max_drawdown} onChange={(e) => setNewClient({ ...newClient, max_drawdown: e.target.value })} className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300 sm:col-span-2">
                Preferred Asset Classes (comma-separated: Equity, ETF, GovBond, CorpBond, Gold, Cash)
                <input
                  required
                  value={Array.isArray(newClient.preferred_assets) ? newClient.preferred_assets.join(", ") : newClient.preferred_assets}
                  onChange={(e) => setNewClient({ ...newClient, preferred_assets: e.target.value })}
                  className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100"
                />
              </label>
              <label className="text-xs font-medium text-slate-300 sm:col-span-2">
                Restricted Sectors (comma-separated: Tobacco, Gambling, Alcohol, Weapons, FossilFuel)
                <input
                  value={Array.isArray(newClient.restricted_sectors) ? newClient.restricted_sectors.join(", ") : newClient.restricted_sectors}
                  onChange={(e) => setNewClient({ ...newClient, restricted_sectors: e.target.value })}
                  className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100"
                />
              </label>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowAddClient(false)} className="rounded-lg border border-slate-700 px-4 py-1.5 text-sm">Cancel</button>
              <button type="submit" className="rounded-lg bg-sky-600 px-4 py-1.5 text-sm font-semibold text-white">Create Client</button>
            </div>
          </form>
        </div>
      )}

      {/* Edit Client Modal */}
      {editingClient && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 overflow-y-auto">
          <form onSubmit={handleUpdateClient} className="w-full max-w-lg rounded-xl border border-slate-700 bg-slate-900 p-6 space-y-4">
            <h2 className="text-lg font-bold">Edit Client {editingClient.client_id}</h2>
            <div className="grid grid-cols-2 gap-3 text-sm">
              <label className="text-xs font-medium text-slate-300">
                Client Full Name
                <input required value={editingClient.name} onChange={(e) => setEditingClient({ ...editingClient, name: e.target.value })} className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300">
                Risk Profile
                <select value={editingClient.risk_profile} onChange={(e) => setEditingClient({ ...editingClient, risk_profile: e.target.value })} className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-slate-100">
                  <option value="Conservative">Conservative</option>
                  <option value="Moderate">Moderate</option>
                  <option value="Aggressive">Aggressive</option>
                </select>
              </label>
              <label className="text-xs font-medium text-slate-300 col-span-2">
                Investment Objective
                <input required value={editingClient.objective} onChange={(e) => setEditingClient({ ...editingClient, objective: e.target.value })} className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300">
                Max Equity Weight (0.00 – 1.00)
                <input type="number" step="0.01" min="0" max="1" value={editingClient.policy.max_equity_weight} onChange={(e) => setEditingClient({ ...editingClient, policy: { ...editingClient.policy, max_equity_weight: e.target.value } })} className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300">
                Min Bond Weight (0.00 – 1.00)
                <input type="number" step="0.01" min="0" max="1" value={editingClient.policy.min_bond_weight} onChange={(e) => setEditingClient({ ...editingClient, policy: { ...editingClient.policy, min_bond_weight: e.target.value } })} className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300">
                Max Single Asset Weight
                <input type="number" step="0.01" min="0.05" max="1" value={editingClient.policy.max_single_asset_weight} onChange={(e) => setEditingClient({ ...editingClient, policy: { ...editingClient.policy, max_single_asset_weight: e.target.value } })} className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300">
                Max Drawdown Limit
                <input type="number" step="0.01" min="0.01" max="0.8" value={editingClient.policy.max_drawdown} onChange={(e) => setEditingClient({ ...editingClient, policy: { ...editingClient.policy, max_drawdown: e.target.value } })} className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-slate-100" />
              </label>
              <label className="text-xs font-medium text-slate-300 col-span-2">
                Restricted Sectors (comma-separated)
                <input
                  value={Array.isArray(editingClient.policy.restricted_sectors) ? editingClient.policy.restricted_sectors.join(", ") : editingClient.policy.restricted_sectors}
                  onChange={(e) => setEditingClient({ ...editingClient, policy: { ...editingClient.policy, restricted_sectors: e.target.value } })}
                  className="mt-1 w-full rounded border border-slate-700 bg-slate-950 p-2 text-slate-100"
                />
              </label>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setEditingClient(null)} className="rounded-lg border border-slate-700 px-4 py-1.5 text-sm">Cancel</button>
              <button type="submit" className="rounded-lg bg-sky-600 px-4 py-1.5 text-sm font-semibold text-white">Save Changes</button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
