# AUTD FociSTM 与音频同步方案

## 目标

`friction_play.py` 同时播放两条时间轴：

- WAV 音频，由 `sounddevice`/PortAudio 输出；
- JSON 焦点轨迹，由 AUTD 的 FociSTM 输出。

实验模式 3 要求两者同时开始，模式 4 要求 AUTD 比声音晚 500 ms。模式 5
保持相同起点和总时长，但随机改变每次 AUTD 往返移动的时间，从而有意破坏
中间动作与声音事件的同步关系。

## 旧方案的问题

旧实现把未来约 2 到 3 秒的 JSON 轨迹反复打包成 GainSTM，并在播放期间
持续通过旧 TwinCAT 链路更新。一次上传本身可能需要约 1.5 秒，因此存在三个问题：

1. 每次上传耗时会改变下一段的实际生效时间；
2. 相邻 STM 段会重采样和重新从索引 0 启动，边界可能跳动；
3. 同步依赖发送耗时预测，传输抖动会直接变成音频/触觉误差。

## 当前方案

### 1. 一次构建完整路径

程序读取 JSON 的 `stroke_position_unit`，保持固定 150 mm 总行程：

```text
x = 75 mm * stroke_position_unit
```

完整时间轴按 200 Hz 重采样。200 Hz 能精确整除 AUTD 的 40 kHz 载波：

```text
divide = 40000 / 200 = 200
```

默认 51.881 秒素材得到 10376 个 FociSTM 点：

```text
10376 / 200 Hz = 51.880 s
```

与音频/JSON 的时长误差约 1.4 ms。点数低于 FociSTM 的 65536 点限制。

### 2. 双缓冲预加载

在播放前执行：

1. 在 `PatternBank.B0` 输出零强度 Pattern，保持预载期间静默；
2. 通过 UDP 将完整焦点列分块写入非活动的 `PatternBank.B1`；
3. 配置 B1 为 `LoopBehavior.Once`，只播放一次，不自动回绕。

所以完整上传期间不会产生触觉，也不会消耗音频时间。上传耗时只影响实验开始前
等待多久，不再影响播放中的同步。

### 3. 预约硬件开始时间

上传完成后，程序读取 `Client.device_time_now()`，通过：

```text
ActivatePatternBank(
    PatternBank.B1,
    TransitionMode.SysTime(target_device_time),
)
```

预约 FociSTM 在未来的 PTP 设备时钟时间启动。大数据已经提前上传，预约
命令很小，因此不会把完整 STM 的传输时间混入起点误差。

预约窗口至少为 `AUTD response_timeout + 250 ms`（默认 `1.25 s`）。模式 2 虽然
没有音频需要对齐，也必须使用这个安全窗口，因为 `LoopBehavior.ONCE` 的有限循环
不能使用立即切换。如果设备仍返回 transition-time 错误，程序会重新读取
PTP 设备时钟、扩大窗口并重试，最多尝试三次。

### 4. 补偿声卡输出延迟

PortAudio 的 `stream.latency` 表示调用 `stream.start()` 后，声音到达输出端所需的
估计时间。程序在以下时刻调用音频启动：

```text
audio_call_time =
    scheduled_haptic_time
    - requested_autd_delay
    - audio_output_latency
```

因此：

- 模式 3：`requested_autd_delay = 0.0 s`；
- 模式 4：`requested_autd_delay = 0.5 s`；
- 模式 5：`requested_autd_delay = 0.0 s`，但动作节奏使用随机时间轴。

### 5. 条件 5 的可复现不同步轨迹

条件 5 保持音频不变，并继续使用 150 mm 空间行程和完整 FociSTM。第一个动作
开始前的等待与原 JSON 相同；之后，每次端点到端点移动的持续时间从
`0.30～1.80 s` 范围内随机取值。较短的单程时间提高高频段，较长的单程时间
降低低频段；选择每段时间时仍会避开条件 3 的端点到达时间。
默认随机种子为 `5`，因此每次运行得到相同轨迹，便于重复实验。

`endpoint_desync_tolerance_s = 0.15` 表示两个端点到达时间相差超过 150 ms 才
算作错开。程序会同时计算“条件 5 到条件 3”和“条件 3 到条件 5”两个方向的最近
端点差，并取较低比例；该结果必须严格大于
`minimum_desynchronized_endpoint_ratio = 0.80`，否则拒绝播放。

当前默认素材实测两个方向均为 `100%`。实际完整往返频率约为
`0.35～0.91 Hz`，原范围约为 `0.48～0.75 Hz`。FociSTM 仍为 10376 点、
51.880 秒；最后一个动作在
总时长边界直接截断，不会被压缩或突然加速。

## 播放期间的行为

FociSTM 启动后，AUTD 根据自身 200 Hz 硬件时钟遍历全部点。Python 播放循环只
等待结束时间，不再发送焦点、不再重采样分段，也不再根据 UDP 上传耗时追赶
音频。

## 能解决什么

该方案可以解决：

- GainSTM 分段之间的焦点跳跃；
- 播放期间传输耗时变化造成的漂移；
- 每段重新启动 STM 索引造成的轨迹紊乱；
- 依赖约 1.5 秒发送耗时预测造成的起点不稳定。

整段播放的硬件时长误差约 1.4 ms，不会随 52 秒播放继续累积。

## 仍然存在的误差

剩余误差主要来自声卡驱动报告的输出延迟是否准确。WDM/MME 设备的实际延迟可能
与 PortAudio 报告值相差数毫秒到数十毫秒。PTP 预约可以稳定 AUTD 起点，
但无法测量声音真正到达耳机振膜的时刻。

正式实验前建议录制或测量一次声音和超声触觉的物理起点。如果发现固定偏差，应
增加一个音频延迟校准参数；不要重新引入播放过程中的 STM 分段发送。

## 运行命令

```powershell
python friction_play.py 2  # 仅 AUTD
python friction_play.py 3  # 声音与 AUTD 同步
python friction_play.py 4  # AUTD 比声音晚 500 ms
python friction_play.py 5  # 随机往返时间，产生有意不同步
```

启动日志应包含：

```text
Preloading complete FociSTM: points=10376 sampling_hz=200 duration=51.880s
FociSTM preload complete: upload_time=...
Scheduled sync: target_autd_delay=... estimated_autd_delay=...
stm=FociSTM upload=complete-path-once
```
