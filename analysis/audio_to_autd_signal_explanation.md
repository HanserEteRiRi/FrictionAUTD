# Audio-to-AUTD Signal Conversion / 音频到 AUTD 触觉信号转换说明

本文档说明 `FrictionAUTD` 当前如何把摩擦 / 抚摸 / 刮擦声音转换成 UltraSleep 18 台 AUTD 上的左右同步焦点运动。当前实现不使用 AudioSep；核心目标是让焦点“跟着摩擦声的一次次响动前进和反向”，而不是按固定正弦周期连续摆动。

This document explains how `FrictionAUTD` converts rubbing audio into synchronized left/right focus motion on UltraSleep's 18-device AUTD geometry. The current goal is event-driven rubbing: each detected friction pulse moves the focus toward one endpoint, and the next pulse reverses it.

## 1. Core idea / 核心思路

最关键的映射是：

```text
摩擦声响一下 / onset peak
  -> 焦点开始向另一个端点移动

下一次摩擦声响 / next onset peak
  -> 焦点反向，往回移动
```

焦点的两个端点距离来自声音的响度：

```text
normalized_amplitude = 当前音量归一化到 0..1
length_mm = 30 + normalized_amplitude * 60
left_endpoint_x_mm  = -length_mm / 2
right_endpoint_x_mm =  length_mm / 2
```

所以声音越响，焦点左右两个端点离得越远；声音越轻，端点更近。为了保留摩擦声较高的脉冲频率，当前不是用粗粒度 onset 去找少数大峰，而是用 `15 ms` 分析窗、`5 ms` hop 的短时响度包络，并从包络的快速起伏中检测摩擦脉冲。检测到的摩擦脉冲只负责“什么时候换方向”。现在不使用路径抖动，`jitter_mm` 始终为 `0`。

尾部降频不是按时间硬切，而是按响度自适应：响度在 `0.50` 左右或更高时保留密集触发；响度降到 `0.36` 附近时，把最小触发间隔逐渐拉到约 `180 ms`，并稍微提高弱声峰值的触发阈值。这样中段仍然保持高频摩擦感，尾部弱摩擦会自然变慢。

In short: loudness decides how far apart the two endpoints are, while onset pulses decide when the focus reverses direction. Path jitter is disabled.

## 2. Pipeline / 总体流程

```text
WAV audio
  -> high-resolution librosa RMS loudness, 15 ms frame / 5 ms hop
  -> loudness maps to intensity and endpoint distance
  -> high-passed loudness-envelope pulse peaks
  -> loudness-adaptive pulse thinning for quieter tail sections
  -> every pulse toggles stroke direction
  -> friction_motion.json with focus_x_mm over time
  -> friction_play.py samples focus_x_mm during playback
  -> synchronized left/right GainSTM
  -> UltraSleep AUTDManager Group send, devices 0-8 / 9-17
```

播放时，`friction_play.py` 不再用 `cycle_hz` 生成正弦来回运动，而是直接读取 JSON 里的 `focus_x_mm`。每次向 AUTD 发送时，它会把接下来一个更新周期内的 `focus_x_mm` 轨迹打包成左右同步的 `GainSTM`。

During playback, `friction_play.py` samples the precomputed `focus_x_mm` trajectory and packs the next short segment into synchronized left/right `GainSTM` sequences.

## 3. Current clips / 当前音频片段

| Clip | Audio file | Duration | JSON points | Detected onsets | Mean intensity | Focus x range |
|---|---|---:|---:|---:|---:|---:|
| Original / 原始片段 | `audio_files/asmr_friction_01h22m01s_01h22m20s.wav` | `19.0 s` | `3806` | `205` (`10.8/s`) | `154.4` | `-36.7..36.7 mm` |
| Slow 0.5x / 慢速 0.5x | `audio_files/asmr_friction_01h22m01s_01h22m20s_slow_0p5x.wav` | `38.0 s` | `7615` | `415` (`10.9/s`) | `143.3` | `-35.0..36.2 mm` |

慢速片段的分段触发率：`10–20 s` 约 `12.6/s`，`20–28 s` 约 `12.0/s`；尾部降到 `28–32 s` 约 `7.5/s`，`32–38 s` 约 `8.7/s`。

## 4. JSON fields / 关键 JSON 字段

每个时间点会生成一条 `motion_curve` 记录。现在最重要的是这些字段：

```json
{
  "time_s": 1.25,
  "normalized_amplitude": 0.62,
  "onset_normalized": 0.41,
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

字段含义：

- `intensity`：声音越响，AUTD 强度越大。
- `length_mm`：声音越响，两个端点距离越大。
- `friction_pulse` / `onset_normalized`：短时响度包络里的快速摩擦脉冲强度。
- `onset_event`：这一帧是否检测到一次摩擦响动；检测到就触发下一段移动。
- `stroke_direction`：当前移动方向，`1` 表示向正 x 端点走，`-1` 表示向负 x 端点走。
- `stroke_position_unit`：焦点在两个端点之间的位置，范围约为 `-1..1`。
- `focus_x_mm`：最终给 AUTD 使用的 x 位置。
- `jitter_mm`：保留兼容字段，但当前固定为 `0`，不再使用路径抖动。

## 5. Figures / 图表

重新分析后，每个音频片段会生成这些主要图：

- `01_normalized_amplitude.png`：声音响度。
- `02_autd_intensity.png`：映射后的 AUTD 强度。
- `05_focus_x_from_onsets.png`：onset 触发后的焦点 x 运动。
- `06_audio_amplitude_and_onset.png`：音量、onset 强度和检测到的运动触发点。
- `09_stroke_length_mm.png`：由响度得到的端点距离。
- `10_stroke_direction.png`：每次 onset 后的方向切换。
- `12_estimated_focus_x_motion.png`：最终估计的焦点 x 轨迹。

原始片段焦点运动图：

![Original event-driven focus motion](figures/asmr_friction_01h22m01s_01h22m20s/12_estimated_focus_x_motion.png)

慢速片段焦点运动图：

![Slow event-driven focus motion](figures/asmr_friction_01h22m01s_01h22m20s_slow_0p5x/12_estimated_focus_x_motion.png)

## 6. Practical interpretation / 实际理解

这版不是让 AUTD 焦点“自己按固定频率来回扫”，而是先从声音里找出一次次摩擦响动。第一次响动让焦点从左端点往右端点走，第二次响动让焦点从右端点往左端点走，第三次再往右，如此往复。端点离多远由当时声音有多响决定。
