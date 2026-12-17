# Spectral-Flux Friction-to-AUTD Pipeline / 基于频谱通量的摩擦声到 AUTD 流程

## 1. Purpose / 目标

### 中文

本文档说明 FrictionAUTD 当前使用的离线数据处理流程：将一段摩擦录音转换为可由 AUTD 播放器读取的焦点运动 JSON。核心原则是：**一次显著的 Spectral Flux 峰代表一次完整的摩擦事件；该事件开始后，焦点从当前端点连续移动到另一端点；下一个事件再使其反向。**

该流程替代了仅根据响度包络中所有局部峰值换向的早期方案。后者会把一次摩擦内部的细小纹理变化误判为多个动作事件。

### English

This document describes the current offline FrictionAUTD processing pipeline. It converts a friction recording into a focus-motion JSON file that can be consumed by the AUTD player. The central rule is: **one retained large Spectral Flux peak represents one complete friction event; after that event, the focus moves continuously from its current endpoint to the opposite endpoint; the next event reverses the motion.**

This replaces the earlier approach that reversed direction at every local peak in the loudness envelope. The earlier method could mistake fine acoustic texture inside one physical rub for several separate movements.

## 2. Scope and current implementation / 范围与当前实现

| Item / 项目 | Current implementation / 当前实现 |
|---|---|
| Input / 输入 | WAV or another audio format readable by `librosa` |
| Analysis type / 分析方式 | Offline feature extraction followed by JSON generation; this is not live microphone analysis |
| Event feature / 事件特征 | Positive Spectral Flux in `500–9000 Hz` |
| Event selection / 事件筛选 | 40 ms smoothing, peak prominence threshold, and minimum event gap |
| Focus movement / 焦点运动 | Alternating endpoint-to-endpoint motion with cosine easing |
| Intensity and stroke length / 强度与行程 | Derived from RMS loudness, independently from the event detector |
| Jitter / 抖动 | Disabled; `jitter_mm = 0` |
| Hardware output / 硬件输出 | The existing `friction_play.py` samples the JSON and sends synchronized right/left `GainSTM` trajectories to the AUTD groups |

The relevant implementation files are:

- `friction_feature_visualize.py`: calculates and visualizes frequency-band energy and Spectral Flux. It is diagnostic and does not alter motion JSON.
- `friction_flux_analyze.py`: selects large Spectral Flux peaks, creates the focus-motion JSON, and writes a focus-motion figure.
- `friction_play.py`: interpolates the generated JSON during playback and builds AUTD focus trajectories.

相关实现文件：

- `friction_feature_visualize.py`：计算并显示频带能量和 Spectral Flux，仅用于诊断，不修改运动 JSON。
- `friction_flux_analyze.py`：筛选大的 Spectral Flux 峰，生成焦点运动 JSON 和焦点运动图。
- `friction_play.py`：播放时插值读取 JSON，并生成 AUTD 焦点轨迹。

### Technology stack / 技术栈

| Technology / 技术 | Role in this pipeline / 在本流程中的作用 |
|---|---|
| Python | Orchestrates feature extraction, JSON generation, visualization, and playback / 组织特征提取、JSON生成、可视化和播放 |
| NumPy | Array computation for spectra, power, normalization, interpolation, and motion curves / 用于频谱、功率、归一化、插值和运动曲线的数组计算 |
| Librosa | Audio loading, resampling, STFT, RMS, dB conversion, and spectral centroid / 用于音频加载、重采样、STFT、RMS、dB转换和频谱质心 |
| SciPy `find_peaks` | Peak prominence and minimum-distance filtering on the smoothed Flux curve / 在平滑Flux曲线上按峰突出度和最小间隔筛选峰 |
| Matplotlib | Exports diagnostic and focus-motion figures as PNG/SVG / 导出诊断图和焦点运动图为PNG/SVG |
| JSON | Stores reproducible analysis parameters, summary values, and dense motion frames / 保存可复现的分析参数、摘要数值和稠密运动帧 |
| pyautd3 `Focus` and `GainSTM` | Converts sampled focus positions into ultrasonic focus gains and temporal STM sequences / 将采样焦点位置转换为超声焦点增益和时间STM序列 |
| TwinCAT link and AUTD `Group` | Sends the synchronized right/left trajectories to the two nine-device AUTD groups / 将同步的左右轨迹发送到两个各9台设备的AUTD分组 |
| RealSense, optional / 可选 | Replaces fixed centers with detected arm paths during playback / 播放时用检测到的手臂路径替代固定中心 |

## 3. End-to-end workflow / 完整数据流程

