const BASE = import.meta.env.VITE_API_URL || "";

async function req(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (!res.ok) {
    throw new Error(data?.detail || `HTTP ${res.status}`);
  }
  return data;
}

export const api = {
  getOverview: () => req("/api/analytics/overview"),
  getClients: () => req("/api/clients"),
  createClient: (body) => req("/api/clients", { method: "POST", body: JSON.stringify(body) }),
  updateClient: (id, body) => req(`/api/clients/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  deleteClient: (id) => req(`/api/clients/${id}`, { method: "DELETE" }),
  getPortfolio: (id) => req(`/api/portfolios/${id}`),
  optimizePortfolio: (id) => req(`/api/portfolios/${id}/optimize`, { method: "POST" }),
  rebalancePortfolio: (id) => req(`/api/portfolios/${id}/rebalance`, { method: "POST" }),
  getRisk: (id) => req(`/api/risk/${id}`),
  getTrades: (clientId = "") => req(`/api/trades${clientId ? `?client_id=${clientId}` : ""}`),
  submitTrade: (body) => req("/api/trades", { method: "POST", body: JSON.stringify(body) }),
  getComplianceLogs: (result = "") =>
    req(`/api/compliance/logs${result ? `?result=${result}` : ""}`),
  getAgentLogs: (status = "") => req(`/api/agents/logs${status ? `?status=${status}` : ""}`),
  getAssets: () => req("/api/assets"),
  getSimStatus: () => req("/api/simulation/status"),
  startSim: (body = {}) => req("/api/simulation/start", { method: "POST", body: JSON.stringify(body) }),
  pauseSim: () => req("/api/simulation/pause", { method: "POST" }),
  resumeSim: () => req("/api/simulation/resume", { method: "POST" }),
  resetSim: () => req("/api/simulation/reset", { method: "POST" }),
};

export function formatINR(num) {
  if (num === null || num === undefined || Number.isNaN(Number(num))) return "₹0";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(Number(num));
}
