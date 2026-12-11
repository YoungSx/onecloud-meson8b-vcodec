# H.264 码率控制 / Rate control

非零 `BITRATE` 且 `FRAME_RC_ENABLE=1` 时，驱动按完成帧的实际字节数调整
下一帧 QP，跟踪目标平均码率。标准 `BITRATE_MODE` 只提供 VBR；CBR/CQ
返回错误。`BITRATE=0` 或关闭 FRAME_RC 切回固定 I/P QP。

With nonzero `BITRATE` and `FRAME_RC_ENABLE=1`, completed-picture bytes feed
the next picture's QP. This tracks a target average rate. `BITRATE_MODE` exposes
VBR only; CBR and CQ are rejected. Zero bitrate or disabled frame RC selects
fixed I/P QPs.

## 配置与恢复 / Configuration and recovery

控件先保存为待应用配置，取下一帧时在控件锁内生效；当前帧始终按选帧时
的配置记账。改码率保留 I/P 复杂度、清空误差桶；改帧周期或 STREAMOFF/ON
新会话清空历史。取帧时消费 force-key 请求，因此 IDR 编码中收到的另一次
请求留给下一帧。GOP1 和密集强制 IDR 使用 I 模型与每帧预算。配置了周期的
混合 GOP 中，IDR 的预测上限取突发预算与按漏桶调整后的整组媒体预算的较小值。
IDR 实际超出逐幅预算的码量摊入同组 P 帧，P 帧目标最低为标称逐幅预算的
八分之一（至少 1 bit）。改目标码率、GOP 长度或开启新会话时清除这笔分摊。
有界 QP 仍可能无法满足低目标。

Pending controls apply when a picture is selected; that picture is accounted
against the same configuration. Retargeting preserves complexity, clears
the error bucket and computes the next QP with the existing step limits.
A period change or new STREAMOFF/ON session resets history.
Force-key requests are consumed at selection, so a request arriving during an
IDR remains pending. All-IDR and dense forced-IDR runs use the I-picture
model and a per-picture budget. A periodic mixed GOP caps its IDR estimate
at the smaller of the burst allowance and the bucket-adjusted GOP budget.
An IDR's actual cost above the per-picture budget is spread across the GOP's
P pictures, whose budget stays at or above one eighth of the nominal
per-picture budget (at least one bit). A new rate, GOP length or session clears
that debit. The available QP range can still leave some targets unreachable.

普通 P 帧保留经硅片验证的 QP32 上限（受用户 QP 范围限制）。溢出恢复使用
独立 QP 下限，每次提高 6，成功帧不撤销该下限。每个硬件会话累计第三次
溢出，或已到 MAX_QP 仍溢出时，两个队列都终止；已排队的后续帧直接返回
错误。STREAMOFF 清空恢复状态。固定 QP 会话保持用户 QP，同样有失败上限。
零字节、过大码量及没有足够空间拼 SPS/PPS 的输出都报错，不截断 slice。

Normal P-picture prediction keeps the silicon-tested QP32 ceiling, subject
to the user's QP range. Overflow recovery has a separate floor raised by six
steps; successful pictures retain it. The third overflow in a hardware session,
or an overflow at MAX_QP, terminates both queues. Already queued pictures return
errors without another hardware attempt. STREAMOFF clears recovery. Fixed-QP
sessions keep their requested QP and the same bounded failure budget. Invalid
sizes and insufficient space for SPS/PPS return errors rather than truncated
slices.

## 峰值与缓冲预算 / Peak and buffer budget

`BITRATE_PEAK`（bps）和 `H264_CPB_SIZE`（KiB，1024 字节）与 `BITRATE` 成组
设置。两项都为零时保持原行为；启用时两项都须为正，峰值不能低于目标。
峰值上限为 100 Mbps，缓冲上限为 32768 KiB。JPEG 不使用此预算。

