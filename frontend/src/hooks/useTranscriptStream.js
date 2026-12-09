import { useState, useRef, useCallback, useEffect } from "react";

const protocol = typeof window !== "undefined" && window.location.protocol === "https:" ? "wss:" : "ws:";
const WS_BASE =
  import.meta.env.VITE_WS_URL ??
  (typeof window !== "undefined"
    ? window.location.port === "5173"
      ? `${protocol}//${window.location.hostname}:8001`
      : `${protocol}//${window.location.host}`
    : "ws://localhost:8001");
const WS_URL = `${WS_BASE}/ws/stream`;

const MAX_RECONNECT_ATTEMPTS = 5;
const RECONNECT_DELAYS_MS = [1000, 2000, 4000, 8000, 15000];
const PING_INTERVAL_MS = 20000;
// After the quick attempts, keep trying at this pace for as long as the
// recording runs: a long outage must not end live captions for good.
const SLOW_RETRY_MS = 15000;
// Audio held while the live connection is down, sent when it comes back.
// 10 minutes of 16 kHz 16-bit mono. Anything older is still in the browser's
// full copy of the recording, which is uploaded and kept at Stop.
const MAX_QUEUED_BYTES = 16000 * 2 * 60 * 10;

function newTakeId() {
  const chars = "abcdefghijklmnopqrstuvwxyz0123456789";
  let id = "";
  for (let i = 0; i < 8; i++) id += chars[Math.floor(Math.random() * chars.length)];
  return id;
}

