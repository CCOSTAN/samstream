"""One action that tests a camera's stream the way Samstream opens it.

Run it once and attach the log: it replaces a round of questions. No TV is
involved, so it separates a camera or ffmpeg problem from a TV problem.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

from homeassistant.components.camera import async_get_stream_source
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .stream_relay import (
    _FFMPEG,
    _INPUT_OPTIONS,
    PICTURE_SIZES,
    _ffmpeg_input,
    _ffmpeg_said,
    _input_args,
    _kill,
    _redact,
    _start_ffmpeg,
    camera_input_options,
    ffmpeg_args,
    mjpeg_args,
    transcode_args,
)

_LOGGER = logging.getLogger(__name__)

DEFAULT_SECONDS = 6
MAX_SECONDS = 20
_FRAMES = re.compile(r"frame=\s*(\d+)")
_READ = 65536


async def _read_run(args: list[str], seconds: float, marker: bytes) -> dict[str, Any]:
    """Run ffmpeg for `seconds` reading its output, counting `marker` parts."""
    started = time.monotonic()
    first: float | None = None
    parts = size = 0
    ended = "time limit"
    process = await _start_ffmpeg(args)
    stdout = process.stdout
    try:
        async with asyncio.timeout(seconds):
            while stdout is not None and (chunk := await stdout.read(_READ)):
                if first is None:
                    first = time.monotonic() - started
                parts += chunk.count(marker)
                size += len(chunk)
            ended = "ffmpeg stopped by itself"
    except TimeoutError:
        pass
    exit_code = process.returncode
    await _kill(process)
    await asyncio.sleep(0)
    return {
        "ended_by": ended,
        "ffmpeg_exit": exit_code,
        "seconds": round(time.monotonic() - started, 1),
        "parts": parts,
        "kilobytes": size // 1024,
        "first_after_s": None if first is None else round(first, 1),
        "ffmpeg_found": _redact(_ffmpeg_input(process)),
        "ffmpeg_said": _redact(_ffmpeg_said(process)) or "nothing",
    }


async def _plain_run(source: str, options: list[str], seconds: int) -> dict[str, Any]:
    """Decode the source and throw the picture away: frames per second it gives."""
    started = time.monotonic()
    args = [
        _FFMPEG, "-hide_banner", "-loglevel", "level+info",
        "-probesize", "500000", "-analyzeduration", "1000000",
        *options, "-i", source, "-an", "-t", str(seconds), "-f", "null", "-",
    ]  # fmt: skip
    process = await _start_ffmpeg(args)
    try:
        async with asyncio.timeout(seconds + 10):
            await process.wait()
    except TimeoutError:
        pass
    exit_code = process.returncode
    await _kill(process)
    await asyncio.sleep(0)
    tail = bytes(getattr(process, "samstream_tail", b"")).decode("utf-8", "replace")
    frames = _FRAMES.findall(tail)
    return {
        "ffmpeg_exit": exit_code,
        "seconds": round(time.monotonic() - started, 1),
        "frames_decoded": int(frames[-1]) if frames else 0,
        "ffmpeg_found": _redact(_ffmpeg_input(process)),
        "ffmpeg_said": _redact(_ffmpeg_said(process)) or "nothing",
    }


async def async_diagnose_camera(
    hass: HomeAssistant, camera: str, seconds: int = DEFAULT_SECONDS
) -> dict[str, Any]:
    """Run the whole battery against one camera and return (and log) the results."""
    try:
        source = await async_get_stream_source(hass, camera)
    except HomeAssistantError as err:
        raise ServiceValidationError(f"{camera} gave no stream: {err}") from err  # noqa: TRY003, EM102
    if not source:
        raise ServiceValidationError(f"{camera} has no stream source")  # noqa: TRY003, EM102
    options = camera_input_options(hass, camera)
    results: dict[str, Any] = {
        "camera": camera,
        "source": _redact(source),
        "camera_input_options": options,
        "seconds_per_test": seconds,
    }

    async def run(label: str, work: Any) -> None:
        try:
            results[label] = await work
        except Exception as err:  # noqa: BLE001 - a failing test is a result
            results[label] = {"error": f"{type(err).__name__}: {err}"}
        _LOGGER.info("diagnose_camera %s %s: %s", camera, label, results[label])

    saved = _INPUT_OPTIONS.get(source)
    if options:
        _INPUT_OPTIONS[source] = options
    else:
        _INPUT_OPTIONS.pop(source, None)
    try:
        size = PICTURE_SIZES["large"]
        await run(
            "1_corner_picture",
            _read_run(mjpeg_args(source, size), seconds, b"Content-length:"),
        )
        await run(
            "2_corner_same_source_again",
            _read_run(mjpeg_args(source, size), seconds, b"Content-length:"),
        )
        await run(
            "3_full_screen_copy", _read_run(ffmpeg_args(source), seconds, b"moof")
        )
        await run(
            "4_full_screen_reencoded",
            _read_run(transcode_args(source), seconds, b"moof"),
        )
        await run(
            "5_plain_decode_with_camera_options",
            _plain_run(source, [*_input_args(source)], seconds),
        )
        await run("6_plain_decode_without_options", _plain_run(source, [], seconds))
    finally:
        if saved is None:
            _INPUT_OPTIONS.pop(source, None)
        else:
            _INPUT_OPTIONS[source] = saved
    return results
