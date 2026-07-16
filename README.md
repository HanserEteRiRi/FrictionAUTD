# FrictionAUTD

这是一个和 `AudioAUTD/` 隔离的摩擦声触觉项目。设备层已经重构为与 `UltraSleep` 相同的 18 台 AUTD 几何、TwinCAT 链路和 9+9 分组。

当前核心逻辑是“摩擦声脉冲驱动焦点移动”：

```text
摩擦声响一下 -> 焦点向一个端点移动一段
下一次响     -> 焦点反向，向另一个端点移动
```

声音响度决定两个端点距离和 AUTD 强度；`onset` 脉冲决定什么时候换方向。路径抖动已经关闭，`jitter_mm = 0`。为了让尾部弱摩擦听起来更慢，当前检测会按响度自适应稀疏触发点：响度高时保留密集摩擦脉冲，响度低时自动增大触发间隔。

## 入口

```text
1. friction_analyze.py
   分析摩擦 WAV，用 15ms/5ms 的高分辨率短时响度包络检测摩擦脉冲，
   生成 analysis/*_friction_motion.json。

2. friction_play.py
   读取 JSON 中的 focus_x_mm，
   生成左右同步 GainSTM，
   驱动 UltraSleep 18 台 AUTD，并同步播放音频。

3. friction_visualize.py
   根据 JSON 画出音量、onset、方向切换和焦点轨迹。

4. friction_back_and_forth.py
   不读音频，只做固定来回运动，用于快速测试 AUTD。
```

## 运行播放

真实设备运行前，需要像 UltraSleep 一样启动 AUTD Server/TwinCAT，并确保 EtherCAT 设备顺序与 `autd_manager.py` 的 18 台 `geometry` 顺序一致。

```bash
cd /Users/mikieteriri/proj/AUTDtest/FrictionAUTD
python friction_play.py
```

没有 AUTD 时可以模拟：

```bash
python friction_play.py --mode simulate --no-audio --duration-s 2
```

默认读取 `config.toml`：

```toml
[paths]
motion_json = "analysis/asmr_friction_01h22m01s_01h22m20s_friction_motion.json"
audio_wav = ""
```

`audio_wav` 留空时，会自动使用 JSON 里的 `source_path`。

## 新的音频到焦点映射

分析时：

```text
RMS / dB 音量
  -> normalized_amplitude
  -> intensity
  -> length_mm
  -> left/right endpoint

短时响度包络的快速峰值
  -> 响度自适应稀疏：强声密集，弱声放慢
  -> onset_event
  -> 每次事件切换 stroke_direction
  -> 生成 focus_x_mm
```

当前默认参数是：`adaptive_amplitude_pivot = 0.50`、`adaptive_low_amplitude = 0.36`、`adaptive_high_amp_gap_ms = 25`、`adaptive_low_amp_gap_ms = 180`。也就是说，中段响度在 `0.50` 左右时仍然保留高频摩擦；尾部响度降到 `0.36` 附近时，触发间隔会接近 `180 ms`，焦点来回频率自然降低。

JSON 中最重要的字段：

```json
{
  "time_s": 1.25,
  "normalized_amplitude": 0.62,
  "friction_pulse": 0.41,
  "onset_event": true,
  "intensity": 183,
  "length_mm": 67.2,
  "left_endpoint_x_mm": -33.6,
  "right_endpoint_x_mm": 33.6,
  "stroke_direction": 1.0,
  "stroke_position_unit": -0.2,
  "focus_x_mm": -6.7,
  "height_mm": 100.0,
  "jitter_mm": 0.0
}
```

含义：

- `intensity`：声音越响，AUTD 越强。
- `length_mm`：声音越响，左右端点离得越远。
- `friction_pulse`：短时响度包络里的快速摩擦脉冲强度。
- `onset_event`：检测到一次摩擦响动；这一事件会触发换向。
- `stroke_direction`：当前运动方向，`1` 向正 x，`-1` 向负 x。
- `focus_x_mm`：播放时真正使用的焦点 x 坐标。
- `jitter_mm`：保留兼容字段，但当前固定为 0。

播放时，`friction_play.py` 不再根据 `cycle_hz` 自己生成正弦轨迹，而是直接采样 JSON 里的 `focus_x_mm`，并把接下来一个更新周期的轨迹打包成 `GainSTM` 发给 AUTD。

## 重新分析音频并画图

原始片段：

```bash
cd /Users/mikieteriri/proj/AUTDtest/FrictionAUTD
../.venv/bin/python friction_analyze.py \
  --wav audio_files/asmr_friction_01h22m01s_01h22m20s.wav \
  --plot

../.venv/bin/python friction_visualize.py \
  --json analysis/asmr_friction_01h22m01s_01h22m20s_friction_motion.json
```

慢速片段：

```bash
../.venv/bin/python friction_analyze.py \
  --wav audio_files/asmr_friction_01h22m01s_01h22m20s_slow_0p5x.wav \
  --plot

../.venv/bin/python friction_visualize.py \
  --json analysis/asmr_friction_01h22m01s_01h22m20s_slow_0p5x_friction_motion.json
```

主要图：

- `05_focus_x_from_onsets.png`：onset 触发后的焦点 x 轨迹。
- `06_audio_amplitude_and_onset.png`：音量、onset 和检测到的运动触发点。
- `09_stroke_length_mm.png`：由响度得到的端点距离。
- `10_stroke_direction.png`：每次 onset 后方向如何切换。
- `12_estimated_focus_x_motion.png`：最终焦点 x 运动。

本次重新分析结果：

| Clip | Duration | Points | Detected onsets | Mean intensity | Focus x range |
|---|---:|---:|---:|---:|---:|
| Original | `19.0 s` | `3806` | `205` (`10.8/s`) | `154.4` | `-36.7..36.7 mm` |
| Slow 0.5x | `38.0 s` | `7615` | `415` (`10.9/s`) | `143.3` | `-35.0..36.2 mm` |

## AUTD 控制逻辑

`friction_play.py` 的运行链路：

```text
config.toml
  -> 读取 motion_json
  -> 找到对应 audio_wav
  -> 打开音频输出
  -> 打开 UltraSleep AUTDManager
  -> 从 JSON 采样 focus_x_mm
  -> 生成左右同步 GainSTM
  -> Group 一次发送给 0–8 和 9–17 号设备
  -> 第一帧触觉发送成功后立刻播放音频
```

如果终端出现：

```text
Warning: AUTD send is slow
```

说明真实设备发送耗时已经接近当前更新周期。可以在 `config.toml` 里降低：

```toml
[playback]
update_hz = 2.0
```

## 音频输出

查看音频设备：

```bash
../.venv/bin/python friction_play.py --list-audio-devices
```

指定输出设备时，在 `config.toml` 中修改：

```toml
[audio]
backend = "sounddevice"
device = 4
```

默认：

```toml
[audio]
backend = "auto"
```

macOS 上优先使用 `afplay`；如果指定了 `audio.device`，会使用 `sounddevice`。