function toArrayBuffer(buffer) {
  if (buffer instanceof ArrayBuffer) return buffer;
  if (buffer instanceof Float32Array) {
    const int16 = new Int16Array(buffer.length);
    for (let i = 0; i < buffer.length; i++) {
      const s = Math.max(-1, Math.min(1, buffer[i]));
      int16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    return int16.buffer;
  }
  if (ArrayBuffer.isView(buffer)) {
    return buffer.buffer.slice(buffer.byteOffset, buffer.byteOffset + buffer.byteLength);
  }
  return buffer;
}

export default function useTranscriptStream() {
  const [transcript, setTranscript] = useState([]);
  const [partial, setPartial] = useState(null);
  const [isConnected, setIsConnected] = useState(false);
  const [wsFailed, setWsFailed] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);
  const [reconnectInfo, setReconnectInfo] = useState(null);

  const wsRef = useRef(null);
  const intentionalCloseRef = useRef(false);
  const sessionIdRef = useRef(null);
  const roleTypeRef = useRef("senior_doctor");
  const reconnectAttemptRef = useRef(0);
  const reconnectTimerRef = useRef(null);
  const pingTimerRef = useRef(null);
  const connSeqRef = useRef(0);
  // Index of the first line of the recording that is running now. Lines before
  // it belong to earlier recordings of this role and are never replaced.
  const takeBaseRef = useRef(null);
  // One id per recording (Start to Stop), sent again on every reconnect so the
  // server files the pieces of one recording together.
  const takeIdRef = useRef(null);
  const queueRef = useRef([]);
  const queuedBytesRef = useRef(0);

  const flushQueue = useCallback((ws) => {
    while (queueRef.current.length && ws.readyState === WebSocket.OPEN) {
      ws.send(queueRef.current.shift());
    }
    if (!queueRef.current.length) queuedBytesRef.current = 0;
  }, []);

  const clearQueue = useCallback(() => {
    queueRef.current = [];
    queuedBytesRef.current = 0;
  }, []);

  const clearTimers = useCallback(() => {
    clearTimeout(reconnectTimerRef.current);
    reconnectTimerRef.current = null;
    clearInterval(pingTimerRef.current);
    pingTimerRef.current = null;
  }, []);

  const resetError = useCallback(() => {
    setWsFailed(false);
    setErrorMessage(null);
  }, []);

  const setPaused = useCallback((paused) => {
    const ws = wsRef.current;
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: paused ? "pause" : "resume" }));
    }
  }, []);

  const ping = useCallback(() => {
    const ws = wsRef.current;
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "ping" }));
    }
  }, []);

  const openSocket = useCallback(
    (sessionId, type, isReconnect = false) => {
      clearTimers();
      if (wsRef.current) {
        const old = wsRef.current;
        wsRef.current = null;
        try {
          old.close();
        } catch {
          // ignore
        }
      }

      const seq = ++connSeqRef.current;
      const take = takeIdRef.current ? `&take=${takeIdRef.current}` : "";
      const url = `${WS_URL}/${sessionId}?type=${encodeURIComponent(type)}${take}`;
      const ws = new WebSocket(url);
      wsRef.current = ws;
      ws.binaryType = "arraybuffer";

      ws.onopen = () => {
        if (seq !== connSeqRef.current) return;
        reconnectAttemptRef.current = 0;
        setIsConnected(true);
        setWsFailed(false);
        setErrorMessage(null);
        setReconnectInfo(null);
        // Send what was said while the connection was down. The transcription
        // service catches up faster than real time.
        flushQueue(ws);
        pingTimerRef.current = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: "ping" }));
          }
        }, PING_INTERVAL_MS);
      };

      ws.onmessage = (event) => {
        if (seq !== connSeqRef.current) return;
        const data = JSON.parse(event.data);
        if (data.type === "token_debug") {
          const c = data.confidence;
          console.log(
            `%c${c == null ? "—" : c.toFixed(2)}`,
            `color:${c == null ? "#999" : c < 0.6 ? "#c00" : c < 0.8 ? "#c80" : "#080"};font-weight:bold`,
            data.word,
            data.stream === "tr" ? "[tr]" : ""
          );
          return;
        }
        if (data.type === "history") {
          // The server continues the role's saved transcript; show it as the base
          // and add this recording's lines after it.
          setTranscript(
            (data.lines || []).map((l) => ({
              original: l.original || "",
              translated: l.translated || "",
              speaker: l.speaker || null,
              translation_failed: Boolean(l.translation_failed),
            }))
          );
          if (!isReconnect || takeBaseRef.current == null) takeBaseRef.current = data.base ?? 0;
          return;
        }
        if (data.type === "transcript") {
          setReconnectInfo(null);
          setPartial(null);
          setTranscript((prev) => [
            ...prev,
            {
              original: data.original,
              translated: data.translated,
              speaker: data.speaker || null,
              translation_failed: Boolean(data.translation_failed),
            },
          ]);
        } else if (data.type === "partial") {
          setReconnectInfo(null);
          setPartial(data.original ? { original: data.original, translated: data.translated } : null);
        } else if (data.type === "reconnecting") {
          setReconnectInfo({ attempt: data.attempt, of: data.of });
        } else if (data.type === "connected") {
          setReconnectInfo(null);
          setWsFailed(false);
          setErrorMessage(null);
        } else if (data.type === "error") {
          console.log("Streaming error:", data.message);
          setReconnectInfo(null);
          setErrorMessage(data.message);
          setWsFailed(true);
        }
      };

      ws.onclose = () => {
        if (seq !== connSeqRef.current) return;
        clearInterval(pingTimerRef.current);
        pingTimerRef.current = null;
        setIsConnected(false);
        setPartial(null);

        if (intentionalCloseRef.current || !sessionIdRef.current) {
          setReconnectInfo(null);
          intentionalCloseRef.current = false;
          console.log("WebSocket disconnected");
          return;
        }

        const attempt = reconnectAttemptRef.current + 1;
        reconnectAttemptRef.current = attempt;
        let delay;
        if (attempt > MAX_RECONNECT_ATTEMPTS) {
          // Keep trying while the recording runs. Audio is held and sent on reconnect.
          delay = SLOW_RETRY_MS;
          setReconnectInfo(null);
          setWsFailed(true);   // the panel shows "offline, still retrying"
        } else {
          delay = RECONNECT_DELAYS_MS[Math.min(attempt - 1, RECONNECT_DELAYS_MS.length - 1)];
          setReconnectInfo({ attempt, of: MAX_RECONNECT_ATTEMPTS });
        }
        console.log(`WebSocket disconnected; reconnecting (attempt ${attempt}/${MAX_RECONNECT_ATTEMPTS}) in ${delay}ms`);
        reconnectTimerRef.current = setTimeout(() => {
          reconnectTimerRef.current = null;
          if (!intentionalCloseRef.current && sessionIdRef.current) {
            openSocket(sessionIdRef.current, roleTypeRef.current, true);
          }
        }, delay);
      };

      ws.onerror = () => {
        if (seq !== connSeqRef.current) return;
        setIsConnected(false);
        if (!isReconnect) {
          // Let onclose drive the reconnect backoff instead of failing immediately
        }
      };
    },
    [clearTimers, flushQueue]
  );

  const connect = useCallback(
    (sessionId, type = "senior_doctor") => {
      intentionalCloseRef.current = false;
      reconnectAttemptRef.current = 0;
      takeBaseRef.current = null;
      takeIdRef.current = newTakeId();
      clearQueue();
      sessionIdRef.current = sessionId;
      roleTypeRef.current = type;
      openSocket(sessionId, type, false);
    },
    [openSocket, clearQueue]
  );

  const sendAudio = useCallback((buffer) => {
    if (!buffer) return;
    const ws = wsRef.current;
    if (ws?.readyState === WebSocket.OPEN) {
      if (queueRef.current.length) flushQueue(ws);
      ws.send(toArrayBuffer(buffer));
      return;
    }
    // Connection down mid-recording: hold the audio for the reconnect.
    if (!sessionIdRef.current || intentionalCloseRef.current) return;
    const chunk = toArrayBuffer(buffer);
    queueRef.current.push(chunk);
    queuedBytesRef.current += chunk.byteLength;
    while (queuedBytesRef.current > MAX_QUEUED_BYTES && queueRef.current.length > 1) {
      queuedBytesRef.current -= queueRef.current.shift().byteLength;
    }
  }, [flushQueue]);

  const disconnect = useCallback(() => {
    intentionalCloseRef.current = true;
    sessionIdRef.current = null;
    reconnectAttemptRef.current = 0;
    clearTimers();
    connSeqRef.current += 1;
    clearQueue();
    if (wsRef.current) {
      try {
        wsRef.current.close();
      } catch {
        // ignore
      }
      wsRef.current = null;
    }
    setIsConnected(false);
    setPartial(null);
    setReconnectInfo(null);
  }, [clearTimers, clearQueue]);

  useEffect(() => () => disconnect(), [disconnect]);

  const getTakeBase = useCallback(() => takeBaseRef.current, []);
  const getTakeId = useCallback(() => takeIdRef.current, []);

  return { getTakeBase, getTakeId, transcript, setTranscript, partial, isConnected, wsFailed, errorMessage, reconnectInfo, ping, setPaused, resetError, connect, sendAudio, disconnect };
}
