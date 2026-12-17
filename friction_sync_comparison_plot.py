"""Plot synchronized and deliberately misaligned flux/AUTD motion overlays.

The figure uses the same ``stroke_position_unit`` field and fixed stroke distance
as ``friction_play.py``.  By default it reads the motion JSON and stroke distance
from ``config.toml`` and shows only the first third of the recording.
"""

from __future__ import annotations

import argparse
import json
import tomllib
from pathlib import Path

import numpy as np


SCRIPT_DIR = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compare synchronized and time-shifted spectral flux/AUTD motion.",
    )
    parser.add_argument("--config", default="config.toml", help="Project TOML configuration.")
    parser.add_argument("--json", default="", help="Override paths.motion_json.")
    parser.add_argument(
        "--output",
        default="",
        help="PNG output path. An SVG with the same name is also written.",
    )
    parser.add_argument(
        "--delay-s",
        type=float,
        default=0.45,
        help="Artificial AUTD delay used in the right panel (seconds).",
    )
    parser.add_argument(
        "--fraction",
        type=float,
        default=1.0 / 3.0,
        help="Fraction of the complete recording to display.",
    )
    parser.add_argument(
        "--stroke-distance-mm",
        type=float,
        default=None,
        help="Override autd.stroke_distance_mm.",
    )
    return parser.parse_args()


def resolve_path(value: str | Path, base: Path) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base / path).resolve()


def load_inputs(args: argparse.Namespace) -> tuple[Path, dict[str, object], float]:
    config_path = resolve_path(args.config, SCRIPT_DIR)
    with config_path.open("rb") as stream:
        config = tomllib.load(stream)

    json_value = args.json or str(config.get("paths", {}).get("motion_json", ""))
    if not json_value:
        raise SystemExit("No motion JSON configured. Use --json or set paths.motion_json.")
    json_path = resolve_path(json_value, SCRIPT_DIR)
    with json_path.open("r", encoding="utf-8") as stream:
        motion = json.load(stream)

    if args.stroke_distance_mm is None:
        stroke_distance_mm = float(config.get("autd", {}).get("stroke_distance_mm", 150.0))
    else:
        stroke_distance_mm = float(args.stroke_distance_mm)
    if stroke_distance_mm <= 0.0:
        raise SystemExit("Stroke distance must be positive.")

    return json_path, motion, stroke_distance_mm


def default_output_path(json_path: Path) -> Path:
    stem = json_path.stem.removesuffix("_friction_motion")
    return SCRIPT_DIR / "analysis" / "figures" / stem / "03_flux_focus_sync_comparison.png"


