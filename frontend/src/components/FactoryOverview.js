import React from "react";
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer,
} from "recharts";

function fmt(n) {
  if (n == null) return "—";
  return Number(n).toLocaleString();
}

const STATE_BADGE = { working: "badge-green", idle: "badge-yellow", absent: "badge-red" };

function sinceText(iso) {
  return new Date(iso).toLocaleString([], {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
}

function utilizationColor(pct) {
  if (pct >= 70) return "badge-green";
  if (pct >= 40) return "badge-yellow";
  return "badge-red";
}

function ProgressBar({ value, color }) {
  return (
    <div className="progress-bar">
      <div className={`progress-fill ${color}`} style={{ width: `${Math.min(value, 100)}%` }} />
    </div>
  );
}

const tooltipStyle = {
  backgroundColor: "#191d24",
  border: "1px solid #252b36",
  borderRadius: 4,
  color: "#e2e8f0",
  fontFamily: "Space Mono, monospace",
  fontSize: "0.75rem",
};

const axisProps = {
  tick: { fill: "#8a95a8", fontFamily: "Space Mono", fontSize: "0.6875rem" },
  axisLine: false,
  tickLine: false,
};

export default function FactoryOverview({ factory, workers, stations, now, loading }) {
  if (loading && !factory) {
    return <div className="loading">LOADING DATA…</div>;
  }
  if (!factory) return null;

  // The charts take pixels, so scale them with the text (see the large screens in App.css).
  const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);

  const workerChart = workers.map((w) => ({
    name: w.name.split(" ")[0],
    utilization: w.utilization_pct,
    units: w.total_units_produced,
    active: w.active_time_min,
  }));

  const stationChart = stations.map((s) => ({
    name: s.name.replace("Assembly Line", "Asm."),
    units: s.total_units_produced,
    utilization: s.utilization_pct,
  }));

  return (
    <div>
      <div className="section-title">Latest Status</div>
      <div className="now-grid">
        {now.map((w) => (
          <div className="now-card" key={w.worker_id}>
            <div>{w.name} <span className="mono">{w.worker_id}</span></div>
            <span className={`badge ${STATE_BADGE[w.state]}`}>{w.state}</span>
            <div className="stat-sub">{w.station}, since {sinceText(w.since)}</div>
          </div>
        ))}
      </div>

      <div className="section-title">Factory Summary</div>
      <div className="stat-grid">
        <div className="stat-card">
          <div className="stat-label">Total Production</div>
          <div className="stat-value green">{fmt(factory.total_production_count)}</div>
          <div className="stat-sub">units produced</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Avg Utilization</div>
          <div className="stat-value">{factory.avg_worker_utilization_pct}%</div>
          <div className="stat-sub">across all workers</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Productive Time</div>
          <div className="stat-value blue">
            {Math.round(factory.total_productive_time_min / 60)}h
          </div>
          <div className="stat-sub">{fmt(factory.total_productive_time_min)} min total</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Avg Prod. Rate</div>
          <div className="stat-value">{factory.avg_production_rate_per_hour}</div>
          <div className="stat-sub">units / worker / hour</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Events Ingested</div>
          <div className="stat-value blue">{fmt(factory.total_events_ingested)}</div>
          <div className="stat-sub">total AI events</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Workers Active</div>
          <div className="stat-value green">{factory.worker_count}</div>
          <div className="stat-sub">monitored workers</div>
        </div>
      </div>

      <div className="charts-row">
        <div className="chart-card">
          <div className="chart-title">Worker Utilization %</div>
          <ResponsiveContainer width="100%" height={13.75 * rem}>
            <BarChart data={workerChart} margin={{ left: -20 }}>
              <XAxis dataKey="name" interval={0} {...axisProps} />
              <YAxis {...axisProps} />
              <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "#191d24" }} />
              <Bar dataKey="utilization" fill="#f0c040" radius={[3, 3, 0, 0]} name="Utilization %" />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className="chart-card">
          <div className="chart-title">Units Produced per Workstation</div>
          <ResponsiveContainer width="100%" height={13.75 * rem}>
            {/* Sideways bars leave room for the station names on a phone. */}
            <BarChart data={stationChart} layout="vertical" margin={{ right: 16 }}>
              <XAxis type="number" {...axisProps} />
              <YAxis type="category" dataKey="name" interval={0} width={7.5 * rem} {...axisProps} />
              <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "#191d24" }} />
              <Bar dataKey="units" fill="#3dd68c" radius={[0, 3, 3, 0]} name="Units" />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="section-title">Worker Snapshot</div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Name</th>
              <th>Active (min)</th>
              <th>Idle (min)</th>
              <th>Utilization</th>
              <th>Units</th>
              <th>Units/hr</th>
            </tr>
          </thead>
          <tbody>
            {workers.map((w) => (
              <tr key={w.worker_id}>
                <td data-label="ID"><span className="mono">{w.worker_id}</span></td>
                <td data-label="Name">{w.name}</td>
                <td data-label="Active (min)" className="mono">{fmt(w.active_time_min)}</td>
                <td data-label="Idle (min)" className="mono">{fmt(w.idle_time_min)}</td>
                <td data-label="Utilization">
                  <span className={`badge ${utilizationColor(w.utilization_pct)}`}>
                    {w.utilization_pct}%
                  </span>
                  <ProgressBar
                    value={w.utilization_pct}
                    color={utilizationColor(w.utilization_pct).replace("badge-", "")}
                  />
                </td>
                <td data-label="Units" className="mono">{fmt(w.total_units_produced)}</td>
                <td data-label="Units/hr" className="mono">{w.units_per_hour}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
