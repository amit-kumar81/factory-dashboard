import { useEffect, useState } from "react";
import { api } from "./api";

const POLL_MS = 30000;
const MIN_GAP_MS = 2000; // a burst of events causes at most one refresh per gap

/**
 * Calls refresh when the server says new events are stored. While that connection is
 * down, or if the server has no Redis, it calls refresh every 30 seconds instead.
 * Returns true while updates are live.
 */
export default function useLiveUpdates(refresh) {
  const [live, setLive] = useState(false);

  useEffect(() => {
    let waiting = null;
    let last = 0;
    let isLive = false;

    function refreshSoon() {
      if (waiting) return;
      waiting = setTimeout(() => {
        waiting = null;
        last = Date.now();
        refresh();
      }, Math.max(0, last + MIN_GAP_MS - Date.now()));
    }

    function mark(value) {
      isLive = value;
      setLive(value);
    }

    let source;
    function connect() {
      source = api.stream();
      source.addEventListener("ready", () => mark(true));
      source.addEventListener("changed", refreshSoon);
      source.onerror = () => mark(false);
    }
    connect();

    const timer = setInterval(() => {
      if (isLive) return;
      refresh();
      // Browsers retry a dropped connection, but give up for good after an error reply.
      if (source.readyState === EventSource.CLOSED) connect();
    }, POLL_MS);

    return () => {
      clearInterval(timer);
      clearTimeout(waiting);
      source.close();
    };
  }, [refresh]);

  return live;
}
