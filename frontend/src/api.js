// Shared axios instance for every call to the read API. Import this rather than
// hitting the server directly so the base URL and headers stay in one place.
import axios from "axios";

// Same-origin by default. In dev the base is relative and Vite proxies /api to
// :8000 (see vite.config.js); the prod build sets VITE_API_URL='' and FastAPI
// serves both the SPA and /api on one host (behind nginx). `??` not `||` so an
// empty string is honored as "relative" rather than falling back to a host.
export const API_URL = import.meta.env.VITE_API_URL ?? "";

// A stable per-browser id, persisted in localStorage. It decides which isolated
// board this browser lands on: it's sent on every request (X-Board-Id header, and
// as ?board_id= on the SSE stream, which can't carry headers), and the server maps
// it to a workspace. A fresh browser gets a fresh board. The API itself is gated
// by Cloudflare Turnstile rather than a login -- see TurnstileGate.jsx.
export function boardId() {
  let id = localStorage.getItem("lm_board_id");
  if (!id) {
    id = window.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    localStorage.setItem("lm_board_id", id);
  }
  return id;
}

export const BOARD_ID = boardId();

const api = axios.create({
  baseURL: API_URL,
  // withCredentials sends the ts_verified cookie the Turnstile gate sets, on
  // same-origin XHR (and cross-origin in dev via the proxy).
  withCredentials: true,
  headers: {
    "Content-Type": "application/json",
    "X-Board-Id": BOARD_ID, // per-browser board isolation
  },
});

// The server's TurnstileGateMiddleware 403s any /api/* call from a browser
// that hasn't solved the widget yet. Surface that as a DOM event so
// TurnstileGate.jsx (mounted once, above everything else) can show the
// challenge -- every caller of `api` gets this for free instead of each
// needing its own 403 handling.
api.interceptors.response.use(
  (r) => r,
  async (err) => {
    // Export asks for a Blob. An expired login still comes back as a JSON error.
    const response = err.response;
    if (response?.status === 403 && response.data instanceof Blob) {
      try {
        response.data = JSON.parse(await response.data.text());
      } catch {
        // Preserve the original error if a proxy sent a non-JSON response.
      }
    }
    if (err.response?.status === 403 && err.response?.data?.error === "turnstile_required") {
      window.dispatchEvent(new CustomEvent("turnstile:required"));
    }
    // A board on a ZANY study whose unlock ran out: the dashboard asks for the research login.
    if (err.response?.status === 403 && err.response?.data?.detail === "zany_locked") {
      window.dispatchEvent(new CustomEvent("zany:locked"));
    }
    return Promise.reject(err);
  },
);

export default api;
