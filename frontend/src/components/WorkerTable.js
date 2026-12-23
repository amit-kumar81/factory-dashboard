import React, { useState } from "react";

function fmt(n) {
  if (n == null) return "—";
  return Number(n).toLocaleString();
}

export default function WorkerTable({ workers, loading }) {
  const [filter, setFilter] = useState("");

  const filtered = workers.filter((w) => {
    const q = filter.toLowerCase();
    return w.name.toLowerCase().includes(q) || w.worker_id.toLowerCase().includes(q);
  });

  if (loading && workers.length === 0) {
    return <div className="loading">LOADING WORKERS…</div>;
  }

  return (
    <div>
      <div className="section-title">Worker Metrics</div>
      <div className="filter-bar">
        <input
          className="form-input"
          placeholder="Filter by name or ID…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
        <span className="note">
          {filtered.length} / {workers.length} workers
        </span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Worker ID</th>
              <th>Name</th>
              <th>Active (min)</th>
              <th>Idle (min)</th>
              <th>Absent (min)</th>
              <th>Utilization</th>
              <th>Units Produced</th>
              <th>Units / hr</th>
              <th>Events</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((w) => {
              let badgeCls = "badge-red";
              if (w.utilization_pct >= 70) badgeCls = "badge-green";
              else if (w.utilization_pct >= 40) badgeCls = "badge-yellow";

              return (
                <tr key={w.worker_id}>
                  <td data-label="Worker ID">
                    <span className="badge badge-blue">{w.worker_id}</span>
                  </td>
                  <td data-label="Name">{w.name}</td>
                  <td data-label="Active (min)" className="mono">{fmt(w.active_time_min)}</td>
                  <td data-label="Idle (min)" className="mono">{fmt(w.idle_time_min)}</td>
                  <td data-label="Absent (min)" className="mono">{fmt(w.absent_time_min)}</td>
                  <td data-label="Utilization">
                    <span className={`badge ${badgeCls}`}>{w.utilization_pct}%</span>
                    <div className="progress-bar" style={{ marginTop: 6 }}>
                      <div
                        className={`progress-fill ${badgeCls.replace("badge-", "")}`}
                        style={{ width: `${Math.min(w.utilization_pct, 100)}%` }}
                      />
                    </div>
                  </td>
                  <td data-label="Units Produced" className="mono">{fmt(w.total_units_produced)}</td>
                  <td data-label="Units / hr" className="mono">{w.units_per_hour}</td>
                  <td data-label="Events" className="mono" style={{ color: "var(--text-muted)" }}>
                    {w.event_count}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="note">
        * Utilization = active_time / (active_time + idle_time). Absent periods excluded from denominator.
      </div>
    </div>
  );
}
