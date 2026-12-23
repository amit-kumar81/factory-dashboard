import React, { useState } from "react";
import { api } from "../api";

const WORKERS = ["W1", "W2", "W3", "W4", "W5", "W6"];
const STATIONS = ["S1", "S2", "S3", "S4", "S5", "S6"];
const EVENT_TYPES = ["working", "idle", "absent", "product_count"];

function currentTimestamp() {
  return new Date().toISOString().replace(/\.\d+Z$/, "Z");
}

export default function IngestPanel({ onSuccess }) {
  // Kept in memory only, so it is gone when the page is reloaded.
  const [token, setToken] = useState("");
  const [event, setEvent] = useState({
    timestamp: currentTimestamp(),
    worker_id: "W1",
    workstation_id: "S1",
    event_type: "working",
    confidence: 0.92,
    count: 0,
  });
  const [feedback, setFeedback] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  const [daysBack, setDaysBack] = useState(3);
  const [seedMsg, setSeedMsg] = useState(null);
  const [seeding, setSeeding] = useState(false);

  function updateField(key, val) {
    setEvent((prev) => ({ ...prev, [key]: val }));
  }

  async function handleSubmit() {
    setSubmitting(true);
    setFeedback(null);
    try {
      const res = await api.ingestEvent({
        ...event,
        confidence: parseFloat(event.confidence),
        count: parseInt(event.count) || 0,
      }, token);
      setFeedback({ ok: true, msg: `✓ ${res.message}` });
      if (onSuccess) onSuccess();
    } catch (err) {
      setFeedback({ ok: false, msg: `✗ ${err.message}` });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleReseed() {
    setSeeding(true);
    setSeedMsg(null);
    try {
      const res = await api.reseed(daysBack, token);
      setSeedMsg({ ok: true, msg: `✓ ${res.message}` });
      if (onSuccess) onSuccess();
    } catch (err) {
      setSeedMsg({ ok: false, msg: `✗ ${err.message}` });
    } finally {
      setSeeding(false);
    }
  }

  const endpoints = [
    ["POST", "/events", "Ingest a single event"],
    ["POST", "/events/batch", "Ingest a batch of events"],
    ["POST", "/seed", "Reseed database (body: {days_back})"],
    ["GET", "/metrics/factory", "Factory-level summary"],
    ["GET", "/metrics/workers", "All worker metrics"],
    ["GET", "/metrics/workstations", "All station metrics"],
  ];

  return (
    <div>
      <div className="section-title">Event Ingestion &amp; Seed Control</div>
      <div className="form-row">
        <label className="form-label" htmlFor="api-token">API token (needed to change data)</label>
        <input
          id="api-token"
          className="form-input"
          type="password"
          autoComplete="off"
          value={token}
          onChange={(e) => setToken(e.target.value)}
        />
      </div>
      <div className="ingest-wrap">
        <div className="panel">
          <div className="panel-title">⊕ Ingest Single Event</div>

          <div className="form-row">
            <label className="form-label">Timestamp (ISO-8601)</label>
            <input
              className="form-input"
              value={event.timestamp}
              onChange={(e) => updateField("timestamp", e.target.value)}
            />
          </div>

          <div className="form-row">
            <label className="form-label">Worker</label>
            <select
              className="form-select"
              value={event.worker_id}
              onChange={(e) => updateField("worker_id", e.target.value)}
            >
              {WORKERS.map((w) => <option key={w}>{w}</option>)}
            </select>
          </div>

          <div className="form-row">
            <label className="form-label">Workstation</label>
            <select
              className="form-select"
              value={event.workstation_id}
              onChange={(e) => updateField("workstation_id", e.target.value)}
            >
              {STATIONS.map((s) => <option key={s}>{s}</option>)}
            </select>
          </div>

          <div className="form-row">
            <label className="form-label">Event Type</label>
            <select
              className="form-select"
              value={event.event_type}
              onChange={(e) => updateField("event_type", e.target.value)}
            >
              {EVENT_TYPES.map((t) => <option key={t}>{t}</option>)}
            </select>
          </div>

          <div className="form-row">
            <label className="form-label">Confidence (0–1)</label>
            <input
              className="form-input"
              type="number"
              step="0.01"
              min="0"
              max="1"
              value={event.confidence}
              onChange={(e) => updateField("confidence", e.target.value)}
            />
          </div>

          {event.event_type === "product_count" && (
            <div className="form-row">
              <label className="form-label">Unit Count</label>
              <input
                className="form-input"
                type="number"
                min="0"
                value={event.count}
                onChange={(e) => updateField("count", e.target.value)}
              />
            </div>
          )}

          <button className="btn-primary" onClick={handleSubmit} disabled={submitting}>
            {submitting ? "Sending…" : "Submit Event"}
          </button>

          {feedback && (
            <div className={`feedback ${feedback.ok ? "success" : "error"}`}>
              {feedback.msg}
            </div>
          )}

          <div style={{
            marginTop: 20,
            padding: 14,
            background: "var(--surface2)",
            borderRadius: 4,
            fontFamily: "Space Mono",
            fontSize: 11,
            color: "var(--text-muted)",
            lineHeight: 1.7,
          }}>
            <strong style={{ color: "var(--accent)" }}>Deduplication note:</strong><br />
            Events with the same (timestamp, worker_id, workstation_id, event_type) are silently ignored.
          </div>
        </div>

        <div className="panel">
          <div className="panel-title">⟳ Reseed Database</div>
          <p style={{ color: "var(--text-muted)", fontSize: 13, marginBottom: 20, lineHeight: 1.7 }}>
            Clears all events and regenerates synthetic data for the simulated cameras.
            Use this to refresh the dashboard with fresh dummy data.
          </p>

          <div className="form-row">
            <label className="form-label">Days of history to generate</label>
            <input
              className="form-input"
              type="number"
              min="1"
              max="30"
              value={daysBack}
              onChange={(e) => setDaysBack(parseInt(e.target.value) || 3)}
            />
          </div>

          <button
            className="btn-primary"
            onClick={handleReseed}
            disabled={seeding}
            style={{ background: "var(--accent)", color: "#000" }}
          >
            {seeding ? "Seeding…" : `⟳ Clear + Reseed (${daysBack} days)`}
          </button>

          {seedMsg && (
            <div className={`feedback ${seedMsg.ok ? "success" : "error"}`}>
              {seedMsg.msg}
            </div>
          )}

          <div style={{ marginTop: 24 }}>
            <div style={{
              fontFamily: "Space Mono",
              fontSize: 11,
              color: "var(--text-muted)",
              marginBottom: 12,
              textTransform: "uppercase",
              letterSpacing: "0.08em",
            }}>
              API Endpoints
            </div>
            {endpoints.map(([method, path, desc]) => (
              <div key={path} style={{ display: "flex", gap: 10, marginBottom: 8, alignItems: "flex-start" }}>
                <span
                  className={`badge ${method === "POST" ? "badge-yellow" : "badge-blue"}`}
                  style={{ minWidth: 44, textAlign: "center" }}
                >
                  {method}
                </span>
                <span style={{ fontFamily: "Space Mono", fontSize: 11, color: "var(--accent3)" }}>
                  {path}
                </span>
                <span style={{ fontSize: 11, color: "var(--text-muted)" }}>{desc}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
