# 后续开发

2026-11-29 的开发清单纳入 GitHub 的 23 个 issue。
可选 GE2D 共享转码已通过 1080p→640×360 的 H.264 与 HEVC 各 1800 帧，
墙钟分别为 45.92 和 49.20 秒。全局 `CmaFree` 曾采样至 0 KiB。
详见[长片和 CMA 验收](docs/validation-records.md#11-29-v062-共享转码与-cma)。
能力、精确部署来源和版本结论分别见[能力与限制](docs/validation.md)、
[部署快照](docs/rollout-status.md)及[验证记录](docs/validation-records.md)。
## 编号开发阶段

| 阶段 | 开发内容与验收终点 | Issue |
| --- | --- | --- |
| 1. 共享转码与故障恢复 | CMA 部分分配回收、同一会话重试、长片尺寸切换、GE2D 离线隔离和同一 fd 重启已完成有界实机验证。继续验证持续负载下的 CMA、真实硬件停滞恢复和标准应用链。 | [#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14)、[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)、[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31) |
| 2. 原版应用全链与交付 | 配套 ARMv7 镜像已实现自动发布并完成实机部署。HLS 视频时序与浏览器回归通过；继续补 AAC 分块时序、实机取消与标准缩放，用官方 FFmpeg 和 OpenList 原命令追踪 1080p 视频＋AAC/HLS 的 1.3× 实时目标。 | [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)、[#12](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/12)（已完成）、[#13](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/13) |
| 3. 已支持格式与码控 | 逐帧复核 MPEG-4 尾帧和 B-VOP resync 像素损坏，扩展 VC-1 隔行、HD 与 WMV3 simple/main 素材。测低码率可达范围，依据 S805 固件协议评估严格 CBR。 | [#9](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/9)、[#10](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/10)、[#11](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/11)、[#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17)、[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24) |
| 4. 可靠性与版本恢复 | 继续并行采集 LAN/Tailnet 失联和瞬时读异常的独立证据，复核 H.264 299/300 与 IRQ/EOS 的因果。具备现场救援条件后演练冷启动、异常重启及 v0.4.0 整包降级。 | [#4](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/4)、[#5](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/5)、[#6](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/6)、[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34) |
| 5. 原厂对照与解码移植 | 建立同机同输入的原厂基线。核对 AVS JiZhun、RV8/9、MVC、DivX 3.11 的同芯片固件协议与标准接口，逐项验证可用格式和失败恢复。 | [#33](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/33)、[#18](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/18)、[#27](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/27)、[#28](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/28)、[#29](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/29) |
| 6. 高级编解码协议 | 确认 H.264 B 帧、CABAC、Main/High 编码，HEVC 长期参考帧，以及 HCODEC 逐 slice 交付的可行范围。可用路径须有同芯片协议、标准接口和实机回归。 | [#20](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/20)、[#21](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/21)、[#22](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/22) |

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
| 3 | P1 | 持续测量并闭环官方工具/OpenList原命令的1080p视频+AAC/HLS收益；官方 7.0.2 `1080p` 300/300 约 `0.857×`，目标仍为 `1.3×` | [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7) |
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

下一主机增量：显式连续MMAP CAPTURE直接作为GE2D目的面、标准DMA-BUF导出，
补缓冲释放/重新绑定的padding缓存失效及直接写入/中转复制计数。主机回归与
ARM构建先行；此前临时测试后的原生产服务已手动恢复，systemctl段错误的
最初破坏来源仍未解决，实机硬件验收暂停。当前新候选不继承先前输出计数作为像素
或可靠性通过，见[连续候选](docs/performance.md#连续-mmap-capture-主机候选)。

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
| P0 | containerd/FFmpeg/SFTP运行时异常及瞬时哈希差异取证；补充 `/usr/bin/python3.8` 页 516 缓存与 `iflag=direct` 2119 B 瞬时差异（`drop_caches` 清缓存后校验恢复） | [#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34) |
| P0 | 历史H.264 299/300与IRQ/LAST/EOS的因果关系；已有主机重放和300/300短测，仍按原选择暂停主动复现 | [#5](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/5) |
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
| VC-1 advanced | skipped P-picture 完整交付候选实机 `SA00040` `15/15`、`SA00050` `30/30`；输入/输出时间戳、单缓冲回压、双顺序取消+重开与并发 STOP/STREAMOFF 通过；隔行/HD、精确小尺寸协商及生产整包仍缺 | [#9](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/9) |
| MPEG-4 Part2尾帧 | `amvdec_flush_lmem_tail()`、`amvdec_pool_picture_done()` 失配回退与 `DEC_CMD_START` 恢复修复通过实机闭环 GOP `SPLIT=13` `30/30` 哈希全一致（drain 耗时由 `6.1 s` 降至 `0.12–0.18 s`），仍待生产整包发布验收 | [#10](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/10) |
| MPEG-4 B图内容 | 已实机隔离为 `vmpeg4_mc_5` B-VOP `resync_marker` 边界：`ts-q2-1t`（`-threads 1`）与 `ts-q2-ps500`（仅 I/P 含 resync）均 `30/30` 零像素误差，`ts-q2-ps100`（B 帧含 resync）仅 B 帧 band 5..7 退化、`ts-q2`/`ts-q6`（多线程每 VOP 4 个 `0000` resync）`11/30`、`ts-bf1` `29/30`、`ts-q2-vflip` `30/30` | [#11](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/11) |
| WMV3 simple/main | 完整 `320×240` `5/5` 与 B/参考尾帧时间戳候选通过，含单缓冲回压、双顺序取消+重开和并发 STOP/STREAMOFF；仍缺完整 simple/main 素材覆盖、官方 FFmpeg 映射及生产整包 | [#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17) |
| 码控 | 实测 `640×360 @ 500k`（`qp=32` 饱和 `57/60`）与 `1080p @ 1000k`（`qp=32` 饱和 `28/30`）；固定 `encoder.c` 无 S805 CBR 路径，继续评估 | [#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24) |
| 原厂对照 | 获取原厂配置及可恢复环境，按同输入/质量/内存分别比较播放、解码和转码 | [#33](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/33) |

## 尚未移植的厂商路径与协议研究

新增格式和协议研究排在少拷贝/GE2D基础链与现有格式完整性之后。标准UAPI和同芯片微码/寄存器依据
先于能力注册，不借其他FOURCC或后代IP伪装支持。

| 工作 | 跟踪 |
| --- | --- |
| AVS JiZhun标准接口与微码移植（核对 `5.15.79` `videodev2.h` 及 FFmpeg 7.0.2 仍缺映射） | [#18](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/18) |
| RealVideo8/9接入与RV10边界（核对 `vreal.c` 需 `rmparser`/RV8 `LMEM_DMA`，`5.15.79` UAPI 缺 `RV30`/`RV40`） | [#27](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/27) |
| H.264 MVC双视图/参考及标准接口（核对 `vh264mvc.c` 需 `CPC_P=0xc00` 与双视图 DPB，FFmpeg 7.0.2 无 `h264_mvc` 包装） | [#28](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/28) |
| MPEG-4旧变体/DivX3.11的不同微码与输入接口（`5.15.79` UAPI 缺 `DIV3`，FFmpeg 7.0.2 无对应 M2M 解码器） | [#29](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/29) |
| H.264 B/CABAC/Main/High编码可执行协议研究（固定 `encoder.c` 未用 `B_Slice` 且 `HAS_VDEC2=0`，无可用路径） | [#20](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/20) |
| HEVC长期参考RPS/POC与微码协议研究（`vh265.c` 仍将 `LongTerm_*`/`HEVC_MPRED_LT_REF` 硬编码为 0） | [#21](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/21) |
| 逐slice提前交付的稳定发布边界及标准语义（`encoder.c` 仅整帧完成 IRQ 并读取 `VLC_TOTAL_BYTES`，无 slice-ready 偏移） | [#22](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/22) |

S805 HEVC编码、Main10及高级H.264编码没有可靠同芯片可用路径时，不增加
虚假枚举。研究结论与尚未移植的已知厂商路径分别处理；细节见
[厂商能力追平](docs/codec-parity.md)和[编码依据](docs/encoding-feasibility.md)。

## 已完成并关闭的批次

| 完成项 | 依据与边界 | Issue |
| --- | --- | --- |
| 单HCODEC多H.264上下文逐帧调度 | owner/参考/canvas隔离及主机错误恢复回归，两路720p/1080p各12幅内容通过；不承诺八路实时 | [#19](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/19)（completed） |
| HEVC stop、编码微码DMA及头计数三项P0错误 | 已合并、真实函数故障回归及原ARM/有界部署验收通过；不关闭历史#4/#5因果关系 | [#23](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/23)（completed） |
| MPEG-2 B帧码流 drain 交付 | 静默期锚定后 `m2v-bf-150f` 5轮 `150/150`（哈希全一致、`min_Y_PSNR 63.92 dB`）、`90/90`、回压及两种 `STREAMOFF`+重开通过 | [#8](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/8)（completed） |
| H.263 范围与固件错误恢复 | 720p/1080p `-threads 1` 全YUV、回压/`STREAMOFF`+重开、固件缺失(`ENOENT`)/损坏(`EINVAL`)/恢复与官方 FFmpeg 7.0.2 `h263_v4l2m2m` 通过；Slice Structured 明确拒绝 | [#16](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/16)（completed） |
| 独立 JPEG 图片解码与缩放旋转 | `V4L2_PIX_FMT_JPEG` 9组（4:2:0/4:2:2/4:4:4/灰度/rot90/180/270/`720p->360p`）+ `SOF2` 拒绝 + `STREAMOFF`/重开 + `JPEG->H264` 60/60 + 1295字微码核对通过 | [#30](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/30)（completed） |
| HEVC tiles 多 slice 与生命周期 | 独立/依赖 slice 与均匀/非均匀/非 CTU 裁剪 tiles（含 B 帧）、`CAPTURE_BUFFERS=4` 回压、双顺序 `STREAMOFF`+重开及 `720p->854x480` 动态切换可见全平面逐帧哈希全一致通过 | [#15](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/15)（completed） |

## 应用与平台边界

配套官方FFmpeg镜像的自动构建/发布由[#12](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/12)
跟踪；自动播放/跳转/取消/错误端到端回归由[#13](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/13)
跟踪。人工播放、小尺寸AAC/HLS或已有镜像交付不替代自动化关闭条件；应用
代码仍在OpenList后端/前端fork，禁止维护私有FFmpeg功能分支。
这两项作为#7的配套交付/验证推进，驱动开发主线仍先做#14/#32；不为铺开
发布自动化而推迟基础数据路径，也不把应用回归算成驱动硬件验收。

研究内核/跨板支持只有构建侧证据，实机与救援条件见
[移植记录](docs/research-validation.md)。历史阶段结论留在[历史目录](docs/history/README.md)，
不作为当前执行清单。原厂同机基准及完整厂商追平仍未完成。
