import React, { useState, useEffect, useCallback } from "react";
import { api } from "./api";
import FactoryOverview from "./components/FactoryOverview";
import WorkerTable from "./components/WorkerTable";
import StationTable from "./components/StationTable";
import IngestPanel from "./components/IngestPanel";
import "./App.css";

export default function App() {
  const [tab, setTab] = useState("overview");
  const [factory, setFactory] = useState(null);
  const [workers, setWorkers] = useState([]);
  const [stations, setStations] = useState([]);
  const [loading, setLoading] = useState(true);
  const [seeding, setSeeding] = useState(false);
  const [lastRefresh, setLastRefresh] = useState(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [f, w, s] = await Promise.all([
        api.factoryMetrics(),
        api.workerMetrics(),
        api.stationMetrics(),
      ]);
      setFactory(f);
      setWorkers(w);
      setStations(s);
      setLastRefresh(new Date());
    } catch (err) {
      console.error("Failed to load data:", err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
    // auto-refresh every 30s
    const timer = setInterval(loadAll, 30000);
    return () => clearInterval(timer);
  }, [loadAll]);

  const handleReseed = async (days) => {
    setSeeding(true);
    try {
      await api.reseed(days);
      await loadAll();
    } finally {
      setSeeding(false);
    }
  };

  const tabs = [
    { id: "overview", label: "Factory Overview" },
    { id: "workers", label: "Workers" },
    { id: "stations", label: "Workstations" },
    { id: "ingest", label: "Event Ingestion" },
  ];

  return (
    <div className="app">
      <header className="header">
        <div className="header-inner">
          <div className="brand">
            <span className="brand-icon">⬡</span>
            <div>
              <div className="brand-title">FACTORY OS</div>
              <div className="brand-sub">AI-Powered Productivity Dashboard</div>
            </div>
          </div>
          <div className="header-right">
            {lastRefresh && (
              <span className="last-refresh">
                Updated {lastRefresh.toLocaleTimeString()}
              </span>
            )}
            <button className="btn-refresh" onClick={loadAll} disabled={loading}>
              {loading ? "↻ Loading…" : "↻ Refresh"}
            </button>
            <button className="btn-seed" onClick={() => handleReseed(3)} disabled={seeding}>
              {seeding ? "Seeding…" : "⊕ Reseed Data"}
            </button>
          </div>
        </div>
        <nav className="tabs">
          {tabs.map((t) => (
            <button
              key={t.id}
              className={`tab ${tab === t.id ? "active" : ""}`}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </nav>
      </header>

      <main className="main">
        {tab === "overview" && (
          <FactoryOverview
            factory={factory}
            workers={workers}
            stations={stations}
            loading={loading}
          />
        )}
        {tab === "workers" && (
          <WorkerTable workers={workers} loading={loading} onRefresh={loadAll} />
        )}
        {tab === "stations" && (
          <StationTable stations={stations} loading={loading} onRefresh={loadAll} />
        )}
        {tab === "ingest" && (
          <IngestPanel onSuccess={loadAll} onReseed={handleReseed} />
        )}
      </main>
    </div>
  );
}
