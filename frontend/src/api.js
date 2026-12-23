const BASE = process.env.REACT_APP_API_URL || "";

async function request(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, options);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.error || `Request failed (${res.status}): ${path}`);
  }
  return res.json();
}

function post(path, body, token) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers["X-API-Token"] = token;
  return request(path, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
  });
}

export const api = {
  health: () => request("/health"),

  factoryMetrics: () => request("/metrics/factory"),

  workerMetrics: (id) => {
    const url = id ? `/metrics/workers?worker_id=${id}` : "/metrics/workers";
    return request(url);
  },

  stationMetrics: (id) => {
    const url = id ? `/metrics/workstations?workstation_id=${id}` : "/metrics/workstations";
    return request(url);
  },

  workersNow: () => request("/workers/now"),

  // Browsers reconnect this by themselves after a dropped connection.
  stream: () => new EventSource(`${BASE}/stream`),

  workers: () => request("/workers"),
  workstations: () => request("/workstations"),

  assistantStatus: () => request("/assistant"),
  ask: (messages) => post("/assistant/ask", { messages }),

  reseed: (days_back, token) => post("/seed", { days_back }, token),

  ingestEvent: (event, token) => post("/events", event, token),
};
