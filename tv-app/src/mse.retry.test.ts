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

describe("stream ending under the picture", () => {
  afterEach(() => vi.unstubAllGlobals());

  function closeSocket(): void {
    const socket = Socket.opened[0];
    (socket.onclose as (event: { code: number }) => void)({ code: 1006 });
  }

  it("reports a close after the picture showed", () => {
    const onEnded = vi.fn();
    const { video, callbacks, mse } = player();
    Object.assign(callbacks, { onEnded });
    mse.play("ws://ha/stream", false, false);
    video.dispatchEvent(new Event("playing"));
    closeSocket();
    expect(onEnded).toHaveBeenCalledTimes(1);
    expect(onEnded.mock.calls[0][0]).toContain("1006");
  });

  it("stays quiet before the first frame and after stop()", () => {
    const onEnded = vi.fn();
    const { video, callbacks, mse } = player();
    Object.assign(callbacks, { onEnded });
    mse.play("ws://ha/stream", false, false);
    closeSocket();
    expect(onEnded).not.toHaveBeenCalled();
    mse.play("ws://ha/stream", false, false);
    video.dispatchEvent(new Event("playing"));
    mse.stop();
    expect(Socket.opened[Socket.opened.length - 1].onclose).toBeNull();
  });
});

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
