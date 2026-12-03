import { useState, useRef, useCallback } from "react";

const protocol = typeof window !== "undefined" && window.location.protocol === "https:" ? "wss:" : "ws:";
const WS_BASE =
  import.meta.env.VITE_WS_URL ??
  (typeof window !== "undefined"
    ? window.location.port === "5173"
      ? `${protocol}//${window.location.hostname}:8001`
      : `${protocol}//${window.location.host}`
    : "ws://localhost:8001");
const WS_URL = `${WS_BASE}/ws/stream`;

export default function useTranscriptStream() {
  const [transcript, setTranscript] = useState([]);
  const [partial, setPartial] = useState(null);
  const [isConnected, setIsConnected] = useState(false);
  const [wsFailed, setWsFailed] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);
  const [reconnectInfo, setReconnectInfo] = useState(null);
  const wsRef = useRef(null);
  const intentionalCloseRef = useRef(false);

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

  const connect = useCallback((sessionId, type = "senior_doctor") => {
    intentionalCloseRef.current = false;
    const url = `${WS_URL}/${sessionId}?type=${encodeURIComponent(type)}`;
    const ws = new WebSocket(url);
    wsRef.current = ws;
    ws.binaryType = "arraybuffer";

    ws.onopen = () => {
      setIsConnected(true);
      setWsFailed(false);
      setErrorMessage(null);
      setReconnectInfo(null);
    };

    ws.onmessage = (event) => {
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
      if (data.type === "transcript") {
        setReconnectInfo(null);
        setPartial(null);
        setTranscript((prev) => [
          ...prev,
          { original: data.original, translated: data.translated, speaker: data.speaker || null },
        ]);
      }
      if (data.type === "partial") {
        setReconnectInfo(null);
        setPartial(data.original ? { original: data.original, translated: data.translated } : null);
      }
      if (data.type === "reconnecting") {
        setReconnectInfo({ attempt: data.attempt, of: data.of });
      }
      if (data.type === "connected") {
        setReconnectInfo(null);
        setWsFailed(false);
        setErrorMessage(null);
      }
      if (data.type === "error") {
        console.log("Streaming error:", data.message);
        setReconnectInfo(null);
        setErrorMessage(data.message);
        setWsFailed(true);
      }
    };

    ws.onclose = () => {
      setIsConnected(false);
      setPartial(null);
      setReconnectInfo(null);
      if (!intentionalCloseRef.current) {
        setWsFailed(true);
      }
      intentionalCloseRef.current = false;
      console.log("WebSocket disconnected");
    };

    ws.onerror = () => {
      setIsConnected(false);
      setWsFailed(true);
    };
  }, []);

  const sendAudio = useCallback((buffer) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      if (!buffer) return;
      if (buffer instanceof ArrayBuffer) {
        wsRef.current.send(buffer);
      } else if (buffer instanceof Int16Array) {
        wsRef.current.send(buffer.buffer);
      } else if (buffer instanceof Float32Array) {
        const int16 = new Int16Array(buffer.length);
        for (let i = 0; i < buffer.length; i++) {
          const s = Math.max(-1, Math.min(1, buffer[i]));
          int16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
        }
        wsRef.current.send(int16.buffer);
      } else if (ArrayBuffer.isView(buffer)) {
        wsRef.current.send(buffer.buffer);
      } else {
        wsRef.current.send(buffer);
      }
    }
  }, []);

  const disconnect = useCallback(() => {
    intentionalCloseRef.current = true;
    wsRef.current?.close();
  }, []);

  return { transcript, setTranscript, partial, isConnected, wsFailed, errorMessage, reconnectInfo, ping, setPaused, resetError, connect, sendAudio, disconnect };
}