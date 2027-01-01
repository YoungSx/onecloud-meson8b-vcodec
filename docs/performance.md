# 阶段测量与 GE2D 验证

性能目标使用固定输入、完整帧数、相同质量与应用原命令。驱动计数记录
转换/拷贝的累计耗时，不能相加后当作总耗时；硬件、CPU 与工作队列会重叠。
本机历史数据不能代替候选模块的测量。

v0.6.52 已正式部署（配套 OpenList 镜像保持 `0bf799d3`）。本次将 Meson8b
`VDEC_1` 从 `182.14 MHz`（`fclk_div7 / 2`）切至固定父钟 `255.00 MHz`
（`fclk_div5 / 2`，零 DT overlay 改动，不触碰 `mpll2` / `rgmii_tx_en` /
`clk81` / `vpu` / `vdec_hcodec`），并在 `venc_work()` 加入单上下文有界
批处理续跑（≤16 帧）以消除 `system_wq` + `system_unbound_wq` 双重跳转。
直调 `shared-transcode.py --stream-ts`（1800 帧）A-B-C-A-B-C / A-B-A-B
实测从 **42.846 s**（1.40×）降至 **36.984 s**（**1.622×** / 48.7 fps，
编码器空闲从 `7.762 s` 降至 `0.103 s`，`queue_ms` 从 `191.0 ms` 降至
`17.2 ms`）。完整 OpenList API + HLS 分片试运行 1800 帧为 **45.219 s**
（`idle_s` `1.311 s`），正式复验 **43.325 s**（**1.385×**，`idle_s`
`0.509 s`，`wait_s` `34.875 s`），均超过 1.3×（≤46.15 s）并保持零 CPU
帧复制与 8 MiB DMA 预留。
见[本次验收](validation-records.md#v0652-vdec1-255-mhz-与-venc-批处理续跑)。

上一在役版本 v0.6.51 已正式部署（配套 OpenList 镜像保持 `0bf799d3`）。本次拆短
`esparser_queue_all()` 的 `sess->lock` 与 H.264 输入 `input->lock`
临界区（独立 `input_lock` + `esparser_wait_idle()` 同步停机/重启，
Annex-B 解析移出 `input->lock`，去除同步发布时的冗余唤醒，并在调用
`prepare_input_size()` 前预检 VIFIFO 空间），保留固定五槽 CAPTURE、
两槽严格编码输入及画质/时钟/CMA 不变。试运行 1800 帧 API 墙钟
**44.539 s**（`endlist` 6.606 s、`play` 0.590 s，单次超过 1.3×），
正式复验 **47.760 s**（`endlist` 6.616 s、`play` 0.581 s）；因跨次
波动，持续 1.3×（≤46.15 s）仍保持开放。
见[本次验收](validation-records.md#v0651-esparser-与-h264-输入锁范围拆短)。

上一在役版本 v0.6.50 已正式部署（配套 OpenList 镜像保持 `0bf799d3`）。本次消除
`vdec/` H.264 输入元数据层每帧整表拷贝与 2048 槽全表线性扫描，改用稀疏
SPS/PPS 脏位同步、活跃条目打包快照、O(1) `last_idx` 缓存、稀疏提交
undo-log 与按 `count` 早停扫描，保留固定五槽 CAPTURE、两槽严格编码输入
及画质/时钟/CMA 不变。试运行 1800 帧 API 墙钟 **44.708 s**（`endlist`
6.667 s、`play` 0.606 s，单次超过 1.3×），正式复验 **50.952 s**
（`endlist` 11.771 s、`play` 1.615 s）；因外部入口与负载波动，持续
1.3×（≤46.15 s）仍保持开放。
见[本次验收](validation-records.md#v0650-h264-解码输入元数据稀疏事务优化)。

上一在役版本 v0.6.49 已正式部署（配套 OpenList 镜像保持 `0bf799d3`）。本次移除解码
CAPTURE 到编码器间的单幅中间队列，并对 `scripts/shared-transcode.py`
启动预检实施并行 `probe`/SHA-256、去重中间哈希、精确整数时间基/音频清单
校验及不参与准入信任的 MP4 `stsd` 并发预算扫描提示，保留固定五槽 CAPTURE、
两槽严格编码输入及准入/就绪前两次全文件 SHA-256 校验。正式在役复验 60 帧
API 墙钟 **6.517 s**、1800 帧 **48.758 s**（`endlist` 8.702 s、
`play` 0.662 s，均在 8 MiB DMA 预留、零 CPU 帧复制下通过画质/PCM/PTS/尾部
核验）。1.3×（≤46.15 s）仍未达到，剩余启动耗时主要在外部 OpenList 入口。
见[本次验收](validation-records.md#v0649-直连供帧与启动预检优化)。

上一在役版本 v0.6.48 与 OpenList `0bf799d3` 已正式部署。独立源校验在硬件准入前完成，
使用现有 Python/OpenSSL 的完整 SHA-256；入队前核对文件身份，结束后再次
全文件校验。S805 同一 18.5 MB 输入的两次独立测量：Go 1.138/1.045 s，
Python/OpenSSL 0.443/0.432 s，摘要一致。旧启动握手未消除 CAPTURE 等待，
已淘汰；未改变队列数量、画质、码率、原 64 MiB CMA 或安全父钟。

完整试运行的前七次交接均就绪，原第 5/6 幅约 0.8–1.2 s 等待消失；
剩余启动 CAPTURE 间隙约 261 ms，稳态仍有供帧空闲。试运行 50.72 s，
正式安装 56.93 s（1.054×），各 1800 帧/30 段、画质、PCM、PTS、尾部及
持续 8 MiB DMA 预留通过。正式编码等待 39.515 s、空闲 7.054 s、转换
21.322 s；计数重叠，且窗口间有波动，不认定稳定整链收益。1.3× 未达到。
见[本次验收](validation-records.md#v0648-编码等待追踪与供帧准入)。

上一在役版本 v0.6.47 与 OpenList `3bb56a11` 已正式部署。视频共享管道限定启动探测，
主机 18/48 帧前缀在保持管道打开时约 61 ms 发布封闭 HLS 分段，完整帧像素
和相对 PTS 一致；原始 AAC 输入和普通 FFmpeg 不变。encoder 在 M2M 交还前
完成当前任务计时，修复下一任务读取旧结束时间的竞争，不能将计数修复当作
编码加速。五槽共享 CAPTURE、两槽严格输入及单幅中间队列保留。

同窗口旧 API 为 53.41 s，新组合试运行 51.75 s、正式复验 48.80 s（1.229×）。
完整 1800 帧/30 段的画质、PCM、PTS、尾部与持续 8 MiB DMA 预留通过。
正式转换 13.048 s、编码等待 31.056 s、空闲 8.788 s；计数有重叠，且硬件
等待、转换和负载均变化，不宣称稳定吞吐收益。实际首段取回 10.92 s 时编码
111/1800 帧，生产者仍在运行；ENDLIST 只说明已知 VOD 范围，不能独立证明
生产完成。更深排队未获稳定收益，四槽候选首帧失败，均未采纳。
1.3×（≤46.15 s）、HEVC 更广持续余量和长期可靠性继续开放。见
[正式包验收](validation-records.md#v0647-共享视频启动探测与计时修复)。

v0.6.46 默认 `auto` 按会话选择转换路径：共享 producer 显式请求五个
连续 CAPTURE 缓冲，严格编码输入限制为两个；普通 FFmpeg 保留 NEON 和
原队列分配器。全局固定共享池会破坏普通 MKV/TS 客户端，GE2D 中转也
增加复制开销，因此这些诊断模式不作为生产默认。

真实生产 OpenList API 的固定 60 秒/1800 帧 H.264/AAC HLS 试运行耗时
51.57 s（1.163×），全程持有 8 MiB DRM DMA 预留。GE2D 直写与编码
直读各 1800 次，驱动 CPU 帧复制为零；转换累计 13.091 s、编码等待
31.084 s、编码空闲 10.053 s。完整逐帧质量、音频 PCM 和源相对时间线
已独立验证；当前结果仍超过 1.3× 所需的 46.15 s。计数彼此重叠，不能
相加或据此承诺某项改动的收益。正式安装后同参数复验为 61.87 s
（0.970×），转换 16.992 s、编码等待 34.933 s、编码空闲 12.385 s。
两次结果显示生产吞吐仍有波动，不能仅用较快的一次宣称稳定实时。见
[正式包验收](validation-records.md#v0646-ge2d-自动模式正式部署)。

12-28 的命令/任务追踪将编码器空闲拆成了缓冲供给和调度等待：60 幅基线
命令至 IRQ 平均 18.85 ms，IRQ 至等待返回平均 0.14 ms，已有缓冲时的
M2M 派发平均约 73 μs。最长 485 ms 间隙在等 CAPTURE 回收，不能归因于
worker 调度。消费者启动握手没有消除它，未采用。配套 OpenList
`a7d37d89` 对已准入、格式起始时间为零的 MP4 音轨跳过重复 stream-info
探测，保留非零起点的原始时间线处理。短测累计供帧等待约 384 ms，最长
CAPTURE 间隙约 210 ms；不同窗口的硬件等待和负载也有变化，不能用短片
推算完整吞吐。正式在役状态仍以[部署快照](rollout-status.md)为准。

下一步按测量推进：

1. 使用现有阶段计数定位编码硬件等待中的帧类型、码率和固件阶段；先在
   主机核对同芯片协议，再做有界实机 A/B，保留去块滤波、码率和画质。
2. 对照 producer 启动、队列供给和 HLS 首段时序，减少可证实的空闲；
   保留固定两槽编码输入、回压和取消，避免用扩大缓冲换吞吐。
3. 缩减 GE2D 转换命令与平面访问开销，逐帧核对裁剪、色度、PTS 和
   DMA 所有权；普通 FFmpeg 的 NEON 路径继续作为兼容性回归。
4. 补 HEVC 高参考、缩放和会话重开的持续余量验收，再扩大生产范围；
   当前 H.264 的 8 MiB 预留结果不代表所有码流或长期稳定性。

当前性能增量减少 H.264 已完成头部后的非零载荷扫描、非对齐裁剪窗口的
标量复制、连续编码输入的零长度填充调用、共享链预算预检的逐包摘要与
重复整文件读取，以及 GE2D 1:1 转换的字节平面命令数。S805 实机 13/60/
1800 帧均通过内容、音频时间线和分段验收；32 位字复制把解码转换降至
约 6.84/6.87 ms/幅（短测）和 8.65 ms/幅（1800 帧并发），完整应用墙钟
52.166 s（1.150×），仍低于 1.3×。临时禁带去块滤波的 FULL 微码为
50.600 s（1.186×）但质量下降，未采用。完整文件 SHA-256、逐帧内容与
PTS 检查继续执行；1.3× 的同输入、同质量验收范围见
[本轮验证](validation-records.md#12-26-7-ge2d-字复制候选与准入身份复用)。

12-27 的编码器只读阶段计数显示：1800 帧总墙钟 55.383 s 中编码
`work_ns` 为 38.120 s，其中 `wait_ns=37.276 s`；`idle_ns=7.212 s`、
`queue_ns=0.146 s`，`reset_ns=0.027 s`，`start_ns=0.040 s`。调度 A/B
中 `performance` 结果 50.442–50.731 s（最好 1.190×），拆分 IRQ 反而
退化到 54.666 s，未形成可达 1.3× 的收益，也未采用持久调度变更。见
[阶段计数与调度 A/B](validation-records.md#12-27-编码器阶段计数与调度-ab)。

## 编码器命令与供帧追踪

`meson8b_venc` 的两个 tracepoint 默认关闭。命令事件的 phase 0/1/2
分别表示发命令、有效完成 IRQ 和等待返回；任务事件的 phase 0/1/2/3
分别表示入队、M2M 派发、worker 开始和交还。交还时的 SRC/CAPTURE
ready 数仍包含当前缓冲，分析下一任务时须各减一。FULL 微码可对 P 命令
报告 IDR_DONE，等待函数暂报 `-EIO` 后由编码调用者接受，不能将这个别名
当作坏帧；其他失败或不完整追踪应拒绝用于正常时延结论。

在独立 tracing instance 使用统一 `mono` 时钟，仅追踪一次有界 H.264
任务。停止追踪后保存 `trace` 与各 CPU 的 `stats`，关闭事件并移除自己
创建的 instance，避免影响其他追踪。离线分析不加载模块或启动转码：

```sh
python3 scripts/analyze-encoder-trace.py build/reports/encoder.trace \
  --stats build/reports/encoder.stats --expected-commands 60 \
  --report build/reports/encoder-timing.json
```

分析分开记录命令至 IRQ、IRQ 至等待返回、缓冲供给、就绪后派发及 worker
唤醒，另按 IDR/P 命令分类。输入必须包含完整任务和零丢失的 per-CPU
统计；脚本拒绝截断、超时和不匹配的事件。picture-command 数包含重编码
尝试，不能替代输出帧数、完整像素、音频和吞吐验收。

已知共享链逐帧保序、没有丢弃/重复或重编码时，可在同一 tracing instance
同时启用 `meson_vdec:pool_capture` 和 `meson_vdec:pool_capture_done`。
后者在转换结束、元数据赋值后、交还用户空间前记录完整边界，默认关闭。
采集必须从单次会话开始前至最后编码任务交还后，使用统一时钟并保存零丢失
统计。联合分析只支持一个 decoder minor 和一个 encoder context：

```sh
python3 scripts/analyze-encoder-trace.py build/reports/shared.trace \
  --stats build/reports/shared.stats --expected-commands 1800 \
  --join-capture --warmup-frames 30 \
  --report build/reports/shared-timing.json
```

转换前后的 minor、槽、CAPTURE index、时间戳和从零开始的 sequence 必须
一致，且转换、源入队、派发、worker、命令及交还边界必须完整有序。
时间戳可能是 opaque cookie，不按其数值重排。编码任务事件没有帧身份，
因此调用者仍须确认原始帧到编码源入队的一一对应关系；多会话、重开、
跳帧或重编码不能使用此模式。

若要判断缩放器为什么等下一帧，再启用 `meson_vdec:pool_picture_ready`。
这个事件记录解码后的画面进入待交付队列的时刻。联合分析按入队顺序核对
minor、槽和时间戳，拒绝缺失或错配的记录。旧追踪完全没有此事件时仍可分析。
`capture_supply.steady_state.capture_gaps` 将上一次转换完成到下一次成功
选取 CAPTURE 缓冲的间隔拆成两段。画面入队前的时间记入
`waiting_for_picture`，其余记入 `ready_to_selection`，后者包含等空闲缓冲
和调度的时间。提前入队的画面只计上次转换结束之后的等待。两段之和为
`total`，与下述编码器空闲可能重叠，不能相加。

`capture_supply.steady_state` 默认排除前 30 幅，按 IDR/P 统计硬件等待。
每个空闲区间分成 CAPTURE 选择、剩余转换、完成后至源入队、随后等待编码
CAPTURE、就绪后派发，五项互不重叠且完整覆盖交还至下次派发。源与编码
CAPTURE 可并行等待；这里先划分源就绪前的时间，再划分其后的 CAPTURE
等待，描述时序而不证明根因。完整转换与完成至源入队统计包含正常编码
重叠和背压，不能直接当作空闲收益。

12-29 的三组 1800 幅有界追踪表明，新增压缩队列会把部分空闲转为编码
CAPTURE 等待；TS 字节队列也未获得可确认的端到端收益，因此均未采纳。
P 命令等待随运行窗口波动，不能用单次空闲下降宣称整链提速。生产仍使用
v0.6.48；候选边界和验收缺口见
[本轮分析](validation-records.md#12-29-p-帧等待与稳态供帧追踪)。

## 可复用测量入口

在具备取证/恢复条件的测试设备上，对解码、缩放、编码及完整命令分别运行
[measure-pipeline.py](../scripts/measure-pipeline.py)。脚本直接执行参数列表，
不经过 shell，不加载模块、不修改服务。输出必须是新文件；先运行命令，再
独立软件解码并核对完整帧数，超时或短输出失败。可提供相同 NV12 格式的
软件 framemd5 参考，进一步核对每幅图像；有损编码输出应另外比较 PSNR，
不能要求与输入哈希相同。
报告和日志路径必须与媒体、参考和待验证测量文件分离，检查范围包含 HLS
播放列表引用的分段及软/硬链接。HLS 命令运行时暂存日志，结束后复查新分段
才写入正式日志和报告路径。
命令在独立本地进程组中运行；超时或 SIGTERM/SIGINT 取消时先发送 SIGTERM，
给包装器最多 5 秒回收子进程，再强制清理残留进程组并回收直接子进程。
此边界不包含 Docker daemon 或远程服务创建的任务，它们需要调用方管理取消。

```sh
python3 scripts/measure-pipeline.py --stage decode \
  --report build/reports/decode.json --output build/reports/decode.nut \
  --frames 300 --media-seconds 10 --reference reference.md5 -- \
  ffmpeg -nostdin -v error -filter_threads 1 -c:v h264_v4l2m2m -i input.mp4 \
  -map 0:v:0 -an -pix_fmt nv12 -threads:v 1 -c:v rawvideo \
  -fps_mode passthrough build/reports/decode.nut
```

JSON 记录真实 argv、命令墙钟时间、子进程 CPU、采样到的最小普通内存/CMA、
decoder `convert_ns` 和 encoder 阶段计数等差值。编码器阶段计数包含
`work_ns`、`idle_ns`、`queue_ns`、`wait_ns`、`stage_ns`、`input_wait_ns`、
`capture_ns`、`start_ns`、`reset_ns`、`activate_ns`、`stop_ns`（均为
纳秒累计）及 `work_frames`，仅用于诊断，不含行为改变。CPU 转换路径的
`convert_sync_ns` 单独累计缓存 DMA 同步，`convert_copy_ns` 累计复制和字节序转换。
GE2D 中转的复制仍由 `capture_copy_ns` 记录。`system_cpu_seconds`
是计时区间内所有 CPU 的状态累计秒数，包含内核工作队列、容器任务和并存业务。
`system_load_average` 记录命令前后的 1、5、15 分钟负载。`child_cpu_seconds`
仍统计直接子进程及其已回收的子进程，`docker exec` 启动的容器任务由整机统计覆盖。
内核累计计数回退时，该状态的秒数记为 `null`。软件验图在计时区间外，失败日志
与报告保留在指定报告目录。驱动计数受其他会话影响，输出容器和磁盘 I/O 也计入耗时。
音频阶段可用原版 FFmpeg 的 `-benchmark` 单独测量，再用完整命令检查音视频
时间线。需要验收音视频输出时，增加`--audio-seconds`指定预期音频时长：

```sh
mkdir -p build/reports/av-hls
python3 scripts/measure-pipeline.py --stage av-hls \
  --report build/reports/av-hls/result.json --output build/reports/av-hls/index.m3u8 \
  --frames 300 --media-seconds 10 --audio-seconds 10 --timeline-tolerance 0.05 -- \
  ffmpeg -nostdin -v error -i input.mp4 -map 0:v:0 -map 0:a:0 \
  -c:v copy -c:a aac -hls_time 2 -hls_list_size 0 \
  -hls_segment_filename build/reports/av-hls/segment-%03d.ts \
  build/reports/av-hls/index.m3u8
```

示例输入为300幅/10秒且有10秒音频，视频仅复制，用于封装/音频阶段；完整
硬件链应保留应用原argv。`--ffmpeg`与`--ffprobe`选择独立软件验证工具，
验图/验音仍在计时区间外。原版ARM工具现启用标准HLS demuxer，无FFmpeg
源码修改。已验证范围是有限、未加密的本地MPEG-TS HLS，不是直播/加密/网络
或全部OpenList组合。

音频检查读取首个音轨每幅软解的样本数和原时间戳，核对累计样本时长、
逐幅连续性和首尾音画偏差；不使用容器duration冒充完整解码。视频时间戳
也必须连续，无法取得有效时序则失败。默认容差50 ms用于AAC首尾padding，
可显式调整；它不放宽逐幅断口检查。JSON分别标记`audio_timeline_checked`
与`audio_content_checked`，后者当前为false：不校验波形质量或音轨选择是否
符合应用要求。视频仍核对完整帧数及可选参考哈希；解码错误、音频缺失/
缩短、错位、断口和分段缺失均不能算成功。m3u8 的 `output_sha256` 覆盖
列表。分离测量另用 `hls_segment_sha256` 记录各分段的散列。

有损视频验收可增加 `--video-reference reference.mp4 --minimum-plane-psnr 30`，
逐帧检查 Y/U/V 都严格超过30 dB。参考也必须完整解码为指定帧数；按帧序比较，
不缩放、平移、补帧或重排输出，原音视频时间戳仍由上述时间线检查独立核对。
`--minimum-speed 1.3` 在内容检查后执行性能门槛；内容正确但未达速度时，报告
保留 `content_passed=true`、实际速度与 `performance_passed=false`，整体仍失败。
软件验图与参考解码均在计时外，必须在工作机执行，不能把其CPU计入硬件链。

要将执行和验图分别放在测试设备与工作机上，测试设备使用原命令并加
`--measure-only`。生成的 JSON 标记为 `pending_verification`，包含原始计时、
验收参数和输出文件的 SHA-256。分离模式的 HLS 支持已结束、未加密、以相对
路径引用同目录树内 MPEG-TS 分段的媒体列表。传回该报告、列表和所有分段后，在工作机
使用相同的阶段、帧数、媒体时长及验收选项，加 `--verify-measurement` 指向
原报告，并指定新的 `--report` 路径。工作机核对列表和各分段 SHA-256 后
独立验图，按设备记录的墙钟时间判定速度门槛。`--input` 将测量绑定到输入文件的
SHA-256。两端可使用不同路径，验收前后均须与测量记录的字节一致。测量输出和
HLS 分段也在验收前后核对。旧 HLS 待验证报告如缺分段散列，须重新生成测量报告。

例如测试设备运行原有命令并使用 `--report measured.json --measure-only`，
工作机可按以下方式验证相应的 60 秒结果：

```sh
python3 scripts/measure-pipeline.py --stage av-hls \
  --verify-measurement build/reports/av-hls/measured.json \
  --report build/reports/av-hls/verified.json --output build/reports/av-hls/index.m3u8 \
  --frames 1800 --media-seconds 60 --audio-seconds 60 \
  --video-reference reference.mp4 --minimum-plane-psnr 30 --minimum-speed 1.3
```

## 默认 NEON 的标准共享缓冲

默认 `capture_ge2d=N` 的 CAPTURE 使用 `vb2-vmalloc`，支持将 MMAP 平面
通过 `VIDIOC_EXPBUF` 导出。队列仅支持 MMAP 排队，不影响标准导出；该路径
不要求 `capture_contiguous`。分散页导入编码器后，经 CPU 映射复制到 staging，
保留解码转换和编码输入复制，可省去应用在两队列之间的像素搬运。

未修改的 GStreamer 1.16.3 可直接连接两个标准元素。以下示例用于同尺寸
BT.709 H.264 视频，元素名须与 `gst-inspect-1.0` 的探测结果一致：

```sh
gst-launch-1.0 -e filesrc location=input.mp4 ! qtdemux name=d \
  d.video_0 ! h264parse ! video/x-h264,stream-format=byte-stream,alignment=au ! \
  v4l2h264dec capture-io-mode=dmabuf output-io-mode=mmap ! \
  video/x-raw,format=NV12,colorimetry=bt709 ! \
  v4l2h264enc output-io-mode=dmabuf-import \
  extra-controls=controls,video_bitrate=4000000 ! \
  'video/x-h264,profile=baseline,level=(string)4' ! h264parse ! \
  video/x-h264,stream-format=avc ! qtmux ! filesink location=shared.mp4 sync=false
```

直接 V4L2 客户端也可使用 `CAPTURE_EXPORT=1 ENCODE_DEVICE="$encoder"`，
编码器归还输入后才重排对应 CAPTURE。缓冲导出不会使分散内存成为连续 DMA
内存，必须保留编码器的复制回退。官方 FFmpeg 的现有 MMAP 命令不会自动采用
此交接，独立视频链的通过范围与 OpenList 音视频/HLS 目标分别验收。
有界重开检查中，H.264 两种取消顺序通过，HEVC OUTPUT 先停的重开在旧映射
与快照比较时失败；尚未确定哪一侧变化。该失败限制共享路径的寿命验收，
当前示例不作为生产推荐配置。同期默认 NEON 下捕获 `tailscaled` 一页缓存
与 O_DIRECT 失配，恢复与根因继续由 #34 跟踪；详见
[共享路径与异常记录](validation-records.md#12-04-默认-neon-共享路径与新异常)。

## 编码原始输入的连续 MMAP

meson-venc 默认用 `vb2-vmalloc` 分配原始 MMAP 输入，每幅由 CPU 复制到
连续 staging，再由 MFDIN 读取。加载模块时显式设置 `input_contiguous=1`
后，原始 MMAP 输入改用 CMA 中写合并的 `vb2-dma-contig` 缓冲。NV12 请求
协商为双平面 NV12M，`VIDIOC_REQBUFS` 分配的缓冲覆盖 16 行对齐的硬件画布。
MFDIN 直接读取应用写入的缓冲，驱动只清零行尾和底部填充，计入
`direct_frames`，不分配 staging。`VIDIOC_CREATE_BUFS` 接受 `G_FMT`/`TRY_FMT`
给出的可见尺寸；容量不足画布的缓冲走 staging 复制，计入 `copied_frames`。

该参数只读，默认关闭。每个输入缓冲都占用 CMA，1080p 约 3 MiB，与解码
帧池、GE2D 和编码参考共享 64 MiB。导入 DMA-BUF 的判定不受影响。验收与
完整应用耗时见[连续输入记录](validation-records.md#12-05-ge2d-导入完成同步与编码连续输入)。

## 固定连续 CAPTURE 共享池

`capture_ge2d=1 capture_contiguous=1 capture_buffers=5` 创建固定五缓冲
连续 CAPTURE 池。`REQBUFS` 返回实际容量，MMAP CAPTURE 的 `CREATE_BUFS`
返回 `EOPNOTSUPP`，标准 GStreamer 据此限定 allocation query 的最大容量，
缓冲耗尽时等待归还。默认 `capture_buffers=0` 允许增长并保留 `CREATE_BUFS`。
固定池要求启用连续 CAPTURE，允许 2 到 32 个缓冲。

共享配置还使用 `input_buffers=2` 限定编码器原始输入队列，防止下游保留
全部解码 CAPTURE。输入队列在固定模式下拒绝 `CREATE_BUFS` 扩容；默认
`input_buffers=0` 保留原有分配行为。解码与编码之间的一缓冲队列只传递
现有 DMA-BUF 引用，不新增像素池，不丢弃 EOS 前的图片。

编码器在直接读取导入帧前通过 exporter 重新映射，由 exporter 处理缓存
交接；coherent exporter 可复用映射，缓存源按其映射协议同步。重新映射
失败、地址变化和连续范围重新校验先于硬件命令，MMAP 准备与 DMA 写屏障
保留。完整应用收益仍需同输入、同参数、完整内容的实机测量。

动态源变化与最终 STOP 排空相遇时，使用包含上游修复的原版 GStreamer
1.28.9 或更新稳定版。1.24.2 的 `finish()` 会取消待完成的 SOURCE_CHANGE，
在短双段输入中只交付首段；1.28.10 已完成当前组合的动态 coded size 与
裁剪原点共享 HLS 验收。可选客户端构建见[构建说明](build.md#可选的官方-gstreamer-客户端)。
MP4 的 segment 必须覆盖全部图片 PTS 和末帧时长，完整 AU/PTS 列表本身
不足以排除容器裁掉尾帧。

标准 GStreamer 使用 `v4l2h264dec capture-io-mode=dmabuf` 与
`v4l2h264enc output-io-mode=dmabuf-import` 交接 decoder 导出的平面。
GE2D 直接写入 CAPTURE，编码器归还导入输入后缓冲才能复用。1080p 的
五个共享缓冲约占 15 MiB，帧池、VIFIFO、workspace 和编码参考另计 CMA。

启用连续 GE2D CAPTURE 时，压缩 OUTPUT 的 MMAP 缓冲使用普通内存。
解析器在 FIFO 准入后将访问单元连同搜索填充复制到一块按需扩容的 DMA 暂存区。
CAPTURE 重配可沿用该区，OUTPUT 停流在硬件停止后释放它。压缩 MMAP 导出可为
非连续 DMA-BUF，压缩 DMA-BUF 导入继续要求连续映射并走直读。

标准 FFmpeg 的 `h264_v4l2m2m` 硬解到硬编码使用 MMAP。7.0.2 的 120 帧
1080p 样片在 `-num_capture_buffers` 取 12/16/20/24 时分别交付
18/33/120/120 帧，5 缓冲时 FFmpeg 报
`All capture buffers returned to userspace`。按当前 NV12M 布局，20 个连续
1080p CAPTURE 缓冲需要 60 MiB，加上解码参考、编码和工作区后超过 64 MiB。
20 个 720p 缓冲需要 28.125 MiB。按下方 H.264 示例的参考槽和 MV 数，1080p→720p
链路在五缓冲时共请求 44.63 MiB，增至二十缓冲时请求 65.72 MiB。原版
FFmpeg 缺少设置 decoder CAPTURE 缩放的入口。直接 V4L2 客户端可通过
`S_FMT` 协商 CAPTURE 大小，共享 HLS 使用下述控制提前指定大小。

另一条四参考帧、重排深度 1 的 36 帧 1080p 流在五缓冲配置下，7.0.2 的硬解和
硬转码分别交付 6 和 5 帧，8.1.3 均交付 5 帧。两版都报告 CAPTURE 缓冲
耗尽，但返回 0。此配置的交付检查必须核对完整帧数和内容。
[实测记录](validation-records.md#共享-cma-实测与-ffmpeg-五缓冲对照)

[cma-budget.py](../scripts/cma-budget.py) 按当前 Meson8b H.264/HEVC 解码和
H.264 编码的 DMA 请求计入压缩 OUTPUT、VIFIFO、解码工作区和参考槽、
连续 NV12M CAPTURE、编码参考和工作区。`--dpb-slots` 填实际分配的帧池槽数，
H.264 的 `--h264-mv-refs` 填固件参考数，HEVC 的 `--coded` 可填裁剪前尺寸。
HEVC 每槽另计 256 KiB 的 MPRED 运动向量。源切换后的在役会话会保留已分配
的 MPRED 地址至停流，估算缩小后的最坏峰值时使用会话内最大的槽数。
编码从连续 CAPTURE 导入时共用分配。独立连续 MMAP 输入用
`--encoder-mmap-buffers` 计入，可能触发的复制区用 `--encoder-staging` 计入。
重配时每组仍被导出或导入方持有的完整旧缓冲可用 `--retained-capture` 计费。
共享 MMAP OUTPUT 可用 `--staged-output-bytes` 计入最大的实际 DMA 读取跨度，
包含最小包填充和 512 字节搜索区。高参考 600 帧样片的最大 Annex B 包为
21,088 字节，模型将 21,600 字节读取跨度按页对齐计为 24 KiB。

```sh
python3 scripts/cma-budget.py h264 1920x1080 --dpb-slots 7 --h264-mv-refs 5
python3 scripts/cma-budget.py h264 1920x1080 --dpb-slots 7 --h264-mv-refs 5 \
  --encoder-mmap-buffers 4
python3 scripts/cma-budget.py hevc 1920x1080 --coded 1920x1088 \
  --capture 1280x720 --dpb-slots 6 --retained-capture 2@1920x1080
```

按示例中的五个 1080p CAPTURE、两个 1 MiB 压缩输入和七个 H.264 参考槽，
共享链请求 55.95 MiB，四个独立连续编码输入会把请求量增至 67.91 MiB。
共享链若另有三个旧 1080p 缓冲仍被持有，总额为 64.95 MiB。预算为指定配置的
稳定分配合计，实际余量还取决于瞬时 DMA、CMA 碎片和系统其他分配。

v0.6.62 的 `scripts/shared-transcode` 将共享链编码后的视频送入 MPEG-TS 管道。
OpenList 让官方 FFmpeg 从原 MP4 读取 AAC 并生成 HLS。入口
接受本地 MP4 的单路 H.264/HEVC 及可选单路 AAC。设置 `--size` 时，
GE2D 将解码参考面的可见图像写入缩小后的 NV12M CAPTURE 池，编码器直接
导入同一组缓冲。1080p→720p 的单个 CAPTURE 缓冲从 3 MiB 降到 1.41 MiB，
并省去独立转换器的缓冲池。容量与回收实测见
[共享 HLS 的 CMA 余量与回收](validation-records.md#12-09-共享-hls-的-cma-余量与回收)。

共享链以输入显示比例计算编码 SAR。非等比缩放时使用
`源 SAR × 源宽 × 输出高 / (源高 × 输出宽)`，以现有标准 V4L2 H.264
VUI 控件设置精确分数，并在输出码流检查实际 SAR。未指定 SAR 按官方工具的
方形像素语义处理；约分后任一项超过 65535 时拒绝，不近似或仅改 caps 标签。
例如 320×240、SAR4:3 缩至 160×160，输出 SAR16:9，显示比例仍为 16:9。
需要在会话内改变编码 SAR 的源转场在 READY 前拒绝；所需 SAR 一致的
尺寸/裁剪转场继续支持。流式启动器的协议 3 在同一 encoder fd 读回码率、GOP
和四项 SAR 控件，旧协议不能继承此保证。软件参考和控件检查不构成硬件收益验收。

共享工具用 GStreamer `extra-controls` 设置解码器的 `Meson8b Capture Size`。
整数的高、低 16 位分别为偶数宽、高，零代表随源尺寸。仅 GE2D 解码器提供
该控制，H.264/HEVC 的新会话在 OUTPUT 启动时读取它。先启动 OUTPUT，再按
源变更后的 `G_FMT` 分配 CAPTURE。每个源尺寸按当前硬件比例限制解析，
显式 `S_FMT(CAPTURE)` 可覆盖当前源的尺寸。停流重开时，同一 fd 会重新读取
该控制。仍有用户映射、导出 fd 或下游导入引用的旧面继续占用 CMA，
最后一个引用释放后归还。

输入文件名按 GStreamer 属性语法转义，保留空格、引号、反斜杠、换行和中文。
输入或输出探测记录解复用/解析错误时，即使 ffprobe 返回 0 也拒绝本次转码。
编码器后明确限定 Baseline 与 Level 4.0，匹配固件输出，避免原版 GStreamer
尝试不支持的较低 level 后提前结束协商；caps 中的 level 必须为字符串。
BT.601 输入在解码前将 BT.709/SMPTE170M transfer 的等价 8-bit 标签
统一到 V4L2 探测的标准别名，保留矩阵与原色，避免压缩与原始 caps 冲突。
输出先写到独立临时目录，两个进程成功并核对视频包数、H.264 格式、请求尺寸
和可选的双声道 48 kHz AAC 后，逐包核对相对视频 PTS，容许一个输出时间基刻度
的量化误差；倒退、重复和被封装器钳制的错序时间戳均不发布。
通过后用 Linux 原子 no-replace rename 发布 HLS
目录；已有路径不会被覆盖。像素、PTS 和完整软解仍须独立验收。
失败和超时会停止两端进程，媒体保留在独立的 `-failed-*/media` 目录供诊断。
取消会停止两端进程并清理本次临时输出。

共享入口在打开视频设备前使用官方 FFmpeg 的 `trace_headers` 和
`filter_units` 扫描完整压缩输入。预算覆盖所有 SPS 的编码尺寸、显示窗口、
参考槽最大值、最大 Annex-B 图像的取数跨度，以及源变化时可能仍被持有的
五个旧 CAPTURE 缓冲。默认留出 8 MiB 余量，超预算时拒绝启动；输出帧数
和初始尺寸还须与 ffprobe 的独立元数据匹配。该检查不替代实际分配与回收。

启动器用 ffprobe 的 `-o pipe:1` 成批接收 JSON，FFmpeg 的 `framehash`
输出用 `-flush_packets 0` 合并小块写入。缓冲只作用于启动前的两份报告，
不改变转码媒体流的刷新方式。两次完整文件校验、每包时序和音频检查均保留。
实测首帧时，分别记录启动生产进程、执行正式 GStreamer 命令和首次
`pool_capture_done` 的时刻。启动器能力查询也会执行一次 GStreamer 客户端，
不能把它当作开始转码。用 `docker exec` 测试时，另列调用至进程启动的
耗时。OpenList 在容器内直接启动生产进程，应用首段还包括消费端和 HLS 分片。

工作机可先生成同一预算：

```sh
python3 scripts/cma-budget.py hevc --input input.mp4 --capture 1280x720
```

静态预算与 Linux `CmaFree` 的空闲页统计不同；可迁移页面也会占用 CMA
区域。实机须同时记录分配峰值、保留缓冲寿命和额外 DMA 请求能否满足。
`tests/cma-reserve.c` 可在 Meson DRM 上持有 1–8 MiB 有界预留，不映射或
显示图像，用于验证另一个 DMA 消费者存在时的资源余量。测试结束或收到
退出信号后销毁句柄，不能仅由预算通过推断持续共享链验收完成。

流式入口 `shared-transcode INPUT --stream-ts` 只输出 MPEG-TS，供应用的
官方 FFmpeg 继续处理音频与 HLS。它要求完整本地 MP4、可保持的 CFR、
H.264/HEVC 和可选 AAC；批量目录发布工具仅保留在源码树。流式入口检查
`Meson8b direct input` 控制及原生启动器契约，在准入后向 stderr 发出
`MESON8B_SHARED_READY frames=N`。原生启动器在同一编码 fd 上读回直通、
码率和 GOP，确认请求已生效后才进入 PLAYING，避免上游忽略控制错误。
码率范围为 1..100000000，GOP 为 1..65535，节点先按名称验证。
原版编解码工厂的 `device` 属性只读，设备选择由其探测负责。
MP4 display matrix 与非零 `rotate` 元数据在 READY 前被拒绝，保持应用
普通 FFmpeg 的自动旋转。编码尺寸不超过 640×360、码率不超过 500 kbps
时，SW_MIX 必须明确关闭才接纳严格共享输入，避免接纳后才启动失败。

`V4L2_CID_USER_BASE + 0x2001` 的严格直通控制默认关闭，启用后拒绝需要
staging 或 SW_MIX 的输入，并禁止在 OUTPUT 队列已分配时改变模式。
流式预算因此可排除被禁止的 staging，参考槽与 8 MiB 预留保持不变。
此为准入与分配契约，完整应用收益、实际分配能力和发行包仍需实机验收。

带音频的流式 OpenList 链现在只从共享 TS 取视频，音频由官方 FFmpeg
直接读原 MP4，保留 AAC 预热、edit list 和原音画偏移。helper 在 READY
前发送版本 2 源音频清单；缺失或不兼容时走既有普通路径。AAC LC 的
1024 样本帧、原始样本数和输入起点用于核对同一批 HLS/tee 编码包的
48 kHz 节奏、完整尾部和源相对偏移；不在设备额外软解整片音频。

主机完整内容验收可运行：

```sh
python3 scripts/verify-audio-sync.py input.mp4 output-hls/index.m3u8 \
  --report build/reports/audio-sync.json
```

报告必须是新文件。入口独立解码完整 PCM，比较全部样本和半秒窗口、
尾部、波形延迟及原音画 PTS，先后核对播放列表与每个本地片段的身份。
AAC 延迟/填充单独记录；波形相似不能抵消错误时间戳。此为主机验收，
不计入设备吞吐，也不替代完整硬件和播放验证。

运行包的 `runtime-device.py load --shared-capture` 可显式加载上述共享配置；
v0.6.46 包默认 `config/autoload-mode=auto`，加载 GE2D 供应模块。普通
FFmpeg 会话保留 NEON、普通内存 CAPTURE 与标准编码输入队列。共享
producer 在缓冲分配前设置 `meson8b_shared_capture=1`，只为本会话切换
五缓冲 CAPTURE；`meson8b_direct_input=1` 只为严格直通编码会话限制
二缓冲输入。helper 在 READY 前核对 `direct_input_buffers=2` 能力。
`load --shared-capture` 仍可显式使用旧全局共享配置；`load --neon` 或回退旧包
恢复 NEON。共享模式下原版 FFmpeg 的普通 V4L2
解码路径不再匹配固定五缓冲池，生产 OpenList 应使用共享 GStreamer producer。
直接 V4L2 客户端可继续通过 selection 和格式协商调用硬件 CAPTURE 缩放。用法见
[共享 HLS 入口](usage.md#共享缓冲与官方-ffmpeg-hls)。

## 编码结果的 DMA-BUF 同步

编码 CAPTURE 的 MMAP 与 DMA-BUF 都由 CPU 写入编码结果。导入目标写入前
等待已有读者/写者 fence，然后成对执行 `begin_cpu_access` 和
`end_cpu_access`，成功后才设置 payload。超时、映射或同步失败返回
ERROR/零 payload；H.264 不提交失败图像的参考，并从下一幅 IDR 恢复。
没有新增 completion fence，应用仍通过 QBUF/DQBUF 交接目标所有权。

验证客户端 `encode-test -D dumb|lima` 使用独立 CAPTURE 导入，`-d` 仍选择
原始 OUTPUT 的导出器。客户端在 CPU 读同步区间内按字节复制到普通内存，
随后写文件：实机上，libc 从 write-combine 映射向特定未对齐目的地址复制时
会产生错误字节，普通内存对照无此误差。该验证读取不作为少拷贝性能路径。

```sh
./encode-test -D lima -p motion -s 2 \
  -c bitrate=0,rc=0,i-qp=27,p-qp=27,gop=6 \
  "$encoder" captured.h264 /dev/null 320 240 6 NV12 26 H264
```

通过范围及失败原件见[编码结果同步验收](validation-records.md#12-04-编码-capture-导入同步与读取)。

## GE2D 第一个验收边界

[GE2D 驱动](../ge2d/meson8b-ge2d.c)独立使用标准 V4L2 M2M GREY、连续 NV12
和双平面 NV12M，MMAP/DMA-BUF 与 canvas；不接替当前 decoder 的 NEON 路径。S805 寄存器
窗口为 `0xc1106280`，使用已有 G2D 时钟和 GE2D reset，避免套用 AXG 的
直接地址寄存器。依据为 Hardkernel 固定提交
[`5aed95d35d252cafc75ce613a3a0052285662de2`](https://github.com/hardkernel/linux/tree/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/display/ge2d)。

驱动在 probe 时分配独立连续缓冲，硬件执行 512×32 字节图案的 big→little
endian 转换并逐字节核对，再检查 512×32→256×16 的常量平面过滤结果。
随后检查完整 NV12 的 Y 图案、两个不同色度分量，以及 NV12 常量平面缩小。
失败不注册视频设备；命令有 100 ms 上限，超时
后将 GE2D 保持在硬复位状态、拒绝新命令，先停止 DMA 再允许队列释放。
引擎处于隔离状态时，新发起的 `VIDIOC_STREAMON` 返回 `EIO`，直到重载。
完成判定同时等待 busy、当前/缓冲/流水线命令有效位及目的写响应计数归零；
command-ready 位可以在空闲时置位。主机回归覆盖延迟状态与命令卡住，独立
实机18幅复制/裁剪/常量缩小检查通过，范围见[命令排空记录](validation-records.md#11-26-ge2d-命令排空)。
普通客户端使用 little→little，不借 FOURCC 暗示厂商字节序。NV12 走厂商
色度格式器与独立第二输出平面，不能用 GREY blit 插值交错的 U/V 字节。

默认运行包和 Overlay 不启用 GE2D。测试入口需要在未加载 codec overlay
的原设备树上生成带 `--ge2d` 的临时 overlay，并保留原安装/回退材料：

```sh
python3 scripts/make-overlay.py --tree /sys/firmware/devicetree/base \
  --ge2d --output ge2d-test.dts
# 在工作机编译；原5.15运行树可能没有/__symbols__，不要加-@。
dtc -I dts -O dtb -o ge2d-test.dtbo ge2d-test.dts
# 模块沿用临时overlay加载/恢复流程。
arm-linux-gnueabihf-gcc-11 -O2 -Wall -Wextra -Werror -static \
  tests/ge2d-copy.c -o build/ge2d-copy
# 用枚举得到的 GE2D 设备号；示例编号不代表固定设备。
./ge2d-copy /dev/video2 512 32 10
./ge2d-copy /dev/video2 1920 1088 10
./ge2d-copy /dev/video2 1920 1088 10 1280 720
./ge2d-copy /dev/video2 1920 1080 10 1920 1080 NV12M
./ge2d-copy /dev/video2 1920 1080 10 1280 720 NV12
GE2D_DMABUF=1 ./ge2d-copy /dev/video2 1920 1080 10 1280 720 NV12M
./ge2d-copy /dev/video2 1920 1080 10 1280 720 NV12M 2 2 1280 720
```

[客户端](../tests/ge2d-copy.c)比较每幅两个平面的全部可见像素、payload、
序列号和时间戳；行尾 padding 不当作图片。缩小模式使用逐帧不同的 Y 与
U/V 常量，不能代替有纹理视频的滤波质量验证。`GE2D_DMABUF=1` 通过另一个
不运行任务的 GE2D 句柄导出连续缓冲，导入测试队列；CPU 访问使用标准
DMA-BUF 同步，不假设其他导出器支持连续物理地址。

多平面格式可独立协商 UV 步长，省略时沿用按 Y 步长推导的默认值。
客户端可对 NV12M 指定源与目标 UV 步长，校验实际协商值及可见像素。

```sh
GE2D_SRC_UV_STRIDE=448 GE2D_DST_UV_STRIDE=512 \
  ./ge2d-copy /dev/video2 384 96 6 384 96 NV12M
```

客户端也接受 YUV420M 或 YVU420M 输入，以 NV12M 作为目标。
`GE2D_SRC_UV_STRIDE` 和 `GE2D_SRC_PLANE2_STRIDE` 分别指定源的
第二、第三平面步长。1:1 转换与裁剪在原生色度网格上交织 Cb/Cr。
NV12、NV21 及其多平面格式可用 `GE2D_DST_FORMAT` 指定目标色序和布局。
1:1 色序转换和裁剪在原生色度网格上交换 Cb/Cr。

客户端可用 `GE2D_ROTATE`、`GE2D_HFLIP` 和 `GE2D_VFLIP` 验证
等尺寸变换。旋转 90° 或 270° 时，目标宽高按变换后的方向填写。

```sh
GE2D_DMABUF=1 GE2D_ROTATE=90 GE2D_HFLIP=1 GE2D_DST_FORMAT=NV21M \
  GE2D_SRC_UV_STRIDE=160 GE2D_DST_UV_STRIDE=192 \
  ./ge2d-copy /dev/video2 128 96 3 64 96 NV12M 2 4 96 64
```

输出可独立协商为裁剪区域的 1–1/4，使用厂商 bilinear 表与有界 phase/
prescale 配置。`VIDIOC_S_SELECTION` 支持 OUTPUT crop，NV12 坐标/尺寸必须
为偶数。目标小于完整源图的 1/4 时，先设置 crop，再协商 CAPTURE 格式。
STREAMON 检查最终比例，分配缓冲后拒绝格式或 crop 修改。两种 NV12
内存布局可互转，保留色彩、
量程与 transfer 信息，不进行色彩矩阵转换。输入/输出各平面验证容量、32位
DMA范围、对齐及重叠；错误输出清零两个平面的 payload。

RGB 与 YUV 互转的矩阵只支持全量程 RGB。明确指定有限量程 RGB 时，
`VIDIOC_STREAMON` 返回 `EOPNOTSUPP`。RGB 同类复制仍保留输入的量程。

独立GE2D M2M在每次处理导入缓冲前等待已有的DMA-BUF fence：读OUTPUT只等
exclusive写者，写CAPTURE等shared读者与exclusive写者，每平面最多1 s且可
中断。全部平面等待成功后，使用既有 `vb2_dma_contig_memops.prepare` 刷新
该导入的 DMA 映射；目标内核不会为 DMA-BUF 自动执行队列 prepare/finish 回调，
重复入队须再次刷新。硬件访问结束、交付缓冲前，对同一平面执行配对的
`finish`。等待在硬件锁外，超时/中断归还两端ERROR、输出零payload，不启动
命令。MMAP不增加等待。完成/所有权仍由V4L2 QBUF/DQBUF交接，没有发布新的
DMA-BUF completion fence；不能让其他设备在本次任务完成前并发使用这些面。

实机 fence 检查使用仅供测试的控制模块，在导入面上挂接人工触发的预留
fence；模块随 `scripts/build-kernel.sh` 构建，不进入运行包：

```sh
arm-linux-gnueabihf-gcc-11 -O2 -Wall -Wextra -Werror -static \
  tests/ge2d-fence.c -o build/ge2d-fence
# 临时 GE2D overlay 与模块加载之后：
insmod tests/kernel/meson8b-test-fence.ko
./ge2d-fence /dev/video2 /dev/meson8b-test-fence
rmmod meson8b_test_fence
```

[客户端](../tests/ge2d-fence.c)覆盖 GREY、NV12M、BGRA32 的源/目的面、
共享/独占 fence、超时及两种停流顺序，每组输出一行 `PASS`。导出方是另一
GE2D 句柄的 dma-contig 缓冲，在 ARM32 上为非缓存映射；目标配置也未启用
DMA-BUF heaps 或 udmabuf。因此实机只能验收 fence 等待，prepare/finish
的配对与顺序由主机检查约束。

当前通过实际命令、格式、裁剪、队列和客户端的主机 ASan/UBSan 回归与 ARM
构建。取消/重开、不同 DMA-BUF 导出器、纹理缩放及共享时钟/业务仍需实机。
11-25修正Overlay导出符号、NV12源色度排列及复制路径后，独立硬件验收通过：
GREY/NV12M原样复制与裁剪的全部可见字节、常量Y/U/V平面缩小、DMA-BUF
导入及时间戳通过。默认Overlay字节不变，GE2D仍只临时加载。两组纹理缩小在修正水平分段读取后完成独立bilinear质量比较，最低PSNR约
33.5 dB；不同插值实现不逐字节相同。跨导出器生命周期、完整标准工具链及
实际转码加速收益尚未通过。精确范围见
[重启后记录](validation-records.md#11-25-重启后格式修正与-ge2d-验收)。

## 显式 decoder 接入（生产默认关闭）

当前源码增加 decoder 的 `capture_ge2d=1` 参数，默认关闭。它要求带
`--ge2d` 的 Overlay 明确引用 `amlogic,ge2d`，GE2D 驱动已加载且 probe
自检通过；缺失/未就绪时 decoder probe 失败/延期，不悄悄改变配置。
设备链接及可选模块引用保持 GE2D 生命周期，用户态 M2M 和内核转换用同一
硬件锁串行；decoder 卸载后释放引用。runtime 仍在依赖模块卸载后才移除
挥发性 Overlay，不改 boot DT。

启用后的MMAP CAPTURE使用缓存vmalloc内存，由一张coherent中转面复用
给所有采集缓冲；GE2D完成后复制到当前MMAP。DMA-BUF导入仍通过
`vb2_dma_contig`验证连续范围并直接写入。MMAP导出的DMA-BUF可能分散，
不保证能重新作为连续导入。帧池保留固件字节序，按图片
自己的 reference/crop 几何转换；只清零行尾和对齐 padding。`ge2d_frames`
统计成功硬件转换，`convert_ns` 是墙钟耗时。MJPEG 和错误路径继续 CPU
转换；DMA-BUF CPU 访问成对同步，GE2D 超时后先复位停机再回退。
显式GE2D的内部帧池只使用coherent映射，不建立cached别名；MJPEG及错误
回退直接读取coherent地址，裁剪路径也相同。默认NEON仍保留cached读取，
替代它需要目标内核支持HighMem连续缓存分配，不能复用已失败的noncoherent候选。

连续DMA-BUF CAPTURE仍消耗CMA；MMAP只需共享中转面，1080p约3 MiB。
此前20个采集缓冲占约60 MiB CMA，当前MMAP避免该占用。
原版FFmpeg的`num_capture_buffers`最小值为2，直接客户端可用
`CAPTURE_BUFFERS=1`做完整图片检查，再测实际内存/回压。压缩输入也占CMA，
原版`num_output_buffers`默认为16、最小值为2；它与CAPTURE的数量分别计算。
低缓冲不保证官方FFmpeg内部帧队列可用，不能把上述最小值当成推荐配置。NEON默认路径不
要求这些限制。显式接入原生客户端取消FNV诊断读取后，400幅精确可见像素通过，含H.264
1080p300幅和HEVC1080p30幅。300幅交付不读取图片约7.27 s；原版FFmpeg
低缓冲仍有短输出/断言失败，高缓冲又可能耗尽CMA。39703c7按当前SPS预算加
一个交付槽：典型1080p的DPB5/重排2由8槽降至6槽，参考面CMA由24降至18 MiB。
DPB16不减为更小容量，交付未完成的槽保持占用。生产默认NEON，不将短样片通过扩大为全链部署通过。

标准OUTPUT2/CAPTURE12加实际scale后，H.264小流缩至160×120的50/50与
1080p短流缩至720p的10/10通过独立软件哈希对照；HEVC此前同类检查8/30。
39703c7候选节省CMA后，原版7.0.2在OUTPUT2/CAPTURE10加scale的HEVC1080p→720p
曾30/30与软件哈希精确，约16.82 s；直接NV12仍12/30。正式重复GE2D验收中工具
崩溃、恢复服务先遇短暂包校验失败，后续哈希又一致；默认NEON已恢复，根因未定。
不能声明完整官方工具链或实时收益。细节见[帧池记录](validation-records.md#11-25-hevc-sps-帧池预算)。

11-26移除显式GE2D帧池缓存别名后，候选原生16组600幅精确，三组MJPEG
回退9幅全平面通过。三条相同官方FFmpeg缩放命令累计90幅逐帧哈希精确；
重加载后HEVC1080p→720p再测两次共60幅精确，GE2D计数各增加30。
这是有界候选重复通过，仍不证明历史崩溃根因或全部工具链/实时吞吐，生产
继续默认NEON。精确源码与模块见[coherent帧池记录](validation-records.md#11-26-ge2d-coherent-帧池)。

最近相同1080p首60图，默认NEON下decode/null约1.827 s，加入CPU软件scale
约7.119 s，硬解→4 Mbps硬编约2.821 s；后者完整60/60及YUV质量通过，约
0.71×，未达1.3×。各阶段有不同的解码读前，不相减推导纯硬件耗时。

11-26使用完整60幅输入、以自然EOF结束的进一步检查确认：CAPTURE8等低
缓冲配置可能返回0却只编码8–11幅，不能计算速度。默认NEON/CAPTURE20及
encoder OUTPUT16可完成直接/CPU缩放转码各60/60；显式GE2D/CAPTURE12
则在编码器分配时耗尽CMA。按真实NV12画布缩小编码参考面，720p节省约
3.36 MiB，仍不足以容纳该完整链；CAPTURE10最后analysis分配失败，CAPTURE9
仅9/60。所有失败和有损质量范围见[完整转码记录](validation-records.md#11-26-编码参考面预算与完整转码边界)。


11-26共享中转面修正后，同一完整60幅1080p输入在显式GE2D/decoder
CAPTURE20、encoder OUTPUT16下，官方7.0.2直接转码和CPU缩至720p再编码
均60/60，重加载重复各60/60。OpenList镜像内未改8.1.3也两条各60/60，完整
软解/全YUV质量通过。仍有CPU复制/缩放，未达到实时或1.3×目标；容器命令
时间包含启动，不能当纯编码耗时。生产默认NEON，见[采集内存记录](validation-records.md#11-26-ge2d-采集内存与官方转码)。

后续格式协商候选复验时，8.1.3容器命令超时并遇containerd服务异常，已经
恢复在役7991ba4的默认驱动及业务；本候选未安装。原7.0.2两条视频转码内容
通过，8.1.3重复保留失败，见[格式边界记录](validation-records.md#11-26-解码格式协商边界)。
decoder缩放需要独立维护源与采集几何；上述格式保护版本将CAPTURE固定到
源尺寸，没有把改写源尺寸当成硬件缩放支持。

## 连续 MMAP CAPTURE 主机候选

显式 `capture_ge2d=1 capture_contiguous=1` 选择内核的 `vb2_dma_contig` 分配器，
让 MMAP CAPTURE 本身成为 GE2D 目的面并可经标准 EXPBUF 导出；未启用 GE2D
时拒绝该参数组合。默认 NEON 和 GE2D 的缓存 MMAP 分配策略保持原值。
分配/导出引用、用户映射及 DMA 同步沿用目标内核的 vb2 分配器，不另建缓存别名。
转换成功并排空 GE2D 后才 DQBUF；下游用完后才能重新 QBUF，不能并发覆盖。

这条路径省去 GE2D 中转面到 MMAP 的 CPU 复制，但每个 CAPTURE 缓冲都占 CMA。
按当前源函数，NV12M 的亮度容量为
`ALIGN(ALIGN(width,32) * ALIGN(height,32),65536)`，色度为其一半：

| CAPTURE 可见尺寸 | 每幅 CAPTURE | 4 幅 | 8 幅 | 24 幅 |
| --- | --- | --- | --- | --- |
| 1920×1080 | 3 MiB | 12 MiB | 24 MiB | 72 MiB |
| 1280×720 | 1.40625 MiB | 5.625 MiB | 11.25 MiB | 33.75 MiB |

表中未计固件参考池、VIFIFO、压缩输入、编码参考/staging或其他设备。
例如典型6槽1080p参考池另占18 MiB，DPB16可到48 MiB；24幅1080p CAPTURE
本身已超过原64 MiB CMA，不能沿用缓存MMAP时的官方FFmpeg队列数量。
COMPOSE只缩小可见区域，不能降低已协商的大缓冲容量。分配失败按原vb2错误
返回，不静默换成分散内存；STREAMOFF/释放后仍被导出的面由DMA-BUF引用保活，
不能从 `pool_bytes=0` 推断所有用户态导出已释放。

新增 `ge2d_direct_frames` 统计GE2D直接写入导入或连续MMAP的成功图片；
`ge2d_frames - ge2d_direct_frames` 才是经共享中转面的成功图片。
`capture_copy_ns` 只累计共享中转面的CPU同步/复制耗时，不包含CPU解码字节序
回退或编码器上传，也不能与其他引擎计时相加推导总墙钟。测量入口可读取
这两个可选计数；旧模块缺少计数仍能测量。

连续 MMAP 和导入 DMA-BUF 的所有者均可写入已出队缓冲。GE2D 直接写入前
按当前几何逐幅清零行尾与对齐尾部，跳过无填充平面的 CPU 映射和同步。
填充清零包含在 `convert_ns`。共享中转面由驱动独占，可在相同几何下复用
原有填充。主机回归覆盖同一缓冲被写入、重新排队后的行尾和尾部清零。

decoder 启用 GE2D 时，CAPTURE 队列使用双向 DMA，使导入面的 CPU
填充写入在设备同步时被保留。固定 ARMv7 实现中 DMA_FROM_DEVICE
的设备同步会失效缓存，不保证保留尚未写回的 CPU 填充。GE2D 命令
结束后才执行导入面的 finish 并交付缓冲，命令失败仍完成已取得的
同步配对，不增加成功计数。真实队列/转换/vb2 memop 联调已覆盖该顺序，
硬件缓存行为仍需验收。

这轮仅完成主机回归与交叉构建，未安装或启动新候选。先前连续模式候选的
设备记录虽有H.264/HEVC各60次交付和编码direct60/copied0，但未完成像素回传，
且恢复时出现systemctl段错误及模块未恢复，不能作为硬件验收或可靠性通过。
原生产服务后续已手动恢复，运行时破坏来源仍开放；后续验收须使用新二进制重新核对内容、
回压/取消、导出寿命、CMA及服务恢复，见[主机候选记录](validation-records.md#11-29-连续-capture-生命周期主机候选)。

后续主机回归直接执行固定5.15.79的vb2分配/导出/VMA引用函数：队列释放后，
用户映射或任一导出fd仍保活DMA内存；最后引用释放才归还。CMA、映射、SG与
导出失败均不泄漏引用，失败后可重新分配。驱动真实帧池函数另覆盖初次分配、
同尺寸扩容及几何更换中每个失败点，确认部分槽完整释放且可干净重试。
这些是主机与ARMv7/QEMU的回调记账检查，未执行设备DMA，也不证明CMA碎片、
缓存一致性或用户态在真正STREAMOFF/REQBUFS之后的全部行为。正式恢复入口与
独立timer边界见[安装说明](installation.md#临时测试后恢复已安装服务)。

共享寿命回归进一步联调固定内核的 exporter attach/map/detach、
decoder 导入函数与实际 encoder 输入函数。每个导入设备有独立 SG
映射，调用方的 DMA-BUF 引用在源队列释放和用户 fd 关闭后仍保活旧面。
fork 后的 VMA、两路下游导入分别释放，最后引用归还才释放 DMA 分配。
重新分配新面不覆盖旧导出，映射失败、非连续范围、方向切换和解除 CPU
映射均检查资源回收。测试中的 DMA/缓存及 fd 引用取得仍由主机替身实现，
不把回调联调称为真实 ioctl 或硬件并发验收。

已显式加载 `capture_ge2d=1 capture_contiguous=1` 时，可用直接 V4L2 客户端
验证解码器分配的 MMAP CAPTURE 平面经 EXPBUF 交给编码器。以 1080p
Annex B H.264 码流为例，使用按设备名称确定的 decoder/encoder 节点：

```sh
CAPTURE_EXPORT=1 CAPTURE_BUFFERS=2 CAPTURE_SIZE=1280x720 ENCODE_BUFFERS=2 \
  ENCODE_DEVICE="$encoder" ENCODE_STREAM=scaled.h264 \
  ./res-switch-test "$decoder" input.h264 H264 1920 1080
```

CAPTURE 仍以 MMAP 类型排队。编码器归还输入后才重新排队对应平面，缓冲
不足以继续填满编码队列时立即回收一组。已有 [S805 短片矩阵](validation-records.md#11-29-expbuf-共享转码旧格式与码控复验)，
相同条件下的长片、动态尺寸切换、CMA 峰值和端到端性能仍待验证。

导出缓冲寿命检查使用 `CAPTURE_ORPHAN_CHECK=1 CAPTURE_EXPORT=1`。
客户端在停流后保留旧 CAPTURE 的映射、导出 fd 和内容快照，随后执行
`REQBUFS(0)`、重新分配和解码。下一次更换缓冲或最终 EOS 时检查旧内容，
包含行尾和分配尾部。输入须有源尺寸切换，或同时指定
`STREAMOFF_AFTER=3 RESTART_AFTER_STREAMOFF=1`。
该诊断会额外保留一幅 CAPTURE 并进行 CPU 比对，测吞吐时关闭它。
实机范围见[标准链与导出寿命](validation-records.md#12-04-标准-gstreamer-与导出缓冲寿命)。

v0.6.2 验证客户端新增 `OUTPUT_BUFFERS=1..4`，默认为 4。短队列试验时，
设 `OUTPUT_BUFFERS=2 CAPTURE_BUFFERS=1 ENCODE_BUFFERS=1`，并将
`CAPTURE_SIZE` 设为 `640x360`。两个压缩 OUTPUT 缓冲比四个少请求
2 MiB 连续内存。单 CAPTURE 还少分配 384 KiB 的共享 NV12M 平面，
编码端的单个压缩 CAPTURE 缓冲再少分配 1 MiB。
以上分配量来自当前目标的协商容量。系统 `CmaFree` 同时受可迁移页、
其他用户及碎片影响，见 [长片验收](validation-records.md#11-29-v062-共享转码与-cma)。

## decoder 独立 CAPTURE 缩放

新源码`06504f3`在显式`capture_ge2d=1`且H.264/HEVC已解析源尺寸后，允许
标准CAPTURE S_FMT协商独立输出大小，每轴为源尺寸的1–1/4、偶数NV12尺寸；
TRY_FMT返回实际可用值。码流/参考面宽高和源crop保持，G_FMT的stride/容量、
COMPOSE、交付payload及中转面使用输出大小；非等比例缩放调整像素宽高比。
分配后仍拒绝S_FMT，source-change后重新协商。MJPEG和默认NEON不开放缩放。

上述初版只完成工作机回归/构建；后续独立实机范围见下文。缩放失败返回
ERROR和零payload，不用原尺寸CPU回退写小缓冲。
官方FFmpeg的`-vf scale`仍走CPU；本接口供使用标准V4L2协商的客户端显式
选择，不自动改写FFmpeg命令。恢复硬件验收后可用验证客户端：

```sh
CAPTURE_SIZE=1280x720 CAPTURE_BUFFERS=4 FRAME_DUMP=scaled.nv12 \
  ./res-switch-test /dev/video0 input.h264 H264
```

示例要求已加载本候选、启用GE2D且输入为兼容1080p；实际设备号须枚举。
客户端核对精确协商尺寸，不支持时失败，dump为32字节stride/64 KiB容量
平面。初版离线边界见[记录](validation-records.md#11-26-decoder-ge2d-缩放候选)。

## 标准 COMPOSE 协商候选

在显式 GE2D 的 H.264/HEVC 会话已解析源尺寸后，候选支持标准
`VIDIOC_S_SELECTION(VIDEO_CAPTURE, COMPOSE)`。原点限定为 `(0,0)`，输出为
偶数尺寸、每轴至少源尺寸的四分之一，不超过 CAPTURE 缓冲边界；GE/LE 标志
分别约束向上/向下调整，同时设置表示精确匹配，无法满足返回 ERANGE。
分配 CAPTURE 缓冲后返回 EBUSY，默认 NEON 不支持这条缩放设置。

COMPOSE 是缓冲内的可见区域：G_FMT 的宽高、stride、sizeimage 与 payload
容量保持，GE2D 按原 stride 写入缩小图像，其余区域清零。COMPOSE_DEFAULT/
BOUNDS/PADDED 返回缓冲范围，G_SELECTION(COMPOSE) 返回当前可见区域。
重新 S_FMT 重置 COMPOSE，源尺寸变化后旧设置不继承；采样宽高比使用实际
COMPOSE 大小。填充清零按 CAPTURE 的 stride 与 COMPOSE 的可见区域计算。

```sh
# 大缓冲内写入720p；默认源是已解析的1080p，需显式GE2D。
COMPOSE_SIZE=1280x720 CAPTURE_BUFFERS=4 FRAME_DUMP=compose.nv12 \
  ./res-switch-test /dev/video0 input.h264 H264
```

输出文件仍按原缓冲 stride 和容量解释，不能当作紧排720p文件。共享编码
测试要求 COMPOSE 填满其已协商的 CAPTURE 图像：先设置 CAPTURE_SIZE，再
使用相同 COMPOSE_SIZE。提前取消已改为先停止编码消费者，再停解码生产者，
避免编码 DMA 仍持有图像时先释放生产面。

本候选补标准 ioctl，不改变官方 FFmpeg 的调用行为。固定官方 7.0.2 仍使用
MMAP、没有此硬件缩放选项，`-vf scale` 继续走 CPU；不能据诊断客户端通过
声称 OpenList 或官方 FFmpeg 已接通 GE2D。11-29 的短样片与独立质量未通过项见
[验证记录](validation-records.md#11-29-compose-与共享面取消增量)。

后续已定位并修复这段素材的色度质量失败：3:2 缩放的水平分段从82输出/
123源像素改为80输出/120源像素，使源色度和目的色度的分段原点保持对齐。
固定参考和原30 dB门槛不变，完整12帧最低Y/U/V PSNR为41.02/40.86/35.29 dB，
三种缓冲布局一致，Y字节未变。算法由相位步长计算对齐周期，只有精确偶数
相位周期能放入行缓冲时调整；无法容纳的分数周期保留原厂分段，不声明所有
缩放比例质量通过。详见[色度分段修复](validation-records.md#11-29-ge2d-色度分段对齐修复)。


## 分数比例的原生色度网格候选

后续候选将 4:2:0→NV12/NV21 缩放拆成串行的 Y 和 UV 两条硬件命令。UV 使用
自身的源/目标采样坐标，禁止亮度网格上的色度展开与目的 discard，消除了
分段奇偶对齐约束；比例仍限定为现有每轴1–1/4，未增加私有用户参数。
初始相位按目标像素中心映射，四抽头三角系数按比例生成、Q7系数总和为128。
大比例保留硬件2×预滤波并补偿其垂直起点；仅多一个边缘色度样本的近2:1
情况直接滤波，避免奇数 UV 网格进入错误的预缩放配对。纯纵向缩放也启用
水平1:1行缓冲分段，以覆盖宽图像。

22组66幅固定bilinear参考的矩阵全部超过每平面30 dB，覆盖接近1:1、2:1两侧、
3:2、4:3、四分之一边界、非整32对齐、纯横/纵缩放、非零裁剪与NV12/NV21。
最小Y/U/V分别32.91/36.80/31.55 dB；这证明该矩阵通过，不保证所有输入纹理
均有相同PSNR。主机穷举原生色度网格的合法尺寸和独立浮点滤波参考；实机
COMPOSE、DMA-BUF、共享取消/重开也通过。

两条命令由同一硬件锁串行，第二条成功或错误停机后才交回缓冲。转换失败
继续返回ERROR/零payload；没有新增CPU像素拷贝或临时像素面，但增加一次
UV硬件命令，不据这轮质量验收承诺吞吐。生产仍为v0.5.0默认NEON，官方
FFmpeg标准应用接入和完整吞吐继续独立跟踪。详见
[分数比例验收](validation-records.md#11-29-分数比例色度网格与滤波验收)。

## 标准应用接入的容量边界

未修改的 GStreamer 1.16.3 可用 `v4l2h264dec`、`v4l2convert`、`v4l2h264enc`
构造标准链。对 BT.709 输入，转换前后显式保留 `colorimetry=bt709`；普通
`-vf scale` 仍不因此成为 FFmpeg 的硬件滤镜。V4L2 插件按探测结果注册元素，
单设备情况下使用通用元素名，多设备时须按 `gst-inspect-1.0` 结果选择。

在已临时加载GE2D和编码容量候选、源为1080p BT.709时，可使用标准视频链：

```sh
gst-launch-1.0 -e filesrc location=input.mp4 ! qtdemux name=d \
  d.video_0 ! h264parse ! video/x-h264,stream-format=byte-stream,alignment=au ! \
  v4l2h264dec capture-io-mode=mmap output-io-mode=mmap ! \
  video/x-raw,format=NV12,colorimetry=bt709 ! \
  v4l2convert output-io-mode=mmap capture-io-mode=dmabuf ! \
  video/x-raw,format=NV12,width=1280,height=720,colorimetry=bt709 ! \
  v4l2h264enc output-io-mode=dmabuf-import \
  extra-controls=controls,video_bitrate=4000000 ! h264parse ! \
  video/x-h264,stream-format=byte-stream ! filesink location=scaled.h264 sync=false
```

该链仍有decoder到GE2D输入的CPU搬运，只证明GE2D输出面的标准DMA-BUF编码
交接。音频/HLS须另行验收，不能将此视频命令算作OpenList原命令。

实测 GE2D 输出 `1280×720` NV12M 的最小平面为921600/460800字节，旧编码器
把736行和额外64字节软件padding当成所有导入面所需容量，GStreamer首次
DMA-BUF QBUF返回EINVAL。当前候选按可见行报告/分配原始面，硬件直接读取
仍另查宏块行容量，不满足时复制至已对齐staging；不放宽DMA范围、fence和
payload校验。此前只改G_FMT而保留旧MMAP分配的中间版本出现色度错误，已
保留为失败，不能作为完整兼容版本。

官方 FFmpeg/OpenList 的队列数量仍须在输入/输出各自作用域设置；Meson候选
应用参数为decoder CAPTURE24/OUTPUT2、encoder OUTPUT4，并仅对硬编设置
标准 `-max_interleave_delta 1`，及时释放音视频交错封装持有的压缩输出包。2秒H.264+AAC/HLS
三组60帧已软解/全平面与时间线通过，原参数和调整后输出相同。完整60秒命令
的驱动计数为1800/1800、容器调用墙钟73.657秒，未达46秒/1.3×；原参数对照
在100秒超时，仅有1320次解码/1316次编码，不能计算有效加速。完整H.264输出随后在主机确认1800幅、30个HLS分段、
逐帧Y/U/V严格超过30 dB及连续音画时间线，最低Y/U/V为35.11/43.01/36.92 dB。固定997Hz音频
的598个100ms内部窗口均通过信号核对；不由此推断任意音轨的波形质量。

最后编码容量候选的主机163项测试、ARM双构建和checkpatch通过，DMA-BUF
与MMAP两条标准缩放链各60幅工作机验图通过，最低Y/U/V为34.33/45.75/36.63 dB；
前者编码direct60/copied0，后者仍复制。首次回退遇模块占用，独立timer随后
恢复生产，原boot id、包哈希、三个服务和四项HTTP200已核对。60秒H.264完整输出
的工作机检查通过；最终交错缓冲参数下H.264/HEVC各1800幅的完整HLS也
通过逐帧/音画/固定音轨核对，分别79.631/73.753秒，性能门槛均未通过。未替换生产安装包，不将部分结果记为
#14/#32/#7关闭。详见[记录](validation-records.md#11-29-标准应用容量与完整命令增量)。

## 单平面 NV12 的编码交接增量

`ca0d320`补齐一处已有复制：独立GE2D可输出标准单内存平面NV12，编码器
此前仅NV12M/NV21M可直接读取，单平面总被复制到staging。候选在连续映射、
行宽和16行高度边界吻合时，按标准UV偏移直接设置两个MFDIN组件地址；
同步/fence与QBUF→DQBUF所有权保持，布局不符仍复制。分支不调用CPU映射或
memcpy，但staging分配仍保留，也没有发布新的DMA-BUF completion fence。

临时编码器候选的15组102幅及重复对照8组64幅，直接/复制计数符合预期，
全部完整软解、顺序与Y/U/V质量通过。新单平面直接分支累计51幅copied=0，
原有NV12M直接对照24幅；其余91幅复制。重复MMAP和原直接路径也有少量
位流/软解像素差异，因此不宣称严格逐字节等价或已定位差异原因。

上述初次候选只验证编码输入交接，没有实际运行GE2D→编码共享缓冲全链；官方FFmpeg
现有MMAP命令继续复制。在役`20220a8`已恢复、GE2D关闭，完整少拷贝/缩放链、
CPU与总吞吐收益仍由#14/#32/#7继续验收，不从短时客户端耗时推断1.3×目标。

后续已将该编码增量正式安装，`f053ed2`验证客户端又补齐实际GE2D→encoder
共享面交接。7组47幅完整图像/顺序/全YUV质量通过，35幅直接读取、12幅布局
不符时复制。CPU只生成GE2D源，GE2D写同一导入目的面，编码器等待出队后读，
没有在两引擎之间CPU重写目的面；内核仍进行必要缓存同步和DMA内存搬运。
这是可观察的交接验证，不是解码→缩放→编码全链或零拷贝吞吐结论。没有
新的completion fence，应用依靠QBUF/DQBUF顺序保持所有权，不能并发复用。
正式包默认GE2D仍关闭，边界见[本次验收](validation-records.md#11-26-ge2d-到编码器共享-dma-buf-交接)。

`926d0c0`客户端增加`-S WxH`，GE2D在同一共享目的面完成真实缩小后编码。
9组47幅覆盖1080p→720p、非等比/四倍边界、非整宏块行回退、同fd重开及
JPEG；完整软解、顺序与相对独立bilinear参考的全YUV质量通过，最低平面
PSNR30.36 dB。41幅编码直接读取、6幅复制；此步仅改客户端，内核字节未改。
运行包和客户端已部署，正式GE2D仍关闭。尚未加入decoder，不将短任务
耗时换算为完整链吞吐，见[缩放交接记录](validation-records.md#11-26-ge2d-缩放后共享编码输入)。

`a6f3fc8`进一步接入实际H264/HEVC decoder输出：独立缩放24组272幅的
MMAP/连续DMA-BUF内容、顺序与全YUV质量通过，两条路径原始字节一致。
共享NV12M直接编码18组172幅（含两种提前取消顺序）通过，copied/copy_ns=0。
另两组尺寸切换共48幅虽完整出队，854→320段未通过独立滤波参考的内容/顺序
检查；相同源的静态/切换后decoder原始像素相等，仍需定位该比例的采样对齐。
中心相位候选未改善并已撤回，正式GE2D保留原字节。没有完整官方工具/音频/
应用收益结论，详见[真实链记录](validation-records.md#11-26-真实解码缩放与共享编码交接)。

`2fea36e`定位上述偏移：固定S805厂商`stretchblt`对四抽头滤波器设置横/
纵首样本重复各1，移植路径遗漏并写0。现仅在对应轴缩小时写入INI_CTRL
重复计数，原尺寸/裁剪不变。原失败静态及切换72幅通过；完整重验decoder
24组272幅最低平面PSNR34.70 dB，MMAP/DMA-BUF原始字节一致；真实共享转码
22组244幅（含原失败比例、尺寸切换和两种取消顺序）全内容/顺序/质量通过，
encoder copied/copy_ns=0。正式NEON继续使用原模块，可选GE2D修复单独部署；
不从这些短时任务推断1.3×或官方FFmpeg收益，见[修复验收](validation-records.md#11-26-ge2d-滤波首样本重复修复)。

## 11-27 1080p 阶段拆解与官方 FFmpeg 7.0.2 基线

进一步以 300 帧/10 秒 `1080p30`（及 60 帧/2 秒缩放对照）对生产默认 NEON
与临时 GE2D（`capture_ge2d=1`）进行分阶段实测：

- **官方原版 FFmpeg 7.0.2 参数边界与基线**：
  - 原始 `.h264` Annex B 输入因缺少有效 PTS 触发大量丢帧（仅 3/300）；有效 PTS
    `.mp4` 输入配合 `-num_capture_buffers 16 -num_output_buffers 12` 仍因解码缓冲被编码器
    持有而在第 58 帧触发 `"All capture buffers returned to userspace"` 提前终止。
  - 扩大解码器输出缓冲并缩小编码器输入缓冲（decoder `-num_capture_buffers 24`、
    encoder `-num_output_buffers 4`）后，官方 `7.0.2` 完成全部 **300/300** 帧
    `1080p->1080p` 转码：`wall=11.667 s`（**0.857×**，`child_cpu=2.795 s`，
    `decoder.convert_ns=3.221 s`，`encoder.copy_ns=1.366 s`，`CmaFree` 最低 `12 KiB`）。
  - 同源 60 帧 `1080p->720p` 官方 `-vf scale=1280:720` CPU 缩放为 `5.055 s`
    （**0.396×**，`child_cpu=8.028 s`）。
- **单引擎拆解（300 帧 `1080p`）**：
  - 解码至空：NEON `ffmpeg -f null -` `6.932 s`（`43.3 fps`）；`res-switch-test`
    NEON MMAP `7.024 s`（`convert_ns=2.534 s`）。
  - 临时 `capture_ge2d=1` 解码：`capture_stage` MMAP `8.574 s`（`convert_ns=8.063 s`，
    受 3 MiB 缓存同步与复制开销影响慢于 NEON）；DRM dumb DMA-BUF(4)
    `1080p->1080p` **`6.942 s`**（`43.2 fps`，`convert_ns=6.082 s`）、
    `1080p->720p` **`6.816 s`**（`44.0 fps`，`convert_ns=4.909 s`，明显快于
    FFmpeg CPU `-vf scale`）。
  - 独立 H.264 编码（`encode-test` `NV12M` 300 帧 `1080p`）：`-p motion` MMAP
    `9.409 s`（`1.06×`，`copy_ns=1.116 s`）；后续目标机高系统负载期间（`load avg ~10.6`）
    `-p static` MMAP 为 `14.991 s`（`0.667×`，`child_cpu=4.241 s`，`copy_ns=1.555 s`）、
    `-d dumb` 零复制输入为 `15.573 s`（`0.642×`，`direct_frames=300, copy_ns=0`，
    `CmaFree` 最低 `0–401 KiB`）。
- **已定位的 1.3× 瓶颈**：
  - 官方 `7.0.2` `v4l2_m2m` 使用 MMAP，解码包装直接引用 CAPTURE 映射，
    编码包装把 AVFrame 复制到 OUTPUT 映射。默认 NEON 视频链还包含解码的字节序
    转换和驱动的 `venc_stage_input` 复制。
  - `1080p` `amvdec_get_output_size_wh(1920, 1080)=2097152 > 1920*1080` 使每帧导入
    DMA-BUF 仍触发 3 MiB `DMA_BIDIRECTIONAL` `amvdec_clear_padding()` 缓存同步，且
    未缩放 `NV12->NV12` 在 `ge2d_blit()` 中仍拆分为 Y/UV 两次复位与命令轮询；
  - 将 `readl_poll_timeout` 间隔由 `50 us` 收紧至 `10 us` 会在 `1080p` 下引发每帧数千次
    hrtimer 唤醒并在高负载目标机上触发 `1080p` 解码超时与 `eth0` `NETDEV WATCHDOG`
    复位（详见[验证记录](validation-records.md#11-27-1080p-阶段拆解ge2d-alpha-混合与网络超时现场)），
    已回退保持 `50 us` 轮询，默认生产继续保持 NEON 与 GE2D 关闭。

## 11-28 稳态 DMA-BUF 零 CPU 清理与 GE2D 单次复位

历史候选对两个稳态瓶颈进行了有界实机 A/B 对照
（[候选记录](validation-records.md#11-28-稳态-dma-buf-清理与-hevc-tiles-组合验证)）。
本节的 DMA-BUF 填充缓存已改为逐幅清零。

- **#14 / #32 稳态导入 DMA-BUF 零 CPU padding 访问**：`amvdec_frame_pool.pad_cleared[32][2]`
  在首次 `convert()` 成功完成后按 `(vb->index, plane, dbuf, dma, size, width, height)` 记录
  已清零尾部/行尾填充的导入缓冲；同尺寸复用时跳过 `dma_buf_begin_cpu_access`、
  `vb2_plane_vaddr`、`amvdec_clear_padding()` 与 `DMA_BIDIRECTIONAL` 同步，切换输出几何、
  更换 DMA-BUF、转换失败或 `STREAMOFF(CAPTURE)` 时立即失效重清。
- **GE2D 多遍命令单次复位**：`ge2d_blit_one_cmd()` 抽取 `do_reset` 控制，仅在第一遍执行
  `ge2d_reset()`；第一遍已等待 `STATUS0` 全部空闲后，半平面 `NV12->NV12` 第二平面（UV）与
  `BLEND_OVER` 90°/270° 第二遍混合跳过冗余软硬件复位脉冲。
- **60 帧 `1080p` DMA-BUF（`CAPTURE_DMABUF`）有界 A/B 对照**：
  - 基线（3 轮）：`r1` `wall=2842 ms, convert=1822 ms`、`r2` `1813 ms / 1375 ms`、`r3` `1689 ms / 1307 ms`
    （稳态均值 `1751 ms / 1341 ms`，即 `22.35 ms/frame`）。
  - 优化后（3 轮）：`r1` `1685 ms / 1219 ms`、`r2` `1663 ms / 1238 ms`、`r3` `1617 ms / 1213 ms`
    （稳态均值 `1640 ms / 1225 ms`，`convert_ms` 降低约 **8.6%** 至 `20.42 ms/frame`，
    并消除 `r1` 冷路径毛刺）。实测时钟树显示 `clk81=159.375 MHz`，约 `20 ms/frame` 为当前
    S805 `clk81` 域 GE2D 读写约 6 MiB/帧的内存带宽极限。

## 12-04 默认 NEON 对齐优化与 unbound workqueue 分阶段实测

在禁用 GE2D（`capture_ge2d=N`、`#34` 约束下生产安全路径）前提下，进一步分解 S805
`5.15.79-meson` 上默认 NEON `1080p` 的 CPU/总线与调度瓶颈：

- **平台物理与调度证据**：
  - `/proc/zoneinfo` 显示 CMA 页位于 `ZONE_HIGHMEM`（`Normal`
    `nr_free_cma=0`）。因此每帧 `1080p`（`765` 页）的 `dma_sync_single_for_cpu`
    在 `arch/arm/mm/dma-mapping.c` 逐页循环执行 `kmap_atomic`/`kunmap_atomic` 与
    PL310 `outer_inv_range`（每帧约 `97,920` 次 L2 MMIO 缓存行操作）。
  - `/proc/interrupts` 显示所有平台与编解码中断（`mmc`、`usb1`、`usb2`、`eth0`、
    `vdec`、`esparserirq`、`venc`）均在 `CPU0` 上运行；此前 `schedule_work()` 将解码
    帧池转换、编码与 GE2D 工作项固定派发到同一核。
  - 时钟树实测：`vdec_1 = 182.142857 MHz`、`vdec_hevc = 255 MHz`、`vdec_hcodec = 318.75 MHz`、
    `clk81 = 159.375 MHz`。
- **代码改动与否决项**：
  - `vdec/meson8b-swap-neon.c` 增加 8 字节起始对齐修整、双路 `+192/+224` 字节 `pld`
    预取与 ARM `:128`（16 字节对齐）NEON 循环；S805 Cortex-A5 微基准将 3,133,440 B
    （4 组轮换 L2 冷读取）转换由 `3.59 ms`（`873.0 MB/s`）提升至 `2.84 ms`（`1104.7 MB/s`）。
  - `vdec/meson8b-capture.c`、`venc/venc.c` 与 `ge2d/meson8b-ge2d.c` 将转换/编码/GE2D
    工作项改由 `queue_work(system_unbound_wq, ...)` 调度，允许负载均衡到 `CPU1..CPU3`。
  - 实测否决为编码输入（`venc_stage_input`）引入 `meson8b_copy_neon`：`VENC_INPUT`
    采用 `DMA_ATTR_WRITE_COMBINE`，在役 `v0.6.28` 内核 `memcpy` 的 `encode-test`
    已达到 `copy_ms = 3.326..3.382 ms`（`wall = 1.965..2.031 s`、`loop_us = 1706727..1805760`），
    试验候选改用 NEON 写入未见提速（`wall = 1.995 s`、`loop_us = 1736131`，`vonly_300`
    `12.80 s` 对比 `12.93 s`、`av_300` `12.24 s` 对比 `12.25 s`），终版已移除该编码端增量。
- **终版候选实机对照与 `1.3×` 瓶颈结论**（同机保留 5 个运行容器、结束后自动恢复 `v0.6.28`，详见[验证记录](validation-records.md#12-04-默认-neon-16-字节对齐与-system_unbound_wq-候选实测)）：
  - `encode-test`（`1920x1080` NV12 60 帧）提升至 `1.867 s`（`32.14 fps`、`copy_ms=3.090 ms`、`loop_us=1611286`）。
  - OpenList 同款 300 帧 `1080p` 解码（`-num_output_buffers 2`）由 `v0.6.28` `8.59 s`
    改善至 `8.21 s`（`1.23×`，`dec_conv=9.35 ms`）；双进程并发 `dec 150 + enc 150`
    由 `6.87 s` 缩短至 `6.06 s`（`dec_f=156, enc_f=150`）。
  - 完整 OpenList 300 帧转码（`vonly_300 13.35 s / 0.75×`、`av_300 12.26 s / 0.82×`，对比
    `v0.6.28` `12.93 s` / `12.25 s`）仍受限于未修改 FFmpeg MMAP 管道每帧 3 次全帧 1080p
    传输（`vdec` NEON → FFmpeg 解码 `CAPTURE` → FFmpeg 编码 `OUTPUT` → `VENC_INPUT` WC，
    加上编解码硬件参考帧合计约 `49 MiB/帧` DRAM 流量），在并行阶段将 `dec_conv` 从约
    `9.35 ms` 拉高至 `17.77 ms`、`enc_copy` 拉高至 `5.74 ms`，显示并发时转换与复制成本显著上升。约 `49 MiB/帧` 和 `1.1–1.2 GB/s`
    为访问量估计，尚缺内存控制器计数验证。当前候选未达到 `1.3×`，继续由 #7
    测量完整应用路径的复制、调度与内存开销。

v0.6.29 已发布上述增量并完成热部署。补充矩阵的 84 幅 H.264/HEVC
可见 Y/U/V 与软解逐字节一致，覆盖两种取消顺序、同 fd 重开与 B 帧
源尺寸切换。安装后 DivX/MPEG 194/194、原版 FFmpeg H.264 硬解和转码
各 50/50，以及直接 H.264/JPEG 编码通过。阶段计时保留各次负载边界，
完整 60 秒应用的 1.3× 目标继续由 #7 验收。

## 12-06 当前 main 编码模块的完整应用阶段上限

OneCloud S805、Linux 5.15.79-meson、在役 v0.6.33 解码与运行时，临时只换
main `74a0e4b` 的 meson-venc（build ID SHA-256
`149f44c80b223610090d587c3551425eb4b7a310b995306b9bea8e1426436a47`，`input_contiguous=1`）。
标准应用同源 60 秒 1080p H.264/AAC（SHA-256 `043f505e...c2e2503`，1800 幅），
按解码、音频、仅视频转码、完整应用和单独编码逐段计时。开始前 1 分钟负载
6.60，`uxplay` 与 `CrashCore` 持续占用 CPU，各段开始负载 2.85–6.33，
数值作为该负载下的上限记录。

- 纯解码：`num_output_buffers=2` 为 40.96 s（1.465×），8 为 40.31 s（1.488×）；
  解码转换 15.56/15.48 s（约 8.6 ms/幅）。
- 纯音频：18.13 s（3.31×）。
- 仅视频转码：56.92 s（1.054×），解码转换升至 30.92 s（17.2 ms/幅），
  编码直读 1800 幅、复制 0。
- 完整应用（视频+AAC+HLS）：58.66 s（1.023×），解码转换 30.50 s，
  编码直读 1800 幅、复制 0。
- 编码器单独：1080p 运动图案 300 幅 8.30 s（1.205×，`loop_us=7973778`，
  26.6 ms/幅），编码直读 300 幅。

解码上限已在 1.3× 所需的 46.15 s 以内，完整应用仍差约 12.5 s。并发编码时
解码转换由 15.6 s 升至 30.5–30.9 s，约 +15 s，是当前主要损失；若保持单段
转换水平，链路约 43 s（1.39×）。编码接入只比纯解码多约 16 s（8.8 ms/幅），
低于其单独上限。完整应用输出 1800/1800 幅、30 个分段，最低 Y/U/V PSNR
35.11/43.01/36.92 dB，997 Hz 音轨最低 SNR 32.9 dB，音画起止偏差
21.3/10.7 ms。测后独立恢复，模块标识、启动标识、五业务和五项 HTTP 通过；
最低 `CmaFree` 为 0。原件按 SHA-256 归档。下一步继续降低并发下的转换与
共享 DRAM 流量，见 [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)。

## 12-06 GE2D 连续 CAPTURE 在 1080p 的 64 MiB 预算边界

在役 v0.6.33 解码与运行时、main `74a0e4b` 的 GE2D 与编码候选
（build ID SHA-256 分别为 `e289e5ae...`、`0be0c8f7...`），
`capture_ge2d=1 capture_contiguous=1`、`input_contiguous=1`，
以测试用 Overlay 连接 GE2D→decoder→encoder，跑标准应用同源 60 秒 1080p
H.264/AAC。`CmaTotal` 为 65536 kB。三档 CAPTURE 缓冲数的结果：

- 24 个：解码会话在画布配置阶段失败。1 MiB 的 OUTPUT DMA 分配、3 MiB
  shadow canvas 均为 `-12`，7 槽帧池（每槽 3 MiB）得到 0 槽，未交付任何图像。
- 6 个：解码经 GE2D 直通交付 10 幅后，编码会话启动无法分配第 3 个
  3 MiB DMA 区（`-12`），未编码。
- 4 个：命令以退出码 0 结束，但只输出 60/1800 幅、1 个 2 秒分段，
  客户端反复报告 `All capture buffers returned to userspace`；
  解码 GE2D 63 幅、编码 60 幅。这是静默提前结束，只有完整帧数检查能发现。

帧池 21 MiB、VIFIFO 4 MiB、解码 workspace 与每幅约 3 MiB 的连续 CAPTURE
缓冲（FFmpeg 默认请求 20，本组配置 24）加上编码器连续的 4 个输入缓冲，
在本机 64 MiB CMA 内无法同时满足。默认 NEON 路径的 CAPTURE 使用 vmalloc，
因此不受此预算限制。该链路的完整应用验收需要先改变缓冲共享方式或 CMA
预算，暂不以减少缓冲数规避——4 个缓冲已出现静默截断。各次测试后均独立
恢复，模块/启动标识、五业务和五项 HTTP 通过；#14/#32 的完整应用门槛继续保留。

## 12-11 S805 NDMA 普通复制路径

S805 厂商驱动的 `aml_blkmove()` 使用 NDMA 执行普通内存复制。
描述符可分别指定源、目的和长度。主机和 ARM/QEMU 对照厂商打包函数，
验证了从连续参考面到 1080p CAPTURE 的 3 MiB、768 个分散页的描述符生成，
覆盖八个 endian 字段值、地址边界、对齐及短映射。
按厂商完成计数的四位范围规划，最碎的映射需要至少 52 批提交。
[厂商描述符和复制入口](https://github.com/codesnake/linux-amlogic-old/blob/afeb49e756ab8196c3e10c6be1fa294afcc17214/drivers/amlogic/crypto/aml-crypto.c#L132)

正常复制示例使用 endian 值 0。当前主机证据覆盖字段编码，仍需在独占测试缓冲上
验证普通模式的八字节反转、实际完成通知及超时后的写排空。5.15 提供
BLKMV 时钟和整控器复位。WanOS 的在役内核未见 NDMA 绑定，固件通道归属
仍需核实。若只靠替换转换阶段补足历史
58.66 秒到 46.15 秒的差距，按两秒短测估算，每帧 NDMA 传输及目标缓存同步
的合计预算约 10.17 ms；该预算尚无实机数据。
[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)
