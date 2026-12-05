/** Camera streams the app can play, and helpers for showing them safely. */

import type { FitMode } from "./fit";

export interface CameraStream {
  label: string;
  url: string;
  /** "avplay" (default) for HLS/HTTP URLs, "mse" for go2rtc ws://…/api/ws?src= URLs. */
  type?: "avplay" | "mse";
  lowLatency?: boolean;
  /** MSE only: ask for sound too (unless false; the TV needs AAC, not FLAC). */
  audio?: boolean;
  /** Picture fit for this playback only (play_stream `fit`); the saved fit is not touched. */
  fit?: FitMode;
  /** false: no LIVE badge, clock or remote hints until a key is pressed (play_stream `hud`). */
  hud?: boolean;
}

/** Keep only well-formed entries (anything else dropped, not the whole list). */
export function parseCameraList(raw: unknown): CameraStream[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw.filter(
    (item): item is CameraStream =>
      typeof item === "object" &&
      item !== null &&
      typeof (item as CameraStream).label === "string" &&
      typeof (item as CameraStream).url === "string",
  );
}

/**
 * Development streams from VITE_SPIKE_STREAMS (a JSON array of {label, url, type?});
 * anything malformed is dropped. Bundled builds have none: Home Assistant sends
 * the configured camera list (milestone 8, Configure → Cameras) and ad-hoc
 * `play_stream` calls send one more at launch.
 */
export function parseStreams(raw: string | undefined): CameraStream[] {
  if (!raw) {
    return [];
  }
  try {
    return parseCameraList(JSON.parse(raw));
  } catch {
    return [];
  }
}

/** Hide credentials before showing a URL on screen. */
export function redactUrl(url: string): string {
  return url.replace(/\/\/[^/@]*@/, "//***@");
}
