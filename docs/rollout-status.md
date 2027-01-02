# 生产部署快照 / Deployment snapshot

**当前启动内核**：`3dcebec` 构建的 `5.15.79-meson`（含
`baseline/0002-onecloud-sdhc-completion.patch` 的 SDHC 完成修复），
12-26 正式写入 `/boot` 并重启，当次 boot ID
`9e78fb94-eac2-490f-8b84-2af6d6f80ea5`。内核模块同步重装，
`/boot/uInitrd` 以同一构建的启动模块重建。原内核 `/boot` 文件与模块
归档在设备外置盘备份。首次启动修正了 bpfilter helper 的宿主编译器依赖；
详见[部署记录](validation-records.md#12-26-新内核正式部署与内核模块同步)。

**当前在役 v0.6.65**（源 `055f9af04b40ffc4521a136089289256e5fa49e8`）。
2027-01-02 15:30:56 UTC 接受热部署，运行包 SHA-256 为
`ec2f380f18d29898f83e9296ee6caab2771d17202d045ab988353f405062ff46`。
main 与标签 CI 全部通过，两份运行包和源码包逐字节一致。只有编码器
模块改变；解码器、GE2D、runtime、Rust 启动器与工具均延用 v0.6.64
二进制。已有 tiled FULL 参考面的 Y、UV 分别尝试普通连续页，失败
回退 coherent，保持参考数量、布局、清零和停机释放时序。

发行二进制的直通、缩放、顶部裁剪回退共 504 帧通过。安装后真实 HLS
四轮共 42 段、2520 帧的画质、PTS、音频样本和尾音通过。8 秒原尺寸为
7.938 s，两轮缩至 720p 为 6.174、6.112 s，60 秒原尺寸为 32.711 s。
首次短片原尺寸参考面回退 CMA，另三轮没有参考面 CMA 申请；全局
空闲 CMA 最低仍为零。短片尚未稳定达到 1.3×，保持保守准入预算。
普通 FFmpeg 检查通过，五项服务与 HTTP 正常，引用和帧池归零。
OpenList 容器身份、镜像与启动时间不变，测试设置和挂载已恢复，未见
新增存储错误。未重启或改动启动文件、固件内容及硬件时钟频率；
独立回退定时器已停止，保留 v0.6.64 整包和设备外回退快照。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.65) ·
[正式包验收](validation-records.md#v0665-编码器参考面普通页正式包验收部署)

**此前在役 v0.6.64**（源 `be7ca7ed1de847d0ca142af9273d810df012fee2`）。
2027-01-02 11:07:19 UTC 确认热部署，运行包 SHA-256 为
`44c15e6c3b1be131362ee5b80e5462e1dcd4d66ca68cbead3ed09a4135fc1d20`。
main 与标签的 CI 全部通过，两份运行包和源码包均逐字节一致。
采用 HEVC 输入扫描和 S805 紧凑工作区，单工作区从 1472 降至
896 KiB。CTU16 的原缺陷判断是软件参考误报，发行模块安装前后
各 90 帧 CTU16 与官方 HM-16.24 精确一致。

真实 HLS 四轮共 42 段、2520 帧，画质、相对 PTS、音频与尾音通过。
8 秒直通为 8.058 s，两轮缩放为 6.537、6.583 s，60 秒直通为
34.690 s。普通 FFmpeg 检查和安装后 188 帧解码矩阵通过。
OpenList 容器、镜像、启动时间、FFmpeg 和 GStreamer 保持原样。
测试设置与挂载恢复，模块引用和帧池归零，五项服务与 HTTP 正常，
无新增存储错误。未重启或修改固件、时钟频率；回退计时器已停止，
保留 v0.6.63 整包回退。持续 CMA 余量与短片稳定 1.3× 仍未证明。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.64) ·
[正式包验收](validation-records.md#v0664-hevc-扫描工作区与-ctu16-验收部署)

**此前在役 v0.6.63**（源 `0bf7a4df7cab7a4175cb5bbd4ff375586b18570c`）。
2027-01-02 05:38:30 UTC 接受热部署，运行包 SHA-256 为
`9de15eab79f1616e3be313327f1892524f71bf175810205de32c152ec8e150f6`。
main 与标签工作流全部通过，两份运行包和源码包逐字节一致。只有
GE2D 模块改变，Rust 启动器、编解码模块、OpenList 容器和官方
FFmpeg 保持此前版本。

正式包试运行的直通、缩放和顶部裁剪回退共 504 帧通过。安装后真实
HLS 四轮共 42 段、2520 帧，画面、相对 PTS、音频样本和尾部通过。
8 秒缩至 720p 两轮为 6.497、6.260 s，60 秒直通为 34.163 s。
8 秒直通为 9.085 s。短片尚未稳定达到 1.3×，全局空闲 CMA 最低为零。
五项服务与 HTTP 正常，测试挂载及规则恢复，帧池和引用归零，
未见新增 MMC 错误。没有重启或修改启动文件，保留 v0.6.62 整包回退，
独立回退计时器已停止。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.63) ·
[正式包验收](validation-records.md#v0663-ge2d-亮度成对缩放正式包部署)

**此前在役 v0.6.62**（源 `f7d6dd8d212c18dec72124210e4b0e767d95ac57`）。
2027-01-01 17:18:33 UTC 接受热部署。运行包 SHA-256 为
`fba34fd8a0152e7f442899626fdba22879f5d35868f0ecd938b6084296c062cd`。
配套 OpenList 为 `onecloud-v4.2.10-5`，后端
`592da8e7512c2aa25d92f334f3f1803a313ea8c4`，镜像 ID 为
`sha256:ec5da5c4b4302dadd95a63c0bb99571e3b0027f0743fce232f0f646739b83450`。
共享转码和独立源文件校验均使用 Rust，安装管理仍使用 Python。

镜像与运行包已一起切换，容器重建期间短暂拒绝连接。五项服务与两处
HTTP 恢复，验收规则和挂载均已撤销。自动转码仍排除 MP4，输出上限
1920×1080。未改启动文件或固件，未重启。保留 v0.6.61 运行包、旧镜像
和原容器配置，回退时须一起恢复。独立回滚计时器已停止。
[驱动发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.62) ·
[OpenList 发行版](https://github.com/YoungSx/OpenList/releases/tag/onecloud-v4.2.10-5) ·
[实机结果](validation-records.md#v0662-rust-启动器与-openlist-联合部署)

**此前在役 v0.6.61**（源 `119f5c08536c9c058b79a312cf4ffd642bca3774`）。
2027-01-01 05:51:27 UTC 接受热部署，运行包 SHA-256 为
`5d6d8645d7ce076b54b3a37fb1a3093ec29b5c181242733824c505b8c4a6b6d8`。1080p HEVC 分块直通
每路少用 6.5 MiB。持续持有 8 MiB DRM 缓冲时，OpenList 取回 8 秒
HEVC/AAC 样片的耗时中位数为 7.249 s（1.104×），60 秒样片单次为
34.860 s（1.721×）。两种片长均通过逐帧画面、相对 PTS 和音频检查。
短片尚未达到 1.3×。全局 `CmaFree` 最低为零，未验证多路或长期余量。

OpenList 用原镜像重建，启动期间短暂拒绝连接。服务复检 HTTP 200，
原规则及挂载恢复，自动转码仍排除 MP4，输出为 1920×1080。系统未重启，
启动文件、内核、固件、时钟和 CMA 配置未改。根分区可写，ext4 错误为零，
帧池和引用归零，恢复定时器已停止，保留 v0.6.60 整包回退。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.61) ·
[正式包验收](validation-records.md#v0661-短片启动与-hevc-帧池)

**此前在役 v0.6.60**（源 `8f3ca0a9a0c71cd2f024096439f6eff19f0ef707`）。
12-31 21:16:05 UTC 接受热部署，运行包 SHA-256 为
`fecc4ec6c2e1c780c6265508305c84048b3bbb4d0ba032314a6ad9da0b18a4ed`。
1080p HEVC 直通在两端均支持时使用 64×32 分块。OpenList 安装后取回
60 秒 HEVC/AAC 样片的 1800 帧及 30 段用了 `33.785 s`（`1.776×`），
8 秒样片 240 帧及 4 段用了 `7.920 s`（`1.010×`）。两轮画面、
相对 PTS、PCM 和尾部通过。短片仍未达到 1.3×，全局 `CmaFree` 采样
最低为零，尚未证明持续余量或长稳。

OpenList 用原镜像重建以刷新脚本挂载，启动时短暂拒绝连接。复检业务
HTTP 200，原规则及挂载已恢复，输出为 1920×1080，自动转码仍排除 MP4。
系统未重启，内核、启动文件、固件、时钟和 CMA 配置未改。根分区 RW、
ext4 错误为零、引用与帧池归零，恢复定时器已停止，保留 v0.6.59 回退包。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.60) ·
[正式包验收](validation-records.md#v0660-hevc-共享帧分块与热部署)

**此前在役 v0.6.59**（源 `0c521f530026a9d6fa55ce84d379f6f81bb5ac43`）。
12-31 19:32:31 UTC 接受热部署，运行包 SHA-256 为
`66adc4baa1bd17d895a93ab3add2f39d02b24b2fb4b0691930fd3d86b42a0bfd`。
在 `auto-be64` 共享会话中，符合条件的 1080p HEVC Main 8-bit 可将
解码帧直接交给 H.264 编码器，包括 1088 编码行仅裁掉底部八行的输入。
OpenList 验收交付 240 帧、4 个 HLS 分片及 `ENDLIST`，GE2D 与 CPU
帧复制为零，画质、PTS 和 AAC 音轨通过。安装后单次耗时 `8.328 s`
（8 秒媒体），全局 `CmaFree` 最低为零，未证明持续实时或长期余量。

为刷新挂载脚本，以相同镜像重建 OpenList，启动期间出现短暂连接拒绝。
测试用挂载和设置均已恢复，输出保留 1920×1080，自动转码仍排除 MP4。
复检时业务 HTTP 200、帧池与引用归零、根分区 RW、ext4 错误为零。
恢复定时器已停止，保留已校验的 v0.6.58 回退包。此次热部署未重启，
未改内核、启动文件、固件、时钟或 CMA 配置。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.59) ·
[正式包验收](validation-records.md#v0659-hevc-1080p-直通正式包与热部署)

**此前在役 v0.6.58**（源 `7a4ebf722593bb19ec619d41d335c0f32531603b`）。
12-31 17:59:00 UTC 接受热部署。在役运行包 SHA-256 为
`cc26bf6a4b7a646dc62d2431fbe5298ee2f6c107c205aba35bbe63c5b49643ba`。
固定 1280×720、无裁剪和缩放且通过 SPS/CMA 准入的 HEVC Main 8-bit MP4
可在 `auto-be64` 共享会话中将解码帧直接交给 H.264 编码器。正式包
OpenList 验收交付 240 帧、4 段及 `ENDLIST`，画面、PTS 和音频通过，
GE2D 和 CPU 帧复制为零。裁剪 1080p 走 GE2D，普通 FFmpeg 路径照常。

OpenList 为刷新脚本目录的挂载，以原镜像重建，启动后业务 HTTP 200。
测试用的 MP4 准入和源分辨率设置已恢复。生产规则排除 MP4、目标为
1920×1080，因此默认的自动转码策略不会选中本次 720p MP4 路径。
根分区 RW、ext4 错误为 0、帧池与引用归零、恢复定时器已停止，
保留已校验的 v0.6.57 回退包。此次热部署 boot ID
`1aab6aba-3561-4ac0-99eb-77199080f6d9` 未变，内核、启动文件、固件、
CMA 和时钟配置均未改。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.58) ·
[正式包验收](validation-records.md#v0658-hevc-直通正式包与热部署)

**此前在役 v0.6.57**（源 `25efc384caa56f02b04854fc2a52b504b5c27f4e`）。
12-31 14:48:03 UTC 接受热部署。main CI `52976314640` 和 tag Release `52978800893`
全通过，运行包及源码包分别与 main CI 产物逐字节一致。运行包 SHA-256 为
`74a7700b532a282649e70be282d2966afb0489eb282f8ca940f2903cc2c53fa4`。
严格直读的 1920×1080 H.264 FULL 会话使用 32×32 参考帧分块。输入、时钟、
码控和 `auto-be64` 模式保持不变，其他会话沿用原有布局。

正式包试运行与安装后的 OpenList 均交付 1800 帧和 30 个分片，分别用时
**35.378 s** 和 **35.169 s**（安装后 **1.706×** 实时）。
全程编码直读、零 GE2D 和 CPU 帧复制，完整视频 PTS 与 AAC PCM 核验通过。
普通 H.264/HEVC 解码、H.264 转码及 JPEG 编码通过。OpenList 容器保留，
内核、启动文件、固件、时钟和 CMA 配置未改。帧池与引用归零，
根分区为 RW、ext4 错误为 0、业务 HTTP 200，恢复定时器已停止。
保留上一版本回退包。持续 CMA 余量、长稳和独立启动失败恢复仍待验证。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.57) ·
[正式包验收](validation-records.md#v0657-参考帧分块正式包与热部署)

**此前在役 v0.6.56**（源 `bb9f7d35b4babb97b86767b84a9cbb2701dc9b6e`）。
12-31 01:52:59 UTC 接受热部署，运行包 SHA-256 为
`c8a765503d51a11275c890ea1d7b27752d00f3d24f92b645d05ea795db4fe28f`，
源码包 SHA-256 为
`6877456423b21dcd8186d91ebaeb27eb157f6a8faac428d70f289960fac6add6`。
main CI `52800984888`、tag Release `52804537473` 全通过，运行与源码归档
各自逐字节一致。

本版收口两轮纯驱动审计的 P0/P1 修复：JPEG 路径保持 `VENC_STREAM` coherent
（修复 `v0.6.55` 上 608 B 头部被 `DMA_FROM_DEVICE` invalidate 擦除 506–513 B
导致 FFmpeg 解码失败的回归，H.264 仍保留 cached `DMA_FROM_DEVICE`）；
在 `vdec_raw_be64_supported()`、`vdec_s_fmt()`、`amvdec_pool_deliver_locked()`
与 `shared-transcode.py` 上统一落实 H.264 + `.recycle` 门控与
`reference_width` 32 B 对齐校验（无论 `S_CTRL` 与 `S_FMT(OUTPUT)` 谁先调用）；
`venc_vb2_ops` 补齐 `.wait_prepare`/`.wait_finish`；`amvdec_shadow_alloc()`
通过 `split_page()` 归还尾部未用页（每 3 MiB 1080p 槽省 1 MiB）；移除
`vdec_stop_streaming_locked()` 中 `CAPTURE` 分支的冗余 `drain`；
`ge2d_wait_buffer`/`finish` 对 `meson_vdec` 导出的 `"meson8b-raw-be64"`
跳过无效 `vb2_dc` 缓存同步，`ge2d_wait_command()` 修正超时轮询与日志；
`runtime-device.py` 在严格清单校验中仅放行非软链 `scripts/__pycache__/*.pyc`。

在役验收全部通过：非阻塞与阻塞 JPEG 均输出合法 `8226 B` 并通过 FFmpeg 解码；
`scripts/__pycache__/*.pyc` 容错校验通过；HEVC 60f 正确走 `ge2d_capture`
（`ge2d_frames=60`、`direct_frames=60`）；H.264 1080p 60f/1800f 保持
`raw_be64` 零 GE2D 零拷贝（`ge2d_frames +0`、`direct_frames +1860`、
`copied_frames +0`），直调 `shared-transcode.py --stream-ts`（1800 帧）
为 **`31.965 s`**（**`56.31 fps`**、**`1.877×`**、`wait_s` `28.354 s`、
`idle_s` `0.122 s`、`work_s` `28.872 s`、`cap_ms` `119`）；1080p→720p GE2D
60f 通过（`ge2d_frames +60`）。收尾 `pool_bytes=0`、`pool_slots=0`、
`dmesg` 零异常、OpenList `HTTP 5245=200`。恢复定时器已停止，保留
`/opt/meson8b-vcodec/rollback-v0.6.55-from-v0.6.56`。本次未改 `/boot`、
内核、DT overlay 或 CMA。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.56) ·
[本次验收](validation-records.md#v0656-p0p1-审计修复与-pycache-清单容错)

**此前在役 v0.6.55**（源 `c4ce9813c82879fe1271d173949d8c100d181a5c`）。
12-30 12:30:43 UTC 接受热部署，运行包 SHA-256 为
`63736f8b56c19c2525d7a235031d49b757e27fbb47a80e7ffce223bddb877e11`，
源码包 SHA-256 为
`b8727f4d0eb0512d9ddc5a6165d27873d50ff30a0a11740b4324339179efc856`。
main CI `52742477033`、tag Release `52745288466` 全通过，运行与源码归档
各自逐字节一致（前序草稿标签 `v0.6.53`、`v0.6.54` 均在实机试运行阶段发现
准入问题后取消发布，未对外上线，由 `v0.6.55` 统一替代）。配套 OpenList
镜像保持 `local.0bf799d30bf8`，官方 FFmpeg 8.1.3 与库不变。

默认启用 `auto-be64` 自动加载模式（`capture_shared=1`、`capture_raw_be64=1`、
`h264_extra_buffers=3`、`input_raw_be64=1`），在未缩放、无旋转的共享转码路径
中由 `HIGHMEM` 解码参考池直接向 `HCODEC` 导出硬件 `BE64` NV12M DMA-BUF
（`ENDN 0..7`），跳过 `GE2D` 帧拷贝；按缓冲校验 `dma_buf->exp_name`
（`meson8b-raw-be64`，`.owner = THIS_MODULE`），`--size` 降采样、旋转、
HEVC 或普通 `h264_v4l2m2m` 自动回退 `ge2d_capture` / 默认字节序。同时引入
`VENC_STREAM` noncoherent 缓存分配（带 coherent 回退）、移除冗余编码 MMIO
写入、在 `vdec_hevc_start()` 补齐时钟守卫、将流式 FIFO `stdout` 扩至
`512 KiB`，并在 `scripts/cma-budget.py` 与 `scripts/shared-transcode.py`
中按实际未分配的 `CAPTURE` 槽记账及归一化等同源分辨率的 `--size WxH` 参数
（兼容 OpenList 等总是传递 `--size` 的调用方）。

试运行及正式安装的 60/1800 帧、30 段全程 **零 GE2D（`ge2d_frames=0`、
`conv_s=0.0`）**、**100% 直通零拷贝（`direct_frames=1860`、`copied_frames=0`）**，
通过独立画质（1800 帧最低 Y/U/V PSNR `35.11/43.04/36.91 dB`）、PCM
（SNR `49.73 dB`、相关系数 `0.999995`）、时钟误差 `0.0 s` 与尾部保留检查，
全程按 8 MiB DMA 预留准入。1800 帧试运行 **`40.930 s`**（`endlist`
`8.952 s`、`play` `0.833 s`、`wait_s` `32.820 s`、`idle_s` `0.873 s`），
正式复验 **`40.745 s`**（**1.473×** / `44.18 fps`，`endlist` `6.711 s`、
`play` `0.620 s`、`wait_s` `33.540 s`、`idle_s` `0.785 s`）；直调生产流式管道
`shared-transcode.py --stream-ts`（1800 帧）为 **`33.422–33.506 s`**
（**1.791–1.795×** / `53.72–53.86 fps`，`idle_s` `0.142–0.146 s`）。
普通 MKV/TS 硬解各 `12/12`、HEVC 短片 `10/10` 平面与相对 PTS 精确一致，
H.264 硬转码 `12/12` 通过（最低 Y/U/V PSNR `44.73/43.62/42.71 dB`）。

实际回退 `v0.6.52`、两轮基线及两轮最终健康通过。包/模块 `build-id`/`cookie`、
原启动文件/固件/state、其他服务/容器、HTTP、帧池/消费者归零、根目录 RW 与
ext4 错误 0 核对通过。部署身份已持久记录，恢复计时器停止，保留
`/opt/meson8b-vcodec/rollback-v0.6.52-from-v0.6.55`。本次未改 `/boot`、
内核、DT overlay 或 CMA；长稳与独立启动失败恢复仍开放。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.55) ·
[本次验收](validation-records.md#v0655-零-ge2d-raw-be64-直通与-identity-size-归一化)

**此前在役 v0.6.52**（源 `eda0609bd43e0a7335d8172ebe7527981b017b53`）。
12-30 08:25:44 UTC 接受热部署，运行包 SHA-256 为
`fe470644d99f6147379dc6a9dae3a6ee328f2ce4d833e78357077b4bb0a040b6`，
源码包 SHA-256 为
`bec8fb2fde9f817bfe7822b3f665f721039a9e522b52e8169b2ef914461dcb02`。
main CI `52702145393`、tag Release `52704429775` 全通过，运行与源码归档
各自逐字节一致。配套 OpenList 镜像保持 `local.0bf799d30bf8`，官方 FFmpeg
8.1.3 与库不变。

将 Meson8b `VDEC_1` 时钟从 `182.14 MHz`（`fclk_div7 / 2`）切换至
`255.00 MHz`（复用设备树已有固定父时钟 `hevc_parent` = `fclk_div5 / 2`，
无需改 DT overlay，切换后经 `clk_is_match()` 与分频回读双重校验，不触碰
`mpll2` / 以太网 RGMII / `clk81` / `vpu` / `vdec_hcodec`），并在
`venc_work()` 为单上下文引入有界批处理续跑（最多连续 16 帧直接完成缓冲
交接并续跑，遇 `job_abort`、错误、排空末帧、多实例或 `need_resched()`
立即回退原路径），消除 `system_wq` + `system_unbound_wq` 双重跳转。
保留固定五槽 CAPTURE、两槽严格编码输入与原 64 MiB CMA。

试运行及正式安装的 60/1800 帧、30 段通过独立画质（1800 帧最低 Y/U/V PSNR
35.11/43.01/36.92 dB）、PCM（SNR 49.73 dB、相关系数 0.999995）、时钟
误差 0.0 s 与尾部保留检查，均全程按 8 MiB DMA 预留准入、零 CPU 帧复制。
1800 帧试运行 **45.219 s**（`endlist` 9.633 s、`play` 1.052 s、编码器
空闲 `1.311 s`），正式复验 **43.325 s**（**1.385×**，`endlist`
9.292 s、`play` 1.055 s、编码器空闲 `0.509 s`）；直调生产流式管道
`shared-transcode.py --stream-ts` A-B-A-B 均值为 **36.984 s**
（**1.622×** / 48.7 fps，编码器空闲 `0.103 s`）。普通 MKV/TS 硬解各
12/12、HEVC 短片 10/10 平面与相对 PTS 精确一致，H.264 硬转码 12/12
通过（最低 Y/U/V PSNR 44.73/43.62/42.71 dB）。

实际回退 v0.6.51、两轮基线及两轮最终健康通过。包/模块 `build-id`/`cookie`、
原启动文件/固件/state、其他服务/容器、HTTP、帧池/消费者归零、根目录 RW 与
ext4 错误 0 核对通过。部署身份已持久记录，恢复计时器停止，保留
`/opt/meson8b-vcodec/rollback-v0.6.51-from-v0.6.52`。本次未改 `/boot`、
内核、DT overlay 或 CMA；长稳与独立启动失败恢复仍开放。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.52) ·
[本次验收](validation-records.md#v0652-vdec1-255-mhz-与-venc-批处理续跑)

**此前在役 v0.6.51**（源 `f1a5b4f9a47f7ac0fc3083425291a039c9438525`）。
12-30 05:24:11 UTC 接受热部署，运行包 SHA-256 为
`b612d70a5ed5dcfbbf4c6e43fb3eff5707550b0be9bd1713bd0663793d411236`，
源码包 SHA-256 为
`673c50fbc400b0375980a306e40c2073c50a729d250f4174428866ce840988d2`。
main CI `52674858795`、tag Release `52678434946` 全通过，运行与源码归档
各自逐字节一致。配套 OpenList 镜像保持 `local.0bf799d30bf8`，官方 FFmpeg
8.1.3 与库不变。

拆短 `esparser_queue_all()` 的 `sess->lock` 与 H.264 输入 `input->lock`
临界区（独立 `input_lock` + `esparser_wait_idle()` 同步停机/重启，将
Annex-B 解析移出 `input->lock`），消除同步输入发布时的冗余
`esparser_queue_work` 调度（非喂流方在锁外合并唤醒），并在调用
`prepare_input_size()` 前预检 VIFIFO 空间。保留固定五槽 CAPTURE、两槽
严格编码输入、原 64 MiB CMA 与安全父钟。

试运行及正式安装的 60/1800 帧、30 段通过独立画质（1800 帧最低 Y/U/V PSNR
35.11/43.01/36.92 dB）、PCM（SNR 49.73 dB、相关系数 0.999995）、时钟
误差 0.0 s 与尾部保留检查，均全程按 8 MiB DMA 预留准入、零 CPU 帧复制。
1800 帧试运行 **44.539 s**（`endlist` 6.606 s、`play` 0.590 s），正式
复验 **47.760 s**（`endlist` 6.616 s、`play` 0.581 s）；暂不认定稳定
达到 1.3×（≤46.15 s）。普通 MKV/TS 硬解各 12/12、HEVC 短片 10/10 平面
与相对 PTS 精确一致，H.264 硬转码 12/12 通过（最低 Y/U/V PSNR
44.73/43.62/42.71 dB）。

实际回退 v0.6.50、两轮基线及两轮最终健康通过。包/模块 `build-id`/`cookie`、
原启动文件/固件/state、其他服务/容器、HTTP、帧池/消费者归零、根目录 RW 与
ext4 错误 0 核对通过。部署身份已持久记录，恢复计时器停止，保留
`/opt/meson8b-vcodec/rollback-v0.6.50-from-v0.6.51`。本次未改 `/boot`、
内核、时钟或 CMA；持续 1.3×、长稳与独立启动失败恢复仍开放。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.51) ·
[本次验收](validation-records.md#v0651-esparser-与-h264-输入锁范围拆短)

**此前在役 v0.6.50**（源 `d86e3ce40d97f53e5bc4f5a64c9e21c9410e395f`）。
12-29 19:27:17 UTC 接受热部署，运行包 SHA-256 为
`c32a5731399702f4003d48c7578345b3118ba4acaf0cfb74f1b754c4a53ad68c`，
源码包 SHA-256 为
`640fc7f4884d7836a3cb93b09e8a6436b120c4d0289ae19e3889485257fce644`。
main CI `52585638337`、tag Release `52590435451` 全通过，运行与源码归档
各自逐字节一致。配套 OpenList 镜像保持 `local.0bf799d30bf8`，官方 FFmpeg
8.1.3 与库不变。

将 H.264 解码输入元数据层的整表拷贝与全表线性扫描替换为稀疏 SPS/PPS
脏位同步、仅打包活跃条目的事务快照、O(1) `last_idx` 缓存、稀疏提交
undo-log 与按 `count` 早停扫描，并在未开启 `h264_picture_ready` 追踪时
跳过无用时间戳自旋锁查询。保留固定五槽 CAPTURE、两槽严格编码输入、原
64 MiB CMA 与安全父钟。

试运行及正式安装的 60/1800 帧、30 段通过独立画质（1800 帧最低 Y/U/V PSNR
35.11/43.01/36.92 dB）、PCM（SNR 49.73 dB、相关系数 0.999995）、时钟
误差 0.0 s 与尾部保留检查，均全程持有 8 MiB DMA 预留、零 CPU 帧复制。
1800 帧试运行 **44.708 s**（`endlist` 6.667 s、`play` 0.606 s），正式
复验 **50.952 s**（`endlist` 11.771 s、`play` 1.615 s）；受外部入口与
负载波动影响，暂不认定稳定达到 1.3×（≤46.15 s）。普通 MKV/TS 硬解各
12/12、HEVC 短片 10/10 平面与相对 PTS 精确一致，H.264 硬转码 12/12 通过
（最低 Y/U/V PSNR 44.73/43.62/42.71 dB）。

实际回退 v0.6.49、两轮基线及两轮最终健康通过。包/模块 `build-id`/`cookie`、
原启动文件/固件/state、其他服务/容器、HTTP、帧池/消费者归零、根目录 RW 与
ext4 错误 0 核对通过。部署身份已持久记录，恢复计时器停止，保留
`/opt/meson8b-vcodec/rollback-v0.6.49-from-v0.6.50`。本次未改 `/boot`、
内核、时钟或 CMA；持续 1.3×、长稳与独立启动失败恢复仍开放。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.50) ·
[本次验收](validation-records.md#v0650-h264-解码输入元数据稀疏事务优化)

**此前在役 v0.6.49**（源 `f29d795e1e51e3b4b60a40cf1c5b40da19abd1b9`）。
12-29 17:47:56 UTC 接受热部署，运行包 SHA-256 为
`80f617ad2f7674a8652ed4b162830a84af6ad832900a61362d3deda7a95a2cec`，
源码包 SHA-256 为
`cf6d80ca4fee08bc60c9ed0a2ebfc5ffce431d59308da6446b70b7c1d81442ef`。
main CI `52567375194`、tag Release `52570784281` 全通过，运行与源码归档
各自逐字节一致。配套 OpenList 镜像保持 `local.0bf799d30bf8`，官方 FFmpeg
8.1.3 与库不变。

移除解码 CAPTURE 到 `v4l2h264enc` 间的单幅中间队列（直连交接），保留固定
五槽 CAPTURE 与两槽严格编码输入。启动预检并行 `ffprobe` 与首轮 SHA-256、
去掉中间重复哈希、时间与音频清单改用精确整数交叉相乘，并通过仅作并发调度
提示的 MP4 `stsd` 标签重叠 CMA 预算扫描；准入与就绪前两次全文件 SHA-256
校验完整保留。`meson_vdec` 包含默认关闭的转换完成追踪事件。

试运行及正式安装的 60/1800 帧、30 段通过独立画质（1800 帧最低 Y/U/V PSNR
35.11/43.01/36.92 dB）、PCM（SNR 49.73 dB、相关系数 0.999995）、时钟
误差 0.0 s 与尾部保留检查，均全程持有 8 MiB DMA 预留、零 CPU 帧复制。正式
复验 1800 帧 API 墙钟 **48.758 s**（`endlist` 8.702 s，`play` 0.662 s）；
普通 MKV/TS 硬解各 12/12、HEVC 短片 10/10 平面与相对 PTS 精确一致，
H.264 硬转码 12/12 通过（最低 Y/U/V PSNR 44.73/43.62/42.71 dB）。

实际回退 v0.6.48、两轮基线及两轮最终健康通过。包/模块 `build-id`/`cookie`、
原启动文件/固件/state、其他服务/容器、HTTP、帧池/消费者归零、根目录 RW 与
ext4 错误 0 核对通过。部署身份已持久记录，恢复计时器停止，保留
`/opt/meson8b-vcodec/rollback-v0.6.48-from-v0.6.49-f29d795`。本次未改
`/boot`、内核、时钟或 CMA；1.3×（≤46.15 s）、长稳与独立启动失败恢复仍开放。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.49) ·
[本次验收](validation-records.md#v0649-直连供帧与启动预检优化)

**此前在役 v0.6.48**（源 `0130c6da8d81eca2cd3c7c54098101a9d5e66059`）。
12-28 21:44:12 UTC 接受热部署，运行包 SHA-256 为
`ecda5413fc09ec9fe20f96370bc819ec8d19378c0e5ad09e7283ce697a60cd95`。
main CI `52378523707`、tag Release `52383107642` 全通过，运行和源码归档
各自逐字节一致。配套 OpenList 为 `0bf799d3`，前端 `1b8dac51`；设备使用
主机构建的本地增量镜像，官方 FFmpeg 8.1.3 与库保持原字节。

新增默认关闭的编码命令/任务追踪和离线分析器。OpenList 将独立完整 SHA
校验前置到硬件准入，随后核对 inode/大小/mtime/ctime，结束后再次全文件
校验；零起点 MP4 音轨复用已验证元数据，非零起点保留原始时间线处理。
五槽 CAPTURE、两槽严格编码输入、单幅中间队列、原 64 MiB CMA 和时钟保留。

试运行及正式安装的 60/1800 帧、30 段通过独立画质/PCM/PTS/尾部检查，
两次长片全程持有 8 MiB DMA 预留，CPU 帧复制为零。试运行 50.72 s，
正式复验 56.93 s（1.054×）；系统/硬件等待有波动，1.3× 仍未达到。
普通 MKV/TS 硬解各 12/12、H.264 硬转码 12/12、HEVC 短片 10/10 通过。

实际回退 v0.6.47、两轮基线及两轮最终健康通过。正式安装前检测到
shellcrash 正常外部重启，重新制作并设备外校验基线后继续。包/模块/cookie、
原启动文件/固件/state、其他服务/容器、HTTP、帧池/消费者归零、根目录 RW、
ext4 错误 0 与 containerd 缓存/O_DIRECT 全文件核对通过。部署身份已持久记录，
恢复计时器停止，保留 `/opt/meson8b-vcodec/rollback-v0.6.47-from-v0.6.48`。
本次未改 `/boot`、内核、时钟或 CMA；长期可靠性与独立启动失败恢复仍开放。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.48) ·
[本次验收](validation-records.md#v0648-编码等待追踪与供帧准入)

**此前在役 v0.6.47**（源 `536e41d721a45a703e3e77868d30acbc4d1e018b`）。
12-28 18:22:30 UTC 接受热部署，运行包 SHA-256 为
`f10cb4a571bd34819182d3c268868298bfe6405e27385d8933ff961e0dd9b6d5`。
main CI `52349489487`、tag Release `52353588130` 全通过，运行与源码
归档各自逐字节一致。配套 OpenList 后端为 `3bb56a11`，前端仍为 `1b8dac51`；
设备使用主机构建的本地增量镜像，官方 FFmpeg/库保持原字节，不是 CI 下载镜像。

已优化视频共享管道的启动探测并修复编码计时竞争，保留五槽 CAPTURE、
两槽严格编码输入及单幅中间队列。完整生产 H.264/AAC API 1800 帧、30 段
通过独立画质/PCM/PTS/尾部核对，全程持有 8 MiB DMA 预留，CPU 帧复制为零。
正式长片 48.80 s（1.229×）；实际首段取回 10.92 s，当时编码 111/1800 帧。
普通官方 FFmpeg MKV/TS 硬解和硬转码各 12/12、HEVC 短片 10/10 通过。

实际回退 v0.6.46、恢复原应用并通过两轮基线健康，再安装同源发行资产、
完成两轮最终健康及接受后核对。模块/包/cookie、受保护启动文件/固件/state、
其他服务/容器、HTTP、帧池/消费者归零、根目录 RW/ext4 错误 0、containerd
缓存/O_DIRECT 全文件核对通过。正式窗口有 11 次 MMC 错误完成，全部
bytes_xfered=0，跟踪无丢失；1.3×、长期可靠性和独立启动失败恢复仍开放。
部署身份已持久记录，恢复计时器已停止，保留
`/opt/meson8b-vcodec/rollback-v0.6.46-from-v0.6.47`；本次未改内核、启动文件或 CMA。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.47) ·
[本次验收](validation-records.md#v0647-共享视频启动探测与计时修复)

**此前在役 v0.6.46**（源 `605bdf34a271309915c816bb844bd038494ffd47`）。
12-28 16:32:52 UTC 接受整包热部署，运行包 SHA-256 为
`f963e7633103b9725e070e56182832c8a8bd0724a1ddeaa94dd9a9a33ade5d8a`；
main CI `52315463895` 和 tag Release `52319204978` 全通过，两份运行包
逐字节相同。默认 `auto` 加载 runtime→GE2D→decoder→encoder，通过
准入的共享会话启用五个连续 CAPTURE 缓冲，严格编码输入限两个；普通
FFmpeg 会话使用原 NEON 转换与队列分配器。

配套 OpenList 后端为 `df0496b61d7d60cc388196371ed3445df54ddaea`，
前端为 `1b8dac5149587d3b993e9312c99a915f5a3c1ae1`；设备使用主机构建的
本地增量镜像，基于已核验的生产基础镜像，官方 FFmpeg 8.1.3 和库保持
相同字节。此镜像不是 CI 下载资产。真实生产 API 的 60/1800 帧 HLS
完整内容、音轨和时间线通过；1800 帧全程持有 8 MiB DRM DMA 预留，
GE2D 直写与编码直读各 1800 次，CPU 帧复制为零。试运行墙钟 51.57 s
（1.163×），正式安装复验为 61.87 s（0.970×），吞吐仍有波动，未达 1.3×。

实际回退 v0.6.44 并恢复原 OpenList 镜像/compose，完成两轮基线健康，
再安装 v0.6.46。包与加载模块身份/cookie、原启动文件/固件/state、
帧池和消费者归零、根目录 RW/ext4 错误 0、服务与其他容器身份、HTTP
5245/8800 均通过。完整 v0.6.44 回退包保留在
`/opt/meson8b-vcodec/rollback-v0.6.44-from-v0.6.46`，部署身份已持久记录，
恢复计时器已停止；本次未改内核、`/boot` 或 CMA。
当前 H.264 的内容和持续预留通过不代表 HEVC 高参考、任意并发或长稳，
正式验收窗口仍有 102 次 MMC 错误完成（`bytes_xfered=0`，跟踪无丢失）；
1.3×、历史可靠性与独立启动失败恢复继续开放。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.46) ·
[本次验收](validation-records.md#v0646-ge2d-自动模式正式部署)

**此前在役 v0.6.44**（源 `dd31d364542c2118c9830d9a3aad32ec6e4de5d0`）。
12-27 11:57:49 UTC 接受热部署。标签运行包 SHA-256 为
`3661a3ecd60104d563e18dd071238479258fe14e544b3c3a4515741b47cacd75`；
main CI `52087127595` 与 tag Release `52091322166` 全通过。默认 NEON
下，首次切换和正式安装后的 H.264 硬解与硬转码均为 12/12；解码完整
YUV/PTS 与软件参考一致，转码最低 Y/U/V PSNR 为 44.73/43.62/42.71 dB，
MMC 错误和跟踪丢失均为零。

已实际回退 v0.6.43、完成两轮基线健康检查，再重新安装新版并通过两轮
最终健康及接受后补检。包、模块 build ID/cookie、原启动文件/固件/state、
帧池与引用归零、根目录 RW/ext4 错误 0、五服务、HTTP 5245/8800 和
containerd 全文件缓存/O_DIRECT 核对通过。OpenList 容器 ID 未变；
arcane-agent 容器在部署窗口被外部镜像更新重建（镜像 `getarcaneapp/agent:next`），非本次部署操作，
最终审计与接受后健康检查在替换后的容器上通过。完整 v0.6.43 回退包
`/opt/meson8b-vcodec/rollback-v0.6.43-from-v0.6.44` 保留，两个恢复
计时器和四个 trace 实例已停止/移除，部署身份已持久记录。默认仍为
NEON、GE2D 未加载；CMA 配置与内核未改。完整硬件共享音频、持续 CMA、
1080p 1.3× 和独立启动失败恢复继续开放。
[标签源码](https://github.com/YoungSx/onecloud-meson8b-vcodec/tree/v0.6.44) ·
[本次验收](validation-records.md#v0644-正式发行包与热部署)

**此前在役 v0.6.43**（源 `4a7629b78652dd123391a79f990f87e07712d7c9`）。
12-14 10:45:34 UTC 接受热部署。标签运行包 SHA-256 为
`c7ff8d7cfdeba31b2c2ad8d9045889fa1d7d13aa04dad10926f2eafa8a5534b4`；
main/tag CI 全通过，运行与源码归档各自逐字节相同。默认 NEON 下，首次
切换和正式安装后的 H.264 硬解与硬转码均为 12/12；解码完整 YUV/PTS 与
软件参考一致，转码最低 Y/U/V PSNR 为 44.73/43.62/42.71 dB，MMC
错误和跟踪丢失均为零。

已实际回退 v0.6.42、完成两轮完整健康检查，再重新安装新版并通过两轮
最终健康。包、模块 build ID/cookie、原启动文件/固件/state、帧池与引用
归零、五服务、原在役容器和三 HTTP、containerd 全文件缓存/O_DIRECT
核对通过。完整 v0.6.42 回退包保留，两个回退计时器已停止，部署身份已
持久记录。CMA 配置未改；OpenList 仍运行 v4.2.10-5。完整共享音频实机链、
持续 CMA、1080p 1.3× 和独立启动失败恢复继续开放。
[标签源码](https://github.com/YoungSx/onecloud-meson8b-vcodec/tree/v0.6.43) ·
[本次验收](validation-records.md#v0643-正式发行包与热部署)

**此前在役 v0.6.42**（源 `80f23d5baaadd108e300ff9356550a6a7120c479`）。
12-13 16:28:27 UTC 接受热部署。正式运行包 SHA-256 为
`7543f04d064956c78d0519e1ec89ec2450b44484523aa7b677e1f1ae2547714c`，
main/tag CI 全通过，运行与源码归档各自逐字节相同。默认 NEON 上 H.264
硬解和硬转码各 12/12 完整内容与 PTS/GOP 通过，最低 Y/U/V PSNR 为
44.73/43.62/42.71 dB，MMC 错误与跟踪丢失均为零。

已实际回退 v0.6.41、完成两轮健康检查，再返回新版并完成两轮最终健康
检查。包、模块归属、cookie、原启动文件/固件/state、资源归零、五服务、
三个原容器和三 HTTP、containerd 全文件缓存/O_DIRECT 一致性均通过。
保留完整 v0.6.41 回退，两个回退计时器和全部部署临时句柄停止。
原 Linux 5.15.79-meson 与 `/boot` 当时未改，GE2D 关闭；OpenList 保持
v4.2.10-4。完整 1080p 1.3× 和持续 CMA 余量仍待验收。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.42) ·
[本次验收](validation-records.md#v0642-正式发行包与热部署)

**此前在役 v0.6.41**（源 `0faa5b5d932332f6dfb01d5784309c7971f9e048`）。
12-12 03:17 UTC 接受热部署并发布，main 和 tag CI 全通过。运行包 SHA-256
`ddee664ffdc60017a181fa103a93da244298132b2cd47208aa9bca479f46581f`。
自动加载先持久记录 `loading`，未完成的记录阻止后续启动，显式复核后解除。
正式包正常加载、未完成记录拒绝加载、独立任务实际恢复 v0.6.40、显式解锁
再加载新版均通过。在位包、模块归属/build ID、默认 NEON、资源归零、原
固件/state、启动文件和业务检查通过。保留 v0.6.40 回退包，接受后撤销计时器。

四模块和三工具相对 v0.6.40 的差异仅为 GNU build ID 与编译器发行包文本；
其余完整 ELF 字节相同。ARM 官方 FFmpeg 在主机软解 12/12 与独立参考一致。
本轮只做加载/回退检查，未运行视频流压力或整机重启。硬件看门狗 inactive、
运行看门狗为 0，独立内核启动失败恢复仍开放。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.41) ·
[启动保护验收](validation-records.md#v0641-启动保护与热部署)

12-13 早先 `f317538` decoder 与 GE2D 候选完成缩放、动态源、取消重开、
真实缓存 fence 和超时恢复的有界检查。原版 GStreamer 1.28.10 的动态
共享 HLS 也通过。随后 12 幅 1080p 共享对照中的 FFmpeg 封装进程发生
SIGSEGV，工具文件一次缓存/直接读取散列不一致，复读恢复一致但首轮差异
字节未保存，原因未定。设备已恢复上述 v0.6.41 默认 NEON，完整包、模块、
业务和资源两轮复核通过，试验计时器均停止。
[此前组合与异常边界](validation-records.md#12-13-当前编解码组合与原版-gstreamer-动态链)

随后 `5c828f8` 的 1080p 严格共享链完成 13/60 帧内容、PTS 和音轨检查，
但 MMC 读错误及服务退出使整体验收失败。containerd 的 18 个缓存差异页
已先保全原件，再定向回收；12:32/12:33 UTC 两轮五服务、三 HTTP、原包
和文件读取、资源归零与根文件系统检查通过。当时恢复 v0.6.41 默认 NEON，
全部自有回退计时器停止。`e0fc4ac` 的内建 SDHC 修复先完成主机回归与
内核构建，其内核已于 12-26 正式部署。启动失败自动回退仍未验证；
#7/#34 保持开放。[共享前缀、恢复与内核边界](validation-records.md#12-13-7-共享前缀与-mmc-完成修复)

**此前在役 v0.6.40**（源 `e808e3262789e74176a1cc6eb1676a242381dedf`）。
12-11 19:17 UTC 接受热部署，19:18 UTC 发布正式版。main 和 tag Release CI
全部通过。正式运行包 SHA-256 为
`b8998b102ea7674789e5937416671e3c68f36667c4b9a43f4ea5897c4a7432bc`。
正式模块安装前、安装后各通过 H.264 硬解/硬转码 12/12、两路 NV12 编码
各 12/12、JPEG 4/4、HEVC 裁剪原点切换 24/24。主机独立核对完整画面、
相对 PTS、关键帧和质量。静态 GOP 2 为 296.9 kbps，12 帧运动 GOP 6
为 708.9 kbps，其短段码率边界保留。

新版 systemd unit 按 InvocationID 记录三个模块的加载归属，安装后记录、
加载模块 build ID 和完整包清单相符。默认 NEON、帧池/DMA-BUF 归零、固件
和原安装 state、启动文件、业务容器与三项 HTTP 均通过核对。完整 v0.6.39
回退包及旧 unit/state 已设备外校验归档，设备保留回退运行目录。曾实际执行
热回退，最后接受后撤销独立计时器。共享持续余量、完整 1080p 1.3× 和
独立启动失败恢复继续验收。
[正式发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.40) ·
[正式包验收](validation-records.md#v0640-正式发行包与热部署)

**此前在役 v0.6.39**（源 `dea8171a319335138ace236b358de370fe0108ac`）。
12-11 11:07 UTC 接受热部署。标签运行包 SHA-256 为
`a22eb7ddacc4b420973de79e65d000abcc95b6dac59b6c4867a7e6c48754e2c1`，
实际编码模块为
`c1c3b0185b7e2a9a969e8e9495583e5259bcf9f1c576040fcf583322ca0f395a`。
装机后按原 NV12 样片、30000/1001 fps 串行复验。320×240 静态 GOP 2
交付 12/12，平均 296.9 kbps，最低逐帧 Y/U/V PSNR 为
40.25/46.85/40.39 dB。640×360 运动 GOP 30 交付 60/60，平均
470.6 kbps，最低为 40.57/50.06/44.05 dB。关键帧布局、PTS、
LAST/EOS 和原版 FFmpeg 独立解码均通过，两次 CMA 计数保持一致。
启动标识、模块标识、三处系统文件页、五项服务、三项 HTTP、帧池、
DMA-BUF 和 ext4 状态均复核通过。保留完整 v0.6.38 运行包和原安装
记录，验收后撤销回退计时器。
[正式发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.39) ·
[SW_MIX 验收](validation-records.md#12-11-sw_mix-低码率验收)

12-11 用户重新上电后，16:09 UTC 确认同一 v0.6.39 自动加载，服务在启动后
22.86 秒进入 active。包清单、已加载三个模块的 build ID、默认 NEON、空帧池、
DMA-BUF 归零、根分区可写和 ext4 错误为零均通过。两轮系统文件页与业务核对
通过，随后原版 FFmpeg 小尺寸硬解 12/12 的全平面散列和相对 PTS 与主机参考
一致。此前 31 帧候选视频链在网络失联后结束状态未确认，媒体与诊断在 tmpfs
中随掉电消失，持久 journal 未找到该次试验记录。自动回退和异常重启验收
继续开放。
[重新上电复核](validation-records.md#12-11-失联后重新上电复核)

**此前在役 v0.6.38**（源 `f97942e0211d9962791e2915012747325db6e68b`）。
12-11 05:41 UTC 接受热部署，运行包 SHA-256 为
`6640d1b0e52c3603b2c6018835844abcfea8b1f3105e9e809b82eda0ec077f74`。
主线与标签 CI 通过，运行包逐字节一致。默认 NEON 下短 GOP 码控、HEVC
换源及原版 FFmpeg 硬解通过。装机后原版 FFmpeg 硬解和硬转码各 12/12，
500 kbps 静态 GOP 2 对照为 510.5 kbps，逐帧可见内容和 PTS 通过。
启动标识、三处系统文件页、五项服务和三项 HTTP 正常，帧池及 DMA-BUF
对象归零，ext4 错误为零。保留完整 v0.6.37 回退包和设备外校验备份。
[正式发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.38) ·
[部署验收](validation-records.md#v0638-正式发行包与热部署)

**此前在役 v0.6.37**（源 `53f71e5619078da558f964a1f7c4bc43ba8217c9`）。
12-09 15:54 UTC 接受热部署，运行包 SHA-256 为
`2a8d63107e90ae80052a4ce62c272317164e873696ab1748b8ad9a58b1921658`。
主线与标签 CI 全通过，运行和源码归档分别逐字节一致。
正式包共享 HLS、源切换、取消重开及同尺寸 HEVC DPB 增长共 804 幅通过
完整内容、PTS、音轨和旧导出检查，411 笔 CMA 分配全部释放。
安装后官方 FFmpeg 硬解与硬转码各 50/50 幅通过独立内容和 PTS 核对。
系统文件读取、模块标识、启动标识、四项核心服务与三项 HTTP 通过，
默认 NEON、开机加载 enabled、帧池及 DMA-BUF 对象归零。
保留完整 v0.6.35 回退包和设备外校验备份，接受后撤销回退计时器。
[正式发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.37) ·
[部署验收](validation-records.md#v0637-正式发行包与热部署)

12-10 后续候选的短源切换、真实分配失败与缓存 DMA-BUF 检查已有有界结果，
但高参考 HEVC 600 帧共享 HLS 后再次保存系统文件缓存/O_DIRECT 读取差异。
其中 containerd 的一页差异在空闲复读时仍存在，直接读取与独立原包一致。
源切换的原版 FFmpeg 转码和持续 CMA 余量也未通过，候选未发版部署。
09:09 UTC 只读复核在役来源仍为上述 v0.6.37，默认 NEON、四项服务 active、
两个业务容器运行、三项 HTTP 200、帧池和 DMA-BUF 对象为零、ext4 错误为零。
09:12 UTC 无驱逐缓存的只读复核中，tailscaled/containerd 两种读取均恢复
与独立原包一致；这不反证已保存的差异，也未解释其出现和消失的机制。
服务可用不等于读取异常已解释；暂停新的硬件试验，继续主机开发和 #34 取证。
[复验与故障边界](validation-records.md#12-10-hevc-标准客户端与共享缓冲复验)

12-10 只读取证完成跨文件异常页重建及独立读路径、缺页恢复与 DMC 状态观测，
尚未证明根因。12:27 UTC 在役服务、默认 NEON、资源归零及文件读取通过，
临时 DMC 诊断模块已卸载。13:20 UTC SSH 短暂连接超时后复核原启动标识与
四服务正常，13:23 UTC 七路读取一致且前后 PFN 稳定；异常与当前 containerd
页 PFN 不同，未解释最初破坏机制。未改变生产版本或恢复编解码试验。
[读取机制边界](validation-records.md#12-10-读取差异的跨文件重建与只读观测)


**此前在役 v0.6.35**（源 `6644f3571b3c22cea265741f7751c05d0351baf2`）。
12-08 17:35 UTC 接受热部署，运行包 SHA-256 为
`bf0826413c98ad5efa7567b7b9828d98ed4240e214551ed1da4ce061e1265fa9`。
主线 CI 通过。正式资产由干净标签独立构建，运行时加载模块与 `v4l2-ctl`
使用该构建的实际二进制。正式包的 H.264 和 HEVC 缩放 HLS 各 36/36 幅，
PTS、画质和音轨通过。安装后原版 FFmpeg 硬解与硬转码各通过 50/50 幅，
默认 NEON、开机自启、帧池归零，四项核心服务与三项 HTTP 通过。
保留完整 v0.6.34 回退包，验收后撤销独立计时器。
[正式发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.35) · [部署验收](validation-records.md#v0635-正式发行包与热部署)

12-09 临时加载 v0.6.36 标签包复验共享缩放与缓冲回收后，恢复 v0.6.35
和默认 NEON。600 帧 H.264 长片的 CMA 峰值为 47.15 MiB，六组切换与
停流重开在旧导出最后引用关闭后全部归零。试验后发现系统文件瞬时读取差异，
SSH 和文件读取已恢复。v0.6.36 保留为草稿，故障根因继续取证。
[标签包复验](validation-records.md#v0636-标签包复验)

**此前在役 v0.6.34**（源 `159aa3b106ae4bca887d3cc2b9300b09083b2e02`）。
12-08 13:52 UTC 接受热部署，运行包 SHA-256 为
`f7e5b89d7705a3286098f81df5f2f5204bc59a87495c6130cc2b5b1ef7cd1bdb`。
main 与标签归档逐字节一致，模块和固件与 `09fb5f2` 一致。正式包临时启用 GE2D
通过 6/6 幅散列和 PTS。安装后原版 FFmpeg 硬解、硬转码各 50/50，PTS 均匹配。
默认 NEON、开机自启、帧池归零，四项核心服务和三项 HTTP 通过。
保留完整 `09fb5f2` 回退包，验收后撤销独立计时器。
[正式发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.34) · [部署验收](validation-records.md#v0634-正式发行包与热部署)

**此前在役开发包 `09fb5f2`**
（`09fb5f2cac86569a352479b1399f075eaf75efed`）。08:54 UTC 接受安装，
运行包 SHA-256 为
`26b3848dcb03b367919b98aa43d1ee7277f4ca5777c8c79d916c428be4f3cfe7`。
默认 NEON，服务 active、开机加载 enabled；10:01 UTC 回读确认包内清单和
加载模块 build ID 一致、pool_bytes=0、根分区可写、ext4 错误为零、启动标识
保持不变，三个业务 HTTP 入口均为 200。保留已校验的 `124cc53` 整包回退，
验收后的回退计时器已撤销。

10:15 UTC 重新加载同包 `--shared-capture` 进行 GE2D 矩阵与 1080p 共享测试后，
约 10:20 UTC 起 Tailscale 标记设备离线。上一启动日志显示内核与编解码驱动
正常，退出的是 `tailscaled`（Go 运行时 `fatal error: unknown caller pc`），
systemd 重启 6 次后触发启动频率上限而放弃；10:29 UTC 的安全计时器因临时脚本
多传参数未执行恢复。用户 10:38 UTC 断电重启，服务自启回到默认 NEON，
恢复后续测 1080p→720p/360p 共 120 帧、360p 连续 1,800 帧和 GE2D 超时注入，
测后再次确认生产配置。[失联与续测记录](validation-records.md#12-08-09fb5f2-正式部署与实机复验)

设备侧另加 `/etc/systemd/system/tailscaled.service.d/10-restart-resilience.conf`，
只设 `[Unit] StartLimitIntervalSec=0` 与 `[Service] RestartSec=5s`，unit 其余
内容保持 Tailscale 上游原样。以 SIGKILL 模拟崩溃验证：20:36:27 CST 主进程退出，
20:36:34 由 systemd 自动重启（`NRestarts=1`），节点恢复 Running。该 drop-in
属于设备本地配置，不在运行包内。

原生早期 WMV3 长流、码控切换/CPB 终态、编码导入直读与复制回退、
官方 FFmpeg 硬解和转码各 50 幅均完成安装后检查。临时启用同包 GE2D
连续 CAPTURE 后，1080p 共享编码 60 幅、720p→1080p 重配 120 幅和
HEVC 取消重开 24 幅的散列、PTS 与旧导出检查通过。恢复默认 NEON 后
继续保留该正式安装。[实机记录与限制](validation-records.md#12-08-09fb5f2-正式部署与实机复验)

同包 GE2D 超时复验取得 1080p 错误后缀 3 幅、720p 隔离期错误 6 幅，
每幅带零载荷和原 PTS，两个流均完成 LAST/EOS。重新加载 GE2D 后
1080p 6/6 幅匹配软解参考，测后默认 NEON、帧池归零和业务检查通过。
[复验记录](validation-records.md#ge2d-超时隔离和重载复验)

1080p→720p 共享链的 CMA 采样曾到 0 KiB，当前包的标准应用完整吞吐
与持续余量继续跟踪。历史红灯、只读根分区及瞬时文件差异的根因仍开放。
本轮未主动重启，冷启动和异常重启仍待独立验收。

**此前在役：v0.6.33**（`621d6bc5e5f3610faad006fe8aacc1afa9cb3463`）。
12-05 09:46 UTC 接受热部署，正式运行包 SHA-256 为
`0e8fef3cf8656cd0204c5841f9ecd76084825a00993bd14fb88ca2561e9498f3`。
GE2D 导入面在已有 fence 完成后逐平面刷新 DMA 映射。正式模块通过
40 幅格式/裁剪/移动色度、16 幅共享编码、标准 GStreamer 12 幅，以及
H.264/HEVC 三尺寸与两种取消顺序的 132 幅完整内容/PTS/旧导出检查。
基础正式包回归和最终安装的原版 FFmpeg 硬解/转码各 50 幅、H.264/JPEG
12/4 幅通过。首次安装的 900 秒计时器在归档期间到期，已实际回退并核对
v0.6.32；同一正式包再次安装验收成功。默认 NEON、帧池/DMA-BUF 归零，
五业务/五 HTTP、模块及原启动标识和系统文件读取一致，保留 v0.6.32
整包回退和设备外备份，最终接受后撤销独立计时器。
见 [v0.6.33 验收](validation-records.md#v0633-正式发行包与热部署)。

**此前在役：v0.6.32**（`9d4299a6a9d9bd4bade6bb5f3bc0637a9f942ef5`）。
12-05 06:55 UTC 接受热部署，正式运行包 SHA-256 为
`2cedfc60e7476d5b578a29a923afabb6f9a651ee7ac06382fd45db792564df78`。
编码 DMA-BUF 输入仅在直通布局全部通过后进行设备同步。正式包通过
16 组输入路径共 84 幅，以及 DivX/MPEG 194 幅、原版 FFmpeg 硬解/硬转码
各 50 幅、直接 H.264/JPEG 12/4 幅、取消重开 60 幅、编码 CAPTURE 导入
60 幅和 1088 行编码 6 幅。受保护快照与旧导出一致，系统文件读取一致，
五业务/五 HTTP、模块和原启动标识通过。默认 NEON，帧池及 DMA-BUF
归零，保留 v0.6.31 整包回退和已校验设备外备份，已撤销独立回退计时器。
见 [v0.6.32 验收](validation-records.md#v0632-正式发行包与热部署)。

**此前在役：v0.6.31**（`4b3325537262e51720a0365264ee97ee8cec1ef6`）。
12-05 00:56 UTC 接受热部署，正式运行包 SHA-256 为
`a8e8a0a6cb43fc066fae38fe12ade98d1a459f0b04ad93e5a36d27620b7c0a08`。
发行包修复 1080p H.264 编码分析缓冲越界，并同步编码 CAPTURE 导入写入。
正式包通过原版 FFmpeg 硬解与硬转码各 50 幅、直接 H.264/JPEG 12/4 幅、
DivX/MPEG 194 幅、取消重开 60 幅、导入矩阵 60 幅和 1088 行编码 6 幅。
受保护快照逐字节一致，两份系统文件读取一致，五容器和五项 HTTP 通过。
默认 NEON，帧池归零，保留 v0.6.30 回退包，已撤销独立回退计时器。
见 [v0.6.31 验收](validation-records.md#v0631-正式发行包与热部署)。

**此前在役：v0.6.30**（`46b75b504fee3e7475b1a9a46de9be443378e705`）。
12-04 17:14 UTC 接受热部署，正式运行包 SHA-256 为
`2231ef6dbc555cf6855287abbd52926ae1c3556fb2f416d82c34a33cd76e7b13`。
HEVC workspace 在隔离、掉电和关钟后释放；正式标签包通过 194 幅
DivX/MPEG、原版 FFmpeg 硬解/硬转码各 50 幅、直接 H.264/JPEG 12/4 幅，
以及 H.264/HEVC 两种取消顺序的 60 幅完整内容、PTS 和旧导出快照检查。
已实际回退至 v0.6.29 后再安装标签包，五个容器/五项 HTTP 正常，默认
NEON、帧池归零，系统文件两种读取一致，保留旧包并撤销回退计时器。
见[v0.6.30 验收](validation-records.md#v0630-正式发行包与热部署)。

**12-04 后续异常与恢复**：v0.6.29 默认 NEON 的共享路径试验后，
`tailscaled` 缓存与 O_DIRECT 读取有 1 页、1,885 字节失配，SSH 命令失败。
ttyd 取证时五个业务容器、五项 HTTP、默认 NEON 与帧池归零均通过。
保留差异后执行定向缓存恢复，后续已确认恢复单元成功、官方文件散列一致，
SSH、五个容器和五项 HTTP 恢复，原启动标识与 v0.6.29 模块保持一致。
HEVC workspace 释放顺序候选通过 60 幅取消/重开和旧导出检查，正式发行包
验收另行记录；见[后续异常](validation-records.md#12-04-默认-neon-共享路径与新异常)
及[修复验收](validation-records.md#12-04-hevc-workspace-停机释放顺序修复)。

**此前在役：v0.6.29**（`261d8a5af435ec4933cea2493d861745484fc63c`）。
12-04 13:02 UTC 确认热部署，正式运行包 SHA-256 为
`3f3fc8c49c74df29360428613680b32e8d0f1f1fd703ec8237201aa1ff58754a`。
发布 NEON 对齐与 unbound 工作队列增量。候选通过 84 幅 H.264/HEVC
逐字节像素、PTS、取消重开和尺寸切换检查，正式运行包复验 DivX/MPEG
194/194。原版 FFmpeg 硬解、硬转码各 50/50，直接 H.264/JPEG 编码
12/12、4/4。已演练整包回退到 v0.6.28，再安装同字节的标签发行包。
默认 NEON、帧池归零，五个容器和五项 HTTP 检查正常，启动标识未变。
旧包保留，回退计时器已撤销。完整应用的 1.3× 目标继续由 #7 跟踪。
见 [v0.6.29 验收](validation-records.md#v0629-正式发行包与热部署)。

**此前在役：v0.6.28**（`3fb79155d5c094f8ba99752a36878802e32eb1fa`）。
12-04 09:41 UTC 确认热部署，正式运行包 SHA-256 为
`05e9fab4babee3a236b8f5d49fc71492072a2405a079b383313ad0a9b1b9f749`。
四个运行时模块及全部固件均与 v0.6.27 逐字节一致；已加载模块 build ID 与
发行包一致。原版 FFmpeg 7.0.2 H.264 硬解、硬转码各 50/50（转码最低 Y/U/V
PSNR 为 42.04/40.30/40.08 dB），直接 H.264/JPEG 编码 12/12、4/4。
默认 NEON、GE2D 关闭、解码池归零，启动标识未变，五个容器与五项 HTTP 检查
正常；保留已校验的 v0.6.27 回退目录及外部完整备份，回退计时器已撤销。
见 [v0.6.28 发行包验收](validation-records.md#v0628-正式发行包与热部署)。

**此前在役：v0.6.27**（`72af1e90e23b48935752a657c7f9575943d19a14`）。
12-04 06:52 UTC 确认热部署，正式运行包 SHA-256 为
`72f48a361f18d41ffd871765acecfbef7263976986744dff913060f4613f41c8`。
直接 V4L2 解码通过 DivX 14/14、MPEG-1 30/30、MPEG-2 150/150，
官方 FFmpeg 8.1.3 使用 MPEG-TS 输入通过两组 MPEG 的完整画面与 PTS。
原版 FFmpeg 7.0.2 H.264 硬解、硬转码各 50/50，直接 H.264/JPEG 编码
12/12、4/4。已实际回退至 v0.6.25 并复核模块和固件，再切换至正式包。
默认 NEON、解码池归零，启动标识未变，五个容器与五项 HTTP 检查正常。
见 [v0.6.27 发行包验收](validation-records.md#v0627-正式发行包与热部署)。

**此前在役：v0.6.25**（`1c61fb49d47830eb40960606502d60bb55123250`）。
12-02 13:38 UTC 确认热部署，运行包 SHA-256 为
`46778ae9ee86bdac5d3910d69f37c8519a15359447764dff6c0c322fdd229e2d`。
正式 GE2D 模块临时验收通过 RGB 60/60 帧、NV12M 原尺寸复制和 2:1 缩小各
3/3 帧。在役默认 NEON，三个已加载模块的 build ID 与发布包一致，解码池归零。
原版 FFmpeg 7.0.2 H.264 硬解、硬转码各 50/50 帧，固定参数 H.264 和 JPEG
分别通过 12/12 和 4/4 帧。五个容器与五项 HTTP 检查通过，v0.6.23 回退包已
校验，回退计时器已撤销。见 [v0.6.25 验收](validation-records.md#v0625-ge2d-旋转混合与热部署)。

12-02 20:50 UTC 被动复核一次后续启动。systemd 单调时钟记录编解码
unit 在启动后 22.8 秒进入 active。三份安装模块和已加载 build ID 均与
发行包一致。该次启动下，默认 NEON 的 H.264 切换、取消和重开矩阵共
交付 58 幅，像素、PTS 和结束事件通过，帧池归零。根分区可写，五个
容器运行，四项 LAN HTTP 探测返回 200，5180 的探测在测试前后均未连通。
该记录覆盖自动加载和短内容检查，启动触发方式、异常重启及实际
v0.4.0 整包回退仍待验收。
[H.264 复验](h264-regression.md#v0625-完成交付跟踪) ·
[#6](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/6)

**此前在役：v0.6.23**（`2e33a4fb8712bd87c0785d5511417e32ba697e9a`）。
12-02 10:58 UTC 确认热部署，运行包 SHA-256 为
`0b0adcc0789b2ea74253b8f816da1c3673ccf93ba3395f6a876eb428f2e38b94`。
首次切换后设备端烟雾通过，因主机取回校验文件列表未转义触发自动回退
至 v0.6.22；修正并复用已校验发行运行包完成二次切换与外部复核后撤销
回退定时器。在役默认模块 build ID 与发布包一致。原版 FFmpeg 7.0.2
H.264 硬解和硬转码各 50/50（转码最低 Y/U/V PSNR 42.04/40.30/40.08 dB），
MMAP H.264 12/12 和 JPEG 4/4 的软解帧散列匹配既有参考。WMV3 Annex L
跨排空继续解码复验 640×480 Main 与 320×240 含 B 帧样片各 10/10，
完整 NV12、显示顺序 PTS 与两次 LAST/EOS 通过。服务重启复验通过，
默认 NEON 后帧池归零，七个持久容器与五项 HTTP 检查通过，v0.6.22 回退包
已校验。见 [WMV3 跨排空恢复修复验收](validation-records.md#wmv3-跨排空恢复修复验收)。

**此前在役：v0.6.22**（`2fa6e6033f533bd5a49f70359bfa3d06c8fc93b5`）。
12-01 08:17 UTC 确认热部署，运行包 SHA-256 为
`5e93f4239121b183c19865410b34390e3b884301ca4329d12bc24fa482a19f35`。
在役模块 build ID 与发布包一致。原版 FFmpeg 7.0.2 H.264 硬解和硬转码
各 50/50，MMAP H.264 12/12 和 JPEG 4/4 的软解帧散列匹配参考。
正式 GE2D 模块复验 RGB 翻转 24/24、NV12M 复制和 DMA-BUF 缩放各 3/3。
恢复默认 NEON 后帧池归零，五项 HTTP 检查通过，v0.6.21 回退包已校验。
见 [GE2D 离线作业检查](validation-records.md#12-01-ge2d-离线作业检查)。

**此前在役：v0.6.21**（`20f35e1cd0ddaab7ea3cc2a50b4445e60878b946`）。
12-01 07:21 UTC 确认热部署，运行包 SHA-256 为
`30aa2fd669281b1b17fa6055b96391f13966c1460b80063baffb12b3486243d7`。
在役模块 build ID 与发布包一致。原版 FFmpeg 7.0.2 H.264 硬解和硬转码
各 50/50，MMAP H.264 12/12 和 JPEG 4/4 的软解帧散列匹配参考。
正式模块临时启用 GE2D，复验旧 CAPTURE 缓冲返回 `EINVAL`，同一会话
重新分配后交付 24/24。画面散列、PTS 和 LAST/EOS 均通过。恢复默认
NEON 后帧池归零，五项 HTTP 检查通过，v0.6.20 回退包已校验。
见 [源切换后重试 CAPTURE](validation-records.md#12-01-源切换后重试-capture)。

**此前在役：v0.6.20**（`6ff559df0bf8768d2bb4d0bd10eef94960f95cbe`）。
12-01 07:06 UTC 确认热部署，运行包 SHA-256 为
`d6b8867653dc2ac9402f84b5eae54db91c0339857fa7401e936e71437eec46e0`。
在役模块 build ID 与发布包一致。原版 FFmpeg 7.0.2 H.264 硬解和硬转码
各 50/50，MMAP H.264 12/12 和 JPEG 4/4 的软解帧散列匹配参考。
正式模块临时启用 GE2D，原尺寸和缩小各通过一组重叠平面拒绝及 12/12 帧
正常交付。恢复默认 NEON 后帧池归零，五项 HTTP 检查通过，v0.6.19
回退包已校验。见 [DMA-BUF 平面检查](validation-records.md#12-01-解码器-dma-buf-平面重叠检查)。

**此前在役：v0.6.19**（`a0f8df85a27ba4d936712cef4024210aae1d9be3`）。
12-01 06:12 UTC 确认热部署，运行包 SHA-256 为
`c9bc688eb9cfa0100edc83c55d0df8a7fca09b33659fb8133448c703598893a5`。
在役模块 build ID 与发布包一致。原版 FFmpeg 7.0.2 H.264 硬解和硬转码
各 50/50，MMAP H.264 12/12 和 JPEG 4/4 的软解帧散列匹配参考。
正式模块临时启用 GE2D 后复验 HEVC 尺寸切换 24/24，PTS、旧段 LAST
和最终 LAST/EOS 通过。恢复默认 NEON，帧池归零，五项 HTTP 检查通过。
v0.6.18 回退包已校验。见 [HEVC 重排帧几何](validation-records.md#12-01-hevc-重排帧几何)。

**此前在役：v0.6.18**（`1df91b374b1ffb2f68203a4579d7938f58d9196b`）。
12-01 04:54 UTC 确认热部署，运行包 SHA-256 为
`f8eb75e8f10531784b2f6f49a8321cafd7b2557b89500562d56cc6eb6543e1be`。
在役模块 build ID 与发布包一致。原版 FFmpeg 7.0.2 H.264 硬解和硬转码
各 50/50，MMAP H.264 12/12 和 JPEG 4/4 的软解帧散列匹配参考。
正式编码模块复测运动与场景切换各 90/90 帧，PTS、EOS、IDR 位置和独立
软解通过。默认 NEON，帧池归零，五项 HTTP 检查通过，v0.6.17 回退包
已校验。见 [H.264 码控复验](validation-records.md#12-01-h264-连续-idr-的码控估计)。

**此前在役：v0.6.17**（`f381e2d1c04f19d5e246fae2205a3836e748e649`）。
12-01 04:12 UTC 确认热部署，正式运行包 SHA-256 为
`680052794c342df55026169ceecb345e9f949e6a58b89b9e5371906e9c4f6b2e`。
在役模块 build ID 匹配发布包。原版 FFmpeg 7.0.2 H.264 硬解和硬转码
各 50/50，MMAP H.264 12/12 和 JPEG 4/4 的软解帧散列匹配参考。
正式 GE2D 模块复验收到 54 次用户态命令完成中断，翻转 24/24、复制
3/3 和 1080p→720p 缩放 12/12 通过。恢复默认 NEON 后帧池归零，
五项 HTTP 检查通过，v0.6.16 回退包已校验。
见 [GE2D 命令完成中断](validation-records.md#12-01-ge2d-命令完成中断)。

**此前在役：v0.6.16**（`e1bd5b686e863cfc828b98c8704dc5c01dbb4674`）。
12-01 03:38 UTC 确认热部署，正式运行包 SHA-256 为
`5143b709b63298880fd0e23066c5bba100f8237e93b4128016542b031bdbcd1b`。
在役模块 build ID 匹配发布包。原版 FFmpeg 7.0.2 H.264 硬解和硬转码
各 50/50，MMAP H.264 12/12 和 JPEG 4/4 的软解帧散列匹配参考。
正式 GE2D 模块临时复验 RGB565/RGB24 翻转 24/24，NV12M 复制和
缩放各 3/3。恢复默认 NEON 后帧池归零，五项 HTTP 检查通过，
v0.6.15 回退包已校验。见 [GE2D 逐帧控制](validation-records.md#12-01-ge2d-逐帧控制)。

**此前在役：v0.6.15**（`48518f7770ec521da24bc422f0c470f0d84ef454`）。
12-01 02:22 UTC 确认热部署，正式运行包 SHA-256 为
`714f4b268a7b236b2260c6e60b0e815ec0a7e241bb3280a6e5eeef45ebdf4c96`。
在役模块 build ID 匹配发布包。原版 FFmpeg 7.0.2 H.264 硬解和硬转码
各 50/50，MMAP H.264 12/12 和 JPEG 4/4 的软解帧散列匹配参考。
正式 GE2D 模块临时复验六组矩阵拒绝、JPEG 量程、RGB565 和 NV12M。
恢复默认 NEON 后帧池归零，五项 HTTP 检查通过，v0.6.14 回退包已校验。
见 [GE2D 矩阵协商](validation-records.md#12-01-ge2d-矩阵协商)。

**此前在役：v0.6.14**（`c5821d43e39aa87f5a573e379791073d8627818c`）。
11-30 21:13 UTC 确认热部署，正式运行包 SHA-256 为
`b4931178c9a775735484b759e4501b498d0ecb116a8ec7a4617f368c912f4c0d`。
在役模块 build ID 匹配发布包，默认 NEON，H.264 槽位跟踪默认关闭。
原版 FFmpeg 7.0.2 H.264 硬解和硬转码各 50/50，MMAP H.264 12/12
和 JPEG 4/4 的软解帧散列匹配既有参考。在役包临时开启跟踪复验
B 帧尺寸切换、取消及重开，共交付 58 幅。帧池归零，五项 HTTP
检查通过，v0.6.13 回退包已校验。
见 [H.264 跟踪与复验](h264-regression.md#实机复验与历史证据)。

**此前在役：v0.6.13**（`27a7a3dd3ce760b9c415cccb9ad8f31a46a93f3c`）。
11-30 19:30 UTC 确认热部署，正式运行包 SHA-256 为
`fa6cc10dcb5e04d624cd03a60b7a86757d62f6b9d4caa830da8807da47e8716b`。
在役模块 build ID 匹配发布包。原版 FFmpeg 7.0.2 H.264 硬解和硬转码
各 50/50，MMAP H.264 12/12 和 JPEG 4/4 的软解帧散列与 v0.6.12 一致。
正式 GE2D 模块临时复验 RGB565 18/18 像素一致，H.264 和 HEVC 的
1080p→720p 标准 V4L2 共享链各 24/24。恢复默认 NEON 后帧池归零，
五项 HTTP 检查通过，v0.6.12 回退包已校验。
见 [RGB565 与缩放复验](validation-records.md#11-30-ge2d-rgb565)。

**此前在役：v0.6.12**（`03ed52221e7bdd1fd72de8e94fed2092103f882c`）。
11-30 16:20 UTC 确认热部署，正式运行包 SHA-256 为
`42b5577cc0de5ad915769db2fe7ad42cda8cdf20bd7e0760c55f860e88db5186`。
三个在役模块 build ID 匹配发布包。原版 FFmpeg 7.0.2 H.264 硬解和
硬转码各 50/50，MMAP H.264 12/12 和 JPEG 4/4 的软解帧散列匹配
候选。用正式模块临时启用 GE2D，四参考帧 1080p→720p GStreamer
链路交付 60/60，编码直读 60、复制 0。恢复默认 NEON 后帧池归零，
五项 HTTP 检查通过，v0.6.11 回退包已校验。
见[编码缓冲实机验收](validation-records.md#11-30-编码缓冲拆分与首次复制分配)。

**此前在役：v0.6.11**（`524098852224b53ef50452127c721f5e8656b16c`）。
11-30 11:05 UTC 确认热部署，正式运行包 SHA-256 为
`01136acedfaea99daeefbdc8cee06c3f72867438bfec206d761c3a7d59b84335`。
原版 FFmpeg 7.0.2 H.264 硬解和硬转码各通过 50/50，MPEG-4 通过
120/120 帧。正式 GE2D 模块复测 JPEG 默认量程、显式量程和 NV12M
复制及缩放，通过后恢复默认加载方式。帧池归零，五项 HTTP 检查通过，
v0.6.10 回退包已校验。见[量程复验](validation-records.md#11-30-ge2d-jpeg-默认量程)。

**此前在役：v0.6.10**（`0f873efb7133d5bbe55f4cadf8dc810c683fad7c`）。
11-30 07:00 UTC 确认热部署，正式运行包 SHA-256 为
`1790e4a94c8935084b1cbdcabaa388c53cb4e1f220dfb50607cdcbe515864a18`。
全 I 和带视频包标记的 B 帧共 120/120，通过像素、PTS 和 LAST/EOS。
原版 FFmpeg 7.0.2 H.264 硬解和硬转码各 50/50。三个在役模块
build ID、固件、回退包、五项 HTTP 检查与帧池归零均已核对。
见[全 I 尾帧验收](validation-records.md#11-30-mpeg-4-全-i-帧的待交付参考槽)。

**此前在役：v0.6.9**（`72a16d95e829c6a4fea2d2b4911394eda6c8cc74`）。
11-30 06:08 UTC 确认热部署，正式运行包 SHA-256 为
`ce8790e260ff3cee2687195d4734bc60a19f94d98eb185a9725de9bb8e8d6557`。
MPEG-4 交付 120/120 帧，通过逐帧像素、PTS 与 LAST/EOS 复验。
原版 FFmpeg 7.0.2 H.264 硬解和硬转码各 50/50。三个在役模块的
build ID、固件与回退记录、五项 HTTP 检查及帧池归零均已核对。
见[视频包标记验收](validation-records.md#11-30-mpeg-4-b-vop-视频包标记修正)。

**此前在役：v0.6.8**（`8070e19105e6d8de128882238c16cc70f9e6bbeb`）。
11-30 01:06 UTC 确认热部署，正式运行包 SHA-256 为
`4ff5fcbbbe7b24e6561296a1ab4f275753d9ccd3570100367f0854d34373c6b2`。
三个在役模块 build ID 匹配发布包。原版 FFmpeg 7.0.2 硬解及硬转码
各 50/50，变码率硬编 90/90 帧经独立软解核对，码率观测窗口为
1.001 秒。五项 HTTP 检查通过，帧池归零，v0.6.7 回退包已校验。
见[码控验收](validation-records.md#11-30-编码目标切换与码率窗口)。

**此前在役：v0.6.7**（`66c1ceb9a85220dbb41e8edc6cef3a28f43d2b45`）。
11-29 23:26 UTC 确认热部署，正式运行包 SHA-256 为
`79728d131e640897d43982e1b59bdeba313cf689ab49866cd349b8eae01c1713`。
三个在役模块 build ID 匹配发布包。VC-1 原始样片在 176×144 和 320×240
分别交付 15/15 和 30/30 个显示事件，像素散列、PTS 和场序通过。原版
FFmpeg 7.0.2 硬解及硬转码各 50/50，五项 HTTP 检查通过，帧池归零。
v0.6.6 整包和固件回退状态已校验。
见[尺寸与原始样片验收](validation-records.md#11-29-vc-1-advanced-176144-协商)。

**此前在役：v0.6.6**（`7fad8f169603e4525dfc7fa14f17e6cff4553aaf`）。
11-29 23:04 UTC 确认热部署，正式运行包 SHA-256 为
`ba26d57b1858ece6b3aa92fdafd8b8e111ed8632e4caa5e50bf2387f28291924`。
包内解码模块与实机候选一致，三个在役模块 build ID 匹配发布包。
1080i VC-1 13/13 帧的像素散列、PTS 与场序均通过。原版 FFmpeg 7.0.2
硬解和硬转码各 50/50，五项 HTTP 检查通过，帧池归零。v0.6.5 整包
和固件回退状态已校验。见[隔行验收记录](validation-records.md#11-29-vc-1-advanced-隔行与场序)。

**此前在役：v0.6.5**（`48c2b7cde8bcec7bad1f82fa60a141d5bbefe402`）。
11-29 21:53 UTC 确认热部署，正式运行包 SHA-256 为
`9a1b872f3c65f5c59bd98e830600ba1fd3a163165463c74e3c58c36bcb51aa8f`。
三个在役模块 build ID 匹配发布包，MPEG-4 B-VOP 30/30 帧的像素及 PTS
通过。原版 FFmpeg 7.0.2 硬解 50/50 帧哈希一致，硬转码 50/50 帧经独立
软解，最低单平面 PSNR 为 40.08 dB。五个持久容器和五项 HTTP 检查通过，
解码帧池归零。v0.6.4 整包与固件回退状态已校验。
见[验收记录](validation-records.md#11-29-mpeg-4-图像与时间戳匹配)。

**此前在役：v0.6.4**（`5e83ba13bfc16f250df7fba0c87fce5460af7579`）。
11-29 20:26 UTC 确认热部署。正式运行归档 SHA-256 为
`3158976305ad7b9d6d5f4cbce1794a3010c4d7220ac374687f89b35c78dbacbb`。
可选 GE2D 模块与实机候选逐字节一致。生产默认 NEON，三个在役模块
build ID 均匹配发布包。原版 FFmpeg 7.0.2 硬解 50/50 帧哈希一致，
硬转码 50/50 帧经独立软解，最低单平面 PSNR 为 40.08 dB。三个服务、
五个持久容器及五项 HTTP 检查通过。确认保留 v0.6.3 整包及固件状态后
撤销部署回退定时器。见[解码缩放与恢复验收](validation-records.md#11-29-解码缩放异常交付与同一文件描述符恢复)。

**OpenList 当前在役：`openlist-onecloud:v4.2.10-4`**。
12-02 16:52 UTC 确认生产切换，后端为 `2bb485e9fe526690ca3dbd8f59c2c81fd5d17998`，
镜像 ID 为 `sha256:da2cd6cc7f4400098ec634fd5b408189d86825ea85b812f021603879c8ae777a`。
正式镜像隔离实例的三个 Local 挂载并发请求 24 张冷缓存缩略图，23.61 秒
全部返回，采样的 FFmpeg 或 ffprobe 子进程峰值为 1。生产 API 和五项 HTTP
检查通过，帧池归零。v4.2.10-3 镜像、Compose 与数据备份已校验。
见[批量验收](validation-records.md#12-02-openlist-视频缩略图批量限流)。

**此前 OpenList 在役：`openlist-onecloud:v4.2.10-3`**。
12-02 15:25 UTC 确认生产切换，后端为 `ccc299ad3dcc3188d7887f11e017b72bd7671fdf`，
内嵌前端为 `1b8dac5149587d3b993e9312c99a915f5a3c1ae1`，镜像 ID 为
`sha256:564836ba0dc39cd49c15321922a1f4cf07e4063763ce93d2d37c337ed5e7fd6c`。
Local 视频缩略图默认尝试 V4L2 硬解，与本机 HLS 共用设备名额。正式镜像
隔离验收通过 H.264、HEVC、缓存命中及 HLS 占用时软解回退。切换后 OpenList
初始化 API、五项 HTTP 检查与驱动空闲状态通过，v4.2.10-2 镜像、Compose 与
数据备份已校验。见[视频缩略图验收](validation-records.md#12-02-openlist-视频缩略图硬解)。

**此前 OpenList 在役：`openlist-onecloud:v4.2.10-2`**。
11-30 08:22 UTC 完成生产复查，后端为
`ef02f35a99703a892088f2fd3d83a964cb66e8f5`，前端为
`1b8dac5149587d3b993e9312c99a915f5a3c1ae1`。运行镜像 ID 为
`sha256:6390f9ab5e3046a310bd38ed086b0d6475a8d11ab3e79dc97bf29bfe07ce2ef3`。
五项 HTTP 检查通过，`v4.2.10-1` 镜像、配置与数据备份已校验。
见[AAC 分块时序与取消验收](validation-records.md#11-30-openlist-aac-分块时序与硬件取消)。

**此前 OpenList 在役：`openlist-onecloud:v4.2.10-1`**。11-29 20:48 UTC
确认生产切换。后端为 `e52682377dba1ee0bbe6bf05c70b5a2d6bdd9071`，
内嵌前端为 `1b8dac5149587d3b993e9312c99a915f5a3c1ae1`。运行镜像 ID 为
`sha256:8c8a0b034ba825a76e2807bc7960398cd517cc67fa8ca94d9718947f61904dbd`。
生产实例内后端、FFmpeg 和 ffprobe 与发布清单匹配，五个持久容器及
五项 HTTP 检查通过。保留原镜像及经校验的配置和数据备份。
见[发布镜像验收](validation-records.md#11-29-openlist-自动构建与-wanos-验收)。

**此前在役：v0.6.3**（`c3af9a5375c56229401ad542c43e25b3ad5068ca`）。
11-29 19:15 UTC 确认热部署。正式运行归档 SHA-256 为
`d2e5fa9b4c911b168c3a55c4dd95cbc45fc8f5e4ed660090a44e38e4ac6198ed`。
三个默认加载模块的 build ID 与发布包匹配，原版 FFmpeg 7.0.2 硬解
50/50 帧哈希一致，硬转码 50/50 帧经独立软解，最低单平面 PSNR 为
40.08 dB。三个服务、五个持久容器及五项 HTTP 检查通过。
保留 v0.6.2 整包与固件回滚状态。见[启动失败重试](validation-records.md#11-29-解码器启动失败与同一会话重试)。

**此前在役：v0.6.2**（`f80b9b3c2147ff8a8363a3e8b2ef57b22d706cfc`）。
11-29 17:06 UTC 确认热部署，正式运行归档 SHA-256 为
`788d6cfc100e7ca3993fd18f540d8003f33cbd5af5d22172c6eaf9c6f57cdc8f`。
四个模块均与 v0.6.1 字节一致。服务重启后，三个默认加载模块的 build ID
与发布包匹配，生产使用默认 NEON。原版 FFmpeg 7.0.2 硬解 50/50 帧哈希
一致，硬件转码 50/50 帧经独立软解，最低单平面 PSNR 为 40.08 dB。
三个服务、五个业务容器及五项 HTTP 检查通过，启动文件和系统 FFmpeg
哈希一致。保留 v0.6.1 整包及固件回滚状态，完成复核后撤销回退定时器。
共享转码长测见[验收记录](validation-records.md#11-29-v062-共享转码与-cma)。

**此前在役：v0.6.1**（`9250a7ba6dd8f300b04dc85909f47671eb493b28`）。
11-29 15:41 UTC 确认热部署。正式运行归档 SHA-256 为
`96ac7b2c940f2fbdeba42ee9fabf45242c07ec4253861d185cc92095c428d2c3`，
与设备暂存归档一致。首次切换后设备端冒烟通过，主机复核超过回退窗口，
独立定时器恢复 v0.6.0 并通过业务检查。复部署完成外部内容校验后撤销定时器，
保留了 v0.6.0 整包和固件回滚状态。

服务重启后，三个默认加载模块的 build ID 匹配发布包。生产使用 NEON，
GE2D 与连续 CAPTURE 需显式启用。原版 FFmpeg 7.0.2 硬解 50/50 帧哈希一致，
硬件转码 50/50 帧可独立解码，最低 Y/U/V PSNR 为 42.04/40.30/40.08 dB。
编解码服务、Docker、containerd、原五个业务容器及五项 HTTP 检查均通过。
启动文件及系统 FFmpeg 哈希通过复核。可选 GE2D 与码控试验见
[候选验收](validation-records.md#11-29-v061-动态切换与恢复候选)。

**此前在役：v0.6.0**（`ddc91a98bfdafcb00f16c249385c658f83aa2a2a`）。
11-29 13:37 UTC 完成正式包热部署。发布运行归档与设备暂存归档逐字节一致，
SHA-256 为 `f73138f7038b7c80db97d41ef6c98976518489aec0deeb92551e5b8e8cb40d12`。
固件、Overlay 和 unit 校验一致后原子交换完整安装目录，保留 v0.5.0
整包及固件回滚状态。服务重启后，三个加载模块的 build ID 匹配发布模块，
生产默认使用 NEON，GE2D 与连续 CAPTURE 均关闭，解码池归零。三个服务 active，
原五个容器运行，五项 HTTP 200。官方 7.0.2 硬解 50/50 帧哈希一致，
硬件转码 50/50 帧可独立解码，Y/U/V 最低 PSNR 分别为 42.04/40.30/40.08 dB。
启动文件和系统 FFmpeg 校验一致。实机连续 CAPTURE 的 opt-in 验收见
[验证记录](validation-records.md#11-29-连续-capture-与独立恢复验收)。

**此前在役：v0.5.0**（`77b3dbf48ab75f2d73e5648f14f587d7689925b0`）。
已按整包热升级，标签发行运行归档与安装所用归档逐字节一致，SHA256
`d4868720a94e7155c8e18329268e5e8fda8f8dc0032ceefbac59144d613032d7`。
服务重载后包内校验通过，三个服务 active、五个业务容器运行、四项 HTTP 200，
解码池归零。默认 NEON、GE2D 关闭，未更换启动文件或业务 FFmpeg。
见[正式包部署验收](validation-records.md#11-28-v050-正式包部署验收)。

11-29 连续CAPTURE临时测试后，恢复命令曾段错误，codec未重新加载，Docker
因崩溃触发启动限流。随后保存现场、重启原codec和Docker服务，再启动原五个
容器；未重启系统、未升级生产安装包。10:31 UTC前后连续两轮核对65个安装
文件、默认NEON/GE2D关闭、pool0、三个服务及五容器正常，四项业务与终端
HTTP200。故障core已在工作机保全并定位至containerd启动加载器的非法重定位
写入，最初破坏来源仍未确定，不能把服务恢复算作可靠性根因闭环。
当时的新连续CAPTURE候选尚未硬件验收，详见[运行时取证](validation-records.md#11-29-生产恢复与加载器-core-取证)。

以下段落保留升级前的历史快照。

取消/显示事件候选已完成临时实机验收：VC-1 `15/15`、`30/30` 与 WMV3 `5/5`，
完整输入/输出时间戳、单缓冲、两种取消顺序+重开与并发 STOP/STREAMOFF 通过；
随后恢复原生产模块，三个服务、五业务容器与四项 HTTP 200 正常，`pool_bytes=0`。
候选尚未替换生产整包；历史整机失联因果仍开放。详见
[完整事件与取消验收](validation-records.md#11-28-完整显示事件与命令停机验收)。

**11-28 13:36 UTC 重启恢复已核对**：此前 WMV3 取消矩阵中断、SSH 不可达，
用户重启后重新连通。生产三个模块均已加载，安装文件 SHA256 与测试前一致；
`meson8b-vcodec` / `containerd` / `docker` 为 active，五业务容器运行、四项 HTTP
均 200，`pool_bytes=0`。本轮未重新加载候选或重跑取消测试；取消故障根因与
恢复矩阵仍未闭环。详见[FOURCC 复验与中断](validation-records.md#11-28-vc-1-fourcc-复验与取消矩阵中断)。

2026-11-27 UTC最后核对的精确来源。用户重启后验证恢复；后续Tailnet故障期间
本地网页正常，远程现已恢复，链路根因仍未闭环。本文是部署记录；新设备按
[安装指南](installation.md)，历史版本按[验证记录](validation-records.md)复核。

22:22 UTC后的故障状态：根分区因ext4校验错误保持只读，Tailscale SSH命令
失败，现有备用终端可用。临时GE2D已卸载，原模块按SHA256恢复NEON；
OpenList通过原freezer解冻，四项HTTP200恢复。运行时缓存/直接读取差异页
已保全，定向释放两个文件缓存后containerd恢复。11-27 02:01 UTC核对时，
containerd元数据临时使用RAM副本，Docker、原五业务和四项HTTP200已恢复；
更新后的元数据另存SSD和设备外校验备份。根分区仍只读，codec模块为手动
加载，自动加载unit处于inactive，不能把这个临时恢复视为正常部署验收。
下表只记录安装来源；硬件实验继续暂停，无救援入口时不重启设备，见
[故障现场](validation-records.md#11-26-根分区只读与缓存字节差异现场)。

11-27 完成 30 分钟主机侧只读健康轮询（30 轮 HTTP 200、6 轮 SSH 正常）并再次
复核设备状态不变。工作机随后补齐解码器导入 DMA-BUF 栅栏等待并消除无 padding
导入缓冲与稳态 MMAP 暂存面的冗余 CPU 访问/清零，通过 150 项主机测试、
严格 checkpatch、3 项故障注入及 5.15.79 ARM 外部/additive 双构建；之后又在
工作机完成 #14 编码器多平面 DMA-BUF 32 位边界校验与 JPEG 会话 CMA 缩减，
并补齐 #32 同 fd 重开清零旧缩放几何与 GE2D `PREPARE_BUF`/`CREATE_BUFS` ioctl。
并行核对 `make test`（152 项主机测试 + ASan/UBSan + 文档检查）、严格 `checkpatch.pl`
及 5.15.79 ARM 外部/additive 双构建；之后继续在工作机完成 #24 码控测量上限修正
（首帧 IDR 沿用 `qp_max` 且 `qp_min` 高于 32 时与 P 限幅共享 `venc_rc_p_ceiling()`）、
#15 首 slice 禁止 `dependent_slice_segment_flag` 校验与 #16 禁止 `y == 0` 的 `GN=0`
GOB 头校验。各批候选当时均未部署实机，在役模块与参数保持 `2fea36e` 恢复状态，见
[解码同步候选](validation-records.md#11-27-解码器-dma-buf-栅栏与-padding-清理)、
[编码 CMA 与 DMA 边界候选](validation-records.md#11-27-编码器-dma-buf-边界与-jpeg-cma-缩减)、
[缩放重开与创建缓冲候选](validation-records.md#11-27-同-fd-重开清零与-ge2d-create_bufs)
与[码控/HEVC/H.263 边界候选](validation-records.md#11-27-码控上限测量与-hevch263-切片边界)。

11-27 后续已完成上述候选（#14/#15/#16/#24/#32）实机 Stage 1（默认 NEON）与
Stage 2（临时加载 `meson8b-ge2d.ko` + `capture_ge2d=1`）验收；验收期间定位并修复
同 `fd` 停流后未及时清零 `sess->capture` 与 `sess->dpb_size` 的问题，通过
153 项主机测试、严格 `checkpatch.pl` 与 5.15.79 ARM 外部/additive 双构建。
目标机已于此前恢复可写根分区及启用 `meson8b-vcodec.service`，在保留 `2fea36e`
设备外校验备份后，升级部署本轮默认 NEON 运行包并完成部署后复验与业务健康核对
（五容器运行、四项 HTTP 200、`pool_bytes=0`、生产 GE2D 继续关闭），详见
[停流清零与阶段一/二验收](validation-records.md#11-27-停流缩放清零修复与阶段一二实机验收)。

随后完成 #31 GE2D 扩展格式、色彩矩阵、翻转/旋转、缓存 `capture_stage` 与二阶段
`ABGR32/RGBA32/ARGB32` + `BLEND_CONST`/`BLEND_OVER` 实机临时验证，并补齐 #7
1080p 300 帧官方 FFmpeg 7.0.2（`0.857×`）与单引擎基线测量（测试后均已卸载
`meson8b-ge2d` 并恢复在役默认 NEON、原业务容器与四项 HTTP 200 正常，
`pool_bytes=0`；1080p 下 `tailscaled` 持续写爆 syslog 导致高负载并曾记录一次
`eth0` `NETDEV WATCHDOG` 复位，生产 GE2D 与 1080p 持续压测继续保留关闭），见
[GE2D 扩展实机验收](validation-records.md#11-27-ge2d-格式色彩矩阵翻转旋转与缓存暂存验收)
与[1080p 拆解与 alpha 混合验收](validation-records.md#11-27-1080p-阶段拆解ge2d-alpha-混合与网络超时现场)。

11-28 随后在工作机与目标机临时加载下完成 P1/P2/P3 增量修复与有界验证：#31
GE2D `BLEND_OVER` 补齐 `SRC2` 反向标志与 `90/270` 两遍中转（7 项翻转/旋转/DMA-BUF
混合与 11 项 alpha 检查全通过）；#8 锚定 `drain_work` 静默基线后 `MPEG-2` 150 帧
B 帧流三轮 `150/150` 且哈希全一致；#16 完成 720p no-slice 15/15 与缺失/损坏固件
恢复；#10/#11 修正 `MPEG-4` `MESON8B` 工作区（B 帧 `vflip`/`testsrc2` 28/30 无全零帧，
保留 `testsrc-q2` `my>=12` 与 `48/50` 尾帧边界）；#30 新增 `V4L2_PIX_FMT_JPEG`
（`meson8b_jpeg.bin` + `PSCALE` + `ROTATE`）实机通过 9/9 像素验证。工作区已同步
[内核补丁](../patches/0001-meson8b-runtime-codecs.patch) 并通过双构建；目标机测试后
已清空临时文件与 `meson8b_jpeg.bin`、`meson8b-ge2d.ko`，生产在役模块保持下表
已部署默认 NEON 版本及全部五业务容器正常，详见
[11-28 实机验证记录](validation-records.md#11-28-ge2d-旋转混成格式尾帧与独立-jpeg-实机验证)。

随后完成 #14/#32 稳态导入 DMA-BUF 零 CPU padding 复用与 GE2D 多遍单次复位优化，以及
#15 HEVC tiles 组合实机验证（多 slice、854×480 非 CTU 裁剪、非均匀网格、慢消费回压、
`720p->854x480` 动态切换及两种 `STREAMOFF` 顺序+重开 6 组 56/56 零像素误差，60 帧
1080p DMA-BUF `convert_ms` 稳态 `1341 -> 1225 ms`）；并补充 #8（5 轮 `150/150` + 回压/`STREAMOFF`）、
#16（`720p`/`1080p` `-threads 1`、回压/`STREAMOFF` 与 FFmpeg 7.0.2 `h263_v4l2m2m`）、
#30（`SOF2` 拒绝与 `JPEG->H264`）、#31（9/9 纹理混合与取消）、#14/#32 `1080p->720p` 共享转码
（60/60 `wall_ms=6342` `direct=60`）、#9/#17/#10/#11/#24 复核及 P3 源码/UAPI 审计，并补全 #15 **HM 多 dependent slice + tiles 混合**实机全平面逐帧精确验收（B 帧非均匀 `2×2` `640×384`、非 CTU 裁剪 `854×480`、非均匀 `3×2` `720p`、`CAPTURE_BUFFERS=4` 回压、双顺序 `STREAMOFF`+重开与 `720p->854x480` 动态切换全一致）；
临时模块与覆盖文件已全部卸载清理，生产保持上表在役 NEON 状态、五业务容器与四项 HTTP 200 健康，详见
[11-28 稳态清理与 HEVC tiles 记录](validation-records.md#11-28-稳态-dma-buf-清理与-hevc-tiles-组合验证)、
[11-28 P1/P2/P3 补齐实机验证与一手源码审计](validation-records.md#11-28-p1p2p3-补齐实机验证与一手源码审计)
与[11-28 #15 收尾验收](validation-records.md#11-28-15-hevc-tiles-与多-dependent-slice-混合收尾验收)。

后续工作机与目标机临时加载推进 #9/#10/#17 共享 LMEM 尾帧交付与 #10 `DEC_CMD_STOP -> START` 恢复修复：在临时加载下已通过 WMV3 `5/5`（含 `CAPTURE_BUFFERS=1`、`0.188 s`）、MPEG-4 `ip-1f` `1/1`、`ip-50f` `50/50`、`mpeg4-ip` `30/30`、`mpeg4-b` `30/30`（含 `CAPTURE_BUFFERS=1` 与双 `STREAMOFF`+重开）、闭环 GOP `DEC_CMD_STOP -> DEC_CMD_START`（`SPLIT=13` `30/30` 哈希一致、`0.156 + 0.119 s`）及 `MPEG-2`/`H.264`/`H.263`/`MJPEG`/`HEVC` 无回归，并定位 #11 为 `vmpeg4_mc_5` B-VOP `resync_marker` 边界（`-threads 1` 与 `-ps 500` 均 `30/30` 零误差）；测试后已卸载临时模块并恢复在役默认 NEON，设备在用户重启后保持在线健康，`VC1G`（`SA00040`/`SA00050`）后续完整事件与取消矩阵已由上述最终候选通过，生产整包发布仍待闭环，详见
[11-28 LMEM 尾帧候选实机与中断记录](validation-records.md#11-28-lmem-尾帧交付候选与-p0-现场记录)。

| 组件 | 当前记录 |
| --- | --- |
| 内核 / boot DT / CMA | 原版5.15.79-meson；启动文件未替换，CMA64 MiB。 |
| 当时正式版 | v0.4.0，源码`89dd558cd7cd1c8dc757ab9ec7e6f63b805e201f`；原安装及回滚资料保留。 |
| 已部署开发驱动 | 完整运行包（含 #14/#15/#16/#24/#32 与停流缩放清零修复），默认NEON、GE2D关闭；单平面与双平面连续 NV12M/NV21M 直接读取已启用。 |
| OpenList 镜像 | `youngsx/openlist-onecloud:v4.2.10-official-ffmpeg-a845b34-clean`。 |
| 镜像内应用代码 | Backend `6c77764f6e940c218f08576ae67782376467d54c`；frontend `a845b348e7967e4a76f2ef07b9e840709def96cf`。后端后续提交为文档更新。 |
| FFmpeg | OpenList镜像保持官方底座8.1.3、字节未改；新运行包附官方原版7.0.2独立工具，启用HLS输入，不替换宿主或容器FFmpeg。 |

## 升级前模块 SHA256

| 文件 | SHA256 |
| --- | --- |
| meson-vdec.ko | `3b6308f0ce7ecb2fa57a2ebf1f8567dd2d9cfb638d55eb47f47431d79f8fba38` |
| meson-venc.ko | `e6b1aa08d4c071f1b0507f9303dbca7f8d25bd3e6660a36133a02bba530e9595` |
| meson8b-runtime.ko | `e88dd31947056dcc416357ac25cfdbd1eb99a43d53d5c4e65a6be3e1b28c1b02` |
| runtime overlay | `72dbf9f078273ccc21f4aa90cedfa990857ee16017ecd261ccace6225474f03e` |

后续按用户“每步完成都部署最新”要求，将单平面NV12增量正式安装为
`6925c3f`，102幅编码复核及H.26450/HEVC10冒烟通过，新state在设备外校验。
再完成GE2D→编码共享DMA-BUF入口`f053ed2`，7组47幅内容/顺序/质量通过，
35幅编码直接读取、12幅非整宏块高度按预期复制。该增量仅改客户端/测试，
包更新前核对所有模块/固件字节不变，未再次重启业务；对应客户端已部署。
现有原五容器及另一个无关容器均保留，四项HTTP200、unit enabled/active、
26个启动文件及containerd状态核对通过，GE2D测试模块已卸载、帧池归零。
具体版本/失败与恢复边界见[共享交接记录](validation-records.md#11-26-ge2d-到编码器共享-dma-buf-交接)。

再完成并保留`926d0c0`实际缩放入口，9组47幅完整软解/顺序/独立bilinear
全平面质量通过，41幅直接读取、6幅非整宏块高度复制；覆盖1080p→720p、
非等比/四倍缩小、裁剪宽、同fd重开与JPEG。模块/固件字节未改，包与客户端
刷新无须再重启业务。临时GE2D已卸载，默认NEON、原五业务/四项HTTP200、
26个启动文件、原state与containerd状态通过。未加入decoder或证明完整链
收益，见[缩放交接记录](validation-records.md#11-26-ge2d-缩放后共享编码输入)。

最新`a6f3fc8`补齐真实decoder→GE2D→共享NV12M→encoder诊断入口，独立解码
缩放24组272幅及完整共享转码18组172幅内容/顺序/质量通过，后者编码输入
copied/copy_ns=0。两组尺寸切换48幅的854→320段仍未通过参考质量/顺序，
相位实验未改善并已撤回。正式内核/固件字节未变，运行包和客户端已保留
部署，GE2D关闭；各批测试恢复原业务、HTTP、启动文件/state和containerd
状态，见[真实链与失败边界](validation-records.md#11-26-真实解码缩放与共享编码交接)。

`2fea36e`随后定位并修复该滤波缺口：补厂商首样本重复计数，decoder272幅
和真实共享转码244幅完整内容/顺序/全平面质量通过，含原失败比例/尺寸
切换。完整包与修复的可选GE2D已部署保留；正式三个模块/固件字节未改，
GE2D继续关闭。OpenList曾超过首次HTTP等待窗口，后续轮询及完整健康核对
通过，containerd启动/重启计数未变，见[首样本修复](validation-records.md#11-26-ge2d-滤波首样本重复修复)。

此前13:19 UTC升级并保留`20220a8`完整包，原`7991ba4`包/state/固件87项
先设备外校验备份。默认NEON16组600/600精确、MJPEG9幅全平面及两种提前
关闭通过；编码22组185幅顺序/全YUV质量通过，含四种DMA-BUF导入。官方
7.0.2直接/CPU缩放转码各60/60，另小尺寸视频50/50加AAC/HLS完整时间线
通过。完整包/固件、unit enabled/active、五容器、四项HTTP200、帧池归零、
GE2D关闭和26个启动文件哈希通过，containerd累计重启数未变。新state已
另存设备外，回退timer已取消；无重启或GE2D验收。完整范围见
[本次部署](validation-records.md#11-26-main-20220a8-部署验收)。下文是此前版本的历史快照，
其中“当前包”按对应日期/源码理解。

[11-25重启后验收](validation-records.md#11-25-重启后格式修正与-ge2d-验收)记录此前修复及各自二进制范围；
最新包的独立复验见下文及[MJPEG修正记录](validation-records.md#11-25-mjpeg-滤波与输入边界)。
H.263四份三图短流（baseline、PLUS、自定义尺寸、UFEP续帧）全部3/3且顺序/
YUV通过；H.264 50/50与1080p 300/300、HEVC small/crop各10/10及1080p
30/30复验一致。S805 SAO scratch修正让均匀/非均匀tiles分别4/4、3/3逐帧
精确一致。16槽DPB 32/32、CRA接入24/24、开放GOP 36/36通过；裁剪切换
使用独立libde265的每图真实尺寸参考与原生客户端为33/33精确一致。

GE2D独立修正已完成GREY、NV12/NV12M复制/裁剪、常量平面缩小与DMA-BUF
有界检查；显式decoder接入原生客户端small/裁剪/1080p累计400幅精确一致，含H.264
300/300；取消逐字节FNV读取后300幅交付约7.27 s。原版FFmpeg低缓冲提前
结束、八缓冲HEVC1080p出现CMA不足。水平缩放分段修正后，两组纹理输出与独立
bilinear的质量比较已完成；完整标准转码链仍未验收。GE2D只做临时加载，正式运行包仍为三个模块、默认NEON，不启用它。

当前HEVC池按SPS上限加一个交付槽，典型1080p内部参考面由24降至18 MiB。
正式NEON14组250/250内容及两种提前关闭顺序通过；两槽DPB1为6/6精确。
候选GE2D的HEVC1080p→720p曾30/30精确，但正式重复验收进程SIGSEGV，
恢复服务先遇工具包校验失败，随后重复哈希又一致、差异原件未取得。已按
原清单恢复工具字节和NEON服务，保留GE2D失败与未知根因，不继承候选通过。
此前包Host与ARM/package CI通过，详见[帧池记录](validation-records.md#11-25-hevc-sps-帧池预算)。

11-26当前包修正显式GE2D帧池的缓存别名，CPU回退读取coherent映射；默认
NEON路径保留。候选GE2D原生16组600/600精确、MJPEG回退9幅内容通过；官方
FFmpeg三条缩放链90幅及重加载后的两次HEVC共60幅逐帧精确，未再遇工具
校验异常，但历史崩溃根因仍不认定闭环。正式安装默认NEON16组600/600
精确、三组MJPEG9幅全平面及两种提前关闭通过；恢复后H.26450/HEVC10精确。
包校验、unit enabled/active、五容器、四项HTTP200、帧池归零及26个启动文件
哈希不变。当前源码130项主机/干净源码包测试与ARM双构建通过，GE2D继续
只作临时验收，不代表完整转码或实时收益。见[coherent帧池记录](validation-records.md#11-26-ge2d-coherent-帧池)。

11-26随后部署编码参考面预算修正：720p两张NV12参考面减少约3.36 MiB
CMA。正式19组148幅编码顺序/全YUV质量及两条NEON转码各60/60通过，完整
63项包、服务/五容器/四项HTTP200、帧池归零及26个启动文件哈希不变。当前
131项主机/干净源码包测试与ARM双构建通过。GE2D完整转码仍因CMA或低缓冲
短输出失败，未达到实时目标，详见[编码预算记录](validation-records.md#11-26-编码参考面预算与完整转码边界)。

最新包把显式GE2D的MMAP采集改为缓存普通内存和共享3 MiB中转面，避免
1080p20个采集缓冲占约60 MiB CMA；DMA-BUF仍直接写入。候选600幅精确，
含73幅真实连续DMA-BUF导入；官方7.0.2及镜像8.1.3的直接转码和CPU缩放
转码各60/60内容通过，7.0.2重加载再测各60/60。正式包默认NEON600/600精确、
MJPEG9幅和两种停流通过，包校验/五容器/四项HTTP200/帧池归零及启动文件
哈希不变。133项主机/干净源码包和ARM双构建通过；实时目标、硬件缩放、
音频/HLS仍未完成，生产GE2D关闭。见[采集内存记录](validation-records.md#11-26-ge2d-采集内存与官方转码)。

编码复验覆盖11种支持的输入布局、1080p、GOP/强制IDR、多slice、同fd重开、
VBR、峰值/CPB及SAR，独立完整软解/YUV通过；BGR24按既有接口拒绝。两路
720p及两路1080p各12幅也通过，不能扩大为任意多路或实时吞吐保证。

自然HEVC EOS握手修正已随当前包部署，串接两段20/20、三段30/30均精确
一致；不代表所有序列组合通过。仍开放：WMV3为3/5，MPEG-4两份30幅流为28/30。1080p60幅解码→编码约2.82 s，完整
软解60/60与YUV质量通过，未达1.3×实时，音频/HLS与GE2D端到端收益未验收。

当前包修正MJPEG的色度stride/容量与PSCALE unity滤波，十组SOF0的归一化
4:2:0/4:2:2/4:4:4共30/30顺序/全平面质量通过，含320×240、854×480和1080p。
正式包五类错误输入拒绝、两种提前关闭顺序通过；SOF1、渐进、灰度和重复
采样因子布局仍不支持。原版FFmpeg复验H.26450/50、HEVC10/10、tiles4/4和
自然EOS20/20精确一致；该driver提交的Host与ARM/package CI通过。

用户重启时`30989c8`自动加载成功，四项HTTP200；随后升级并保留当前包。
最近完整健康检查：unit enabled/active、五容器运行、四项HTTP200、帧池归零、
26个启动文件哈希未变。此前旧格式临时试验后SSH断连，用户确认本地网页正常，
并安排修复远程链路；轮询恢复后已完成上述正式包验收和服务刷新。上次journal不可用、
pstore为空，不据此排除或确认旧内核故障；本次局域网正常的链路故障独立记录。
没有由代理重启、更换内核/boot DT或调整64 MiB CMA。

后续`b8c37a8`/`8d7ad11`格式协商候选已完成主机/ARM和两套原生矩阵，但
官方8.1.3重复测试中containerd异常、OpenList停止，故本次没有替换在役包。
已取消实验timer并恢复默认驱动、containerd及五容器，四项HTTP200、完整包
校验、两个视频节点、帧池归零、GE2D关闭及启动文件哈希不变。故障时二进制
哈希异常随后又一致，根因未知；不把单次恢复当稳定性闭环。
当前仍为表中`7991ba4`，见[格式协商边界](validation-records.md#11-26-解码格式协商边界)。

后续编码DMA-BUF同步修正`48a41e3`/客户端`7673d62`同样只完成工作机
136项回归与ARM构建，未安装或加载实机。生产包没有继承该同步修正的
验收，范围见[同步事务记录](validation-records.md#11-26-编码-dma-buf-同步事务)。

decoder GE2D独立缩放候选`06504f3`/客户端`834b7e3`也只在工作机验证，
没有安装。138项回归与ARM构建不等于真实缩放内容/吞吐通过；本轮未重查
实机健康，生产来源仍沿用表中记录，见[缩放候选](validation-records.md#11-26-decoder-ge2d-缩放候选)。

后续`dcbc890`修正CAPTURE转换失败时丢失LAST/EOS和图片元数据，仅完成139项
主机/独立源码包回归与ARM双构建，未安装或连接实机。新硬件实验继续暂停，
在役健康未重查；该修复不关闭历史少帧或运行时异常，见[结束边界记录](validation-records.md#11-26-capture-转换失败的结束边界)。

`e4d73b1`随后修正显式GE2D把DMA-BUF同步/映射错误掩盖为CPU回退成功的问题，
139项Host/独立源码包与ARM双构建通过，仅为离线候选。未连接或安装实机，
生产状态不继承该验证，见[同步错误传播](validation-records.md#11-26-decoder-capture-同步错误传播)。

独立GE2D M2M的`4e426d6`候选新增有界导入fence等待，139项Host/独立源码包与
ARM双构建通过，未连接或安装实机。生产GE2D仍关闭，未新增真实导出器或
内容/性能验收，见[fence记录](validation-records.md#11-26-ge2d-导入缓冲-fence)。

后续`d972b87`只扩展工作机音视频/HLS验证入口与原版ARM工具配置；142项
Host/源码包及软件HLS检查通过。没有安装工具或修改驱动，生产未继承新的
音频/HLS验收，范围见[工具记录](validation-records.md#11-26-音视频-hls-验证入口)。

12:34 UTC再次只读复核：在役仍为`7991ba4`，包校验、五容器/四项HTTP200、
两个节点、帧池归零、GE2D关闭与26个启动文件哈希通过；containerd启动/
累计重启计数未变。46份旧封存journal经设备外逐文件SHA256归档并在设备
重验后清理副本，根分区普通可用空间约603 MiB。现有被动观测器限时运行
六小时并已取得新样本；硬件实验仍暂停，见[取证复核](validation-records.md#11-26-存储余量与被动取证复核)。

当前与升级前`799d2cc`、`ffddcf0`、`39703c7`、`41773bb`、`f581f98`、`de20e87`、`042573f`、`b33e48e`、`30989c8`、`1cf0e71`完整包/固件state已有设备与外部
构建机的SHA256备份，更早资料保留。新state位于持久系统分区；未演练整包
降级。`remove-autoload.sh`不自动切回旧驱动。原始材料仅本地校验归档，无永久
公开附件；恢复入口见[安装指南](installation.md)和私有[迁移清单](workspace-migration.md)。

此前`ca0d320`单平面NV12 DMA-BUF直接读取仅临时更换encoder完成23组166幅
内容/计数检查，已恢复上表`20220a8`，GE2D关闭。新分支未正式安装，严格
位流等价和完整转码收益未证明，范围见[交接记录](validation-records.md#11-26-单平面-nv12-dma-buf-直接读取)。

更早的安装记录移到[历史部署](history/deployments-through-v0.4.md)，其中的
“当前”“最终”只对应当时版本。
