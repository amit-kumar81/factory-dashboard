import React, { useState, useEffect, useRef } from "react";
import { api } from "../api";

const SUGGESTIONS = [
  "Who is producing the most units per hour?",
  "Which workstation is used the least?",
  "How did production change from day to day?",
  "Write a short summary of the latest day.",
];

const SOURCES = {
  get_factory_metrics: "factory totals",
  get_worker_metrics: "worker metrics",
  get_workstation_metrics: "workstation metrics",
  get_daily_metrics: "daily totals",
};

const KEEP_MESSAGES = 10; // earlier messages sent along, so follow-up questions work

function sourceText(tools) {
  const names = tools.map(({ name, input }) => {
    const label = SOURCES[name] || name;
    return input.day ? `${label} for ${input.day}` : label;
  });
  return [...new Set(names)].join(", ");
}

function Thinking() {
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), 8000);
    return () => clearTimeout(timer);
  }, []);

  return (
    <div className="thinking">
      <span className="thinking-icon" aria-hidden="true">⬡</span>
      <span className="thinking-text">
        {slow ? "Still thinking… the server may be waking up" : "Thinking…"}
      </span>
    </div>
  );
}

export default function AskPanel() {
  const [enabled, setEnabled] = useState(null);
  const [recorded, setRecorded] = useState(false);
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState(null);
  const log = useRef(null);

  // A used suggestion disappears along with the focus. Without this, someone on a keyboard or
  // a TV remote would start again from the top of the page.
  useEffect(() => {
    if (messages.length && document.activeElement === document.body) {
      log.current.focus({ preventScroll: true });
    }
  }, [messages, asking]);

  useEffect(() => {
    api.assistantStatus()
      .then((s) => {
        setEnabled(s.enabled);
        setRecorded(s.recorded);
      })
      .catch(() => setEnabled(true)); // server may be waking up; asking will show any error
  }, []);

  async function ask(text) {
    const content = text.trim();
    if (!content || asking) return;
    const next = [...messages, { role: "user", content }];
    setMessages(next);
    setQuestion("");
    setError(null);
    setAsking(true);
    try {
      const sent = next.slice(-(KEEP_MESSAGES + 1)).map(({ role, content }) => ({ role, content }));
      const reply = await api.ask(sent);
      setMessages([...next, { role: "assistant", content: reply.answer, tools: reply.tools }]);
    } catch (err) {
      // Put the question back, so it can be sent again.
      setMessages(messages);
      setQuestion(content);
      setError(err.message);
    } finally {
      setAsking(false);
    }
  }

  const suggestions = SUGGESTIONS.filter((s) => !messages.some((m) => m.content === s));

  if (enabled === false) {
    return (
      <div className="chat">
        <div className="section-title">Ask the Factory</div>
        <p>The assistant is not set up on this server. It needs a GROQ_API_KEY or an ANTHROPIC_API_KEY.</p>
      </div>
    );
  }

  return (
    <div className="chat">
      <div className="section-title">Ask the Factory</div>

      <div className="chat-log" aria-live="polite" ref={log} tabIndex={-1}>
        {messages.map((m, i) => (
          <div key={i} className={`chat-msg ${m.role}`}>
            {m.content}
            {m.tools && m.tools.length > 0 && (
              <div className="chat-source">Looked up: {sourceText(m.tools)}</div>
            )}
          </div>
        ))}
        {asking && <Thinking />}
      </div>

      {!asking && suggestions.length > 0 && (
        <div className="chat-suggestions">
          {suggestions.map((s) => (
            <button key={s} className="btn-refresh" onClick={() => ask(s)}>{s}</button>
          ))}
        </div>
      )}

      <form className="chat-form" onSubmit={(e) => { e.preventDefault(); ask(question); }}>
        <input
          className="form-input"
          aria-label="Your question"
          placeholder={messages.length ? "Ask a follow-up" : "Ask about workers, workstations or production"}
          maxLength={500}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <button className="btn-primary" type="submit" disabled={asking || !question.trim()}>
          Ask
        </button>
      </form>

      {error && <div className="feedback error" role="alert">{error}</div>}
      {recorded && (
        <p className="chat-note">
          Questions and answers are recorded to find mistakes, so please leave out personal details.
        </p>
      )}
    </div>
  );
}
