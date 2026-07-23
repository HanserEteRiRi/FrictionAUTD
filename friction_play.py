"""Play analyzed friction motion on AUTD with synchronized audio.

中文：
    这是 FrictionAUTD 的新控制入口。它读取 friction_analyze.py 生成的
    *_friction_motion.json，把每一帧里的 intensity / focus_x_mm / length_mm /
    height_mm 转换成 UltraSleep 18 台阵列上的左右同步 GainSTM，
    并在第一帧触觉发送成功后立刻开始播放同一段音频。

English:
    This is the compact playback controller for FrictionAUTD. It reads the
    *_friction_motion.json produced by friction_analyze.py, maps every frame's
    intensity / focus_x_mm / length_mm / height_mm to synchronized
    left/right GainSTM sequences on UltraSleep's 18-device geometry, and starts
    audio playback immediately after the first haptic frame is sent.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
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
class StmTiming:
    """AUTD-compatible STM timing.

    中文：AUTD 要求 STM 采样频率能整除 40 kHz，所以不能随便发送 cycle_hz。
    English: AUTD requires STM sampling frequency to divide 40 kHz exactly.
    """

    frame_count: int
    sampling_hz: int
    divide: int
    cycle_hz: float


@dataclass(frozen=True)
class Settings:
    motion_json: Path
    audio_wav: Path
    mode: str
    experiment_mode: int
    autd_start_delay_s: float
    start_s: float
    duration_s: float
    update_hz: float
    sync_audio: bool
    loop_enabled: bool
    loop_interval_s: float
    preferred_frames: int
    stroke_distance_mm: float
    active_side: str
    max_consecutive_failures: int
    response_timeout_ms: int
    expected_send_latency_s: float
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


_SEND_SLOW_WARNING_PRINTED = False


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
        """Sample a short future segment for one AUTD GainSTM upload."""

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


class SimulatedFrictionAUTD:
    """Terminal-only playback target.

    中文：没有 AUTD 时使用，单行动态打印当前焦点参数。
    English: Use without AUTD hardware; prints current focus parameters on one line.
    """

    def __init__(self, settings: Settings, timeline: MotionTimeline) -> None:
        self.settings = settings
        self.timeline = timeline

    def __enter__(self) -> "SimulatedFrictionAUTD":
        print("SIM mode: AUTD hardware is not opened.")
        return self

    def __exit__(self, _exc_type: object, _exc: object, _tb: object) -> None:
        self.close()

    def send(self, frame: MotionFrame, _audio_time_s: float) -> bool:
        x = 0.5 * self.settings.stroke_distance_mm * frame.stroke_position_unit
        line = (
            f"\rSIM t={frame.time_s:6.2f}s "
            f"I={MAX_AUTD_INTENSITY:3d} "
            f"x={x:7.2f}mm "
            f"dir={frame.stroke_direction:+.0f} "
            f"onset={'*' if frame.onset_event else ' '} "
            f"length={self.settings.stroke_distance_mm:5.1f}mm "
            f"height={frame.height_mm:5.1f}mm"
        )
        print(line, end="", flush=True)
        return True

    def close(self) -> None:
        print("\nSIM stopped.")


class RealFrictionAUTD:
    """Drive UltraSleep's unchanged 18-device geometry from friction frames.

    Devices 0..8 render the right trajectory and devices 9..17 render the left
    trajectory. Both GainSTM sequences share timing and phase, so the two
    friction strokes start and move together.
    """

    def __init__(self, settings: Settings, timeline: MotionTimeline) -> None:
        self.settings = settings
        self.timeline = timeline
        self.autd = None
        self.realsense: RealSenseTrackerPair | None = None
        self.last_frame: MotionFrame | None = None
        self.last_timing: StmTiming | None = None
        self.send_latency_s = settings.expected_send_latency_s
        self.send_observations = 0
        self.realsense_fallback_warned = False

    def __enter__(self) -> "RealFrictionAUTD":
        import config
        from autd_manager import AUTDManager

        try:
            self.autd = AUTDManager(
                link=config.LINK,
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

    def send(self, frame: MotionFrame, audio_time_s: float) -> bool:
        if self.autd is None:
            raise RuntimeError("AUTD controller is not opened.")

        segment_duration_s = (1.0 / self.settings.update_hz) + self.send_latency_s
        timing = choose_stm_timing(
            1.0 / max(1e-6, segment_duration_s),
            self.settings.preferred_frames,
        )
        segment_duration_s = 1.0 / max(1e-6, timing.cycle_hz)
        frames = self.timeline.sample_many(audio_time_s, segment_duration_s, timing.frame_count)
        gain_right, gain_left = self._make_gain_stms(frames, timing)
        ok = self._send_gains(
            gain_right,
            gain_left,
            label=(
                f"t={frame.time_s:.2f}s "
                f"I={MAX_AUTD_INTENSITY} "
                f"x={0.5 * self.settings.stroke_distance_mm * frame.stroke_position_unit:.1f}"
            ),
        )
        if ok:
            self.last_frame = frame
            self.last_timing = timing
        return ok

    def observe_send_duration(self, duration_s: float) -> None:
        duration_s = max(0.0, float(duration_s))
        self.send_observations += 1
        self.send_latency_s = 0.7 * self.send_latency_s + 0.3 * duration_s
        if self.send_observations == 1:
            print(
                "AUTD sync calibrated:",
                f"measured_send={duration_s:.3f}s",
                f"prediction={self.send_latency_s:.3f}s",
            )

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
            except Exception as exc:  # noqa: BLE001 - cleanup must still close TwinCAT.
                print(f"\nAUTD stop warning: {exc}")
        finally:
            try:
                autd.close()
            except Exception as exc:  # noqa: BLE001 - report cleanup transport errors.
                print(f"\nAUTD close warning: {exc}")
            print("AUTD stopped.")

    def _make_gain_stms(self, frames: list[MotionFrame], timing: StmTiming) -> tuple[Any, Any]:
        import config
        from pyautd3 import Focus, FocusOption, GainSTM, GainSTMMode, GainSTMOption, Hz
        try:
            from pyautd3 import EmitIntensity
        except ImportError:  # EmitIntensity was renamed to Intensity in pyautd3 >= 35.
            from pyautd3 import Intensity as EmitIntensity

        detected_paths = self._current_realsense_paths(config)

        gains_right = []
        gains_left = []
        for frame in frames:
            x = 0.5 * self.settings.stroke_distance_mm * frame.stroke_position_unit
            if detected_paths is None:
                z = self.settings.fixed_arm_z_mm
                point_right = (
                    np.array(
                        [
                            self.settings.right_center_x_mm + x,
                            self.settings.right_center_y_mm,
                            z,
                        ],
                        dtype=np.float64,
                    )
                    + config.DEVICE_CENTER_RIGHT
                )
                point_left = (
                    np.array(
                        [
                            self.settings.left_center_x_mm + x,
                            self.settings.left_center_y_mm,
                            z,
                        ],
                        dtype=np.float64,
                    )
                    + config.DEVICE_CENTER_LEFT
                )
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
            option = FocusOption(intensity=EmitIntensity(MAX_AUTD_INTENSITY))
            gains_right.append(Focus(point_right, option=option))
            gains_left.append(Focus(point_left, option=option))

        # Match UltraSleep: full phase/intensity STM with maximum focus intensity.
        stm_option = GainSTMOption(mode=GainSTMMode.PhaseIntensityFull)
        return (
            GainSTM(gains=gains_right, config=timing.cycle_hz * Hz, option=stm_option),
            GainSTM(gains=gains_left, config=timing.cycle_hz * Hz, option=stm_option),
        )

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

    def _send_gains(self, gain_right: Any, gain_left: Any, *, label: str) -> bool:
        from pyautd3 import Static
        from pyautd3.gain import Null

        assert self.autd is not None
        right_output = Null() if self.settings.active_side == "left" else gain_right
        left_output = Null() if self.settings.active_side == "right" else gain_left
        try:
            self.autd.perform_double_irradiate(
                g1=right_output,
                g2=left_output,
                m=Static(),
            )
            return True
        except Exception as exc:  # noqa: BLE001 - pyautd3 raises several transport exceptions.
            print(f"\nAUTD send failed {label}: {exc}")
            return False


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
        choices=(1, 2, 3, 4),
        default=3,
        help="1=audio only, 2=AUTD only, 3=synchronized, 4=AUTD delayed 500 ms.",
    )
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="TOML config path.")
    parser.add_argument("--mode", choices=["real", "simulate"], default="", help="Override config playback.mode.")
    parser.add_argument("--json", default="", help="Override config paths.motion_json.")
    parser.add_argument("--wav", default="", help="Override config paths.audio_wav or JSON source_path.")
    parser.add_argument("--start-s", type=float, default=None, help="Override playback.start_s.")
    parser.add_argument("--duration-s", type=float, default=None, help="Override playback.duration_s.")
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
    sync_audio = experiment_mode in {1, 3, 4} and not args.no_audio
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
    return Settings(
        motion_json=motion_json,
        audio_wav=audio_wav,
        mode=mode,
        experiment_mode=experiment_mode,
        autd_start_delay_s=0.5 if experiment_mode == 4 else 0.0,
        start_s=float(playback.get("start_s", 0.0) if args.start_s is None else args.start_s),
        duration_s=float(playback.get("duration_s", 0.0) if args.duration_s is None else args.duration_s),
        update_hz=max(0.5, float(playback.get("update_hz", 8.0))),
        sync_audio=sync_audio,
        loop_enabled=bool(playback.get("loop", True)) and not args.no_loop,
        loop_interval_s=max(0.0, float(playback.get("loop_interval_s", 0.5))),
        preferred_frames=max(16, int(autd.get("preferred_frames", 96))),
        stroke_distance_mm=max(1.0, float(autd.get("stroke_distance_mm", 150.0))),
        active_side=active_side,
        max_consecutive_failures=max(1, int(autd.get("max_consecutive_failures", 5))),
        response_timeout_ms=max(1, int(autd.get("response_timeout_ms", 1000))),
        expected_send_latency_s=max(0.0, float(autd.get("expected_send_latency_s", 1.5))),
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
    )


def read_toml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("rb") as handle:
        return tomllib.load(handle)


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


def choose_stm_timing(requested_cycle_hz: float, preferred_frames: int) -> StmTiming:
    """Find a close STM loop frequency whose sampling rate divides 40 kHz."""

    requested = max(0.05, float(requested_cycle_hz))
    min_frames = max(16, preferred_frames - 64)
    max_frames = max(min_frames, preferred_frames + 96)
    valid_sampling_hz = [hz for hz in range(1, ULTRASOUND_FREQ_HZ + 1) if ULTRASOUND_FREQ_HZ % hz == 0]

    best: tuple[float, int, int, float] | None = None
    for frame_count in range(min_frames, max_frames + 1):
        for sampling_hz in valid_sampling_hz:
            cycle_hz = sampling_hz / frame_count
            if cycle_hz < 0.05 or cycle_hz > 8.0:
                continue
            relative_error = abs(cycle_hz - requested) / requested
            frame_penalty = abs(frame_count - preferred_frames) / max(1, preferred_frames) * 0.01
            score = relative_error + frame_penalty
            if best is None or score < best[0]:
                best = (score, frame_count, sampling_hz, cycle_hz)

    if best is None:
        sampling_hz = 64
        return StmTiming(
            frame_count=preferred_frames,
            sampling_hz=sampling_hz,
            divide=ULTRASOUND_FREQ_HZ // sampling_hz,
            cycle_hz=sampling_hz / preferred_frames,
        )

    _, frame_count, sampling_hz, cycle_hz = best
    return StmTiming(
        frame_count=frame_count,
        sampling_hz=sampling_hz,
        divide=ULTRASOUND_FREQ_HZ // sampling_hz,
        cycle_hz=cycle_hz,
    )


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


def start_haptics_and_audio(
    settings: Settings,
    controller: RealFrictionAUTD | SimulatedFrictionAUTD,
    first_frame: MotionFrame,
    audio_player: SoundDeviceAudioPlayer | AfplayAudioPlayer | None,
    update_period: float,
) -> float:
    """Start the first haptic upload and audio with the requested physical offset."""

    if audio_player is None:
        if not timed_send(controller, first_frame, settings.start_s, update_period):
            raise RuntimeError("Initial AUTD frame failed.")
        return time.perf_counter()

    if isinstance(controller, SimulatedFrictionAUTD):
        audio_player.start(settings.start_s)
        start_wall = time.perf_counter()
        if settings.autd_start_delay_s > 0:
            time.sleep(settings.autd_start_delay_s)
        if not timed_send(controller, first_frame, settings.start_s, update_period):
            raise RuntimeError("Initial simulated AUTD frame failed.")
        return start_wall

    result: dict[str, float | bool] = {}

    def upload_first_haptic_frame() -> None:
        result["ok"] = timed_send(
            controller,
            first_frame,
            settings.start_s,
            update_period,
        )
        result["finished_at"] = time.perf_counter()

    upload_started_at = time.perf_counter()
    upload_thread = threading.Thread(
        target=upload_first_haptic_frame,
        name="autd-initial-upload",
    )
    upload_thread.start()

    output_latency_s = (
        audio_player.output_latency_s
        if isinstance(audio_player, SoundDeviceAudioPlayer)
        else 0.0
    )
    audio_call_delay_s = max(
        0.0,
        controller.send_latency_s
        - settings.autd_start_delay_s
        - output_latency_s,
    )
    audio_deadline = upload_started_at + audio_call_delay_s
    try:
        while upload_thread.is_alive() and time.perf_counter() < audio_deadline:
            time.sleep(0.001)
        audio_player.start(settings.start_s)
        audio_start_wall = time.perf_counter()
    except BaseException:
        upload_thread.join()
        raise
    upload_thread.join()
    if not bool(result.get("ok", False)):
        raise RuntimeError("Initial AUTD frame failed after audio start.")

    haptic_started_at = float(result["finished_at"])
    physical_audio_start = audio_start_wall + output_latency_s
    measured_offset_s = haptic_started_at - physical_audio_start
    print(
        "Initial sync:",
        f"target_autd_delay={settings.autd_start_delay_s:.3f}s",
        f"measured_estimate={measured_offset_s:.3f}s",
        f"audio_latency={output_latency_s:.3f}s",
    )
    return audio_start_wall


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
    output_latency_s = (
        audio_player.output_latency_s
        if isinstance(audio_player, SoundDeviceAudioPlayer)
        else 0.0
    )
    total_run_duration = run_duration + max(
        settings.autd_start_delay_s,
        output_latency_s,
    )
    if run_duration <= 0:
        raise SystemExit("Nothing to play: start_s is beyond the audio or timeline duration.")

    update_period = 1.0 / settings.update_hz
    consecutive_failures = 0
    global _SEND_SLOW_WARNING_PRINTED

    with controller:
        first_frame = timeline.sample(settings.start_s)
        start_wall = start_haptics_and_audio(
            settings,
            controller,
            first_frame,
            audio_player,
            update_period,
        )
        next_update_s = settings.autd_start_delay_s + update_period

        print(
            "Synchronized playback:",
            f"experiment_mode={settings.experiment_mode}",
            f"mode={settings.mode}",
            f"motion={settings.motion_json.name}",
            f"audio={settings.audio_wav.name if audio_player is not None else 'disabled'}",
            f"start={settings.start_s:.3f}s",
            f"duration={run_duration:.3f}s",
            f"autd_delay={settings.autd_start_delay_s:.3f}s",
            f"update_hz={settings.update_hz:.2f}",
            f"realsense={'on' if settings.realsense_enabled else 'off'}",
            f"autd_side={settings.active_side}",
            f"intensity={MAX_AUTD_INTENSITY}",
            f"stroke_distance={settings.stroke_distance_mm:.1f}mm",
        )

        try:
            while True:
                elapsed = time.perf_counter() - start_wall
                if elapsed >= total_run_duration:
                    break
                if (
                    audio_player is not None
                    and settings.autd_start_delay_s <= 0.0
                    and audio_has_finished(audio_player)
                ):
                    break

                if elapsed >= next_update_s:
                    output_latency_s = (
                        audio_player.output_latency_s
                        if isinstance(audio_player, SoundDeviceAudioPlayer)
                        else 0.0
                    )
                    activation_delay_s = (
                        controller.send_latency_s
                        if isinstance(controller, RealFrictionAUTD)
                        else 0.0
                    )
                    audio_time = settings.start_s + max(
                        0.0,
                        elapsed
                        + activation_delay_s
                        - output_latency_s
                        - settings.autd_start_delay_s,
                    )
                    frame = timeline.sample(audio_time)
                    ok = timed_send(controller, frame, audio_time, update_period)
                    if ok:
                        consecutive_failures = 0
                    else:
                        consecutive_failures += 1
                        if consecutive_failures >= settings.max_consecutive_failures:
                            raise RuntimeError(
                                f"AUTD send failed {consecutive_failures} times in a row; stopping playback."
                            )

                    # A TwinCAT STM upload can take longer than one nominal
                    # update period. Do not immediately replay missed sends;
                    # UltraSleep likewise waits for the completed send before
                    # starting its next 1 Hz update.
                    next_update_s = (time.perf_counter() - start_wall) + update_period

                time.sleep(0.002)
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


def timed_send(
    controller: RealFrictionAUTD | SimulatedFrictionAUTD,
    frame: MotionFrame,
    audio_time_s: float,
    update_period_s: float,
) -> bool:
    global _SEND_SLOW_WARNING_PRINTED

    start = time.perf_counter()
    ok = controller.send(frame, audio_time_s)
    elapsed = time.perf_counter() - start
    if ok and isinstance(controller, RealFrictionAUTD):
        controller.observe_send_duration(elapsed)
    if (
        ok
        and not _SEND_SLOW_WARNING_PRINTED
        and not isinstance(controller, SimulatedFrictionAUTD)
        and elapsed > update_period_s * 0.8
    ):
        print(
            "\nWarning: AUTD send is slow:",
            f"send_time={elapsed:.3f}s",
            f"update_period={update_period_s:.3f}s.",
            "Lower playback.update_hz in config.toml if this repeats.",
        )
        _SEND_SLOW_WARNING_PRINTED = True
    return ok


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
