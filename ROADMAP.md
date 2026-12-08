# 后续开发

2026-11-29 的开发清单纳入 GitHub 的 23 个 issue。
可选 GE2D 共享转码已通过 1080p→640×360 的 H.264 与 HEVC 各 1800 帧，
墙钟分别为 45.92 和 49.20 秒。全局 `CmaFree` 曾采样至 0 KiB。
详见[长片和 CMA 验收](docs/validation-records.md#11-29-v062-共享转码与-cma)。
能力、精确部署来源和版本结论分别见[能力与限制](docs/validation.md)、
[部署快照](docs/rollout-status.md)及[验证记录](docs/validation-records.md)。

12-08 设备恢复后，`09fb5f2` 已正式安装并保留，默认 NEON、开机加载 enabled。
原生 WMV3 长流、CPB 码控、GE2D 共享编码与重配取消已有本版实机证据。
共享链 CMA 仍曾采样到零，完整应用吞吐、持续余量和冷启动仍需继续验收。
格式软件工具与真实硬件入口的范围见[当前记录](docs/validation-records.md#12-08-09fb5f2-正式部署与实机复验)。
其余开放项的下一条件如下：

| 范围 | 主机进展与下一条件 | Issue |
| --- | --- | --- |
| 可靠性与恢复 | 资源释放和恢复入口已有故障回归；整机失联、根文件系统错误、红灯启动阶段及冷启动仍需现场证据。 | [#4](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/4)、[#6](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/6)、[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34) |
| 共享链与性能 | 固定五缓冲候选、GE2D 错误传播、输出发布和采样清理有主机回归；真实 DMA/cache/fence、完整内容/音画时序与 1.3× 仍待验收。 | [#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14)、[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)、[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)、[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7) |
| 现有格式与码控 | 早期 WMV3 已接入原生 TTBLK/4MV 转换，1,960 幅主机内容、错误回滚与 ARM 构建通过，实机仍待验收；低目标码率/严格 CBR 仍需同芯片可执行协议。保持 P 帧 QP32 上限，质量报告拒绝无效数值。 | [#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17)、[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24) |
| RealVideo | 全 slice RPR、混合端序偏移、截断及图内尺寸一致性已有回归；S805 FIFO/LMEM 与参考回收、官方 M2M 映射仍待接入。 | [#27](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/27) |
| AVS、MVC 与 DivX | AVS AU、MVC 双视图软件参考与 DivX 原生路径已有依据；AVS/DIV3 标准接口、MVC 双视图 CAPTURE 契约及实际内容仍待完成。 | [#18](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/18)、[#28](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/28)、[#29](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/29) |
| 原厂对照 | 固定 OEM 来源与基线工具已准备；同机同输入的内容/性能对照需要可独立恢复的 S805。 | [#33](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/33) |

## 编号开发阶段

| 阶段 | 开发内容与验收终点 | Issue |
| --- | --- | --- |
| 1. 共享转码与故障恢复 | 四参考帧 GStreamer 1080p→720p 链路已通过 480 帧实机验收。v0.6.19 至 v0.6.21 已复验 HEVC 重排帧几何、DMA-BUF 重叠平面拒绝及源尺寸切换后同会话更换 CAPTURE 缓冲。继续验证持续负载下的 CMA、真实硬件停滞恢复和标准应用全链。 | [#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14)、[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)、[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31) |
| 2. 原版应用全链与交付 | 配套 ARMv7 镜像已自动发布并部署。HLS 音视频时序、浏览器回归及实机取消与重开通过。继续用官方 FFmpeg 和 OpenList 原命令验证标准缩放，推进 1080p 视频＋AAC/HLS 的 1.3× 实时目标。 | [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)、[#12](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/12)（已完成）、[#13](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/13)（已完成） |
| 3. 已支持格式与码控 | VC-1 Advanced 隔行与原始样片、MPEG-4 尾帧和 B 帧视频包标记已验收部署。推进早期 WMV3 预测帧损坏及低码率可达性。 | [#9](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/9)（已完成）、[#10](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/10)（已完成）、[#11](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/11)（已完成）、[#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17)、[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24) |
| 4. 可靠性与版本恢复 | 继续并行采集 LAN/Tailnet 失联和瞬时读异常的独立证据。具备现场救援条件后演练冷启动、异常重启及 v0.4.0 整包降级。 | [#4](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/4)、[#6](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/6)、[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34) |
| 5. 原厂对照与解码移植 | 建立同机同输入的原厂基线。核对 AVS JiZhun、RV8/9、MVC、DivX 3.11 的同芯片固件协议与标准接口，逐项验证可用格式和失败恢复。 | [#33](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/33)、[#18](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/18)、[#27](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/27)、[#28](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/28)、[#29](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/29) |

可独立交付的增量按开发、主机和实机验收、提交推送、发版、部署、业务复查的
顺序执行。研究与取证结果按原 issue 的验收条件更新。设备侧暂缺的条件记入对应
issue，同阶段的主机开发、回归和可独立验收任务继续推进。发布要求见
[CI 与发版流程](docs/release.md)。

以下保留早期验收依据。

## 首先推进的功能主线

按用户2026-11-26选择，优先把减少图像拷贝、GE2D缩放与图像处理做成有
内容/性能证据的完整数据路径。以下是开发执行顺序；P0仍表示故障严重度，
不要求等待所有历史根因关闭才开展主机实现、回归和构建。

| 顺序 | 优先级 | 工作与下一交付 | Issue |
| --- | --- | --- | --- |
| 1 | P1 | 减少拷贝：已通过 `1080p->720p` DRM dumb(4) `vdec->venc` 60/60（`direct=60, copy_ns=0, wall=6342 ms`）与 12+ `1080p` dumb 耗尽 64 MiB CMA 测界；标准 `1080p` 管道收益与长稳待完成 | [#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) |
| 2 | P1 | GE2D缩放：`1080p->720p` 60/60 已通过回压及两种 `STREAMOFF`+重开；标准客户端及 `1080p` 全链待完成 | [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32) |
| 3 | P1 | 持续测量并闭环官方工具/OpenList原命令的1080p视频+AAC/HLS收益；官方 7.0.2 `1080p` 300/300 约 `0.857×`，候选已通过 `vdec` 16B 对齐 NEON 与 `system_unbound_wq` 派发加速单解码/编码（`encode-test` `32.14 fps`、`dec_300` `8.21 s`），完整 MMAP 转码仍为 `0.82×`，复制和内存竞争继续测量（`av_300` `12.26 s`），`1.3×` 仍待完整链优化验收 | [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7) |
| 随主线分阶段 | P1 | GE2D图像处理：扩展格式/矩阵/旋转、9/9 纹理 alpha 混合（`max_err <= 1`）、单队列取消，以及 DMA 排空后模拟超时的隔离与重载通过。真实硬件超时与生产默认启用待验证。 | [#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31) |

11-29 增量：标准 COMPOSE 与 CAPTURE 缓冲几何分离、共享取消消费者先停，
已完成主机与12帧有界检查。后续修复3:2水平分段的奇数源推进后，同一独立
bilinear参考下最低Y/U/V达到41.02/40.86/35.29 dB；后续原生UV网格与滤波候选
已通过22组66幅分数比例（含纯横/纵及非零裁剪）原30 dB门槛，并复验共享面
取消/重开。下一步补标准应用接入和完整链收益，不计为#14/#32或1.3×完成。详见
[COMPOSE增量](docs/validation-records.md#11-29-compose-与共享面取消增量)。

同日标准应用增量：未修改GStreamer的GE2D→encoder DMA-BUF接入已通过60幅
主机验图，编码direct60/copied0，MMAP对照和官方7.0.2短转码也通过。编码器
最小面容量与软件帧padding分离；OpenList候选按Meson驱动设置标准队列数量。
官方8.1.3完整H.264/HEVC→H.264/AAC/HLS各1800幅/60秒内容及音画时序通过，
最终参数分别79.631/73.753秒，1.3×仍未达；生产默认仍为NEON。详见
[标准应用增量](docs/validation-records.md#11-29-标准应用容量与完整命令增量)。

主机已实现连续 MMAP CAPTURE 直接作为 GE2D 目的面、标准 DMA-BUF
导出、逐幅 padding 清零及直接写入/中转复制计数。12-08 增量将
GE2D CAPTURE 映射改为双向 DMA，并联调固定 vb2 导入/导出和编码器
引用寿命。此前 systemctl 段错误的最初破坏来源仍未解决，实机验收
继续等待可恢复设备。新候选不继承先前输出计数作为像素或可靠性通过，
见[连续候选](docs/performance.md#连续-mmap-capture-主机候选)。

后续主机增量补固定内核真实vb2的导出/VMA寿命和CMA失败回归、真实帧池的
部分扩容/尺寸更换失败清理，并新增校验原包/unit和实际设备状态的
`restore-autoload`恢复入口。外部回退任务只在恢复与业务检查全部通过后撤销；
主机及QEMU结果不替代实机缓存/内存/恢复验收，可靠性根因继续按#34调查。

#14和#32共享的DMA同步、超时停机、取消、引用/映射寿命问题随实现处理。
已完成单平面NV12直接读取、真实decoder/GE2D→encoder共享面交接的有界子集；
下一步补完整缓冲寿命/失败恢复和官方工具/应用收益验收。
这里是增量工作顺序，不要求先关闭前一个issue才开始下一个：#14先完成
可供#32使用的布局/交接增量，两者衔接推进，#7从基线起同步测量。
#31提升优先级不改变原关闭范围，其旋转/混合等后续阶段排在基础少拷贝/
缩放链收益之后。#7先记录基线并持续比较，不等最后才测，也不从阶段差值
直接推断纯硬件耗时。减少拷贝不预先承诺端到端零拷贝。

## 故障严重度与验收门槛（并行跟踪）

| 优先级 | 工作与尚未完成的门槛 | Issue |
| --- | --- | --- |
| P0 | 第二次LAN/Tailnet同时失联的独立现场、机制与修复；不套用第一轮共享时钟解释（最新 WMV3 单缓冲复验后取消阶段未回传，SSH 不可达，用户重启后生产恢复已核对；drain 停机/忙超时与命令生命周期候选已通过主机及 WMV3/VC1 双顺序取消、重开和并发取消；历史整机失联因果仍待取证） | [#4](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/4) |
| P0 | containerd/FFmpeg/SFTP运行时异常及瞬时哈希差异取证；已抓到 `/usr/bin/python3.8` 2119 B 与 `v0.6.28` `capture_ge2d=1` 下 `/usr/bin/containerd` 7 页（11,839 B）8 字节倍滑移/`dockerd` 残留证据（偏移滑动与相似字节尚不能确定 MMC、其他 DMA 或缓存机制；默认 NEON 后续也抓到 tailscaled 一页失配，定向缓存恢复成功），待制定硬件并发安全策略 | [#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34) |
| P1 | 当前包冷启动、异常重启及实际v0.4.0整包降级；热升级和备份不能替代 | [#6](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/6) |

素材、软件参考、真实函数回归、故障注入、sanitizers和交叉构建在工作机
完成；WanOS只承担无法离线证明的必要有界验收。保持官方原版FFmpeg与
安全固定父钟，不修改生产boot DT/CMA。生产持续压力仍暂停，短测或新
源码不自动继承其他二进制的验收。官方FFmpeg的`-vf scale`仍走CPU；
decoder缩放接口接入完整标准链的内容与收益尚未验收。
候选实机操作前必须有相应取证和回退条件；新异常先保全现场并恢复服务。
这些门槛不阻塞无设备操作的开发，#6重启/降级另安排有恢复入口的验收窗口。

## 第二批：格式完整性与剩余验收

少拷贝/缩放基础链后，优先处理现有格式的真实错误与覆盖：#8–#11、#17
尾帧/内容，#15/#16剩余验收，再做#24码控。#33原厂资料与参考可先收集，
不以缺少原厂同机数据阻塞当前性能基线；实际切换系统必须另满足救援条件。

| 工作 | 当前进度与剩余条件 | Issue |
| --- | --- | --- |
| MPEG-4 Part 2 尾帧 | v0.6.10 修复全 I 流 EOS 丢失前一幅参考图。正式包复验全 I、有包标记的 B 流及重开。v0.6.11 复验历史 90 VOP 原件及 50 VOP I/P 流，图像、PTS 和 LAST/EOS 通过。 | [#10](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/10)（已完成） |
| MPEG-4 B 图内容 | v0.6.9 修复 B 帧视频包标记，候选 600 帧和正式包 180 帧通过像素、PTS 与 LAST/EOS。 | [#11](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/11)（已完成） |
| WMV3 simple/main | 320×240 原始五帧和正式版语法 B 帧的尾部 PTS 通过。三条早期语法样片的预测帧存在像素损坏，已排查宽度对齐。官方 FFmpeg 缺 WMV3 M2M 映射。 | [#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17) |
| 码控 | v0.6.8 已部署目标切换与帧周期测量修复。640×360 运动流降到 500 kbps 时首幅与短段码量下降，复杂运动低目标仍受 QP32 饱和限制。继续评估 S805 严格 CBR。 | [#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24) |
| 原厂对照 | 已校验网心云 V2.5.1 的内核、系统分区与播放器接口。等待可独立恢复的 S805 做同输入对照，迅雷消费版镜像另待核实。 | [#33](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/33) |

## 尚未移植的厂商路径与协议研究

新增格式和协议研究排在少拷贝/GE2D基础链与现有格式完整性之后。标准UAPI和同芯片微码/寄存器依据
先于能力注册，不借其他FOURCC或后代IP伪装支持。

| 工作 | 跟踪 |
| --- | --- |
| AVS JiZhun 标准接口与微码移植（已记录拟议 FOURCC 和 AU 边界，三条裸流可作主机参考） | [#18](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/18) |
| RealVideo 8/9 接入与 RV10 边界（主线已有 `RV30`/`RV40`，已验证主机 RPR 选择，待核实 S805 的 FIFO 字节及 LMEM 表） | [#27](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/27) |
| H.264 MVC双视图/参考及标准接口（核对 `vh264mvc.c` 需 `CPC_P=0xc00` 与双视图 DPB，FFmpeg 7.0.2 无 `h264_mvc` 包装） | [#28](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/28) |
| MPEG-4旧变体/DivX3.11的不同微码与输入接口（`5.15.79` UAPI 缺 `DIV3`，FFmpeg 7.0.2 无对应 M2M 解码器） | [#29](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/29) |

S805 HEVC编码、Main10及高级H.264编码没有可靠同芯片可用路径时，不增加
虚假枚举。研究结论与尚未移植的已知厂商路径分别处理；细节见
[厂商能力追平](docs/codec-parity.md)和[编码依据](docs/encoding-feasibility.md)。

高级 H.264 编码工具和逐 slice 提前交付已完成现有 S805 路径的研究。
实现待同芯片可执行命令或已封口 slice 协议证据。
[#20](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/20) ·
[#22](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/22)

HEVC 长期参考研究已记录现有 RPM 与 MPRED 的证据边界。实现待同芯片
微码提供可观测的长期引用协议。
[#21](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/21)

## 已完成并关闭的批次

| 完成项 | 依据与边界 | Issue |
| --- | --- | --- |
| H.264 IRQ/EOS 回归 | 真实函数重放、历史样片 300/300 对照及 v0.6.25 的 58 幅逐帧跟踪验收通过。历史 299/300 未复现，根因仍未知。 | [#5](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/5) |
| VC-1 Advanced 尾图、显示语义和隔行 | v0.6.7 生产包在原始尺寸交付 7/15 幅唯一图像及 15/30 个显示事件，确认像素、PTS 和 LAST/EOS。v0.6.6 已通过 720×480 隔行与 1080i 的 43 帧候选验收及 1080i 部署复验。 | [#9](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/9)（completed） |
| 单HCODEC多H.264上下文逐帧调度 | owner/参考/canvas隔离及主机错误恢复回归，两路720p/1080p各12幅内容通过；不承诺八路实时 | [#19](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/19)（completed） |
| HEVC stop、编码微码DMA及头计数三项P0错误 | 已合并、真实函数故障回归及原ARM/有界部署验收通过；不关闭历史#4/#5因果关系 | [#23](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/23)（completed） |
| MPEG-2 B帧码流 drain 交付 | 静默期锚定后 `m2v-bf-150f` 5轮 `150/150`（哈希全一致、`min_Y_PSNR 63.92 dB`）、`90/90`、回压及两种 `STREAMOFF`+重开通过 | [#8](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/8)（completed） |
| H.263 范围与固件错误恢复 | 720p/1080p `-threads 1` 全YUV、回压/`STREAMOFF`+重开、固件缺失(`ENOENT`)/损坏(`EINVAL`)/恢复与官方 FFmpeg 7.0.2 `h263_v4l2m2m` 通过；Slice Structured 明确拒绝 | [#16](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/16)（completed） |
| 独立 JPEG 图片解码与缩放旋转 | `V4L2_PIX_FMT_JPEG` 9组（4:2:0/4:2:2/4:4:4/灰度/rot90/180/270/`720p->360p`）+ `SOF2` 拒绝 + `STREAMOFF`/重开 + `JPEG->H264` 60/60 + 1295字微码核对通过 | [#30](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/30)（completed） |
| HEVC tiles 多 slice 与生命周期 | 独立/依赖 slice 与均匀/非均匀/非 CTU 裁剪 tiles（含 B 帧）、`CAPTURE_BUFFERS=4` 回压、双顺序 `STREAMOFF`+重开及 `720p->854x480` 动态切换可见全平面逐帧哈希全一致通过 | [#15](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/15)（completed） |

## 应用与平台边界

配套官方FFmpeg镜像的自动构建/发布由[#12](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/12)
跟踪；自动播放/跳转/取消/错误端到端回归由[#13](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/13)
跟踪。两项已验收，见 [OpenList 分块时序与硬件取消](docs/validation-records.md#11-30-openlist-aac-分块时序与硬件取消)。
应用代码位于 OpenList 后端和前端 fork，使用官方原版 FFmpeg。
这两项作为#7的配套交付/验证推进，驱动开发主线仍先做#14/#32；不为铺开
发布自动化而推迟基础数据路径，也不把应用回归算成驱动硬件验收。

研究内核/跨板支持只有构建侧证据，实机与救援条件见
[移植记录](docs/research-validation.md)。历史阶段结论留在[历史目录](docs/history/README.md)，
不作为当前执行清单。原厂同机基准及完整厂商追平仍未完成。
