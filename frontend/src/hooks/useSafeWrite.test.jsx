import { renderHook, waitFor } from "@testing-library/react";
import fc from "fast-check";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import api from "../api";
import { useSafeWrite } from "./useSafeWrite";

vi.mock("../api", () => ({ BOARD_ID: "active", default: { post: vi.fn() } }));

const item = { request_id: "example", op: "synthetic", payload: { text: "original" } };
const key = "lmdOutbox:active:example";
const mount = () => renderHook(() => useSafeWrite(vi.fn(), true, true));

beforeEach(() => {
  const store = {};
  Object.defineProperties(store, {
    getItem: { value: (k) => store[k] ?? null },
    setItem: {
      value: (k, v) => {
        store[k] = String(v);
      },
    },
    removeItem: {
      value: (k) => {
        delete store[k];
      },
    },
  });
  vi.stubGlobal("localStorage", store);
  api.post.mockReset();
});
afterEach(() => vi.unstubAllGlobals());

it("keeps a failed input across a closed tab until the server echoes its receipt", async () => {
  localStorage.setItem("lmdOutbox", JSON.stringify([{ op: item.op, payload: item.payload }]));
  api.post.mockImplementationOnce(() => new Promise(() => {}));
  const first = mount();
  await waitFor(() => expect(api.post).toHaveBeenCalledTimes(1));
  const sent = api.post.mock.calls[0][1];
  expect(sent.requires_zany).toBe(true);
  const queued = "lmdOutbox:active:" + sent.request_id;
  first.unmount();
  expect(JSON.parse(localStorage.getItem(queued))).toEqual(sent);
  api.post.mockResolvedValueOnce({
    status: 200,
    data: { stored: true, request_id: sent.request_id },
  });
  mount();
  await waitFor(() => expect(localStorage.getItem(queued)).toBeNull());
  expect(api.post).toHaveBeenLastCalledWith("/api/outbox/", sent, { timeout: 15000 });
});

it.each([
  { stored: false, request_id: "example" },
  { stored: true },
  { stored: true, request_id: "other" },
])("keeps an unconfirmed input after %j", async (data) => {
  localStorage.setItem(key, JSON.stringify(item));
  api.post.mockResolvedValue({ status: 200, data });
  mount();
  await waitFor(() => expect(api.post).toHaveBeenCalledTimes(1));
  expect(JSON.parse(localStorage.getItem(key))).toEqual(item);
});

it("ignores other boards, preserves malformed entries and cannot clear a replacement", async () => {
  localStorage.setItem("lmdOutbox:other:example", JSON.stringify(item));
  localStorage.setItem("lmdOutbox:active:broken", "{");
  localStorage.setItem(key, JSON.stringify(item));
  api.post.mockImplementation(async () => {
    localStorage.setItem(key, JSON.stringify({ ...item, op: "replacement" }));
    return { status: 200, data: { stored: true, request_id: "example" } };
  });
  mount();
  await waitFor(() => expect(api.post).toHaveBeenCalledTimes(1));
  expect(JSON.parse(localStorage.getItem(key)).op).toEqual("replacement");
  expect(localStorage.getItem("lmdOutbox:active:broken")).toBe("{");
  expect(localStorage.getItem("lmdOutbox:other:example")).toEqual(JSON.stringify(item));
});

it("keeps a single request through retry, wrong receipts and lost replies", async () => {
  const reply = fc.constantFrom("confirmed", "offline", "wrong", "empty", "pending", "wrong-kind");
  vi.useFakeTimers();
  try {
    await fc.assert(
      fc.asyncProperty(
        fc.constantFrom("/api/notes/", "/api/picked/"),
        fc.tuple(reply, reply, reply),
        reply,
        fc.boolean(),
        async (url, attempts, recovery, replace) => {
          const notify = vi.fn();
          const hook = renderHook(() => useSafeWrite(notify, false, true));
          const calls = [];
          const payload = url === "/api/notes/" ? { text: "synthetic" } : { picked: true };
          const id = crypto.randomUUID();
          const storage = "lmdOutbox:active:" + id;
          const queued = { ...payload, request_id: id };
          const replacement = JSON.stringify({ ...item, request_id: id, op: "later input" });
          api.post.mockImplementation(async (endpoint, body) => {
            const state = JSON.parse(localStorage.getItem(storage));
            const outcome = endpoint === url ? attempts[calls.length] : recovery;
            calls.push({ endpoint, body, state });
            if (replace && calls.length === 1) localStorage.setItem(storage, replacement);
            if (outcome === "offline") throw new Error("offline");
            if (outcome === "empty") return { data: {} };
            const primary = endpoint === url;
            const saved = outcome === "wrong-kind" ? !primary : primary;
            return {
              status: outcome === "pending" ? 202 : 200,
              data: {
                [saved ? "saved" : "stored"]: true,
                request_id: outcome === "wrong" ? "unrelated" : id,
              },
            };
          });
          try {
            const writing = hook.result.current("test", url, queued).then(
              () => true,
              () => false,
            );
            await vi.advanceTimersByTimeAsync(1000);
            const success = attempts.includes("confirmed");
            expect(await writing).toBe(success);
            const count = success ? attempts.indexOf("confirmed") + 1 : 3;
            expect(calls).toHaveLength(count + Number(!success));
            expect(calls[0].state).toMatchObject({
              request_id: id,
              requires_zany: true,
              payload: queued,
            });
            for (const call of calls.slice(0, count)) {
              expect(call.endpoint).toBe(url);
              expect(call.body).toEqual(queued);
            }
            if (!success) {
              expect(calls.at(-1).endpoint).toBe("/api/outbox/");
              expect(calls.at(-1).body).toEqual(calls[0].state);
            }
            const confirmed = success || recovery === "confirmed";
            expect(localStorage.getItem(storage)).toBe(
              replace ? replacement : confirmed ? null : JSON.stringify(calls[0].state),
            );
          } finally {
            localStorage.removeItem(storage);
            hook.unmount();
          }
        },
      ),
      { numRuns: 40 },
    );
  } finally {
    vi.useRealTimers();
  }
});

it("continues a save when the browser refuses Web Locks", async () => {
  const request = vi.fn().mockRejectedValue(new DOMException("denied", "SecurityError"));
  vi.stubGlobal("navigator", { locks: { request } });
  const hook = renderHook(() => useSafeWrite(vi.fn(), false, false));
  api.post.mockImplementation(async (_, payload) => ({
    status: 200,
    data: { saved: true, request_id: payload.request_id },
  }));
  await hook.result.current("note", "/api/notes/", { text: "synthetic" });
  expect(request).toHaveBeenCalledTimes(1);
  expect(api.post).toHaveBeenCalledTimes(1);
  expect(Object.keys(localStorage)).toEqual([]);
});

it("never repeats a conflicting write after leaving the lock", async () => {
  const request = vi.fn(async (_, options, work) => work({}));
  vi.stubGlobal("navigator", { locks: { request } });
  const notify = vi.fn();
  const hook = renderHook(() => useSafeWrite(notify, false, true));
  const conflict = { response: { status: 409 } };
  api.post.mockRejectedValue(conflict);
  await expect(hook.result.current("note", "/api/notes/", item.payload)).rejects.toBe(conflict);
  expect(request).toHaveBeenCalledTimes(1);
  expect(api.post.mock.calls.map(([url]) => url)).toEqual(["/api/notes/", "/api/outbox/"]);
  expect(notify).toHaveBeenCalledTimes(1);
  expect(Object.keys(localStorage)).toHaveLength(1);
});