```text
Audio file / 音频文件
        │
        ▼
Load, resample, and downmix to mono / 加载、重采样并混合为单声道
        │
        ▼
STFT / 短时傅里叶变换
        │
        ├── Frequency-band energy / 频带能量（诊断和可视化）
        │
        ▼
Positive log-spectral difference in 500–9000 Hz / 500–9000 Hz 正向对数频谱差分
        │
        ▼
Robust normalization + 40 ms smoothing / 鲁棒归一化 + 40 ms 平滑
        │
        ▼
Large-peak selection: prominence + minimum gap / 大峰筛选：突出度 + 最小间隔
        │
        ▼
One selected peak = one onset_event / 一个保留峰 = 一个 onset_event
        │
        ├── RMS loudness → intensity and endpoint distance
        │
        ▼
Alternating endpoint-to-endpoint focus curve / 左右端点交替的焦点曲线
        │
        ▼
motion JSON + figures / 运动 JSON + 图像
        │
        ▼
friction_play.py → interpolation → GainSTM → AUTD groups / 插值 → GainSTM → AUTD 分组
```

### Key separation / 关键职责分离

| Signal / 信号 | What it controls / 控制内容 | Why / 原因 |
|---|---|---|
| Large Spectral Flux peaks / 大 Spectral Flux 峰 | When the focus begins a new stroke and reverses direction / 焦点何时开始一次新行程并反向 | Spectral change is more suitable for detecting a new friction event than every loudness ripple |
| RMS loudness / RMS 响度 | AUTD intensity and endpoint distance / AUTD 强度与端点距离 | Louder rubbing is mapped to stronger stimulation and a wider stroke |
| Time between adjacent events / 相邻事件之间的时间 | Duration of the endpoint-to-endpoint movement / 一次端点到端点移动所需时间 | The focus completes one stroke before the next selected event |

## 4. Step-by-step signal processing / 分步信号处理

### 4.1 Audio loading and analysis timeline / 音频加载与分析时间轴

The script loads audio through `librosa.load(..., sr=22050, mono=True)`.

脚本通过 `librosa.load(..., sr=22050, mono=True)` 加载音频。

- The analysis sampling rate is **22,050 Hz**.
- The STFT size is `n_fft = 1024` samples, corresponding to approximately **46.44 ms** per analysis window.
- The hop is **5 ms**. At 22,050 Hz this is 110 samples after rounding, so adjacent feature frames are about 4.99 ms apart.
- All analysis features in the final JSON share this short-time frame timeline.

- 分析采样率为 **22,050 Hz**。
- STFT 窗长为 `n_fft = 1024` 个采样点，约为 **46.44 ms**。
- 帧移为 **5 ms**；在 22,050 Hz 下取整后为110个采样点，因此相邻特征帧约相隔4.99 ms。
- 最终 JSON 中的分析特征共享同一个短时帧时间轴。

The left-biased playback WAV is stereo, but the analysis path deliberately downmixes it to mono. Therefore, the left/right playback balance affects where the sound is heard, **not** which side of the AUTD trajectory is selected. The focus direction is determined by alternating detected events.

左偏播放 WAV 是立体声，但分析路径会刻意混合为单声道。因此，左右声道平衡影响的是声音从哪里听到，**不**决定 AUTD 焦点向哪边移动；焦点方向由检测事件的交替顺序决定。

### 4.2 Short-Time Fourier Transform (STFT) / 短时傅里叶变换

Friction is not represented well by a single global Fourier transform because its spectrum changes over time. The Short-Time Fourier Transform (STFT) divides audio into overlapping short windows and estimates the spectrum for each window:

摩擦声的频谱会随时间改变，不能只用一个全局傅里叶变换表示。短时傅里叶变换（STFT）将音频划分为重叠短窗，并为每一窗计算频谱：

\[
X(m,k) = \sum_n x[n+mH] w[n] e^{-j2\pi kn/N}
\]

where / 其中：

- \(x[n]\) is the mono audio signal / \(x[n]\) 为单声道音频信号；
- \(w[n]\) is a Hann window / \(w[n]\) 为 Hann 窗；
- \(N=1024\) is the FFT size / \(N=1024\) 为 FFT 长度；
- \(H\) is the hop length / \(H\) 为帧移；
- \(m\) is the frame index and \(k\) is the frequency-bin index / \(m\) 是帧编号，\(k\) 是频率 bin 编号。

The magnitude \(|X(m,k)|\) describes how much acoustic content exists near a frequency bin; the power is \(|X(m,k)|^2\).

幅度 \(|X(m,k)|\) 表示某个频率附近的声学成分强弱；功率为 \(|X(m,k)|^2\)。

