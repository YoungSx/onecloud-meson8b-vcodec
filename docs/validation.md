# 当前能力与验证边界

本页汇总当前能力与验证边界。实机为 OneCloud S805/Meson8b、Linux
5.15.79-meson、64 MiB CMA。启动内核已升级为 `3dcebec` 构建（含 SDHC
完成修复），运行包为 v0.6.65；在役来源、模块哈希和最后健康核对以
[部署快照](rollout-status.md)为准。各版本的方法、结果与失败边界见
[验证记录](validation-records.md)。历史成功只代表当时的二进制，不作为
当前实时健康或后续 main 候选的验收。

2027-01-02 v0.6.65 已接受热部署。发行编码器 504 帧与真实 HLS
2520 帧的画质、相对 PTS、音频和尾音通过，普通 FFmpeg 检查通过。
60 秒原尺寸 HLS 为 32.711 s；8 秒缩至 720p 两轮为 6.174/6.112 s，
短片仍未稳定达到 1.3×。首次原尺寸短片参考面回退 CMA，另外三轮
没有参考面 CMA 申请，全局空闲 CMA 最低仍为零。保持原准入预算、
OpenList、官方 FFmpeg、GStreamer 与 Rust 启动器。见
[正式包验收](validation-records.md#v0665-编码器参考面普通页正式包验收部署)。

2027-01-02 编码器普通页参考面方案仅用于已有的 1080p/720p tiled FULL
路径。分别分配 Y、UV 连续页，失败回退 coherent，保持原有参考数量、
布局、清零和停机释放时序。交错对照确认参考面 CMA 申请分别减少
5.98/2.73 MiB，保守准入预算仍覆盖回退。全局空闲 CMA 仍可能为零，
不构成持续余量保证。实现与硬件结论见
[参考面验证](validation-records.md#2027-01-02-编码器参考面普通页验证)。

2027-01-02 v0.6.64 已确认热部署。采用 HEVC 输入扫描和紧凑工作区，
每会话少占 576 KiB CMA。发行模块安装前后各 90 帧 CTU16 与官方
HM-16.24 精确一致，原缺陷判断为软件参考误报。真实 HLS 四轮共
2520 帧的画质、PTS、音频和尾音通过，60 秒直通用时 34.690 s。
OpenList 容器、官方 FFmpeg、GStreamer、固件和启动内核保持原样。
短片稳定 1.3× 和持续 CMA 余量仍未证明。见
[正式包验收](validation-records.md#v0664-hevc-扫描工作区与-ctu16-验收部署)。

2027-01-02 v0.6.63 已接受热部署。GE2D 在 BE64 NV12 从左上角
1920×1080 缩至小端 NV12 1280×720 时用矩阵输出成对亮度，保持纵向
舍入和原有 UV 采样。正式包四轮 HLS 共 2520 帧的画面、相对 PTS 和
音频通过。两次 8 秒缩放为 6.497、6.260 s，60 秒直通为 34.163 s。
OpenList 容器、官方 FFmpeg 和启动内核保持原样。短片尚未稳定达到
1.3×，全局空闲 CMA 最低为零。见[正式包验收](validation-records.md#v0663-ge2d-亮度成对缩放正式包部署)。

2027-01-01 v0.6.62 与 OpenList `onecloud-v4.2.10-5` 曾联合部署。
五轮实际 HLS 共 46 段、2760 帧，画面、相对时间戳与音频核验通过。
60 秒直通片为 1.741×，8 秒直通片三轮中位数为 0.971×，8 秒缩放片
为 1.211×。短片尚未达到 1.3×，1080p 输出码率仍高于 4 Mbps 请求。
见[联合部署验收](validation-records.md#v0662-rust-启动器与-openlist-联合部署)。

v0.6.62在 GE2D 解码会话期间提高外设通道优先级。严格直读的
1280×720 H.264 FULL 编码改用 32×32 私有参考帧布局，CMA 预算多计
96 KiB。HEVC 提交结束标记后允许继续取帧，客户端仍须收到最终
`LAST` 才能重新开始。见[实机对照](validation-records.md#2027-01-01-720p-编码参考帧和-hevc-收尾)。

该版本在 S805 上将 1920×1080 HEVC 经 GE2D 缩至 1280×720 时，
按画面提交临时申请 1008 MHz 的 CPU 频率下限。四核共享此策略，保留
系统调频器和温控上限。停帧 250 ms 后安排撤销，关闭解码器时同步清理。
原尺寸直通不申请。解码中断响应和稳态用时改善，长片整段仍有启动波动，
见[调频与中断验收](validation-records.md#2027-01-01-hevc-缩放与解码中断延迟)。

此前 v0.6.61 已接受热部署。1080p HEVC 分块直通保留原有
参考帧要求和五个 CAPTURE 描述符，交接用的物理槽减少两个。开发版
首帧中位数缩短 156 ms，物理分配减少 6.5 MiB。正式包单路 OpenList
在持续持有 8 MiB DRM 缓冲时，8 秒样片完整交付中位数为 1.104×，
60 秒样片为 1.721×。v0.6.60 和 v0.6.61 均通过预留测试。短片未达到
1.3×，全局空闲页下限、多路和长期稳定性仍未验证。
见[验收记录](validation-records.md#v0661-短片启动与-hevc-帧池)。

此前 v0.6.60 已接受热部署。符合原有准入的 1080p HEVC 直通使用
64×32 分块，启动器检测到旧驱动时仍使用原布局。编码器的
`tiled_input_frames` 单独统计分块直读帧数。交错测试的稳态 P 帧命令至
IRQ 中位数降低 5.5%，稳态供帧空闲减少 33.7%。OpenList 完整取回
60 秒 HEVC/AAC 样片达到 1.776× 实时，8 秒样片为 1.010×。两轮都
通过画质、时序和音频检查。生产设置仍排除自动转码 MP4，尚未确认
持续 CMA 余量、长稳或更广码流下的吞吐。见
[正式包验收](validation-records.md#v0660-hevc-共享帧分块与热部署)。

此前 v0.6.59 已接受热部署。固定 1920×1080 HEVC Main 8-bit MP4
通过 SPS 和 CMA 准入后可直通，支持原生 1080 行或 1088 行仅裁底部
八行。带顶部裁剪、缩放和旧模块继续走 GE2D。240 帧视频交错对照中
耗时中位数由 `7.842 s` 降至 `7.639 s`（少用 `2.58%`）。安装后
OpenList 单次交付 8 秒 HLS 用时 `8.328 s`，相对 PTS、画质和音频
核验通过。生产自动转码仍排除 MP4，持续实时、CMA 余量和独立启动失败
恢复尚未验证。详见[交错对照](validation-records.md#12-31-hevc-1080p-直通候选)
和[正式包验收](validation-records.md#v0659-hevc-1080p-直通正式包与热部署)。

12-31 v0.6.58 已接受热部署。`auto-be64` 对固定 1280×720、无裁剪和
缩放、SPS 稳定且内存预算足够的 HEVC Main 8-bit MP4 启用解码帧共享。
240 帧交错对照中，转码耗时中位数由 `4.4445 s` 降至 `4.2898 s`，
少用 `3.48%`。安装后 OpenList 交付 240 帧、4 段及 `ENDLIST`，零
GE2D、零 CPU 帧复制，画面、PTS 和音频通过。普通 FFmpeg 保持原路径，
其余获准共享的 HEVC 使用 GE2D。OpenList 原有自动转码规则已恢复，
默认排除 MP4 且输出为 1080p。更广 HEVC 直通、持续 CMA 余量、长稳
和独立启动失败恢复仍未验证。见
[正式包验收](validation-records.md#v0658-hevc-直通正式包与热部署)。

此前 v0.6.57 在固定 60 秒 1080p30 H.264/AAC 样片上的正式验收中，
OpenList 全链交付 1800 帧及 30 段，安装后 `35.169 s`（`1.706×`），
达到该样片的 1.3× 目标，画质、PCM、PTS 和尾部复验通过。严格直读的
1920×1080 H.264 FULL 会话使用 32×32 参考帧分块。本次未验证更广码流
和负载下的持续吞吐、CMA 余量、长稳及独立启动失败恢复。见
[正式包验收](validation-records.md#v0657-参考帧分块正式包与热部署)。

12-28 v0.6.47 已正式接受部署，配套 OpenList 缩短已准入视频管道的启动
探测，编码器计时在 M2M 交还前完成，避免旧结束时间污染下一任务。五槽
共享 CAPTURE、两槽编码输入、普通 NEON 和官方 FFmpeg 保留。完整 1080p
H.264/AAC 1800 帧/30 段的画质、PCM、PTS 和尾部以及持续 8 MiB 预留通过，
正式 API 48.80 s（1.229×），仍未达 1.3×。实际回退 v0.6.46、两轮健康和
发行资产一致性通过；更广 HEVC/并发、长稳和独立启动失败恢复仍开放。
见[正式包验收](validation-records.md#v0647-共享视频启动探测与计时修复)。

12-28 v0.6.46 默认 `auto` 加载 GE2D，普通会话仍使用 NEON，只有通过
准入的共享 producer 会话切换到五个连续 CAPTURE 缓冲。实际生产 OpenList
API 的 60 秒/1800 帧 H.264/AAC HLS 全部画面、PCM、尾部与连续 PTS 通过
独立验证，最低 Y/U/V PSNR 35.11/43.01/36.92 dB。全程持有 8 MiB
DRM DMA 预留，GE2D 直写和编码直读各 1800 次，CPU 帧复制为零。
实际 v0.6.44 回退与正式安装健康检查通过；1.3×、HEVC 更广持续余量、
长稳和独立启动失败恢复仍开放。见
[正式包验收](validation-records.md#v0646-ge2d-自动模式正式部署)。

12-27 v0.6.44 标签包在默认 NEON 上，首次切换与正式安装后各完成
320×240 H.264 硬解和硬转码 12/12。完整 YUV、PTS 和逐帧质量通过，
最低 Y/U/V PSNR 为 44.73/43.62/42.71 dB，MMC 错误与跟踪丢失均为零。
实际回退 v0.6.43 并完成两轮基线健康，再安装新版并完成两轮最终健康和
接受后补检。OpenList 容器未变；arcane-agent 容器在窗口中被外部镜像
更新重建，替换后的最终审计仍通过。部署后默认 NEON、GE2D 未加载，
内核与 `/boot` 未改；完整硬件共享音频、持续 CMA、1080p 1.3× 和独立
启动失败恢复仍待验收。见
[正式包验收](validation-records.md#v0644-正式发行包与热部署)。

12-26 用户授权正式部署新内核，`/boot`、内核模块和 `uInitrd` 已同步；
首次启动修正了 bpfilter helper 的宿主编译器依赖，随后在设备上完成
60 帧 GE2D 字复制有界验收（临时模块，结束后恢复默认 NEON）：60/60
直写/直读，最低 Y/U/V PSNR 35.73/43.01/36.96 dB，MMC 错误与跟踪丢失
为零。完整 1080p 1.3× 和持续 CMA 余量仍待验收。见
[部署记录](validation-records.md#12-26-新内核正式部署与内核模块同步)。

12-14 v0.6.43 标签包在默认 NEON 上，首次切换与正式安装后各完成
320×240 H.264 硬解和硬转码 12/12。完整 YUV、PTS、GOP 和逐帧质量
通过，最低 Y/U/V PSNR 为 44.73/43.62/42.71 dB，MMC 错误与跟踪
丢失均为零。实际回退 v0.6.42 并完成两轮健康检查，再重新安装和完成
两轮最终健康，10:45:34 UTC 接受常驻部署。固件/state 和在役容器通过
核对，OpenList 沿用 v4.2.10-5。完整音频的软件链已通过 60 秒/1800 图
及八组矩阵；完整硬件共享音频、持续 CMA 和 1080p 1.3× 仍待验收。
12-26 内核升级见本节前段。
见[正式包验收](validation-records.md#v0643-正式发行包与热部署)。

12-13 `5c828f8` 的严格直接输入与硬件专用页分配回退，使用固定 60 秒
1080p H.264/AAC 输入的 13/60 帧前缀，通过完整画面、PTS、GOP 与音轨
核对。60 帧耗时 5.751 秒，包含启动与预检，不能推算完整应用吞吐。
同轮记录 20 次 MMC 命令错误，随后保留 containerd 的 18 个缓存差异页；
服务已恢复并完成两轮健康检查，异常机制仍未闭环。`e0fc4ac` 增加 SDHC
完成语义修复，主机回归及匹配配置内核构建通过；该内核已于 12-26 正式
部署。仍没有已验证的启动失败自动回退。完整 1800 帧、1.3×、持续 CMA
余量、实际 OpenList 链和最终发行包仍待验收。
见[本轮证据与阻塞](validation-records.md#12-13-7-共享前缀与-mmc-完成修复)。

12-09 正式安装 v0.6.37。共享 HLS 672 幅、源切换与停流重开 108 幅、
同尺寸 HEVC DPB 增长 24 幅均通过内容及时间戳核对，音轨独立验证。
411 笔 CMA 分配全部释放，四参考 H.264 1080p→720p 的 600 帧峰值为
47.15 MiB，实测会话相对 64 MiB 池容量余量为 16.85 MiB。安装后原版
FFmpeg 硬解与转码各 50/50、模块和文件读取、默认 NEON 及业务检查通过。
扩容失败修复的故障注入由主机和 ARMv7/QEMU 覆盖。
[v0.6.37 验收](validation-records.md#v0637-正式发行包与热部署)

12-10 HEVC 候选将 SOURCE_CHANGE 提前到旧 LAST 可见之前，保留最终 drain，
并修复初始协商的假 POLLERR。原版 GStreamer 1.24.2 的两类源切换各以
原始和共享编码输出通过 24/24 幅，共 96 幅；原版 FFmpeg 7.0.2 两类
硬解各 24/24，裁剪原点切换转码却因重复 DTS 只输出 1 幅，未通过。
真实扩容故障四点和缓存导出方 56 组 fence 已补有界实测，但高参考 HEVC
600 帧共享链的全局 CmaFree 最低仅 12 KiB，持续余量仍未验收。
试验后再次保存系统文件缓存/O_DIRECT 差异，暂停新硬件任务和发版部署；
在役保持 v0.6.37、默认 NEON。见[本轮结论](validation-records.md#12-10-hevc-标准客户端与共享缓冲复验)。

12-08 正式安装 v0.6.35。包内原版 FFmpeg 硬解和硬转码各 50/50，
硬解全平面散列与两路 PTS 均匹配参考，编码质量逐帧通过。
新共享 HLS 缩放入口以正式包验证 H.264 和 HEVC 各 36 幅，PTS、画质和音轨通过。
同字节模块在 `09fb5f2` 完成 CPB 码控、WMV3 长流和连续 CAPTURE 共享链复验。
其中 1080p 共享编码 60 幅使用 GE2D 与编码器直接 DMA，CPU 输入复制为零。
720p→1080p 的 120 幅重配与 HEVC 的 24 幅取消重开均核对 PTS 和旧导出。
共享缩放时 CMA 曾采样到零，完整应用 1.3× 和持续余量继续开放。
[发行包验收](validation-records.md#v0635-正式发行包与热部署) · [09fb5f2 扩展实测](validation-records.md#12-08-09fb5f2-正式部署与实机复验)

v0.6.46 之前生产默认使用 NEON 转换，GE2D 关闭。历史包临时启用后，
[v0.6.33 正式包](validation-records.md#v0633-正式发行包与热部署)通过 40 幅
格式/裁剪、16 幅 GE2D→编码器共享面、12 幅标准 GStreamer 链和 132 幅
decoder 缩放的完整内容、PTS 与旧导出检查。`09fb5f2` 补齐真实预留 fence、
动态源切换、隔离期错误传播和重载恢复。完整应用 1.3× 与持续 CMA 余量仍是
扩大持续负载的验收条件，containerd/工具异常的根因继续由 #34 跟踪。

共享面和 decoder 缩放自 11-26 起分步验收，依次见
[main `20220a8` 部署](validation-records.md#11-26-main-20220a8-部署验收)、
[GE2D→编码器交接](validation-records.md#11-26-ge2d-到编码器共享-dma-buf-交接)、
[缩放后共享编码](validation-records.md#11-26-ge2d-缩放后共享编码输入)、
[接入 decoder](validation-records.md#11-26-真实解码缩放与共享编码交接)和
[滤波首样本修复](validation-records.md#11-26-ge2d-滤波首样本重复修复)。
这些记录保留各自二进制的帧数与失败范围，不作为当前包的结论。

v0.6.33 之后的下列改动已包含在 v0.6.34 中。原始临时验收记录
保留各自模块身份，当前包复验见上述记录。GE2D 混合目的面改为双向 DMA 映射，见
[双向 DMA 记录](validation-records.md#12-05-ge2d-混合目的面的双向-dma)。
GE2D 导入缓冲在硬件访问后调用 finish，真实预留 fence 56 组通过；实机导出方
为非缓存映射，缓存配对只由主机检查覆盖。编码器新增默认关闭的
`input_contiguous` 参数，`VIDIOC_REQBUFS` 缓冲 32 幅直读，可见尺寸的
`VIDIOC_CREATE_BUFS` 缓冲 16 幅走复制，见
[连续输入记录](validation-records.md#12-05-ge2d-导入完成同步与编码连续输入)。
超出显式预算的 H.264 P 帧以更高 QP 重试一次，见
[P 帧重试记录](validation-records.md#12-06-h264-p-帧峰值预算重试)。

## 驱动能力

| 功能 | 实现与已验收范围 | 边界 |
| --- | --- | --- |
| H.264 解码 | 重启后H.264 50/50、1080p 300/300完整帧哈希复验；切换400/400精确一致 | 上述切换有界结果按原二进制记录；已补旧序列LAST，各正式包复验原版 FFmpeg 硬解 50/50。历史随机短输出未闭环。 |
| HEVC 解码 | Main 8-bit；11-25 NEON 正式包14组250/250全像素精确与2-slice 640×384 20/20精确一致，含small/crop/1080p、DPB16、CRA、开放GOP、裁剪切换、tiles、自然EOS、慢消费和两槽DPB1；典型1080p池节省6 MiB CMA；另增 #15 tiles 独立 slice 组合 6 组 56/56 零误差及 **HM 多 dependent slice + tiles 混合**全平面逐帧 SHA256 精确一致（非均匀 `2×2` B帧 `640×384` `12/12`、非 CTU 裁剪 `854×480` `12/12`、非均匀 `3×2` `720p` `12/12`、`CAPTURE_BUFFERS=4` 回压 `12/12`、双顺序 `STREAMOFF`+重开 `12/12` 及 `720p→854×480` 动态切换 `24/24`） | 原60/60尺寸切换与三段EOS30/30按其二进制记录；首slice `dependent_slice_segment_flag=1` 拒绝仅主机回归，Main10及长期参考未支持，满预算1080p并发未保证；#15 已满足关闭条件。v0.6.30 起 workspace 在硬件隔离、掉电和关钟后才释放。 |
| H.263 解码 | baseline/PLUS、UFEP续帧与自定义尺寸已部署；首次小尺寸协商缺陷及首行 `GN=0` 异常拒绝已验证，4CIF 12帧平均PSNR 66.50 dB、PLUS 164×100 3帧平均PSNR 65.16 dB | VOP收尾修正已正式部署；720p no-slice 15/15、`1280×720`（`min_Y_PSNR 74.79 dB`、`CAPTURE_BUFFERS=4` 回压 12/12 与 `STREAMOFF` 重开 12/12）、`1920×1080`（10/10、`min_Y_PSNR 79.34 dB`）、固件缺失（`ENOENT`）/损坏（`EINVAL`）/恢复与官方 FFmpeg 7.0.2 `h263_v4l2m2m` 实测通过；Slice Structured（含默认 `ffmpeg h263p` 多线程输出）仍明确拒绝，可选工具拒绝及容量限制见[追平记录](codec-parity.md)。 |
| 显示元数据 | 只读selection/CROPCAP与MPEG-4/VC-1/H.263像素比例已随包部署 | 主机真实函数通过，H.263 baseline的CROPCAP为11/12、PLUS为1/1，HEVC854×480的coded864×480与可见selection已实测；原版FFmpeg非方形像素查询有[方向边界](codec-parity.md#显示区域与像素比例)。 |
| WMV3 解码 | Annex L/RCV 在 v0.6.22 实测 `320×240` `5/5`，含 PTS、LAST/EOS 及双顺序停流重开；已按 B/参考尾帧类型匹配独立时间戳。v0.6.27 起以 I 画面结尾时按序交付两个参考槽，离线改写后的 `niceday` 480 包输入交付 480/480，散列与 PTS 逐帧一致。离线改写早期 TTBLK 语法后，`640×384` Halo 2 Main `70/70` 逐字节一致 | 早期语法原流已通过原生转换的四条长流共 1,960 幅签名/PTS 与短片全平面检查，另有 480 幅原始流及停流重开验收；Complex 档次拒绝；官方 FFmpeg 7.0.2 无 WMV3 M2M 映射。 |
| MPEG-1/2 解码 | 320×240 progressive 的 B、I/P、单 I、慢消费及双顺序取消重播共 783/783，全部 Y/U/V、顺序、PTS、LAST/EOS 通过，最大局部亮度 MAD 0.473。修复完整尾帧偏移与邮箱确认，人工 B 排空头不交付为图像 | v0.6.27 正式包直接复验 MPEG-1 30/30、MPEG-2 150/150，官方 FFmpeg 使用 MPEG-TS 输入的逐帧 PTS 和内容通过；交错场、其他尺寸与长期压力仍待覆盖。见[发行包验收](validation-records.md#v0627-正式发行包与热部署)。 |
| MPEG-4、VC-1 advanced | 固件协议、帧池和 drain 已随 v0.5.0 起的正式包部署。`amvdec_flush_lmem_tail()` 在 `MC_STATUS0`/`MCW_DBLK_WRRSP_CNT` 写回空闲后读取 LMEM 交付尾帧，`DEC_CMD_START` 清理 `last_buffer_dequeued` 并重启传统解码器，drain 耗时降至 `0.18–0.21 s`。v0.6.9 修正 MPEG-4 B-VOP 视频包标记，13 组前后向码长各 30/30；v0.6.10 起全 I 流 EOS 交付两个待交付参考槽，历史 90 VOP 原件与 50 VOP I/P 流全数交付。VC-1 Advanced 按输入交付 skipped P-picture 显示事件，`SA00040`/`SA00050` 完整 `15/15`、`30/30`，176×144 精确协商，720×480 隔行 30/30 与 1080i 13/13 通过；单缓冲回压、双顺序取消+重开和并发 STOP/STREAMOFF 通过 | 均为短样片有界检查；pan-scan、长期压力与 MPEG-4 旧变体（[#29](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/29)）未验收。见 [B-VOP 修正](validation-records.md#11-30-mpeg-4-b-vop-视频包标记修正)、[全 I 尾帧](validation-records.md#11-30-mpeg-4-全-i-帧的待交付参考槽)、[VC-1 隔行](validation-records.md#11-29-vc-1-advanced-隔行与场序)和[完整显示事件](validation-records.md#11-28-完整显示事件与命令停机验收)。 |
| DivX 3.11 解码 | `DIV3` 原始 I/P 包经有界 intra escape-2 规范化及驱动前缀封装，使用固定 `_311` 固件；536 幅内容、顺序、PTS、LAST/EOS 通过，两条合成流各 14/14，最大局部亮度 MAD 0.27。截断流后新会话连续三轮各 50/50 | 修复已随 v0.6.27 部署，正式包直接复验 14/14；官方 FFmpeg 无 MSMPEG4 M2M 映射，所有旧变体及损坏模式未穷尽。见[修复验收](validation-records.md#12-03-divx-系数与断流恢复修复)。 |
| MJPEG 解码 | SOF0的归一化4:2:0/4:2:2/4:4:4，十组三图共30/30顺序/全平面质量通过，含小尺寸、854×480与1080p；修正色度stride及unity滤波 | 仅8-bit三分量交错scan，尺寸需匹配协商。SOF1、渐进、灰度及重复采样因子布局明确拒绝；色度降采样不与软件逐字节相同。 |
| JPEG 图片解码 | 基于 `meson8b_jpeg.bin`、`PSCALE` 与 `V4L2_CID_ROTATE` 实现 `V4L2_PIX_FMT_JPEG`；实机通过 9 组测试（`4:2:0`/`4:2:2`/`4:4:4`/灰度、`rot90/180/270`、`1280×720` 及 `1280×720→640×360` 缩放），补齐 `SOF2` 拒绝（`frames=0`）、`640×480`（`Y_PSNR 66.16 dB`）、`STREAMOFF`+重开 1/1 与 `JPEG->H264` 60/60，主机校验 1295 字微码一致 | 仅支持 8-bit SOF0 基线图片（灰度与标准 `4:2:0`/`4:2:2`(`21/11/11`)/`4:4:4`）；S805 PSCALE 写 32B 对齐色度跨距经暂存 `swab64` 解包输出；v0.5.0 起随正式包部署，v0.6.27 起 YUV420M 的 U/V 平面报告相同容量；SOF1/渐进JPEG拒绝，官方 FFmpeg 7.0.2 无 `jpeg_v4l2m2m` 解码包装。 |
| H.264 编码 | Baseline/Level 4.0；重启后11种输入布局、1080p10帧、SAR 17:13的12帧及GOP/强制IDR/多slice/重开/VBR/峰值CPB完整软解/YUV通过；标准QP/VBR/GOP/SPS/VUI接口 | 短样片不代表所有尺寸/质量；BGR24拒绝；无Main/High/CABAC/B帧编码（厂商 `encoder.c` 未用 `B_Slice`），单AU上限1 MiB。历史 FULL 路径低目标饱和验证：`640×360 @ 500k` 达 `1232 kbps`（`qp=32` 饱和 `57/60`），`1080p @ 1000k` 达 `11.41 Mbps`（`qp=32` 饱和 `28/30`）。适用 NV12M 的 SW_MIX 已随 v0.6.39 验收：320×240 静态 300k、640×360 运动 500k 分别达 296.9/470.6 kbps；不保证任意内容或 1080p 低目标，无严格 CBR。 |
| JPEG 编码 | 质量85、1080p五帧跳过REF0/REF1/ANALYSIS CMA并完成软解/PSNR（平均30.73 dB） | 本轮不继承历史900张1080p检查；原版FFmpeg无本项目JPEG M2M包装，使用直接客户端。 |
| 输入 DMA / 输出转换 | 连续单平面/双平面 NV12M/NV21M DMA-BUF 编码输入直读及非连续 `lima` 回退、可选 `input_contiguous=1` 原始 MMAP 编码输入直读（H.264/JPEG 32 幅及 60 秒应用 1800 幅，复制 0）、解码导入 DMA-BUF 栅栏等待与稳态零 CPU padding 复用均已实测；显式 GE2D `CREATE_BUFS`/`PREPARE_BUF`、停流重开清零缩放、多 RGB/YUV 布局、3 平面 4:2:0（`YUV420`/`YUV420M`/`YVU420`/`YVU420M`）三遍 CAPTURE、`UYVY` 仅 OUTPUT（实机已证实 S805 `DST1` 写出 `[0x00, Cr]`）、BT.601/709 矩阵、导入缓冲 fence 等待（真实预留 fence 56 组；硬件结束后的缓存完成仅主机检查覆盖，实机导出方为非缓存映射）、翻转/旋转（0/90/180/270）、`ABGR32/RGBA32/ARGB32`、`BLEND_CONST`/`BLEND_OVER`（含 `SRC2` 反向及 `90/270` 两遍中转）、多遍单次复位及缓存 `capture_stage` 通过 | 显式 GE2D 600幅原生、60 帧 1080p DMA-BUF A/B 稳态提速约 8.6%（`20.42 ms/frame`）、`1080p->720p` 60/60 缩小、`1080p->720p` DRM dumb(4) `vdec->venc` 60/60（`wall=6342 ms`, `direct=60`, `copy_ns=0`）、9/9 纹理 alpha 混合（`max_err <= 1`）、16 组 3 平面 4:2:0 与 10 组 `RGB`/`UYVY -> YUV` 有界实机校验与单队列取消实测全通过；GE2D 单条命令强制超时后返回 `-ETIMEDOUT`，隔离期间 STREAMON 返回 `EIO`，重载后自检与 5 幅复制通过；decoder 链内超时和隔离期均逐幅返回零载荷错误，保留 PTS 和 LAST/EOS，重载后 6/6 幅匹配参考。1080p 完整应用、持续 CMA 和生产启用条件继续验收。 |
| 会话与内存 | 两路720p与两路1080p各12帧完整软解/YUV通过；两路1080p实测最低CMA约5.1 MiB | 短时两路通过不保证任意并发或总吞吐；第二decoder STREAMON仍为EBUSY；官方 FFmpeg 7.0.2 `1080p` 300/300 转码（`-num_capture_buffers 24 -num_output_buffers 4`）约 `11.667 s`（`0.857×`），未达 `1.3×` 目标。 |
| 加载与回滚 | 当前包安装时enabled/active、切换内容通过，诊断后恢复命令成功；旧安装外部校验备份 | 用户重启后旧包自动加载通过；最新Tailnet故障时本地网页正常。新包冷启动/异常重启、整包降级及长期稳定性未验收。 |

[验证记录](validation-records.md)按主题保留实测版本、方法、结果和失败边界。
2027-01-02 原 CTU16 三 slice、320×192 的 12 帧样片与官方 HM-16.24
参考解码逐字节一致；先前的 FFmpeg 软件参考差异被误判为驱动缺陷。
范围与方法见[CTU16 官方参考复核](validation-records.md#2027-01-02-ctu16-与官方参考解码器复核)。
[重启后验收](validation-records.md#11-25-重启后格式修正与-ge2d-验收)与最新
[MJPEG记录](validation-records.md#11-25-mjpeg-滤波与输入边界)保留各自二进制的内容与失败范围；不把成功退出当完整验收。
原始附件按[仓库规则](repository-policy.md)独立归档，不随源码仓库提交。

## 码率和官方 FFmpeg

以官方未修改 FFmpeg 为兼容目标，标准 `-b:v`、QP、GOP、帧率可用。
普通 FULL 路径在过低目标时会饱和于已验证的 QP32 附近。适用的 NV12M
小尺寸 SW_MIX 路径已在 v0.6.39 完成低码率有界内容验收：320×240 静态
300 kbps 和 640×360 运动 500 kbps 分别测得 296.9/470.6 kbps；这不保证
任意复杂度或 1080p 可达，也不是严格 CBR。
直接 V4L2 客户端可成组启用标准峰值/CPB 控件，超预算 IDR/P 以更高 QP 重试一次，仍超出则失败而不发布；
官方包装未转发这两个控件。该设计不是严格 CBR、HRD 或网络限速。
见[码控](rate-control.md)及[FFmpeg 用法](ffmpeg-compatibility.md)。
短 GOP 的 IDR 与 P 帧共享媒体时间预算。320×240 静态片、GOP 2、500 kbps
目标在 12 帧内从 1617 降至 510 kbps，属于此前 FULL 路径；随后 SW_MIX
的 300 kbps 静态对照已达 296.9 kbps。分别见
[SW_MIX 当前范围](validation-records.md#12-11-sw_mix-低码率验收)和
[实机全平面与码量记录](validation-records.md#12-11-h264-混合-gop-媒体时间预算)。
SPS/VUI已包含裁剪、已知色彩和协商帧周期；历史30、30000/1001、24 fps MP4
检查通过，本轮SAR 17:13硬编12帧完整检查通过。官方包装不转发所有颜色字段，未知信息保持未指定；显式颜色标签可
在实际 colorspace 转换后使用标准 `h264_metadata`，不能仅改标签冒充转换。

## OpenList fork 能力

本项目负责驱动，应用代码位于独立的
[OpenList fork](https://github.com/YoungSx/OpenList/tree/feat/transcode-v4l2m2m)
和[前端 fork](https://github.com/YoungSx/OpenList-Frontend/tree/feat/transcode-v4l2m2m)。

- 通过标准 V4L2 格式/尺寸与 FFmpeg 包装器能力交集选择硬件；不写死芯片或设备编号。
- 本地/独立 worker 复用 HLS 参数与单任务硬件调度；跳转取消旧任务后再启动，预取不抢占当前段。
- 保留分数帧率和跳转时间线，按实际音视频切片码量/时长报告带宽。
- 默认 `warn` 发送平均目标并提示超出；`downscale` 在峰值/缓冲留空时用短探测选定尺寸，不能预测未来峰值；显式无法兑现的预算清晰拒绝。
- 前端显示准备/错误/状态并正确释放 HLS 实例；实际浏览器有界播放、前后跳转及取消通过，取消释放硬件约 0.242 s。

早期验收镜像为 `openlist-onecloud:v4.2.10-1`，FFmpeg/ffprobe 与固定官方底座
逐字节相同。自动回归覆盖 HLS 跨分块视频时序、跳转、取消、重开和 Chromium
播放实例切换。WanOS 隔离实例使用在役驱动完整交付 282/282 帧。
该早期镜像的分块交界 AAC 时序和 1080p 1.3× 属于当时的开放项。最新固定样片结果见页首。
见[部署快照](rollout-status.md)与[镜像验收](validation-records.md#11-29-openlist-自动构建与-wanos-验收)。
容器设备映射授予宿主设备访问权，不会因应用支持 V4L2 而自动取消。

## 可靠性与当前开放项

两轮 LAN/Tailnet 同时失联必须分开：第一轮高置信度指向旧255 MHz选频路径
重调以太网共享 MPLL2，本机当时仍运行；当前固定父钟保护避免该路径。
第二轮使用保护路径，但 journal 尾部缺失，根因未定。
[调查](validation-records.md#失联与故障保存)保留证据强度与缺口。
生产持续负载实验暂停，不通过盲目重跑来证明稳定。

11-23 又发现 SSD 容量耗尽、Arcane agent 无法重启；已校验清理约1.53 GiB
重复归档并恢复 agent，剩余普通可用空间约426 MiB。这是独立的当前故障，
不能倒推为两次历史离线的根因。已部署限时被动观测，见
[容量与采集](validation-records.md#失联与故障保存)。

优先级与后续验收门槛统一见[路线图](../ROADMAP.md)。编译通过、设备节点出现、
成功退出或有限轮次无失败，都不能替代完整帧数/内容或长期稳定性。

## 研究线和不承诺的能力

Linux 7.3.4 的27个研究补丁已包含独立帧池、既有解码格式、syscon/genpd、
固定父钟与 IRQ/EOS/DMA 保护；内核、模块、DT/binding 检查通过，**未实机启动**。
另一板型、另一内核、跨板与研究静态 DT 均无运行验收。

没有发现适用于 S805 的 HEVC 编码实现；AVS无当前标准接口实现/验收承诺。
多编码会话已有两路720p/1080p的有界内容验收，见[厂商能力追平](codec-parity.md)和
[编码硬件依据](encoding-feasibility.md)。
AVS 的主线 UAPI/官方 FFmpeg 格式映射缺口已按固定提交重新核对；没有
复用其他 codec FOURCC，仍不提供 AVS 解码入口。

11-23[能力复核](capability-recheck.md)纠正了若干历史否定结论：H.263/AVS
微码、WMV3、HEVC tiles、多编码实例和 GE2D 均有厂商源码依据，属于继续
移植/集成的候选。HEVC tiles、WMV3、baseline/PLUS H.263已有当前源码实现，GE2D有独立验证
入口；tiles、H.263 与 WMV3 已完成当前声明范围的实机验收；GE2D 已按会话自动启用，完整性能与更广持续余量仍缺，不能宣称已追平原厂能力。

此前用户选择 P0，扩展实现暂停并登记独立 TODO issues。当前按新选择恢复
性能/GE2D、HEVC tiles 与格式能力开发；独立GE2D及decoder显式接入已有
有界内容验收，默认部署和解码输出路径仍不启用它，见[性能指南](performance.md)。
[11-23 P0 离线开发](validation-records.md#11-23-p0-部署)修复 HEVC
关闭重新排工作、编码微码 DMA 和 SPS/PPS 长度边界，主机/5.15.79 ARM
构建通过；随后按用户要求部署并完成有界硬件验收，见
[部署记录](validation-records.md#11-23-p0-部署)。新冷启动/长期稳定性
未验收，历史失联和少帧的因果关系未闭环。


## 编码硬件等待与稳态供帧

[编码追踪分析器](../scripts/analyze-encoder-trace.py) 分开统计 IDR/P 命令至
IRQ、等待返回、缓冲供给和 M2M 派发。对已确认逐帧保序、无丢弃或重编码的
单路共享链，可用 `--join-capture --warmup-frames 30` 联合分析
`pool_capture`、`pool_capture_done` 与两个编码事件。完整采集和限制见
[性能指南](performance.md#编码器命令与供帧追踪)。

联合报告只把上一帧交还后尚未完成的 CAPTURE 选择、转换和源入队计入空闲，
另计等待编码 CAPTURE 和就绪后的派发；五项之和等于交还至下次派发的时间。
完整转换或转换完成至入队的耗时可能与编码重叠，不能直接当作空闲或相加
当墙钟。默认排除前 30 幅启动期，并继续单列稳态 IDR/P 硬件等待。
追踪计数与边界一致不替代像素、PCM、PTS、尾帧及持续余量验收。

## 固定共享池历史候选与当前阻塞

main `19a1aa1` 提供固定连续 CAPTURE 池和共享 HLS 入口，228 项主机检查、
ARM 双构建和 CI 通过。1080p 共享短链 60/60 幅质量通过，完整链交付
1800 幅且复制为零，但 ffprobe SIGABRT、系统缓存读取差异及重启后根
分区只读使整体验收未通过。当时正式包为 v0.6.33，后续已推进至 v0.6.37，详见[候选与恢复记录](validation-records.md#12-06-固定连续-capture-共享池候选)。


## 主机错误处理增量

恢复入口先卸载候选并停止服务，再核验完整安装包。解码器 GE2D 硬件调用
失败直接返回 CAPTURE 错误。229 项主机检查及两个旧行为故障注入检出，
对应[主机修复记录](validation-records.md#12-06-恢复顺序与-ge2d-错误传播主机修复)。
真实错误可见性与 DMA 稳定性继续由 #31/#34 验收。

## 只读页面交叉取证

先运行 [compare-file-reads.py](../scripts/compare-file-reads.py) 保存完整文件
差异，再用 [read-page.c](../tests/read-page.c) 对已知范围交叉读取。
不驱逐缓存，输入只读；分别保存 mmap 单字节、mmap memcpy、对齐与非对齐
pread、O_DIRECT 及前后复读。每路原始文件权限 0600，范围最多 16 页，
差异/短读/文件身份变化返回失败。FNV 仅为现场标识，取回后须核对 SHA-256
及原始字节。pagemap 记录前后 PFN；非特权环境可能屏蔽 PFN 为零。

```sh
arm-linux-gnueabihf-gcc-11 -O2 -Wall -Wextra -Werror -static \
  -mcpu=cortex-a5 tests/read-page.c -o build/read-page
# 目标机：偏移/长度按 4096 对齐，CPU 必须存在，输出目录尚不存在。
./read-page /usr/bin/example 0x10000 8192 0 /run/new-page-report
```

保存第一份完整差异后才进行这些交叉读取。页面可能因正常回收或迁移而
变化，复读一致不解释原来的异常。输入权限与证据目录权限仍由操作者负责；
这个客户端不连接设备、不加载模块或触发编解码负载。

如果现场保存了同一时钟下的 `mmc_request_start` 与 `mmc_request_done`，
在主机用 [mmc-read-trace.py](../scripts/mmc-read-trace.py) 配对并提取请求错误。
`--sector-range START COUNT` 接收以 512 字节为单位的设备绝对扇区范围，
需要先确认卡使用扇区寻址，并将文件 extent 加上分区起始扇区。
起始事件丢失或指针有歧义时，输出保留原错误，扇区范围留空。
未完成请求的指针被复用后，本次 trace 不再为该指针提供扇区归属。
长窗口的环形缓冲可能覆盖部分 CPU 的记录。复核对照读取时，应以探针
时刻截取完整起止事件，并核对请求范围与程序的文件偏移。

## Rust 共享启动器的验证范围

v0.6.62 的流式启动器和 OpenList 独立文件校验已迁移到 Rust。ARMv7
实机完成 HEVC 直通、缩放以及带 AAC 的 HLS 集成测试，H.264 输入另有
主机验证。旧镜像与新版启动器不能混用，更新与回退时需匹配后端和运行包。
见[调用方式](usage.md)和[实测记录](validation-records.md#2027-01-01-rust-共享启动器与-openlist-对接)。
