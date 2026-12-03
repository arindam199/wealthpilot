const STORAGE_KEY = "wealthpilot_api_url";
const DEFAULT_CLOUD_API = "https://wealthpilot-api-production.up.railway.app";

function normalizeBaseUrl(raw) {
  return String(raw || "").trim().replace(/\/+$/, "");
}

if (typeof window !== "undefined") {
  try {
    const paramUrl = new URLSearchParams(window.location.search).get("api");
    if (paramUrl && /^https?:\/\//i.test(paramUrl.trim())) {
      window.localStorage.setItem(STORAGE_KEY, normalizeBaseUrl(paramUrl));
    }
  } catch {
    // Ignore storage/URL errors in restricted browser contexts.
  }
}

export function getApiBaseUrl() {
  if (typeof window !== "undefined") {
    try {
      const saved = window.localStorage.getItem(STORAGE_KEY);
      if (saved) return normalizeBaseUrl(saved);
    } catch {
      // Fall back to build-time VITE_API_URL.
    }
  }
  const envUrl = normalizeBaseUrl(import.meta.env.VITE_API_URL || "");
  if (envUrl) return envUrl;
  if (typeof window !== "undefined" && /\.vercel\.app$/i.test(window.location.hostname)) {
    return DEFAULT_CLOUD_API;
  }
  return "";
}

export function setApiBaseUrl(url) {
  if (typeof window === "undefined") return "";
  const cleaned = normalizeBaseUrl(url);
  try {
    if (cleaned) {
      window.localStorage.setItem(STORAGE_KEY, cleaned);
    } else {
      window.localStorage.removeItem(STORAGE_KEY);
    }
  } catch {
    // Ignore storage quota/privacy mode failures.
  }
  return cleaned;
}

async function req(path, options = {}) {
  const base = getApiBaseUrl();
  let res;
  try {
    res = await fetch(`${base}${path}`, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
  } catch (networkErr) {
    const err = new Error(
      `Cannot reach backend API${base ? ` (${base})` : ""}. ${networkErr?.message || "Network error."}`
    );
    err.isBackendUnavailable = true;
    throw err;
  }

  const contentType = (res.headers.get("content-type") || "").toLowerCase();
  const text = await res.text();
  let data = null;
  let parsedJson = false;
  try {
    if (text) {
      data = JSON.parse(text);
      parsedJson = true;
    }
  } catch {
    data = { detail: text };
  }

  if (!res.ok) {
    const msg = parsedJson ? data?.detail || `HTTP ${res.status}` : `HTTP ${res.status} from API`;
    const err = new Error(msg);
    if (res.status >= 500 || !parsedJson) err.isBackendUnavailable = true;
    throw err;
  }

  if (text && (!parsedJson || (contentType && !contentType.includes("json")))) {
    const err = new Error(
      "Backend API is not connected at this URL (received web page HTML instead of JSON). Set VITE_API_URL or connect a running FastAPI server."
    );
    err.isBackendUnavailable = true;
    throw err;
  }
  return data;
}

export const api = {
  health: () => req("/api/health"),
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
