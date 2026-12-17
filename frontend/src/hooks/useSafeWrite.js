// Save an interrupted note or pick for review. Reconnection can deliver
// the recovery copy but must never apply an old action on a new session.
import React from "react";
import api, { BOARD_ID } from "../api";

const RETRIES = 2;
const WRITE_OPTIONS = { timeout: 15000 };
const RETRY_MS = 250;
const LEGACY = "lmdOutbox";
const PREFIX = LEGACY + ":" + BOARD_ID + ":";

function remember(item) {
  try {
    localStorage.setItem(PREFIX + item.request_id, JSON.stringify(item));
    return true;
  } catch {
    return false; // A full device may still reach the server.
  }
}

function forget(item) {
  const key = PREFIX + item.request_id;
  try {
    if (localStorage.getItem(key) === JSON.stringify(item)) localStorage.removeItem(key);
  } catch {
    // A later replay of the same ID cannot create a second outbox entry.
  }
}

async function send(item) {
  try {
    const { status, data } = await api.post("/api/outbox/", item, WRITE_OPTIONS);
    if (status === 200 && data?.stored === true && data.request_id === item.request_id)
      forget(item);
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

// Release on completion, failure or tab close. Browsers without Web Locks
// still get server-side deduplication. Never rerun a failed action here.
async function withLock(key, work, skipBusy = false) {
  let entered = false;
  try {
    if (navigator.locks) {
      return await navigator.locks.request(key, { ifAvailable: skipBusy }, (lock) => {
        if (!lock) return;
        entered = true;
        return work();
      });
    }
  } catch (error) {
    if (entered) throw error;
  }
  return work();
}

async function replay(requiresZany) {
  try {
    await withLock(LEGACY, () => upgradeQueue(requiresZany));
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
    // Opening another tab can race with an ordinary save. Skip active writes
    // without blocking recovery of unrelated entries. A closed tab releases its lock.
    const recover = async () => {
      const item = JSON.parse(localStorage.getItem(key));
      if (item?.request_id && key === PREFIX + item.request_id) await send(item);
    };
    try {
      await withLock(key, recover, true);
    } catch {
      // Keep unreadable items for recovery.
    }
  }
}

export function useSafeWrite(notify, online, requiresZany) {
  React.useEffect(() => {
    if (online) replay(requiresZany);
  }, [online, requiresZany]);

  return React.useCallback(
    async (op, url, body) => {
      // These writes append history. Give one click one ID before the
      // first request, so retries after a lost response cannot append again.
      const append = url === "/api/notes/" || url === "/api/picked/";
      const id = body?.request_id ?? crypto.randomUUID();
      const payload = append ? { ...body, request_id: id } : body;
      const item = {
        request_id: id,
        requires_zany: requiresZany,
        op,
        payload,
        error: "Interrupted save. Check the board before reapplying.",
      };
      const local = append && remember(item);
      const submit = async () => {
        for (let attempt = 0; ; attempt++) {
          try {
            const reply = append
              ? await api.post(url, payload, WRITE_OPTIONS)
              : await api.post(url, payload);
            if (append) {
              if (
                reply.status !== 200 ||
                reply.data?.saved !== true ||
                reply.data.request_id !== id
              )
                throw new Error("Missing save receipt");
              forget(item);
            }
            return reply;
          } catch (e) {
            if (attempt >= RETRIES || e.response?.status === 409) {
              if (!append) item.error = e.message || "request failed";
              if (!local) remember(item);
              send(item);
              notify("error", "Not saved", op);
              throw e;
            }
            await new Promise((r) => setTimeout(r, RETRY_MS * (attempt + 1)));
          }
        }
      };
      return local ? withLock(PREFIX + id, submit) : submit();
    },
    [notify, requiresZany],
  );
}
