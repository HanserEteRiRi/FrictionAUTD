# AUTD 与音频同步方案

本文档说明 FrictionAUTD 如何减少 TwinCAT AUTD 触觉轨迹与 Windows
音频播放之间的时间偏差。相关实现位于 `friction_play.py`，运行参数位于
`config.toml`。

## 1. 问题现象

系统需要同时播放：

- 左侧 AUTD 的 GainSTM 触觉轨迹；
- 与该轨迹对应的 WAV 音频。

最初的实现直接按固定频率读取 JSON、发送 GainSTM，然后启动或继续播放
音频。实际运行时出现以下问题：

1. 一次 GainSTM 发送需要约 1.5 秒，但配置的更新周期只有 1 秒。
2. 程序在发送前读取 JSON 时间，GainSTM 真正生效时该时间已经过期。
3. Windows 音频设备自身存在输出缓冲延迟。
4. 发送耗时超过更新周期后，旧实现可能立即追赶已经错过的更新。
5. 高延迟 STM 发送期间，当前短 STM 可能重复循环，产生运动停顿或错位。

一次实际测量结果如下：

```text
AUTD send:       约 1.554 s
Audio device 3:  约 0.128 s
Update period:   1.000 s
```

因此，只在代码中同时调用 `autd.send()` 和 `audio.start()` 并不能保证物理上
同时到达使用者。

## 2. 时间模型

系统分别测量两种延迟。

### 2.1 AUTD 发送延迟

`timed_send()` 使用 `time.perf_counter()` 测量一次完整 GainSTM 构造与
TwinCAT 发送所需的时间。

每次成功发送后，使用指数移动平均更新预测值：

```text
predicted_send_latency =
    0.7 * previous_prediction + 0.3 * measured_duration
```

首次预测值来自 `config.toml`：

```toml
[autd]
expected_send_latency_s = 1.5
```

启动后会输出校准信息：

```text
AUTD sync calibrated: measured_send=1.554s prediction=1.516s
```

### 2.2 音频输出延迟

音频流使用 `sounddevice.OutputStream`。流创建完成后，程序读取 PortAudio
报告的 `stream.latency`，而不是假设音频在 `start()` 返回时已经被听见。

当前稳定使用的设备是 Realtek MME 输出设备 3：

```toml
[audio]
backend = "sounddevice"
device = 3
```

实际日志示例：

```text
Audio ready: ... latency=0.128s
```

曾测试 WDM-KS 设备 15。它报告约 10 ms 延迟，但在当前 Windows 驱动上
调用 `start()` 时返回 `PaErrorCode -9999 / WdmSyncIoctl`，因此没有继续使用。
设备选择以能够稳定启动为优先。

## 3. 预测 GainSTM 生效时刻

发送下一段触觉数据前，程序不再使用当前墙钟时间直接采样 JSON，而是预测
GainSTM 完成上传时音频已经播放到的位置。

使用的计算方式为：

```text
predicted_audio_time =
    start_time
    + elapsed_wall_time
    + predicted_send_latency
    - audio_output_latency
```

其中：

- `elapsed_wall_time` 是本轮播放开始后的经过时间；
- `predicted_send_latency` 是 AUTD 发送耗时的移动平均；
- `audio_output_latency` 是 PortAudio 报告的输出缓冲延迟。

这样，假设某次发送从音频时间 1.0 秒开始、需要 1.5 秒，程序会发送接近
音频 2.5 秒处的触觉轨迹，而不是已经过期的 1.0 秒轨迹。

## 4. 延长每段 STM 的覆盖时间

如果每段 GainSTM 只覆盖一个 1 秒更新周期，而发送本身需要约 1.5 秒，
上一段轨迹会在等待新数据期间重复。

当前实现将每段轨迹的目标持续时间设为：

```text
segment_duration =
    update_period + predicted_send_latency
```

例如：

```text
update_period         = 1.0 s
predicted_send_latency = 1.5 s
segment_duration       = 2.5 s
```

