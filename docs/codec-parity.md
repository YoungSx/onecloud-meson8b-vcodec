# S805 厂商能力追平

目标分为格式、内容、标准接口、数据路径和吞吐。固定厂商源码为 Hardkernel
`5aed95d35d252cafc75ce613a3a0052285662de2`；不把其他 Meson 芯片的实现
当作 S805 能力。迅雷出厂固件的配置与同机基准尚缺，当前唯一设备为在役
WanOS，无备用板/串口。新增硬件路径先完成工作机实现和边界/构建检查，
11-24按用户要求安装`1cf0e71`并做有界验收；默认GE2D未启用，
不修改启动文件或用生产持续压力替代取证。

## 当前执行顺序

1. 按用户最新选择，先推进[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14)
   减少拷贝/标准缓冲交接与[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)
   已有decoder独立CAPTURE缩放验收，再闭环完整链性能；[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)
   的必要格式/色彩处理随主线，翻转/旋转/混合后续分阶段推进。
2. MPEG/VC-1/WMV3尾帧与内容完整性；HEVC tiles、H.263已部署实现的剩余
   多slice/回压/取消/切换及支持范围验收。
3. AVS及尚未接入的RealVideo、MVC、MPEG-4旧变体和独立JPEG图片路径。
4. 单HCODEC多上下文调度已完成并关闭[#19](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/19)，
   任意并发和实时总吞吐不由两路短测保证。
5. 建立同输入、质量、内存条件的原厂内容/性能基线，见[#33](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/33)。
   网心云 V2.5.1 恢复包的 boot 分区已核验，编译配置和微码对照见
   [恢复包内核记录](validation-records.md#网心云-v251-恢复包内核)。
   固定单文件输入时，用 [measure-pipeline.py](../scripts/measure-pipeline.py)
   的 `--input` 记录测量前后的输入 SHA-256。离线验收提供同内容输入，
   播放、帧导出和转码各自核对时长与内容，耗时只在同阶段对照。

完整issue与当前状态索引见[路线图](../ROADMAP.md)。tiles和H.263已完成各自
组合验收并关闭[#15](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/15)、
[#16](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/16)；三项具体P0修复批次
[#23](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/23)已完成关闭，历史故障仍独立开放。
P0保留故障严重度并继续取证，不要求先关闭所有历史根因才进行主机代码/
回归/构建；真实DMA候选的实机验收仍须具备相应取证与回退条件。

H.264 #5 已完成回归验收，历史 299/300 的根因仍未确定。没有适用于 S805 的
HEVC 编码、Main10 或可靠高级 H.264 编码路径时，不添加虚假的能力枚举。
AVS 标准 UAPI/应用落点仍需明确。WMV3 Annex L/RCV 已通过五帧样片的
尾帧与停流重开验收。早期 TTBLK 与四运动矢量转换已接入原生 VC1L，
正式安装 `09fb5f2` 交付四条长流共 1,960 幅，逐帧签名与 PTS 匹配，
并完成 Simple/Main、合成早期 B 帧和 VC-1 Advanced 的短片像素回归。
自然早期 B/BI 样片覆盖仍待补充。见[当前实机范围](validation-records.md#12-08-09fb5f2-正式部署与实机复验)。

## 新增实现与验收

12-09 固定上游接口复核：Linux
[`b83b037`](https://github.com/torvalds/linux/tree/b83b037f934ea2bca81cc159e11e6814bb435ac7)
已有 RV30/RV40/H264_MVC FOURCC，缺 AVS/DIV3；FFmpeg
[`e482e5b`](https://github.com/FFmpeg/FFmpeg/tree/e482e5b42091e2390b3756291217e6465c3895bf)
没有 CAVS/RV30/RV40/MSMPEG4V3/MVC 的 V4L2 M2M 映射。AVS、RealVideo、
MVC 硬件 handler 尚未实现；DivX 原生硬件路径已验收，官方接口集成仍开放。
不借用其他格式的 FOURCC，不将解析器或邮箱重放视为硬件支持。

| 项目 | 实现 | 验证与边界 |
| --- | --- | --- |
| 阶段测量 | 原 argv、有界超时、CPU/CMA、计数差值、独立完整软解 | 主机错误注入及实际软件命令通过；视频帧数/可选哈希，音频与有损质量另外验收。 |
| GE2D | 标准 GREY/NV12/NV12M M2M、四 canvas、色度格式器与第二输出、裁剪/1–1/4缩小、probe全平面自检；显式decoder DMA CAPTURE接入 | 主机命令/队列/生命周期/回退回归及ARM构建；独立复制/裁剪、常量缩小、DMA-BUF与decoder400幅精确像素通过，两组纹理缩小完成质量比较。默认NEON，原版FFmpeg全链仍未验收。连续CAPTURE占CMA，默认20缓冲不保证可用。 |
| HEVC tiles | 标准均匀余数分配、最多 5×5 网格、有界尺寸、MPRED rectangle/row jump/new tile、跨 tile 滤波 | 几何和实际 MPRED/SAO 函数 ASan/UBSan、ARM 构建；042573f修正S805 SAO scratch单位后，4×2 1080p 4/4、非均匀640×384 3/3逐帧精确一致。 |
| H.263 | 固定 h263_mc、单 AU 有界 VLC/反量化、baseline/PLUS I/P、会话内UFEP续帧、自定义尺寸/时钟/舍入位 | 12幅baseline及新增18幅PLUS中间流与厂商逐字节一致；官方软解、状态/容量/HD边界回归、ARM构建；VOP边界修正已部署，四份各3/3及四种176×144至704×396输入各12/12顺序/全平面通过。Slice Structured仍拒绝，HD与异常矩阵待补。 |
| MJPEG | SOF/SOS几何与采样检查，PSCALE的unity双点滤波，planar色度对齐与NV12M转换 | 十组SOF0的归一化4:2:0/4:2:2/4:4:4各3/3完整内容/质量通过；五类错误输入拒绝与两种提前关闭顺序通过。SOF1、渐进、灰度及重复采样因子仍不支持。 |
| WMV3 | 标准 Annex L/RCV 的序列/单帧边界、厂商长度/校验前缀、VC-1 Simple/Main 选择与早期 TTBLK/4MV 原生转换 | `09fb5f2` 完成四条早期长流 1,960 幅签名/PTS、额外 480 幅内容与 492 幅停流重开，以及 640×480 和合成早期 B 帧像素检查。自然早期 B/BI、Complex 档次及官方 FFmpeg 的 WMV3 M2M 映射仍有限制。见[当前实机记录](validation-records.md#12-08-09fb5f2-正式部署与实机复验)。 |
| 编码多会话 | 标准 V4L2 M2M 逐帧调度，最多8个句柄；分别保留参考、canvas、固件、SPS/PPS 与码控，切换时恢复硬件 | 实际 activation/stop、canvas 角色、错误清理与 IRQ 同步主机回归和 ARM 构建；两路720p/两路1080p各12幅完整软解/YUV通过，HD最低采样CMA约5.1 MiB；不保证8路1080p或总吞吐。 |

HEVC tile 几何遵守 H.265 均匀分区，例如 30 CTU/4 列为 `7/8/7/8`，
不复制厂商旧 `7/7/7/9`。RPM 的非均匀宽/高按厂商值读取，最后一列/行由
图像总尺寸推导；微码参数与真实 slice 内容仍需要 S805 样片验收。
SAO scratch 保留厂商的整图大小/基地址协议，按列/行检查容量；不把仅有
源码计算的 tile scratch 地址写成一个未经验证的新协议。

WMV3 前缀参考固定
[`libamcodec 4eebd67b142837fbb418abf5390060d4639440ba`](https://github.com/osmc/libamcodec/blob/4eebd67b142837fbb418abf5390060d4639440ba/amplayer/player/player_hwdec.c#L598)
及同树 `player_av.c` 的逐帧前缀。独立重写有界协议转换，不搬入播放器或
有全局状态/未检查缓冲的 VLC 实现。H.263 同树的 `h263vld()` 确认主机
解析/VLC/反量化是固件输入协议的一部分；当前已补入该层，每幅重置运动
预测，各会话独立保存PLUS头，检查输入位和输出字节边界。标准码表取自 FFmpeg n7.0.2
`h263data.c`，原 LGPL-2.1+ 码表按第3节转为 GPL-2.0+，保留来源声明。
初始 H.263 草稿仅喂原始 ES 的路径已修正，不作为可用能力交付。

### WMV3 主机早期语法转换

[wmv3-normalize.py](../scripts/wmv3-normalize.py) 独立读取 Annex L 序列、
帧头、bitplane、宏块、DC/AC 熵边界与运动状态，改写早期 TTBLK 子块模式，
补偿正式版 4MV 预测。显式 MVD、CBP 隐式零差分和跳过宏块均可处理；
需要补入运动差分时，将压缩 skip bitplane 转为 RAW 并保留宏块标志顺序。
保留原有时间戳、关键帧标志和所有系数，不依赖解码器 trace 或修改 FFmpeg。

~~~sh
python3 scripts/wmv3-normalize.py input.rcv build/reports/wmv3-normalized.rcv
python3 scripts/wmv3-frame.py build/reports/wmv3-normalized.rcv
~~~

输出路径必须尚不存在。完整解析通过后原子发布文件，错误不覆盖已有输入
或输出。已覆盖 Simple/Main 的 I/P/B/BI 语法，明确拒绝 multires、
resync marker、旧变换和 intra-X8。四条原始 I/P 长样片共 1,960 幅经
原版 FFmpeg 严格软解，转换前后的全帧散列与时间戳逐一一致；B/BI 只具有
合成小样片与解析回归，不能扩展为所有 B 流验收。RTM 输入再次转换保持
逐字节一致。独立转换器在主机运行；相同逻辑已接入
[VC1L 原生输入准备](../vdec/wmv3-native.c)，对应实机范围见上述记录。

原生路径对早期语法逐包转换，保留会话中的原始序列，向固件发送 RTM
序列头；重发序列时重复此处理。RTM 输入保留原有直送路径。早期
multires、resync marker、旧变换和 intra-X8 明确拒绝。暂存使用
普通内存，输入与序列状态在完整转换成功后同时提交；分配、截断和容量
失败不会污染它们。ESPARSER 为该格式预留额外 2 KiB 的转换增长，
仍受 OUTPUT 容量和 VIFIFO 边界限制。

原生 C 转换的四条 I/P 长样片共 1,960 幅与独立转换器逐字节一致，
原版 FFmpeg 的像素散列和时间戳也逐一相同。所有 VLC 码本、bitplane、
运动预测、暂存及帧记录分配失败、首包/缓存序列容量不足及序列重发有主机回归。
这些检查不替代固件执行、取消/重开和真实 DMA/缓存验收。

帧头、七种 bitplane、三组 TTBLK/SUBBLKPAT、八套 AC 码表/escape 和
渐进运动预测分别对照固定原版 FFmpeg 7.0.2 的实际函数。低层入口为
[bitplane](../scripts/wmv3-bitplane.py)、[transform](../scripts/wmv3-transform.py)、
[coefficients](../scripts/wmv3-coefficients.py) 和
[motion](../scripts/wmv3-motion.py)。它们报告精确读位范围或已解析状态，
不作为硬件像素证据。

H.263自定义尺寸按32×32至1920×1080、4像素步进协商，宏块按向上取整
处理；图像尺寸必须与会话一致，不提供流内尺寸切换。UFEP=0只继承本会话
成功转换的PLUS头，截断/容量/尺寸失败不会更新它。时钟按标准区分UFEP=1
的8位参数与每幅2位扩展TR，官方FFmpeg软解验证过续帧改写后的三图哈希。
运动预测行保存在会话堆内存，主机覆盖1916×1080及GOB行号边界；该尺寸
检查不证明HD硬解。PB/B、UMV、AIC、算术编码等可选工具仍明确拒绝，
转换输出保留1 MiB及OUTPUT缓冲容量限制；无法容纳时返回错误。

本轮精确来源、失败及完整验证方法见[11-24安装记录](validation-records.md#11-24-正式安装验收)。
历史主机结论不替代新增路径的实机验收。

两条早期 `DIVX` I/P 样片在厂商 `_4`、原版 `_5` 和在役修正版
`_5` 上各交付 100 幅，三份固件输出逐字节一致。后续 `DIV3` 标准入口
使用 `_311`，并通过有界语法改写解决 Microsoft v3 intra escape-2 的
系数位置差异。两条合成 I/P 流已各通过 14/14，取消、损坏输入后重开
及独立 Y/U/V 比对见[修复验收](validation-records.md#12-03-divx-系数与断流恢复修复)。
官方 FFmpeg 仍缺少 MSMPEG4 M2M 映射；其生产构建保持原版。

### DivX 3.11 主机封装

实机试验的 `_311` 输入有 10 字节会话头。起始码 `00 00 01 20`
后跟 3 字节大端宽高 `(width << 12) | height` 与 3 字节填充。
每幅的 16 字节前缀为 `00 00 01 b6`、`DIVX3.11` 与 4 字节大端负载长度。
用工作机原版 ffprobe 读取压缩包和编码顺序的 PTS 后可重建：

```sh
python3 scripts/divx3-frame.py sample.avi build/reports/divx/sample
```

生成的 `sample.es` 与 `sample.pts` 用于厂商封装对照。标准 `DIV3` 客户端
提交原始压缩包，由驱动生成会话/逐帧头并规范化 intra escape-2；不能再
把已经封装的输入传给该入口。Linux 5.15.79 原 UAPI 缺少该 FOURCC，
项目接口定义提供 `DIV3`。官方 FFmpeg 无 MSMPEG4 M2M 包装器。
当前有界 I/P 内容、取消和损坏输入恢复已通过；所有旧变体及所有损坏
模式的兼容性未穷尽，见[修复验收](validation-records.md#12-03-divx-系数与断流恢复修复)。
[封装脚本](../scripts/divx3-frame.py) ·
[#29](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/29)

## HEVC 参考状态

当前源码按有符号POC判断低延迟：当前0/参考-1为过去引用，当前-1/参考0
为未来引用，保留寄存器上的32-bit POC表示。temporal-zero基准按H.265
排除TRAIL_N/TSA_N/STSA_N及RADL/RASL；例如基准0之后的前导POC -7不更新
基准，下一POC 4保持4，不被错误算成-12。实际函数14,976组POC/基准输入
与固定FFmpeg 7.0.2算法一致，另覆盖B列表和MPRED低延迟位。

新会话CRA及BLA按厂商路径丢弃较小POC的RASL前导图片，连续播放的后续
CRA保留有效RASL，RADL不丢弃。丢弃先于几何/DPB/参考表与像素阶段，每幅
仅首slice消耗对应时间戳，再以ACTION_DONE继续搜索。slice头只解析一次，
CAPTURE协商/缓冲重试不重置随机接入状态；实机CRA入口24/24、开放GOP36/36
全像素通过，不扩大为所有前导图片类型通过。

固定S805厂商[源](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/amports/vh265.c#L3177)
把LongTerm_Curr/Col/Ref设为0并标TODO；不能以LT寄存器存在作为完整协议
依据。当前短期参考路径显式清零HEVC_MPRED_LT_REF，与厂商已实现路径一致。
这不新增长期参考支持，也不证明芯片做不到；长期RPS/POC和固件输出仍缺
可验收的同芯片依据。当前实机范围见[重启后记录](validation-records.md#11-25-重启后格式修正与-ge2d-验收)。

v0.6.11 对 FATE 的 416×240 长期参考样片在首个长期引用之前即中止。
同一前缀中，移除长期参考标志或保留标志但清空 SPS 长期参考表后，
两组均 10/10，PTS、LAST/EOS 和逐像素通过。保留 1、7、8 项表均
未出帧。见 [HEVC SPS 长期参考表对照](validation-records.md#11-30-hevc-sps-长期参考表对照)。

当前RPM校验在每个slice上检查POC位数、参考数/列表标志、slice类型、merge
字段及布尔标志，先于几何快速返回；后续slice和空几何通知不能跳过这些
后续POC/MPRED仍使用的字段。实际函数回归覆盖正常独立/依赖slice及损坏
字段拒绝。当前按厂商16槽及16块MV区域设置上限，1920×1088在16/32/64 CTU下
每槽最多261120字节，小于262144字节；实际地址函数覆盖所有槽和尾CTU。
固定MV区域为4 MiB，workspace比旧12槽实现增长1 MiB。SPS的DPB最大16，
重排数小于16，保留重排余量并在16处封顶。仅16槽1080p参考面约48 MiB，
64 MiB CMA还需容纳workspace、VIFIFO、OUTPUT与编码等分配；不保证并发。

MC引用列表当前先解析全部条目再写表，避免缺失图片被跳过后压缩硬件索引；
P/B所需列表为空、引用缺失/未保留、自引用及越界槽均返回错误。启用TMVP
时必须有有效collocated图片；I slice显式重设占位指针，后续slice同步当前
类型。错误向slice处理传播，停止MC/MCRCC/MPRED/SAO和固件继续请求。
这些主机引用回归不证明损坏流恢复或正常多引用图片已通过实机。
地址预算检查不证明MV内容、DPB选择或多slice实机完整性。

DPB预算使用当前AU快照的SPS声明，至少容纳重排数加一，并另留一个异步交付
槽，最多16槽；例如DPB5/重排2为6槽，DPB1为2槽，DPB16保持16槽。原
“重排数+6”厂商余量不再让小DPB占据不必要的CMA。未来参数集预读不改变当前图片预算。容量增长在图片头
追加槽和地址表，同几何保留旧引用及已分配容量；重新协商较小预算时地址表
仍覆盖全部保留槽。仅预算变化不交付伪造LAST或发分辨率事件，分配失败中止
队列。不同参考平面容量按新图片预算重建。13组244幅及最低两槽6幅的有界
硬件内容通过；1080p参考面由8槽24 MiB降至6槽18 MiB，多引用满预算并发
仍不保证。版本与工具链范围见[帧池验收](validation-records.md#11-25-hevc-sps-帧池预算)。

编码尺寸或CTU布局变化现在独立触发参考池切换，即使裁剪后的显示尺寸
相同；旧图片交付后释放引用槽，等容量的不同几何也不会留下已遗忘的槽。
仅显示尺寸变化保留引用直到RPS更新，flush清空当前/col指针并正确计数
旧尾图。工作机控制流/地址验证不证明实机切换或尾帧内容。
当前窗口按SPS/PPS ID及每个AU的VIFIFO输入位置绑定快照，替换相同ID或
预读相同编码尺寸的参数集不会改写已排队图片的窗口。首slice消费一次，
后续slice/CAPTURE重试保持该快照；缺失映射或编码尺寸不一致终止队列。
取消/EOS清理未消费快照，输入时间戳/填充失败在DMA前终止会话。该路径
已通过主机/ARM检查，尚无实机窗口、取消、EOS或吞吐验收。

dependent slice保持固件已推进的MPRED MV读指针，首slice设置基址，新的独立
slice按其地址定位，与固定S805厂商条件一致。实际函数覆盖全部16槽、
16/32/64 CTU和尾CTU，标准DSLICE A/B/C三流输入前缀及独立软件参考通过；
没有模拟MV数据或像素运算，不据此宣称多slice硬件内容通过。

PPS的输出标志存在位/额外slice头位及首slice的`pic_output_flag`现在随AU
保存。隐藏图片继续解码并保留引用槽，不计待输出、不交付CAPTURE，时间戳
只消费一次，直到RPS/EOS释放引用。IDR/BLA或新会话CRA的输出边界先完成
前一图正常重排，再按`no_output_of_prior_pics_flag`丢弃仍待输出旧图或排空；
POC为0不再绕过重排限制。尺寸切换没有旧尾图时交付空LAST用于重协商，
不标EOS。工作机回归与五份标准流的前缀/软件参考通过，未实机验收；码流内
EOS继续路径的实现与主机验证见下文，软件参考不能替代该固件状态机。

码流自然EOS在输入预读时计数，固件通知先消耗这些边界；客户端STOP追加
的终止符单独登记，仅它产生最终LAST/EOS。自然EOS继续NAL搜索、保留预读
快照与重排尾图，重置当前图/随机接入状态，下一CRA按序列起点处理并推断
丢弃旧待输出图。STOP与正在提交的OUTPUT在会话锁下排序，后续输入等START
唤醒，避免自然EOS或后加数据抢占drain。未知/重复终止通知报错。该路径
主机/ARM回归通过；de20e87修正SEARCH_DONE通知后的消费握手为DISCARD_NAL
（0xf0），原版FFmpeg串接两段20/20、三段30/30全像素一致。取消/重开及
更广序列组合仍需验收。

## 压缩输入有效载荷

OUTPUT按标准`bytesused - data_offset`读取有效载荷，封装检查、H.263/WMV3
转换、HEVC参数快照、parser填充及DMA起址使用同一区间。转换后的bytesused
仍包括原前缀，容量扣除offset，前缀保持。无效平面数/越界/空区间在排队前
拒绝；尾部没有完整parser填充空间时报错。实际函数主机回归覆盖偏移后的
转换、前缀与容量、DMA地址/长度；任意字节offset的真实DMA解析尚未实机。
共享VP9封装修正不开放S805 VP9能力，仍不提供该格式。
导入OUTPUT的DMA-BUF在后台检查/转换/填充前后配对CPU访问，end成功后才
允许parser取数；普通MMAP及导入输入都在最终修改后使用DMA写屏障发布。
任一步失败配对结束且不启动DMA，主机状态/故障注入通过；真实exporter
缓存、fence与硬件图片仍需设备验收。

## 显示区域与像素比例

当前源码接入只读G_SELECTION和CROPCAP，修复缺失selection注册及拒绝内核
归一化CAPTURE类型的问题；主机使用原Linux 5.15.79核心函数验证两种类型。
CROP报告源裁剪，COMPOSE报告从原点开始的已裁剪CAPTURE区域，未解析出
独立coded尺寸时bounds回退到协商尺寸；精确输入coded边界仍需逐格式验收。
新会话清除旧coded/crop状态，保持尺寸切换时的几何回退。

MPEG-4/VC-1按厂商PIC_RATIO解码各自有效码表和扩展比例，未知/零分母回退
1:1；H.263保留baseline 12:11、PLUS自定义比例和UFEP继承，失败转换不更新。
H.264复用原码表并验证原映射行为。内部保存SAR x/y，CROPCAP按规范返回y/x。
扩展 SAR 任一项为零时保留最近有效比例，CAPTURE 准备统一检查平面数、
零偏移和已协商几何所需的各平面容量。SOURCE_CHANGE 排空阶段允许旧容量
缓冲承载 LAST，新的 CAPTURE STREAMON 仍检查实际容量。
官方FFmpeg 7.0.2的直接复制方向错误已通过真实函数复现，并独立放入既有
可选bug修复流程；见[FFmpeg边界](ffmpeg-compatibility.md#bug-修复--bug-fixes)。
这些检查没有硬件像素、尾帧或显示验收，不证明旧格式完整性问题已修复。

编码端新增标准SAR控件、四项cluster事务和SPS写入，保留crop/色彩/帧周期；
默认关闭，流内改变返回EBUSY。IDC菜单17转换为NAL的255，扩展字段为
1–65535。主机及原版ARM工具的正常/扩展比例12图检查通过；65535/1软件
样本出现2/12并保留失败。源码、工具与边界见[编码SAR](ffmpeg-compatibility.md#编码-sps-像素比例)。

## AVS 接口缺口与旧格式边界

2026-11-26扩大固定厂商源码/手册对照，除AVS外还确认以下未接入路径：
RealVideo8/9的`vreal.c`（手册还列RV10）、`vh264mvc.c`多视图解码、
`vmpeg4.c`中MPEG4_3/4/5对应不同微码，以及`jpegdec.c`独立图片/PSCALE路径（[#30](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/30)
现已移植实现并通过 9 组独立 JPEG/`PSCALE`/`ROTATE` 有界像素验证）。
分别由[#27](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/27)、
[#28](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/28)、
[#29](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/29)、
[#30](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/30)跟踪接口/协议和有界内容验收。
GE2D目前已补齐标准格式映射（含3平面4:2:0 CAPTURE、`UYVY`仅作OUTPUT）、BT.601/709矩阵、x/y翻转、旋转与alpha混合；更多边界由
[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)跟踪。源码存在不代表
已确认全部S805微码/标准UAPI语义，更不等于迅雷出厂镜像或本项目已通过。

AVS JiZhun 的 S805 固件和厂商帧协议存在，不属于已证明的硬件缺失。
本轮再次核对 Linux 5.15.79 UAPI 及主线固定提交
[`b6a9fa34ce4187cb69d3c588a4bbffc31ce5db8f`](https://github.com/torvalds/linux/blob/b6a9fa34ce4187cb69d3c588a4bbffc31ce5db8f/include/uapi/linux/videodev2.h)，
均没有 AVS 压缩 FOURCC；官方 FFmpeg 固定提交
[`4155ce3d4a18cfa01112db57bcfcac6e1db8de30`](https://github.com/FFmpeg/FFmpeg/blob/4155ce3d4a18cfa01112db57bcfcac6e1db8de30/libavcodec/v4l2_fmt.c)
的格式映射和 M2M decoder 表也没有 AVS。拟议 `AVS1` FOURCC 在上述
固定内核与 v4l-utils 1.22.1 中未占用。后续 driver 可用这个值验证
stateful 接口，正式枚举和原版 FFmpeg M2M 映射仍待接入。

12-05 再核对当前 [Linux UAPI](https://github.com/torvalds/linux/blob/c3500c5ef648855b0063e763d3847688fe68711d/include/uapi/linux/videodev2.h)：
已有 `RV30`、`RV40`、`H264_MVC`，仍无 AVS JiZhun 或 `DIV3`。固定
[官方 FFmpeg](https://github.com/FFmpeg/FFmpeg/blob/b4379bc263491fc5c2dad21378fcabbacfe99454/libavcodec/v4l2_fmt.c)
及其 M2M decoder 表仍无 CAVS、RV30/RV40、MSMPEG4V3、WMV3 或 MVC
独立映射。硬件、原生驱动与标准工具的验收仍分别按上述范围完成。

固定的原版 FFmpeg [`f45a79f`](https://github.com/FFmpeg/FFmpeg/commit/f45a79f62997ee2ee23611a121ec67325e8a7395)
可严格软解 [FATE 样片库](https://fate-suite.ffmpeg.org/cavs/)的
`jizhun-lowdelay-broadcom.avs` 5 帧和 `jizhun-field-cesi.avs` 7 帧。
`bunny.mp4` 经 `dump_extra` 导出裸流后，60 帧的解码 CRC 与容器输入一致。
原版 8.1.3 对前两条样片均输出 0 帧。见
[AVS 主机复验](validation-records.md#avs-jizhun-帧边界与软解复验)。

拟议接口每个 OUTPUT 缓冲提交一个编码图像访问单元。B0 序列头随下一幅
提交，B3 和 B6 开始 I 或 P/B 图像，B2 用户数据和 B5 扩展保留原始字节，
B1 序列结束码可随末幅发送。工作机工具按这些起始码报告字节范围和散列，
供驱动接入时核对输入和 PTS。AEC slice 的补前缀需要硬件输入证据。
序列检查读取尺寸、progressive 标志、采样格式、帧率和低延迟字段，拒绝
截断头部、零尺寸、错误 marker 和超出当前 8-bit 4:2:0 契约的输入。

```sh
python3 scripts/avs-au.py input.avs --json
```

固定厂商 `vavs.c` 用 `AV_SCRATCH_9` 报告图片和 1–4 号槽。
`AV_SCRATCH_C` 提供偏移，厂商播放器直接采纳匹配的 I 图 PTS，
P/B 图可使用按帧周期推算的时间戳。接入时须实测偏移基准和 P/B 对应关系。
隔行通知可从同一画布交付两场，厂商在两场归还之后才回收槽。
现有帧池可候选采用单幅隔行 CAPTURE 缓冲，需先验证画布行布局、场顺序、
两场槽位寿命和末帧排空。SD/HD 的画布几何与色度偏移需分别核对。
[厂商实现](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/amports/vavs.c#L257) ·
[#18](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/18)

主线 Linux 已通过 [`ec9aa62a1e4d`](https://github.com/torvalds/linux/commit/ec9aa62a1e4d151e9f14b7bda0b13438a901f904)
定义 `RV30` 和 `RV40`，可作为 5.15.79 的 UAPI 回移植依据。S805
厂商实现使用 RM 专用转发器，RV8 另外经 LMEM 加载尺寸表。已校验的
OEM V2.5.1 路径直接提交 FFmpeg 解复用后的切片表与图像字节，不重新
封装 RM 容器。现有 RM 分包往返仅用于验证解复用参考；实机接入应使用
原始解复用包，核对 FIFO、RV8 尺寸切换和参考槽回收。
[OEM 字节路径与尺寸表](validation-records.md#12-03-网心云-v251-rm-字节路径与-rv30-尺寸表参数)。
两个原始 RV30 样片已确认使用静态非零 RPR 索引，并选中不同于容器
声明的尺寸。流内切换和 S805 的 LMEM 表接入仍待验证。
`scripts/rm-rpr-scan.py` 检查每个 slice 的偏移、RPR 前缀保留位和索引，
并拒绝同一编码图像内选中不同尺寸；保留首 slice 统计并另报全部 slice
统计。完整 slice 前缀还核对图像类型、时间戳、首宏块范围和单调起点，
LMEM 尺寸字检查基准尺寸是否能放入其 8-bit 分量。完整熵解码使用独立软件参考。
同一入口也检查 RV40，从各 slice 的标准尺寸码或转义尺寸读取几何，按标志继承
当前图像或上一幅图像的尺寸，并核对类型、时间戳和首宏块。RV40 报告列出
I/P/B 数、slice 数和实际尺寸，便于准备原版 FFmpeg 的独立软件参考。
[分包与微码对照](validation-records.md#realvideo-rm-分包往返与微码对照) ·
[备用尺寸复验](validation-records.md#rv30-备用尺寸选择)

MVC 的厂商固件按视图分别申请参考区和显示槽，通过显示 POC 配对，
以基础视图的字节偏移查找 PTS，回收命令分别携带视图号和槽号。
工作机用 [JMVC 8.5](https://github.com/cmurphy/JMVC/tree/5a96c1aa777f112582c5beceecb940108c38c87b)
生成 320×240 双视图短流，含跨视图预测。参考解码两路各 9 幅，
分别与编码器重建图逐字节一致。提取基础视图后，原版 FFmpeg
也逐像素通过。两路实机图像和标准 CAPTURE 布局继续由
[#28](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/28) 跟踪。

同一完整 MVC 输入（SHA-256
`2bb0838ab29ada32fae347af08929d58ceb51106beb4994540282dc9237805d5`）
由原版 FFmpeg 6.1.1 严格解码时在从属 SPS 处失败。默认容错模式输出
9 幅，其可见 Y/U/V 仅与 JMVC 的基础视图完全一致。双视图验收须与
JMVC 的两路各 9 幅比较，并核对视图标识和 POC 配对。

按固定厂商 `vh264mvc.c` 的分配公式，若两视图均为 Level 4.1、
1920×1088、四个参考项，则每视图要 9 个解码或显示槽。两路图像槽、
参考工作区和 640 KiB 固件工作区合计 61.88 MiB。加本项目的 4 MiB
VIFIFO 已达 65.88 MiB，尚未计 CAPTURE 或其他业务。该计算约束直接
移植的资源预算。320×240 双视图样片可作为后续独立验收输入。
主机预算入口按相同固定公式计入两视图图像/参考区、固件工作区、4 MiB
VIFIFO 和指定数量的额外 CAPTURE 缓冲。

```sh
python3 scripts/mvc-budget.py 320 240 --references 4 --level 41 --capture-buffers 5
```

[固定厂商实现](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/amports/vh264mvc.c#L485)

[codec-events.py](../scripts/codec-events.py) 对固定 AVS、RealVideo 和 MVC
显示/回收协议重放 JSONL 事件。AVS 四槽的场输出要释放两次，RV 每图一次；
MVC 按 POC 配对两视图、分别回收，并等待邮箱确认后复用槽位。重复释放、
未配对视图、忙邮箱、错误回收字和未释放所有权的 drain 均拒绝。
reset 显式放弃此前所有权；MVC drop 通知因缺少已验收策略而拒绝。
输入为 picture(word[, poc, offset])、release(slot[, field]) 或
release(poc)、recycle(word)、acknowledge(word=0)、reset 和 drain。

~~~sh
python3 scripts/codec-events.py avs build/reports/mailbox-events.jsonl
python3 scripts/codec-events.py mvc build/reports/mvc-events.jsonl --slots 16
~~~

这项主机检查不注册新格式，不证明真实固件/缓存/PTS 或取消行为。

11-28 一手源码与 UAPI/工具链再核对补充确认：`linux-5.15.79` `videodev2.h` 仍无 `AVS`/`RV30`/`RV40`/`DIV3` 压缩格式（已含 `V4L2_PIX_FMT_XVID` 与 `V4L2_PIX_FMT_H264_MVC`），官方 FFmpeg 7.0.2 亦无 `wmv3`/`avs`/`rv*`/`div3`/`h264_mvc`/`jpeg` M2M 解码器映射；`vreal.c` 依赖 `rmparser` 与 RV8 `LMEM_DMA`，`vh264mvc.c` 依赖 CCPU `CPC_P=0xc00` 与双视图 DPB。当前仅 [#30](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/30) 独立 JPEG 解码已完成移植并补全 `SOF2` 拒绝、`STREAMOFF` 重开、1295 字微码核对与 `JPEG->H264` 验收，其余 P3 路径继续保持研究/开放状态，不开放虚假能力枚举。

旧格式 IRQ handler 已纠正一个确定的错误边界：MPEG-1/2 的1–8、
MPEG-4/VC-1/MJPEG的1–4固件槽号先验证再转换为零起始索引。旧取模行为会
把9或5之类越界通知别名到有效图片；当前错误通知终止队列并清邮箱，不交付
或回收错误槽。实际 handler 主机回归覆盖正常、空通知、越界和零槽状态。
`VC-1` 中断已读取 `VC1_REPEAT_COUNT` 作诊断并保留 V4L2 有状态单解码图像每缓冲语义（不合成重复像素帧），
当前仍仅交付 `SA00040` `6/7`、`SA00050` `14/15` 唯一图像（已输出零误差），不能替代隔行/尾图闭合验收。

## 旧格式验图入口

当前 [m4v-frame-compare.py](../scripts/m4v-frame-compare.py) 的 raw canvas 模式
按驱动实际32字节行宽/高度对齐及64 KiB平面容量读取，覆盖854×480等非64
倍数宽度；旧64字节布局必须显式 `--canvas-align 64`。参考为 `yuv420p`，
`--ref-format nv12` 可读取交错参考。所有raw输入必须包含完整帧，空输出、
截断、乱序、少/多帧均失败；每幅匹配后检查全部可见Y/U/V像素，输出各平面
MAD/PSNR，`--max-mad` 限制每平面的平均绝对误差（默认2）。
`--max-luma-block-mad` 同时限制每个可见 16×16 亮度块的平均绝对误差，
边缘不足 16 像素时按可见样本计算。图案签名用于定位帧序，图片内容验收使用原始像素。

```sh
python3 scripts/m4v-frame-compare.py hardware.nv12 software.yuv \
  --size 854x480 --canvas --bands 16 --max-mad 2 --max-luma-block-mad 2
```

[MPEG-2顺序诊断](../scripts/m2v-frame-order.py)也使用同样canvas布局与完整帧
检查；相邻像素相同的图片优先保留原位置匹配，避免误报乱序。其每4个亮度
样本检查属于局部顺序诊断，不替代上面的全平面检查。

主机回归复现并纠正三个旧工具缺陷：反向帧序和两端空输出错误通过，以及
当前32字节stride被旧64字节读取；同时覆盖色度交换、同均值亮度损坏、
短输出、畸形签名和旧布局。历史记录保留原时间与验证强度，不把工具修复
倒推为某个旧故障的原因，也不据此宣称当前驱动完整解码通过。

## 已部署模块的短时性能快照

2026-11-23 使用当前在役 `3c7d785` codec、原 `5.15.79-meson`/64 MiB CMA，
模块没有切换。固定 1080p 静态彩条、30 fps、60 图（2 s）：

- H.264 硬解→4 Mbps H.264 硬编，完整软解为 60/60，命令墙钟约 4.052 s，
  约 0.494×；转换累计 558 ms，输入拷贝 248 ms，无 DMA-BUF 直读。
- null 输出下，FFmpeg 内部解码耗时 1.653 s、60 图；命令总墙钟 2.366 s。
  加 `scale=1280:720` 后，内部耗时 5.023 s、60 图，命令总墙钟 5.882 s，
  子进程 CPU 约 7.369 s。输出完整计数不代替像素/质量验收。
- 原始视频写入 tmpfs 的对照为 10.008/7.393 s，包含 rawvideo 编码与 I/O，
  不用于硬件吞吐判断。转换计数约 7–14 ms/帧，负载差异明显。

这些是同一静态源的有界测量，没有音频/HLS，也非满吞吐、画质比较或新的
稳定性验收。缩放 CPU 开销有直接测量依据，GE2D 优先验证该收益；不能从
计数相加预测实际加速。原件在忽略报告目录，当前没有永久公开附件。

工具入口见[阶段测量](performance.md)，精确已安装来源见[部署快照](rollout-status.md)。