Set `BITRATE_PEAK` in bps and `H264_CPB_SIZE` in KiB (1024 bytes), together
with `BITRATE`. Both zero preserves the existing behavior. Enabling requires
both positive and peak at least the target. Limits are 100 Mbps and 32768 KiB.
JPEG does not use this budget.

峰值预算首次启用时从满缓冲开始，按协商帧周期补充额度。低于容量时累积
整数除法余数，额度达到容量时清除余数。
流内编码硬件重新初始化后继续使用本次 V4L2 流的剩余额度和余数。
完成 AU 的全部字节（含 SPS/PPS）从额度扣除。单幅 AU 不能超过缓冲容量，
连续帧的码量受缓冲加媒体时间峰值预算约束。收紧缓冲会夹紧剩余额度，
增大缓冲或改峰值不会重新赠送一次突发。STREAMOFF/ON 才开启新会话预算。

Enabling the peak budget starts it with full credits. Each negotiated frame
period refills them. Fractional credit accumulates below capacity and is
discarded when credits reach capacity. Hardware recovery
within a V4L2 stream preserves the remaining credits and carry. Every completed access unit,
including SPS/PPS, spends credits. One access unit cannot exceed the capacity;
contiguous pictures are bounded by capacity plus the media-time peak allowance.
Shrinking clamps existing credits. Enlarging or retargeting does not grant a
fresh burst. STREAMOFF/ON starts a new session budget.

