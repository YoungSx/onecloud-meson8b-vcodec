# H.264 少帧时序回归

本轮从合并后的 `bd47ef8` 建立工作机回归；`vdec/`、`venc/`、`runtime/`
与部署源码 `3c7d785` 字节一致。没有修改或部署驱动。
[历史 299/300](validation-records.md#历史少帧与持续负载)没有失败轮次的完整时序，
根因仍未确定。[#5](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/5)
的回归验收包含下述原样片复测及 v0.6.25 完成交付跟踪。

## 工作机重放

```sh
python3 -m unittest discover -s tests -p test_h264_timing.py -v
make test
```

[测试入口](../tests/test_h264_timing.py)在编译时提取当前实际驱动函数，
[C 测试边界](../tests/h264-timing.c)替代 MMIO、内核服务、固件图片及转换。
提取的路径包括硬 IRQ/线程完成、H.264 ready 批次、真实 offset/PTS 链表、
图片结束标记、帧池队列/交付、CAPTURE 完成和 LAST 出队。
测试使用 ASan/UBSan，不复制一份驱动状态机作为预期答案。

每次重放输出 `build/host-tests/h264-timing.log`，包含场景参数、时刻、
IRQ 完成数、帧池长度、槽号、PTS、几何、copy/DQBUF 数及 LAST/EOS。
失败保留断言和完整场景输出；相同参数对应相同调度步骤。`make test`
通过 Python discovery 自动运行它，不需要新依赖或 CI job。

| 场景 | 断言 |
| --- | --- |
| 72 组 300 图片：CAPTURE 1/4/10，IRQ 批次 1/3/6，8 个固定调度种子 | IRQ→copy→CAPTURE→DQBUF 各 300；身份与 PTS 连续；尾部保持固件显示序并复制对应 AU 时间戳；恰好一个 EOS，在 LAST 出队后出现 |
| STOP 尾批的 timestamp 是原版 GStreamer 帧编号，含有效零值 | 保留固件显示序及每幅对应的 opaque cookie；不得按 cookie 数值排序 |
| 转换期间另一个 3 图片 IRQ 批次到达 | 6 图片全交付，转换中的槽仍 waiting，不提前回收 |
| STOP 前交付 6 幅，之后两个 IRQ 批次各报告 3 幅 | 12 幅全部交付，只有最后一幅带 LAST 并在出队后产生 EOS，待处理时间戳归零 |
| IRQ 线程延迟 250 ms | STOP 等线程完成再等 50 ms 安静窗口；完成等待时图片可以尚未 copy，不能因此丢弃帧池 |
| 旧尺寸尾图已排队，再收到新尺寸 source change | 旧图保留自己的几何；source-change LAST 重置序列但不产生 EOS |
| 已排图片、尚未转换时取消，再建立新会话 | 取消丢弃 waiting 图片、错误归还 CAPTURE；重开无旧图/旧 EOS，随后完整 300 图片 |
| 去掉活跃 IRQ 判断、完成时刻更新、待处理尾帧检查，重引入 timestamp 排序或提前发送 EOS | 五种单独故障注入都必须触发断言 |

这里的图片身份是合成值，**不是 H.264 解码像素**。尾批以固件显示序报告
非单调码流偏移，分别覆盖显示时间和 opaque cookie，不模拟固件 DPB、
运动补偿或参考帧内容。原来的逆序固件模型假定 timestamp 可排序，未覆盖
V4L2 timestamp 仅用于标识 AU 的合法客户端，现已更正这一模型边界。
单线程按步骤调度覆盖确定的交错，不证明真实 SMP 锁/内存序、vb2 poll 行为或硅片 DMA。

分辨率切换期间，若固件单批报告超过 6 幅，现有丢弃分支不消费时间戳。
合成重放确认，若这些记录一直留到 STOP，最后一幅会缺少 LAST/EOS。
固定 Hardkernel 驱动仅为批内前 6 幅拼接位流偏移高位。还需要实机记录
异常批次及其对应的位流偏移，才能确定应移除哪些待处理记录。
[固定厂商实现](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/amports/vh264.c#L1009)

后续[转换失败边界回归](../tests/test_capture_boundary_errors.py)覆盖失败图片的
LAST/EOS、元数据及source-change序号重置；`dcbc890`修复这些标记被提前返回
丢弃的问题。[验证范围](validation-records.md#11-26-capture-转换失败的结束边界)
仅为工作机控制流，不建立与历史299/300的因果关系。

## 与已有修复的对应关系

| 机制 | 已有修复 | 回归及仍缺证据 |
| --- | --- | --- |
| 硬 IRQ 已到，但线程处理未结束，STOP 误判安静 | `a82bc99` 跟踪 `irq_active`，在线程完成时更新时间，并约束等待上限 | 新整链延迟场景检出忽略活跃标记/完成时刻两种退化；原 299/300 没有 IRQ 时序，不能建立因果关系 |
| 发布 EOS 时 LAST 仍未出队，事件优先的客户端停止取帧 | `3b5adc2` 将 EOS 移到专用 LAST 的 `buf_finish` | 新整链覆盖图片 LAST 与回压；现有 `test_decoder_event_order.py` 覆盖空 flush LAST 和重复 finish。提前发事件注入必失败 |
| CAPTURE 数量小于固件帧池需求；copy 阻塞 IRQ 或槽过早回收 | `8d0b461` 独立帧池，`b29b466` 异步交付，`e90469f` 分离记账/交付锁 | 新整链覆盖队列回压及 copy 中到达 IRQ；`test_pool.c` 与 `test_pool_copy_lock.py` 覆盖槽持有。尚无当前包真实固件长测证据 |
| 以 timestamp 数值重排尾批，使 opaque cookie 客户端的 B 图错序 | `45e8d1b` 曾在 STOP 时按 timestamp 排序；12-12 主机回归证明该假设不适用于 opaque cookie，候选删除排序 | 新尾批覆盖 1/3/6 图片；**该修复早于 11-16 少帧现场**。仓库历史样片为 Constrained Baseline、0 B 帧、1 reference、300 帧，不能把 B 帧排序作为其根因 |
| 分辨率切换后旧 recycle 槽号释放新表 | `fd4f2bb` 暂停回收、清 pending 及邮箱，再启用新表 | 现有 `test_h264_generation.py` 执行实际 resume；新整链仅覆盖 source-change LAST/排队几何。新旧表切换的真实固件内容仍需实机 |
| #23 的 HEVC stop、HCODEC DMA 与 SPS/PPS 长度错误 | 合并后 `16c0d9b`；部署源码为原分支 `3c7d785` | 三项定向测试及有界硬件验收已完成；它们不修改 H.264 解码路径，不作为 #5 修复证明 |

## 实机复验与历史证据

历史记录只有软件 300/硬件 299 的输出长度，未在失败现场对齐硬件完成、
交付、出队与 EOS，也没有确定少的是哪一幅。当前主机结果只能锁定已知
软件机制的覆盖。后续原样片复测和分辨率切换矩阵用于验证当前路径。

[直接 V4L2 客户端](../tests/res-switch-test.c)的 `TRACE_V4L2=1`
用 `CLOCK_MONOTONIC` 记录 QBUF、DQBUF、DQEVENT、STOP 与 STREAMOFF，
并在最终 LAST 出队后读取 EOS。用 `INPUT_PTS` 提供编码顺序的每 AU
时间戳，用 `CAPTURE_DELAY_MS` 在出队后延迟归还图像缓冲。

```sh
TRACE_V4L2=1 INPUT_PTS=input.coded.pts FRAME_PTS=output.pts \
  OUTPUT_BUFFERS=2 CAPTURE_BUFFERS=1 CAPTURE_DELAY_MS=2 \
  ./res-switch-test /dev/videoN input.h264 H264 1920 1080 2>v4l2.log
```

11-30 在 S805 / Linux 5.15.79-meson、v0.6.11 默认路径验证取证入口。
独立 tracefs 实例使用 `mono` 时钟，按解码 IRQ 和视频节点 minor
采集 IRQ、vb2 完成和 V4L2 出队。两次均无跟踪丢失。320×240
对照帧 50/50 与软件参考逐像素相同。仓库历史 1080p Baseline 样片
（SHA-256 `3144c1a5690175a1fed1c29118647eaa8906950e8f51fa791d5c1ffb39d8db52`）
在单 CAPTURE 缓冲下交付 300/300、PTS 顺序正确。两组均在最后一幅
LAST 后读到 EOS。同一历史样片另用原版 FFmpeg 7.0.2 核对 300/300
帧哈希。驱动解码模块 SHA-256 为
`fc7c1d88240aaa624419750508327ee85fdce712abaae7ea51d119a016bb05e7`。

11-30 在同一内核的 v0.6.13 默认路径复测 B 帧与多参考帧。两段
各 12 幅，x264 设置 3 个参考帧，每段有 7 幅 B 图。单 CAPTURE
缓冲延迟归还 3 ms 时，320×240→640×368 切换交付 24/24。
分别在第 5 幅后先停 OUTPUT 和先停 CAPTURE，两种顺序均按计划取消；
每次重新打开设备均交付 12/12。共 58 幅可见像素和 PTS 与软解参考
一致。切换时收到旧段 LAST，最终 LAST 后收到 EOS。五轮 tracefs
均无事件丢失，解码池归零，五项 HTTP 检查通过。解码模块 SHA-256
仍为 `fc7c1d88240aaa624419750508327ee85fdce712abaae7ea51d119a016bb05e7`。

新的 `meson_vdec:h264_picture_ready` tracefs 事件按固件通知顺序记录
解码节点 minor、批内序号、槽号、原始状态、流偏移和匹配到的 PTS。
默认关闭，可与同一 tracefs 实例里的解码 IRQ、`vb2_v4l2_buf_done`
和 V4L2 出队一起采集。

`meson_vdec:pool_capture` 记录帧池尝试取得 CAPTURE 缓冲时的节点
minor、槽号、待交付槽数和图像 PTS。`capture_index=-1` 表示已有图像
等待交付且队列无可用缓冲，相同图像后续取得缓冲时记录实际索引。
用同一 tracefs 实例的 monotonic 时钟配对这些事件，再对照用户态
QBUF、DQBUF 和 LAST/EOS。见[实机对照](validation-records.md#12-01-capture-缓冲等待跟踪)。

11-30 临时模块 SHA-256 为
`52b889f9cd6beba38c7a0fdde614ae03760b072dc421a5f2fcefba6f8064962e`。
复跑上述五组，尺寸切换记录 24 条固件事件，取消及重开四组各 12 条。
五组交付的 58 幅像素和 PTS 均与 v0.6.13 基线逐字节一致，无事件
丢失，恢复在役包后帧池归零，五项 HTTP 检查通过。历史 299/300
失败轮次仍缺逐幅槽位记录，机制尚未确定。

v0.6.14 正式模块与候选逐字节一致。正式部署后复验上述五组，
分辨率切换 24/24，两次取消各交付 5 幅，重开各 12/12。
58 幅像素及 PTS 与候选一致，完整会话的固件通知 PTS 与出队一一
对应。五轮跟踪无事件丢失，帧池归零，五项 HTTP 检查通过。

12-01 在役 v0.6.17 用同一历史 1080p Baseline 样片走直接 V4L2。
单 CAPTURE 缓冲延迟归还 2 ms，固件报告、出队和输入 PTS 均逐幅
匹配，共 300/300，末幅 LAST 后收到 EOS，跟踪无丢失。该轮直接
路径未采集逐帧像素。原版 FFmpeg 7.0.2 的独立运行先报告 MP4 坏包，
重试同哈希 tmpfs 副本仍超时，两轮均未写出帧散列。之后文件的普通
读取和 O_DIRECT 哈希均正确，帧池归零，五项 HTTP 检查通过。历史
299/300 的因果仍待失败现场证据，运行时异常同时见
[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34)。

12-01 在役 v0.6.18 用校验通过的 tmpfs 副本复测原版 FFmpeg 7.0.2。
固定 OUTPUT 为 4，依次申请 8、20、8 个 CAPTURE 缓冲，三轮均提交 300
个 OUTPUT。固件出图分别为 153、300、134，CAPTURE 出队分别为
144、300、125。两轮 8 缓冲均报告 CAPTURE 缓冲被用户态持有，退出码为
0，且未出队 LAST。两份短输出均为参考帧的正确前缀。20 缓冲对照出队
LAST，300/300 帧散列匹配。跟踪无丢失，测试后帧池归零，五项 HTTP
检查通过。历史 299/300 仍缺当时的固件与出队记录。

固定 4 个 OUTPUT、8 个 CAPTURE，用同一 tmpfs 输入按可选 bugfixes
工具、在役原版、可选工具的顺序对照。两次可选工具均通过 300/300
帧散列。原版提示 CAPTURE 缓冲耗尽并以 0 退出，只输出前 140 幅，
已输出帧的散列一致。试验后帧池归零，五项 HTTP 检查通过。

### v0.6.25 完成交付跟踪

在役 v0.6.25（`1c61fb4`）和 Linux 5.15.79-meson 默认 NEON 路径复验
三参考帧、有 B 帧的 320×240→640×368 切换。单 CAPTURE 缓冲延迟
归还 3 ms，交付 24/24。两种 STREAMOFF 顺序各在第 5 幅取消，
重开各交付 12/12。58 幅可见 Y/U/V 与原版 FFmpeg 6.1.1 逐字节一致，
时间戳与输入的显示顺序一致。重复矩阵的 CAPTURE 输出和 PTS 一致。

用 `vb2:vb2_buf_done` 按 CAPTURE 类型采集完成事件，按 PTS 将固件槽、
帧池交付、vb2 完成和出队逐幅关联。两种取消均无 EOS，尺寸切换收到旧段
空 LAST，完整三组均在末幅 LAST 出队后收到一次 EOS。跟踪无丢失，
试验后帧池归零，模块身份、启动标识、容器与 LAN 探测结果一致。

解码模块 SHA-256 为
`eafd44fc92c76ce29a661fcd086353f212e74958dda71f5a3ee052769dc68096`。
切换样片为 `cc812a70d2317e522df616af867aba1ca8cb33fc0fb109709c1dadda770751f6`，
取消与重开样片为 `ef2bd32df4d789971020090d75d10d1afe7c211163ba6b6c7feb9ddada586173`。
原样片已有 300/300 的完整对照，历史 299/300 均未复现，与现有 IRQ/EOS
修复的因果关系仍未建立。

## 12-12 STOP 尾批的 opaque cookie 回归

原版 GStreamer 1.24.2 的 `gst_v4l2_buffer_pool_qbuf()` 将输入
帧编号写入 V4L2 `timestamp.tv_sec`，解码器按该编号找回输入 AU；它不是
显示时间。硬件在显示序交付后，驱动不得按这些 cookie 数值重排。原厂参考
`hardkernel/linux` 固定提交 `5aed95d` 的 `vh264.c` 同样按 scratch 批次顺序交付。

将已取回 60 幅输入的固件显示尾序 54–59 按 GStreamer cookie 排序，恰好
得到失败输出的 55、54、58、56、57、59 图像顺序。实际
`codec_h264_frames_ready()` 主机重放以同一相对顺序、含零的 cookie 和
CAPTURE 回压复现旧排序的身份断言失败；候选保持固件顺序后通过，重新
注入数值排序仍须失败。原有 72 组 300 幅和 STOP/取消/源变化回归继续运行。

该证据定位了标准客户端协议错误，不等同于最终驱动二进制实机验收；不能
据此宣布所有固件尾批或历史少帧通过，也没有解释设备失联。候选之后的 12 幅仅 decoder 实机试验仍出现末两幅交换，详见
[后续反例](validation-records.md#12-12-仅替换-decoder-的尾帧反例)；生产已恢复默认 NEON。

### 后续反例对模型的修正

12 幅反例表明，保留固件顺序仍会交付完整但错序的尾图。不能把删除
数值 cookie 排序当作所有尾批的完整修复，也不能重新引入同一排序。
后续实现需要独立于 AU 标识的图像顺序信息，以及参数集、POC 回绕、
IDR/MMCO5 和帧/场生命周期的验证。当前主机 POC/语法原型尚未接入
生产驱动，不构成当前二进制通过。

`vdec/h264-poc.h` 提供独立的 POC 算术与逐图片状态提交，不读取 timestamp。
主机回归从固定官方 FFmpeg 源码包提取实际 POC 函数，进行十万组类型
0/1/2、帧/场和回绕对照；另检查参考/非参考图片、IDR、MMCO5 的历史重置，
以及失败时保持结果和历史状态不变。调用者仍须按 primary coded picture
提交一次，分别处理 IDR/MMCO5 的顺序边界。该模块尚未由 decoder 调用，
参数集解析、分片输入与跨固件批次的缓冲交付仍待接入和验收。

`vdec/h264-order.h` 补充 SPS/PPS 与 slice 的 POC 元数据前缀解析。
解析失败时不覆盖参数集或图片结果；读取、参考列表修改、加权预测与 MMCO
循环有上限。它不代替完整码流验证。同一参数集代际内，primary coded
picture 的识别使用帧号、PPS、帧/场、参考属性、POC 和 IDR 信息，忽略可变的
`first_mb_in_slice` 和 slice type，避免多 slice 重复推进 POC。
回归生成 Baseline、B 帧回绕、IDR 切换和 MBAFF 的多 slice 输入，核对每幅
仅提交一次 POC，并与官方 FFmpeg 的显示顺序匹配；畸形头部另作 sanitizer
检查。参数集代际、冗余 slice、Annex-B 分片累积和 VIFIFO 元数据寿命仍由
后续接入负责，当前模块尚未由 decoder 调用。

`vdec/h264-annexb.h` 在固定 8 KiB 前缀内处理跨提交的 start code 与头部，
不保留 slice 像素负载。输入片段带各自的 VIFIFO 起始偏移，图片事件绑定
首个 slice 的 NAL 头偏移；提交间隙与 32-bit 回绕不改变 POC。多 slice
只提交一次状态，AUD/参数集等访问单元边界防止误合并，冗余 slice 不推进
primary picture 状态。IDR/MMCO5 事件带独立顺序代际，互补 IDR 场共享代际。
回调必须复制事件；拒绝事件不提交 POC 历史，错误保持到会话重置。
主机回归以 1 字节至整块切分同一多 slice 输入，核对图片、POC、代际和
实际 NAL 偏移，并检查错误、重复提交及资源上限。这仍是未接入 decoder 的
输入状态模块，尚未处理硬件提交失败后的元数据回收或固件图片交付。

图片事件现在分别携带访问单元起点、首个 slice start code 与 NAL 头的
物理输入偏移。start code 跨提交时，保留其首字节所属缓冲的 opaque cookie；
cookie 为零也有效，不参与排序。回归逐项核对前导 SPS/PPS/SEI、多 slice、
提交间隙和 32-bit 回绕下的三个偏移与 cookie，避免把 NAL 头偏移直接当成
固件 AU 偏移或用完成头部的后一个缓冲标识替代首片标识。实际固件偏移与
这些范围的对应关系仍须在 decoder 接入时核对，不能用纯解析回归代替。

`vdec/h264-metadata.h` 使用调用者提供的有界表保存 AU 范围、POC、cookie
与已完成的固件槽位。下一 AU 关闭前一范围，输入水位扩展当前范围；区间
匹配允许固件偏移位于 NAL 头内部并跨 32-bit 回绕。交付只选择已知最早
代际/POC 的图片，即使稍后的图片先在另一个 IRQ 批次完成也必须等待。
取出图片后至完成前保留槽位标识，复制失败可重试；取消须先停止 DMA/交付，
再由调用者释放返回的槽位集合。描述符序号跨取消保留，拒绝旧完成回调。
表满返回 `EAGAIN`，不改动现存条目；输入接入仍需在 DMA 提交前实施背压，
不能直接将可重试的表满当作解析器不可恢复错误。固件参考槽仍由帧池管理。
主机组合回归把实际 H.264 输入的 POC 解析结果交给此表，模拟已取回反例的
末两幅倒序，检查按显示顺序交付及全部回收。该组合仍未接入实际 IRQ、
vb2 队列或硬件，不构成当前正式驱动已修复尾帧的证据。

输入提交入口复用已有 `prepare_input_size` 只读回调作为取出 OUTPUT 前的
准入边界：返回 `EAGAIN` 时保留原缓冲，稍后可重试，不推进输入序号或
已提交计数。实际 `esparser_queue()` 主机回归覆盖连续拒绝、随后一次成功，
以及永久错误仍返回 ERROR 并终止会话。H.264 元数据适配器仍需在此预留
容量，再在 `inspect_input` 提交解析结果；目前尚未把队列接入 H.264 回调。
DMA-BUF 的 CPU/DMA 交接错误必须优先于可重试准入：即使准入返回
`EAGAIN`，`end_cpu_access` 失败也返回永久错误；其自身返回的 `EAGAIN`
不能伪装成普通背压。实际队列回归检查错误完成、停止提交、同步成对以及
成功交接后的正常重试，防止在缓存状态不确定时继续排队。

`publish_input` 是输入准备与 IRQ 可见状态之间的显式发布点：它只在
CPU/DMA 交接和 DMA 暂存准备成功之后、输入标记清理及 DMA kick 之前调用。
`inspect_input` 可先暂存元数据，发布失败则终止会话，不提交硬件取数。
发布回调不得读取已经结束 CPU 访问的输入数据，必须使用已暂存的解析结果。
主机回归执行实际提交函数，检查失败时不发布、不 kick，以及成功时原始
缓冲元数据仍可读、发布先于立即完成路径。现有 codec 未注册此回调，
H.264 暂存状态与回调接入仍待完成；未改变当前正式解码交付方式。

`owns_input_accounting` 将图片计数与时间戳归属分开。注册它的 codec 必须
同时提供 `publish_input` 并拥有时间戳，在发布锁内先按实际图片数记账，
再让 IRQ 看见元数据；通用 parser 不再对每个 OUTPUT 额外加一。未注册的
codec 保持原计数行为。实际提交函数回归覆盖零图片片段、多图片输入、
发布时及 kick 时的立即完成，以及非法回调组合；目前 H.264 尚未注册它。

ARM32 模块接入还要求实际调用 POC 函数，而不只是包含头文件。类型 1
计算的帧号累计值有明确的 32-bit 无符号上限，除法和取余使用该范围，
避免编译器生成目标内核未导出的 64-bit 除法辅助函数。回归交叉编译实际
消费者并检查未解析符号，同时保留十万组官方算法对照；该检查不代表
输入事务原型或尾帧排序已完成驱动接入。

SPS 前缀解析使用调用者提供的临时工作区，Annex-B 会话将它放在堆对象内，
避免把最多 255 个 POC cycle offset 的临时数组放在 ARM32 内核栈上。
失败时参数集和图片结果仍不变，临时工作区允许被覆盖且不得与参数集别名。
目标交叉编译回归实际调用完整 Annex-B 消费路径，并把单个编译函数的栈帧
限制为 512 字节；这不等于整个调用链或 decoder 的栈深度已完成验收。


SPS 解析同时保留可见/参考几何、裁剪起点和 VUI 重排上限。没有显式
重排限制时，使用级别的 DPB 上限；显式限制必须满足参考数和级别容量。
完整 SPS 到 `rbsp_stop_one_bit` 才提交，截断或非法几何不覆盖旧参数。
主机以官方 `trace_headers` 对照 Baseline、裁剪、MBAFF 和 HRD 输入，
并保留分片、多 slice、畸形头部及 ARM 栈检查。`f317538` 已将这些信息
接入 Meson8b H.264 输入与 IRQ 消费者。


Meson8b 交付候选接入 `h264-input.h` 的分片输入事务与 `h264-output.h` 的
图片交付。原始 cookie、flags、timecode 随首 slice 保存，排序依据 POC 和
SPS 重排限制。STOP 在注入 EOS 图片前封口，最后实图携带 LAST/EOS；
START 重建固件状态。源变化先发事件再交付旧尾 LAST，新参考几何与旧图片
几何独立。迟到/重复完成、取消、帧池回收和失败重载纳入主机回归。
其他平台保持原 H.264 ops。同一候选二进制已通过 12 幅 B 帧尾序反例、
两尺寸切换、两种停流重开、GE2D 缩放、缓存 fence 与超时恢复的有界实机
检查。正式发行包、完整应用收益和持续 CMA 余量继续验收，详见
[当前组合记录](validation-records.md#12-13-当前编解码组合与原版-gstreamer-动态链)。
未配对场目前安全拒绝，其单场显示语义尚待验收。