def build_figure(
    motion: dict[str, object],
    stroke_distance_mm: float,
    delay_s: float,
    fraction: float,
    output_path: Path,
) -> tuple[Path, Path, float, int]:
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    curve = motion.get("motion_curve", [])
    if not isinstance(curve, list) or not curve:
        raise ValueError("motion_curve is missing or empty")

    times = np.asarray([float(point["time_s"]) for point in curve], dtype=np.float64)
    flux = np.asarray(
        [float(point.get("spectral_flux_smoothed", 0.0)) for point in curve],
        dtype=np.float64,
    )
    position_unit = np.clip(
        np.asarray([float(point.get("stroke_position_unit", 0.0)) for point in curve]),
        -1.0,
        1.0,
    )
    onset_event = np.asarray([bool(point.get("onset_event", False)) for point in curve])

    order = np.argsort(times)
    times = times[order]
    flux = flux[order]
    position_unit = position_unit[order]
    onset_event = onset_event[order]

    duration_s = float(motion.get("duration_s", times[-1]))
    fraction = float(np.clip(fraction, 0.01, 1.0))
    cutoff_s = min(times[-1], duration_s * fraction)
    visible = times <= cutoff_s
    plot_times = times[visible]
    plot_flux = flux[visible]
    focus_x = 0.5 * stroke_distance_mm * position_unit
    plot_focus = focus_x[visible]

    event_times = times[onset_event]
    visible_events = event_times[event_times <= cutoff_s]
    event_flux = np.interp(visible_events, times, flux)
    event_focus = np.interp(visible_events, times, focus_x)

    delay_s = max(0.0, float(delay_s))
    delayed_focus = np.interp(
        plot_times - delay_s,
        times,
        focus_x,
        left=focus_x[0],
        right=focus_x[-1],
    )
    delayed_event_times = event_times + delay_s
    delayed_event_times = delayed_event_times[delayed_event_times <= cutoff_s]
    delayed_event_focus = np.interp(
        delayed_event_times - delay_s,
        times,
        focus_x,
    )

    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 21.0,
            "axes.titleweight": "bold",
            "axes.titlesize": 24.0,
            "axes.labelsize": 21.0,
            "legend.fontsize": 18.0,
        }
    )
    flux_color = "#d97706"
    focus_color = "#1261a0"
    grid_color = "#cbd5e1"

    fig, axes = plt.subplots(1, 2, figsize=(16, 6.2), sharex=True, sharey=True)
    twin_axes = []
    panel_specs = (
        (axes[0], plot_focus, visible_events, event_focus, "Synchronized"),
        (
            axes[1],
            delayed_focus,
            delayed_event_times,
            delayed_event_focus,
            f"Misaligned (AUTD delayed by {delay_s:.2f} s)",
        ),
    )

    for index, (axis, focus_values, motion_starts, start_focus, title) in enumerate(panel_specs):
        twin = axis.twinx()
        twin_axes.append(twin)

        axis.fill_between(plot_times, 0.0, plot_flux, color=flux_color, alpha=0.14)
        axis.plot(plot_times, plot_flux, color=flux_color, linewidth=1.55, label="Spectral flux")
        axis.scatter(
            visible_events,
            event_flux,
            color=flux_color,
            edgecolors="white",
            linewidths=0.55,
            s=34,
            zorder=5,
            label="Flux peak",
        )
        for event_time in visible_events:
            axis.axvline(event_time, color=flux_color, linewidth=0.7, alpha=0.22, zorder=0)

        twin.plot(
            plot_times,
            focus_values,
            color=focus_color,
            linewidth=2.0,
            label="AUTD focus x",
        )
        twin.scatter(
            motion_starts,
            start_focus,
            marker="D",
            s=25,
            color=focus_color,
            edgecolors="white",
            linewidths=0.5,
            zorder=6,
            label="Focus movement starts",
        )

        axis.set_title(title, pad=11)
        axis.set_xlabel("Time (s)")
        axis.set_xlim(0.0, cutoff_s)
        axis.set_ylim(-0.03, 1.08)
        axis.grid(True, color=grid_color, alpha=0.5, linewidth=0.65)
        twin.set_ylim(-0.58 * stroke_distance_mm, 0.58 * stroke_distance_mm)
        if index == 1 and len(visible_events) > 0 and len(delayed_event_times) > 0:
            event_time = visible_events[min(2, len(visible_events) - 1)]
            delayed_time = event_time + delay_s
            if delayed_time <= cutoff_s:
                y = 0.96
                axis.annotate(
                    "",
                    xy=(delayed_time, y),
                    xytext=(event_time, y),
                    arrowprops={"arrowstyle": "<->", "color": "#475569", "linewidth": 1.1},
                )
                axis.text(
                    0.5 * (event_time + delayed_time),
                    y + 0.025,
                    f"{delay_s:.2f} s offset",
                    color="#334155",
                    ha="center",
                    va="bottom",
                    fontsize=18,
                )

    axes[0].set_ylabel("Smoothed spectral flux\n(normalized)", color=flux_color)
    twin_axes[1].set_ylabel("AUTD focus x\n(mm)", color=focus_color)
    for axis in axes:
        axis.tick_params(axis="x", labelbottom=True, labelsize=10.5)
    axes[0].tick_params(axis="y", colors=flux_color, labelleft=True, labelsize=10.5)
    axes[1].tick_params(axis="y", colors=flux_color, labelleft=False, labelsize=10.5)
    twin_axes[0].tick_params(axis="y", colors=focus_color, labelright=False, labelsize=10.5)
    twin_axes[1].tick_params(axis="y", colors=focus_color, labelright=True, labelsize=10.5)

    legend_handles = [
        Line2D([0], [0], color=flux_color, linewidth=1.8, label="Audio spectral flux"),
        Line2D(
            [0],
            [0],
            color=flux_color,
            marker="o",
            markeredgecolor="white",
            linewidth=0,
            label="Detected friction peak",
        ),
        Line2D([0], [0], color=focus_color, linewidth=2.1, label="AUTD focus movement"),
        Line2D(
            [0],
            [0],
            color=focus_color,
            marker="D",
            markeredgecolor="white",
            linewidth=0,
            label="Movement start",
        ),
    ]
    fig.legend(
        handles=legend_handles,
        loc="upper center",
        ncols=4,
        frameon=False,
        fontsize=20.0,
        markerscale=1.15,
        handlelength=2.8,
        columnspacing=2.0,
        bbox_to_anchor=(0.5, 0.99),
    )
    fig.subplots_adjust(left=0.065, right=0.935, bottom=0.13, top=0.75, wspace=0.13)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    svg_path = output_path.with_suffix(".svg")
    fig.savefig(output_path, dpi=240, bbox_inches="tight", facecolor="white")
    fig.savefig(svg_path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return output_path, svg_path, cutoff_s, len(visible_events)


def main() -> None:
    args = parse_args()
    json_path, motion, stroke_distance_mm = load_inputs(args)
    output_path = resolve_path(args.output, SCRIPT_DIR) if args.output else default_output_path(json_path)
    png_path, svg_path, cutoff_s, event_count = build_figure(
        motion=motion,
        stroke_distance_mm=stroke_distance_mm,
        delay_s=args.delay_s,
        fraction=args.fraction,
        output_path=output_path,
    )
    print(f"Motion JSON: {json_path}")
    print(f"Displayed interval: 0.000 .. {cutoff_s:.3f} s")
    print(f"Visible friction events: {event_count}")
    print(f"Artificial delay (right panel): {max(0.0, args.delay_s):.3f} s")
    print(f"PNG: {png_path}")
    print(f"SVG: {svg_path}")


if __name__ == "__main__":
    main()
