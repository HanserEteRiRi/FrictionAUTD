"""AUTD firmware 0.13 UDP controller used by FrictionAUTD."""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, TypeVar

import autd3_modulation as modulation
import numpy as np
from autd3 import Client, Duration, Frames, TransportOption
from autd3.commands import (
    ActivatePatternBank,
    Clear,
    ConfigFociStm,
    Modulation,
    Pattern,
    SetOutputMask,
    SetSilencer,
    Synchronize,
    WriteFociBuffer,
    each,
)
from autd3.units import Hz, m, s
from autd3.value import (
    ControlPoint,
    ControlPoints,
    Intensity,
    LoopBehavior,
    PatternBank,
    SamplingConfig,
    SysTime,
    TransitionMode,
)

from array_geometry import build_geometry


REQUIRED_SDK_VERSION = "0.13.0"
REQUIRED_PACKAGES = (
    "autd3",
    "autd3-core",
    "autd3-pattern",
    "autd3-pattern-holo",
    "autd3-modulation",
)
EXPECTED_DEVICE_COUNT = 18
DEVICES_PER_SIDE = EXPECTED_DEVICE_COUNT // 2
SOUND_SPEED = 340 * m / s
T = TypeVar("T")


def check_sdk_versions() -> None:
    mismatches = []
    for package in REQUIRED_PACKAGES:
        try:
            version = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            version = "not installed"
        if version != REQUIRED_SDK_VERSION:
            mismatches.append(f"{package}={version}")
    if mismatches:
        details = ", ".join(mismatches)
        raise RuntimeError(
            f"AUTD SDK mismatch ({details}); run setup_fw013.cmd in FrictionAUTD."
        )


def constant_modulation() -> Modulation:
    buffer = modulation.modulation_buffer()
    modulation.constant(255, buffer)
    return Modulation(SamplingConfig.FREQ_4K, buffer)


def active_side_output_mask(geometry: Any, active_side: str) -> list[list[bool]]:
    if active_side not in {"left", "right", "both"}:
        raise ValueError(f"Invalid active_side={active_side!r}")
    masks = geometry.output_mask_buffer()
    for device_index, device_mask in enumerate(masks):
        side = "right" if device_index < DEVICES_PER_SIDE else "left"
        enabled = active_side == "both" or active_side == side
        masks[device_index] = [enabled] * len(device_mask)
    return masks


def control_points(points: Sequence[np.ndarray], intensity: int) -> list[ControlPoints]:
    emit_intensity = Intensity(min(255, max(0, int(intensity))))
    return [
        ControlPoints([ControlPoint(np.asarray(point, dtype=np.float64), 0)], emit_intensity)
        for point in points
    ]


def foci_stm_preload_commands(
    geometry: Any,
    points_right: Sequence[np.ndarray],
    points_left: Sequence[np.ndarray],
    *,
    sampling_hz: int,
    active_side: str,
    intensity: int = 255,
    loop_behavior: Any = LoopBehavior.Once,
) -> list[Any]:
    """Build commands that stage a Foci STM in B1 without activating it."""

    if len(points_right) != len(points_left) or len(points_right) < 2:
        raise ValueError("Right and left Foci STM paths must have the same length >= 2.")
    if sampling_hz <= 0 or 40_000 % sampling_hz != 0:
        raise ValueError("sampling_hz must be a positive divisor of 40000.")

    right = control_points(points_right, intensity)
    left = control_points(points_left, intensity)
    commands: list[Any] = [
        SetOutputMask(active_side_output_mask(geometry, active_side)),
        Pattern(geometry.phase_buffer(), Intensity.MIN),
        constant_modulation(),
    ]
    chunk_size = WriteFociBuffer.max_len(1)
    for start_index in range(0, len(right), chunk_size):
        right_chunk = right[start_index : start_index + chunk_size]
        left_chunk = left[start_index : start_index + chunk_size]
        commands.append(
            each(
                lambda device, r=right_chunk, l=left_chunk, start=start_index: WriteFociBuffer(
                    PatternBank.B1,
                    start,
                    r if device.idx() < DEVICES_PER_SIDE else l,
                )
            )
        )
    commands.append(
        ConfigFociStm(
            PatternBank.B1,
            SamplingConfig(sampling_hz * Hz),
            len(right),
            1,
            SOUND_SPEED,
            loop_behavior,
        )
    )
    return commands


def validate_preload_offline(
    points_right: Sequence[np.ndarray],
    points_left: Sequence[np.ndarray],
    *,
    sampling_hz: int,
    active_side: str,
    intensity: int = 255,
) -> int:
    """Encode a complete preload without opening the UDP transport."""

    check_sdk_versions()
    geometry = build_geometry()
    frame_count = 0
    for command in foci_stm_preload_commands(
        geometry,
        points_right,
        points_left,
        sampling_hz=sampling_hz,
        active_side=active_side,
        intensity=intensity,
    ):
        frame_count += len(Frames.encode(geometry, command))
    activation = ActivatePatternBank(
        PatternBank.B1,
        TransitionMode.SysTime(SysTime.from_nanos(10_000_000_000)),
    )
    frame_count += len(Frames.encode(geometry, activation))
    return frame_count