程序随后选择满足 AUTD 40 kHz 分频约束的 STM 参数。当前典型结果为：

```text
frame_count = 100
sampling_hz = 40
divide      = 1000
cycle_hz    = 0.4
duration    = 2.5 s
```

这仍然保持与 UltraSleep 相同的 100 帧量级、`PhaseIntensityFull` 模式、
`Static()` 调制和强度 255，但每段轨迹能够覆盖等待下一次发送的时间。

## 5. 避免积压发送

旧调度方式按固定时间点递增：

```text
next_update += update_period
```

当一次发送超过更新周期时，程序返回后会发现多个更新时间已经错过，并可能
立即再次发送大数据。

当前实现以发送完成时刻重新安排下一次更新：

```text
next_update =
    current_time_after_send + update_period
```

因此系统不会为了追赶旧时间点而连续发送 GainSTM。

## 6. 音频处理

当前主 WAV 为 48 kHz 单声道。程序先复制为双声道、应用左声道偏置，
然后检查所选设备是否支持该格式：

- 支持时直接输出，不重采样；
- 不支持时使用 `scipy.signal.resample_poly` 在内存中转换到设备默认采样率；
- 原始 WAV 文件不会被修改。

左声道偏置在音量处理前应用：

```toml
[audio]
volume = 12.0
pan = -0.8
```

`pan = -0.8` 表示左声道保持 100%，右声道衰减到约 20%。

## 7. 循环播放

每轮音频和触觉结束后：

1. 音频流停止并关闭；
2. AUTD 发送 `Null()` 并关闭当前控制器；
3. 静默等待 0.5 秒；
4. 下一轮重新打开并再次测量发送延迟。

配置如下：

```toml
[playback]
loop = true
loop_interval_s = 0.5
```

使用 `Ctrl+C` 可以终止循环。使用以下命令可以只播放一次：

```powershell
python friction_play.py --no-loop
```

## 8. 当前运行参数

与同步相关的主要配置为：

```toml
[playback]
update_hz = 1.0
sync_audio = true
loop = true
loop_interval_s = 0.5

[autd]
active_side = "left"
response_timeout_ms = 1000
expected_send_latency_s = 1.5
stroke_distance_mm = 150.0

[audio]
backend = "sounddevice"
device = 3
volume = 12.0
pan = -0.8
```

AUTD 输出保持：

```text
active devices: left group, indices 9..17
right group:    Null()
modulation:     Static()
STM mode:       PhaseIntensityFull
intensity:      255
```

## 9. 验证日志

正常启动时应出现：

```text
Audio ready: ... latency=...
AUTD transport: TwinCAT response_timeout=1000ms
AUTD sync calibrated: measured_send=... prediction=...
Audio started at 0.000s.
Synchronized playback: ... autd_side=left intensity=255 ...
```

重点观察：

- `measured_send` 是否在各轮之间大幅变化；
- `Audio status` 是否报告 underflow；
- 是否再次出现 `Failed to confirm the response from the device`；
- 音频设备是否被 Windows 自动切换。

## 10. 已知限制

当前方案属于运行时延迟补偿，不是共享硬件时钟同步。

首次 GainSTM 仍然需要完成上传后才调用 `audio.start()`。因此首次起点还可能
存在约一个音频输出缓冲周期的触觉领先，当前设备约为 128 ms。后续更新会
根据实际 AUTD 发送耗时和音频输出延迟进行补偿。

若实验要求小于数毫秒的严格同步，下一步应使用 AUTD 的双 Segment：

1. 将完整 GainSTM 预加载到非活动 Segment；
2. 使用 EtherCAT `DcSysTime` 安排 Segment 切换；
3. 让音频设备按同一目标时刻启动；
4. 必要时通过麦克风与传感器实测物理输出时间并校准固定偏移。

该方案复杂度更高，但可以消除首次大数据上传造成的不确定性。