### 4.3 Frequency-band energy / 频带能量

The project visualizes three bands:

| Band / 频带 | Range / 范围 | Role / 作用 |
|---|---:|---|
| Low / 低频 | 80–500 Hz | Low-frequency handling noise, room effects, and slow components / 手部低频扰动、房间影响和慢变化成分 |
| Mid / 中频 | 500–3000 Hz | Main body of many rubbing sounds / 许多摩擦声的主体频段 |
| High / 高频 | 3000–9000 Hz | Fine roughness and surface texture / 细小粗糙度与表面纹理 |

For a band \(b\), the frame energy is:

\[
E_b(m) = \sum_{k \in b} |X(m,k)|^2
\]

The visualizer converts each band to dB relative to the maximum of that same band:

\[
E_{b,\mathrm{dB}}(m) = 10\log_{10}\left(\frac{E_b(m)}{\max_m E_b(m)}\right)
\]

Frequency-band energy is currently a **diagnostic feature**, not the direct final event trigger. It makes it possible to inspect whether the selected 500–9000 Hz range emphasizes friction texture rather than low-frequency movement noise.

频带能量当前是**诊断特征**，不是最终事件的直接触发器。它用于检查所选的500–9000 Hz是否突出摩擦纹理，而不是低频动作噪声。

### 4.4 Spectral Flux / 频谱通量

#### Meaning / 含义

Spectral Flux measures how strongly the spectrum changes from one short-time frame to the next. It is a measure of **spectral change**, not simply sound volume.

Spectral Flux 衡量相邻短时帧之间频谱变化的强弱。它衡量的是**频谱变化**，而不只是音量。

- A high value means the frequency distribution has changed rapidly. In this application, a prominent high value can indicate the beginning of a new friction action or a strong change in surface contact.
- A low value means the spectrum is relatively stable. It may indicate steady friction, a quiet interval, or sustained sound; it does **not** necessarily mean that the sound is quiet.

- 高值表示频率成分分布快速改变。在本项目中，突出的高值可表示一次新的摩擦动作开始，或接触状态发生明显变化。
- 低值表示频谱相对稳定。它可能表示稳定摩擦、短暂停顿或持续声音；它**不一定**表示声音很小。

Therefore:

```text
High Spectral Flux ≠ necessarily loud audio / 高 Spectral Flux ≠ 一定音量大
Low Spectral Flux  ≠ necessarily quiet audio / 低 Spectral Flux ≠ 一定音量小
```

#### Computation used in this project / 本项目的计算方式

Only the `500–9000 Hz` STFT bins are used for the event feature. This excludes much of the low-frequency hand/room motion while retaining the middle and high-frequency changes associated with friction texture.

仅使用 `500–9000 Hz` 的 STFT bin 计算事件特征。这样会抑制大量低频手部/环境运动成分，同时保留与摩擦纹理有关的中高频变化。

Let \(M(m,k)=|X(m,k)|\) and let \(s\) be the median magnitude in the selected band. The code first compresses magnitude with:

设 \(M(m,k)=|X(m,k)|\)，\(s\) 为所选频带中幅度的中位数。代码首先用下式压缩幅度：

\[
L(m,k) = \log\left(1+\frac{M(m,k)}{s}\right)
\]

The logarithm reduces the dominance of a few very large values. The positive frame-to-frame change is then:

对数操作减弱少数极大值的支配作用。随后计算只保留增大的帧间变化：

\[
D(m,k) = \max\left(0, L(m,k)-L(m-1,k)\right)
\]

Finally, Spectral Flux is the root-mean-square change over selected frequency bins:

最后，Spectral Flux 是所选频率 bin 上变化量的均方根：

\[
F(m) = \sqrt{\frac{1}{K}\sum_{k=1}^{K}D(m,k)^2}
\]

Using only positive differences is important: it emphasizes newly appearing or strengthening spectral components, which are more useful for onset-like event detection than equally weighting spectral decreases.

只保留正向差分很重要：它强调新出现或变强的频率成分，这比同等对待频谱下降更适合类似 onset 的事件检测。

### 4.5 Robust normalization and smoothing / 鲁棒归一化与平滑

Raw Flux has many fast, small variations. The code therefore maps it to \([0,1]\) using the 5th and 95th percentiles:

原始 Flux 包含大量快速的小变化，因此代码使用第5和第95百分位将其映射到 \([0,1]\)：

\[
F_\mathrm{norm}(m) = \mathrm{clip}\left(\frac{F(m)-P_5}{P_{95}-P_5},0,1\right)
\]

