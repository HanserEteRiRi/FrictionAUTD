"""Generate AUTD focus motion from large spectral-flux peaks.

Each retained peak starts one complete endpoint-to-endpoint focus movement.
The resulting JSON is compatible with friction_play.py and
friction_visualize.py.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from friction_analyze import (
    EPSILON,
    build_event_driven_stroke,
    clamp,
    estimate_pulse_rate_curve,
    normalize_db,
)
from friction_feature_visualize import calculate_features


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Map large spectral-flux peaks to endpoint-to-endpoint AUTD focus motion.",
    )
    parser.add_argument("--audio", required=True, help="Input WAV/audio file.")
    parser.add_argument("--output", default="", help="Output motion JSON path.")
    parser.add_argument("--plot-output", default="", help="Output focus-motion PNG path.")
    parser.add_argument("--sr", type=int, default=22_050, help="Analysis sample rate.")
    parser.add_argument("--n-fft", type=int, default=1024, help="STFT/RMS window size.")
    parser.add_argument("--hop-ms", type=float, default=5.0, help="Feature hop size in milliseconds.")
    parser.add_argument(
        "--flux-smooth-ms",
        type=float,
        default=40.0,
        help="Spectral-flux smoothing window in milliseconds.",
    )
    parser.add_argument(
        "--flux-prominence",
        type=float,
        default=0.20,
        help="Minimum normalized prominence of a large spectral-flux peak.",
    )
    parser.add_argument(
        "--flux-min-height",
        type=float,
        default=0.0,
        help="Optional minimum normalized peak height; 0 disables this filter.",
    )
    parser.add_argument(
        "--min-event-gap-ms",
        type=float,
        default=150.0,
        help="Minimum time between two retained large peaks.",
    )
    parser.add_argument("--floor-db", type=float, default=-55.0, help="Loudness normalization floor.")
    parser.add_argument("--ceiling-db", type=float, default=-12.0, help="Loudness normalization ceiling.")
    parser.add_argument("--min-length-mm", type=float, default=30.0, help="Minimum endpoint distance.")
    parser.add_argument("--max-length-mm", type=float, default=90.0, help="Maximum endpoint distance.")
    parser.add_argument("--height-mm", type=float, default=100.0, help="AUTD focus height.")
    return parser.parse_args()


def default_json_path(project_dir: Path, audio_path: Path) -> Path:
    return project_dir / "analysis" / f"{audio_path.stem}_flux_friction_motion.json"


def default_plot_path(project_dir: Path, audio_path: Path) -> Path:
    return (
        project_dir
        / "analysis"
        / "figures"
        / f"{audio_path.stem}_flux"
        / "02_spectral_flux_focus_motion.png"
    )


def detect_large_flux_peaks(
    flux_smoothed: np.ndarray,
    hop_ms: float,
    prominence: float,
    minimum_height: float,
    minimum_gap_ms: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Return major flux peaks and their prominence values."""

    try:
        from scipy.signal import find_peaks
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("scipy is required: pip install scipy") from exc

    distance_frames = max(1, int(round(minimum_gap_ms / max(hop_ms, EPSILON))))
    height = max(0.0, float(minimum_height)) or None
    peaks, properties = find_peaks(
        flux_smoothed,
        height=height,
        prominence=max(0.0, float(prominence)),
        distance=distance_frames,
    )
    prominences = np.asarray(properties.get("prominences", np.zeros(len(peaks))), dtype=np.float64)
    return np.asarray(peaks, dtype=int), prominences


