# 后续开发

本页是当前工作与下一验收条件的索引，按 2026-12-28 的 GitHub issue、
正式发行包及版本化验收结论核对。能力范围见[能力与限制](docs/validation.md)
和[厂商能力追平](docs/codec-parity.md)，在役来源见
[部署快照](docs/rollout-status.md)。历史结果保留原日期、源码与二进制身份，
详见[验证记录](docs/validation-records.md)，不自动继承到后续候选。

当前正式版 v0.6.47（源 `536e41d`）已接受 WanOS 热部署，配套 OpenList
`3bb56a11` 优化视频共享管道的启动探测，encoder 修复 M2M 交还的计时竞争。
完整 1080p H.264/AAC 1800 帧内容/音轨/PTS 与持续 8 MiB 预留通过，正式
API 48.80 s（1.229×）。五槽 CAPTURE、两槽严格输入、普通 NEON、官方
FFmpeg、原 64 MiB CMA 和启动内核保留。实际回退 v0.6.46、两轮健康和
发行包一致性通过；1.3×、HEVC 更广持续余量、长稳与启动失败恢复仍开放。
见[正式包验收](docs/validation-records.md#v0647-共享视频启动探测与计时修复)和
[性能任务](docs/performance.md)。

## 当前工作与下一条件

少拷贝、GE2D 独立 CAPTURE 缩放与完整应用性能继续衔接推进。主机承担
实现、素材、软件参考、回归和构建；设备只做无法离线证明的有界内容与恢复
验收。P0 表示故障严重度，历史根因调查与可独立完成的主机工作并行。

| 工作 | 实际进展 | 下一验收条件 | Issue |
| --- | --- | --- | --- |
| 少拷贝与共享缓冲 | 标准 DMA-BUF 交接、直接读写、真实缓存 fence、取消/重开和资源回收已有有界实测；12-13 `f317538` 的原版 GStreamer 动态共享 HLS 通过。 | 当前组合的完整解码→转换→编码链在相同输入/质量下证明 CPU、内存和吞吐收益，满足持续 CMA 余量及可靠性门槛。 | [#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) |
| decoder GE2D 缩放 | `f317538` 的 H.264/HEVC 比例、缓存 CAPTURE、源尺寸/裁剪切换、旧尾 LAST、两种停流顺序及真实超时恢复通过；原版 GStreamer 1.28.10 动态链各 12/12。 | 在实际交付组合上补齐完整标准应用链与持续收益、CMA 和异常恢复；短片像素/fence 通过不替代这些条件。 | [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32) |
| 1080p 完整转码性能 | v0.6.47 真实 API 的 H.264/AAC 1800 帧完整内容与 8 MiB 预留通过，正式 48.80 s（1.229×）；短流启动探测优化与计时竞争修复已交付。 | 优先定位编码等待与供帧空闲；保留同输入、质量、码率和缓冲预算，H.264/HEVC 60 秒输出需 ≤46.15 s（≥1.3×），补更广持续余量与实际播放。 | [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7) |
| 第二次 LAN/Tailnet 同时失联 | 被动网络采样与有界复查没有取得新的失联现场；第一轮共享时钟解释不套用于第二轮。 | 可独立保存的故障现场、时序与机制证据，再做必要修复与回归；当前保留开放并搁置主动复现。 | [#4](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/4) |
| 冷启动与整包回退 | 自动加载保护和独立热回退已实测；v0.6.46 已实际回退 v0.6.44，整包与原应用恢复通过。 | 具备独立救援条件后验收当前包冷启动与异常重启；热回退不替代启动失败恢复。 | [#6](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/6) |
| 读取异常与服务退出 | SDHC 完成修复内核已于 12-26 正式部署；长片仍出现 MMC 重试，错误完成记录 `bytes_xfered=0`，最终文件与服务检查通过。 | 继续保留现场并定位历史读取/服务异常因果；当前有界健康检查不关闭长期可靠性问题。 | [#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34) |
| H.264 未配对场 | 场身份与几何校验、原子封口和真实 PCM 成对场软件参考已补齐；未配对有效场仍拒绝封口，元数据配对不能替代像素完成。 | 明确 S805 固件的单场完成协议，补合法单场/缺互补场的内容、POC/PTS、槽所有权、排空与恢复验收。 | [#36](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/36) |
| 自然早期 WMV3 B/BI | #17 已完成早期 I/P 原生转换和尾帧验收；B/BI 有合成语法/像素回归，自然 RTM B 帧已有覆盖。 | 有来源/许可/哈希的自然早期 B/BI 样片，独立软解、原生转换、全平面/PTS/LAST/EOS 和取消重开；缺样片时保留明确边界。 | [#37](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/37) |
| AVS JiZhun | 原生 AU/序列校验与失败事务回归已进入源码；同芯片 handler 候选仍未注册。 | 标准 FOURCC/官方客户端契约、workspace DMA 与 block 画布、场回收及末帧 EOS，然后验证实际内容和恢复。 | [#18](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/18) |
| RealVideo 8/9 与 RV10 边界 | 原生 RV30/RV40 extradata、RPR 和全 slice 身份校验已进入源码；FIFO/LMEM handler 仍未接入。 | workspace 范围、RV8 LMEM 单位、原始包 FIFO/画布、参考回收与 EOS 的实际验证；RV10 判别与官方 FFmpeg 映射仍独立开放。 | [#27](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/27) |
| H.264 MVC | 原生 subset SPS/扩展切片、两视图所有权和资源门槛已进入源码；JMVC 两视图各 9 帧参考可重建，未注册硬件能力。 | 总 ANC ≤32，内部三平面画布与 CAPTURE 协商分离；证明硬件 EOF、视图间引用、两视图完整内容及恢复。 | [#28](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/28) |
| DivX 3.11 标准客户端 | 原生 DIV3 输入、系数规范化、536 幅内容与损坏后恢复已验收；修复随 v0.6.27 发布，后续正式包复验通过。 | 上游 DIV3 UAPI 与官方 FFmpeg MSMPEG4V3 M2M 映射仍缺；保持官方 FFmpeg，不重复开发已完成的原生修复。 | [#29](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/29) |
| 原厂同机对照 | 官方 V2.5.1 恢复镜像全长 MD5/SHA256 已验证，配置与阶段工具已准备；尚非迅雷消费版或同机内容/性能证明。 | 可独立恢复的 S805 上做同输入、质量、时钟、内存条件的播放/导出/转码对照；不把原厂播放速度当转码吞吐。 | [#33](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/33) |

共享链的版本范围与已通过的短时检查见
[动态链验收](docs/validation-records.md#12-13-当前编解码组合与原版-gstreamer-动态链)；
后续共享前缀、MMC 现场及主机修复见
[共享与内核边界](docs/validation-records.md#12-13-7-共享前缀与-mmc-完成修复)。
后者的 SDHC 修复已于 12-26 进入在役内核；#34 的读取/服务异常因果未定。
暂缺现场恢复与启动失败回退条件时，继续主机开发，不以生产持续压力替代取证。
当前硬件专用 GE2D 参考槽优先尝试普通连续页，失败后回退 coherent 分配，
CPU 读取与暂存面保持 coherent 路径。分配/取消/回收回归不证明持续 CMA 余量；
新的主机增量与自然早期 WMV3 样片缺口见
[本轮主机范围](docs/validation-records.md#12-13-原生输入与协议组件主机增量)。

## 已完成项与重新评估条件

| 状态 | 已完成范围与保留边界 | Issue |
| --- | --- | --- |
| 已完成 | 早期 WMV3 TTBLK/4MV 原生输入、四条 I/P 长流共 1,960 幅、额外长流/尺寸/合成早期 B 与尾帧/取消恢复。自然早期 B/BI 转交 #37，官方 WMV3 M2M 映射仍是客户端边界。 | [#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17)（completed） |
| 已完成 | v0.6.39 SW_MIX 的 320×240 静态 300 kbps 与 640×360 运动 500 kbps 分别完整交付 12/12 与 60/60 帧，平均 296.9/470.6 kbps，内容/PTS/GOP 通过。此为有界 VBR 验收，严格 CBR 仍不支持。 | [#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)（completed） |
| 研究结案 | 固定 S805 厂商树缺可用长期 RPS/RPM/MPRED 协议，不开放 HEVC 长期参考；取得同芯片长期引用协议与可复现实机内容新证据后再重开。 | [#21](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/21)（not_planned） |

MPEG-1/2/4 与 VC-1 尾帧、H.264 IRQ/EOS 回归、HEVC tiles、H.263、独立 JPEG、
编码多会话及 GE2D 格式/矩阵/旋转/混合的原 issue 已完成；其有界范围见
[能力与限制](docs/validation.md)。这些结案不保证所有码流、任意并发或持续可靠性。
高级 H.264 编码与逐 slice 提前交付的研究结论分别见
[#20](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/20)、
[#22](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/22)，实现仍需同芯片可执行协议。

## 应用与交付

OpenList 后端/前端改动留在应用 fork，FFmpeg 保持官方原版。配套镜像与端到端
回归 [#12](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/12)、
[#13](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/13) 已完成，
新共享链的实际 WanOS API/播放和收益仍由 #7 验收。
OpenList `cc834ca` 的 v5 候选通过主机软件 API/HLS 与浏览器检查，镜像文件已交付，
在役 OpenList 仍为 v4.2.10-4；文件交付不构成新镜像运行或硬件应用验收。

每个可独立交付的增量按实现、主机检查、必要实机验收、提交推送、发版部署和
业务复查推进，条件与来源按[CI 与发版流程](docs/release.md)记录。
本次概览同步由 [#38](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/38)
跟踪，以 `make test`、文档链接和仓库内容检查完成收尾。研究内核/跨板的
构建与救援边界见[移植记录](docs/research-validation.md)；完整厂商追平仍未完成。
