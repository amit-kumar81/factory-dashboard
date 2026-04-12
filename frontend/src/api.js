const BASE = process.env.REACT_APP_API_URL || "";

async function request(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, options);
  if (!res.ok) {
    throw new Error(`Request failed (${res.status}): ${path}`);
  }
  return res.json();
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

  reseed: (days_back = 3) =>
    request("/seed", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ days_back }),
    }),

  ingestEvent: (event) =>
    request("/events", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(event),
    }),
};