class AUTDManager:
    """Synchronous facade over the SDK 0.13 asynchronous UDP Client."""

    def __init__(
        self,
        *,
        iface: str | None = None,
        response_timeout_ms: int = 1000,
        validate_firmware: bool = True,
    ) -> None:
        check_sdk_versions()
        self.geometry = build_geometry()
        self._loop = asyncio.new_event_loop()
        self._context: Any | None = None
        self.client: Client | None = None
        self._closed = False
        option_kwargs: dict[str, Any] = {
            "ack_timeout": Duration.from_millis(max(1, int(response_timeout_ms))),
        }
        if iface:
            option_kwargs["iface"] = iface

        try:
            self._context = Client.open(self.geometry, TransportOption(**option_kwargs))
            self.client = self._context.__enter__()
            self._send(Clear())
            if validate_firmware:
                self._validate_firmware()
            self._send(Synchronize())
            self._send(SetSilencer())
            print(
                "AUTD transport: firmware-0.13 UDP/PTP",
                f"iface={iface or 'auto'}",
                f"ack_timeout={int(response_timeout_ms)}ms",
            )
        except BaseException:
            self.close()
            raise

    async def _invoke_async(self, operation: Callable[[], Awaitable[T]]) -> T:
        """Create and await an SDK Future while this manager's loop is running."""

        return await operation()

    def _run_async(self, operation: Callable[[], Awaitable[T]]) -> T:
        return self._loop.run_until_complete(self._invoke_async(operation))

    def _send(self, command: Any) -> Any:
        if self.client is None:
            raise RuntimeError("AUTD UDP client is not open.")
        return self._run_async(lambda: self.client.send(command))

    def _validate_firmware(self) -> None:
        assert self.client is not None
        versions = self._run_async(self.client.read_firmware_version)
        if self.client.num_devices() != EXPECTED_DEVICE_COUNT or len(versions) != EXPECTED_DEVICE_COUNT:
            raise RuntimeError(
                f"Expected {EXPECTED_DEVICE_COUNT} AUTD devices, found {self.client.num_devices()}."
            )
        mismatches = []
        for index, version in enumerate(versions):
            for component, value in (("CPU", version.cpu), ("FPGA", version.fpga)):
                actual = (value.major, value.minor, value.patch)
                if actual != (0, 13, 0):
                    mismatches.append(f"device {index:02d} {component}={actual[0]}.{actual[1]}.{actual[2]}")
        if mismatches:
            raise RuntimeError("Firmware 0.13.0 is required: " + ", ".join(mismatches))
        print("AUTD firmware check: 18 devices, CPU/FPGA 0.13.0.")

    def preload_foci_stm(
        self,
        points_right: Sequence[np.ndarray],
        points_left: Sequence[np.ndarray],
        *,
        sampling_hz: int,
        active_side: str,
        intensity: int = 255,
        loop_behavior: Any = LoopBehavior.Once,
    ) -> None:
        commands = foci_stm_preload_commands(
            self.geometry,
            points_right,
            points_left,
            sampling_hz=sampling_hz,
            active_side=active_side,
            intensity=intensity,
            loop_behavior=loop_behavior,
        )
        for command in commands:
            self._send(command)

    def schedule_foci_stm_start(self, lead_s: float) -> float:
        if self.client is None:
            raise RuntimeError("AUTD UDP client is not open.")
        lead_s = max(0.25, float(lead_s))
        for attempt in range(3):
            wall_before = time.perf_counter()
            device_now = self.client.device_time_now()
            wall_after = time.perf_counter()
            target = SysTime.from_nanos(device_now.sys_time + int(round(lead_s * 1_000_000_000)))
            target_wall = 0.5 * (wall_before + wall_after) + lead_s
            try:
                self._send(ActivatePatternBank(PatternBank.B1, TransitionMode.SysTime(target)))
            except Exception as exc:  # noqa: BLE001 - retry only a missed timestamp.
                if "transition time" not in str(exc).lower() or attempt == 2:
                    raise
                lead_s *= 2.0
                print(f"AUTD transition target missed; retrying with lead={lead_s:.3f}s.")
                continue
            if time.perf_counter() >= target_wall:
                raise RuntimeError("Foci STM activation arrived after its scheduled UDP/PTP time.")
            return target_wall
        raise RuntimeError("Unable to schedule Foci STM activation.")

    def start_foci_stm_immediate(self) -> float:
        self._send(ActivatePatternBank(PatternBank.B1, TransitionMode.Immediate))
        return time.perf_counter()

    def stop(self) -> None:
        if self.client is not None:
            self._send(Pattern(self.geometry.phase_buffer(), Intensity.MIN))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self.client is not None:
                try:
                    self.stop()
                except Exception as exc:  # noqa: BLE001 - still close the transport.
                    print(f"AUTD stop warning: {exc}")
        finally:
            self.client = None
            if self._context is not None:
                try:
                    self._context.__exit__(None, None, None)
                finally:
                    self._context = None
            if not self._loop.is_closed():
                self._loop.close()


def _version_string(version: Any) -> str:
    return f"{version.major}.{version.minor}.{version.patch}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Check FrictionAUTD firmware-0.13 UDP connectivity.")
    parser.add_argument("--iface", default="", help="Optional Windows Ethernet adapter name.")
    parser.add_argument("--offline", action="store_true", help="Encode a small Foci STM without hardware.")
    args = parser.parse_args()
    if args.offline:
        right = [np.array([-25.0, 100.0, 300.0]), np.array([25.0, 100.0, 300.0])]
        left = [np.array([-25.0, -284.4, 300.0]), np.array([25.0, -284.4, 300.0])]
        encoded = validate_preload_offline(
            right,
            left,
            sampling_hz=200,
            active_side="left",
        )
        print(f"Offline validation passed: {encoded} encoded UDP frames; no hardware opened.")
        return

    manager = AUTDManager(iface=args.iface or None)
    try:
        assert manager.client is not None
        versions = manager._run_async(manager.client.read_firmware_version)
        for index, version in enumerate(versions):
            print(
                f"Device {index:02d}: CPU {_version_string(version.cpu)}, "
                f"FPGA {_version_string(version.fpga)}"
            )
        print("CHECK PASSED: UDP connection and all 18 firmware versions are valid.")
    finally:
        manager.close()


if __name__ == "__main__":
    main()