This is more stable than using only the absolute minimum and maximum, because isolated spikes do not set the full scale.

这比仅用绝对最小值和最大值更稳定，因为孤立尖峰不会决定整个归一化范围。

Next, a moving average smooths the normalized Flux over **40 ms**. With a 5 ms hop this is approximately eight frames:

随后，对归一化 Flux 做 **40 ms** 的滑动平均平滑。在5 ms帧移下约为8帧：

\[
\widetilde{F}(m) = \left(F_\mathrm{norm} * h_W\right)(m),
\qquad h_W=\frac{1}{W}[1,1,\ldots,1]
\]

The smoothed curve represents the broader friction event more clearly than the raw frame-level curve.

平滑后的曲线比逐帧原始曲线更清楚地表示完整摩擦事件。

### 4.6 Large-peak detection / 大峰检测

The implementation uses `scipy.signal.find_peaks` on the smoothed Flux curve. A peak is retained only when it meets both conditions:

实现使用 `scipy.signal.find_peaks` 在平滑 Flux 曲线上找峰。只有同时满足以下条件的峰才会保留：

1. **Prominence / 突出度**: at least `0.20` in the normalized smoothed Flux scale.
2. **Minimum gap / 最小间隔**: at least `150 ms` from another retained peak.

Peak height is available as an optional filter but defaults to `0`, which disables it.

峰高可以作为可选筛选条件，但默认值为 `0`，即不启用。

#### Why prominence rather than only peak height? / 为什么优先使用突出度而不是只用峰高？

Peak height measures how high a point is on the global scale. It can miss a meaningful event during a quiet part of a recording. Prominence measures how much a peak rises relative to the surrounding valleys. Informally:

峰高衡量一个点在全局尺度上的绝对高度，因此可能漏掉录音较安静部分的重要事件。突出度衡量一个峰相对周围低谷上升了多少。直观地说：

\[
\mathrm{prominence} \approx \mathrm{peak\ height} - \mathrm{local\ surrounding\ baseline}
\]

For this application, prominence better represents a locally distinct friction transition. It prevents a loud but slowly varying region from automatically becoming an event, while retaining an acoustically clear but quieter transition.

对于本应用，突出度更能表示局部明确的摩擦转变。它避免将“很响但变化缓慢”的区域自动当作事件，同时保留“较轻但变化清楚”的摩擦转变。

The 150 ms minimum gap rejects very closely spaced duplicate detections. It is **not** intended to impose the physical rubbing rate; it is a duplicate-suppression constraint. The actual duration of a focus stroke is determined by the interval to the next accepted event.

150 ms 最小间隔用于拒绝时间上极近的重复检测。它**不是**强行规定物理摩擦频率，而是一个去重约束。一次焦点行程的真实时长由到下一个已接受事件的间隔决定。

### 4.7 RMS loudness, dB, intensity, and stroke length / RMS 响度、dB、强度与行程

Event timing and stimulation magnitude are intentionally separated. The event detector uses Flux; the strength and endpoint separation use short-time RMS loudness.

事件时序和刺激幅度被刻意分开。事件检测使用 Flux；刺激强度和端点间距使用短时 RMS 响度。

For a frame with \(N\) audio samples, RMS is:

对于包含 \(N\) 个采样点的一帧，RMS 为：

\[
\mathrm{RMS}(m) = \sqrt{\frac{1}{N}\sum_{n=1}^{N}x_m[n]^2}
\]

It is converted to dB relative to amplitude 1.0, then normalized using a floor of `-55 dB` and a ceiling of `-12 dB`:

它先被转换为相对于幅度1.0的 dB，然后使用 `-55 dB` 下限和 `-12 dB` 上限归一化：

\[
A(m) = \mathrm{clip}\left(\frac{\mathrm{dB}(m)-(-55)}{-12-(-55)},0,1\right)
\]

The current mappings are:

当前映射为：

\[
I(m) = \mathrm{round}(255\cdot A(m)^{0.7})
\]

\[
L(m) = 30 + 60\cdot A(m) \quad \text{mm}
\]

where \(I\) is AUTD emission intensity in the JSON range 0–255, and \(L\) is the total distance between the two x endpoints in millimetres.

其中 \(I\) 是 JSON 中0–255范围的 AUTD 发射强度，\(L\) 是两个 x 端点之间的总距离，单位为毫米。

This is a control mapping, not a calibrated measurement of acoustic sound-pressure level or tactile force. The actual felt strength depends on hardware geometry, focus position, skin, air conditions, and AUTD settings.

这是控制映射，不是经过标定的声压级或触觉力测量。实际感受到的强度还取决于硬件几何、焦点位置、皮肤、空气条件和 AUTD 设置。

