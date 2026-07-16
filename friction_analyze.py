"""Analyze rubbing/friction audio into pulse-driven focus-motion parameters.

This script is independent from AudioAUTD and intentionally skips AudioSep.
It uses librosa to extract framewise loudness, onset strength, tempo, and
spectral descriptors, then writes a compact JSON timeline for the friction
focus controller.

Current mapping:
    - loudness controls intensity and endpoint distance.
    - each detected friction onset toggles the focus direction.
    - no path jitter is generated.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np


EPSILON = 1e-12


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Analyze a friction/rubbing WAV file into AUTD focus-motion parameters.",
    )
    parser.add_argument("--wav", required=True, help="Input WAV file.")
    parser.add_argument("--output", default="", help="Output JSON path.")
    parser.add_argument("--plot", action="store_true", help="Also write a PNG summary plot.")
    parser.add_argument("--plot-output", default="", help="Output PNG path.")
    parser.add_argument("--sr", type=int, default=22_050, help="Analysis sample rate.")
    parser.add_argument("--frame-ms", type=float, default=15.0, help="Feature frame size.")
    parser.add_argument("--hop-ms", type=float, default=5.0, help="Feature hop size.")
    parser.add_argument("--floor-db", type=float, default=-55.0, help="Amplitude normalization floor.")
    parser.add_argument("--ceiling-db", type=float, default=-12.0, help="Amplitude normalization ceiling.")
    parser.add_argument("--min-cycle-hz", type=float, default=0.25, help="Slowest diagnostic pulse rate.")
    parser.add_argument("--max-cycle-hz", type=float, default=40.0, help="Fastest diagnostic pulse rate.")
    parser.add_argument("--default-cycle-hz", type=float, default=2.0 / 3.0, help="Fallback diagnostic pulse rate.")
    parser.add_argument("--min-length-mm", type=float, default=30.0, help="Shortest stroke length.")
    parser.add_argument("--max-length-mm", type=float, default=90.0, help="Longest stroke length.")
    parser.add_argument("--max-jitter-mm", type=float, default=0.0, help="Deprecated; path jitter is disabled.")
    parser.add_argument(
        "--onset-divisor",
        type=float,
        default=2.0,
        help="Deprecated compatibility option. Onsets now toggle direction directly.",
    )
    parser.add_argument(
        "--onset-threshold",
        type=float,
        default=0.08,
        help="Peak-picking threshold on normalized high-passed loudness pulses.",
    )
    parser.add_argument(
        "--min-onset-gap-ms",
        type=float,
        default=25.0,
        help="Minimum gap between friction pulses.",
    )
    parser.add_argument(
        "--adaptive-low-amp-gap-ms",
        type=float,
        default=180.0,
        help="Minimum pulse gap used when loudness is weak.",
    )
    parser.add_argument(
        "--adaptive-high-amp-gap-ms",
        type=float,
        default=25.0,
        help="Minimum pulse gap used when loudness is strong.",
    )
    parser.add_argument(
        "--adaptive-amplitude-pivot",
        type=float,
        default=0.50,
        help="Loudness value above which the high-frequency pulse gap is used.",
    )
    parser.add_argument(
        "--adaptive-low-amplitude",
        type=float,
        default=0.36,
        help="Loudness value at/below which the low-amplitude pulse gap is fully applied.",
    )
    parser.add_argument(
        "--adaptive-gap-power",
        type=float,
        default=1.1,
        help="Curve shape for loudness-dependent pulse thinning.",
    )
    parser.add_argument(
        "--adaptive-threshold-slope",
        type=float,
        default=0.14,
        help="Maximum threshold increase applied when loudness is weak.",
    )
    return parser.parse_args()


def clamp(value: np.ndarray | float, low: float, high: float) -> np.ndarray | float:
    return np.minimum(high, np.maximum(low, value))


def normalize_db(db: np.ndarray, floor_db: float, ceiling_db: float) -> np.ndarray:
    span = max(1e-6, ceiling_db - floor_db)
    return clamp((db - floor_db) / span, 0.0, 1.0)


def min_max_normalize(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=np.float32)
    if len(values) == 0:
        return values
    lo = float(np.min(values))
    hi = float(np.max(values))
    if hi - lo < 1e-9:
        return np.zeros_like(values)
    return (values - lo) / (hi - lo)


def smooth(values: np.ndarray, window: int) -> np.ndarray:
    if window <= 1 or len(values) == 0:
        return values
    kernel = np.ones(window, dtype=np.float32) / window
    return np.convolve(values, kernel, mode="same")


def robust_normalize(values: np.ndarray, low_percentile: float = 1.0, high_percentile: float = 99.0) -> np.ndarray:
    values = np.asarray(values, dtype=np.float32)
    if len(values) == 0:
        return values
    lo = float(np.percentile(values, low_percentile))
    hi = float(np.percentile(values, high_percentile))
    if hi - lo < 1e-9:
        return np.zeros_like(values)
    return np.clip((values - lo) / (hi - lo), 0.0, 1.0)


def detect_onset_peaks(
    pulse_norm: np.ndarray,
    loudness: np.ndarray,
    frame_times: np.ndarray,
    hop_length: int,
    sample_rate: int,
    min_onset_gap_ms: float,
    onset_threshold: float,
    adaptive_low_amp_gap_ms: float,
    adaptive_high_amp_gap_ms: float,
    adaptive_amplitude_pivot: float,
    adaptive_low_amplitude: float,
    adaptive_gap_power: float,
    adaptive_threshold_slope: float,
) -> np.ndarray:
    """Detect the friction pulses that trigger focus direction changes.

    High-frequency friction often appears as fast loudness-envelope ripples
    rather than sparse onset-strength peaks, so this function receives a
    high-passed loudness pulse curve.
    """

    try:
        import librosa
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("librosa is required. Install it with: pip install librosa") from exc

    if len(pulse_norm) == 0:
        return np.asarray([], dtype=int)

    gap_frames = max(1, int(round((max(1.0, min_onset_gap_ms) / 1000.0) * sample_rate / hop_length)))
    raw_peaks = librosa.util.peak_pick(
        pulse_norm,
        pre_max=1,
        post_max=1,
        pre_avg=2,
        post_avg=2,
        delta=max(0.01, float(onset_threshold)),
        wait=gap_frames,
    )
    raw_peaks = np.asarray([int(p) for p in raw_peaks if 0 <= int(p) < len(pulse_norm)], dtype=int)
    if len(raw_peaks) == 0:
        return raw_peaks

    pivot = float(adaptive_amplitude_pivot)
    low_amplitude = min(pivot - 1e-6, float(adaptive_low_amplitude))
    adaptive_span = max(1e-6, pivot - low_amplitude)
    high_gap = max(1.0, float(adaptive_high_amp_gap_ms))
    low_gap = max(high_gap, float(adaptive_low_amp_gap_ms))
    power = max(0.1, float(adaptive_gap_power))
    threshold_slope = max(0.0, float(adaptive_threshold_slope))
    base_threshold = max(0.01, float(onset_threshold))

    kept: list[int] = []
    last_time = -1e9
    for peak in raw_peaks:
        amp = float(loudness[peak]) if peak < len(loudness) else 0.0
        weak_weight = np.clip((pivot - amp) / adaptive_span, 0.0, 1.0) ** power
        local_threshold = base_threshold + weak_weight * threshold_slope
        if float(pulse_norm[peak]) < local_threshold:
            continue

        adaptive_gap_ms = high_gap + weak_weight * (low_gap - high_gap)
        time_s = float(frame_times[peak]) if peak < len(frame_times) else peak * hop_length / sample_rate
        if time_s - last_time >= adaptive_gap_ms / 1000.0:
            kept.append(peak)
            last_time = time_s

    return np.asarray(kept, dtype=int)


def estimate_pulse_rate_curve(
    peaks: np.ndarray,
    frame_times: np.ndarray,
    frame_count: int,
    min_cycle_hz: float,
    max_cycle_hz: float,
    default_cycle_hz: float,
) -> np.ndarray:
    """Estimate a diagnostic pulse-rate curve from onset intervals.

    This is no longer used to drive the focus path; it is kept as a readable
    diagnostic field in the JSON and figures.
    """

    cycle = np.full(frame_count, default_cycle_hz, dtype=np.float32)
    if frame_count == 0 or len(peaks) < 2:
        return cycle

    peak_times = frame_times[peaks]
    pulse_hz = 1.0 / np.maximum(np.diff(peak_times), 1e-6)
    mid_times = (peak_times[:-1] + peak_times[1:]) / 2.0
    interpolated = np.interp(
        frame_times,
        mid_times,
        pulse_hz,
        left=float(pulse_hz[0]),
        right=float(pulse_hz[-1]),
    )
    return np.asarray(clamp(smooth(interpolated, 5), min_cycle_hz, max_cycle_hz), dtype=np.float32)


def build_event_driven_stroke(
    frame_times: np.ndarray,
    peaks: np.ndarray,
    length_mm: np.ndarray,
) -> dict[str, np.ndarray]:
    """Build endpoint-to-endpoint motion where every onset reverses direction.

    The focus starts at the negative endpoint. The first detected onset starts a
    movement toward the positive endpoint; the second onset starts the return
    movement; and so on.
    """

    n = len(frame_times)
    onset_event = np.zeros(n, dtype=np.float32)
    stroke_index = np.zeros(n, dtype=np.int32)
    stroke_direction = np.ones(n, dtype=np.float32)
    stroke_position_unit = -np.ones(n, dtype=np.float32)
    stroke_target_unit = -np.ones(n, dtype=np.float32)

    if n == 0:
        return {
            "onset_event": onset_event,
            "stroke_index": stroke_index,
            "stroke_direction": stroke_direction,
            "stroke_position_unit": stroke_position_unit,
            "stroke_target_unit": stroke_target_unit,
            "focus_x_mm": np.asarray([], dtype=np.float32),
            "left_endpoint_x_mm": np.asarray([], dtype=np.float32),
            "right_endpoint_x_mm": np.asarray([], dtype=np.float32),
        }

    left_endpoint_x_mm = -0.5 * length_mm
    right_endpoint_x_mm = 0.5 * length_mm

    peaks = np.asarray([int(p) for p in peaks if 0 <= int(p) < n], dtype=int)
    if len(peaks) == 0:
        focus_x_mm = stroke_position_unit * 0.5 * length_mm
        return {
            "onset_event": onset_event,
            "stroke_index": stroke_index,
            "stroke_direction": stroke_direction,
            "stroke_position_unit": stroke_position_unit,
            "stroke_target_unit": stroke_target_unit,
            "focus_x_mm": focus_x_mm.astype(np.float32),
            "left_endpoint_x_mm": left_endpoint_x_mm.astype(np.float32),
            "right_endpoint_x_mm": right_endpoint_x_mm.astype(np.float32),
        }

    onset_event[peaks] = 1.0
    peak_times = frame_times[peaks]
    if len(peak_times) >= 2:
        fallback_interval = float(np.median(np.diff(peak_times)))
    else:
        fallback_interval = 0.5
    fallback_interval = max(0.12, fallback_interval)

    for event_i, start_idx in enumerate(peaks):
        end_time = peak_times[event_i + 1] if event_i + 1 < len(peak_times) else peak_times[event_i] + fallback_interval
        start_time = peak_times[event_i]
        end_idx = int(np.searchsorted(frame_times, end_time, side="left"))
        if event_i + 1 < len(peaks):
            end_idx = max(end_idx, peaks[event_i + 1])
        else:
            end_idx = min(n - 1, max(start_idx, end_idx))

        start_unit = -1.0 if event_i % 2 == 0 else 1.0
        end_unit = 1.0 if event_i % 2 == 0 else -1.0
        direction = 1.0 if end_unit > start_unit else -1.0

        active_slice = slice(start_idx, end_idx + 1)
        span = max(1e-6, frame_times[end_idx] - start_time)
        u = np.clip((frame_times[active_slice] - start_time) / span, 0.0, 1.0)
        ease = 0.5 - 0.5 * np.cos(np.pi * u)

        stroke_position_unit[active_slice] = start_unit + (end_unit - start_unit) * ease
        stroke_target_unit[active_slice] = end_unit
        stroke_direction[active_slice] = direction
        stroke_index[active_slice] = event_i + 1

        hold_start = end_idx + 1
        hold_end = peaks[event_i + 1] if event_i + 1 < len(peaks) else n
        if hold_start < hold_end:
            stroke_position_unit[hold_start:hold_end] = end_unit
            stroke_target_unit[hold_start:hold_end] = end_unit
            stroke_direction[hold_start:hold_end] = direction
            stroke_index[hold_start:hold_end] = event_i + 1

    focus_x_mm = stroke_position_unit * 0.5 * length_mm
    return {
        "onset_event": onset_event,
        "stroke_index": stroke_index,
        "stroke_direction": stroke_direction,
        "stroke_position_unit": stroke_position_unit,
        "stroke_target_unit": stroke_target_unit,
        "focus_x_mm": focus_x_mm.astype(np.float32),
        "left_endpoint_x_mm": left_endpoint_x_mm.astype(np.float32),
        "right_endpoint_x_mm": right_endpoint_x_mm.astype(np.float32),
    }


def analyze_friction(args: argparse.Namespace) -> dict[str, object]:
    try:
        import librosa
    except Exception as exc:
        raise SystemExit("librosa is required. Install it with: pip install librosa") from exc

    wav_path = Path(args.wav)
    y, sr = librosa.load(wav_path, sr=args.sr, mono=True)
    if len(y) == 0:
        raise SystemExit(f"Empty audio: {wav_path}")

    frame_length = max(8, int(round(sr * args.frame_ms / 1000.0)))
    hop_length = max(1, int(round(sr * args.hop_ms / 1000.0)))
    if len(y) < frame_length:
        y = np.pad(y, (0, frame_length - len(y)))

    rms = librosa.feature.rms(y=y, frame_length=frame_length, hop_length=hop_length, center=False)[0]
    db = librosa.amplitude_to_db(np.maximum(rms, EPSILON), ref=1.0, amin=EPSILON, top_db=None)
    amplitude = normalize_db(db, args.floor_db, args.ceiling_db).astype(np.float32)
    times = librosa.frames_to_time(np.arange(len(rms)), sr=sr, hop_length=hop_length)

    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop_length)
    onset_env = np.asarray(onset_env[: len(rms)], dtype=np.float32)
    if len(onset_env) < len(rms):
        onset_env = np.pad(onset_env, (0, len(rms) - len(onset_env)))
    librosa_onset_norm = min_max_normalize(onset_env)

    # 中文：高频摩擦不一定表现为稀疏 onset，而更像短时响度包络上的快速起伏。
    # English: High-rate friction often appears as fast ripples in the loudness envelope.
    trend_window = max(3, int(round(0.18 / max(1e-6, args.hop_ms / 1000.0))))
    pulse_curve = np.maximum(0.0, amplitude - smooth(amplitude, trend_window))
    onset_norm = robust_normalize(pulse_curve)

    centroid = librosa.feature.spectral_centroid(
        y=y,
        sr=sr,
        n_fft=max(16, frame_length),
        hop_length=hop_length,
        center=False,
    )[0][: len(rms)]
    bandwidth = librosa.feature.spectral_bandwidth(
        y=y,
        sr=sr,
        n_fft=max(16, frame_length),
        hop_length=hop_length,
        center=False,
    )[0][: len(rms)]
    centroid_norm = min_max_normalize(centroid)
    bandwidth_norm = min_max_normalize(bandwidth)
    roughness = clamp(0.65 * centroid_norm + 0.35 * bandwidth_norm, 0.0, 1.0)

    onset_peaks = detect_onset_peaks(
        pulse_norm=onset_norm,
        loudness=amplitude,
        frame_times=times,
        hop_length=hop_length,
        sample_rate=sr,
        min_onset_gap_ms=args.min_onset_gap_ms,
        onset_threshold=args.onset_threshold,
        adaptive_low_amp_gap_ms=args.adaptive_low_amp_gap_ms,
        adaptive_high_amp_gap_ms=args.adaptive_high_amp_gap_ms,
        adaptive_amplitude_pivot=args.adaptive_amplitude_pivot,
        adaptive_low_amplitude=args.adaptive_low_amplitude,
        adaptive_gap_power=args.adaptive_gap_power,
        adaptive_threshold_slope=args.adaptive_threshold_slope,
    )
    length_mm = args.min_length_mm + amplitude * (args.max_length_mm - args.min_length_mm)
    cycle_hz = estimate_pulse_rate_curve(
        peaks=onset_peaks,
        frame_times=times,
        frame_count=len(rms),
        min_cycle_hz=args.min_cycle_hz,
        max_cycle_hz=args.max_cycle_hz,
        default_cycle_hz=args.default_cycle_hz,
    )
    stroke = build_event_driven_stroke(
        frame_times=times,
        peaks=onset_peaks,
        length_mm=length_mm,
    )
    jitter_mm = np.zeros_like(length_mm, dtype=np.float32)
    intensity = np.rint(amplitude**0.7 * 255.0).astype(int)

    points = [
        {
            "time_s": float(times[i]),
            "rms": float(rms[i]),
            "db": float(db[i]),
            "normalized_amplitude": float(amplitude[i]),
            "onset_strength": float(onset_env[i]),
            "onset_normalized": float(onset_norm[i]),
            "friction_pulse": float(onset_norm[i]),
            "librosa_onset_normalized": float(librosa_onset_norm[i]),
            "spectral_centroid_hz": float(centroid[i]) if i < len(centroid) else 0.0,
            "spectral_bandwidth_hz": float(bandwidth[i]) if i < len(bandwidth) else 0.0,
            "roughness": float(roughness[i]) if i < len(roughness) else 0.0,
            "intensity": int(clamp(intensity[i], 0, 255)),
            "cycle_hz": float(cycle_hz[i]),
            "pulse_rate_hz": float(cycle_hz[i]),
            "length_mm": float(length_mm[i]),
            "left_endpoint_x_mm": float(stroke["left_endpoint_x_mm"][i]),
            "right_endpoint_x_mm": float(stroke["right_endpoint_x_mm"][i]),
            "focus_x_mm": float(stroke["focus_x_mm"][i]),
            "stroke_position_unit": float(stroke["stroke_position_unit"][i]),
            "stroke_target_unit": float(stroke["stroke_target_unit"][i]),
            "stroke_direction": float(stroke["stroke_direction"][i]),
            "stroke_index": int(stroke["stroke_index"][i]),
            "onset_event": bool(stroke["onset_event"][i] > 0.5),
            "height_mm": 100.0,
            "jitter_mm": float(jitter_mm[i]) if i < len(jitter_mm) else 0.0,
        }
        for i in range(len(rms))
    ]

    active = amplitude > 0.03
    return {
        "source_path": str(wav_path),
        "duration_s": float(librosa.get_duration(y=y, sr=sr)),
        "sample_rate": int(sr),
        "backend": "librosa",
        "audiosep": "disabled",
        "frame_ms": float(args.frame_ms),
        "hop_ms": float(args.hop_ms),
        "motion_mapping": {
            "intensity": "normalized_amplitude ** 0.7 * 255",
            "onset_event": "detected friction pulse; every event toggles direction",
            "onset_detection": "high-passed loudness pulses with loudness-adaptive thinning",
            "pulse_rate_hz": "diagnostic onset interval estimate, not used as continuous oscillator",
            "length_mm": "normalized_amplitude mapped to min/max endpoint distance",
            "focus_x_mm": "stroke_position_unit * length_mm / 2; alternates endpoint after each onset",
            "jitter_mm": "disabled; always 0",
            "height_mm": "fixed at 100 mm for first implementation",
        },
        "summary": {
            "rms_mean": float(np.mean(rms)),
            "db_mean": float(np.mean(db)),
            "normalized_mean": float(np.mean(amplitude)),
            "normalized_max": float(np.max(amplitude)),
            "intensity_mean": float(np.mean(intensity)),
            "intensity_max": int(np.max(intensity)),
            "cycle_hz_mean": float(np.mean(cycle_hz)),
            "cycle_hz_min": float(np.min(cycle_hz)),
            "cycle_hz_max": float(np.max(cycle_hz)),
            "length_mm_mean": float(np.mean(length_mm)),
            "jitter_mm_mean": float(np.mean(jitter_mm)),
            "onset_event_count": int(len(onset_peaks)),
            "onset_event_rate_hz": float(len(onset_peaks) / max(1e-9, librosa.get_duration(y=y, sr=sr))),
            "adaptive_low_amp_gap_ms": float(args.adaptive_low_amp_gap_ms),
            "adaptive_high_amp_gap_ms": float(args.adaptive_high_amp_gap_ms),
            "adaptive_amplitude_pivot": float(args.adaptive_amplitude_pivot),
            "adaptive_low_amplitude": float(args.adaptive_low_amplitude),
            "adaptive_threshold_slope": float(args.adaptive_threshold_slope),
            "focus_x_mm_min": float(np.min(stroke["focus_x_mm"])),
            "focus_x_mm_max": float(np.max(stroke["focus_x_mm"])),
            "active_ratio": float(np.mean(active)),
        },
        "motion_curve": points,
    }


def default_output_path(wav_path: str | Path) -> Path:
    source = Path(wav_path)
    return Path(__file__).resolve().parent / "analysis" / f"{source.stem}_friction_motion.json"


def clip_figure_dir_from_json(json_path: Path) -> Path:
    stem = json_path.stem
    if stem.endswith("_friction_motion"):
        stem = stem[: -len("_friction_motion")]
    return json_path.parent / "figures" / stem


def write_line_figure(
    output_path: Path,
    times: np.ndarray,
    series: list[tuple[np.ndarray, str, str]],
    *,
    title: str,
    ylabel: str,
    ylim: tuple[float, float] | None = None,
) -> Path:
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(12, 4.2))
    for values, label, color in series:
        ax.plot(times, values, label=label, color=color, linewidth=1.6)
    ax.set_title(title, fontsize=13, fontweight="bold")
    ax.set_ylabel(ylabel)
    ax.set_xlabel("time (s)")
    if ylim is not None:
        ax.set_ylim(*ylim)
    if len(series) > 1:
        ax.legend(loc="upper right")
    ax.grid(True, alpha=0.25)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(output_path, dpi=170)
    plt.close(fig)
    return output_path


def write_plot(result: dict[str, object], output_dir: Path) -> list[Path]:
    """Write separate analysis figures instead of one combined subplot image."""

    curve = result["motion_curve"]
    times = np.asarray([p["time_s"] for p in curve], dtype=float)
    amplitude = np.asarray([p["normalized_amplitude"] for p in curve], dtype=float)
    onset = np.asarray([p["onset_normalized"] for p in curve], dtype=float)
    onset_event = np.asarray([1.0 if p.get("onset_event", False) else 0.0 for p in curve], dtype=float)
    intensity = np.asarray([p["intensity"] for p in curve], dtype=float)
    cycle_hz = np.asarray([p["cycle_hz"] for p in curve], dtype=float)
    length_mm = np.asarray([p["length_mm"] for p in curve], dtype=float)
    focus_x_mm = np.asarray([p.get("focus_x_mm", 0.0) for p in curve], dtype=float)
    left_endpoint = np.asarray([p.get("left_endpoint_x_mm", -0.5 * p["length_mm"]) for p in curve], dtype=float)
    right_endpoint = np.asarray([p.get("right_endpoint_x_mm", 0.5 * p["length_mm"]) for p in curve], dtype=float)

    output_dir.mkdir(parents=True, exist_ok=True)
    return [
        write_line_figure(
            output_dir / "01_normalized_amplitude.png",
            times,
            [(amplitude, "normalized amplitude", "#2563eb")],
            title="Normalized Audio Amplitude",
            ylabel="amplitude",
            ylim=(-0.05, 1.05),
        ),
        write_line_figure(
            output_dir / "02_autd_intensity.png",
            times,
            [(intensity, "AUTD intensity", "#dc2626")],
            title="Mapped AUTD Intensity",
            ylabel="intensity",
            ylim=(-5, 260),
        ),
        write_line_figure(
            output_dir / "03_pulse_rate_hz.png",
            times,
            [(cycle_hz, "diagnostic pulse rate", "#16a34a")],
            title="Detected Friction Pulse Rate",
            ylabel="pulse Hz",
        ),
        write_line_figure(
            output_dir / "04_stroke_length_mm.png",
            times,
            [(length_mm, "length_mm", "#9333ea")],
            title="Mapped Endpoint Distance",
            ylabel="length (mm)",
        ),
        write_line_figure(
            output_dir / "05_focus_x_from_onsets.png",
            times,
            [
                (left_endpoint, "left endpoint", "#94a3b8"),
                (right_endpoint, "right endpoint", "#94a3b8"),
                (focus_x_mm, "focus x from onset toggles", "#111827"),
                (onset_event * np.nanmax(np.abs(right_endpoint)), "detected onset event", "#f97316"),
                (onset * np.nanmax(np.abs(right_endpoint)), "onset strength (scaled)", "#fb923c"),
            ],
            title="Event-Driven Focus X Motion",
            ylabel="x (mm)",
        ),
    ]


def main() -> None:
    args = parse_args()
    result = analyze_friction(args)
    output_path = Path(args.output) if args.output else default_output_path(args.wav)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Friction analysis written to:", output_path)
    summary = result["summary"]
    print(
        "Summary:",
        f"duration={result['duration_s']:.3f}s",
        f"points={len(result['motion_curve'])}",
        f"onsets={summary['onset_event_count']}",
        f"intensity_avg={summary['intensity_mean']:.1f}",
        f"intensity_max={summary['intensity_max']}",
        f"pulse_hz={summary['cycle_hz_min']:.2f}-{summary['cycle_hz_max']:.2f}",
    )
    if args.plot:
        plot_dir = Path(args.plot_output) if args.plot_output else clip_figure_dir_from_json(output_path)
        plot_paths = write_plot(result, plot_dir)
        print("Friction analysis plots written to:", plot_dir)
        for path in plot_paths:
            print("  ", path.name)


if __name__ == "__main__":
    main()
