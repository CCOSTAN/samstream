import { afterEach, describe, expect, it, vi } from "vitest";
import { MsePlayer } from "./mse";

class Socket {
  static opened: Socket[] = [];
  onopen: (() => void) | null = null;
  onmessage: unknown = null;
  onerror: unknown = null;
  onclose: unknown = null;
  binaryType = "";
  constructor() {
    Socket.opened.push(this);
  }
  send(): void {}
  close(): void {}
}

function player() {
  Socket.opened = [];
  vi.stubGlobal("WebSocket", Socket);
  const video = document.createElement("video");
  const callbacks = { onStatus: vi.fn(), onFirstFrame: vi.fn(), onError: vi.fn() };
  const mse = new MsePlayer(video, callbacks);
  const fail = () => {
    Object.defineProperty(video, "error", { configurable: true, value: { code: 3, message: "decode" } });
    video.dispatchEvent(new Event("error"));
  };
  return { video, callbacks, mse, fail };
}

describe("camera sound", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("opens again without sound, once, when the TV cannot play it", () => {
    const { video, mse, fail } = player();
    mse.play("ws://ha/stream", false, true);
    expect(video.muted).toBe(false);
    fail();
    expect(Socket.opened).toHaveLength(2);
    expect(video.muted).toBe(true);
    fail();
    expect(Socket.opened).toHaveLength(2);
    mse.stop();
  });

  it("keeps the stream once the picture has shown", () => {
    const { video, callbacks, mse, fail } = player();
    mse.play("ws://ha/stream", false, true);
    video.dispatchEvent(new Event("playing"));
    fail();
    expect(callbacks.onFirstFrame).toHaveBeenCalledTimes(1);
    expect(Socket.opened).toHaveLength(1);
    mse.stop();
  });
});
