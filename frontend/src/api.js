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
  return request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-API-Token": token },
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

  workers: () => request("/workers"),
  workstations: () => request("/workstations"),

  reseed: (days_back, token) => post("/seed", { days_back }, token),

  ingestEvent: (event, token) => post("/events", event, token),
};
