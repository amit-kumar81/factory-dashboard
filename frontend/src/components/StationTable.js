import React, { useState } from "react";

function fmt(n) {
  if (n == null) return "—";
  return Number(n).toLocaleString();
}

const TYPE_COLORS = {
  assembly: "badge-blue",
  welding: "badge-yellow",
  painting: "badge-green",
  qc: "badge-red",
  packaging: "badge-green",
};

export default function StationTable({ stations, loading }) {
  const [filter, setFilter] = useState("");

  const filtered = stations.filter((s) => {
    const q = filter.toLowerCase();
    return (
      s.name.toLowerCase().includes(q) ||
      s.station_id.toLowerCase().includes(q) ||
      s.station_type.toLowerCase().includes(q)
    );
  });

  if (loading && stations.length === 0) {
    return <div className="loading">LOADING STATIONS…</div>;
  }

  return (
    <div>
      <div className="section-title">Workstation Metrics</div>
      <div className="filter-bar">
        <input
          className="form-input"
          placeholder="Filter by name, ID, or type…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
        <span className="note">
          {filtered.length} / {stations.length} stations
        </span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Station ID</th>
              <th>Name</th>
              <th>Type</th>
              <th>Occupancy (min)</th>
              <th>Utilization</th>
              <th>Units Produced</th>
              <th>Throughput (u/hr)</th>
              <th>Distinct Workers</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((s) => {
              let utilCls = "badge-red";
              if (s.utilization_pct >= 70) utilCls = "badge-green";
              else if (s.utilization_pct >= 40) utilCls = "badge-yellow";

              const typeCls = TYPE_COLORS[s.station_type] || "badge-blue";

              return (
                <tr key={s.station_id}>
                  <td data-label="Station ID">
                    <span className="badge badge-yellow">{s.station_id}</span>
                  </td>
                  <td data-label="Name">{s.name}</td>
                  <td data-label="Type">
                    <span className={`badge ${typeCls}`}>{s.station_type}</span>
                  </td>
                  <td data-label="Occupancy (min)" className="mono">{fmt(s.occupancy_time_min)}</td>
                  <td data-label="Utilization">
                    <span className={`badge ${utilCls}`}>{s.utilization_pct}%</span>
                    <div className="progress-bar" style={{ marginTop: 6 }}>
                      <div
                        className={`progress-fill ${utilCls.replace("badge-", "")}`}
                        style={{ width: `${Math.min(s.utilization_pct, 100)}%` }}
                      />
                    </div>
                  </td>
                  <td data-label="Units Produced" className="mono">{fmt(s.total_units_produced)}</td>
                  <td data-label="Throughput (u/hr)" className="mono">{s.throughput_rate_per_hour}</td>
                  <td data-label="Distinct Workers" className="mono">{s.distinct_workers}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="note">
        * Utilization = time with someone working / time the station was observed. Gaps over 30 min are not counted.
      </div>
    </div>
  );
}
