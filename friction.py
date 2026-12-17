"""Standalone fixed-line friction test: python friction.py test --offline."""

from __future__ import annotations

import argparse
import time

import numpy as np

import config
from array_geometry import build_geometry
from autd_manager import AUTDManager, foci_stm_preload_commands
from autd3 import Frames
from autd3.commands import Modulation
from autd3.value import LoopBehavior, SamplingConfig
import autd3_modulation as modulation


def test_parameters(depth: float):
    """One eased round trip; average speed includes both complete strokes."""
    if not 0.20 <= depth <= 0.30:
        raise ValueError("AM depth must be between 0.20 and 0.30.")
    sampling_hz = 200
    frame_count = 250  # 2 * 50 mm / 80 mm/s * 200 Hz
    phase = 2 * np.pi * np.arange(frame_count) / frame_count
    x = -25.0 * np.cos(phase)
    z = 300.0
    right = [np.array([v, 100.0, z]) + config.DEVICE_CENTER_RIGHT for v in x]
    left = [np.array([v, -100.0, z]) + config.DEVICE_CENTER_LEFT for v in x]

    # Peak-normalized conventional AM: m=(Amax-Amin)/(Amax+Amin).
    # 400 samples at 4 kHz form exactly one 10 Hz period. Never clip at 255.
    am_phase = 2 * np.pi * np.arange(400) / 400
    envelope = np.rint(255 * (1 + depth * np.sin(am_phase)) / (1 + depth)).astype(np.uint8)
    buffer = modulation.ModulationBuffer.from_array(envelope)
    am = Modulation(SamplingConfig.FREQ_4K, buffer)
    return right, left, sampling_hz, envelope, am


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    test = commands.add_parser("test", help="50 mm line, 80 mm/s mean speed, 10 Hz AM.")
    test.add_argument("--am-depth", type=float, default=0.25, help="Conventional AM index, 0.20..0.30.")
    test.add_argument("--active-side", choices=("left", "right", "both"), default="left")
    test.add_argument("--iface", default="", help="AUTD Ethernet interface, e.g. en7.")
    test.add_argument("--duration-s", type=float, default=0.0, help="Run duration; default 0 runs until Enter or Ctrl+C.")
    test.add_argument("--offline", action="store_true", help="Encode all commands without connecting hardware.")
    args = parser.parse_args()
    if not np.isfinite(args.duration_s) or args.duration_s < 0:
        parser.error("--duration-s must be finite and nonnegative.")
    try:
        right, left, sampling_hz, envelope, am = test_parameters(args.am_depth)
    except ValueError as exc:
        parser.error(str(exc))
    print("Test: carrier=40000Hz FociSTM=200Hz/5ms base_intensity=255")
    print("Line=50mm mean_speed=80mm/s stroke=0.625s round_trip=1.250s points=250")
    print("Focus global z=300mm (fixed).")
    for side, points in (("right", right), ("left", left)):
        print(f"{side} endpoints: {points[0].tolist()} -> {points[125].tolist()}")
    print(f"AM=10Hz depth={args.am_depth:.0%} envelope={envelope.min()}..{envelope.max()}/255 side={args.active_side}")
    geometry = build_geometry()
    commands = foci_stm_preload_commands(
        geometry, right, left, sampling_hz=sampling_hz, active_side=args.active_side,
        intensity=255, loop_behavior=LoopBehavior.Infinite,
    )
    # Replace only this test's constant modulation; production playback keeps its defaults.
    commands = [am if isinstance(command, Modulation) else command for command in commands]
    if args.offline:
        count = sum(len(Frames.encode(geometry, command)) for command in commands)
        print(f"Offline encoding passed: {count} UDP frames; no hardware opened.")
        return
    manager = AUTDManager(iface=args.iface or None)
    try:
        for command in commands:
            manager._send(command)
        manager.start_foci_stm_immediate()
        if args.duration_s:
            time.sleep(args.duration_s)
        else:
            input("Running. Press Enter to stop.\n")
    except KeyboardInterrupt:
        print("Stopping test.")
    finally:
        manager.close()


if __name__ == "__main__":
    main()
