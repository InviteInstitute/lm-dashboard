import { renderHook, waitFor } from "@testing-library/react";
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
  api.post.mockResolvedValueOnce({ data: { stored: true, request_id: sent.request_id } });
  mount();
  await waitFor(() => expect(localStorage.getItem(queued)).toBeNull());
  expect(api.post).toHaveBeenLastCalledWith("/api/outbox/", sent);
});

it.each([
  { stored: false, request_id: "example" },
  { stored: true },
  { stored: true, request_id: "other" },
])("keeps an unconfirmed input after %j", async (data) => {
  localStorage.setItem(key, JSON.stringify(item));
  api.post.mockResolvedValue({ data });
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
    return { data: { stored: true, request_id: "example" } };
  });
  mount();
  await waitFor(() => expect(api.post).toHaveBeenCalledTimes(1));
  expect(JSON.parse(localStorage.getItem(key)).op).toEqual("replacement");
  expect(localStorage.getItem("lmdOutbox:active:broken")).toBe("{");
  expect(localStorage.getItem("lmdOutbox:other:example")).toEqual(JSON.stringify(item));
});