### 4.8 Event-driven endpoint motion / 事件驱动的端点运动

Let the accepted event times be \(t_0,t_1,\ldots\). The focus initially rests at the negative endpoint. At event \(i\), it begins a stroke toward the opposite endpoint:

设已接受的事件时刻为 \(t_0,t_1,\ldots\)。焦点初始停在负端点。在事件 \(i\) 处，它开始向相反端点移动：

```text
event 0 / 第0个事件:  negative endpoint → positive endpoint / 负端点 → 正端点
event 1 / 第1个事件:  positive endpoint → negative endpoint / 正端点 → 负端点
event 2 / 第2个事件:  negative endpoint → positive endpoint / 负端点 → 正端点
... and so on / 依此交替
```

For an event at \(t_i\), the next event at \(t_{i+1}\) defines the nominal stroke duration. The normalized time is:

对于发生在 \(t_i\) 的事件，下一个事件 \(t_{i+1}\) 定义该行程的标称时长。归一化时间为：

\[
u(t)=\mathrm{clip}\left(\frac{t-t_i}{t_{i+1}-t_i},0,1\right)
\]

The implementation uses cosine easing rather than a position jump:

实现采用余弦缓动，而不是位置跳变：

\[
e(t)=\frac{1}{2}-\frac{1}{2}\cos(\pi u(t))
\]

If \(q_\mathrm{start}\in\{-1,+1\}\) is the current endpoint unit coordinate and \(q_\mathrm{end}=-q_\mathrm{start}\), then:

如果 \(q_\mathrm{start}\in\{-1,+1\}\) 是当前端点的单位坐标，且 \(q_\mathrm{end}=-q_\mathrm{start}\)，则：

\[
q(t)=q_\mathrm{start}+(q_\mathrm{end}-q_\mathrm{start})e(t)
\]

\[
x_\mathrm{focus}(t)=q(t)\cdot\frac{L(t)}{2}
\]

Thus, each accepted Flux peak starts a smooth full stroke. If event intervals become shorter, the corresponding movement is faster; if they become longer, it is slower. The final event uses the median preceding event interval as a fallback duration because there is no following event in the recording.

因此，每个被接受的 Flux 峰都会启动一段平滑的完整行程。若事件间隔变短，对应运动更快；若间隔变长，运动更慢。最后一个事件之后没有下一个事件，代码使用此前事件间隔的中位数作为回退行程时长。

## 5. Generated JSON / 生成的 JSON

The flux analyzer writes a JSON file named by default as:

Flux 分析器默认写入：

```text
analysis/<audio_stem>_flux_friction_motion.json
```

The JSON contains metadata, selected parameters, a summary, and `motion_curve`. The `motion_curve` is a dense, time-ordered sequence sampled at approximately 5 ms intervals.

JSON 包含元数据、所用参数、摘要和 `motion_curve`。`motion_curve` 是按时间排序、约每5 ms采样一次的稠密序列。

### Important fields / 重要字段

| Field / 字段 | Meaning / 含义 | Used by playback? / 播放是否使用 |
|---|---|---|
| `time_s` | Analysis/playback time in seconds / 分析和播放时间，单位秒 | Yes / 是 |
| `spectral_flux` | Raw positive Spectral Flux / 原始正向 Spectral Flux | Diagnostic / 诊断 |
| `spectral_flux_normalized` | Robust-normalized raw Flux / 鲁棒归一化后的原始 Flux | Diagnostic / 诊断 |
| `spectral_flux_smoothed` | 40 ms smoothed Flux / 40 ms平滑后的 Flux | Event evidence / 事件依据 |
| `spectral_flux_peak_prominence` | Nonzero only at selected peaks / 仅在选中峰处非零 | Diagnostic / 诊断 |
| `onset_event` | `true` at each selected large peak / 每个选中大峰处为 `true` | Yes / 是 |
| `normalized_amplitude` | RMS loudness after dB normalization / RMS响度dB归一化结果 | Yes / 是 |
| `intensity` | Mapped AUTD intensity, 0–255 / 映射后的AUTD强度 | Yes / 是 |
| `length_mm` | Dynamic total endpoint separation / 动态端点总间距 | Yes / 是 |
| `left_endpoint_x_mm`, `right_endpoint_x_mm` | Current x endpoints / 当前x方向端点 | Yes, as motion context / 是，作为运动上下文 |
| `focus_x_mm` | Final x focus position used by the player / 播放器实际使用的x焦点位置 | Yes / 是 |
| `stroke_position_unit` | Unit coordinate from -1 to +1 / -1到+1的单位位置 | Yes; also used with RealSense paths / 是；也用于RealSense路径 |
| `stroke_direction` | `+1` or `-1`, alternating by event / +1或-1，按事件交替 | Yes / 是 |
| `height_mm` | Local focus height above an AUTD plane / 相对AUTD平面的局部焦点高度 | Yes / 是 |
| `jitter_mm` | Always 0 in the current method / 当前方法中始终为0 | Compatibility only / 仅兼容字段 |

