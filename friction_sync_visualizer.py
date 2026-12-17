"""Browser-based audio/focus synchronization inspector.

The browser audio element is the master clock.  On every animation frame the
page samples ``stroke_position_unit`` from the same motion JSON used by
``friction_play.py`` and maps it to the configured fixed AUTD stroke distance.

This tool never opens or sends data to AUTD hardware.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    import tomli as tomllib  # type: ignore[no-redef]


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = SCRIPT_DIR / "config.toml"


PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>FrictionAUTD 同步检查器</title>
  <style>
    :root {
      color-scheme: light dark;
      --bg: #f5f7fb;
      --panel: #ffffff;
      --text: #172033;
      --muted: #667085;
      --border: #d7dce5;
      --track: #a9b2c3;
      --accent: #e85d2a;
      --accent-soft: #ffe2d6;
      --focus-ring: #4b8df8;
    }
    @media (prefers-color-scheme: dark) {
      :root {
        --bg: #11151d;
        --panel: #1a202b;
        --text: #eef2f8;
        --muted: #a7b0c0;
        --border: #3a4352;
        --track: #738096;
        --accent: #ff8a5b;
        --accent-soft: #512b20;
        --focus-ring: #77a7ff;
      }
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-width: 320px;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    main {
      width: min(920px, calc(100% - 32px));
      margin: 32px auto;
    }
    h1 {
      margin: 0 0 8px;
      font-size: clamp(22px, 3vw, 32px);
      font-weight: 600;
    }
    .subtitle {
      margin: 0 0 24px;
      color: var(--muted);
    }
    .panel {
      border: 1px solid var(--border);
      border-radius: 16px;
      background: var(--panel);
      padding: clamp(20px, 4vw, 36px);
    }
    .readout {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      justify-content: space-between;
      gap: 12px 24px;
      margin-bottom: 34px;
    }
    .time {
      font-size: clamp(24px, 4vw, 38px);
      font-variant-numeric: tabular-nums;
      font-weight: 600;
    }
    .state {
      color: var(--muted);
      font-variant-numeric: tabular-nums;
    }
    .stage {
      padding: 28px 18px 42px;
    }
    .track-wrap {
      position: relative;
      height: 70px;
      margin: 0 18px;
    }
    .track {
      position: absolute;
      top: 31px;
      left: 0;
      right: 0;
      height: 4px;
      border-radius: 2px;
      background: var(--track);
    }
    .track::before,
    .track::after {
      content: "";
      position: absolute;
      top: -7px;
      width: 2px;
      height: 18px;
      background: var(--track);
    }
    .track::before { left: 0; }
    .track::after { right: 0; }
    .focus-point {
      position: absolute;
      top: 20px;
      left: 0%;
      width: 26px;
      height: 26px;
      border: 4px solid var(--panel);
      border-radius: 50%;
      background: var(--accent);
      box-shadow: 0 0 0 2px var(--accent);
      transform: translateX(-50%);
      will-change: left;
    }
    .event-pulse { animation: pulse 180ms ease-out; }
    @keyframes pulse {
      0% { box-shadow: 0 0 0 2px var(--accent), 0 0 0 0 var(--accent-soft); }
      100% { box-shadow: 0 0 0 2px var(--accent), 0 0 0 18px transparent; }
    }
    .endpoint {
      position: absolute;
      top: 53px;
      color: var(--muted);
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
    }
    .endpoint.left { left: 0; transform: translateX(-50%); }
    .endpoint.right { right: 0; transform: translateX(50%); }
    .controls {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 12px;
      margin-top: 22px;
    }
    button {
      min-width: 108px;
      padding: 10px 16px;
      border: 1px solid var(--border);
      border-radius: 10px;
      background: var(--panel);
      color: var(--text);
      font: inherit;
      cursor: pointer;
    }
    button.primary {
      border-color: var(--accent);
      background: var(--accent);
      color: #ffffff;
    }
    button:disabled { cursor: wait; opacity: 0.55; }
    button:focus-visible, input:focus-visible {
      outline: 3px solid var(--focus-ring);
      outline-offset: 2px;
    }
    .seek {
      flex: 1 1 320px;
      min-width: 180px;
      accent-color: var(--accent);
    }
    .status {
      min-height: 1.4em;
      margin-top: 16px;
      color: var(--muted);
    }
    .status.error { color: #d92d20; }
    .sr-only {
      position: absolute;
      width: 1px;
      height: 1px;
      padding: 0;
      margin: -1px;
      overflow: hidden;
      clip: rect(0, 0, 0, 0);
      white-space: nowrap;
      border: 0;
    }
    @media (max-width: 520px) {
      main { width: min(100% - 20px, 920px); margin: 20px auto; }
      .panel { padding: 18px 14px; }
      .stage { padding-inline: 6px; }
      .track-wrap { margin-inline: 26px; }
      button { flex: 1; }
    }
  </style>
</head>
<body>
  <main>
    <h1>音频与焦点运动同步检查</h1>
    <p class="subtitle">音频时间作为主时钟；圆点使用当前 AUTD 播放逻辑中的固定行程与 JSON 插值。</p>
    <section class="panel" aria-label="同步播放模拟器">
      <div class="readout" aria-live="polite">
        <div class="time"><span id="current-time">0.000</span> / <span id="duration">0.000</span> s</div>
        <div class="state">焦点 x：<strong id="focus-x">-75.00</strong> mm　方向：<strong id="direction">→</strong></div>
      </div>

      <div class="stage" aria-label="AUTD焦点在直线上的位置">
        <div class="track-wrap">
          <div class="track"></div>
          <div id="focus-point" class="focus-point" role="img" aria-label="当前焦点位置"></div>
          <span id="left-label" class="endpoint left">−75 mm</span>
          <span id="right-label" class="endpoint right">+75 mm</span>
        </div>
      </div>

      <div class="controls">
        <button id="play" class="primary" type="button" disabled>▶ 播放</button>
        <button id="restart" type="button" disabled>↺ 从头开始</button>
        <label for="seek" class="sr-only">播放位置</label>
        <input id="seek" class="seek" type="range" min="0" max="1" value="0" step="0.001" disabled>
      </div>
      <div id="status" class="status">正在加载运动数据与音频…</div>
      <audio id="audio" preload="auto" src="/audio.wav"></audio>
    </section>
  </main>

  <script>
    (() => {
      const audio = document.getElementById('audio');
      const playButton = document.getElementById('play');
      const restartButton = document.getElementById('restart');
      const seek = document.getElementById('seek');
      const status = document.getElementById('status');
      const point = document.getElementById('focus-point');
      const currentTimeLabel = document.getElementById('current-time');
      const durationLabel = document.getElementById('duration');
      const focusXLabel = document.getElementById('focus-x');
      const directionLabel = document.getElementById('direction');
      const leftLabel = document.getElementById('left-label');
      const rightLabel = document.getElementById('right-label');

      let motion = null;
      let duration = 0;
      let animationId = null;
      let lastEventIndex = -1;

      const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

      function lowerBound(values, target) {
        let low = 0;
        let high = values.length;
        while (low < high) {
          const middle = (low + high) >> 1;
          if (values[middle] < target) low = middle + 1;
          else high = middle;
        }
        return low;
      }

      function sampleMotion(timeSeconds) {
        const times = motion.times;
        const units = motion.strokePositionUnit;
        if (timeSeconds <= times[0]) return { unit: units[0], index: 0 };
        const last = times.length - 1;
        if (timeSeconds >= times[last]) return { unit: units[last], index: last };

        const right = lowerBound(times, timeSeconds);
        const left = Math.max(0, right - 1);
        const span = times[right] - times[left];
        const ratio = span > 0 ? (timeSeconds - times[left]) / span : 0;
        return {
          unit: units[left] + (units[right] - units[left]) * ratio,
          index: left,
        };
      }

      function nearestEventIndex(timeSeconds) {
        const events = motion.eventTimes;
        if (!events.length) return -1;
        const right = lowerBound(events, timeSeconds);
        if (right === 0) return 0;
        if (right >= events.length) return events.length - 1;
        return Math.abs(events[right] - timeSeconds) < Math.abs(events[right - 1] - timeSeconds)
          ? right
          : right - 1;
      }

      function render() {
        if (!motion) return;
        const timeSeconds = clamp(audio.currentTime || 0, 0, duration);
        const sample = sampleMotion(timeSeconds);
        const unit = clamp(sample.unit, -1, 1);
        const x = 0.5 * motion.strokeDistanceMm * unit;
        point.style.left = `${(unit + 1) * 50}%`;
        point.setAttribute('aria-label', `当前焦点 x ${x.toFixed(2)} 毫米`);
        currentTimeLabel.textContent = timeSeconds.toFixed(3);
        focusXLabel.textContent = x.toFixed(2);

        const nextIndex = Math.min(sample.index + 1, motion.strokePositionUnit.length - 1);
        const delta = motion.strokePositionUnit[nextIndex] - motion.strokePositionUnit[sample.index];
        directionLabel.textContent = delta >= 0 ? '→' : '←';
        seek.value = String(timeSeconds);

        const eventIndex = nearestEventIndex(timeSeconds);
        if (
          !audio.paused &&
          eventIndex >= 0 &&
          eventIndex !== lastEventIndex &&
          Math.abs(motion.eventTimes[eventIndex] - timeSeconds) <= 0.035
        ) {
          lastEventIndex = eventIndex;
          point.classList.remove('event-pulse');
          void point.offsetWidth;
          point.classList.add('event-pulse');
        }
      }

      function animationLoop() {
        render();
        if (!audio.paused && !audio.ended) {
          animationId = requestAnimationFrame(animationLoop);
        } else {
          animationId = null;
        }
      }

      function startAnimation() {
        if (animationId === null) animationId = requestAnimationFrame(animationLoop);
      }

      function updatePlayButton() {
        playButton.textContent = audio.paused ? '▶ 播放' : '❚❚ 暂停';
      }

      playButton.addEventListener('click', async () => {
        if (!motion) return;
        try {
          if (audio.ended || audio.currentTime >= duration - 0.001) audio.currentTime = 0;
          if (audio.paused) {
            await audio.play();
          } else {
            audio.pause();
          }
        } catch (error) {
          status.textContent = `无法播放音频：${error.message}`;
          status.classList.add('error');
        }
      });

      restartButton.addEventListener('click', () => {
        audio.currentTime = 0;
        lastEventIndex = -1;
        render();
      });

      seek.addEventListener('input', () => {
        audio.currentTime = Number(seek.value);
        lastEventIndex = -1;
        render();
      });

      audio.addEventListener('play', () => {
        updatePlayButton();
        status.textContent = '正在同步播放';
        startAnimation();
      });
      audio.addEventListener('pause', () => {
        updatePlayButton();
        if (!audio.ended) status.textContent = '已暂停';
        render();
      });
      audio.addEventListener('ended', () => {
        updatePlayButton();
        status.textContent = '播放结束';
        render();
      });
      audio.addEventListener('seeked', render);
      audio.addEventListener('error', () => {
        status.textContent = '音频加载失败，请检查终端中的文件路径。';
        status.classList.add('error');
      });

      Promise.all([
        fetch('/motion-data.json').then((response) => {
          if (!response.ok) throw new Error(`运动数据加载失败：HTTP ${response.status}`);
          return response.json();
        }),
        new Promise((resolve, reject) => {
          if (audio.readyState >= 1) resolve();
          else {
            audio.addEventListener('loadedmetadata', resolve, { once: true });
            audio.addEventListener('error', () => reject(new Error('音频元数据加载失败')), { once: true });
          }
        }),
      ]).then(([data]) => {
        motion = data;
        duration = Math.min(motion.durationS, audio.duration);
        seek.max = String(duration);
        durationLabel.textContent = duration.toFixed(3);
        const halfStroke = 0.5 * motion.strokeDistanceMm;
        leftLabel.textContent = `−${halfStroke.toFixed(0)} mm`;
        rightLabel.textContent = `+${halfStroke.toFixed(0)} mm`;
        playButton.disabled = false;
        restartButton.disabled = false;
        seek.disabled = false;
        status.textContent = `${motion.frameCount.toLocaleString()}个JSON点，${motion.eventTimes.length}个运动事件，固定行程${motion.strokeDistanceMm.toFixed(0)} mm`;
        render();
      }).catch((error) => {
        status.textContent = error.message;
        status.classList.add('error');
      });
    })();
  </script>
</body>
</html>
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Play audio while visualizing the JSON-driven AUTD focus on a line.",
    )
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Project TOML configuration path.")
    parser.add_argument("--json", default="", help="Override paths.motion_json.")
    parser.add_argument("--wav", default="", help="Override paths.audio_wav or JSON source_path.")
    parser.add_argument("--stroke-distance-mm", type=float, default=None, help="Override autd.stroke_distance_mm.")
    parser.add_argument("--host", default="127.0.0.1", help="Local server host.")
    parser.add_argument("--port", type=int, default=8765, help="Local server port; use 0 for an available port.")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the browser automatically.")
    return parser.parse_args()


def resolve_path(value: str | Path, *, bases: list[Path]) -> Path:
    path = Path(value).expanduser()
    if path.is_absolute():
        return path.resolve()
    for base in bases:
        candidate = (base / path).resolve()
        if candidate.exists():
            return candidate
    return (bases[0] / path).resolve()


def load_inputs(args: argparse.Namespace) -> tuple[Path, Path, float, dict[str, object]]:
    config_path = resolve_path(args.config, bases=[Path.cwd(), SCRIPT_DIR])
    with config_path.open("rb") as stream:
        config = tomllib.load(stream)

    paths_config = config.get("paths", {})
    autd_config = config.get("autd", {})
    json_value = args.json or str(paths_config.get("motion_json", ""))
    if not json_value:
        raise SystemExit("No motion JSON configured. Use --json or set paths.motion_json.")
    json_path = resolve_path(json_value, bases=[Path.cwd(), SCRIPT_DIR, config_path.parent])
    if not json_path.exists():
        raise SystemExit(f"Motion JSON not found: {json_path}")

    with json_path.open("r", encoding="utf-8") as stream:
        motion_json = json.load(stream)
    curve = sorted(motion_json.get("motion_curve", []), key=lambda point: float(point["time_s"]))
    if not curve:
        raise SystemExit(f"No motion_curve found in {json_path}")

    wav_value = args.wav or str(paths_config.get("audio_wav", "")) or str(motion_json.get("source_path", ""))
    if not wav_value:
        raise SystemExit("No audio configured. Use --wav or set paths.audio_wav.")
    wav_path = resolve_path(wav_value, bases=[Path.cwd(), SCRIPT_DIR, config_path.parent])
    if not wav_path.exists():
        raise SystemExit(f"Audio file not found: {wav_path}")

    stroke_distance_mm = (
        float(args.stroke_distance_mm)
        if args.stroke_distance_mm is not None
        else float(autd_config.get("stroke_distance_mm", 150.0))
    )
    stroke_distance_mm = max(1.0, stroke_distance_mm)

    times = [round(float(point["time_s"]), 6) for point in curve]
    units = [round(max(-1.0, min(1.0, float(point.get("stroke_position_unit", 0.0)))), 7) for point in curve]
    event_times = [times[index] for index, point in enumerate(curve) if bool(point.get("onset_event", False))]
    payload: dict[str, object] = {
        "durationS": float(motion_json.get("duration_s", times[-1])),
        "frameCount": len(times),
        "strokeDistanceMm": stroke_distance_mm,
        "times": times,
        "strokePositionUnit": units,
        "eventTimes": event_times,
    }
    return json_path, wav_path, stroke_distance_mm, payload


def make_handler(audio_path: Path, payload_bytes: bytes) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "FrictionSyncVisualizer/1.0"

        def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
            route = urlparse(self.path).path
            if route in {"/", "/index.html"}:
                self._send_bytes(PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif route == "/motion-data.json":
                self._send_bytes(payload_bytes, "application/json; charset=utf-8")
            elif route == "/audio.wav":
                self._send_file(audio_path)
            elif route == "/favicon.ico":
                self.send_response(HTTPStatus.NO_CONTENT)
                self.end_headers()
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        def _send_bytes(self, content: bytes, content_type: str) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)

        def _send_file(self, path: Path) -> None:
            size = path.stat().st_size
            start = 0
            end = size - 1
            range_header = self.headers.get("Range", "")
            partial = False
            if range_header.startswith("bytes="):
                requested = range_header.removeprefix("bytes=").split(",", 1)[0]
                start_text, _, end_text = requested.partition("-")
                try:
                    if start_text:
                        start = int(start_text)
                        end = int(end_text) if end_text else end
                    elif end_text:
                        suffix_length = min(int(end_text), size)
                        start = size - suffix_length
                    start = max(0, min(start, size - 1))
                    end = max(start, min(end, size - 1))
                    partial = True
                except ValueError:
                    self.send_error(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    return

            length = end - start + 1
            self.send_response(HTTPStatus.PARTIAL_CONTENT if partial else HTTPStatus.OK)
            self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                with path.open("rb") as stream:
                    stream.seek(start)
                    remaining = length
                    while remaining > 0:
                        block = stream.read(min(64 * 1024, remaining))
                        if not block:
                            break
                        self.wfile.write(block)
                        remaining -= len(block)
            except (BrokenPipeError, ConnectionResetError):
                # Browsers routinely cancel an old byte-range request after a seek.
                return

        def log_message(self, format_string: str, *values: object) -> None:
            print(f"[browser] {format_string % values}")

    return Handler


def main() -> None:
    args = parse_args()
    json_path, wav_path, stroke_distance_mm, payload = load_inputs(args)
    payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    server = ThreadingHTTPServer((args.host, args.port), make_handler(wav_path, payload_bytes))
    host, port = server.server_address[:2]
    url = f"http://{host}:{port}/"

    print("FrictionAUTD synchronization visualizer")
    print(f"  JSON:   {json_path}")
    print(f"  Audio:  {wav_path}")
    print(f"  Frames: {payload['frameCount']}")
    print(f"  Events: {len(payload['eventTimes'])}")
    print(f"  Stroke: {stroke_distance_mm:.1f} mm")
    print(f"  Open:   {url}")
    print("Press Ctrl+C to stop.")

    if not args.no_browser:
        threading.Timer(0.25, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("\nVisualizer stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
