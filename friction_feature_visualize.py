"""Visualize band energy and spectral flux for friction recordings.

This script is diagnostic only. It does not change the AUTD motion JSON or the
playback pipeline. The exported CSV can be used later to design a full-stroke
event detector.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import numpy as np


EPSILON = 1e-12
BANDS_HZ = {
    "low_80_500_hz": (80.0, 500.0),
    "mid_500_3000_hz": (500.0, 3000.0),
    "high_3000_9000_hz": (3000.0, 9000.0),
}
BAND_LABELS = {
    "low_80_500_hz": "Low: 80-500 Hz",
    "mid_500_3000_hz": "Mid: 500-3000 Hz",
    "high_3000_9000_hz": "High: 3000-9000 Hz",
}
BAND_COLORS = {
    "low_80_500_hz": "#2563eb",
    "mid_500_3000_hz": "#16a34a",
    "high_3000_9000_hz": "#dc2626",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Visualize frequency-band energy and spectral flux.",
    )
    parser.add_argument("--audio", required=True, help="Input WAV/audio file.")
    parser.add_argument(
        "--output-dir",
        default="",
        help="Output directory. Default: analysis/figures/<audio stem>/audio_features",
    )
    parser.add_argument("--sr", type=int, default=22_050, help="Analysis sample rate.")
    parser.add_argument("--n-fft", type=int, default=1024, help="STFT window size in samples.")
    parser.add_argument("--hop-ms", type=float, default=5.0, help="STFT hop size in milliseconds.")
    parser.add_argument(
        "--smooth-ms",
        type=float,
        default=40.0,
        help="Smoothing window for normalized features in milliseconds.",
    )
    return parser.parse_args()


def robust_normalize(values: np.ndarray, low: float = 5.0, high: float = 95.0) -> np.ndarray:
    """Map a feature to 0..1 without letting isolated outliers set the scale."""

    lo = float(np.percentile(values, low))
    hi = float(np.percentile(values, high))
    if hi - lo < EPSILON:
        return np.zeros_like(values, dtype=np.float64)
    return np.clip((values - lo) / (hi - lo), 0.0, 1.0)


def moving_average(values: np.ndarray, window: int) -> np.ndarray:
    if window <= 1:
        return values.copy()
    kernel = np.ones(window, dtype=np.float64) / window
    return np.convolve(values, kernel, mode="same")


def calculate_features(
    audio_path: Path,
    sample_rate: int,
    n_fft: int,
    hop_ms: float,
    smooth_ms: float,
) -> dict[str, object]:
    """Calculate band energy and positive spectral flux on a shared timeline."""

    try:
        import librosa
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("librosa is required: pip install librosa") from exc

    audio, sr = librosa.load(audio_path, sr=sample_rate, mono=True)
    if len(audio) == 0:
        raise ValueError(f"Empty audio file: {audio_path}")

    hop_length = max(1, int(round(sr * hop_ms / 1000.0)))
    magnitude = np.abs(
        librosa.stft(
            audio,
            n_fft=n_fft,
            hop_length=hop_length,
            win_length=n_fft,
            window="hann",
            center=True,
        )
    )
    power = magnitude**2
    frequencies = librosa.fft_frequencies(sr=sr, n_fft=n_fft)
    times = librosa.frames_to_time(
        np.arange(magnitude.shape[1]),
        sr=sr,
        hop_length=hop_length,
    )

    band_energy: dict[str, np.ndarray] = {}
    band_energy_db: dict[str, np.ndarray] = {}
    band_energy_normalized: dict[str, np.ndarray] = {}
    for name, (lower_hz, upper_hz) in BANDS_HZ.items():
        mask = (frequencies >= lower_hz) & (frequencies < min(upper_hz, sr / 2.0))
        if not np.any(mask):
            raise ValueError(f"No FFT bins available for band {lower_hz:g}-{upper_hz:g} Hz")

        # Sum of STFT power inside the band: energy relevant to that frequency region.
        energy = np.sum(power[mask], axis=0)
        reference = max(float(np.max(energy)), EPSILON)
        energy_db = 10.0 * np.log10(np.maximum(energy, EPSILON) / reference)
        band_energy[name] = energy
        band_energy_db[name] = energy_db
        band_energy_normalized[name] = robust_normalize(energy_db)

    # Spectral flux: positive frame-to-frame changes of the log magnitude spectrum.
    # Restricting it to 500-9000 Hz suppresses low-frequency handling/room noise.
    flux_mask = (frequencies >= 500.0) & (frequencies < min(9000.0, sr / 2.0))
    selected_magnitude = magnitude[flux_mask]
    magnitude_scale = max(float(np.median(selected_magnitude)), EPSILON)
    log_magnitude = np.log1p(selected_magnitude / magnitude_scale)
    positive_difference = np.maximum(
        0.0,
        np.diff(log_magnitude, axis=1, prepend=log_magnitude[:, :1]),
    )
    spectral_flux = np.sqrt(np.mean(positive_difference**2, axis=0))
    spectral_flux_normalized = robust_normalize(spectral_flux)

    smooth_frames = max(1, int(round(smooth_ms / max(hop_ms, EPSILON))))
    spectral_flux_smoothed = moving_average(spectral_flux_normalized, smooth_frames)
    band_energy_smoothed = {
        name: moving_average(values, smooth_frames)
        for name, values in band_energy_normalized.items()
    }

    return {
        "audio": audio,
        "sample_rate": sr,
        "duration_s": len(audio) / sr,
        "hop_length": hop_length,
        "times": times,
        "band_energy": band_energy,
        "band_energy_db": band_energy_db,
        "band_energy_normalized": band_energy_normalized,
        "band_energy_smoothed": band_energy_smoothed,
        "spectral_flux": spectral_flux,
        "spectral_flux_normalized": spectral_flux_normalized,
        "spectral_flux_smoothed": spectral_flux_smoothed,
    }


def save_figure(fig: object, base_path: Path) -> tuple[Path, Path]:
    png_path = base_path.with_suffix(".png")
    svg_path = base_path.with_suffix(".svg")
    fig.savefig(png_path, dpi=220, bbox_inches="tight", facecolor="white")
    fig.savefig(svg_path, bbox_inches="tight", facecolor="white")
    return png_path, svg_path


def plot_features(features: dict[str, object], output_dir: Path) -> list[Path]:
    import matplotlib.pyplot as plt

    times = np.asarray(features["times"])
    band_db = features["band_energy_db"]
    band_normalized = features["band_energy_normalized"]
    band_smoothed = features["band_energy_smoothed"]
    flux_normalized = np.asarray(features["spectral_flux_normalized"])
    flux_smoothed = np.asarray(features["spectral_flux_smoothed"])

    output_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []

    fig, axes = plt.subplots(2, 1, figsize=(13, 7.5), sharex=True, constrained_layout=True)
    for name in BANDS_HZ:
        axes[0].plot(
            times,
            band_db[name],
            color=BAND_COLORS[name],
            linewidth=1.2,
            label=BAND_LABELS[name],
        )
        axes[1].plot(
            times,
            band_smoothed[name],
            color=BAND_COLORS[name],
            linewidth=1.5,
            label=BAND_LABELS[name],
        )
    axes[0].set_title("Frequency-Band Energy")
    axes[0].set_ylabel("Energy (dB, relative to each band maximum)")
    axes[1].set_ylabel("Robust normalized energy")
    axes[1].set_xlabel("Time (s)")
    axes[1].set_ylim(-0.05, 1.05)
    for ax in axes:
        ax.grid(True, alpha=0.25)
        ax.legend(loc="upper right", ncols=3)
    outputs.extend(save_figure(fig, output_dir / "01_band_energy"))
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(13, 4.5), constrained_layout=True)
    ax.plot(
        times,
        flux_normalized,
        color="#fdba74",
        linewidth=0.9,
        alpha=0.75,
        label="Raw normalized spectral flux",
    )
    ax.plot(
        times,
        flux_smoothed,
        color="#c2410c",
        linewidth=1.8,
        label="Smoothed spectral flux",
    )
    ax.set_title("Spectral Flux (500-9000 Hz)")
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Robust normalized flux")
    ax.set_ylim(-0.05, 1.05)
    ax.grid(True, alpha=0.25)
    ax.legend(loc="upper right")
    outputs.extend(save_figure(fig, output_dir / "02_spectral_flux"))
    plt.close(fig)

    fig, axes = plt.subplots(2, 1, figsize=(13, 7), sharex=True, constrained_layout=True)
    for name in BANDS_HZ:
        axes[0].plot(
            times,
            band_smoothed[name],
            color=BAND_COLORS[name],
            linewidth=1.35,
            label=BAND_LABELS[name],
        )
    axes[1].plot(times, flux_smoothed, color="#c2410c", linewidth=1.7)
    axes[0].set_title("Band Energy and Spectral Flux on the Same Timeline")
    axes[0].set_ylabel("Normalized band energy")
    axes[0].set_ylim(-0.05, 1.05)
    axes[0].legend(loc="upper right", ncols=3)
    axes[1].set_ylabel("Normalized spectral flux")
    axes[1].set_xlabel("Time (s)")
    axes[1].set_ylim(-0.05, 1.05)
    for ax in axes:
        ax.grid(True, alpha=0.25)
    outputs.extend(save_figure(fig, output_dir / "03_band_energy_and_spectral_flux"))
    plt.close(fig)

    return outputs


def write_csv(features: dict[str, object], output_path: Path) -> Path:
    times = np.asarray(features["times"])
    band_energy = features["band_energy"]
    band_db = features["band_energy_db"]
    band_normalized = features["band_energy_normalized"]
    flux = np.asarray(features["spectral_flux"])
    flux_normalized = np.asarray(features["spectral_flux_normalized"])
    flux_smoothed = np.asarray(features["spectral_flux_smoothed"])

    fieldnames = ["time_s"]
    for name in BANDS_HZ:
        fieldnames.extend([f"{name}_power", f"{name}_db", f"{name}_normalized"])
    fieldnames.extend(["spectral_flux", "spectral_flux_normalized", "spectral_flux_smoothed"])

    with output_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        for index, time_s in enumerate(times):
            row: dict[str, float] = {"time_s": float(time_s)}
            for name in BANDS_HZ:
                row[f"{name}_power"] = float(band_energy[name][index])
                row[f"{name}_db"] = float(band_db[name][index])
                row[f"{name}_normalized"] = float(band_normalized[name][index])
            row["spectral_flux"] = float(flux[index])
            row["spectral_flux_normalized"] = float(flux_normalized[index])
            row["spectral_flux_smoothed"] = float(flux_smoothed[index])
            writer.writerow(row)
    return output_path


def main() -> None:
    args = parse_args()
    audio_path = Path(args.audio).expanduser().resolve()
    if not audio_path.exists():
        raise SystemExit(f"Audio file not found: {audio_path}")

    project_dir = Path(__file__).resolve().parent
    output_dir = (
        Path(args.output_dir).expanduser().resolve()
        if args.output_dir
        else project_dir / "analysis" / "figures" / audio_path.stem / "audio_features"
    )
    features = calculate_features(
        audio_path=audio_path,
        sample_rate=args.sr,
        n_fft=args.n_fft,
        hop_ms=args.hop_ms,
        smooth_ms=args.smooth_ms,
    )
    outputs = plot_features(features, output_dir)
    csv_path = write_csv(features, output_dir / "audio_features.csv")

    print(f"Audio: {audio_path}")
    print(f"Duration: {features['duration_s']:.3f} s")
    print(f"Frames: {len(features['times'])}")
    print(f"CSV: {csv_path}")
    for output in outputs:
        print(f"Figure: {output}")


if __name__ == "__main__":
    main()