`cycle_hz` and `pulse_rate_hz` are retained as diagnostic estimates derived from event intervals. They do **not** generate a separate sinusoidal focus path. The actual focus path is `focus_x_mm`.

`cycle_hz` 和 `pulse_rate_hz` 保留为从事件间隔得到的诊断性估计值。它们**不**再生成额外的正弦焦点轨迹；真实焦点路径是 `focus_x_mm`。

## 6. Playback and AUTD translation / 播放与 AUTD 转换

### 6.1 Timeline interpolation / 时间线插值

`friction_play.py` loads `motion_curve`, sorts it by `time_s`, and linearly interpolates fields at the current audio time. The default playback update rate in `config.toml` is `4 Hz`; each AUTD upload contains a short future segment sampled from the same JSON timeline.

`friction_play.py` 加载 `motion_curve`，按 `time_s` 排序，并在当前音频时间对字段做线性插值。`config.toml` 中默认播放更新率为 `4 Hz`；每次 AUTD 上传会从同一 JSON 时间线采样一小段未来轨迹。

### 6.2 Focus positions / 焦点位置

Without valid RealSense arm paths, the player creates synchronized right and left focus points from the same local `focus_x_mm`:

当没有有效 RealSense 手臂路径时，播放器使用相同的局部 `focus_x_mm` 生成同步的左右焦点：

```text
right focus / 右焦点 = [right_center_x + focus_x_mm,
                         right_center_y,
                         base_z_mm + height_mm] + DEVICE_CENTER_RIGHT

left focus  / 左焦点  = [left_center_x + focus_x_mm,
                         left_center_y,
                         base_z_mm + height_mm] + DEVICE_CENTER_LEFT
```

With the current defaults, `base_z_mm = 250` and `height_mm = 100`, so the nominal global z coordinate is 350 mm before geometry-specific transforms.

当前默认值为 `base_z_mm = 250`、`height_mm = 100`，因此在几何变换前的标称全局 z 坐标为350 mm。

If valid RealSense paths are available, `stroke_position_unit` and `length_mm` are used to choose a point along each detected arm path instead of using the fixed fallback centers.

如果存在有效的 RealSense 路径，则使用 `stroke_position_unit` 和 `length_mm` 在每条检测到的手臂路径上选点，而不使用固定中心点回退方案。

### 6.3 GainSTM and synchronized groups / GainSTM 与同步分组

For each short timeline segment, the player creates one `Focus` gain per sampled frame and packs them into `GainSTM` with `PhaseIntensityFull` mode. The two trajectories are dispatched as synchronized right/left group data to the 18-device AUTD configuration, split into two nine-device groups.

对于每个短时间段，播放器会为每个采样帧创建一个 `Focus` gain，并以 `PhaseIntensityFull` 模式打包为 `GainSTM`。两条轨迹作为同步的左右组数据发送到18台 AUTD 的配置中，设备被划分为两个各9台的分组。

This document describes the software mapping only. Physical focal quality, synchronization quality, and perceived tactile strength must still be checked with the actual AUTD geometry, link, safety settings, and participant conditions.

本文档描述的是软件映射。物理焦点质量、同步质量和实际感受到的触觉强度仍需在真实 AUTD 几何、通信链路、安全设置和参与者条件下检查。

## 7. Current reference result / 当前参考结果

The following values come from the generated JSON for `audio_files/stroking1_left_bias.wav` using the current default Flux parameters.

下列数据来自使用当前默认 Flux 参数对 `audio_files/stroking1_left_bias.wav` 生成的 JSON。

| Metric / 指标 | Value / 数值 |
|---|---:|
| Audio duration / 音频时长 | 11.732 s |
| Analysis sample rate / 分析采样率 | 22,050 Hz |
| STFT window / STFT 窗长 | 1024 samples / 46.44 ms |
| Feature hop / 特征帧移 | 5 ms |
| Flux band / Flux 频带 | 500–9000 Hz |
| Flux smoothing / Flux 平滑 | 40 ms |
| Peak prominence / 峰突出度阈值 | 0.20 |
| Minimum event gap / 最小事件间隔 | 150 ms |
| Selected events / 选中事件数 | 18 |
| Event rate / 事件频率 | 1.534 Hz |
| Mean interval / 平均事件间隔 | 0.614 s |
| Mean mapped intensity / 平均映射强度 | 59.8 / 255 |
| Maximum mapped intensity / 最大映射强度 | 122 / 255 |
| Mean endpoint distance / 平均端点总距离 | 37.8 mm |
| Final focus-x range / 最终焦点x范围 | -21.92 to 23.22 mm |