def analyze(args: argparse.Namespace) -> dict[str, object]:
    try:
        import librosa
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("librosa is required: pip install librosa") from exc

    audio_path = Path(args.audio).expanduser().resolve()
    features = calculate_features(
        audio_path=audio_path,
        sample_rate=args.sr,
        n_fft=args.n_fft,
        hop_ms=args.hop_ms,
        smooth_ms=args.flux_smooth_ms,
    )
    audio = np.asarray(features["audio"], dtype=np.float32)
    sr = int(features["sample_rate"])
    hop_length = int(features["hop_length"])
    times = np.asarray(features["times"], dtype=np.float64)
    flux = np.asarray(features["spectral_flux"], dtype=np.float64)
    flux_normalized = np.asarray(features["spectral_flux_normalized"], dtype=np.float64)
    flux_smoothed = np.asarray(features["spectral_flux_smoothed"], dtype=np.float64)

    peaks, peak_prominences = detect_large_flux_peaks(
        flux_smoothed=flux_smoothed,
        hop_ms=args.hop_ms,
        prominence=args.flux_prominence,
        minimum_height=args.flux_min_height,
        minimum_gap_ms=args.min_event_gap_ms,
    )

    rms = librosa.feature.rms(
        y=audio,
        frame_length=args.n_fft,
        hop_length=hop_length,
        center=True,
    )[0]
    centroid = librosa.feature.spectral_centroid(
        y=audio,
        sr=sr,
        n_fft=args.n_fft,
        hop_length=hop_length,
        center=True,
    )[0]
    frame_count = min(len(times), len(rms), len(centroid), len(flux_smoothed))
    times = times[:frame_count]
    rms = rms[:frame_count]
    centroid = centroid[:frame_count]
    flux = flux[:frame_count]
    flux_normalized = flux_normalized[:frame_count]
    flux_smoothed = flux_smoothed[:frame_count]
    peaks = peaks[peaks < frame_count]

    db = librosa.amplitude_to_db(np.maximum(rms, EPSILON), ref=1.0, amin=EPSILON, top_db=None)
    amplitude = np.asarray(normalize_db(db, args.floor_db, args.ceiling_db), dtype=np.float32)
    intensity = np.rint(amplitude**0.7 * 255.0).astype(int)
    length_mm = args.min_length_mm + amplitude * (args.max_length_mm - args.min_length_mm)
    cycle_hz = estimate_pulse_rate_curve(
        peaks=peaks,
        frame_times=times,
        frame_count=frame_count,
        min_cycle_hz=0.25,
        max_cycle_hz=20.0,
        default_cycle_hz=1.5,
    )
    stroke = build_event_driven_stroke(
        frame_times=times,
        peaks=peaks,
        length_mm=length_mm,
    )

    prominence_by_frame = np.zeros(frame_count, dtype=np.float32)
    for peak, prominence in zip(peaks, peak_prominences[: len(peaks)]):
        prominence_by_frame[peak] = prominence

    low_energy = np.asarray(features["band_energy_normalized"]["low_80_500_hz"])[:frame_count]
    mid_energy = np.asarray(features["band_energy_normalized"]["mid_500_3000_hz"])[:frame_count]
    high_energy = np.asarray(features["band_energy_normalized"]["high_3000_9000_hz"])[:frame_count]

    points = [
        {
            "time_s": float(times[index]),
            "rms": float(rms[index]),
            "db": float(db[index]),
            "normalized_amplitude": float(amplitude[index]),
            "onset_strength": float(flux[index]),
            "onset_normalized": float(flux_smoothed[index]),
            "friction_pulse": float(flux_smoothed[index]),
            "spectral_flux": float(flux[index]),
            "spectral_flux_normalized": float(flux_normalized[index]),
            "spectral_flux_smoothed": float(flux_smoothed[index]),
            "spectral_flux_peak_prominence": float(prominence_by_frame[index]),
            "low_band_energy_normalized": float(low_energy[index]),
            "mid_band_energy_normalized": float(mid_energy[index]),
            "high_band_energy_normalized": float(high_energy[index]),
            "spectral_centroid_hz": float(centroid[index]),
            "roughness": float(flux_smoothed[index]),
            "intensity": int(clamp(intensity[index], 0, 255)),
            "cycle_hz": float(cycle_hz[index]),
            "pulse_rate_hz": float(cycle_hz[index]),
            "length_mm": float(length_mm[index]),
            "left_endpoint_x_mm": float(stroke["left_endpoint_x_mm"][index]),
            "right_endpoint_x_mm": float(stroke["right_endpoint_x_mm"][index]),
            "focus_x_mm": float(stroke["focus_x_mm"][index]),
            "stroke_position_unit": float(stroke["stroke_position_unit"][index]),
            "stroke_target_unit": float(stroke["stroke_target_unit"][index]),
            "stroke_direction": float(stroke["stroke_direction"][index]),
            "stroke_index": int(stroke["stroke_index"][index]),
            "onset_event": bool(stroke["onset_event"][index] > 0.5),
            "height_mm": float(args.height_mm),
            "jitter_mm": 0.0,
        }
        for index in range(frame_count)
    ]

    duration_s = float(features["duration_s"])
    event_times = [float(times[peak]) for peak in peaks]
    return {
        "source_path": str(audio_path),
        "duration_s": duration_s,
        "sample_rate": sr,
        "backend": "librosa+scipy",
        "audiosep": "disabled",
        "analysis_method": "large_spectral_flux_peaks",
        "frame_ms": float(1000.0 * args.n_fft / sr),
        "hop_ms": float(args.hop_ms),
        "motion_mapping": {
            "event_feature": "positive spectral flux in 500-9000 Hz",
            "event_selection": "40 ms smoothed flux peaks selected by prominence and minimum gap",
            "onset_event": "each retained large spectral-flux peak starts one complete stroke",
            "focus_x_mm": "moves between alternating loudness-derived endpoints",
            "intensity": "normalized RMS loudness ** 0.7 * 255",
            "length_mm": "normalized RMS loudness mapped to min/max endpoint distance",
            "jitter_mm": "disabled; always 0",
        },
        "parameters": {
            "n_fft": int(args.n_fft),
            "flux_band_hz": [500.0, 9000.0],
            "flux_smooth_ms": float(args.flux_smooth_ms),
            "flux_prominence": float(args.flux_prominence),
            "flux_min_height": float(args.flux_min_height),
            "min_event_gap_ms": float(args.min_event_gap_ms),
            "min_length_mm": float(args.min_length_mm),
            "max_length_mm": float(args.max_length_mm),
            "height_mm": float(args.height_mm),
        },
        "summary": {
            "onset_event_count": int(len(peaks)),
            "onset_event_times_s": event_times,
            "onset_event_rate_hz": float(len(peaks) / max(duration_s, EPSILON)),
            "mean_event_interval_s": float(np.mean(np.diff(event_times))) if len(event_times) >= 2 else 0.0,
            "intensity_mean": float(np.mean(intensity)),
            "intensity_max": int(np.max(intensity)),
            "length_mm_mean": float(np.mean(length_mm)),
            "cycle_hz_mean": float(np.mean(cycle_hz)),
            "cycle_hz_min": float(np.min(cycle_hz)),
            "cycle_hz_max": float(np.max(cycle_hz)),
            "focus_x_mm_min": float(np.min(stroke["focus_x_mm"])),
            "focus_x_mm_max": float(np.max(stroke["focus_x_mm"])),
        },
        "motion_curve": points,
    }


