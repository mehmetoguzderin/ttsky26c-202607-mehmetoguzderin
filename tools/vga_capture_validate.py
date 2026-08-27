#!/usr/bin/env python3
"""Headless macOS validator for the Tiny Tapeout VGA capture chain."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Sequence

try:
    import numpy as np
except Exception as exc:  # pragma: no cover - exercised only on dependency failure
    np = None  # type: ignore[assignment]
    NUMPY_IMPORT_ERROR = str(exc)
else:
    NUMPY_IMPORT_ERROR = None


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "build" / "vga-capture-validation"
DEFAULT_PROJECT = ROOT / "src" / "project.v"
DEFAULT_GENERATED = ROOT / "src" / "generated.v"
DEFAULT_BITSTREAM = ROOT / "build" / "generated" / "fpga" / "tt_um_ttsky26c_vga_qspi.bin"
PREFERRED_DEVICE_WORDS = ("elecom", "usb video", "video capture", "hdmi capture", "uvc", "capture")
EXCLUDED_DEVICE_WORDS = (
    "facetime",
    "continuity camera",
    "iphone",
    "desk view",
    "screen capture",
    "obs virtual camera",
)
REQUIRED_CHECKS = (
    "non_dark_stream",
    "active_region_detected",
    "active_area_size",
    "plausible_geometry",
    "rgb_dynamic_range",
    "cyan_orientation",
    "magenta_orientation",
    "continuous_signal",
    "moving_wave_liveness",
    "no_large_resync_flashes",
)


class SetupError(RuntimeError):
    """A dependency, device, argument, permission, or capture setup failure."""


def size_value(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"([1-9][0-9]*)x([1-9][0-9]*)", text.strip(), re.IGNORECASE)
    if not match:
        raise argparse.ArgumentTypeError("expected WIDTHxHEIGHT with positive integers")
    return int(match.group(1)), int(match.group(2))


def positive_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected a number") from exc
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("expected a finite value greater than zero")
    return value


def positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected an integer") from exc
    if value <= 0:
        raise argparse.ArgumentTypeError("expected an integer greater than zero")
    return value


def nonnegative_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected an integer") from exc
    if value < 0:
        raise argparse.ArgumentTypeError("expected a non-negative integer")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", default="ffmpeg", metavar="PATH")
    parser.add_argument("--list-devices", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    device = parser.add_mutually_exclusive_group()
    device.add_argument("--device-index", type=nonnegative_int, metavar="INTEGER")
    device.add_argument("--device-name", metavar="STRING")
    device.add_argument("--device-id", metavar="STRING")
    parser.add_argument("--input-fps", type=positive_float, metavar="VALUE")
    parser.add_argument("--input-size", type=size_value, metavar="WIDTHxHEIGHT")
    parser.add_argument(
        "--normalized-size", type=size_value, default=(960, 540), metavar="WIDTHxHEIGHT"
    )
    parser.add_argument("--output-fps", type=positive_float, default=10.0, metavar="FLOAT")
    parser.add_argument("--frames", type=positive_int, default=60, metavar="INTEGER")
    parser.add_argument("--timeout", type=positive_float, default=30.0, metavar="FLOAT")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, metavar="PATH")
    parser.add_argument("--project", type=Path, default=DEFAULT_PROJECT, metavar="PATH")
    parser.add_argument("--generated", type=Path, default=DEFAULT_GENERATED, metavar="PATH")
    parser.add_argument("--bitstream", type=Path, default=DEFAULT_BITSTREAM, metavar="PATH")
    parser.add_argument("--keep-raw", action="store_true")
    return parser


def require_numpy() -> None:
    if np is None:
        detail = f": {NUMPY_IMPORT_ERROR}" if NUMPY_IMPORT_ERROR else ""
        raise SetupError(f"NumPy is required{detail}")


def resolve_ffmpeg(requested: str) -> str:
    candidate = shutil.which(requested)
    if candidate is None and (os.sep in requested or (os.altsep and os.altsep in requested)):
        path = Path(requested).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            candidate = str(path.resolve())
    if candidate is None:
        raise SetupError(f"FFmpeg executable not found: {requested}")
    return candidate


def ffmpeg_version(ffmpeg: str | None) -> str | None:
    if ffmpeg is None:
        return None
    try:
        result = subprocess.run(
            [ffmpeg, "-version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    first_line = result.stdout.splitlines()[0].strip() if result.stdout else ""
    return first_line or None


def host_versions(ffmpeg: str | None) -> dict[str, Any]:
    return {
        "python": platform.python_version(),
        "python_full": sys.version.replace("\n", " "),
        "numpy": getattr(np, "__version__", None),
        "ffmpeg": ffmpeg_version(ffmpeg),
        "platform": platform.platform(),
    }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def file_identity(path: Path) -> dict[str, Any]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        return {
            "path": str(resolved),
            "exists": False,
            "bytes": None,
            "sha256": None,
        }
    return {
        "path": str(resolved),
        "exists": True,
        "bytes": resolved.stat().st_size,
        "sha256": sha256_file(resolved),
    }


def artifact_identities(args: argparse.Namespace) -> dict[str, dict[str, Any]]:
    return {
        "project": file_identity(args.project),
        "generated": file_identity(args.generated),
        "bitstream": file_identity(args.bitstream),
    }


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_ppm(path: Path, image: Any) -> None:
    array = np.asarray(image, dtype=np.uint8)
    if array.ndim != 3 or array.shape[2] != 3:
        raise ValueError("PPM image must have shape HEIGHTxWIDTHx3")
    height, width, _ = array.shape
    with path.open("wb") as stream:
        stream.write(f"P6\n{width} {height}\n255\n".encode("ascii"))
        stream.write(np.ascontiguousarray(array).tobytes())


def parse_avfoundation_devices(stderr: str) -> list[dict[str, Any]]:
    devices: list[dict[str, Any]] = []
    in_video_section = False
    for line in stderr.splitlines():
        lower = line.casefold()
        if "avfoundation video devices" in lower:
            in_video_section = True
            continue
        if "avfoundation audio devices" in lower:
            in_video_section = False
            continue
        if not in_video_section:
            continue
        match = re.search(r"\]\s*\[([0-9]+)\]\s+(.+?)\s*$", line)
        if match:
            devices.append({"index": int(match.group(1)), "name": match.group(2), "id": None})
    return devices


def camera_profile_entries(node: Any) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    if isinstance(node, list):
        for item in node:
            entries.extend(camera_profile_entries(item))
    elif isinstance(node, dict):
        name = node.get("_name")
        unique_id = None
        for key, value in node.items():
            folded = key.casefold().replace("_", "-")
            is_unique_id = "unique" in folded and "id" in folded
            is_serial = folded in {"serial-num", "serial-number", "serial"}
            if (is_unique_id or is_serial) and isinstance(value, (str, int)):
                unique_id = str(value)
                break
        if isinstance(name, str) and unique_id:
            entries.append({"name": name, "id": unique_id})
        for value in node.values():
            entries.extend(camera_profile_entries(value))
    return entries


def normalized_name(value: str) -> str:
    return "".join(character for character in value.casefold() if character.isalnum())


def enrich_device_ids(devices: list[dict[str, Any]]) -> None:
    profiler = shutil.which("system_profiler")
    if profiler is None:
        return
    try:
        result = subprocess.run(
            [profiler, "SPCameraDataType", "SPUSBDataType", "-json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=20,
            check=False,
        )
        if result.returncode != 0:
            return
        profiles = camera_profile_entries(json.loads(result.stdout))
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return
    for device in devices:
        device_name = normalized_name(device["name"])
        matches = [
            profile
            for profile in profiles
            if normalized_name(profile["name"]) == device_name
            or normalized_name(profile["name"]) in device_name
            or device_name in normalized_name(profile["name"])
        ]
        if len(matches) == 1:
            device["id"] = matches[0]["id"]


def enumerate_devices(ffmpeg: str, timeout: float) -> tuple[list[dict[str, Any]], str, int]:
    command = [
        ffmpeg,
        "-hide_banner",
        "-f",
        "avfoundation",
        "-list_devices",
        "true",
        "-i",
        "",
    ]
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        raise SetupError(f"FFmpeg device enumeration timed out after {timeout:g} seconds\n{stderr}")
    except OSError as exc:
        raise SetupError(f"could not run FFmpeg device enumeration: {exc}") from exc
    devices = parse_avfoundation_devices(result.stderr)
    enrich_device_ids(devices)
    return devices, result.stderr, result.returncode


def list_devices(args: argparse.Namespace) -> int:
    ffmpeg = resolve_ffmpeg(args.ffmpeg)
    devices, stderr, returncode = enumerate_devices(ffmpeg, args.timeout)
    payload = {
        "backend": "avfoundation",
        "ffmpeg": ffmpeg,
        "ffmpeg_version": ffmpeg_version(ffmpeg),
        "ffmpeg_exit_status": returncode,
        "video_devices": devices,
        "ffmpeg_stderr": stderr,
    }
    print(json.dumps(payload, indent=2, sort_keys=True))
    if not devices:
        print("No AVFoundation video devices were discovered.", file=sys.stderr)
        return 2
    return 0


def preferred_device(devices: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    eligible = [
        item
        for item in devices
        if not any(word in item["name"].casefold() for word in EXCLUDED_DEVICE_WORDS)
    ]
    if not eligible:
        return None

    def score(item: dict[str, Any]) -> tuple[int, int, int]:
        folded = item["name"].casefold()
        matches = [index for index, word in enumerate(PREFERRED_DEVICE_WORDS) if word in folded]
        preference = len(PREFERRED_DEVICE_WORDS) - min(matches) if matches else 0
        stable = 1 if item.get("id") else 0
        return preference, stable, -int(item["index"])

    return max(eligible, key=score)


def select_device(
    args: argparse.Namespace, ffmpeg: str
) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    devices: list[dict[str, Any]] = []
    try:
        devices, _, _ = enumerate_devices(ffmpeg, min(args.timeout, 20.0))
    except SetupError:
        if args.device_index is None and args.device_name is None and args.device_id is None:
            raise

    selected: dict[str, Any] | None = None
    selector: str
    selector_kind: str
    if args.device_index is not None:
        selector = str(args.device_index)
        selector_kind = "index"
        selected = next((item for item in devices if item["index"] == args.device_index), None)
    elif args.device_name is not None:
        selector = args.device_name
        selector_kind = "name"
        selected = next((item for item in devices if item["name"] == args.device_name), None)
    elif args.device_id is not None:
        selected = next((item for item in devices if item.get("id") == args.device_id), None)
        if selected is None:
            raise SetupError(f"AVFoundation device ID was not found: {args.device_id}")
        selector = str(selected["index"])
        selector_kind = "id"
    else:
        selected = preferred_device(devices)
        if selected is None:
            raise SetupError("no eligible AVFoundation video device was discovered")
        selector = str(selected["index"])
        selector_kind = "automatic-index"

    identity = {
        "backend": "avfoundation",
        "selector_kind": selector_kind,
        "selector": selector,
        "index": selected.get("index") if selected else args.device_index,
        "name": selected.get("name") if selected else args.device_name,
        "id": selected.get("id") if selected else args.device_id,
    }
    return selector, identity, devices


def format_number(value: float) -> str:
    return f"{value:.12g}"


def ffmpeg_capture_command(
    ffmpeg: str, args: argparse.Namespace, selector: str, raw_path: Path
) -> list[str]:
    width, height = args.normalized_size
    command = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-thread_queue_size", "512"]
    if args.input_fps is not None:
        command.extend(["-framerate", format_number(args.input_fps)])
    if args.input_size is not None:
        command.extend(["-video_size", f"{args.input_size[0]}x{args.input_size[1]}"])
    command.extend(["-f", "avfoundation", "-i", f"{selector}:none", "-an", "-sn", "-dn"])
    filters = (
        "showinfo,"
        f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=bicubic,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
        f"fps={format_number(args.output_fps)}"
    )
    command.extend(
        [
            "-vf",
            filters,
            "-pix_fmt",
            "rgb24",
            "-frames:v",
            str(args.frames),
            "-f",
            "rawvideo",
            str(raw_path),
        ]
    )
    return command


def run_capture(command: Sequence[str], timeout: float) -> tuple[int, str, float, bool]:
    start = time.monotonic()
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
    except OSError as exc:
        raise SetupError(f"could not start FFmpeg: {exc}") from exc
    timed_out = False
    try:
        _, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        process.kill()
        _, stderr = process.communicate()
    elapsed = time.monotonic() - start
    return process.returncode, stderr or "", elapsed, timed_out


def estimated_input_fps(stderr: str) -> float | None:
    showinfo_samples: list[tuple[int, float]] = []
    for line in stderr.splitlines():
        if "showinfo" not in line:
            continue
        match = re.search(r"\bn:\s*([0-9]+).*?\bpts_time:\s*(-?[0-9]+(?:\.[0-9]+)?)", line)
        if match:
            showinfo_samples.append((int(match.group(1)), float(match.group(2))))
    if len(showinfo_samples) >= 2:
        first_number, first_time = showinfo_samples[0]
        last_number, last_time = showinfo_samples[-1]
        if last_number > first_number and last_time > first_time:
            return (last_number - first_number) / (last_time - first_time)
    for line in stderr.splitlines():
        if "Stream #" not in line or "Video:" not in line:
            continue
        match = re.search(r"(?:,|\s)([0-9]+(?:\.[0-9]+)?)\s+fps(?:,|\s)", line)
        if match:
            return float(match.group(1))
    return None


def negotiated_input(stderr: str) -> dict[str, Any]:
    result: dict[str, Any] = {
        "width": None,
        "height": None,
        "pixel_format": None,
        "estimated_fps": estimated_input_fps(stderr),
    }
    for line in stderr.splitlines():
        if "Stream #" not in line or "Video:" not in line:
            continue
        match = re.search(r"\b([1-9][0-9]{1,4})x([1-9][0-9]{1,4})\b", line)
        if match:
            result["width"] = int(match.group(1))
            result["height"] = int(match.group(2))
            prefix = line[: match.start()].rstrip(" ,")
            fields = [field.strip() for field in prefix.split(",")]
            if fields:
                result["pixel_format"] = fields[-1].split()[0]
            break
    return result


def longest_run(mask: Any) -> tuple[int, int] | None:
    best_start = 0
    best_end = 0
    start: int | None = None
    for index, value in enumerate(np.asarray(mask, dtype=bool).tolist() + [False]):
        if value and start is None:
            start = index
        elif not value and start is not None:
            if index - start > best_end - best_start:
                best_start, best_end = start, index
            start = None
    return (best_start, best_end) if best_end > best_start else None


def bounds_dict(x0: int, y0: int, x1: int, y1: int) -> dict[str, int]:
    return {
        "x0": x0,
        "y0": y0,
        "x1": x1,
        "y1": y1,
        "width": x1 - x0,
        "height": y1 - y0,
    }


def patch_bounds(
    active: dict[str, int], x_fraction: float, y_fraction: float
) -> dict[str, Any]:
    width = active["width"]
    height = active["height"]
    patch_width = max(1, int(round(width * 0.16)))
    patch_height = max(1, int(round(height * 0.16)))
    center_x = active["x0"] + x_fraction * width
    center_y = active["y0"] + y_fraction * height
    x0 = int(round(center_x - patch_width / 2.0))
    y0 = int(round(center_y - patch_height / 2.0))
    x0 = min(max(x0, active["x0"]), active["x1"] - patch_width)
    y0 = min(max(y0, active["y0"]), active["y1"] - patch_height)
    result: dict[str, Any] = bounds_dict(x0, y0, x0 + patch_width, y0 + patch_height)
    result["center_normalized"] = [x_fraction, y_fraction]
    return result


def check_result(passed: bool, measured: dict[str, Any], requirement: str) -> dict[str, Any]:
    return {"pass": bool(passed), "measured": measured, "requirement": requirement}


def initial_checks() -> dict[str, dict[str, Any]]:
    return {
        "non_dark_stream": check_result(False, {}, "maximum median-image RGB channel >= 64"),
        "active_region_detected": check_result(
            False, {}, "non-collapsed longest bright-count runs after edge trimming"
        ),
        "active_area_size": check_result(
            False, {}, "active width >= 35% and active height >= 45% of normalized frame"
        ),
        "plausible_geometry": check_result(False, {}, "active aspect ratio in [1.10, 1.95]"),
        "rgb_dynamic_range": check_result(
            False, {}, "white minus black >= 45 in every RGB channel"
        ),
        "cyan_orientation": check_result(
            False, {}, "normalized cyan R <= 0.48 and G/B >= 0.52"
        ),
        "magenta_orientation": check_result(
            False, {}, "normalized magenta R/B >= 0.52 and G <= 0.48"
        ),
        "continuous_signal": check_result(
            False, {}, "white-patch mean >= 80 in at least 90% of settled frames"
        ),
        "moving_wave_liveness": check_result(
            False,
            {},
            "changed-pixel fraction >= 0.0005 in >= 2 and >= 10% of adjacent settled pairs",
        ),
        "no_large_resync_flashes": check_result(
            False, {}, "95th percentile adjacent changed-pixel fraction <= 0.20"
        ),
    }


def analyze_frames(frames: Any, output_fps: float) -> tuple[dict[str, Any], Any]:
    require_numpy()
    array = np.asarray(frames)
    if array.ndim != 4 or array.shape[-1] != 3 or array.shape[0] == 0:
        raise SetupError("captured frames must have shape FRAMESxHEIGHTxWIDTHx3")
    if array.dtype != np.uint8:
        array = np.clip(array, 0, 255).astype(np.uint8)

    frame_count, frame_height, frame_width, _ = array.shape
    one_second = max(1, int(round(output_fps)))
    ignored = one_second if frame_count >= one_second + 3 else 0
    settled = array[ignored:]
    median_image = np.rint(np.median(settled, axis=0)).astype(np.uint8)
    checks = initial_checks()
    maximum_channel = int(median_image.max())
    checks["non_dark_stream"] = check_result(
        maximum_channel >= 64,
        {"maximum_rgb_channel": maximum_channel, "bright_pixel_threshold": 64},
        "maximum median-image RGB channel >= 64",
    )

    bright = median_image.max(axis=2) >= 64
    column_counts = bright.sum(axis=0)
    row_counts = bright.sum(axis=1)
    max_column_count = int(column_counts.max()) if column_counts.size else 0
    max_row_count = int(row_counts.max()) if row_counts.size else 0
    column_threshold = max(4, int(math.ceil(0.22 * max_column_count)))
    row_threshold = max(4, int(math.ceil(0.22 * max_row_count)))
    x_run = longest_run(column_counts >= column_threshold) if max_column_count else None
    y_run = longest_run(row_counts >= row_threshold) if max_row_count else None
    detection: dict[str, Any] = {
        "bright_rgb_threshold": 64,
        "column_count_max": max_column_count,
        "row_count_max": max_row_count,
        "column_count_threshold": column_threshold,
        "row_count_threshold": row_threshold,
        "raw_bounds": None,
        "edge_trim_fraction": 0.005,
    }
    active: dict[str, int] | None = None
    if x_run is not None and y_run is not None:
        raw_x0, raw_x1 = x_run
        raw_y0, raw_y1 = y_run
        detection["raw_bounds"] = bounds_dict(raw_x0, raw_y0, raw_x1, raw_y1)
        x_trim = max(1, int(round((raw_x1 - raw_x0) * 0.005)))
        y_trim = max(1, int(round((raw_y1 - raw_y0) * 0.005)))
        x0, x1 = raw_x0 + x_trim, raw_x1 - x_trim
        y0, y1 = raw_y0 + y_trim, raw_y1 - y_trim
        if x1 - x0 >= 16 and y1 - y0 >= 16:
            active = bounds_dict(x0, y0, x1, y1)
            detection["trim_pixels"] = {"x": x_trim, "y": y_trim}

    checks["active_region_detected"] = check_result(
        active is not None,
        detection,
        "non-collapsed longest bright-count runs after edge trimming",
    )
    analysis: dict[str, Any] = {
        "pass": False,
        "checks": checks,
        "active_image_bounds": active,
        "patches": {},
        "frame_counts": {
            "captured": frame_count,
            "ignored_for_settling": ignored,
            "settled": int(settled.shape[0]),
        },
        "motion": {
            "downsample": 3,
            "changed_channel_threshold": 24,
            "motion_fraction_threshold": 0.0005,
            "fractions": [],
        },
    }
    if active is None:
        return analysis, median_image

    active_width_fraction = active["width"] / frame_width
    active_height_fraction = active["height"] / frame_height
    aspect_ratio = active["width"] / active["height"]
    checks["active_area_size"] = check_result(
        active_width_fraction >= 0.35 and active_height_fraction >= 0.45,
        {
            "active_width": active["width"],
            "active_height": active["height"],
            "frame_width": frame_width,
            "frame_height": frame_height,
            "width_fraction": active_width_fraction,
            "height_fraction": active_height_fraction,
            "minimum_width_fraction": 0.35,
            "minimum_height_fraction": 0.45,
        },
        "active width >= 35% and active height >= 45% of normalized frame",
    )
    checks["plausible_geometry"] = check_result(
        1.10 <= aspect_ratio <= 1.95,
        {"aspect_ratio": aspect_ratio, "minimum": 1.10, "maximum": 1.95},
        "active aspect ratio in [1.10, 1.95]",
    )

    positions = {
        "white": (0.25, 0.25),
        "cyan": (0.75, 0.25),
        "magenta": (0.25, 0.75),
        "black": (0.75, 0.75),
    }
    patches: dict[str, dict[str, Any]] = {}
    patch_values: dict[str, Any] = {}
    for name, position in positions.items():
        bounds = patch_bounds(active, *position)
        sample = median_image[bounds["y0"] : bounds["y1"], bounds["x0"] : bounds["x1"]]
        median_rgb = np.median(sample, axis=(0, 1)).astype(float)
        bounds["median_rgb"] = median_rgb.tolist()
        patches[name] = bounds
        patch_values[name] = median_rgb
    analysis["patches"] = patches

    dynamic_range = patch_values["white"] - patch_values["black"]
    dynamic_pass = bool(np.all(dynamic_range >= 45.0))
    checks["rgb_dynamic_range"] = check_result(
        dynamic_pass,
        {
            "white_rgb": patch_values["white"].tolist(),
            "black_rgb": patch_values["black"].tolist(),
            "white_minus_black_rgb": dynamic_range.tolist(),
            "minimum_each_channel": 45.0,
        },
        "white minus black >= 45 in every RGB channel",
    )
    safe_dynamic = np.where(np.abs(dynamic_range) >= 1.0, dynamic_range, 1.0)
    normalized_cyan = (patch_values["cyan"] - patch_values["black"]) / safe_dynamic
    normalized_magenta = (patch_values["magenta"] - patch_values["black"]) / safe_dynamic
    cyan_pass = bool(
        dynamic_pass
        and normalized_cyan[0] <= 0.48
        and normalized_cyan[1] >= 0.52
        and normalized_cyan[2] >= 0.52
    )
    magenta_pass = bool(
        dynamic_pass
        and normalized_magenta[0] >= 0.52
        and normalized_magenta[1] <= 0.48
        and normalized_magenta[2] >= 0.52
    )
    checks["cyan_orientation"] = check_result(
        cyan_pass,
        {
            "cyan_rgb": patch_values["cyan"].tolist(),
            "normalized_rgb": normalized_cyan.tolist(),
            "maximum_red": 0.48,
            "minimum_green_blue": 0.52,
        },
        "normalized cyan R <= 0.48 and G/B >= 0.52",
    )
    checks["magenta_orientation"] = check_result(
        magenta_pass,
        {
            "magenta_rgb": patch_values["magenta"].tolist(),
            "normalized_rgb": normalized_magenta.tolist(),
            "minimum_red_blue": 0.52,
            "maximum_green": 0.48,
        },
        "normalized magenta R/B >= 0.52 and G <= 0.48",
    )

    white_bounds = patches["white"]
    white_means = settled[
        :,
        white_bounds["y0"] : white_bounds["y1"],
        white_bounds["x0"] : white_bounds["x1"],
        :,
    ].mean(axis=(1, 2, 3))
    continuous_frames = int(np.count_nonzero(white_means >= 80.0))
    continuous_fraction = continuous_frames / int(settled.shape[0])
    checks["continuous_signal"] = check_result(
        continuous_fraction >= 0.90,
        {
            "white_patch_means": white_means.tolist(),
            "passing_frames": continuous_frames,
            "settled_frames": int(settled.shape[0]),
            "passing_fraction": continuous_fraction,
            "minimum_patch_mean": 80.0,
            "minimum_passing_fraction": 0.90,
        },
        "white-patch mean >= 80 in at least 90% of settled frames",
    )

    inset_x = max(1, int(round(active["width"] * 0.05)))
    inset_y = max(1, int(round(active["height"] * 0.05)))
    motion_x0, motion_x1 = active["x0"] + inset_x, active["x1"] - inset_x
    motion_y0, motion_y1 = active["y0"] + inset_y, active["y1"] - inset_y
    sampled = settled[:, motion_y0:motion_y1:3, motion_x0:motion_x1:3, :].astype(np.int16)
    fractions: list[float] = []
    if sampled.shape[0] >= 2 and sampled.shape[1] and sampled.shape[2]:
        differences = np.abs(np.diff(sampled, axis=0)).max(axis=3)
        fractions = (differences >= 24).mean(axis=(1, 2)).astype(float).tolist()
    pair_count = len(fractions)
    motion_pair_count = sum(fraction >= 0.0005 for fraction in fractions)
    required_motion_pairs = max(2, int(math.ceil(pair_count * 0.10)))
    motion_pass = pair_count > 0 and motion_pair_count >= required_motion_pairs
    percentile_95 = float(np.percentile(fractions, 95)) if fractions else None
    relock_pass = percentile_95 is not None and percentile_95 <= 0.20
    analysis["motion"] = {
        "bounds": bounds_dict(motion_x0, motion_y0, motion_x1, motion_y1),
        "downsample": 3,
        "sampled_width": int(sampled.shape[2]),
        "sampled_height": int(sampled.shape[1]),
        "changed_channel_threshold": 24,
        "motion_fraction_threshold": 0.0005,
        "fractions": fractions,
        "pair_count": pair_count,
        "motion_pair_count": motion_pair_count,
        "required_motion_pair_count": required_motion_pairs,
        "percentile_95": percentile_95,
    }
    checks["moving_wave_liveness"] = check_result(
        motion_pass,
        {
            "pair_count": pair_count,
            "motion_pair_count": motion_pair_count,
            "required_motion_pair_count": required_motion_pairs,
            "required_minimum_pairs": 2,
            "required_minimum_pair_fraction": 0.10,
            "changed_pixel_fractions": fractions,
            "motion_fraction_threshold": 0.0005,
        },
        "changed-pixel fraction >= 0.0005 in >= 2 and >= 10% of adjacent settled pairs",
    )
    checks["no_large_resync_flashes"] = check_result(
        relock_pass,
        {"changed_pixel_fraction_percentile_95": percentile_95, "maximum": 0.20},
        "95th percentile adjacent changed-pixel fraction <= 0.20",
    )
    analysis["pass"] = all(checks[name]["pass"] for name in REQUIRED_CHECKS)
    return analysis, median_image


def draw_rectangle(image: Any, bounds: dict[str, Any], color: tuple[int, int, int]) -> None:
    height, width, _ = image.shape
    x0 = min(max(int(bounds["x0"]), 0), width - 1)
    x1 = min(max(int(bounds["x1"]) - 1, 0), width - 1)
    y0 = min(max(int(bounds["y0"]), 0), height - 1)
    y1 = min(max(int(bounds["y1"]) - 1, 0), height - 1)
    thickness = 2
    image[y0 : min(y0 + thickness, height), x0 : x1 + 1] = color
    image[max(y1 - thickness + 1, 0) : y1 + 1, x0 : x1 + 1] = color
    image[y0 : y1 + 1, x0 : min(x0 + thickness, width)] = color
    image[y0 : y1 + 1, max(x1 - thickness + 1, 0) : x1 + 1] = color


def diagnostic_images(output: Path, frames: Any, median_image: Any, analysis: dict[str, Any]) -> None:
    write_ppm(output / "first.ppm", frames[0])
    write_ppm(output / "median.ppm", median_image)
    write_ppm(output / "last.ppm", frames[-1])
    annotated = median_image.copy()
    active = analysis.get("active_image_bounds")
    if active is not None:
        draw_rectangle(annotated, active, (255, 255, 0))
    colors = {
        "white": (255, 0, 0),
        "cyan": (255, 128, 0),
        "magenta": (0, 255, 0),
        "black": (0, 128, 255),
    }
    for name, bounds in analysis.get("patches", {}).items():
        draw_rectangle(annotated, bounds, colors[name])
    write_ppm(output / "annotated.ppm", annotated)


def base_report(
    args: argparse.Namespace,
    mode: str,
    ffmpeg: str | None,
    artifacts: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "mode": mode,
        "pass": False,
        "result": "FAIL",
        "normalization": {
            "width": args.normalized_size[0],
            "height": args.normalized_size[1],
            "pixel_format": "rgb24",
            "preserve_aspect_ratio": True,
            "pad_color": "black",
        },
        "capture_request": {
            "input_width": args.input_size[0] if args.input_size else None,
            "input_height": args.input_size[1] if args.input_size else None,
            "input_fps": args.input_fps,
            "output_fps": args.output_fps,
            "frame_count": args.frames,
            "timeout_seconds": args.timeout,
        },
        "negotiated_input": {
            "width": None,
            "height": None,
            "pixel_format": None,
            "estimated_fps": None,
        },
        "cadence": {
            "requested_input_fps": args.input_fps,
            "requested_output_fps": args.output_fps,
            "estimated_uvc_fps": None,
            "observed_normalized_output_fps": None,
        },
        "versions": host_versions(ffmpeg),
        "capture_device": {},
        "artifacts": artifacts,
    }


def synthetic_frames(width: int, height: int, count: int) -> Any:
    require_numpy()
    active_height = height
    active_width = min(width, int(round(active_height * 4.0 / 3.0)))
    if active_width > width:
        active_width = width
        active_height = int(round(active_width * 3.0 / 4.0))
    x0 = (width - active_width) // 2
    y0 = (height - active_height) // 2
    x1, y1 = x0 + active_width, y0 + active_height
    mid_x, mid_y = x0 + active_width // 2, y0 + active_height // 2
    rng = np.random.default_rng(0x25175000)
    gain = rng.uniform(0.96, 1.04, size=3)
    offset = rng.uniform(1.0, 5.0, size=3)
    result = np.empty((count, height, width, 3), dtype=np.uint8)
    for frame_index in range(count):
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        frame[y0:mid_y, x0:mid_x] = (235, 235, 235)
        frame[y0:mid_y, mid_x:x1] = (15, 220, 225)
        frame[mid_y:y1, x0:mid_x] = (225, 15, 220)
        frame[mid_y:y1, mid_x:x1] = (8, 8, 8)
        x_coordinates = np.arange(x0, x1)
        phase = frame_index * 0.37
        wave_y = mid_y + np.rint(
            active_height * 0.09 * np.sin((x_coordinates - x0) * 6.0 * math.pi / active_width + phase)
        ).astype(int)
        for delta in range(-3, 4):
            rows = np.clip(wave_y + delta, y0, y1 - 1)
            frame[rows, x_coordinates] = np.bitwise_xor(
                frame[rows, x_coordinates], np.array((73, 149, 211), dtype=np.uint8)
            )
        noise = rng.normal(0.0, 1.5, size=frame.shape)
        adjusted = frame.astype(np.float32) * gain + offset + noise
        result[frame_index] = np.clip(np.rint(adjusted), 0, 255).astype(np.uint8)
    return result


def self_test(args: argparse.Namespace) -> int:
    require_numpy()
    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which(args.ffmpeg)
    artifacts = artifact_identities(args)
    frames = synthetic_frames(args.normalized_size[0], args.normalized_size[1], args.frames)
    analysis, median_image = analyze_frames(frames, args.output_fps)
    diagnostic_images(output, frames, median_image, analysis)
    (output / "ffmpeg.log").write_text(
        "Deterministic self-test: synthetic frames; FFmpeg capture was not invoked.\n",
        encoding="utf-8",
    )
    report = base_report(args, "self-test", ffmpeg, artifacts)
    report.update(analysis)
    report["result"] = "PASS" if analysis["pass"] else "FAIL"
    report["capture_device"] = {
        "backend": "synthetic",
        "name": "deterministic centered 4:3 VGA fixture",
        "seed": "0x25175000",
    }
    report["cadence"] = {
        "requested_input_fps": None,
        "requested_output_fps": args.output_fps,
        "estimated_uvc_fps": None,
        "observed_normalized_output_fps": args.output_fps,
        "synthetic": True,
    }
    write_json(output / "report.json", report)
    print(json.dumps({"pass": analysis["pass"], "report": str(output / "report.json")}))
    return 0 if analysis["pass"] else 1


def remove_raw_unless_kept(raw_path: Path, keep_raw: bool) -> None:
    if not keep_raw:
        try:
            raw_path.unlink()
        except FileNotFoundError:
            pass


def capture(args: argparse.Namespace) -> int:
    require_numpy()
    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    (output / "ffmpeg.log").write_text("", encoding="utf-8")
    ffmpeg = resolve_ffmpeg(args.ffmpeg)
    artifacts = artifact_identities(args)
    write_json(output / "report.json", base_report(args, "capture", ffmpeg, artifacts))
    missing = [name for name, identity in artifacts.items() if not identity["exists"]]
    if missing:
        raise SetupError("missing design artifact(s): " + ", ".join(missing))
    empty = [name for name, identity in artifacts.items() if identity["bytes"] == 0]
    if empty:
        raise SetupError("empty design artifact(s): " + ", ".join(empty))

    selector, identity, discovered = select_device(args, ffmpeg)
    raw_path = output / "frames.rgb"
    command = ffmpeg_capture_command(ffmpeg, args, selector, raw_path)
    returncode, stderr, elapsed, timed_out = run_capture(command, args.timeout)
    (output / "ffmpeg.log").write_text(stderr, encoding="utf-8")
    report = base_report(args, "capture", ffmpeg, artifacts)
    report["capture_device"] = identity
    report["capture_device"]["discovered_video_devices"] = discovered
    report["ffmpeg_command"] = list(command)
    report["ffmpeg_exit_status"] = returncode
    report["capture_elapsed_seconds"] = elapsed
    report["cadence"]["estimated_uvc_fps"] = estimated_input_fps(stderr)
    report["negotiated_input"] = negotiated_input(stderr)
    if timed_out:
        report["setup_error"] = f"FFmpeg timed out after {args.timeout:g} seconds"
        write_json(output / "report.json", report)
        remove_raw_unless_kept(raw_path, args.keep_raw)
        raise SetupError(report["setup_error"])
    if returncode != 0:
        report["setup_error"] = f"FFmpeg exited with status {returncode}"
        write_json(output / "report.json", report)
        remove_raw_unless_kept(raw_path, args.keep_raw)
        raise SetupError(report["setup_error"])
    if "configuration of video device failed, falling back to default" in stderr.casefold():
        report["setup_error"] = "AVFoundation rejected the requested input mode and fell back to default"
        write_json(output / "report.json", report)
        remove_raw_unless_kept(raw_path, args.keep_raw)
        raise SetupError(report["setup_error"])

    width, height = args.normalized_size
    frame_bytes = width * height * 3
    raw_bytes = raw_path.stat().st_size if raw_path.is_file() else 0
    expected_bytes = frame_bytes * args.frames
    if raw_bytes == 0 or raw_bytes % frame_bytes != 0 or raw_bytes != expected_bytes:
        report["setup_error"] = (
            f"empty or partial raw output: got {raw_bytes} bytes, expected {expected_bytes} "
            f"({args.frames} complete frames of {frame_bytes} bytes)"
        )
        report["raw_output"] = {
            "path": str(raw_path),
            "bytes": raw_bytes,
            "expected_bytes": expected_bytes,
            "frame_bytes": frame_bytes,
        }
        write_json(output / "report.json", report)
        remove_raw_unless_kept(raw_path, args.keep_raw)
        raise SetupError(report["setup_error"])

    frames = np.fromfile(raw_path, dtype=np.uint8).reshape(args.frames, height, width, 3)
    analysis, median_image = analyze_frames(frames, args.output_fps)
    diagnostic_images(output, frames, median_image, analysis)
    report.update(analysis)
    report["result"] = "PASS" if analysis["pass"] else "FAIL"
    report["raw_output"] = {
        "path": str(raw_path) if args.keep_raw else None,
        "bytes": raw_bytes,
        "expected_bytes": expected_bytes,
        "frame_bytes": frame_bytes,
        "kept": args.keep_raw,
    }
    report["cadence"] = {
        "requested_input_fps": args.input_fps,
        "requested_output_fps": args.output_fps,
        "estimated_uvc_fps": estimated_input_fps(stderr),
        "observed_normalized_output_fps": args.frames / elapsed if elapsed > 0 else None,
    }
    write_json(output / "report.json", report)
    remove_raw_unless_kept(raw_path, args.keep_raw)
    print(json.dumps({"pass": analysis["pass"], "report": str(output / "report.json")}))
    return 0 if analysis["pass"] else 1


def write_setup_failure(args: argparse.Namespace, message: str) -> None:
    if args.list_devices:
        return
    try:
        output = args.output.expanduser().resolve()
        output.mkdir(parents=True, exist_ok=True)
        report_path = output / "report.json"
        report: dict[str, Any]
        try:
            existing = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = None
        if isinstance(existing, dict) and existing.get("setup_error") == message:
            report = existing
        else:
            ffmpeg = shutil.which(args.ffmpeg)
            report = base_report(
                args,
                "self-test" if args.self_test else "capture",
                ffmpeg,
                artifact_identities(args),
            )
        report["pass"] = False
        report["result"] = "FAIL"
        report["setup_error"] = message
        write_json(report_path, report)
        log_path = output / "ffmpeg.log"
        if not log_path.exists() or log_path.stat().st_size == 0:
            log_path.write_text(message + "\n", encoding="utf-8")
    except OSError:
        pass


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list_devices and args.self_test:
        parser.error("--list-devices and --self-test are mutually exclusive modes")
    try:
        if args.list_devices:
            return list_devices(args)
        if args.self_test:
            return self_test(args)
        return capture(args)
    except SetupError as exc:
        message = str(exc)
        write_setup_failure(args, message)
        print(f"vga_capture_validate.py: {message}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        message = f"setup failure: {exc}"
        write_setup_failure(args, message)
        print(f"vga_capture_validate.py: {message}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