The 18 events are specific to this recording and these parameters. They are a validation result for this clip, not a guarantee that every future clip will also produce 18 events.

这18个事件对应这段录音和这组参数。它们是该片段的验证结果，不代表任何未来录音都必然产生18个事件。

## 8. Visual outputs / 可视化输出

### Feature inspection / 特征检查

Run `friction_feature_visualize.py` to create:

运行 `friction_feature_visualize.py` 可生成：

- `01_band_energy.png`: low, mid, and high band-energy curves / 低、中、高频带能量曲线；
- `02_spectral_flux.png`: raw and smoothed Spectral Flux / 原始与平滑后的 Spectral Flux；
- `03_band_energy_and_spectral_flux.png`: aligned comparison / 对齐比较图；
- `audio_features.csv`: all framewise feature values / 全部逐帧特征值。

### Motion inspection / 运动检查

`friction_flux_analyze.py` writes `02_spectral_flux_focus_motion.png`:

`friction_flux_analyze.py` 会写出 `02_spectral_flux_focus_motion.png`：

- Top panel: raw Flux, smoothed Flux, and selected large peaks / 上图：原始 Flux、平滑 Flux 和选中的大峰；
- Bottom panel: dynamic endpoints, `focus_x_mm`, and the movement-trigger times / 下图：动态端点、`focus_x_mm` 和运动触发时刻。

The existing `friction_visualize.py` can also create the standard focus, intensity, direction, and speed figures from the generated JSON.

现有的 `friction_visualize.py` 还可以从生成的 JSON 绘制标准的焦点、强度、方向和速度图。

## 9. Reproducible commands / 可复现命令

Run these commands from the project directory:

在项目目录中运行：

```bash
cd /Users/mikieteriri/proj/AUTDtest/FrictionAUTD

# 1. Inspect band energy and Flux / 检查频带能量和 Flux
../.venv/bin/python friction_feature_visualize.py \
  --audio audio_files/stroking1_left_bias.wav

# 2. Generate Flux-driven motion JSON and figure / 生成 Flux 驱动的运动 JSON 和图像
../.venv/bin/python friction_flux_analyze.py \
  --audio audio_files/stroking1_left_bias.wav

# 3. Create the standard motion figures / 生成标准运动图
../.venv/bin/python friction_visualize.py \
  --json analysis/stroking1_left_bias_flux_friction_motion.json

# 4. Verify JSON compatibility without AUTD or audio / 不打开 AUTD 或音频，验证 JSON 兼容性
../.venv/bin/python friction_play.py \
  --mode simulate \
  --no-audio \
  --no-realsense \
  --json analysis/stroking1_left_bias_flux_friction_motion.json
```

For actual hardware playback, use the same JSON with the real mode only after the AUTD server/TwinCAT chain, 18-device ordering, physical safety checks, and intended audio output are ready.

真实硬件播放时，只有在 AUTD Server/TwinCAT 链路、18台设备顺序、物理安全检查和目标音频输出均准备好后，才应将同一 JSON 用于 real 模式。

## 10. Parameter tuning guide / 参数调节指南

| Observation / 现象 | First adjustment / 优先调整 | Interpretation / 含义 |
|---|---|---|
| Too many events / 事件过多 | Increase `--flux-prominence`, then increase `--flux-smooth-ms` modestly | Suppresses small local texture peaks / 抑制局部细小纹理峰 |
| Important rubs are missing / 漏掉重要摩擦 | Lower `--flux-prominence` gradually | Retains weaker but locally distinct transitions / 保留较弱但局部明显的变化 |
| Duplicate events occur very close together / 出现时间很近的重复事件 | Increase `--min-event-gap-ms` | Adds stronger duplicate suppression / 加强重复事件抑制 |
| Events respond to low-frequency handling noise / 事件被低频手持噪声触发 | Raise the low edge of the Flux band, or inspect band-energy plots | Reduces low-frequency movement influence / 减少低频动作影响 |
| Events are too delayed or too broad / 事件过晚或过宽 | Reduce `--flux-smooth-ms` cautiously | Less smoothing improves temporal sharpness but can reintroduce texture peaks / 平滑更少会提高时间分辨率，但可能重新引入纹理峰 |
| Focus travel is too wide or narrow / 焦点行程过大或过小 | Adjust `--min-length-mm` and `--max-length-mm` | Changes endpoints, not event timing / 改变端点，不改变事件时刻 |
| Stimulation is too strong or weak / 刺激过强或过弱 | Adjust `intensity_scale` in `config.toml`, then verify hardware output | Changes emitted intensity at playback, not audio analysis events / 改变播放发射强度，不改变分析事件 |

