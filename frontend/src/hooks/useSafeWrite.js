// Every researcher input is saved through `safeWrite`, so nothing typed or
// clicked is ever lost silently. A write is tried, retried twice with a short
// backoff, and only then fails loud: the failed input stays in this
// browser until the server confirms it in the recovery outbox. A sticky
// red toast names the action. The error is rethrown, so the caller can set its
// optimistic UI back to what the server says.
import React from "react";
import api, { BOARD_ID } from "../api";

const RETRIES = 2;
const RETRY_MS = 250;
const LEGACY = "lmdOutbox";
const PREFIX = LEGACY + ":" + BOARD_ID + ":";

// One key per failed input. A second tab can resend it but cannot clear another edit.
async function send(item) {
  const key = PREFIX + item.request_id;
  const original = JSON.stringify(item);
  try {
    const { data } = await api.post("/api/outbox/", item);
    if (
      data?.stored === true &&
      data.request_id === item.request_id &&
      localStorage.getItem(key) === original
    )
      localStorage.removeItem(key);
  } catch {
    // The original copy stays here for the next connection.
  }
}

function upgradeQueue(requiresZany) {
  const raw = localStorage.getItem(LEGACY);
  if (!raw) return;
  const queue = JSON.parse(raw);
  if (!Array.isArray(queue) || !queue.every((item) => typeof item?.op === "string")) return;
  // Persist the IDs first. A crash while copying can safely repeat the same writes.
  const entries = queue.map((item) => ({
    ...item,
    request_id: item.request_id || crypto.randomUUID(),
    requires_zany: item.requires_zany ?? (requiresZany || undefined),
  }));
  const saved = JSON.stringify(entries);
  localStorage.setItem(LEGACY, saved);
  for (const item of entries) localStorage.setItem(PREFIX + item.request_id, JSON.stringify(item));
  if (localStorage.getItem(LEGACY) === saved) localStorage.removeItem(LEGACY);
}

async function replay(requiresZany) {
  try {
    if (navigator.locks) await navigator.locks.request(LEGACY, () => upgradeQueue(requiresZany));
    else upgradeQueue(requiresZany);
  } catch {
    // A malformed or full legacy queue must not block other pending writes.
  }
  let keys;
  try {
    keys = Object.keys(localStorage).filter((key) => key.startsWith(PREFIX));
  } catch {
    return;
  }
  for (const key of keys) {
    try {
      const item = JSON.parse(localStorage.getItem(key));
      if (item?.request_id && key === PREFIX + item.request_id) await send(item);
    } catch {
      // Keep unreadable items for recovery.
    }
  }
}

export function useSafeWrite(notify, online, requiresZany) {
  const failLoud = React.useCallback(
    (op, payload, err) => {
      const error = err?.message || "request failed";
      const item = {
        request_id: crypto.randomUUID(),
        requires_zany: requiresZany,
        op,
        payload,
        error,
      };
      try {
        localStorage.setItem(PREFIX + item.request_id, JSON.stringify(item));
      } catch {
        // Try the server even when this browser blocks storage.
      }
      send(item);
      notify("error", "Not saved", op);
    },
    [notify, requiresZany],
  );

  React.useEffect(() => {
    if (online) replay(requiresZany);
  }, [online, requiresZany]);

  // `op` names the action in the toast and the outbox; `body` is posted to `url`.
  return React.useCallback(
    async (op, url, body) => {
      for (let attempt = 0; ; attempt++) {
        try {
          return await api.post(url, body);
        } catch (e) {
          if (attempt >= RETRIES) {
            failLoud(op, body, e);
            throw e;
          }
          await new Promise((r) => setTimeout(r, RETRY_MS * (attempt + 1)));
        }
      }
    },
    [failLoud],
  );
}