预测 QP 可以在经验证的范围内提高，但硬件不能保证任意内容都达到目标。
S805 实机 `-p motion -r 30/1`（`NV12`）对照已观测到该饱和边界：`640×360 @ 500k` 输出
`60/60`（`current_bps=1232701`、`qp=32`、`saturated=57/60`），提至 `1600k` 时收敛为
`1496926` bps（`qp=26`、`saturated=0`），`1920×1080 @ 1000k` 则饱和在 `11414056` bps
（`qp=32`、`saturated=28/30`），三组均完成独立软解。
开启帧码控且已完成图像超出显式预算时，驱动按首次码量预测更高 QP 并重试一次。
IDR 最高到 MAX_QP；P 帧最高到码控的 P 帧上限（QP32，受用户 QP 范围限制），
已在该上限的 P 帧不重试，仍按预算失败终止。失败或超时的命令不重试。
预算包含 SPS/PPS，只有符合预算的结果才会交付、扣除额度并成为下一幅的参考。
S805 实机上超出预算的首个 P 帧以 QP23 重试后交付，后续 P 帧与同一 QP 序列的直接编码一致，
见[实机记录](validation-records.md#12-06-h264-p-帧峰值预算重试)。
预算仍无法满足时，AU 的 payload 清零，两个队列进入错误状态，后续已排队帧跳过硬件。
进行中的 drain 被取消，后续 START 和 STOP 返回 `EIO`，不产生 LAST 或 EOS。
客户端须报告失败。此处是 VBR 码量约束，没有严格 CBR、HRD signaling 或填充字节，
也不会按网络发送时间限速。
同时核对固定 `encoder.c`：S805 并无主机可控 `CBR` 微码路径（`ME_F_SKIP_SAD`/`WEIGHT` 已与 `me_mode != 3` 一致）。
厂商驱动在图像完成后读出码量，单独的提交操作才更新帧号、POC 和参考画布。
固定编码库中的 M8 Fast 源码也用 FULL 模式在提交前重发同一幅 IDR。
同一库的 M8 源码为一幅 P 帧先后运行 FULL 模式的 IDR 和 P 预编码命令，再单独提交。
[厂商提交操作](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/amports/encoder.c#L2066) ·
[M8 Fast 重试命令](https://github.com/khadas/libencoder/blob/bfee62dad4f7ebb6d1705df8522da871dcad861e/amvenc_264/bjunion_enc/enc/m8_enc_fast/m8venclib_fast.cpp#L309) ·
[M8 P 帧预编码](https://github.com/khadas/libencoder/blob/bfee62dad4f7ebb6d1705df8522da871dcad861e/amvenc_264/bjunion_enc/enc/m8_enc/m8venclib.cpp#L3935)

Prediction may raise QP within the verified range. Hardware cannot reach every
target for every scene. With frame rate control enabled, a completed picture
that exceeds the explicit budget is encoded once more at a QP predicted from
its size. IDR retries may reach MAX_QP. P retries stop at the rate-control P
ceiling: QP32 within the user's QP range. A P picture already at that ceiling
is not retried and still fails the budget. Failed or timed-out commands are not
retried. Only a result within budget, including SPS/PPS, is delivered, charged
and becomes the next reference. On the S805, an over-budget first P picture
was retried at QP23 and delivered; later P pictures match a direct encode of
the same QP schedule.
An unresolved budget violation clears the access unit payload, fails both
queues, and cancels any pending drain. Later queued pictures skip
hardware. START and STOP return `EIO` until stream reset, with no LAST or EOS
for the failed drain. Clients must report the failure. This is a
VBR output envelope. It does not implement strict CBR, HRD signaling, filler bytes or
network-time pacing.
The vendor driver reads picture size at completion. A separate submit operation
advances the frame number, POC and reference canvas. The pinned M8 Fast source
repeats the same IDR in FULL mode before submitting it. The M8 source in the
same library runs FULL-mode IDR and P pre-encode commands for one P picture
before its separate submit.
[Vendor submit operation](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/amports/encoder.c#L2066) ·
[M8 Fast retry command](https://github.com/khadas/libencoder/blob/bfee62dad4f7ebb6d1705df8522da871dcad861e/amvenc_264/bjunion_enc/enc/m8_enc_fast/m8venclib_fast.cpp#L309) ·
[M8 P pre-encode](https://github.com/khadas/libencoder/blob/bfee62dad4f7ebb6d1705df8522da871dcad861e/amvenc_264/bjunion_enc/enc/m8_enc/m8venclib.cpp#L3935)

官方 FFmpeg 是兼容目标，使用标准 `-b:v`、`-qmin/-qmax`、`-g` 和输出帧率；
不依赖私有扩展。驱动 `BITRATE_PEAK`/`H264_CPB_SIZE` 仍供直接 V4L2 客户端
使用。检查的官方 7.0.2、8.1.3 和 master 没有把 `maxrate/bufsize` 转成这两项
控件；参数能解析不代表硬件收到了限制。此前 `v4l2_rate_limit` 是实验扩展，
已经移除，不应部署旧实验镜像来取得它。来源和 ioctl 证据见
[官方 FFmpeg 适配](ffmpeg-compatibility.md)。

Official FFmpeg is the compatibility target. Use its standard bitrate, QP,
GOP and output-frame-rate options. Direct V4L2 clients may use the driver peak
and CPB controls. The checked official wrappers do not map maxrate/bufsize to
those controls. The earlier private rate-limit experiment is retired; accepting
an option does not establish delivery to hardware.

```sh
ffmpeg -nostdin -c:v h264_v4l2m2m -i input.mp4 -an \
  -c:v h264_v4l2m2m -b:v 1600k -qmin 20 -qmax 32 -g 30 \
  -r 30000/1001 -fps_mode cfr output.h264
```

软件帧输入的可复现空指针、drain 与终止错误保留为独立可选 bug 修复，
默认构建不应用，不添加功能扩展。队列数量 `num_capture_buffers` 与 CPB
容量无关；不能用另一个进程的 `v4l2-ctl` 设置 FFmpeg 会话。

Reproducible raw-input, drain and terminal-error fixes remain optional bug
patches, not default build changes. V4L2 queue counts are unrelated to CPB
capacity. Another process's v4l2-ctl open does not configure FFmpeg's context.

## 媒体时间与观测 / Media time and diagnostics

`S_PARM` 返回采用的帧周期。分子/分母通过有理数近似限制在 65535 内，超过
240 fps 返回 ERANGE；此范围属于 ABI 算术边界，不代表 S805 吞吐能力。
码率与编码耗时无关，按此周期计算媒体时间预算。

`S_PARM` returns the negotiated period, approximated with numerator and
denominator at most 65535. Rates above 240 fps return ERANGE. This is an ABI
arithmetic bound, not a throughput guarantee. Budgets use media time, independent
of how quickly the encoder runs.

```sh
cat /sys/kernel/debug/meson-venc/rate_control
```

| 字段 / Field | 解释 / Meaning |
| --- | --- |
| `frames`, `bytes` | 当前配置下完成的 RC 帧数与码量，包含 SPS/PPS / Completed RC pictures and bytes, including headers |
| `target_bps`, `current_bps` | 目标与约一秒媒体窗口的实际码率 / Target and measured rate over approximately one media second |
| `window_ns` | 当前窗口实际时长，启动阶段可能不足一秒 / Actual window duration, shorter during startup |
| `peak_bps` | 本配置下观测到的最大窗口值，包含启动短窗口；不是严格一秒峰值 / Maximum observed window rate, including startup windows |
| `qp`, `saturated_frames`, `saturated_ns` | 最近 QP、累计达到预测上限的帧数与时长 / Last QP and accumulated saturation |
| `overshoots`, `overflows` | 超目标窗口采样次数与码流缓冲溢出次数 / Window overshoot samples and bitstream overflows |
| `peak_limit_bps`, `cpb_bytes` | 当前启用的峰值与缓冲容量 / Active peak allowance and capacity |
| `credit_bits` | 剩余媒体时间额度 / Remaining media-time credits |
| `budget_violations`, `limit_terminal` | 超预算次数与会话终止状态 / Budget violations and terminal state |

窗口最多 240 帧；媒体时长采用整数纳秒，边界可能多包含一帧。帧率/目标/
RC 启用状态重置时观测清零。字段在自旋锁内快照，固定 QP 不累计 RC 帧。
累计连续饱和至少一秒且实际超过目标 10% 时，每个配置记录一次警告。
混合 GOP 中低于 IDR 自身上限的单个周期 IDR 不清除相邻 P 帧的饱和计时，
也不计入饱和帧数及其时长。

The window holds at most 240 pictures and uses integer nanoseconds, so its
boundary can include an extra picture. Rate/period/RC restarts reset the
measurement. Readers obtain a locked snapshot. Fixed-QP pictures do not count
as RC pictures. At least one media second of continuous saturation with a rate
over 110% of target produces one warning per configuration.

## 已验证边界 / Verified limits

[峰值/缓冲兑现验收](validation-records.md#编码质量与码率)记录新控件、
FFmpeg raw 输入、失败传播及恢复的验证。下述目标跟踪数据来自较早候选，
不是新预算控件的峰值证明。

The [peak/buffer acceptance](validation-records.md#编码质量与码率)
records the new controls, raw input, failure propagation and recovery. The
target-tracking figures below belong to an earlier candidate.

[2026-11-21 实机记录](validation-records.md#编码质量与码率)将可达目标、
饱和目标、队列终止及失败的工具实验分开记录。640×360 全 I、目标 2.5 Mbps
的稳态码率从 2.900 Mbps 改为 2.441 Mbps；30000/1001、目标 1.6 Mbps
得到 1.588 Mbps。1080p 合成运动在目标 1/2/4/8 Mbps 下仍约 10.35 Mbps，
QP32 饱和；不能把这些结果外推成所有视频的最低码率。

The [silicon record](validation-records.md#编码质量与码率) separates
reachable targets, saturation, queue termination and failed tool experiments.
The 640×360 all-IDR steady rate at a 2.5 Mbps target improves from 2.900 to
2.441 Mbps. At 30000/1001, a 1.6 Mbps target yields 1.588 Mbps. Synthetic
1080p motion still saturates near 10.35 Mbps for targets of 1/2/4/8 Mbps.
These samples do not establish a minimum rate for every video.

12-10 同一 S805 的 NV12 输入矩阵：640×360、30000/1001 fps、GOP30，
每组 60 幅。下表是完整裸 H.264 字节数除以媒体时长的平均值，不是驱动
最后一秒的窗口值，也不包含音频、TS 或网络开销。

| 输入 | 目标 500 kbps 的实测 kbps | 目标 1600 kbps 的实测 kbps |
| --- | ---: | ---: |
| static | 560 | 1309 |
| motion | 1322 | 1562 |
| scene | 1780 | 1844 |
| noise | 44612 | 44910 |

八组共 480 幅均交付并独立软解；前三类逐帧各平面通过 30 dB，noise
两组最低 Y 仅 14.88/24.80 dB，不能计作质量通过。CBR 控件拒绝和随后
两幅普通编码恢复通过。这是可达性测量，没有新增严格 CBR 或改善低目标
饱和的实现；[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24) 保持开放。

The table measures complete H.264 streams over media time, excluding audio,
container and network overhead. Each run contains 60 pictures. Non-noise
inputs pass 30 dB per plane; noise fails that quality gate. Rejecting CBR and
recovering normal encoding do not implement strict CBR.

v0.6.38 实机用同一 320×240 静态样片和 300 kbps 目标对照 GOP 12 与
GOP 2，分别得到 175.3 与 508.4 kbps。GOP 2 固定 I/P QP 为 51/32 时，
六幅 IDR 的非残差宏块语法已超过整段预算。640×360 运动片的实测
P 帧码量主要来自非残差语法，隔离测试的运动搜索精度设置均未降低码率。
显式 CPB 超限返回 `EIO`，新会话恢复交付。见
[FULL 模式实机记录](validation-records.md#12-11-h264-300-kbps-与复杂-p-帧的-full-模式边界)。

On v0.6.38, the same 320×240 static input at a 300 kbps target produced
175.3 kbps with GOP 12 and 508.4 kbps with GOP 2. With GOP 2 at fixed
I/P QPs 51/32, the six IDRs' non-residual macroblock syntax alone exceeded
the clip budget. Non-residual syntax also dominated the 640×360 motion
sample's P pictures. The tested motion search settings gave no rate reduction.
Explicit CPB exhaustion returned `EIO` and a fresh session encoded normally.

启用帧码控时，0 < 目标码率 ≤ 500 kbps、可见图像不超过 640×360 的
H.264 NV12 或 NV12M 会话在启动时选择 SW_MIX。微码就绪后才发布宏块
缓冲。运动搜索使用上一张已提交图像的原始亮度，残差使用重建参考帧。
可通过编码模块参数 `sw_mix=0` 选择 FULL。码率按 VBR 媒体窗口核对，
CBR 控件仍返回不支持。见 [SW_MIX 实机记录](validation-records.md#12-11-sw_mix-低码率验收)。

With frame rate control enabled, an H.264 NV12 or NV12M session selects
SW_MIX at startup for a positive target up to 500 kbps and visible dimensions
up to 640×360. Macroblock data is published after firmware readiness. Motion
search uses the previous committed source luma and the residual uses the
reconstructed reference. Set the encoder module parameter `sw_mix=0` to
select FULL. Rate targets are evaluated over VBR media windows. The CBR
control remains unsupported.

OpenList 默认 `warn` 跟踪目标并报告实测 HLS 偏差。官方 V4L2 路径的
`downscale` 在峰值/缓冲留空时按试编码平均码率选择尺寸，不宣称 CPB
保证。显式强制预算须使用原生支持相应选项的编码器；不为此 fork FFmpeg。
短探测不能预测后续场景；音频/TS 与网络发送预算另计。

OpenList defaults to target tracking and measured warnings. V4L2 downscale
without explicit peak/buffer limits selects geometry from measured probe output;
it does not promise a hardware CPB envelope. Required explicit limits need an
encoder with native support. No FFmpeg fork is maintained for this feature.