Do not tune parameters only to force a desired event count. Inspect the Flux plot and the focus-motion plot together, then check whether each retained peak corresponds to a meaningful physical friction action.

不要仅为了得到某个预期事件数量而调参。应同时检查 Flux 图和焦点运动图，再判断每个保留峰是否对应有意义的物理摩擦动作。

## 11. Limitations and interpretation / 局限性与解释边界

1. **Recording dependence / 录音依赖性**: microphone distance, contact material, rubbing speed, room noise, and gain change the feature distribution. Thresholds should be validated for each recording condition.
2. **Offline processing / 离线处理**: the current workflow analyzes a complete file before playback. It does not yet provide real-time microphone-to-AUTD control.
3. **Mono analysis / 单声道分析**: stereo pan is not used to infer tactile side or direction because the audio is downmixed before feature extraction.
4. **Event semantics / 事件语义**: a retained Flux peak is an acoustic transition selected by the algorithm. It is treated as a full friction event in this mapping, but that correspondence should be checked against annotated recordings when higher reliability is required.
5. **No force calibration / 未做力学标定**: JSON intensity is an AUTD emission parameter, not a measured tactile force or perceived-intensity scale.
6. **No path jitter / 无路径抖动**: the current design intentionally uses smooth endpoint motion. It does not synthesize high-frequency positional vibration from audio texture.
7. **Physical safety / 物理安全**: this software document does not replace AUTD operating limits, hardware safety procedures, participant screening, or experimental approval requirements.

## 12. Technology glossary / 技术词汇表

| Term | 中文解释 | English explanation |
|---|---|---|
| STFT | 将信号切成短窗后分别计算频谱的方法，用于观察频谱随时间的变化。 | A time-frequency transform that computes a spectrum for each short, overlapping window. |
| Hann window | STFT 中使用的平滑窗，可减小窗口边界带来的频谱泄漏。 | A smooth analysis window that reduces spectral leakage at frame boundaries. |
| Spectral Flux | 相邻频谱帧之间的变化量；本项目使用正向变化。 | The amount of spectrum change between adjacent frames; this project uses positive changes only. |
| Frequency-band energy | 某一频段内所有 STFT 功率的总和。 | The sum of STFT power within a selected frequency range. |
| RMS | 描述短时信号能量/响度的均方根量。 | Root-mean-square amplitude, used here as a short-time loudness proxy. |
| dB normalization | 将对数幅度限制并映射到0–1控制范围。 | Mapping logarithmic amplitude into a bounded 0–1 control range. |
| Robust normalization | 使用百分位而不是绝对极值归一化，降低孤立异常值的影响。 | Percentile-based normalization that reduces the influence of isolated outliers. |
| Moving average | 将相邻帧平均以减小快速波动的平滑方法。 | A smoothing method that averages neighboring frames to reduce fast fluctuation. |
| Peak prominence | 峰相对周围低谷的突出程度。 | How far a peak rises above its surrounding local valleys. |
| Onset event | 本项目中由选中 Flux 大峰定义的摩擦事件触发点。 | A friction-event trigger defined here by a selected large Flux peak. |
| Cosine easing | 以平滑起止速度在两端点之间插值的方法。 | A smooth interpolation with zero slope at the beginning and end of a stroke. |
| GainSTM | 将多个按时间排列的超声增益/焦点帧发送给 AUTD 的时序机制。 | An AUTD mechanism for sending a time sequence of ultrasonic gain/focus frames. |
| `PhaseIntensityFull` | 同时完整控制相位和发射强度的 GainSTM 模式。 | A GainSTM mode that fully controls phase and emission intensity. |

## 13. Source of statements / 说明依据

This document is based on the current project code, the generated `stroking1_left_bias_flux_friction_motion.json`, and its associated figures. The numerical reference values in Section 7 are taken from that JSON. No external psycho-physical or force-calibration claims are made here.

本文档依据当前项目代码、生成的 `stroking1_left_bias_flux_friction_motion.json` 及其配套图像编写。第7节的数值参考来自该 JSON。本文未对外部心理物理结果或力学标定作出主张。