def write_focus_plot(result: dict[str, object], output_path: Path) -> Path:
    import matplotlib.pyplot as plt

    curve = result["motion_curve"]
    times = np.asarray([point["time_s"] for point in curve], dtype=np.float64)
    flux_raw = np.asarray([point["spectral_flux_normalized"] for point in curve], dtype=np.float64)
    flux_smoothed = np.asarray([point["spectral_flux_smoothed"] for point in curve], dtype=np.float64)
    onset_event = np.asarray([point["onset_event"] for point in curve], dtype=bool)
    focus_x = np.asarray([point["focus_x_mm"] for point in curve], dtype=np.float64)
    left_endpoint = np.asarray([point["left_endpoint_x_mm"] for point in curve], dtype=np.float64)
    right_endpoint = np.asarray([point["right_endpoint_x_mm"] for point in curve], dtype=np.float64)
    event_times = times[onset_event]
    event_flux = flux_smoothed[onset_event]

    fig, axes = plt.subplots(2, 1, figsize=(13, 7.5), sharex=True, constrained_layout=True)
    axes[0].plot(times, flux_raw, color="#fdba74", linewidth=0.8, alpha=0.65, label="raw flux")
    axes[0].plot(times, flux_smoothed, color="#c2410c", linewidth=1.7, label="smoothed flux")
    axes[0].scatter(
        event_times,
        event_flux,
        color="#111827",
        edgecolors="white",
        linewidths=0.6,
        s=34,
        zorder=4,
        label=f"large peaks ({len(event_times)})",
    )
    axes[0].set_title("Large Spectral-Flux Peaks Used as Friction Events")
    axes[0].set_ylabel("Normalized spectral flux")
    axes[0].set_ylim(-0.05, 1.08)
    axes[0].legend(loc="upper right")

    axes[1].fill_between(
        times,
        left_endpoint,
        right_endpoint,
        color="#e5e7eb",
        alpha=0.65,
        label="endpoint range",
    )
    axes[1].plot(times, left_endpoint, color="#94a3b8", linewidth=0.9, linestyle="--")
    axes[1].plot(times, right_endpoint, color="#94a3b8", linewidth=0.9, linestyle="--")
    axes[1].plot(times, focus_x, color="#111827", linewidth=1.8, label="focus x")
    axes[1].vlines(
        event_times,
        ymin=float(np.min(left_endpoint)),
        ymax=float(np.max(right_endpoint)),
        colors="#f97316",
        linewidth=0.8,
        alpha=0.35,
        label="movement trigger",
    )
    axes[1].set_title("Endpoint-to-Endpoint Focus Motion")
    axes[1].set_ylabel("Focus x (mm)")
    axes[1].set_xlabel("Time (s)")
    axes[1].legend(loc="upper right")
    for axis in axes:
        axis.grid(True, alpha=0.25)
        axis.set_xlim(times[0], times[-1])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=220, bbox_inches="tight", facecolor="white")
    fig.savefig(output_path.with_suffix(".svg"), bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return output_path


def main() -> None:
    args = parse_args()
    project_dir = Path(__file__).resolve().parent
    audio_path = Path(args.audio).expanduser().resolve()
    if not audio_path.exists():
        raise SystemExit(f"Audio file not found: {audio_path}")

    result = analyze(args)
    json_path = Path(args.output).expanduser().resolve() if args.output else default_json_path(project_dir, audio_path)
    plot_path = (
        Path(args.plot_output).expanduser().resolve()
        if args.plot_output
        else default_plot_path(project_dir, audio_path)
    )
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_focus_plot(result, plot_path)

    summary = result["summary"]
    print(f"JSON: {json_path}")
    print(f"Focus plot: {plot_path}")
    print(f"Events: {summary['onset_event_count']}")
    print("Event times (s):", ", ".join(f"{time_s:.3f}" for time_s in summary["onset_event_times_s"]))
    print(
        "Focus range (mm):",
        f"{summary['focus_x_mm_min']:.2f} .. {summary['focus_x_mm_max']:.2f}",
    )


if __name__ == "__main__":
    main()
