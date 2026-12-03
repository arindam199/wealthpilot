import React from "react";

export function KpiCard({ label, value, sub, tone = "default" }) {
  const toneCls =
    tone === "ok"
      ? "border-emerald-500/40 bg-emerald-950/20"
      : tone === "warn"
      ? "border-amber-500/40 bg-amber-950/20"
      : tone === "bad"
      ? "border-rose-500/40 bg-rose-950/20"
      : "border-slate-800 bg-slate-900/80";
  return (
    <div className={`rounded-xl border p-4 shadow-sm ${toneCls}`}>
      <div className="text-xs font-medium uppercase tracking-wider text-slate-400">{label}</div>
      <div className="mt-1.5 text-2xl font-bold tracking-tight text-slate-50">{value}</div>
      {sub && <div className="mt-1 font-mono text-xs text-slate-400">{sub}</div>}
    </div>
  );
}

export function StatusBadge({ status }) {
  const s = String(status || "").toUpperCase();
  const cls =
    s === "APPROVED" || s === "SUCCESS" || s === "COMPLETED" || s === "FILLED"
      ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/40"
      : s === "RUNNING" || s === "PROPOSED"
      ? "bg-sky-500/15 text-sky-300 border-sky-500/40"
      : s === "PAUSED" || s === "QUARANTINED"
      ? "bg-amber-500/15 text-amber-300 border-amber-500/40"
      : "bg-rose-500/15 text-rose-300 border-rose-500/40";
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${cls}`}>
      {s}
    </span>
  );
}

export class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <div className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-6">
          <div className="max-w-lg w-full rounded-xl border border-rose-500/40 bg-slate-900 p-6 space-y-3">
            <h1 className="text-lg font-bold text-rose-300">WealthPilot UI Error</h1>
            <p className="text-xs font-mono text-slate-300 break-words">
              {String(this.state.error?.message || this.state.error)}
            </p>
            <button
              onClick={() => window.location.reload()}
              className="rounded-lg bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-500"
            >
              Reload Dashboard
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
