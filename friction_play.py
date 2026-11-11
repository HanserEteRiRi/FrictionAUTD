"""Play analyzed friction motion on AUTD with synchronized audio.

中文：
    这是 FrictionAUTD 的新控制入口。它读取 friction_analyze.py 生成的
    *_friction_motion.json，把每一帧里的 intensity / focus_x_mm / length_mm /
    height_mm 转换成 UltraSleep 18 台阵列上的完整 FociSTM，
    完整轨迹会在播放前通过固件 0.13 UDP Client 一次上传，并按 PTP 设备时钟
    与音频同步启动，不再使用 TwinCAT。

English:
    This is the compact playback controller for FrictionAUTD. It reads the
    *_friction_motion.json produced by friction_analyze.py, maps every frame's
    intensity / focus_x_mm / length_mm / height_mm to synchronized
    a complete FociSTM trajectory on UltraSleep's 18-device geometry. The path
    is preloaded once through the firmware-0.13 UDP Client and started on a
    scheduled PTP device timestamp without TwinCAT.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback.
    import tomli as tomllib  # type: ignore[no-redef]


SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
DEFAULT_CONFIG_PATH = SCRIPT_DIR / "config.toml"
ULTRASOUND_FREQ_HZ = 40_000
MAX_AUTD_INTENSITY = 255


@dataclass(frozen=True)
class MotionFrame:
    """One interpolated haptic-control frame.

    中文：这是从 JSON 的 motion_curve 里按当前播放时间插值得到的一帧控制参数。
    English: Interpolated control parameters sampled from motion_curve.
    """

    time_s: float
    intensity: float
    cycle_hz: float
    length_mm: float
    height_mm: float
    normalized_amplitude: float
    focus_x_mm: float
    stroke_position_unit: float
    stroke_direction: float
    onset_event: bool
    jitter_mm: float = 0.0
    roughness: float = 0.0


@dataclass(frozen=True)
class FociStmTiming:
    """AUTD-compatible timing for one complete FociSTM path.

    中文：AUTD 要求 STM 采样频率能整除 40 kHz，所以不能随便发送 cycle_hz。
    English: AUTD requires STM sampling frequency to divide 40 kHz exactly.
    """

    frame_count: int
    sampling_hz: int
    divide: int
    duration_s: float


@dataclass(frozen=True)
class Settings:
    motion_json: Path
    audio_wav: Path
    mode: str
    experiment_mode: int
    autd_start_delay_s: float
    start_s: float
    duration_s: float
    sync_audio: bool
    loop_enabled: bool
    loop_interval_s: float
    foci_stm_sampling_hz: int
    stroke_distance_mm: float
    active_side: str
    response_timeout_ms: int
    autd_iface: str | None
    base_z_mm: float
    fixed_arm_z_mm: float
    right_center_x_mm: float
    right_center_y_mm: float
    left_center_x_mm: float
    left_center_y_mm: float
    realsense_enabled: bool
    realsense_startup_timeout_s: float
    audio_backend: str
    audio_device: int | str | None
    audio_volume: float
    audio_pan: float
    condition_5_min_stroke_duration_s: float
    condition_5_max_stroke_duration_s: float
    condition_5_random_seed: int
    condition_5_endpoint_desync_tolerance_s: float
    condition_5_minimum_desynchronized_ratio: float


class MotionTimeline:
    """Read and sample a friction_motion.json file.

    中文：JSON 里的 motion_curve 是离散点；运行时按照当前音频时间线性插值。
    English: motion_curve is discrete; playback samples it by linear interpolation.
    """

    def __init__(self, path: Path, data: dict[str, Any]) -> None:
        curve = sorted(data.get("motion_curve", []), key=lambda item: float(item["time_s"]))
        if not curve:
            raise ValueError(f"No motion_curve found in {path}")

        self.path = path
        self.data = data
        self.source_path = str(data.get("source_path", ""))
        self.duration_s = float(data.get("duration_s", curve[-1]["time_s"]))
        self.times = np.asarray([float(p["time_s"]) for p in curve], dtype=np.float64)
        self.values = {
            "intensity": np.asarray([float(p.get("intensity", 0.0)) for p in curve], dtype=np.float64),
            "cycle_hz": np.asarray([float(p.get("cycle_hz", 2.0 / 3.0)) for p in curve], dtype=np.float64),
            "length_mm": np.asarray([float(p.get("length_mm", 60.0)) for p in curve], dtype=np.float64),
            "height_mm": np.asarray([float(p.get("height_mm", 100.0)) for p in curve], dtype=np.float64),
            "jitter_mm": np.asarray([float(p.get("jitter_mm", 0.0)) for p in curve], dtype=np.float64),
            "normalized_amplitude": np.asarray(
                [float(p.get("normalized_amplitude", 0.0)) for p in curve],
                dtype=np.float64,
            ),
            "roughness": np.asarray([float(p.get("roughness", 0.0)) for p in curve], dtype=np.float64),
            "focus_x_mm": np.asarray(
                [
                    float(p.get("focus_x_mm", 0.5 * float(p.get("length_mm", 60.0)) * float(p.get("stroke_position_unit", 0.0))))
                    for p in curve
                ],
                dtype=np.float64,
            ),
            "stroke_position_unit": np.asarray(
                [float(p.get("stroke_position_unit", 0.0)) for p in curve],
                dtype=np.float64,
            ),
            "stroke_direction": np.asarray(
                [float(p.get("stroke_direction", 1.0)) for p in curve],
                dtype=np.float64,
            ),
            "onset_event": np.asarray([1.0 if p.get("onset_event", False) else 0.0 for p in curve], dtype=np.float64),
        }

    @classmethod
    def load(cls, path: Path) -> "MotionTimeline":
        with path.open("r", encoding="utf-8") as handle:
            return cls(path, json.load(handle))

    def sample(self, time_s: float) -> MotionFrame:
        """Return one interpolated frame at absolute audio time_s."""

        t = float(np.clip(time_s, self.times[0], self.times[-1]))
        sampled = {key: float(np.interp(t, self.times, values)) for key, values in self.values.items()}
        return MotionFrame(
            time_s=t,
            intensity=sampled["intensity"],
            cycle_hz=sampled["cycle_hz"],
            length_mm=sampled["length_mm"],
            height_mm=sampled["height_mm"],
            normalized_amplitude=sampled["normalized_amplitude"],
            focus_x_mm=sampled["focus_x_mm"],
            stroke_position_unit=float(np.clip(sampled["stroke_position_unit"], -1.0, 1.0)),
            stroke_direction=1.0 if sampled["stroke_direction"] >= 0.0 else -1.0,
            onset_event=sampled["onset_event"] >= 0.5,
            jitter_mm=0.0,
            roughness=sampled["roughness"],
        )

    def sample_many(self, start_s: float, duration_s: float, count: int) -> list[MotionFrame]:
        """Resample a timeline interval into uniformly spaced STM points."""

        count = max(1, int(count))
        if count == 1:
            return [self.sample(start_s)]
        duration_s = max(0.0, float(duration_s))
        times = np.linspace(float(start_s), float(start_s) + duration_s, count, endpoint=False)
        return [self.sample(float(t)) for t in times]


class SoundDeviceAudioPlayer:
    """Small WAV player for synchronized playback.

    中文：先把 WAV 读进内存并打开 sounddevice 输出流，start() 时只启动流。
    English: Preload WAV and open sounddevice first; start() only starts the stream.
    """

    def __init__(
        self,
        wav_path: Path,
        *,
        device: int | str | None,
        volume: float,
        pan: float,
    ) -> None:
        self.wav_path = wav_path
        self.device = normalize_audio_device(device)
        self.volume = max(0.0, float(volume))
        self.pan = float(np.clip(pan, -1.0, 1.0))
        self.samples: np.ndarray | None = None
        self.sample_rate = 0
        self.source_channels = 0
        self.output_channels = 0
        self.output_latency_s = 0.0
        self.position = 0
        self.stream = None
        self.finished = threading.Event()
        self.finished_queued_at: float | None = None
        self.lock = threading.Lock()

    def __enter__(self) -> "SoundDeviceAudioPlayer":
        try:
            import sounddevice as sd
        except ImportError as exc:
            raise RuntimeError("sounddevice is required for synchronized audio playback.") from exc

        samples, self.sample_rate, self.source_channels = load_wav_pcm(self.wav_path)
        source_sample_rate = self.sample_rate
        device_info = sd.query_devices(self.device, "output")
        max_channels = int(device_info["max_output_channels"])
        if max_channels <= 0:
            raise RuntimeError(f"Audio device {self.device!r} is not an output device.")

        self.output_channels = 2 if max_channels >= 2 else 1
        self.samples = adapt_channels(samples, self.output_channels)
        try:
            sd.check_output_settings(
                device=self.device,
                channels=self.output_channels,
                dtype="float32",
                samplerate=self.sample_rate,
            )
        except sd.PortAudioError:
            output_sample_rate = int(round(float(device_info["default_samplerate"])))
            self.samples = resample_audio(
                self.samples,
                source_sample_rate=self.sample_rate,
                output_sample_rate=output_sample_rate,
            )
            self.sample_rate = output_sample_rate
        self.samples = apply_stereo_pan(self.samples, self.pan)
        self.samples = np.clip(self.samples * self.volume, -1.0, 1.0).astype(np.float32)

        self.stream = sd.OutputStream(
            samplerate=self.sample_rate,
            channels=self.output_channels,
            dtype="float32",
            device=self.device,
            blocksize=2048,
            latency="low",
            callback=self._callback,
        )
        self.output_latency_s = float(self.stream.latency)
        print(
            "Audio ready:",
            f"device={device_info['name']}",
            f"sample_rate={source_sample_rate}->{self.sample_rate}",
            f"channels={self.source_channels}->{self.output_channels}",
            f"pan={self.pan:+.2f}",
            f"latency={self.output_latency_s:.3f}s",
            f"frames={len(self.samples)}",
        )
        return self

    def __exit__(self, _exc_type: object, _exc: object, _tb: object) -> None:
        self.stop()

    @property
    def duration_s(self) -> float:
        if self.samples is None or self.sample_rate <= 0:
            return 0.0
        return len(self.samples) / self.sample_rate

    @staticmethod
    def list_devices() -> None:
        import sounddevice as sd

        print(sd.query_devices())

    def start(self, offset_s: float) -> None:
        if self.stream is None:
            raise RuntimeError("Audio stream is not prepared.")
        with self.lock:
            start_frame = int(round(max(0.0, offset_s) * self.sample_rate))
            self.position = min(start_frame, 0 if self.samples is None else len(self.samples))
            self.finished_queued_at = None
            self.finished.clear()
        self.stream.start()
        print(f"Audio started at {offset_s:.3f}s.")

    def stop(self) -> None:
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None
        self.finished.set()

    def _callback(self, outdata: np.ndarray, frames: int, _time_info: object, status: object) -> None:
        if status:
            print(f"Audio status: {status}")

        samples = self.samples
        if samples is None:
            outdata.fill(0.0)
            if self.finished_queued_at is None:
                self.finished_queued_at = time.perf_counter()
            self.finished.set()
            return

        with self.lock:
            available = len(samples) - self.position
            count = min(frames, max(0, available))
            if count > 0:
                outdata[:count] = samples[self.position : self.position + count]
                self.position += count
            if count < frames:
                outdata[count:] = 0.0
                if self.finished_queued_at is None:
                    self.finished_queued_at = time.perf_counter()
                self.finished.set()


class AfplayAudioPlayer:
    """macOS process-based audio player.

    中文：afplay 在独立进程中播放音频，不需要 Python callback，所以不会因为
    AUTD 发送阻塞 Python 而导致声音卡顿。它使用系统默认输出设备。

    English: afplay plays audio in a separate process. It does not need a Python
    callback, so AUTD sends cannot starve audio playback. It uses the system
    default output device.
    """

    def __init__(self, wav_path: Path, *, volume: float, duration_s: float) -> None:
        self.wav_path = wav_path
        self.volume = max(0.0, float(volume))
        self.requested_duration_s = max(0.0, float(duration_s))
        self.process: subprocess.Popen[bytes] | None = None
        self.finished = threading.Event()
        self._duration_s = read_wav_duration_s(wav_path)

    def __enter__(self) -> "AfplayAudioPlayer":
        if shutil.which("afplay") is None:
            raise RuntimeError("afplay was not found. Use audio.backend='sounddevice' instead.")
        print(
            "Audio ready:",
            "backend=afplay",
            f"source={self.wav_path.name}",
            f"duration={self._duration_s:.3f}s",
        )
        return self

    def __exit__(self, _exc_type: object, _exc: object, _tb: object) -> None:
        self.stop()

    @property
    def duration_s(self) -> float:
        return self._duration_s

    def start(self, offset_s: float) -> None:
        if offset_s > 0.001:
            raise RuntimeError("afplay does not support start offsets; use audio.backend='sounddevice'.")

        command = ["/usr/bin/afplay", "-v", f"{self.volume:g}"]
        if self.requested_duration_s > 0:
            command.extend(["-t", f"{self.requested_duration_s:g}"])
        command.append(str(self.wav_path))

        # 中文：如果主程序用 sudo 跑 AUTD，尽量切回原登录用户启动 afplay。
        # English: If AUTD runs under sudo, start afplay as the original login user.
        sudo_user = os.environ.get("SUDO_USER", "")
        if os.geteuid() == 0 and sudo_user and sudo_user != "root" and shutil.which("sudo"):
            command = ["/usr/bin/sudo", "-u", sudo_user, *command]

        self.finished.clear()
        self.process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        time.sleep(0.02)
        if self.process.poll() is not None:
            stderr = self.process.stderr.read().decode("utf-8", errors="replace") if self.process.stderr else ""
            self.finished.set()
            raise RuntimeError(f"afplay exited immediately. stderr={stderr.strip()!r}")
        print("Audio started by afplay.")

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=1.0)
        self.process = None
        self.finished.set()


class RealSenseTrackerPair:
    """Run the same right/left RealSense trackers as UltraSleep."""

    def __init__(self, startup_timeout_s: float) -> None:
        self.startup_timeout_s = max(0.0, float(startup_timeout_s))
        self.right = None
        self.left = None
        self.threads: list[threading.Thread] = []
        self.errors: list[str] = []
        self.lock = threading.Lock()
        self.is_closing = False

    def __enter__(self) -> "RealSenseTrackerPair":
        import config
        from realsense_for_sleep import RealSenseForSleep

        try:
            self.right = RealSenseForSleep(
                window_config=config.REALSENSE_PLOT_CONFIG,
                n_stm=config.N_STM,
                realsense_serial_number=config.REALSENSE_SERIAL_NUMBER_RIGHT,
            )
            self.left = RealSenseForSleep(
                window_config=config.REALSENSE_PLOT_CONFIG,
                n_stm=config.N_STM,
                realsense_serial_number=config.REALSENSE_SERIAL_NUMBER_LEFT,
            )
            self.threads = [
                threading.Thread(target=self._run_tracker, args=("right", self.right), daemon=True),
                threading.Thread(target=self._run_tracker, args=("left", self.left), daemon=True),
            ]
            for thread in self.threads:
                thread.start()
            self._wait_until_ready()
            return self
        except BaseException:
            self.close()
            raise

    def __exit__(self, _exc_type: object, _exc: object, _tb: object) -> None:
        self.close()

    def _run_tracker(self, name: str, tracker: Any) -> None:
        try:
            tracker.run()
        except Exception as exc:  # noqa: BLE001 - camera/OpenCV backends raise mixed exceptions.
            if self.is_closing:
                return
            with self.lock:
                self.errors.append(f"{name}: {exc}")
            print(f"\nRealSense {name} tracker stopped: {exc}")

    def _wait_until_ready(self) -> None:
        print("Starting RealSense trackers: right and left.")
        start = time.perf_counter()
        last_notice_s = -1.0
        while True:
            self._raise_errors()
            if self.is_closing:
                raise RuntimeError("RealSense startup was cancelled.")
            if self.right is not None and self.left is not None and self.right.is_enabled and self.left.is_enabled:
                print("RealSense connected: right and left frame streams are active.")
                return

            elapsed_s = time.perf_counter() - start
            if elapsed_s - last_notice_s >= 1.0:
                print("Waiting for RealSense frames...")
                last_notice_s = elapsed_s
            if self.startup_timeout_s > 0 and elapsed_s >= self.startup_timeout_s:
                raise RuntimeError(
                    "Timed out waiting for RealSense frames. "
                    "Check both camera serial numbers and USB connections."
                )
            time.sleep(0.05)

    def _raise_errors(self) -> None:
        with self.lock:
            if self.errors:
                raise RuntimeError("RealSense tracker failed: " + "; ".join(self.errors))

    def get_paths(self) -> tuple[list[np.ndarray], list[np.ndarray]]:
        self._raise_errors()
        return self._copy_positions(self.right), self._copy_positions(self.left)

    @staticmethod
    def _copy_positions(tracker: Any) -> list[np.ndarray]:
        if tracker is None:
            return []
        return [np.asarray(pos, dtype=np.float64) for pos in tracker.get_stm_positions()]

    def close(self) -> None:
        self.is_closing = True
        for tracker in (self.right, self.left):
            if tracker is None:
                continue
            try:
                tracker.stop()
            except Exception as exc:  # noqa: BLE001
                print(f"RealSense stop warning: {exc}")

        for thread in self.threads:
            if thread.is_alive():
                thread.join(timeout=1.0)
        self.threads = []


def build_full_trajectory(
    timeline: MotionTimeline,
    start_s: float,
    duration_s: float,
    sampling_hz: int,
    settings: Settings | None = None,
) -> tuple[list[MotionFrame], FociStmTiming]:
    frame_count = max(2, int(round(duration_s * sampling_hz)))
    if frame_count > 65_536:
        raise RuntimeError(
            "The complete FociSTM exceeds the AUTD limit of 65536 points: "
            f"{frame_count} points at {sampling_hz} Hz. "
            "Lower autd.foci_stm_sampling_hz or shorten playback.duration_s."
        )
    actual_duration_s = frame_count / sampling_hz
    frames = timeline.sample_many(start_s, actual_duration_s, frame_count)
    if settings is not None and settings.experiment_mode == 5:
        frames = build_condition_5_trajectory(
            frames,
            duration_s=actual_duration_s,
            sampling_hz=sampling_hz,
            minimum_duration_s=settings.condition_5_min_stroke_duration_s,
            maximum_duration_s=settings.condition_5_max_stroke_duration_s,
            random_seed=settings.condition_5_random_seed,
            endpoint_desync_tolerance_s=settings.condition_5_endpoint_desync_tolerance_s,
            minimum_desynchronized_ratio=settings.condition_5_minimum_desynchronized_ratio,
        )
    return frames, FociStmTiming(
        frame_count=frame_count,
        sampling_hz=sampling_hz,
        divide=ULTRASOUND_FREQ_HZ // sampling_hz,
        duration_s=actual_duration_s,
    )


def build_condition_5_trajectory(
    source_frames: list[MotionFrame],
    *,
    duration_s: float,
    sampling_hz: int,
    minimum_duration_s: float,
    maximum_duration_s: float,
    random_seed: int,
    endpoint_desync_tolerance_s: float,
    minimum_desynchronized_ratio: float,
) -> list[MotionFrame]:
    """Create a reproducible stroke sequence whose endpoint times avoid mode 3."""

    rng = np.random.default_rng(random_seed)
    relative_times = np.arange(len(source_frames), dtype=np.float64) / sampling_hz
    positions = np.empty(len(source_frames), dtype=np.float64)
    directions = np.empty(len(source_frames), dtype=np.float64)
    onset_events = np.zeros(len(source_frames), dtype=bool)

    synchronized_event_indices = np.flatnonzero(
        np.fromiter((frame.onset_event for frame in source_frames), dtype=bool)
    )
    if len(synchronized_event_indices) > 1:
        synchronized_event_indices = synchronized_event_indices[
            np.r_[True, np.diff(synchronized_event_indices) > 1]
        ]
    synchronized_event_times = relative_times[synchronized_event_indices]
    synchronized_endpoint_times = synchronized_event_times[1:]
    initial_hold_s = (
        min(duration_s, max(0.0, float(synchronized_event_times[0])))
        if len(synchronized_event_times) > 0
        else 0.0
    )
    start_unit = -1.0 if source_frames[0].stroke_position_unit <= 0.0 else 1.0
    end_unit = -start_unit
    direction = 1.0 if end_unit > start_unit else -1.0
    positions.fill(start_unit)
    directions.fill(direction)

    stroke_durations: list[float] = []
    stroke_start_s = initial_hold_s
    while stroke_start_s < duration_s:
        duration_candidates = rng.uniform(minimum_duration_s, maximum_duration_s, size=256)
        candidate_endpoint_times = stroke_start_s + duration_candidates
        completed_candidates = candidate_endpoint_times < duration_s
        if len(synchronized_endpoint_times) > 0 and np.any(completed_candidates):
            nearest_synchronized_gap = np.min(
                np.abs(
                    candidate_endpoint_times[:, np.newaxis]
                    - synchronized_endpoint_times[np.newaxis, :]
                ),
                axis=1,
            )
            # Account for one STM sample of timestamp quantization when selecting
            # endpoint times that are clearly separated from synchronized mode.
            required_gap_s = endpoint_desync_tolerance_s + 1.0 / sampling_hz
            valid_candidates = np.flatnonzero(
                (~completed_candidates) | (nearest_synchronized_gap > required_gap_s)
            )
            candidate_index = (
                int(valid_candidates[0])
                if len(valid_candidates) > 0
                else int(np.argmax(nearest_synchronized_gap))
            )
        else:
            candidate_index = 0
        stroke_duration_s = float(duration_candidates[candidate_index])
        stroke_durations.append(stroke_duration_s)
        stroke_end_s = stroke_start_s + stroke_duration_s
        active = (relative_times >= stroke_start_s) & (relative_times < stroke_end_s)
        u = np.clip(
            (relative_times[active] - stroke_start_s) / stroke_duration_s,
            0.0,
            1.0,
        )
        ease = 0.5 - 0.5 * np.cos(np.pi * u)
        positions[active] = start_unit + (end_unit - start_unit) * ease
        directions[active] = direction
        first_index = int(np.searchsorted(relative_times, stroke_start_s, side="left"))
        if first_index < len(onset_events):
            onset_events[first_index] = True

        stroke_start_s = stroke_end_s
        start_unit, end_unit = end_unit, start_unit
        direction = -direction

    generated_event_indices = np.flatnonzero(onset_events)
    generated_endpoint_times = relative_times[generated_event_indices[1:]]
    completed_stroke_durations = np.diff(relative_times[generated_event_indices])
    paired_stroke_count = 2 * (len(completed_stroke_durations) // 2)
    if paired_stroke_count > 0:
        cycle_durations = completed_stroke_durations[:paired_stroke_count].reshape(-1, 2).sum(axis=1)
        cycle_frequency_text = f"{1.0 / cycle_durations.max():.3f}..{1.0 / cycle_durations.min():.3f}Hz"
    else:
        cycle_frequency_text = "n/a"

    def unmatched_ratio(first: np.ndarray, second: np.ndarray) -> float:
        if len(first) == 0 or len(second) == 0:
            return 1.0
        nearest_gap = np.min(
            np.abs(first[:, np.newaxis] - second[np.newaxis, :]),
            axis=1,
        )
        return float(np.mean(nearest_gap > endpoint_desync_tolerance_s))

    generated_to_synchronized_ratio = unmatched_ratio(
        generated_endpoint_times,
        synchronized_endpoint_times,
    )
    synchronized_to_generated_ratio = unmatched_ratio(
        synchronized_endpoint_times,
        generated_endpoint_times,
    )
    observed_desynchronized_ratio = min(
        generated_to_synchronized_ratio,
        synchronized_to_generated_ratio,
    )
    if observed_desynchronized_ratio <= minimum_desynchronized_ratio:
        raise RuntimeError(
            "Condition 5 could not create a sufficiently desynchronized trajectory: "
            f"observed={observed_desynchronized_ratio:.1%}, "
            f"required>{minimum_desynchronized_ratio:.1%}, "
            f"endpoint_tolerance={endpoint_desync_tolerance_s:.3f}s. "
            "Widen condition_5 stroke duration range or lower the endpoint tolerance."
        )

    result = [
        replace(
            frame,
            focus_x_mm=0.5 * frame.length_mm * float(position),
            stroke_position_unit=float(position),
            stroke_direction=float(direction_value),
            onset_event=bool(onset),
        )
        for frame, position, direction_value, onset in zip(
            source_frames,
            positions,
            directions,
            onset_events,
        )
    ]
    print(
        "Condition 5 randomized trajectory:",
        f"seed={random_seed}",
        f"stroke_duration={minimum_duration_s:.3f}..{maximum_duration_s:.3f}s",
        f"actual_cycle_hz={cycle_frequency_text}",
        f"strokes={len(stroke_durations)}",
        f"initial_hold={initial_hold_s:.3f}s",
        f"total={duration_s:.3f}s",
        f"endpoint_desync={observed_desynchronized_ratio:.1%}",
        f"required>{minimum_desynchronized_ratio:.1%}",
        f"tolerance={endpoint_desync_tolerance_s:.3f}s",
    )
    return result


class SimulatedFrictionAUTD:
    """Terminal-only playback target.

    中文：没有 AUTD 时使用，单行动态打印当前焦点参数。
    English: Use without AUTD hardware; prints current focus parameters on one line.
    """

    def __init__(self, settings: Settings, timeline: MotionTimeline) -> None:
        self.settings = settings
        self.timeline = timeline
        self.timing: FociStmTiming | None = None

    def __enter__(self) -> "SimulatedFrictionAUTD":
        print("SIM mode: AUTD hardware is not opened.")
        return self

    def __exit__(self, _exc_type: object, _exc: object, _tb: object) -> None:
        self.close()

    def preload(self, start_s: float, duration_s: float) -> FociStmTiming:
        frames, self.timing = build_full_trajectory(
            self.timeline,
            start_s,
            duration_s,
            self.settings.foci_stm_sampling_hz,
            self.settings,
        )
        positions = np.asarray(
            [0.5 * self.settings.stroke_distance_mm * frame.stroke_position_unit for frame in frames]
        )
        print(
            "SIM FociSTM prepared:",
            f"points={self.timing.frame_count}",
            f"sampling_hz={self.timing.sampling_hz}",
            f"duration={self.timing.duration_s:.3f}s",
            f"x={positions.min():.1f}..{positions.max():.1f}mm",
        )
        return self.timing

    def schedule_start(self, lead_s: float) -> float:
        return time.perf_counter() + max(0.0, lead_s)

    def close(self) -> None:
        print("\nSIM stopped.")


class RealFrictionAUTD:
    """Drive the unchanged 18-device geometry through firmware-0.13 UDP.

    Devices 0..8 render the right trajectory and devices 9..17 render the left
    trajectory. The complete path is preloaded once as FociSTM and then runs
    entirely on the AUTD hardware clock.
    """

    def __init__(self, settings: Settings, timeline: MotionTimeline) -> None:
        self.settings = settings
        self.timeline = timeline
        self.autd = None
        self.realsense: RealSenseTrackerPair | None = None
        self.timing: FociStmTiming | None = None
        self.realsense_fallback_warned = False

    def __enter__(self) -> "RealFrictionAUTD":
        from autd_manager import AUTDManager

        try:
            self.autd = AUTDManager(
                iface=self.settings.autd_iface,
                response_timeout_ms=self.settings.response_timeout_ms,
            )
            if self.settings.realsense_enabled:
                self.realsense = RealSenseTrackerPair(self.settings.realsense_startup_timeout_s)
                self.realsense.__enter__()
            return self
        except BaseException:
            self.close()
            raise

    def __exit__(self, _exc_type: object, _exc: object, _tb: object) -> None:
        self.close()

    def preload(self, start_s: float, duration_s: float) -> FociStmTiming:
        if self.autd is None:
            raise RuntimeError("AUTD controller is not opened.")

        frames, self.timing = build_full_trajectory(
            self.timeline,
            start_s,
            duration_s,
            self.settings.foci_stm_sampling_hz,
            self.settings,
        )
        points_right, points_left = self._trajectory_points(frames)

        print(
            "Preloading complete FociSTM:",
            f"points={self.timing.frame_count}",
            f"sampling_hz={self.timing.sampling_hz}",
            f"duration={self.timing.duration_s:.3f}s",
        )
        upload_started_at = time.perf_counter()
        self.autd.preload_foci_stm(
            points_right,
            points_left,
            sampling_hz=self.timing.sampling_hz,
            active_side=self.settings.active_side,
            intensity=MAX_AUTD_INTENSITY,
        )
        print(f"FociSTM preload complete: upload_time={time.perf_counter() - upload_started_at:.3f}s")
        return self.timing

    def schedule_start(self, lead_s: float) -> float:
        if self.autd is None or self.timing is None:
            raise RuntimeError("FociSTM must be preloaded before it can start.")

        return self.autd.schedule_foci_stm_start(lead_s)

    def close(self) -> None:
        if self.realsense is not None:
            self.realsense.close()
            self.realsense = None
        if self.autd is None:
            return
        autd = self.autd
        self.autd = None
        try:
            try:
                autd.stop()
            except Exception as exc:  # noqa: BLE001 - cleanup must still close UDP.
                print(f"\nAUTD stop warning: {exc}")
        finally:
            try:
                autd.close()
            except Exception as exc:  # noqa: BLE001 - report cleanup transport errors.
                print(f"\nAUTD close warning: {exc}")
            print("AUTD stopped.")

    def _trajectory_points(
        self,
        frames: list[MotionFrame],
    ) -> tuple[list[np.ndarray], list[np.ndarray]]:
        import config

        detected_paths = self._current_realsense_paths(config)
        points_right: list[np.ndarray] = []
        points_left: list[np.ndarray] = []
        for frame in frames:
            x = 0.5 * self.settings.stroke_distance_mm * frame.stroke_position_unit
            if detected_paths is None:
                z = self.settings.fixed_arm_z_mm
                point_right = np.array(
                    [
                        self.settings.right_center_x_mm + x,
                        self.settings.right_center_y_mm,
                        z,
                    ],
                    dtype=np.float64,
                ) + config.DEVICE_CENTER_RIGHT
                point_left = np.array(
                    [
                        self.settings.left_center_x_mm + x,
                        self.settings.left_center_y_mm,
                        z,
                    ],
                    dtype=np.float64,
                ) + config.DEVICE_CENTER_LEFT
            else:
                path_right, path_left = detected_paths
                point_right = friction_point_on_polyline(
                    path_right,
                    frame.stroke_position_unit,
                    self.settings.stroke_distance_mm,
                )
                point_left = friction_point_on_polyline(
                    path_left,
                    frame.stroke_position_unit,
                    self.settings.stroke_distance_mm,
                )
            points_right.append(point_right)
            points_left.append(point_left)
        return points_right, points_left

    def _current_realsense_paths(self, config_module: Any) -> tuple[np.ndarray, np.ndarray] | None:
        if self.realsense is None:
            return None

        right_positions, left_positions = self.realsense.get_paths()
        right_path = valid_realsense_path(right_positions)
        left_path = valid_realsense_path(left_positions)
        if right_path is None or left_path is None:
            if not self.realsense_fallback_warned:
                print("\nRealSense is running, but no valid arm path is available yet. Using fixed fallback centers.")
                self.realsense_fallback_warned = True
            return None

        right_path = right_path + config_module.DEVICE_CENTER_RIGHT
        left_path = left_path + config_module.DEVICE_CENTER_LEFT
        right_path[:, 2] -= config_module.Z_OFFSET
        left_path[:, 2] -= config_module.Z_OFFSET
        return right_path, left_path

def valid_realsense_path(positions: list[np.ndarray]) -> np.ndarray | None:
    if not positions:
        return None

    path = np.asarray(positions, dtype=np.float64)
    if path.ndim != 2 or path.shape[0] < 2 or path.shape[1] < 3:
        return None

    path = path[np.isfinite(path).all(axis=1)]
    path = path[path[:, 2] > 0.0]
    if len(path) < 2:
        return None
    if np.linalg.norm(path[-1] - path[0]) < 1e-6:
        return None
    return path[:, :3]


def friction_point_on_polyline(path: np.ndarray, stroke_position_unit: float, stroke_length_mm: float) -> np.ndarray:
    deltas = np.diff(path, axis=0)
    segment_lengths = np.linalg.norm(deltas, axis=1)
    valid = segment_lengths > 1e-6
    if not np.any(valid):
        return path[0].copy()

    deltas = deltas[valid]
    segment_lengths = segment_lengths[valid]
    start_points = path[:-1][valid]
    cumulative = np.concatenate(([0.0], np.cumsum(segment_lengths)))
    total_length = float(cumulative[-1])

    stroke = min(max(1.0, float(stroke_length_mm)), total_length)
    center_s = 0.5 * total_length
    position_unit = float(np.clip(stroke_position_unit, -1.0, 1.0))
    s = np.clip(center_s + 0.5 * stroke * position_unit, 0.0, total_length)
    index = min(np.searchsorted(cumulative, s, side="right") - 1, len(segment_lengths) - 1)
    local_s = s - cumulative[index]
    ratio = local_s / segment_lengths[index]
    return start_points[index] + deltas[index] * ratio


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read friction_motion.json, drive AUTD focus motion, and play audio in sync.",
    )
    parser.add_argument(
        "experiment_mode",
        nargs="?",
        type=int,
        choices=(1, 2, 3, 4, 5),
        default=3,
        help=(
            "1=audio only, 2=AUTD only, 3=synchronized, "
            "4=AUTD delayed 500 ms, 5=randomized AUTD stroke timing."
        ),
    )
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="TOML config path.")
    parser.add_argument("--mode", choices=["real", "simulate"], default="", help="Override config playback.mode.")
    parser.add_argument("--json", default="", help="Override config paths.motion_json.")
    parser.add_argument("--wav", default="", help="Override config paths.audio_wav or JSON source_path.")
    parser.add_argument("--start-s", type=float, default=None, help="Override playback.start_s.")
    parser.add_argument("--duration-s", type=float, default=None, help="Override playback.duration_s.")
    parser.add_argument(
        "--iface",
        default=None,
        help="Override autd.iface with a Windows Ethernet adapter name.",
    )
    parser.add_argument("--no-audio", action="store_true", help="Run haptics without synchronized audio.")
    parser.add_argument("--no-loop", action="store_true", help="Play once instead of repeating.")
    parser.add_argument("--realsense", dest="realsense", action="store_true", default=None, help="Force RealSense tracking on.")
    parser.add_argument("--no-realsense", dest="realsense", action="store_false", help="Run without RealSense tracking.")
    parser.add_argument("--list-audio-devices", action="store_true", help="Print sounddevice output devices.")
    return parser.parse_args()


def load_settings(args: argparse.Namespace) -> Settings:
    config_path = resolve_path(Path(args.config), base=SCRIPT_DIR)
    config = read_toml(config_path)
    paths = config.get("paths", {})
    playback = config.get("playback", {})
    autd = config.get("autd", {})
    realsense = config.get("realsense", {})
    audio = config.get("audio", {})
    condition_5 = config.get("condition_5", {})

    motion_json_value = args.json or str(paths.get("motion_json", ""))
    if not motion_json_value:
        raise SystemExit("No motion JSON configured. Set paths.motion_json in config.toml.")
    motion_json = resolve_path(Path(motion_json_value), base=SCRIPT_DIR)

    with motion_json.open("r", encoding="utf-8") as handle:
        motion_data = json.load(handle)

    audio_value = args.wav or str(paths.get("audio_wav", "")) or str(motion_data.get("source_path", ""))
    if not audio_value:
        raise SystemExit("No audio WAV configured and JSON has no source_path.")
    audio_wav = resolve_existing_path(Path(audio_value), bases=[Path.cwd(), SCRIPT_DIR, PROJECT_ROOT])

    mode = args.mode or str(playback.get("mode", "real"))
    if mode not in {"real", "simulate"}:
        raise SystemExit(f"Invalid playback.mode={mode!r}; use real or simulate.")

    experiment_mode = int(args.experiment_mode)
    sync_audio = experiment_mode in {1, 3, 4, 5} and not args.no_audio
    if experiment_mode == 1 and args.no_audio:
        raise SystemExit("Experiment mode 1 requires audio; remove --no-audio.")
    realsense_enabled = bool(realsense.get("enabled", False)) if args.realsense is None else bool(args.realsense)
    if mode == "simulate" and args.realsense is None:
        realsense_enabled = False
    active_side = str(autd.get("active_side", "left")).strip().lower()
    if active_side not in {"left", "right", "both"}:
        raise SystemExit(
            f"Invalid autd.active_side={active_side!r}; use left, right, or both."
        )
    autd_iface_value = args.iface if args.iface is not None else autd.get("iface", "")
    autd_iface = str(autd_iface_value).strip() or None
    condition_5_min_duration = max(
        0.05,
        float(condition_5.get("min_stroke_duration_s", 0.30)),
    )
    condition_5_max_duration = max(
        0.05,
        float(condition_5.get("max_stroke_duration_s", 1.80)),
    )
    if condition_5_min_duration > condition_5_max_duration:
        raise SystemExit(
            "condition_5.min_stroke_duration_s must be less than or equal to "
            "condition_5.max_stroke_duration_s."
        )
    condition_5_endpoint_tolerance = max(
        0.0,
        float(condition_5.get("endpoint_desync_tolerance_s", 0.15)),
    )
    condition_5_minimum_ratio = float(
        condition_5.get("minimum_desynchronized_endpoint_ratio", 0.80)
    )
    if not 0.0 <= condition_5_minimum_ratio < 1.0:
        raise SystemExit(
            "condition_5.minimum_desynchronized_endpoint_ratio must be in [0.0, 1.0)."
        )
    return Settings(
        motion_json=motion_json,
        audio_wav=audio_wav,
        mode=mode,
        experiment_mode=experiment_mode,
        autd_start_delay_s=0.5 if experiment_mode == 4 else 0.0,
        start_s=float(playback.get("start_s", 0.0) if args.start_s is None else args.start_s),
        duration_s=float(playback.get("duration_s", 0.0) if args.duration_s is None else args.duration_s),
        sync_audio=sync_audio,
        loop_enabled=bool(playback.get("loop", True)) and not args.no_loop,
        loop_interval_s=max(0.0, float(playback.get("loop_interval_s", 0.5))),
        foci_stm_sampling_hz=validate_foci_stm_sampling_hz(
            int(autd.get("foci_stm_sampling_hz", 200))
        ),
        stroke_distance_mm=max(1.0, float(autd.get("stroke_distance_mm", 150.0))),
        active_side=active_side,
        response_timeout_ms=max(1, int(autd.get("response_timeout_ms", 1000))),
        autd_iface=autd_iface,
        base_z_mm=float(autd.get("base_z_mm", 250.0)),
        fixed_arm_z_mm=float(autd.get("fixed_arm_z_mm", 300.0)),
        right_center_x_mm=float(autd.get("right_center_x_mm", 0.0)),
        right_center_y_mm=float(autd.get("right_center_y_mm", 100.0)),
        left_center_x_mm=float(autd.get("left_center_x_mm", 0.0)),
        left_center_y_mm=float(autd.get("left_center_y_mm", -100.0)),
        realsense_enabled=realsense_enabled,
        realsense_startup_timeout_s=max(0.0, float(realsense.get("startup_timeout_s", 0.0))),
        audio_device=normalize_audio_device(audio.get("device", None)),
        audio_backend=str(audio.get("backend", "auto")).strip().lower() or "auto",
        audio_volume=max(0.0, float(audio.get("volume", 1.0))),
        audio_pan=float(np.clip(float(audio.get("pan", 0.0)), -1.0, 1.0)),
        condition_5_min_stroke_duration_s=condition_5_min_duration,
        condition_5_max_stroke_duration_s=condition_5_max_duration,
        condition_5_random_seed=int(condition_5.get("random_seed", 5)),
        condition_5_endpoint_desync_tolerance_s=condition_5_endpoint_tolerance,
        condition_5_minimum_desynchronized_ratio=condition_5_minimum_ratio,
    )


def read_toml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("rb") as handle:
        return tomllib.load(handle)


def validate_foci_stm_sampling_hz(value: int) -> int:
    sampling_hz = int(value)
    if sampling_hz <= 0 or ULTRASOUND_FREQ_HZ % sampling_hz != 0:
        raise SystemExit(
            "autd.foci_stm_sampling_hz must be a positive integer divisor "
            f"of {ULTRASOUND_FREQ_HZ}; received {sampling_hz}."
        )
    return sampling_hz


def resolve_path(path: Path, *, base: Path) -> Path:
    if path.is_absolute():
        return path
    return (base / path).resolve()


def resolve_existing_path(path: Path, *, bases: list[Path]) -> Path:
    if path.is_absolute():
        return path
    for base in bases:
        candidate = (base / path).resolve()
        if candidate.exists():
            return candidate
    return (bases[0] / path).resolve()


def normalize_audio_device(device: int | str | None) -> int | str | None:
    if device is None:
        return None
    if isinstance(device, int):
        return device
    value = str(device).strip()
    if value == "":
        return None
    if value.isdecimal():
        return int(value)
    return value


def load_wav_pcm(path: Path) -> tuple[np.ndarray, int, int]:
    import warnings

    from scipy.io import wavfile

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", wavfile.WavFileWarning)
        sample_rate, source = wavfile.read(str(path))

    channels = 1 if source.ndim == 1 else int(source.shape[1])
    if np.issubdtype(source.dtype, np.floating):
        data = source.astype(np.float32)
    elif source.dtype == np.uint8:
        data = (source.astype(np.float32) - 128.0) / 128.0
    elif np.issubdtype(source.dtype, np.signedinteger):
        scale = float(2 ** (8 * source.dtype.itemsize - 1))
        data = source.astype(np.float32) / scale
    else:
        raise RuntimeError(f"Unsupported WAV sample type: {source.dtype}")

    if data.ndim == 1:
        data = data.reshape(-1, 1)
    return data, int(sample_rate), channels


def read_wav_duration_s(path: Path) -> float:
    import warnings

    from scipy.io import wavfile

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", wavfile.WavFileWarning)
        sample_rate, source = wavfile.read(str(path), mmap=True)
    return len(source) / sample_rate if sample_rate > 0 else 0.0


def adapt_channels(samples: np.ndarray, output_channels: int) -> np.ndarray:
    if samples.ndim == 1:
        samples = samples.reshape(-1, 1)
    source_channels = samples.shape[1]
    if source_channels == output_channels:
        return samples
    if source_channels == 1 and output_channels == 2:
        return np.repeat(samples, 2, axis=1)
    if source_channels > output_channels:
        return samples[:, :output_channels]
    padding = np.zeros((len(samples), output_channels - source_channels), dtype=np.float32)
    return np.concatenate([samples, padding], axis=1)


def apply_stereo_pan(samples: np.ndarray, pan: float) -> np.ndarray:
    """Apply linear stereo pan: -1 is left-only, 0 is unchanged, +1 is right-only."""

    if samples.ndim != 2 or samples.shape[1] < 2:
        return samples
    pan = float(np.clip(pan, -1.0, 1.0))
    result = samples.copy()
    result[:, 0] *= 1.0 if pan <= 0.0 else 1.0 - pan
    result[:, 1] *= 1.0 if pan >= 0.0 else 1.0 + pan
    return result


def resample_audio(
    samples: np.ndarray,
    *,
    source_sample_rate: int,
    output_sample_rate: int,
) -> np.ndarray:
    if source_sample_rate == output_sample_rate:
        return samples
    from math import gcd

    from scipy.signal import resample_poly

    divisor = gcd(source_sample_rate, output_sample_rate)
    return resample_poly(
        samples,
        output_sample_rate // divisor,
        source_sample_rate // divisor,
        axis=0,
    ).astype(np.float32)


def compute_run_duration(settings: Settings, timeline: MotionTimeline, audio_duration_s: float | None) -> float:
    remaining_timeline = max(0.0, timeline.duration_s - settings.start_s)
    candidates = [remaining_timeline]
    if audio_duration_s is not None and audio_duration_s > 0:
        candidates.append(max(0.0, audio_duration_s - settings.start_s))
    natural_duration = min(candidates)
    if settings.duration_s > 0:
        return min(settings.duration_s, natural_duration)
    return natural_duration


def run_audio_only(
    settings: Settings,
    timeline: MotionTimeline,
    audio_player: SoundDeviceAudioPlayer | AfplayAudioPlayer,
) -> None:
    run_duration = compute_run_duration(settings, timeline, audio_player.duration_s)
    if run_duration <= 0:
        raise SystemExit("Nothing to play: start_s is beyond the audio duration.")

    output_latency_s = (
        audio_player.output_latency_s
        if isinstance(audio_player, SoundDeviceAudioPlayer)
        else 0.0
    )
    audio_player.start(settings.start_s)
    start_wall = time.perf_counter()
    print(
        "Experiment mode 1:",
        "audio only",
        f"start={settings.start_s:.3f}s",
        f"duration={run_duration:.3f}s",
    )
    try:
        while time.perf_counter() - start_wall < run_duration + output_latency_s:
            if audio_has_finished(audio_player):
                break
            time.sleep(0.002)
    except KeyboardInterrupt:
        print("\nStopping audio playback...")
        raise


def wait_until(deadline: float) -> None:
    while True:
        remaining = deadline - time.perf_counter()
        if remaining <= 0.0:
            return
        time.sleep(min(0.002, remaining))


def start_preloaded_haptics_and_audio(
    settings: Settings,
    controller: RealFrictionAUTD | SimulatedFrictionAUTD,
    audio_player: SoundDeviceAudioPlayer | AfplayAudioPlayer | None,
) -> tuple[float | None, float]:
    """Schedule the preloaded FociSTM and align audio to its hardware start."""

    transition_safety_lead_s = max(
        1.0,
        settings.response_timeout_ms / 1000.0 + 0.25,
    )
    if audio_player is None:
        haptic_start_wall = controller.schedule_start(transition_safety_lead_s)
        print(
            "FociSTM scheduled for AUTD-only playback:",
            f"starts_in={max(0.0, haptic_start_wall - time.perf_counter()):.3f}s",
        )
        return None, haptic_start_wall

    output_latency_s = (
        audio_player.output_latency_s
        if isinstance(audio_player, SoundDeviceAudioPlayer)
        else 0.0
    )
    schedule_lead_s = max(
        transition_safety_lead_s,
        output_latency_s + settings.autd_start_delay_s + 0.25,
    )
    haptic_start_wall = controller.schedule_start(schedule_lead_s)
    audio_call_deadline = (
        haptic_start_wall
        - settings.autd_start_delay_s
        - output_latency_s
    )
    if audio_call_deadline <= time.perf_counter():
        raise RuntimeError("Not enough time remains to align audio with the scheduled FociSTM start.")
    wait_until(audio_call_deadline)
    audio_player.start(settings.start_s)
    audio_call_wall = time.perf_counter()
    physical_audio_start = audio_call_wall + output_latency_s
    estimated_offset_s = haptic_start_wall - physical_audio_start
    print(
        "Scheduled sync:",
        f"target_autd_delay={settings.autd_start_delay_s:.3f}s",
        f"estimated_autd_delay={estimated_offset_s:.3f}s",
        f"audio_latency={output_latency_s:.3f}s",
    )
    return physical_audio_start, haptic_start_wall


def run_playback(
    settings: Settings,
    timeline: MotionTimeline,
    audio_player: SoundDeviceAudioPlayer | AfplayAudioPlayer | None,
) -> None:
    controller: RealFrictionAUTD | SimulatedFrictionAUTD
    controller = (
        SimulatedFrictionAUTD(settings, timeline)
        if settings.mode == "simulate"
        else RealFrictionAUTD(settings, timeline)
    )

    audio_duration = None if audio_player is None else audio_player.duration_s
    run_duration = compute_run_duration(settings, timeline, audio_duration)
    if run_duration <= 0:
        raise SystemExit("Nothing to play: start_s is beyond the audio or timeline duration.")

    with controller:
        timing = controller.preload(settings.start_s, run_duration)
        physical_audio_start, haptic_start_wall = start_preloaded_haptics_and_audio(
            settings,
            controller,
            audio_player,
        )

        print(
            "Synchronized playback:",
            f"experiment_mode={settings.experiment_mode}",
            f"mode={settings.mode}",
            f"motion={settings.motion_json.name}",
            f"audio={settings.audio_wav.name if audio_player is not None else 'disabled'}",
            f"start={settings.start_s:.3f}s",
            f"duration={run_duration:.3f}s",
            f"autd_delay={settings.autd_start_delay_s:.3f}s",
            "stm=FociSTM",
            "upload=complete-path-once",
            f"points={timing.frame_count}",
            f"sampling_hz={timing.sampling_hz}",
            f"realsense={'on' if settings.realsense_enabled else 'off'}",
            f"autd_side={settings.active_side}",
            f"intensity={MAX_AUTD_INTENSITY}",
            f"stroke_distance={settings.stroke_distance_mm:.1f}mm",
        )

        try:
            finish_wall = haptic_start_wall + timing.duration_s
            if physical_audio_start is not None:
                finish_wall = max(finish_wall, physical_audio_start + run_duration)
            wait_until(finish_wall)
        except KeyboardInterrupt:
            print("\nStopping synchronized playback...")
            raise


def main() -> None:
    args = parse_args()
    if args.list_audio_devices:
        SoundDeviceAudioPlayer.list_devices()
        return

    settings = load_settings(args)
    timeline = MotionTimeline.load(settings.motion_json)

    print(
        "Loaded motion:",
        f"json={settings.motion_json}",
        f"audio={settings.audio_wav}",
        f"duration={timeline.duration_s:.3f}s",
    )
    print(
        "Experiment condition:",
        {
            1: "1 - audio only",
            2: "2 - AUTD only",
            3: "3 - synchronized audio + AUTD",
            4: "4 - audio + AUTD delayed 500 ms",
            5: "5 - audio + randomized-timing AUTD",
        }[settings.experiment_mode],
    )

    cycle = 1
    while True:
        print(f"Playback cycle {cycle}.")
        try:
            if settings.sync_audio:
                audio_player: SoundDeviceAudioPlayer | AfplayAudioPlayer
                run_duration = compute_run_duration(
                    settings,
                    timeline,
                    read_wav_duration_s(settings.audio_wav),
                )
                backend = choose_audio_backend(settings)
                if backend == "afplay":
                    audio_player = AfplayAudioPlayer(
                        settings.audio_wav,
                        volume=settings.audio_volume,
                        duration_s=run_duration,
                    )
                elif backend == "sounddevice":
                    audio_player = SoundDeviceAudioPlayer(
                        settings.audio_wav,
                        device=settings.audio_device,
                        volume=settings.audio_volume,
                        pan=settings.audio_pan,
                    )
                else:
                    raise SystemExit(
                        f"Invalid audio.backend={settings.audio_backend!r}; "
                        "use afplay, sounddevice, or auto."
                    )

                with audio_player:
                    if settings.experiment_mode == 1:
                        run_audio_only(settings, timeline, audio_player)
                    else:
                        run_playback(settings, timeline, audio_player)
            else:
                run_playback(settings, timeline, None)
        except KeyboardInterrupt:
            print("Loop playback stopped.")
            return

        if not settings.loop_enabled:
            return

        print(
            f"Playback cycle {cycle} complete. "
            f"Restarting in {settings.loop_interval_s:.1f}s..."
        )
        try:
            time.sleep(settings.loop_interval_s)
        except KeyboardInterrupt:
            print("\nLoop playback stopped.")
            return
        cycle += 1


def audio_has_finished(audio_player: SoundDeviceAudioPlayer | AfplayAudioPlayer) -> bool:
    if isinstance(audio_player, SoundDeviceAudioPlayer):
        if not audio_player.finished.is_set():
            return False
        if audio_player.finished_queued_at is None:
            return True
        return (
            time.perf_counter() - audio_player.finished_queued_at
            >= audio_player.output_latency_s
        )
    if isinstance(audio_player, AfplayAudioPlayer) and audio_player.process is not None:
        return_code = audio_player.process.poll()
        if return_code is not None:
            if return_code != 0 and audio_player.process.stderr is not None:
                stderr = audio_player.process.stderr.read().decode("utf-8", errors="replace").strip()
                if stderr:
                    print(f"\nafplay exited with code {return_code}: {stderr}")
            audio_player.finished.set()
            return True
    return audio_player.finished.is_set()


def choose_audio_backend(settings: Settings) -> str:
    backend = settings.audio_backend
    if backend == "auto":
        backend = "afplay" if shutil.which("afplay") is not None else "sounddevice"
    if backend == "afplay" and abs(settings.audio_pan) > 1e-9:
        print("audio.pan is set; using sounddevice for stereo panning.")
        return "sounddevice"
    if backend == "afplay" and settings.start_s > 0.001:
        print("audio.backend=afplay cannot start from offset; using sounddevice instead.")
        return "sounddevice"
    if backend == "afplay" and settings.audio_device is not None:
        print("audio.device is set; using sounddevice so the requested device can be used.")
        return "sounddevice"
    return backend


if __name__ == "__main__":
    main()
