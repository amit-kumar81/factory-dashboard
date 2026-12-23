import React, { useState, useEffect, useCallback } from "react";
import { api } from "./api";
import useLiveUpdates from "./useLiveUpdates";
import FactoryOverview from "./components/FactoryOverview";
import WorkerTable from "./components/WorkerTable";
import StationTable from "./components/StationTable";
import IngestPanel from "./components/IngestPanel";
import AskPanel from "./components/AskPanel";
import "./App.css";

export default function App() {
  const [tab, setTab] = useState("overview");
  const [factory, setFactory] = useState(null);
  const [workers, setWorkers] = useState([]);
  const [stations, setStations] = useState([]);
  const [now, setNow] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [lastRefresh, setLastRefresh] = useState(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [f, w, s, n] = await Promise.all([
        api.factoryMetrics(),
        api.workerMetrics(),
        api.stationMetrics(),
        api.workersNow(),
      ]);
      setFactory(f);
      setWorkers(w);
      setStations(s);
      setNow(n);
      setLastRefresh(new Date());
      setError(null);
    } catch (err) {
      console.error("Failed to load data:", err);
      setError("Could not reach the server. It may be waking up, which can take a minute.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const live = useLiveUpdates(loadAll);

  const tabs = [
    { id: "overview", label: "Factory Overview" },
    { id: "workers", label: "Workers" },
    { id: "stations", label: "Workstations" },
    { id: "ask", label: "Ask the Factory" },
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
            <span className={`badge ${live ? "badge-green" : "badge-yellow"}`}>
              {live ? "Live" : "Every 30 s"}
            </span>
            {lastRefresh && (
              <span className="last-refresh">
                Updated {lastRefresh.toLocaleTimeString()}
              </span>
            )}
            <button className="btn-refresh" onClick={loadAll} disabled={loading}>
              {loading ? "↻ Loading…" : "↻ Refresh"}
            </button>
          </div>
        </div>
        <nav className="tabs" aria-label="Sections">
          {tabs.map((t) => (
            <button
              key={t.id}
              className={`tab ${tab === t.id ? "active" : ""}`}
              aria-current={tab === t.id ? "page" : undefined}
              onClick={(e) => {
                setTab(t.id);
                // On a phone the tabs scroll sideways; bring the chosen one fully into view.
                e.currentTarget.scrollIntoView({ block: "nearest", inline: "center" });
              }}
            >
              {t.label}
            </button>
          ))}
        </nav>
      </header>

      <main className="main">
        {error && <div className="feedback error" role="alert">{error}</div>}
        {tab === "overview" && (
          <FactoryOverview
            factory={factory}
            workers={workers}
            stations={stations}
            now={now}
            loading={loading}
          />
        )}
        {tab === "workers" && (
          <WorkerTable workers={workers} loading={loading} onRefresh={loadAll} />
        )}
        {tab === "stations" && (
          <StationTable stations={stations} loading={loading} onRefresh={loadAll} />
        )}
        {/* Stays mounted, so the conversation survives a look at another tab. */}
        <div hidden={tab !== "ask"}>
          <AskPanel />
        </div>
        {tab === "ingest" && (
          <IngestPanel onSuccess={loadAll} />
        )}
      </main>
    </div>
  );
}
