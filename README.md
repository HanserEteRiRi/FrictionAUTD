# FrictionAUTD

这是一个和 `AudioAUTD/` 隔离的摩擦声触觉项目。设备层保留原来的 18 台 AUTD 几何和 9+9 分组，但已经迁移到固件 0.13.0 的 UDP Client，不再经过 TwinCAT 或 AUTD Server。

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
   生成完整 FociSTM，并在播放前一次预加载，
   通过 UDP/PTP 驱动 18 台 AUTD，并同步播放音频。

3. friction_visualize.py
   根据 JSON 画出音量、onset、方向切换和焦点轨迹。

4. friction_back_and_forth.py
   不读音频，只做固定来回运动，用于快速测试 AUTD。
```

## 运行播放

固定路径测试入口（独立于音频/JSON 实验）：

```bash
.venv013/bin/python friction.py test --offline
.venv013/bin/python friction.py test
```

`test` 默认仅左侧输出，持续往返运动，直到按 Enter 或 Ctrl+C 停止。
如需定时停止，可指定 `--duration-s 10`。
路径沿全局 x 轴从 -25 到 +25 mm 往返，y 保持现有左右中心，单程 0.625 秒、
整周期 1.25 秒。采用余弦缓动，端点减速，整周期平均速率 80 mm/s（非匀速）。
40 kHz 载波、200 Hz/5 ms FociSTM、基础强度 255。

10 Hz 正弦 AM 默认深度 25%，可用 `--am-depth 0.20` 到 `0.30` 调整。
深度定义为 `(Amax-Amin)/(Amax+Amin)`，峰值归一化到 255；
25% 时包络为 153..255，避免截幅失真。AM 使用 4 kHz 采样率，400 点一周期。

焦点全局 z 固定为 300 mm，无需传入高度参数；这个值是阵列坐标高度，
与皮肤的实际距离取决于皮肤摆放位置。网卡默认自动选择。

首次运行先建立 FrictionAUTD 自己的固件 0.13 环境；它不会修改旧 UltraSleep 环境：

```powershell
cd "C:\Users\Ryosuke Mori\Documents\Python Scripts\FrictionAUTD"
.\setup_fw013.cmd
.\check_fw013.cmd
```

`check_fw013.cmd` 只连接并检查 18 台设备的 CPU/FPGA 是否都是 0.13.0，不启动刺激。若自动网卡选择失败，指定 Windows 网卡名称：

```powershell
.\check_fw013.cmd --iface "イーサネット"
```

macOS Apple Silicon 上可使用 Python 3.11 建立独立环境。默认 `requirements.txt` 只安装固定 JSON 路径播放、音频分析和 AUTD 所需依赖；摄像头保持关闭，无需安装 `requirements-camera.txt`：

```bash
cd /Users/mikieteriri/proj/AUTDtest/FrictionAUTD
python3.11 -m venv .venv013
.venv013/bin/python -m pip install -r requirements.txt
.venv013/bin/python autd_manager.py --offline
.venv013/bin/python friction_play.py 2 --mode simulate --no-audio --duration-s 2 --no-loop
```

真实设备连接检查可执行 `.venv013/bin/python autd_manager.py`。需要 18 台设备的 CPU/FPGA 固件均为 0.13.0，且电脑的有线网卡连接到设备网络；此检查不会启动刺激。

检查通过后运行：

```powershell
.\.venv013\Scripts\python.exe friction_play.py 3
```

实验条件通过命令行数字选择：

```text
1  仅播放音频
2  仅播放 AUTD
3  音频与 AUTD 同步播放
4  音频正常播放，AUTD 延迟 500 ms
5  音频正常播放，AUTD 每段往返时间随机变化
```

条件 5 保持当前音频、总播放时间、150 mm 行程和最大强度不变。AUTD 与音频同时启动，但每次端点到端点的移动时长会在 `[condition_5]` 配置的范围内重新取值，从而有意打乱动作与声音的对应关系。生成器会主动避开条件 3 的端点到达时间，并在上传前验证两个条件的端点至少有 80% 以上错开；固定的 `random_seed` 使每次实验使用同一条随机轨迹。

```toml
[condition_5]
min_stroke_duration_s = 0.30
max_stroke_duration_s = 1.80
random_seed = 5
endpoint_desync_tolerance_s = 0.15
minimum_desynchronized_endpoint_ratio = 0.80
```

没有 AUTD 时可以模拟：

```bash
.\.venv013\Scripts\python.exe friction_play.py 2 --mode simulate --no-audio --duration-s 2
```

默认读取 `config.toml`：

```toml
[paths]
motion_json = "analysis/tokyo_university_kashiwa_campus_6_flux_friction_motion.json"
audio_wav = "audio_files/tokyo_university_kashiwa_campus_6.wav"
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

播放时，`friction_play.py` 读取 JSON 的归一化焦点位置，重采样成 200 Hz 的完整 `FociSTM`，并在声音开始前一次上传到 AUTD。

## 重新分析音频并画图

原始片段：

```bash
cd "C:\Users\Ryosuke Mori\Documents\Python Scripts\FrictionAUTD"
.\.venv013\Scripts\python.exe friction_analyze.py \
  --wav audio_files/asmr_friction_01h22m01s_01h22m20s.wav \
  --plot

.\.venv013\Scripts\python.exe friction_visualize.py \
  --json analysis/asmr_friction_01h22m01s_01h22m20s_friction_motion.json
```

慢速片段：

```bash
.\.venv013\Scripts\python.exe friction_analyze.py \
  --wav audio_files/asmr_friction_01h22m01s_01h22m20s_slow_0p5x.wav \
  --plot

.\.venv013\Scripts\python.exe friction_visualize.py \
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
  -> 通过 UDP Client 连接 18 台固件 0.13.0 AUTD
  -> Clear / Synchronize / SetSilencer / 固定调制
  -> 从 JSON 采样 focus_x_mm
  -> 将完整 Foci STM 分块写入 PatternBank.B1
  -> 输出掩码保持非活动侧静默
  -> 使用 PTP SysTime 定时激活 B1，同时按声卡延迟启动音频
```

默认自动选择有线网卡。如果连接失败，可在 `config.toml` 中设置：

```toml
[autd]
iface = "イーサネット"
```

路径仍然以 200 Hz 在硬件中播放，播放期间 Python 不发送逐帧位置：

```toml
[autd]
foci_stm_sampling_hz = 200
```

## 音频输出

查看音频设备：

```bash
.\.venv013\Scripts\python.exe friction_play.py --list-audio-devices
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
