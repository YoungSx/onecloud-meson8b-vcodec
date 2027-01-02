# 验证与故障记录摘要

以下是自 2026-11-13 起的历史验证结论，不替代后续构建的实机验收。环境为
OneCloud S805/Meson8b、原 Linux 5.15.79-meson、64 MiB CMA，除非另行说明。
当前模块精确来源以[部署快照](rollout-status.md)为准。

2026-11-23 按[仓库规则](repository-policy.md)将原始日志、逐帧结果、试验脚本
及报告 JSON 独立归档；旧记录的基线是 `bd47ef8`。原件现仅在本地校验归档
和既有 Git 历史中保留，没有新的永久公开附件。下文保留成功、失败、修正
与未验证范围，不需要原始附件才能理解结论。

## 解码与帧池

11-13 H.264 解码完成 1080p Baseline 与 High/B 帧逐帧软件参考比较、重复
会话、尺寸切换和损坏输入检查。缓存别名加字节序转换降低了 CPU 成本；
这些是早期路径的结果，不能自动替代当前帧池验收。

11-14 HEVC Main 8-bit：小流 10/10、1080p/B 帧 30/30、854×480 crop 10/10
完整图像哈希匹配；缺失/截断固件错误后新会话恢复，损坏流由五秒 watchdog
限制等待。中间八帧 stride/EOS 试验不算最终通过。早期独立 FFmpeg 带
可选 drain 补丁；后续原版工具检查见下文。HEVC handler 来源为 unifreq
`e7a67bbcd082c6038daa4ff1ab863cb648fa32b9`，S805 RPM/scratch 协议与 GX 不同。

11-15 输出转换修复 canvas 对齐容量、裁剪与旧 crop 状态越界。对齐 1080p
NEON 转换约 7–8 ms，标量约 15–16 ms；非 8 字节对齐窗口仍约 21–23 ms。
这只是转换段耗时，不是完整转码吞吐。旧“GE2D 没有 endian 选项”的否定
判断已被[厂商来源复核](capability-recheck.md)纠正。

11-19/20 帧池候选 decoder MD5 `15d5c77d25225e8ba7a42519ee5da152`：

- H.264/HEVC CAPTURE 1/2/4/20/32 与软件参考一致；四参考 B 帧流 120/120。
- H.264 130 图、HEVC 50 图尺寸切换在 CAPTURE 1/2/4/8/20/32 通过。
- 1080p 解码/编码并发完成；HEVC 最低 CMA 8 KiB，四参考 H.264 最低
  636 KiB，说明余量非常小，不能保证任意码流并发。
- H.264 额外槽由 5 减到 2，每 1080p 会话节省 9 MiB。VIFIFO 2 MiB
  只通过尺寸切换，收益不足且缺少全矩阵验证，因此未采用，保持 4 MiB。
- 余量 2 曾出现一次零字节 FFmpeg 输出，失败时 stderr 未保存；随后
  300 次定向复验完整通过、30 分钟 439 轮通过。样本不足以区分槽数退化
  与工具/旧路径问题，不能把这次故障等同于历史 299/300。

11-22 `5fedae9` 部署修复 IRQ 完成等待、异步交付/槽生命周期、EOS 出队、
DMA/VUI 和共享资源边界。H.264 回收邮箱代际修复后，CAPTURE 1/4 的
130 图切换签名恢复，部署后 CAPTURE 1 的 H.264 130/HEVC 50 通过。
第二 decoder 句柄能力查询可用，忙时 STREAMON 为 EBUSY，释放后接管正常。

## 旧格式完整性

MPEG/VC-1 结束包必须先按 ESPARSER 的 4 KiB 最小包及搜索码要求填充。
该修复曾让 MPEG-2 小流从 88 恢复到 90 图，但不保证所有尾图释放：
150 图 B 流可为 149/150 或 150/150，完整情况才与软件图像/顺序一致。
11-17 的 20 次 B 流检查有 14 次完整，短流丢的是最后解码的一幅 B 图。

MPEG-4 检查中有 88/90 输出及 B 图局部损坏；追加同一 VOP 可以诱使固件
释放尾图，但所需数量随流而变，可能重放/污染图像，因此未采用。早期按
整个 canvas 推断“底部四个宏块行损坏”的分析已修正；有效图像比较仍确认
内容错误。VC-1 advanced 有尾图/重复显示边界；WMV3 与 AVS 仍是独立集成项。

11-22 common LAST 不再由输入包计数猜测 custom drain 的完成，结束码
写入失败传播到两队列。三次 H.264 300/300、三次 HEVC 30/30 通过；
CAPTURE 1/8 的旧格式仍有 MPEG-2 89/90 或 149/150、MPEG-4 88/90。
重排 MPEG-2 结束标记导致同帧数但图像错序/多图，已撤回；增加 100 ms
quiet delay 也未消除尾图缺失，已撤回。不能重放或伪造图片来通过计数。

后续工作机核查发现旧比较器可错误通过乱序或双空输出，并默认使用64字节
stride，而当前驱动使用32字节。现已修正并添加全可见Y/U/V MAD/PSNR检查；
工具入口和边界见[全平面验图](codec-parity.md#旧格式验图入口)。原批320×240
的两种stride相同，不据该工具缺陷撤销或扩大历史结论；没有新硬件验收。

## H.263 PLUS 工作机验证

11-23 源码 `5f4a60d`，ARM构建目标为原5.15.79-meson配置；外部与additive
入口decoder均为SHA256
`761d26afe9d3398112964a264cf587fcafb0296b654e35d700affdd1eed5acf0`。
新增18幅官方FFmpeg 6.1.1生成的PLUS I/P中间流与固定libamcodec参考逐字节
一致，覆盖128×96、164×100、320×240、704×396/404/576、GOB、自定义时钟
及扩展像素比例。164×100三图改写一幅为UFEP=0后，官方软解三幅哈希不变。

主机真实解析/转换/尺寸协商函数通过C ASan/UBSan及96项Python回归，
包含失败头状态隔离、容量、截断、可选工具拒绝、1916×1080全宏块和GOB
行号边界；完整内核/两个模块入口、补丁零fuzz应用和严格checkpatch通过。
默认Overlay的既有数字phandle警告仍存在。记录标识为`h263-plus-5f4a60d`，
原件完成工作区外本地SHA256归档校验，无永久公开附件。此次未部署/重启，
没有硬件像素、EOS、CMA/吞吐或迅雷出厂系统对照结果，不构成追平验收。

## 显示元数据工作机验证

11-23 driver源`8ca1717`，5.15.79-meson原配置外部/additive的decoder均为
SHA256 `104e695233bad1fe4b2e34c9d3b6db0bd9e03d573e526199b38fdb639de150c1`。
原内核CROPCAP链路在缺selection回调时为ENOTTY，只补selection仍因旧
pixelaspect类型判断为EINVAL；完整修复后两种CAPTURE类型均返回规范y/x。
MPEG-4/VC-1标准/扩展/保留比例、H.263头状态与失败隔离、H.264原表行为，
以及coded crop与COMPOSE原点，通过实际回调和内核函数ASan/UBSan回归。

FFmpeg修复源`d2fa162`仅在已有`--bugfixes`下启用。固定7.0.2原函数将
CROPCAP 11/12直接作为SAR；标准方向应为12/11，独立最小修复后通过。
99项Python回归、C sanitizer检查、完整ARM内核/双模块构建和补丁零fuzz/严格checkpatch，
以及两种FFmpeg静态ARM构建通过；QEMU版本检查不执行硬件。默认upstream
源码逐字节核对官方tarball，保持默认产物为upstream；原版非方形像素查询
仍有上述bug。默认Overlay既有phandle警告及静态工具DNS链接警告未改变。

记录标识`legacy-aspect-8ca1717`，原件和两种工具在工作区外本地SHA256归档
校验，无永久公开附件。本轮未部署/重启；无新硬件图片、EOS、CMA/吞吐
和迅雷原版对照，不继承旧模块的验收，不宣称追平完成。

## 11-24 编码 SAR 工作机验证

driver源`6197af5`，原5.15.79-meson配置外部/additive encoder均为SHA256
`48bfa619e3a392418ed5f1f358cdbed20a85a172b9fdf16f8d484c7cac748aa4`。
标准SAR四控件与cluster接入SPS，菜单Extended=17转为NAL值255，整数经
内核规范化到1–65535；默认关闭，流内变更为EBUSY，相同配置可重复设置。
实际control/default/事务/缓存SPS函数及所有标准IDC、扩展边界、crop/色彩/
帧周期共存通过C ASan/UBSan，101项Python回归及严格checkpatch通过。

build源`0213736`仅启用官方h264_metadata组件，7.0.2源码文件核对官方
校验tarball，默认产物为upstream；ARM静态工具和完整内核/双模块入口通过。
6.1.1主机9路、7.0.2 ARM/QEMU 8路软件Main/B测试流，各12幅完整Y/U/V
图像哈希相同，含854×480非整宏块、1:1/12:11/3:2/17:13和满字段65535/
65535，官方过滤器输出17:13也一致。这些流由软件生成，用于SPS写入保真，
没有执行HCODEC或证明Main/B硬编码。控件关闭不写SAR字段。

65535/1单独测试在两版原工具中被忽略SAR并出现2/12短输出，原件与stderr
保留为失败，不计入上述通过流；不能声明全部16-bit比例组合兼容。内核
Overlay既有phandle警告及静态工具DNS链接警告仍保留。
记录标识`encoder-sar-6197af5`，原件、模块、工具在工作区外本地SHA256归档
校验，无永久公开附件。未部署/重启，无新增硬件图片/EOS/CMA/吞吐或迅雷
原版对照，完整追平目标未完成。

## 11-24 HEVC 参考状态工作机验证

源`981d8a6`，原5.15.79-meson配置外部/additive decoder均为SHA256
`ea60026d935ac80bbae5b4cd2328dd368628c76e5c4e5469864459ec125e1ea4`。
真实函数修复前可复现三项失败：负POC被误判过去/未来、前导/非参考图片
更新pocTid0，以及MPRED长期参考状态未清零；修复后回归通过。14,976组
POC/基准组合与固定官方FFmpeg函数一致，覆盖4/5/8/16位LSB、正/负POC、
回绕、三个temporal层及VCL/IRAP类型。102项Python及C sanitizer回归、
严格checkpatch、完整ARM内核/双模块入口和补丁零fuzz/源一致性检查通过。

固定S805厂商代码把三个LongTerm字段设为0/TODO；当前只清零已支持路径的
长期状态，没有移植未知协议，不宣称长期参考可用或硬件不可能。
记录标识`hevc-reference-state-981d8a6`，原件在工作区外本地SHA256归档校验，
无永久公开附件。默认Overlay既有phandle警告仍在。未部署/重启，未进行
硬件图片/EOS/CMA/性能或迅雷原版对照；主机组合不构成前导图片实机验收。

## 11-24 HEVC 每slice校验工作机验证

源`03f10f1`，5.15.79-meson原配置外部/additive decoder均为SHA256
`b44e069181c8024f1610c26256bcb7f9eaf72a2daa14604efdd8499c7814b715`。
旧RPM路径在非首slice快速返回前不校验后续POC/MPRED使用的字段；实际
函数修复前在损坏POC位数测试中错误返回成功，修复后拒绝九类损坏字段，
包括空几何通知。正常独立/依赖slice保持几何，首slice的格式校验保留。

104项Python/C sanitizer回归、严格checkpatch、完整ARM内核/双模块入口
和补丁零fuzz/源一致性检查通过。实际MV地址函数检查12槽、三种CTU尺寸、
首/尾地址；最大每槽261120字节，固定区域262144字节，没有跨入下一槽。
这只核对已声明预算，未证明DPB选择、MV内容或真实多slice图片。
记录标识`hevc-slice-validation-03f10f1`，原件在工作区外本地SHA256归档校验，
无永久公开附件。默认Overlay既有phandle警告仍在。未部署/重启，没有新
硬件图片/EOS/CMA/吞吐及迅雷原版对照，不构成追平验收。

## 11-24 HEVC DPB预算工作机验证

源`9cde55c`，原5.15.79-meson配置外部/additive decoder均为SHA256
`435bfc6e15345cc933b46e9d5b036c99a92d511ff9076afaf509ee519fae7d08`。
修复前实际RPM函数对零重排/DPB 10仅选择6槽，回归失败；修复后纳入SPS
声明上界。真实SPS解析/输入检查覆盖DPB 10→5预读、不降低上界及超过本路径上限的DPB 11
拒绝；实际IRQ/地址表函数覆盖6→10增长、既有引用保留、不交付LAST/尺寸
切换、重复IRQ无额外分配、较小预算不缩池及ENOMEM中止当前片段。

106项Python/C sanitizer回归、严格checkpatch、完整ARM内核/双模块入口
及补丁零fuzz/源一致性检查通过。会话内最大声明可能提前占CMA，预算不
等于所有码流/并发均可分配；精确参数集/crop选择、低延迟多引用图像、EOS
和实际CMA/吞吐仍需硬件验收。原MV12槽及重排余量没有扩大。
记录标识`hevc-dpb-9cde55c`，原件与模块在工作区外本地SHA256归档校验，
无永久公开附件。默认Overlay既有phandle警告仍在。未部署/重启，无迅雷
原版硬件对照，不构成完整追平。

## 11-24 HEVC 引用完整性工作机验证

源`e0df12f`，原5.15.79-meson配置外部/additive decoder均为SHA256
`7fff6316ddad59d007651a01b1bb5f91494afe1a335e74a80d9e4321f5aa7ff1`。
旧引用列表遇到缺失图片后continue，后续条目会占错硬件索引；实际函数回归
修复前失败，修复后先解析全部所需引用再写表。覆盖正常P/B顺序、L0/L1
缺失、未保留引用、越界槽、自引用/空列表、TMVP索引/图片缺失和I slice
旧col指针重置。当前slice类型同步，错误向调用链传播，阻止后续硬件阶段。

108项Python/C sanitizer回归、严格checkpatch、完整ARM内核/双模块入口
及补丁零fuzz/源一致性检查通过。正常程序化参考表保留原顺序，错误路径
不写部分参考表。主机替身未执行MC像素运算，不宣称参考损坏的图片恢复或
正常多引用HEVC实机内容通过。记录标识`hevc-reference-integrity-e0df12f`，
原件/模块在工作区外本地SHA256归档校验，无永久公开附件。默认Overlay
既有phandle警告仍在。未部署/重启，无新增硬件图片/EOS/CMA/吞吐及迅雷
原版对照，不构成完整追平。

## 11-24 HEVC 随机接入工作机验证

源`703e95c`，原5.15.79-meson配置外部/additive decoder均为SHA256
`897841d06aaff07051712cac3255d3f51096dcd8e76b6fcabc9ce085976dbcc6`。
固定S805厂商CRA/BLA路径在前导RASL处跳过图片；旧移植缺失这一步。
实际IRQ回归修复前错误进入参考/像素阶段，修复后只确认固件继续搜索，
首slice消耗对应时间戳，保留旧重排图片与后续记录。覆盖有符号POC、两类
RASL、RADL保留、连续CRA、BLA、CAPTURE协商/重试及字段错误拒绝。

110项Python/C sanitizer回归、严格checkpatch、干净完整ARM内核/双模块
入口及补丁零fuzz/源一致性检查通过。官方FFmpeg 6.1.1软件参考：320×192
的36图open-GOP流，从CRA开始的27 AU丢弃3幅初始RASL后输出24图，各图
SHA256与完整解码对应后缀一致，后续CRA的3幅RASL保留。该参考不执行
移植驱动的固件或像素硬件。记录标识`hevc-random-access-703e95c`，原件、
源码及模块在工作区外本地SHA256归档校验，无永久公开附件。默认Overlay
既有phandle警告仍在。未部署/重启，硬件跳转、EOS、CMA、吞吐及迅雷
原版对照均未新增验收，不构成完整追平。

## 11-24 HEVC 16槽容量工作机验证

源`3e32ca5`，原5.15.79-meson配置外部/additive decoder均为SHA256
`5bb5b142471a8a3fd47a51414b3382a71695ec43e37b11d6f7a20f0ce1ef3d59`。
固定S805厂商`vh265.c`有16个PIC及`0x40000*16` MV区域；旧移植最多12槽，
SPS只接受DPB≤10。真实320×192 Main流声明DPB=16/reorder=0，旧检查返回
EINVAL，修复后通过；46字节最小SPS与来源/许可已纳入独立C回归。

110项Python/C sanitizer回归、严格checkpatch、原配置完整ARM内核/双模块
入口及补丁零fuzz/源一致性检查通过。覆盖16槽全部MV首尾地址、16/32/64
CTU、重排上限、同几何扩容保留引用、分配失败和SPS预读预算。官方ARM
FFmpeg 7.0.2未修改构建与官方6.1.1软件参考均完成32图，逐帧SHA256一致。
软件参考不执行移植的固件或MC像素运算，16引用及高重排硬件内容未验收。

固定workspace增长1 MiB；16槽1080p参考面本身约48 MiB，不保证64 MiB CMA
下的完整解码/编码并发。记录标识`hevc-capacity-3e32ca5`，原件、源码和模块
在工作区外本地SHA256归档校验，无永久公开附件。默认Overlay既有phandle
警告仍在。未部署/重启，无新增硬件EOS、CMA、吞吐或迅雷原版对照，
不构成完整追平。

## 11-24 HEVC 几何与引用生命周期工作机验证

源`7d574fc`，原5.15.79-meson配置外部/additive decoder均为SHA256
`6b7bcebf78a342d26c98bc90827e9bd3c1f7fa7e2338705edb5d05e88e7e2ed9`。
编码320×192→384×192而裁剪后均为320×192时，旧判断漏掉参考池切换，
可能沿用较小缓冲。当前编码尺寸/CTU布局与显示尺寸独立判断；编码变化
交付旧图后释放引用，显示变化保留引用直到RPS更新。等容量不同几何不再
只遗忘描述符而留下槽占用；flush清当前/col指针，旧尾图只计数一次。

实际函数回归修复前失败，修复后覆盖编码/显示变化、预算增长、引用释放、
空flush及指针清理。112项Python/C sanitizer回归、严格checkpatch、原配置
完整ARM内核/双模块入口及补丁零fuzz/源一致性检查通过。主机替身未执行
固件或像素运算，不证明实机尺寸/窗口切换、尾帧或CMA恢复。
记录标识`hevc-geometry-lifetime-7d574fc`，原件、源码和模块在工作区外本地
SHA256归档校验，无永久公开附件。默认Overlay既有phandle警告仍在。
未部署/重启，无新增吞吐或迅雷原版对照。相同编码尺寸的SPS/AU关联仍未
完成，不构成完整追平。

## 11-24 HEVC 参数集与AU关联工作机验证

源`b9ebf68`，原5.15.79-meson配置外部/additive decoder均为SHA256
`353e34e2c3ab0f48f249260e4a6c7b9e6f60ef6cab31d1bd50940aa182a197cc`。
旧按编码尺寸选择SPS，预读后一个窗口会把已排队的320×192图片误裁为
316×192；实际函数回归修复前失败。当前按PPS→SPS ID解析窗口，并为每个
AU保存VIFIFO位置和不可变快照，首slice消费、后续slice/CAPTURE重试保留。
取消/EOS清未消费记录；准备后的时间戳/填充失败在DMA前中止会话。

114项Python/C sanitizer回归、严格checkpatch、原配置完整ARM内核/双模块
入口及补丁零fuzz/源一致性检查通过。覆盖相同ID替换、不同PPS/SPS映射、
缺失/截断/越界参数、后续slice、快照取消/分配失败、输入位置32-bit回绕
和提交错误。官方6.1.1软件参考的合法新IRAP/SPS/PPS切换流完成33图：
编码均320×192，首图显示320×192，其余316×192；使用标准`flags +unaligned`
取得精确左裁剪，软件无解码错误。实际输入前缀函数对33 AU逐一匹配窗口。
软件参考/主机替身均未执行移植固件或像素硬件，不证明实机参数切换内容。

记录标识`hevc-parameter-association-b9ebf68`，原件、源码和模块在工作区外
本地SHA256归档校验，无永久公开附件。会话SPS最大DPB仍保守预留CMA；
默认Overlay既有phandle警告仍在。未部署/重启，无新增硬件窗口、取消、
EOS、CMA、吞吐或迅雷原版对照，不构成完整追平。

## 11-24 HEVC 当前图片DPB预算工作机验证

源`9a76f63`，原5.15.79-meson配置外部/additive decoder均为SHA256
`543d7cb23bff1616d4de2d0a93a0051ee01e46a404dda71453f8c85d5794f2cb`。
旧会话SPS最大值让未来DPB=16的预读影响当前DPB=5图片，实际RPM回归
修复前预算为16，修复后为6（保留原重排余量）；真正激活DPB=16才增长。
同几何已分配槽保持，不缩减旧引用。较小预算的CAPTURE重协商过去漏写
保留槽地址，实际地址表回归复现并修复，当前重写全部实际保留槽。

114项Python/C sanitizer回归、严格checkpatch、原配置完整ARM内核/双模块
入口及补丁零fuzz/源一致性检查通过。官方6.1.1软件参考完成38图：先6幅
1080p/DPB=3，再32幅320×192/DPB=16，无解码错误；软件及主机替身未执行
固件或硬件CMA分配。记录标识`hevc-active-dpb-9a76f63`，原件、源码和模块
工作区外本地SHA256归档校验，无永久公开附件。默认Overlay既有phandle
警告仍在。未部署/重启，无新增实机内容/EOS/CMA/吞吐或迅雷原版对照。

## 11-24 HEVC dependent slice MV指针工作机验证

源`1caca5e`，原5.15.79-meson配置外部/additive decoder均为SHA256
`584e357abf15bd0752af24eb8be440bbb836ea2b38ac7b0d61760edf16b8f2fe`。
固定S805厂商`config_mpred_hw()`只在首图或新独立slice更新MV读指针；旧
移植每个dependent segment重写指针，实际寄存器函数回归修复前失败。
当前dependent segment保留已推进指针，首slice/独立slice原路径保持。
全部16槽及16/32/64 CTU、尾CTU地址和指针保持检查通过。

114项Python/C sanitizer回归、严格checkpatch、原配置完整ARM内核/双模块
入口及补丁零fuzz/源一致性检查通过。
[FFmpeg FATE DSLICE A/B/C](https://fate-suite.ffmpeg.org/hevc-conformance/)
样片由官方6.1.1软件解码，各50/50图，逐帧CRC与固定FFmpeg 7.0.2 FATE
参考完全一致；驱动实际前缀解析器接受全部150 AU，1920×1080、DPB=5、
reorder=3。A流trace确认dependent flag；A/B/C来源及SHA256随原件保存。
样片仅作为外部验证输入留在归档，没有假定其可再分发许可或提交为fixture。

记录标识`hevc-dependent-mv-1caca5e`，原件、源码和模块在工作区外本地
SHA256归档校验，无永久公开附件。主机替身没有执行固件、MV数据或像素
硬件；未部署/重启，无新增实机slice/EOS/CMA/吞吐或迅雷原版对照。
默认Overlay既有phandle警告仍在，不构成完整追平。

## 11-24 HEVC 图片输出语义工作机验证

源`043940e`，原5.15.79-meson配置外部/additive decoder均为SHA256
`75f73338714674972a7c2ec9b01c5fbd0a1320ab86a469b1ea33039f909dfca6`。
旧代码无条件show=1，隐藏参考图错误输出；实际图片分配回归修复前失败。
当前PPS/首slice输出标志随AU快照传播，隐藏图片继续解码/引用而不入待输出
计数，时间戳消费一次。RPS释放回归保证其最终回收。IRAP先完成前图正常
重排，再丢弃旧待输出或排空引用，POC=0不再强制绕过重排；50图控制流
回放正确丢3幅/出47幅。尺寸切换无旧尾图时空LAST只重协商、不标EOS，
现有H.264事件时序及故障注入仍通过。

117项Python/C sanitizer回归、严格checkpatch、原配置完整ARM内核/双模块
入口及补丁零fuzz/源一致性通过。主机解析测试覆盖0–7额外头位、PPS=63、
输出标志缺省/存在、IRAP及截断。
[FATE OPFLAG A/B/C、NoOutPrior A/B](https://fate-suite.ffmpeg.org/hevc-conformance/)
由官方6.1.1软件解码，分别500/98/96/40/47图，各图CRC与固定FFmpeg 7.0.2
参考一致；驱动前缀函数对全部800 AU的隐藏/旧图标志与官方trace一致。
仅B/C两流的pic_output=0分别2/4幅，NoOutPrior B有一次旧图丢弃标志。
这些软件/前缀检查不证明驱动固件图片数或像素正确；NoOutPrior A含码流内
EOS/CRA，当前仍无该继续路径的固件验收。第三方样片保留外部归档，未作为
可再分发fixture提交。

记录标识`hevc-output-flags-043940e`，原件、源码和模块工作区外本地SHA256
归档校验，无永久公开附件。默认Overlay既有phandle警告仍在。未部署/重启，
无新增实机输出标志/取消/EOS/CMA/吞吐或迅雷原版对照，不构成完整追平。

## 11-24 HEVC 码流内EOS序列继续工作机验证

源`6f07fb4`，原5.15.79-meson配置外部/additive decoder均为SHA256
`d862a8b40ac69e98d4d0280ae3c3d19af142c40726f96b0916bbb5dea7a6db77`。
旧固件EOS处理不区分码流序列边界与STOP终止符，提前LAST并清空后续AU。
实际IRQ回归修复前失败。当前预读计数自然EOS，驱动drain标记在parser
提交前单独发布；即使STOP已请求，旧自然EOS仍先消耗而不结束CAPTURE。
自然边界保持后续快照和重排尾图，确认前图完成，清当前/col指针及slice
位置，下一CRA重新随机接入并推断不输出旧尾图。最终drain才排空与LAST，
未知/重复终止通知中止而不重复LAST。

STOP在会话锁下等待已取走的最后OUTPUT提交，再追加终止符，后续数据等
START显式唤醒。线程屏障回归移除该锁即复现终止符先于最后输入；保留
parser失败、取消、INPUT错误及既有H.264回归。119项Python/C sanitizer、
严格checkpatch、原配置完整ARM内核/双模块入口和补丁零fuzz/源一致性通过。
标准NoOutPrior A在第26个packet含EOS/VPS/SPS/PPS/CRA；50图控制流回放
丢3幅旧尾图、跳7幅RASL、输出40。官方ARM FFmpeg 7.0.2与主机6.1.1
软件各40图SHA256相同；此前FATE CRC一致。五流800 AU前缀回归确认仅该流
含一次自然EOS，输出标志保持一致。第三方输入仅外部验证，不作为fixture。

记录标识`hevc-inband-eos-6f07fb4`，原件、源码及模块工作区外本地SHA256
归档校验，无永久公开附件。主机回放不执行固件或像素硬件，ACTION_DONE后
真实搜索继续、序列切换图片/EOS/START/CMA/吞吐均未实机。默认Overlay
既有phandle警告仍在。未部署/重启，无迅雷原版对照，不构成完整追平。

## 11-24 压缩OUTPUT偏移与扩展输入工作机验证

源`fad2e18`，原5.15.79-meson配置外部/additive decoder均为SHA256
`cb40f0384f1ee454eb72630823e5fcee9684d985812c828c78e1d28dab043883`。
Linux 5.15.79 UAPI明确bytesused包含data_offset，旧输入路径忽略offset，
实际填充函数回归复现前缀/有效载荷被改写。当前检查、封装转换、填充与
DMA使用同一有效区间；H.263/WMV3转换保留原前缀并更新包含offset的
bytesused，HEVC快照从有效NAL开始。非法区间在buf_prepare拒绝。

122项Python/C sanitizer回归、原配置完整ARM内核/双模块入口与补丁零fuzz/
源一致性通过。实际函数覆盖13/17/19/23/32/37字节偏移、转换容量不足、
前缀不变和DMA地址/长度；原零偏移回归保持。共享VP9封装修复只覆盖既有
非S805路径，不开放S805 VP9。checkpatch仅有新文件的MAINTAINERS提醒，
本独立仓库无该文件；忽略FILE_PATH_CHANGES后的代码风格检查零告警。

另核对12份固定FFmpeg 7.0.2 FATE 8-bit样片：10份尺寸范围内的实际前缀
解析通过，软件共947图CRC与参考一致；其中NUT_A有缺失参考诊断并保留，
其余9流913图无软件错误。两份PICSIZE流为1056×8440/8440×1056，按当前
尺寸限制拒绝；拒绝不代表格式完整性缺陷。该检查不执行硬件解码。

记录标识`decoder-input-offset-fad2e18`及`hevc-conformance-input-fad2e18`，
原件、源码/模块工作区外SHA256归档校验，无永久公开附件。第三方样片未
作为fixture提交。默认Overlay既有phandle警告仍在。未部署/重启，任意
offset真实DMA、图片/EOS/CMA/吞吐及迅雷原版对照均无新增实机验收。

## 11-24 解码输入DMA同步工作机验证

源`ad05151`，原5.15.79-meson配置外部/additive decoder均为SHA256
`d6bd936713c26cd85b4250fe36b0f237726628503b0ad6c36d33d27b907e9e09`。
核对原Linux 5.15.79 vb2 dma-contig：导入缓冲同步在排队前，后台输入函数
随后仍读写封装/填充；旧代码缺少DMA-BUF CPU访问配对及最终发布屏障。
实际队列回归在旧路径的DMA启动处失败。当前begin/end包围全部后台CPU
准备，end成功才继续，dma_wmb在修改完成后、parser kick前发布数据。

122项Python/C sanitizer回归、严格checkpatch、原配置完整ARM内核/双模块
入口及补丁零fuzz/源一致性通过。覆盖MMAP/非零offset、导入成功、begin/
end错误、封装检查/填充失败、后续时间戳分配失败、无inspect的填充路径与
原错误优先保留。独立移除begin、end、屏障的三种故障注入全部被断言检出；
所有失败不启动DMA且成功begin只配一次end。

记录标识`decoder-input-dma-ad05151`，原件、源码和模块工作区外本地SHA256
归档校验，无永久公开附件。主机替身仅验证调用/状态顺序，不执行exporter
缓存或真实DMA fence。默认Overlay既有phandle警告仍在。未部署/重启，
导入缓冲实机图片/EOS/CMA/吞吐及迅雷原版对照仍未验收，不构成完整追平。

## 编码、质量与码率

11-13/15 编码源 `bd1cb79` 到 `53cd705`/`2811493`：固定 QP、I/P、GOP、
force-key、控件事务及溢出恢复通过。修复 QPPICTURE 常量 26 的码流错误、
非默认 QP 范围锁死与 1 MiB 溢出快速报错。运动内容受 DRAM 时序影响可能
码流不逐字节相同，需用完整软解、码率和 PSNR 检查；不能要求 motion 二进制一致。

YUV420/422/444、RGB、BT.601/709、非整宏块宽度、连续 NV12/NV21 DMA-BUF
及多分片验证过；多分片是整帧后交付，不证明逐 slice 提前输出。
历史 JPEG 900 张 1080p 及质量/尺寸矩阵通过独立软解；JPEG full-range
行为与 AVC 不同。MJPEG 解码采用厂商色度处理，不承诺与软件逐字节相同。

11-21 码率源 `9843894791732b8fc07f9ee0b40398cd323d82d1` 的最终候选
SHA256 `366d0653cb3f34a4d7f3c5d876463a28fab857e012ba9e8a991e5ac96bd916fe`：
640×360 GOP1/2.5M 稳态由 2.900 降至 2.441 Mbps，分数帧率/1.6M 得
1.588 Mbps；同 fd 重启 100/100，运行中 force-key 未丢。1080p 合成 motion
的 1/2/4/8M 目标仍约 10.35 Mbps、QP32 饱和，不是所有影片的固定下限。
预排四幅 noise 仅发生三次溢出，终止队列后不继续启动第四次，随后恢复。

11-21 峰值/CPB 源 `00749671b7f0f1887f323cfadb278ea6f29aad04`、encoder
SHA256 `e67a83367410c859f44151c774b2290124ca1f5eb3751c1161350556a92d84e8`：
150/150 图的 11325 个连续 AU 区间符合预算；raw NV12 两次 90/90，低预算
0.358 s 内非零失败；改目标/容量并重启 180/180，JPEG 不受 AVC 预算影响。
30 分钟 1808.014 s、26 轮、78000 图完整软解，117039000 个区间符合预算，
55 次服务采样通过。该工具使用当时可选 FFmpeg 控件补丁；当前官方路径
不转发 peak/CPB，不能把历史工具结果当成生产 OpenList 原命令的预算保证。

## 官方 FFmpeg 与性能

11-22 官方未修改 7.0.2 编码候选 SHA256
`e72e3a6697b5f7296520f8b339b7c7e6af9147b299d0639e92c5e42128f4747b`：
1813.749 s、99 轮、11880 图全量软解/计数、99 次服务检查通过。640×360
九项 static/motion/scene 质量矩阵平均 **Y PSNR** 34.089–55.166 dB，
不是全图 PSNR，低目标可能饱和、简单内容可能少于目标，不证明严格 CBR。

默认多线程 rawvideo/framemd5 曾在原模块上也截成 145/146 图，并报告全部
CAPTURE 被用户态持有；标准 `-filter_threads 1` 和输出 `-threads:v 1`
避免该独立工具边界。原模块 3×300、候选 15×300 图哈希通过；不能将此
与稀有 299/300 故障混为一谈。动态链接到 GLIBC_2.34 的诊断工具启动失败
也不算驱动失败，目标工具应在工作机静态构建。

11-22 生产官方 FFmpeg 8.1.3 镜像和前端 `a845b34` 浏览器有界播放、前后
跳转、取消通过，取消释放约 0.242 s、pool 归零；仍观察到缓冲。300 图
内容核验的性能对照波动很大，高优先级 worker 实验无可靠收益已撤回。
同质量、完整 OpenList 命令 1080p **1.3× 实时目标尚未达到**。

## 历史少帧与持续负载

v0.2.0 源 `c20a4732c4017a1ff9b30262b36f99d5a6491943`：30 分钟 545 轮和
两小时 2205 轮无失败；过夜窗口 7620 轮、24855 s
在末轮发生一次 H.264 300→299，必须记为失败。没有留下 IRQ→交付→出队
时序，也未确定少的是哪幅。随后空闲 200 次和混载 400 轮未复现。
v0.3.0/v0.4.0 后续短负载通过不能消除这项历史缺口。

11-23 工作机提取真实函数的 72 组 300 图片时序通过，四种故障注入被检出。
这是合成图片/调度，未执行固件或证明像素正确。历史输入为 Baseline、
0 B 帧；PTS 排序修复早于故障，不能作为该故障根因。详见
[H.264 回归](h264-regression.md)，[#5](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/5)开放。

## 失联与故障保存

11-15 曾两次硬复位，随后 USB SSD 一次未枚举；日志时钟不可用，只能确认
顺序，不能宣称已知供电或 USB 根因。与 11-22 两轮失联分开分析。

11-22 第一轮旧 255 MHz VDEC 选频高置信度导致 Ethernet 共用 MPLL2 被
重调：源码 CCF 取整优先选 MPLL2 255 MHz，可把原约 125 MHz RGMII TX
降到 63.75 MHz；本机仍在运行、LAN/Tailnet 同时不可达与此吻合。
没有故障瞬间寄存器快照。固定父钟/精确 divider 保护后 MPLL2 约 500 MHz、
Ethernet TX 约 125 MHz。只读查询未重调时钟，不冒充破坏性实机复现。

第二轮使用原厂约 182 MHz 固定父钟路径，混载中失联并本地重启：最后
journal 尾部约 347.75 s 未持久化，ext4 `commit=600`；ramoops 没有有效
reserved-memory，不能由缺少 panic 日志排除锁死。内核/DMA、网口、供电
与存储阻塞仍无法区分。[#4](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/4)开放。
ShellCrash 覆盖 Tailscale socket mark 是独立配置冲突，LAN 已 RETURN，
不能单独解释 LAN 故障；Ethernet watchdog 重协商也未确定为根因。

11-23 SSD 普通可用空间为零，Arcane restart 明确报 ENOSPC。校验后清理
1646747597 字节重复归档约 1.53 GiB，恢复约 426 MiB 普通空间并启动 agent。
81 次网关和四项 HTTP/codec 检查通过。这是该时点的容量故障与恢复，
不能倒推两轮失联原因。限时被动观察在系统分区保存轮转记录，不是完整
六小时验收，也不提供堆栈/寄存器证据。独立 LAN 观察与救援仍待准备。

## 11-23 P0 部署

已合并 [#25](https://github.com/YoungSx/onecloud-meson8b-vcodec/pull/25)，部署
driver `3c7d7854bcab3b93a716b7da84002015913082f0`；沿用 runtime、Overlay、
固件，启动 kernel/DT/CMA 和生产容器配置未改，保留上一 `5fedae9` 和
v0.4.0 安装及回退材料。

三项修复为 HEVC stop 丢弃待交图、HCODEC 微码 DMA 屏障/超时取消，以及
SPS/PPS 零/倒退/越界长度拒绝。实际函数修复前失败/修复后通过，原批次
60 项 Python、C sanitizer、ShellCheck、原配置 5.15.79 完整内核/外部与
additive 模块构建通过，两入口 codec 二进制一致。GCC plugin 不匹配的
旧 headers 尝试未用于最终模块，已重建匹配 GCC11 内核。

有界硬件结果：H.264 50/50；HEVC 小片/crop/1080p 10/10、10/10、30/30
图像哈希一致；CAPTURE 1/4 与两种关闭顺序四项 reopen 完整 10 图；
H.264 12 图含同 fd restart、JPEG 3 图；缺失/截断 AVC 固件报错后各恢复
3 图。所有参考、工具和编码输出独立软解在工作机准备/完成。12 图 H.264
全图平均 PSNR 43.318 dB、最低 42.486 dB，只适用于该 320×240 测试源。

现有官方 FFmpeg 8.1.3 容器硬解→硬编 50 图通过。模块哈希见部署快照；
pool 归零、四项 loopback HTTP 200、SSH 可用，共享时钟未变，无新增保留
窗口内 BUG/Oops。loopback 检查不独立证明 LAN 在线。较大传输期间曾有
两次新 SSH 超时，发生在模块切换前，不归为候选驱动回归。

新冷启动、异常重启和长稳定性未验收；没有建立三项修复与 #4/#5 的因果
关系。生产持续负载继续暂停。[#23](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/23)
记录该批修复完成项，恢复验收由 #6 跟踪。CI 绿色只绑定对应提交，后续
源码或本地测试改动不自动继承。

## 11-24 正式安装验收

UTC 2026-11-24，OneCloud S805、Linux 5.15.79-meson、64 MiB CMA。
按用户要求将完整包`1cf0e719a149e93bafa25352f980cc24445847eb`保留安装；
三个模块及Overlay的精确SHA256见[部署快照](rollout-status.md)。默认GE2D
未启用。此前`9e8f50b`候选暴露H.263首次选择格式后沿用旧最小尺寸，以及
HEVC终止drain后重启NAL搜索、再次通知中止采集队列的问题；修正真实函数
回归先失败后通过，122项Python/C sanitizer检查、严格checkpatch、原ARM
内核/外部与additive构建、干净匹配baseline补丁零fuzz与源码一致性通过。

固定测试输入为仓库H.264烟雾/1080p及HEVC small/crop/1080p样片，设备端
复用原件前校验SHA256，提取ES也与工作机逐字节一致。未修改的官方FFmpeg
7.0.2使用`-filter_threads 1`及输出`-threads:v 1`、passthrough时间线：
H.264为50/50、300/300，HEVC为10/10、10/10、30/30，完整NV12可见帧
MD5均与独立软解一致。首轮漏限filter线程的失败输出保留，不算驱动通过；
生产镜像官方8.1.3复验H.264 50/50、HEVC 10/10。HEVC CAPTURE 1两种
STREAMOFF顺序后重开10/10一致，第二decoder忙时EBUSY及释放接管通过。

直接V4L2编码客户端生成320×240运动图H.264 30帧、SAR 17:13的12帧、
质量85的JPEG 3张，以及两路不同图案并发H.264各30帧。工作机官方6.1.1
逐一完整软解，帧数/尺寸、SAR与Y/U/V检查通过：H.264三平面PSNR分别
至少38.88/46.50/41.93 dB，JPEG为52.04/54.99/55.12 dB。没有据此
宣称1080p多路、Main/B帧编码或总吞吐已达标。

新增能力明确失败，不能由退出码0判定完整支持：

- HEVC均匀4×2、1920×1080为4/4，非均匀3×2、640×384为3/3，
  但逐帧像素不一致；不计tiles内容验收通过。
- H.263 baseline 128×96、PLUS 164×100、704×576及UFEP续帧四份三图
  短流均为2/3；WMV3 Annex L/RCV 320×240为3/5。已输出帧按顺序与
  全可见Y/U/V比较，MAD低于0.04，但缺失尾图仍是失败。WMV3软件参考
  必须使用passthrough，默认按1/1000时间基重采样的短参考已纠正。
- CAPTURE 1拼接尺寸切换当时摘要显示H.264 392/400、HEVC 40/60，并有H.264
  drain超时。11-25复核原始哈希文件实际已保存400/60：客户端只在主循环计数，
  漏算切换drain中的图片。该摘要不构成少帧证据；后续流式全可见像素比较
  H.264 400/400、HEVC 60/60一致，另补H.264缺失的序列LAST，见下文。

标准安装迁移先校验旧整包/固件state，完整旧部署已在设备和外部构建机核对
压缩包与解压tar的SHA256；本轮没有演练整包降级。新state位于持久系统分区。
service stop/start后H.264 50/50、HEVC 10/10再次一致，最终unit为
`enabled/active`，包清单及安装固件哈希正确，decoder帧池slots/bytes归零。
OpenList恢复，原五个容器运行、四项HTTP均200；26个启动文件哈希不变，
新包测试后dmesg未见BUG/Oops/WARNING。SSD接近满盘，输出和state未放SSD；
未清理业务数据、未改内核/boot DT/CMA、未重启。

记录标识`wanos-deploy-1cf0e71`；旧安装、正式运行包、原始输出、逐帧比较及
日志保存在工作区外本地SHA256校验归档，无永久公开附件。冷启动、异常重启、
长期稳定性、原厂迅雷系统同机对照及上述失败路径仍未完成，不宣称已追平原版。


## 11-25 切换修正与新增路径诊断

原Linux 5.15.79-meson/64 MiB CMA，正式运行包
`30989c8a1d943e62205d5a815b9de638165f8046`已保留部署，模块SHA256见
[部署快照](rollout-status.md)。客户端修复漏计drain图片、同时可读写时饿死
CAPTURE、输入完成计数及末尾STOP时序；拒绝截断超容量AU，并实际区分
STREAMOFF_CAPTURE_FIRST=0/1。H.264固件参数变化时补旧CAPTURE序列LAST，
真实源函数回归修复前失败、修复后通过。124项Python及C sanitizer、ARM原
内核/外部和additive入口、补丁零fuzz/源码一致性通过。

新包直接客户端CAPTURE 1下，H.264 320×240(50)→1920×1080(300)→320×240(50)
为400/400；HEVC small(10)→1080p(30)→854×480 crop(10)→small(10)为60/60。
用FIFO逐帧剥离32字节stride及64 KiB容量padding，全部可见NV12样本MD5与
工作机官方FFmpeg独立软解一致，H.264两个5秒drain等待均消失。旧包原始哈希
文件已有400/60，先前392/40是工具漏计，不能归因为驱动丢图。

HEVC均匀4×2、1920×1080的4幅与非均匀3×2、640×384的3幅完整输出，
仍有少量像素错误：前者每图9–12个Y/U/V样本、后者6–19个，集中在tile边界
附近且可传播到参考图片。固定Kvazaar 2.3.1生成512×256、2×2 tiles、各2幅
全I流，关闭/单开SAO与去块滤波共四种配置仍与软解不一致；不把低MAD当作
逐字节正确。RPM实测均匀宽7/8/7、非均匀宽2/5与标准PPS一致，不回退为
厂商旧均分算法，也不覆盖错误像素伪造通过。

H.263新候选`0b24b63`在原结束码之后追加不含像素的VOP起始边界，释放固件
最后一幅，不重复输入图片。临时诊断模块中baseline 128×96、PLUS 164×100、
704×576各3/3、顺序与全可见Y/U/V比较通过，最大MAD约0.053，最低PSNR
约60.60 dB。正式源码回归先失败后通过、ARM外部/additive构建与124项主机
检查通过；尚未正式安装，UFEP及完整尺寸/错误恢复矩阵未补。WMV3空帧前缀
诊断仍3/5，未纳入正式实现；MPEG-2/MPEG-4/VC-1其余内容问题仍开放。

GE2D第一次试验只到运行时Overlay加载即报EINVAL，GE2D模块/自检尚未运行。
核对原5.15.79 overlay.c：导出`__symbols__`要求目标运行树已有同名节点。
构建去掉`-@`后保留`__local_fixups__`内部引用，新增主机回归修复前失败、
修复后通过；默认Overlay仍为原SHA256，125项主机检查通过。修正未实机，
不宣称GE2D像素/缩放/吞吐可用。安装启动内核、boot DT及CMA均未改。

GE2D加载失败后清理脚本成功启动正式codec service及OpenList；随后远程
SSH/Tailnet超时，Tailscale将设备标离线，尚无本地LAN或串口证据。不能从
这一先后顺序推断内核崩溃、GE2D寄存器故障或复用历史失联根因。未执行
重启/断电或持续压力，当前在线与业务状态无法刷新。设备恢复后才继续
补验DPB16/前导图片/自然EOS、编码输入/控制矩阵、多会话与CMA、性能/GE2D；
冷启动、异常重启和迅雷原厂对照仍缺恢复/对照条件。

记录标识`parity-completion-30989c8`；已取得的运行包、tiles原始输出、诊断
源码/日志和逐帧结果在工作区外本地SHA256归档，无永久公开附件。H.263新增
原始输出及本轮最终设备日志尚未从离线设备导出，现保留已取得的全平面检查
日志；不把未导出的设备文件称作外部备份。正式安装与临时诊断
版本分开记录，不将候选内容通过写成生产能力已通过。

## 11-25 重启后格式修正与 GE2D 验收

用户重启后，原Linux 5.15.79-meson、64 MiB CMA，`30989c8`自动加载成功，
五容器运行、四项HTTP200；26个启动文件哈希不变。上次boot的journal未保留、
pstore为空，无法据此定位此前失联。随后标准安装升级至`b33e48e`，再保留
`042573f13deb06db7e5324143029b1bc7ad5c261`，最后部署至
`de20e8704556da7af8ede2d52aed2b43022ab719`；当前精确模块哈希见[部署快照](rollout-status.md)。
升级前整包、unit、固件及安装state均在设备和外部构建机SHA256核对备份。

H.263 CAPTURE 1：baseline 128×96、PLUS 164×100、704×576与UFEP续帧
四份各3/3，顺序与全部可见Y/U/V比较通过；不重复输入图片。重启后H.264
50/50、1080p 300/300，HEVC small/crop各10/10、1080p30/30精确哈希复验
通过。HEVC16槽DPB流320×192为32/32，从CRA开始为24/24，开放GOP为36/36，
全部与软件逐帧一致。这些不构成满预算1080p并发或所有前导图片类型验收。

S805厂商scratch协议为`((CTU/8)*2+4)*16`，16/32/64 CTU分别128/192/320字节；
旧移植使用另一组9/14/24单位，破坏tiles边界像素。修正同时用于编程和容量
校验，真实SAO函数/三种CTU主机回归及ARM构建通过。原均匀4×2、1920×1080
四图和非均匀3×2、640×384三图现在完整逐帧MD5一致。独立libde265 1.0.15
对原样片的软解也与官方FFmpeg相同，不能用“软件参考不同”解释旧像素缺陷。

裁剪切换流先前通过原版FFmpeg得到32/33、固定316宽输出，软件framemd5
又因固定输出画布为320宽，二者不能直接比较。独立libde265给出每图真实
尺寸：首图320×192、其后32图316×192；原生V4L2客户端按该几何从FIFO逐帧
剥离padding，33/33可见NV12 MD5完全一致。记录原版FFmpeg的失败，不能
据固定画布短输出宣称驱动丢了该图片。

自然EOS拼接两份10图HEVC最初失败：原生客户端观察同一shift偏移重复EOS
通知；仅忽略重复或清scratch的候选只得首10图并暂停，未采用。后续核对同芯片
SEARCH_DONE握手，使用消费NAL的DISCARD_NAL（0xf0）后，临时模块20/20且
全部可见像素一致；真实源回归修复前失败、修复后通过，正式源码de20e87已
完成125项主机检查与ARM双入口构建，已正式部署；官方原版7.0.2串接两段
20/20、三段30/30全部精确一致，核心H.264/HEVC与tiles复验通过。WMV3仍3/5。新生成320×240、30图的MPEG-2 B流
30/30顺序/全平面通过；MPEG-4 I/P与B流各28/30，已输出帧内容通过但尾图
缺失。空前缀及非coded VOP诊断未证明有效，不将重复/补造图像作为解决方法。

GE2D Overlay去掉导出符号后加载通过。初次硬件自检定位到big-endian NV12
源的UV排列；源色度映射按字节序选择，避免U/V反转。单纯复制/裁剪走两次
GREY平面命令，绕过色度插值；真正缩小仍走硬件色度格式器。自检改用不同
Y/UV字节图案，主机回归覆盖两平面调用、地址重叠、色度阶段超时后保持复位。
严格checkpatch、125项Python/C sanitizer及原ARM外部/additive构建通过。

独立GE2D实机检查各3幅：GREY 512×32、1920×1088，NV12M 1080p原样复制、
裁剪至1280×720全部可见像素及时间戳通过；连续NV12缩小、NV12M DMA-BUF
缩小的不同Y/U/V常量通过。后者是常量平面，不能扩大为纹理插值质量通过。
显式`capture_ge2d=1`原生decoder累计110幅：H.264 small50/50、1080p短片
10/10、HEVC small/crop各10/10、1080p30/30，全部精确MD5，GE2D计数110，
结束帧池归零。300幅诊断带逐字节FNV读取时90秒超时、145幅，未计通过；
原版FFmpeg低CAPTURE缓冲也有短输出/用户态断言失败，不能宣称完整标准工具
链已验收。所有GE2D均临时加载后恢复，生产继续三个模块/NEON默认路径。

当前encoder短矩阵：NV12/NV21/YUV420/YUYV/UYVY/YUV444、RGB24及四种
32-bit RGB共11布局各8幅，1080p10幅，854×480/SAR17:13十二幅，GOP/强制IDR、
多slice、同fd重开、VBR、峰值CPB和非法profile拒绝后恢复均完成。工作机官方
FFmpeg完整软解、帧数/尺寸/YUV比较通过，最小亮度PSNR约38.83 dB；三字节
BGR按原接口拒绝，未列为支持格式。NV12输入的`-m709`只选择客户端转换参数，
不据它声称驱动写出了709色彩标签。JPEG质量85的1080p三幅全量程软解通过。

两路720p和两路1080p分别以motion/gradient并发各12幅，独立软解及YUV通过，
最低亮度PSNR约38.91 dB；前者采样最低CMA约11.9 MiB，后者约5.1 MiB。
只证明这些有界会话，不保证任意码流、八路1080p或实时总吞吐。相同1080p源
首60图的阶段命令：decode/null约1.827 s、CPU软件缩放至720p约7.119 s、
硬解→4 Mbps硬编约2.821 s；转码输出完整60/60，Y/U/V PSNR约40.67/39.93/
39.29 dB，约0.71×，未达1.3×目标。解码读前分别转换61/81/81幅，阶段计数
含读前和应用命令开销，不当作纯引擎吞吐；无音频/HLS及GE2D完整收益结果。

最后完整健康检查在`de20e87`：包清单通过、unit enabled/active、五容器运行、
四项HTTP200、decoder帧池归零、26个启动文件哈希不变；没有由代理重启或
修改boot DT/CMA。临时GE2D已移除，默认NEON。此前SSH/Tailnet断连期间，
用户确认本地网页正常并安排修复，远程随后恢复；不能混同历史LAN同时
失联或据此认定内核崩溃，远程链路根因仍未闭环。冷启动/异常重启、长期稳定性、
原版迅雷同机对照及剩余协议能力仍未完成。

记录标识`post-reboot-de20e87`，GE2D水平分段候选为`db13f30`；已取得的原始
输出、模块/工具、源码与逐帧比较在工作区外本地SHA256校验归档，无永久公开
附件。正式部署、临时GE2D和未采用的诊断版本分开记录。

11-25后续原生GE2D复验取消逐字节FNV读取，仅保留FIFO可见帧MD5，H.264
small50/50、1080p300/300，HEVC small10/10、crop10/10、1080p30/30全部
一致，计数400；原生客户端不读取图片、交付至/dev/null时1080p300幅约7.27 s。
这不是完整转码或OpenList吞吐。原版7.0.2在CAPTURE 2/8仍可提前终止，8缓冲
HEVC1080p日志明确CMA分配失败（8槽参考面只取得7槽）；保留失败，不默认启用
GE2D。以前145幅超时含诊断FNV读取，不再将它单独归为引擎性能故障。

显示元数据实机读取：H.263 baseline128×96的CROPCAP y/x=11/12（SAR12:11），
PLUS164×100为1/1；HEVC可见854×480、coded bounds864×480，crop/compose
及bounds与驱动约定一致。原版FFmpeg对非方形SAR的已知方向bug未改变。
新增176×144、352×288 H.263 baseline各12/12顺序/YUV通过；试验中两份
structured_slices样片主机转换明确-EOPNOTSUPP，驱动队列错误后旧客户端未退出，
现已补POLLERR/ERROR/DQBUF终止错误处理，主机故障注入和实机拒绝→重开正常流
通过。此项不将尚未支持的Slice Structured列为移植成功。

后续官方工具对照使用独立的可选`--bugfixes`7.0.2验收程序（生产程序未替换），
CAPTURE 2下H.264 small50/50、HEVC small/crop各10/10、1080p30/30精确一致；
H.2641080p仍40秒超时，未计通过。该工具只用于隔离已复现的drain/POLLERR等
用户态缺陷，不把可选补丁结果标作未修改官方FFmpeg通过，也不改变默认构建。
八缓冲原版测试在HEVC1080p明确参考面CMA不足，相关输入不能靠简单增缓冲解决。

GE2D纹理缩放后续发现常量平面不能覆盖的缺陷：缺少水平分段读取使输出按
固定64像素段重复，独立软件bilinear比较仅约13–16 dB。补齐S805厂商的
`hsc_div_en`、`(124<<24)/phase_step`分段长度与advance后，640×384的三幅
不同NV12纹理缩至320×192，Y逐字节相同，U/V PSNR约36.16/33.50 dB；缩至
480×288，Y/U/V约52.32/43.80/41.32 dB，最大平均绝对差约0.72。边缘色度
插值仍不与软件逐字节相同，不宣称所有纹理/比例/质量通过。主机真实MMIO
函数新增分段及非缩放清零检查，125项回归/严格checkpatch/ARM双入口和补丁
一致性通过。此GE2D候选仅临时验证，不加入生产默认模块/Overlay。

不启用Slice Structured的H.263 PLUS320×240、704×396各12/12顺序/全平面
比较通过；两种提前STREAMOFF顺序后新会话正常。连同baseline176×144、
352×288各12/12及四份三图流，仍按本次样片范围声明，未扩大到可选编码工具。

## 11-25 MJPEG 色度行跨度修正

固定S805厂商vmjpeg使用三平面canvas和PSCALE。新增四组三幅图案流复验：
所有输出均3/3，但4:2:0的854×480在奇数色度行出现条纹，U/V平均绝对差约
12.3/16.3；仅清除公共启动路径的两平面位，四组输出逐字节不变，未采用。
PSCALE的色度行跨度需独立按32字节对齐，不能直接使用对齐后亮度宽度的一半。
修正两个色度canvas、帧池容量及逐行SWAP64/交错拷贝，保持标准NV12M输出
stride，清零padding。真实函数回归在旧源码失败、新源码通过，覆盖854、1440、
320、1920和34宽及不足容量；126项主机检查、sanitizers、严格checkpatch、
ARM外部/additive构建与补丁一致性通过，干净源码包回归通过。

修正后854×480三图U/V平均绝对差降至约1.0–1.1/1.7–1.8，最低PSNR约
33.5/30.4 dB，顺序/全平面检查通过；1920×1080三图也通过，最低Y/U/V
PSNR约37.8/36.2/32.6 dB。320×240的4:2:0图案虽顺序正确，最大平面
平均绝对差约3.8，超过既有2.0门槛；4:2:2样片图像严重异常。两者保留失败，
不以完整帧数或厂商滤波差异为由扩大支持范围。

源码`f581f98a24f53402bb91cec7f1c6b2026a527b0a`经标准安装保留部署，
decoder SHA256为`f9569fd03ebd213a40a5bddb73f0a4b7cba6d5b62418a57bea5fd0c82a7adc73`；
encoder/runtime及默认Overlay字节未变。正式包MJPEG854×480/1080p各3/3
再次检查；原版FFmpeg的H.26450/50、HEVC10/10、tiles4/4与自然EOS20/20
精确一致。上一de20e87整包/unit/固件state先在设备及外部校验备份，
安装使用全新state；无内核/boot DT/CMA变更、重启或整包降级演练。
最后包清单通过、unit enabled/active、五容器运行、四项HTTP200、decoder帧池
归零、启动文件哈希不变。该源码的Host及ARM/package两项CI均通过。
记录标识`mjpeg-stride-f581f98`，原始图像、诊断源码、逐帧质量及安装资料
在工作区外本地SHA256归档，无永久公开附件。

同期MPEG-4 I/P与B流各三种不含图像数据的VOP/sequence-end边界顺序，
六组仍28/30，未采用新结束标记。上游2026-10的
[MPEG-4提案](https://lkml.iu.edu/2610.3/01574.html)使用S4的frame-based微码和
私有stateless参考控件，不是当前S805 stream-based固件的可直接替换协议。

## 11-25 MJPEG 滤波与输入边界

源码`41773bbae5edf8e932f8da914c68a9ef6163cd8e`改用固定S805
[jpegdec.c的双点滤波表](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/amports/jpegdec.c#L197)。
旧MJPEG三角表在1:1输出时仍平均邻近像素，导致小尺寸纹理超过既有误差门槛；
新表在整数相位保留原样本。微码、canvas、颜色范围与输出几何保持各自协议。
真实BMEM编程函数回归在旧表失败、新表通过；SOF/SOS检查覆盖截断、全部
16-bit段长度、采样/精度/尺寸、重复分量与scan绑定。128项Python、C sanitizer、
严格checkpatch、原ARM外部/additive构建、补丁一致性及干净源码包回归通过。

同一候选十组SOF0输入各三图（含同内容的头部对照），共30/30顺序与全平面
质量通过：FFmpeg的4:2:0小图、854×480、1080p，独立libjpeg/Pillow的
4:2:0/常见4:2:2纹理及渐变、4:4:4，以及直接DQT和带COM的相同JPEG。
4:2:0最大全平面平均绝对差0.025，最低PSNR约64.2 dB；4:2:2与4:4:4
向NV12M的硬件色度采样仍不逐字节等于软件，最大平均绝对差分别约1.19/1.29，
最低PSNR约35.7/37.3 dB，未放宽原2.0门槛。

现有失败4:2:2样片为Y=2×2、Cb/Cr=1×2；常见成功布局为2×1、1×1、1×1。
两者虽有同一采样比例，固件并非都能处理。SOF1扩展顺序JPEG也输出3/3但
图像错误，渐进JPEG花屏，灰度仅0/3；不以帧数宣称支持。当前仅接收已实测
的8-bit SOF0三分量交错scan及归一化4:2:0/4:2:2/4:4:4，以上失败组合明确
返回EOPNOTSUPP，协商尺寸不符返回EINVAL；该检查不改码流或做软件解码。
五类错误均在零输出时终止队列，随后有效输入可重开；两种提前STREAMOFF
顺序各交付一图后正常退出，帧池归零，正式service/OpenList恢复。

本机直接DQT开头的输入与带COM版本软件/硬件内容均一致；没有套用另一芯片
[S4提案](https://lkml.iu.edu/hypermail/linux/kernel/2610.3/01570.html)中补COM或仅接受
4:2:0的条件。正式decoder SHA256为
`950643c882a8b44cc52d103154db0e3565b81f73b6704002735c1bcf7d7c4151`。
正式包已按标准安装保留部署，encoder/runtime与默认Overlay字节未变；十组
30图的内容/质量、五类拒绝及两种提前关闭顺序在安装后再次通过。原版FFmpeg
H.26450/50、HEVC10/10、tiles4/4及自然EOS20/20精确一致。包校验、unit
enabled/active、五容器、四项HTTP200、帧池归零与启动文件哈希不变均通过。
该提交的Host与ARM/package CI通过；上一f581f98整包/unit/state已在外部
SHA256备份，新安装用独立state，无重启、boot DT/CMA修改或整包降级演练。
记录标识`mjpeg-quality-41773bb`；原始输入/输出、逐帧质量、安装状态及工具
在工作区外本地SHA256归档，无永久公开附件。
本次范围不证明所有JPEG采样组合、渐进/灰度或迅雷原厂同机对照已完成。

固定厂商另有[S805静态JPEG固件](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/amports/m8/ucode/jpeg/jpeg_mc.c)
及独立jpegdec的头部/配置握手，允许报告单分量。它尚未移植/实机验证，不能
据当前MJPEG固件失败断言S805硅片缺少这些JPEG能力。

## 11-25 旧格式尾图现场与 GE2D 官方工具链边界

基于83b1881的两轮临时诊断分别读取四个内部帧槽、终止drain时的寄存器和
LMEM；生产模块仍为41773bb。MPEG-4 I/P、B流均28/30，WMV3为3/5，但内部
槽中可找到对应最后两幅完整Y/U/V：MPEG-4的参考28/29、WMV3的参考3/4
（从0计数），不是仅有相似网格签名。两组MPEG-4槽号排列不同，不能固定
挑槽补齐。VIFIFO接近耗尽、bit count为0，固件仍保留当前/参考图状态。
这把调查缩小到完成/显示消费协议，尚不能证明硬件最终写入已经同步完成，
也未闭环START续播会否重复交付；因此未合入读取LMEM补图或改写微码的方案。
正常原件与诊断模块/寄存器/逐平面比较在工作区外SHA256归档。

同一已部署decoder加临时GE2D db13f30，官方原版7.0.2使用标准参数：
OUTPUT由默认16减至2、CAPTURE设4时，三份NV12哈希仅11/50、4/10、4/30；
强制转planar仍为8/50、4/10、4/30。CAPTURE12时H.2641080p短流10/10精确，
小流仍29/50，HEVC1080p明确CMA不足、八参考槽仅分配四槽，并触发原版工具
的错误断言。增加缓冲或改像素格式都不能单独认定解决。

真正加入scale后，OUTPUT2/CAPTURE12的H.264小流320×240→160×120为50/50，
1080p短流→1280×720为10/10，两份全可见NV12哈希均与独立软件scale完全
一致；后者约6.20 s，只是短链内容验收，不是完整转码/1.3×吞吐通过。
HEVC1080p使用CAPTURE8缩至720p仍8/30，已输出前缀精确，整链失败。
所有检查有界完成并恢复生产三个模块/NEON，不以此启用GE2D默认部署。

新增真实FFmpeg dequeue函数回归证明：上游drain在CAPTURE暂被消费端持有时
提前done，既有可选修复继续等待随后完成的图片，并区分空LAST与终止错误。
原fixture已带drain补丁，再次应用会自动反向撤销；现恢复固定官方原文件、
锁SHA256、强制forward，129项主机检查通过。生产FFmpeg未替换；软件状态机
回归不能证明上述实机短输出全部归因于同一个bug。

期间系统分区普通可用空间降至0，新脚本传输失败。仅将本轮生成的诊断结果、
临时包移出设备：180+1088+205个文件先在构建机和外部归档，逐文件SHA256
与设备核对后删除，合计释放399305226字节（约381 MiB），普通可用空间恢复
约138 MiB。安装包、state、原始回退备份和业务数据保留；传输失败的缩放
任务未实际运行，补齐脚本后才记入上述有效验收。记录标识`legacy-tail-ge2d-upstream`。

## 11-25 HEVC SPS 帧池预算

源码`39703c70bc50be183e6f7c9d74fb4adf46468016`以当前AU绑定的SPS DPB
上限替代“重排数+6”的固定余量，保留重排数加一的下界，再加一个异步交付
槽，16槽封顶。平台最小帧池从6改为2；引用仍持有decoder位，待交付图片仍
持有waiting位，满池按原路径等待，未降低码流声明的DPB或伪造参数集。
真实RPM函数覆盖DPB1–16及所有136组合法重排组合，新增回归旧源码失败、
新源码通过；129项主机、C sanitizer、严格checkpatch、原ARM外部/additive
构建、补丁一致性和干净源码包检查通过。

候选原生CAPTURE1的13组输入共244/244全可见NV12哈希精确：small/crop/1080p，
DPB16 32幅、CRA24幅、开放GOP36幅、裁剪切换33幅、自然EOS20幅、tiles4/3幅、
全I/低参考各6幅及故意慢速消费的1080p30幅。慢消费保留完整内容、两种提前
STREAMOFF顺序正常；1080p池峰值由8槽24 MiB降至6槽18 MiB。DPB16仍用
16槽。额外全I流仅把SPS DPB声明从3改为1，独立官方软件-xerror完整软解
确认6幅像素不变，实机最小两槽为196608字节、6/6精确；该控制素材不是正式
输入的改写或放宽要求。

同一候选显式GE2D、官方未改7.0.2、OUTPUT2下：CAPTURE9加实际720p scale
仍9/30，CAPTURE10完成30/30且与独立软件scale逐帧哈希一致，约16.82 s。
CAPTURE10直接NV12仍12/30，说明CMA节省只使该缩放链可以容纳足够缓冲，
未消除原版工具的暂态drain错误。两槽DPB1的GE2D直接客户端也6/6精确。
不据此宣称全部官方工具链、实时吞吐或默认GE2D部署通过。

正式包已按标准安装保留部署，decoder SHA256为
`6bcc728e07cecd29e9de4937536b54ed3e169f1863d8d736534064e0df1b2c9a`；
encoder/runtime及默认Overlay字节未变。正式NEON矩阵14组250/250全像素
精确（含两槽DPB1），两种提前关闭顺序通过；核心原版FFmpeg的H.26450/50、
HEVC10/10、tiles4/4及自然EOS20/20精确。该源码Host与ARM/package CI通过。

但正式包临时GE2D重复验收失败：两槽DPB1仍6/6，随后原版FFmpeg缩放进程
SIGSEGV、零输出；清理后的service因`tools/ffmpeg`校验不符拒绝启动，OpenList
因缺设备节点未启动。后续独立全包校验及重复读取又与既有清单完全一致，
备份比较差异为0字节；未得到持久损坏原件，不能认定文件系统或DMA根因。
仍按已验证的原始工具字节原子恢复，通过原包清单后启动默认NEON和OpenList。
GE2D继续关闭，本次正式GE2D复验保留失败，不把之前候选30/30扩大为正式全链
通过。最后包校验、unit enabled/active、五容器、四项HTTP200、帧池归零及
启动文件哈希不变均通过；没有重启或调整boot DT/CMA。

## 11-26 GE2D 命令排空

源码`f321f6d`补齐`STATUS0`的缓冲命令有效位bit2和流水线命令有效位bit4，
与原有busy、当前命令和目的写响应计数一起等待归零，避免仅命令尚在队列
时提前归还DMA缓冲；初始化复位也使用相同空闲条件。依据为固定
[Linux 5.15.79寄存器定义](https://github.com/gregkh/linux/blob/v5.15.79/drivers/media/platform/meson/ge2d/ge2d-regs.h#L134)。
实际命令函数的主机回归依次注入队列、流水线、运行、写响应与空闲ready状态；
旧代码提前成功而失败，修正后通过。两种有效位各自卡住时都超时复位、拒绝
后续命令；ready位不阻塞空闲。129项主机测试、C sanitizer、严格checkpatch、
原5.15.79 ARM外部/additive构建及补丁源码一致性通过。

独立候选模块SHA256为
`510d5cc33f77a62f97add811eadc8b9f3422742e35788abcac7080723495c1af`。
WanOS原5.15.79-meson/64 MiB CMA下临时加载，仅运行GE2D、不加载decoder：
probe自检通过，六组三幅共18/18内容与时间戳通过，覆盖GREY复制/缩小、
1080p NV12M复制、NV12缩小、NV12M裁剪及DMA-BUF NV12M缩小。复制/裁剪
核对全部可见像素；缩小使用常量Y/UV平面，不扩大为纹理滤波或解码转码验收。
首轮客户端因宿主glibc版本过新未执行，恢复服务后改用同源静态客户端重跑，
不把该兼容性失败计为GE2D内容结果。

临时模块已卸载并恢复`39703c7`默认NEON；恢复后H.26450/50、HEVC10/10
逐帧哈希精确，完整安装包校验、unit enabled/active、五容器运行、四项HTTP200
及帧池归零通过。未改变内核/boot DT/CMA或启用生产GE2D；完整
官方FFmpeg解码缩放链未重跑，11-25的SIGSEGV及瞬时校验异常根因仍未知。
本次只证明完成状态保护和上述独立有界检查，不能据此关闭历史崩溃问题。

此前被撤销的`dma_alloc_noncoherent()`帧池候选已核对失败路径：Linux 5.15.79
的`dma_direct_alloc_pages()`不允许HighMem，拒绝该CMA页后退到高阶普通页
分配；原始日志中的1080p/部分裁剪与tiles启动分配失败与此一致。目标配置
启用HIGHMEM，不能用小流通过或Host allocator桩证明大帧可用。当前保留
原分配器，coherent分配与cached别名的替换仍未解决；未采用缺乏内核CPU
映射保证的`DMA_ATTR_NO_KERNEL_MAPPING`变通。原始失败及本次报告均仅在
忽略目录和经校验的工作区外归档保留，无永久公开附件。

## 11-26 GE2D coherent 帧池

源码`ffddcf0c6b3653ce3c148d4a5ba807decacd6e07`让显式`capture_ge2d=1`
帧池在coherent分配后直接返回，不再建立cached别名；CPU回退及裁剪统一
使用coherent地址，不对该地址调用streaming同步。默认NEON的cached读取
保留，不能据此宣称所有帧池缓存映射已替换。目标原5.15.79未导出CMA分配
接口、未开启DMA heap，noncoherent仍拒绝HighMem，不采用私有内核符号。

实际分配/释放函数的Host回归覆盖直接/重映射coherent地址、两种输出模式及
分配/页数组/vmap失败释放；旧代码因GE2D仍创建cached映射而失败，修正后
通过。真实转换函数覆盖cached/coherent普通NV12、裁剪、畸形窗口与MJPEG
色度，coherent回退不执行streaming同步。130项主机、C sanitizer、严格
checkpatch、原ARM外部/additive构建和补丁源码一致性通过。

候选decoder SHA256为
`5dec820fa46d20bdafbbe0ddae911ea1192482243e6fbf3abbaa784a72397b45`，
GE2D仍为`510d5cc33f77a62f97add811eadc8b9f3422742e35788abcac7080723495c1af`。
WanOS原5.15.79-meson、64 MiB CMA下，显式GE2D/CAPTURE1的16组共600/600
可见NV12逐帧哈希精确：H.26450/300、HEVC small/crop/1080p10/10/30、
DPB16 32、CRA24、开放GOP36、裁剪切换33、自然EOS20、tiles4/3、全I/低参考/
两槽DPB1各6，以及慢消费1080p30幅。两种提前STREAMOFF顺序通过。

三组MJPEG 4:2:0 small/crop和4:4:4共9幅触发CPU回退，GE2D计数不增加；
完整顺序及Y/U/V质量对照通过。首轮在完成600幅后因设备端旧素材metadata
缺失中止，已恢复服务；补传三份校验过的最小素材后完成该回退检查，不把
脚本素材错误误记为驱动失败。

原版未改FFmpeg7.0.2、OUTPUT2下，H.264小流CAPTURE12→160×120为50/50，
1080p短流CAPTURE12→720p为10/10，HEVC1080p CAPTURE10→720p为30/30；
全部与独立软件scale逐帧哈希精确，命令约0.93/5.98/17.29 s。重新加载候选
后，同一HEVC命令两次各30/30精确，GE2D计数各增加30，约17.09/16.95 s。
不据此宣称实时吞吐、硬件缩放全链或任意缓冲配置；本命令scale仍由CPU执行。

上述临时检查均恢复`39703c7`默认NEON，安装包和工具哈希一致、五容器及
帧池归零；恢复后H.26450/HEVC10逐帧精确，四项HTTP200。未复现11-25崩溃
及瞬时校验异常，但没有捕获其故障时状态，仍不认定根因已闭环。无生产
GE2D默认启用、内核/boot DT/CMA变更、重启或持续压力实验。

随后以同一源码完整运行包保留正式部署，生产继续默认NEON。升级前完整
`39703c7`运行包、固件、systemd和安装state已在设备外逐文件核对，使用新state
标准安装。正式decoder哈希与候选一致，encoder/runtime及默认Overlay字节不变。
正式16组600/600可见像素哈希精确、三组MJPEG9幅全平面质量及两种提前关闭
顺序通过，GE2D计数为0；原版FFmpeg的H.26450/HEVC10再次逐帧精确。
完整63项包校验、unit enabled/active、五容器运行、四项HTTP200、帧池归零及
26个启动文件哈希不变；未演练整包降级。130项主机及干净源码包检查通过。
完整报告和安装/回退资料仅经校验归档在构建机，无永久公开附件。

## 11-26 编码参考面预算与完整转码边界

源码`799d2cc`按参考canvas实际NV12容量分配两张参考面：32字节行宽、16行
高度对齐，再按页向上取整；与既有canvas配置和色度地址一致，独立于输入
像素格式。替代所有尺寸各3 MiB的固定分配，不改变workspace、码流和analysis
区域协议。两张参考面在320×240减少6053888字节，在1280×720减少3522560
字节（约3.36 MiB），1920×1080减少24576字节；没有减少有效参考行。

真实分配/释放函数Host回归覆盖32×32至1920×1088、参考Y/UV最后字节及
任一DMA区域申请失败时的释放，旧代码不能满足参考面预算断言、新代码通过。
131项主机及干净源码包测试、C sanitizer、严格checkpatch、原5.15.79 ARM
外部/additive构建与补丁一致性通过。候选encoder SHA256为
`219da47d296e71525b2c816f7f85c5c2f8663c38d0585586c89e78983716a32c`。

WanOS原5.15.79-meson/64 MiB CMA下临时候选19组共148幅全部独立软解、
顺序和完整Y/U/V质量通过，最低平面PSNR约39.02 dB。覆盖11种支持输入布局、
320×240/854×480/720p/1080p、GOP/强制IDR、多slice、同fd重开以及两种尺寸
JPEG；BGR24仍按既有接口拒绝。候选NEON的1080p直接/缩至720p再编码各
60/60完整软解及全YUV质量通过，最低平面PSNR约39.29/41.90 dB。

本次完整转码输入为既有1080p30样片的前60幅，先在工作机以stream-copy
截取，独立软解与两尺寸参考也在工作机完成；设备生成的60幅ES逐字节核对
同一SHA256。采用输入自然结束，不以提前`-frames:v`截断掩盖尾部。官方未改
FFmpeg7.0.2的8个decoder CAPTURE/2个encoder OUTPUT组合，四条命令都
返回0，但实际只有NEON直接11幅、NEON缩放8幅、GE2D直接/缩放各8幅，独立
软解已确认，全部保留失败且不计算有效吞吐。

decoder CAPTURE20、encoder OUTPUT16的默认NEON组合完成两条60/60及
全平面质量，命令约3.42/7.38 s；候选同命令约3.91/7.62 s，不宣称加速或
达到1.3×实时。输入压缩OUTPUT均为2、encoder CAPTURE为4。GE2D的decoder
CAPTURE12下，即使缩容后720p参考面已降至1384448字节，仍因CMA不足而
申请失败；CAPTURE10能申请参考面，最后的1114112字节analysis区域失败。
CAPTURE9能够启动编码，但仅9/60、返回0，仍失败。不能把单独解码加CPU
scale的150幅通过扩大为解码、缩放和编码同时运行的完整转码通过。

缩容候选不改变原版FFmpeg的缓冲保留/drain行为；源码默认帧线程队列为8，
V4L2编码入口复制软件帧，没有DMA-BUF直读交付。后续必须同时解决有效
缓冲数量、64 MiB CMA预算与消费端持有帧的时序，不能仅凭退出码或局部
GE2D计数宣称零拷贝、内容完整或性能达标。历史H.264少帧问题不据此关闭。
临时模块均恢复默认生产包，包校验、五容器、帧池归零及随后四项HTTP200
通过；OpenList启动瞬间的5245拒绝连接已保留，随后复核为200。

同一源码完整运行包随后通过标准安装保留部署，默认NEON。上一版`ffddcf0`
63项运行包与12项安装state文件逐一匹配设备外校验备份，使用全新安装state；
正式encoder哈希与候选相同，decoder/runtime和默认Overlay字节不变。正式
19组148幅再次完整软解、顺序/全YUV质量通过，两条转码各60/60内容通过，
约3.62/7.49 s；不宣称速度提升。完整包校验、unit enabled/active、五容器、
四项HTTP200、帧池归零及26个启动文件哈希不变，GE2D未加载。没有重启、
改变CMA或演练整包降级。完整输出、失败现场及安装/回退资料仅经校验保存
于工作区外构建机归档，无永久公开附件。

## 11-26 GE2D 采集内存与官方转码

驱动源码`0ebf549`、DMA-BUF测试客户端`7991ba4`。显式GE2D的MMAP采集改用
缓存vmalloc内存，只按显示几何分配一张coherent中转面；交付锁保护GE2D
写入与CPU拷贝。1080p20个MMAP缓冲从约60 MiB CMA变为共享3 MiB，不含
原参考池。DMA-BUF导入仍由原`vb2_dma_contig`验证连续范围并直接写入；
MMAP导出可能分散，不保证连续导入。尺寸切换/停流/关闭释放中转面，
pool_bytes包含它；MJPEG和错误路径保留CPU回退。默认NEON路径与4 MiB
VIFIFO保持，未重新采用旧2 MiB FIFO候选。

实际分配适配器和转换函数的Host回归覆盖两种内存模式、导出/同步/释放、
失败清理、中转面复用/重分配、padding、超时回退与停流释放。客户端新增
DRM dumb-buffer导入、CPU同步及清理。133项Host/干净源码包、C sanitizer、
严格checkpatch、ARM外部/additive构建及补丁一致性通过。decoder SHA256：
`6d499aa75f39959186401d9fd97afc398fd962632d98ad9b63f64498c8adf058`。

WanOS原5.15.79-meson/64 MiB CMA下，显式GE2D16组600/600可见NV12逐帧
精确，范围沿用前次small/crop/1080p、DPB16、CRA/开放GOP、裁剪切换、自然
EOS、tiles、两槽DPB1和慢消费。HEVC small/crop、裁剪切换、自然EOS共73幅
经Meson DRM连续DMA-BUF导入，其余MMAP；三组MJPEG回退9幅完整顺序/全YUV
质量通过，两种提前停流正常。首次误选Lima节点不支持dumb-buffer，恢复后
核对Meson节点重测通过，初次失败不计为DMA-BUF验收成功。

同一1080p30前60幅输入、自然EOF、decoder OUTPUT2/CAPTURE20、encoder
OUTPUT16/CAPTURE4、4 Mbps/GOP30：官方7.0.2直接转码和CPU缩至720p再编码
各60/60，独立完整软解/全YUV质量通过，最低平面PSNR约39.29/41.91 dB。
GE2D/编码器计数各加60，墙钟约3.09/7.72 s；重加载后再次各60/60内容通过，
约3.86/7.51 s。波动不构成加速结论，仍未达到实时或1.3×。

同一OpenList镜像内未改官方8.1.3在独立临时容器重测两条命令，各60/60
内容/质量通过；docker命令约10.02/12.06 s包含启动，宿主docker客户端CPU
时间不代表容器FFmpeg CPU。临时容器root访问私有目录；初次默认用户被目录
权限拒绝、未解码，保留环境失败。生产容器用户、配置和FFmpeg字节不变。
仅覆盖视频/CPU scale/现有复制编码，不扩大为音频/HLS、硬件缩放、零拷贝、
低缓冲drain修复或默认生产GE2D。历史崩溃根因仍未知。

取报告时远端SFTP子进程Go运行时SIGSEGV，SSH/业务检查正常；改SSH字节流
并核对SHA256，不归因驱动。工作机ENOSPC曾中断下载/源码包；逐文件匹配
外部归档后只清理完全重复的旧源码包，未匹配副本保留，重新取报告和生成
源码包。新现场和生产回退资料保留；环境错误不计为编解码内容通过。

同一源码完整包`7991ba41c35f088348cc86eaf416ad7499a7ca0a`已标准安装保留，
默认NEON。升级前63项运行包与12项state文件逐一匹配设备外校验归档，使用
新安装state。正式decoder哈希与候选相同，encoder/runtime和默认Overlay
字节不变。正式16组600/600精确、三组MJPEG9幅全YUV质量及两种提前停流
通过，GE2D计数0；完整包、unit enabled/active、五容器、四项HTTP200、
帧池归零及26个启动文件哈希不变。没有重启、修改CMA、启用生产GE2D或
演练整包降级。原件、完整源码包/运行包与新旧state经校验仅在构建机归档，
没有永久公开附件。

## 11-26 解码格式协商边界

源码`b8c37a8`及验证客户端`8d7ad11`修正格式协商：尚未提供decoder缩放时，
CAPTURE TRY_FMT/S_FMT按当前源宽高返回，不再让采集请求覆盖源几何。S_FMT
与队列分配共用session锁；CAPTURE已有缓冲时返回EBUSY，改OUTPUT时还要求
OUTPUT无缓冲。OUTPUT已有缓冲而CAPTURE为空仍可设置CAPTURE，保留标准
source-change流程。非法队列类型返回EINVAL，不在失败前改写会话状态。
Linux5.15.79的S_FMT由video_device锁序列化、队列ioctl由session锁序列化，
回调显式取得后者以免分配与格式修改竞态；不是对已持有队列锁再次加锁。

真实回调Host回归覆盖两队列全部分配状态、几何/像素格式/色彩/容量不变和
错误类型；旧代码接受任意CAPTURE几何而失败，另将busy检查移除后回归也
失败。133项Host与干净源码包测试、ASan/UBSan、严格checkpatch、原ARM
外部/additive构建和补丁一致性通过。候选decoder SHA256：
`c459ff61d9a455d957f86cf2ecfab5860078ed0b456a1df122968dc3217cbc3a`。

客户端在每次CAPTURE配置时主动请求不同尺寸，验证TRY_FMT/S_FMT归一化，
REQBUFS后验证CAPTURE/OUTPUT格式修改为EBUSY；OUTPUT初次分配后也验证
EBUSY。候选默认NEON与显式GE2D各16组600/600可见NV12逐帧精确，含尺寸/
裁剪切换、DPB16、CRA/开放GOP、tiles、自然EOS、最小池及慢消费；GE2D其中
73幅经真实连续DMA-BUF导入。两路径各三组MJPEG9幅全平面质量和两种提前
停流通过。这些检查不开放decoder缩放，不把CAPTURE尺寸变化冒充缩放。

同一完整1080p60幅输入，官方7.0.2显式GE2D直接/CPU缩720p转码各60/60完整
软解和全YUV质量通过，命令约4.34/8.22 s，不代表加速。随后官方8.1.3直接
转码输出虽有60幅且内容通过，但docker命令超时35 s；接着containerd拒绝
连接，缩放命令未启动（exit125）。8.1.3两项保留失败，不继承上轮通过。

containerd进入自动重启/Go运行时异常，OpenList停止，已中止后续新硬件实验。
现场两次读取containerd曾与包md5不同，取回的二进制又与固定软件包完全
一致、差异0字节，软件包SHA512已独立校验；停止崩溃循环后复读也一致。
对单一二进制执行page-cache recheck后启动服务，但它在操作前已校验一致，
不能将恢复归因于缓存操作，更不能据此断定DMA、磁盘或格式修正是根因。
没有替换containerd二进制、内核/boot DT、CMA或重启设备。

恢复过程中先前失败脚本的定时恢复任务再次卸载了模块，systemd仍显示旧
active状态；已取消该实验的timer，显式重启默认驱动后恢复设备节点与
OpenList。最终在役仍为`7991ba4`，本次候选没有安装；故障现场和未知根因
保留。后续先解决可靠取证与磁盘余量，再继续decoder缩放及硬件实验。

恢复核对包含63项包校验、containerd与驱动unit active/自启、两个视频节点、
五容器/四项HTTP200、帧池归零、GE2D关闭及26个启动文件哈希不变。另将旧
失败候选包64项和5个已封存journal共约200 MiB先复制到设备外逐文件核对，
再在设备重查同一清单后删除对应副本；保留活动journal、本次故障日志、业务
数据及生产回退包。日志与二进制现场、修复源码/模块和完整测试原件已在
构建机校验归档，无永久公开附件。环境故障不改变代码回归通过范围，也不
构成候选正式部署或历史崩溃修复的证据。

## 11-26 编码 DMA-BUF 同步事务

驱动`48a41e3`、验证客户端`7673d62`补齐编码导入输入的同步。图片处理前
对每个DMA-BUF等待生产者exclusive fence，每平面最多1 s，可中断；超时或
中断直接报错，不提交当前图片。直接MFDIN读取在每次使用时重新同步映射的
SG表，避免同一导入缓冲再次排队时只依赖首次map。CPU回退先begin再取得
vmap，映射失败配对end；正常复制后的end错误原样返回，不再继续H.264/JPEG
图片命令或计为成功拷贝。MMAP输入不增加fence等待和DMA-BUF CPU访问。

客户端对导入平面的初始化和逐帧CPU写入使用标准DMA_BUF_IOCTL_SYNC的
WRITE START/END，EINTR/EAGAIN重试，其他错误终止。该客户端此前缺少这些
同步，旧MMAP/引用素材生成不受影响；不能把旧导入测试扩大为完整缓存验证。

实际input辅助函数与H.264/JPEG入口Host回归覆盖每平面fence超时/中断、
重复直接读取、非连续回退、begin/vmap/end失败及配对、单平面NV12与多平面
NV12/YUV420；同步失败时当前图片不启动、无成功计数。旧代码忽略end失败
而回归失败，修正后通过；三个故障注入分别撤去单平面/多平面错误传播和
fence等待错误传播，均被抓住。客户端回归也覆盖sync重试和永久错误退出。
136项Host/干净源码包检查、C ASan/UBSan、严格checkpatch、原5.15.79 ARM
外部/additive构建与补丁源码一致性通过。候选encoder SHA256：
`2a55b4105162fb2a61f785bc07877fc573c6353c08402eeb8ef9127c2459f625`。

本次只在工作机验证，未连接/加载实机、未安装候选，继续保留此前恢复的
`7991ba4`生产包。真实导出器cache/fence、完整图片/取消/重开和吞吐未新增
实机验收；Host桩和编译不证明DMA硬件行为，不关闭历史containerd/SFTP/
FFmpeg异常或尾帧问题。源码/模块及完整报告仅在构建机校验归档，无永久
公开附件。硬件缩放、音频/HLS和实时目标仍未完成。

## 11-26 decoder GE2D 缩放候选

驱动源码`06504f3`、验证客户端`834b7e3`。H.264/HEVC在显式GE2D且码流尺寸
已知时，CAPTURE TRY_FMT/S_FMT可独立选择每轴1–1/4的偶数输出；越界/奇数
请求归一化并返回实际值，0表示源尺寸。输出配置绑定对应源几何，新源尺寸
查询回到源大小，应用按标准source-change流程在释放采集缓冲后重新协商。
OUTPUT S_FMT清除旧配置/元数据状态；分配后的S_FMT保持EBUSY。默认NEON、
MJPEG、码流尺寸未知和不适用的源尺寸保留原尺寸输出。

解码参考面及图片队列继续保存源尺寸/crop，采集缓冲、stride、容量检查、
中转面和bytesused按输出大小计算。G_FMT与COMPOSE报告采集大小，CROP保留
源窗口；非等比例缩放修正标准像素宽高比。转换失败的缩放图片返回ERROR及
零payload，禁止原尺寸CPU回退覆盖小缓冲。没有软件模拟像素填充来证明
真实硬件滤波；Host转换桩只验证地址、裁剪、尺寸、padding及错误分支。

真实回调和交付函数回归覆盖协商/G_FMT/selection、分配后拒绝、源尺寸不变、
source-change、新流清理、较小采集容量、payload、MMAP中转与DMA-BUF直接
输出、失败拒绝CPU回退；几何/phase/像素比例检查共307200组尺寸请求，含
极值和非等比例。两个故障注入分别恢复源尺寸输出和错误的全尺寸CPU回退，
均被回归抓住。138项Host与干净提交源码检查、ASan/UBSan、严格checkpatch、
原5.15.79 ARM外部/additive构建及补丁源码一致性通过。候选decoder SHA256：
`2328ac8de7a60896a6dc5a3a8f8c16f17c6a7e06f23721f3e22b0a9cbaa3694c`。

本轮未连接/操作实机，候选没有安装，不能从Host模型/既有GE2D样片继承
真实缩放内容、缓存/回压、取消/尺寸切换或吞吐验收。客户端CAPTURE_SIZE
入口已编译并回归参数校验，真实dump/软解及滤波质量待补。官方FFmpeg的
scale过滤器不调用该接口，仍是CPU缩放；未修改FFmpeg或生产应用，尚无
新的音频/HLS、实时/1.3×或原厂系统对照。生产仍按此前恢复的`7991ba4`
记录保留，当前健康状态未在本轮重查。源码快照测试使用固定上游缓存，
不依赖本地报告；原件/候选模块及63项运行包仅在构建机校验归档，无永久
公开附件。

## 11-26 CAPTURE 转换失败的结束边界

驱动源码`dcbc890`修正帧池交付失败路径：图片转换失败仍返回ERROR和两平面
零payload，但保留时间戳、序号、flags/timecode/field、source-change序号重置
及最终EOS标记。此前提前返回会丢失失败图片上的LAST/EOS，可能让客户端
等待结束边界。EOS继续在LAST出队的buf_finish发布，不在转换完成时提前发。

实际交付/空结束/出队函数的ASan/UBSan回归覆盖24种组合：原尺寸/缩放、
转换成功/失败、普通图片/source-change LAST/最终EOS，以及空FLUSH/LAST/
RESTART；检查旧几何交付、零payload、元数据、一次EOS及新片段重新协商。
旧实现回归失败；撤去失败图片的LAST、EOS或序号重置，三项故障注入均被
检出。139项Host与独立提交源码包测试、严格checkpatch、原5.15.79 ARM
外部/additive构建、补丁零fuzz/源码一致性通过。候选decoder SHA256：
`7c97240a0b73386d93a94835a2e1347c1385d3d080f52f01248332f1dd2b05c8`。

本轮只在工作机验证，未连接/部署实机，继续暂停新硬件实验；未重查在役
`7991ba4`健康。转换桩不证明真实像素、DMA或缩放质量，也不关闭历史H.264
299/300、MPEG-4/WMV3尾帧及containerd/SFTP/FFmpeg异常。硬件缩放、音频/HLS
与1.3×实时仍未完成。记录标识`capture-boundary-errors-dcbc890`；源码包、
模块和报告仅在构建机工作区外SHA256校验归档，无永久公开附件。

## 11-26 decoder CAPTURE 同步错误传播

驱动源码`e4d73b1`收紧显式GE2D的回退边界：DMA-BUF的begin/end CPU访问、
映射及缓冲校验错误直接返回，不再触发一次CPU重试并把同步失败计为成功。
映射在begin成功后取得，映射失败仍配对end；GE2D只在两平面的CPU访问都
结束后启动。MJPEG、暂存面分配失败和引擎故障仍允许原尺寸CPU回退；缩放
输出继续禁止该回退。GE2D成功计数只在实际硬件转换调用成功后增加。

旧实现遇一次性end错误后错误返回成功，新增断言可复现。实际函数Host回归
覆盖原尺寸/缩放、两平面各自的短暂begin/end错误与空映射共12种组合，检查
配对、原样错误、无转换/成功计数；另保留MMAP暂存复用、MJPEG/超时回退和
CPU失败后的全部访问清理。恢复通用回退、提前映射、漏掉映射失败的end三项
故障注入均被检出。139项Host与独立提交源码包测试、ASan/UBSan、严格
checkpatch、原5.15.79 ARM外部/additive构建和补丁零fuzz/源码一致性通过。
候选decoder SHA256：
`cb3fc681c359b26fa1c048d887db0a367a9e73a67e391396e54e48150de0eb59`。

仅工作机验证，未连接/安装实机；在役`7991ba4`健康未重查，新硬件实验继续
暂停。Host exporter/引擎替身不证明真实cache/fence、像素或吞吐，也不关闭
历史运行时异常及尾帧问题。记录标识`decoder-capture-sync-e4d73b1`；源码包、
模块/运行包和报告仅在构建机工作区外SHA256校验归档，无永久公开附件。

## 11-26 GE2D 导入缓冲 fence

驱动源码`4e426d6`为独立GE2D M2M补入处理前的DMA-BUF fence等待。OUTPUT
等exclusive写者，CAPTURE等全部读写者；每平面最多1 s、可中断，不持有
硬件锁。超时/中断不运行blit，两个缓冲返回ERROR、输出两平面payload为零，
任务正常结束。MMAP不访问导入状态；同一import每次重排队都重新等待。
原5.15.79的vb2映射/prepare只处理映射及缓存，不代替fence等待。完成与
所有权仍依靠QBUF/DQBUF交接，未新增completion fence，不宣称完整隐式同步。

旧worker在未完成fence时仍启动blit，实际函数断言可复现；修正后覆盖四个
平面的超时/中断、输入shared读者不阻塞、输出shared读者阻塞、三次重排队、
四种MMAP/导入组合及单平面错误原样返回。跳过输入等待、跳过输出等待、把
输出错设为只等写者三项故障注入均被检出。139项Host/独立提交源码包测试、
ASan/UBSan、严格checkpatch、原5.15.79 ARM外部/additive构建及补丁零fuzz/
源码一致性通过。外部与additive GE2D模块SHA256相同：
`f5c42f654ad737b2bf4c3e5bf9525b225e29a5439c684b089c15f992648802c3`。

本轮仅工作机验证，未连接/加载/部署实机；在役`7991ba4`健康未重查，生产
GE2D继续关闭，新硬件实验仍暂停。fence替身不证明真实导出器、cache/DMA
内容、取消时延或吞吐，也不关闭历史运行时异常。记录标识
`ge2d-buffer-fences-4e426d6`；源码/模块和完整报告仅在构建机工作区外SHA256
校验归档，无永久公开附件，硬件缩放、音频/HLS及1.3×实时目标仍未完成。

## 11-26 音视频 HLS 验证入口

源码`d972b87`为阶段测量补入可选音频样本时长、原始逐幅时间线及首尾音画
偏差检查；未选择音频检查时仍只验证视频，报告明确标记范围。独立视频
解码增加xerror。官方7.0.2 ARM工具只新增标准HLS demuxer配置，4,662个
源码文件与校验过的官方归档逐字节一致，BUILD_VARIANT为upstream。

主机6.1.1及新ARM7.0.2工具各自完整读取两段本地HLS：24幅视频均与输入
NV12参考一致，AAC共97,280样本/48 kHz；初始复制音轨的首尾音画偏差约
21.3/5.3 ms，在声明50 ms容差内。ARM工具另完成AAC重编码/HLS复用，并由
两套软件工具复核。五类真实软件失败（缺音频、短音频、错位、断口、缺段）
在两套验证器中均拒绝；142项Host/独立源码包回归通过。新工具SHA256：
ffmpeg `da3cda8f9a66429f19f010e44d1564e502b06b91e1c6cba8180500b16f07db3b`；
ffprobe `04b32c7aecfb43a78dad075ccc95c7a4d19bc70fa52d19c94728fc2d43e7736b`。

本轮没有修改驱动或连接/部署实机；软件HLS与主机速度不构成硬件音视频、
音频波形质量、网络/加密/直播、完整OpenList或1.3×吞吐验收，新硬件实验
仍暂停。在役包及其当前健康未重查。记录标识`av-timeline-d972b87`；源码、
工具、素材与报告仅在构建机工作区外SHA256校验归档，无永久公开附件。

## 11-26 存储余量与被动取证复核

以工作机源码`5c81e36`复核原5.15.79-meson设备；在役包仍为`7991ba4`，
没有替换模块、固件或FFmpeg工具，也未加载GE2D或启动编解码任务。12:04–12:34 UTC
状态核对中containerd启动时间仍为08:09 UTC、累计NRestarts为43；该
计数包含此前故障，不作为新增43次崩溃。当前containerd SHA256与此前独立
校验的软件包一致，不能倒推历史瞬时差异的原因。

根分区首次普通可用空间约195 MiB。46份旧封存journal共436,207,616字节先
传到工作机，逐文件校验SHA256，独立归档副本再次校验，再在设备复核同一
清单、尺寸/mtime/inode后只删除匹配副本。删除前后普通可用空间约187→603 MiB。
活动journal与最新封存现场保留，业务数据、在役包及回退资料未清理。
当前包校验、两个video节点、五容器、四项HTTP200、pool_bytes=0、GE2D关闭
及26个启动文件哈希通过；同一boot与服务启动/重启计数保持。

既有`observe-network.py`按原源码哈希启动一次六小时限时被动采样，每10秒
记录，两个轮转日志总上限8 MiB，目录0700/文件0600。配置低优先级、空闲
I/O及10%单核CPU预算，核对unit active和连续新样本；没有设置开机任务或
自动恢复。此时仅确认采样已运行，不是六小时稳定性验收。日志不包含串口/
独立内核崩溃通道，pstore仍为空，缺失日志不能据此认定或排除内核故障。

记录标识`runtime-readiness-5c81e36`；原journal、清理清单、状态与采样原件
仅在构建机工作区外私有目录SHA256校验归档，无永久公开附件。此次增加存储
余量与被动证据，不关闭containerd/FFmpeg/SFTP异常、历史尾帧或网络故障；
新硬件实验继续暂停，缩放、完整音视频/HLS、1.3×及厂商同机对照仍待验收。

## 11-26 main 20220a8 部署验收

按用户要求将最新main完整运行包`20220a824de9eb501befabeed6f5957074d67584`
安装并保留在原5.15.79-meson/64 MiB CMA设备，默认NEON/GE2D关闭。142项
主机回归、原ARM外部/additive双构建、67项驱动输入一致性及该提交Host/
ARM-package CI通过。原`7991ba4`完整包、state与固件87项先备份到设备外
逐项校验，再走标准卸载/安装和新持久state；临时暂停OpenList后恢复，
未替换内核/boot DT、调整CMA或修改应用镜像。首次传输超时保留部分包，
安装前校验拒绝；续传完整哈希通过后才实际切换，没有把失败传输计为安装。

新decoder SHA256 `cb3fc681c359b26fa1c048d887db0a367a9e73a67e391396e54e48150de0eb59`，
encoder `2a55b4105162fb2a61f785bc07877fc573c6353c08402eeb8ef9127c2459f625`；
runtime及默认Overlay字节不变。新包独立官方7.0.2工具为upstream，哈希见
[工具记录](#11-26-音视频-hls-验证入口)，不替换宿主/容器FFmpeg。

原生16组600/600可见NV12逐帧精确，含H.2641080p300幅、HEVC1080p、crop/
裁剪切换、tiles、DPB16、CRA/开放GOP、自然EOS、最小池和慢消费。三组MJPEG
9幅全平面质量及两种提前关闭顺序通过。编码22组185幅完整软解/顺序和
Y/U/V各平面PSNR均大于30 dB，覆盖11种支持布局、1080p、GOP/强制IDR、
slice、同fd重开、VBR、SAR、JPEG及连续NV12/NV21/YUV420和lima导入；BGR24
按既有接口拒绝。该有限矩阵不证明所有exporter/fence或任意并发。

官方7.0.2默认NEON，完整1080p60幅直接硬解→硬编约2.77 s（0.72×），CPU缩
720p再编码约7.31 s，两条均60/60且全YUV质量通过，未达1.3×。独立320×240
50幅/2秒输入另加AAC重编码与本地MPEG-TS HLS：视频50/50、各平面质量通过，
音频97,280样本/48 kHz，首尾偏差约21.3/5.3 ms；音频波形质量、完整OpenList
原命令/镜像8.1.3及1080p音视频链未新增验收，不能把小尺寸速度扩大为实时结论。

13:19 UTC安装后完整包/固件、unit enabled/active、两节点、五容器/四项
HTTP200、pool_bytes=0、GE2D关闭与26个启动文件哈希通过；containerd保持
原启动时间/累计43次重启，二进制匹配既有验证包。新state已设备外逐文件
校验，保护性回退timer在内容验收后取消，保留回退入口但未演练整包降级。
没有重启或生产持续负载，历史运行时异常、尾帧与网络根因未关闭；GE2D
缩放候选仍未实机，后续实验须逐项满足取证条件。记录标识
`deploy-main-20220a8`；新旧源码/运行包、state、输出与报告仅在构建机工作区外
SHA256校验归档，无永久公开附件。

## 11-26 单平面 NV12 DMA-BUF 直接读取

候选源码`ca0d320`为标准单内存平面NV12补入编码器直接读取；已有NV12M/
NV21M保持。先等待生产者fence并同步映射，连续/8字节对齐、stride匹配且
高度为16行倍数时使用`base + stride * height`定位UV，完整范围不得超过
32-bit DMA。其他布局、MMAP或分散映射继续CPU复制，短payload与同步错误
不启动图片；staging仍分配供回退。验证客户端新增`NV12-1`选择真实单平面。

实际H264/JPEG输入函数回归修复前无法走直接分支，修复后覆盖720p、854×480、
1088高、1080/396等非整宏块行、stride不符、空/未对齐/跨32-bit地址、短输入
和fence错误。直接时staging哨兵逐字节未改变；撤掉高度/地址尾界检查或改错
UV偏移三项故障注入均失败。143项Host/独立提交源码包检查、ASan/UBSan、
strict checkpatch、原5.15.79 ARM外部/additive构建及补丁零fuzz/67项源一致性
通过，两个入口encoder SHA256均为
`3cbf0b9bb6d90b02b3c0d020cd04efd9c4a471371b622e38b543cf149b70c27b`。

只临时更换encoder模块，decoder/runtime/Overlay保留在役版本，GE2D不加载。
15组102幅覆盖单平面MMAP/dumb、720p、crop宽度、非整宏块高与1080p回退、
lima分散导入、同fd重开、JPEG及原NV12M；另8组64幅重复MMAP/原直接路径
作对照。全部图片完整软解、帧序及Y/U/V每平面PSNR>30 dB。新单平面直接
累计51幅copied=0，原NV12M直接24幅；91幅按预期复制，直接分支copy_ns=0。

首次主机逐字节位流对照在720p/crop失败，不能当作通过。后续相同MMAP路径
的两次输出与原NV12M直接路径也有差异；重复MMAP软解差异最大8/9级，
新/旧直接对照仍通过全平面质量，但原因未定位。不承诺严格位流确定性，
完整输出与原失败断言均保留。没有以修改驱动或降低质量门槛掩盖该差异。

候选测完恢复在役`20220a8`编码器、OpenList与五容器/四项HTTP200；包校验、
26个启动文件、boot ID、containerd启动/累计重启计数及二进制不变，帧池归零、
GE2D关闭，临时恢复timer已取消。未重启、修改CMA、正式安装候选或测完整GE2D/
官方工具少拷贝转码链，不继承原版FFmpeg的速度结论，1.3×仍未完成。
记录标识`nv12-dmabuf-direct-ca0d320`；源码/模块、输入客户端、输出/失败和
恢复报告仅在构建机工作区外SHA256校验归档，无永久公开附件。

## 11-26 GE2D 到编码器共享 DMA-BUF 交接

按用户“每步完成部署最新”要求，先将已验证单平面NV12直接读取正式安装
保留为`6925c3f`。新旧完整包、固件与state87项设备外逐文件SHA256核对；
两个102图安装矩阵的内容/顺序/全平面质量与直接/复制计数通过，H.26450/
HEVC10冒烟通过。保护窗曾在等待处理时触发恢复旧包，首次增量包重建又因
SOURCE_COMMIT遗漏被清单校验拒绝；这些失败均保留。最终同一已验二进制
重新安装并确认业务后及时取消timer，未把中间安装状态写成最终保留。
重复编码仍可能有少量位流差异，完整内容/质量门槛保留，不声称严格确定性。

新增标准V4L2验证入口源码`f053ed2`，客户端`encode-test -G GE2D_DEVICE`
仅接受dumb导入的NV12-1。CPU生成GE2D的MMAP源，GE2D CAPTURE导入编码器
OUTPUT使用的同一DMA-BUF；等待GE2D两队列出队后才编码，编码器归还输入
后再生成下一幅，共享目的面不经CPU重新填充或memcpy。显式核对双方stride/
容量、完成payload/时间戳与ERROR，拒绝不匹配格式/导入，等待有界，结束
停两队列再释放映射。该序列不发布completion fence，不允许其他设备抢用。

145项Host及独立提交源码包检查通过，真实客户端的ASan/UBSan替身覆盖同fd
交接、GE2D完成先于encoder QBUF、共享面不被CPU写入、格式不符、ERROR、
短payload、错时戳、POLLERR及持续EAGAIN终止。跳过完成、错共享fd、接受
短payload三项故障注入均被检出。ARM静态客户端构建通过，本增量没有修改
任何驱动/微码，模块与此前原ARM双构建/实机验收字节一致。

实机临时加载独立GE2D，保持decoder默认NEON，encoder使用新在役二进制。
7组47幅涵盖320×240、1280×720、854×480、704×396、1080p、同fd重开和JPEG；
独立工作机完整软解/顺序及每平面PSNR>30 dB。35幅encoder直接读取、copied=0/
copy_ns=0，12幅396/1080高非整宏块布局按预期复制，完整原件保留。只做
GE2D同尺寸复制→编码交接，未加入decoder、缩放、完整音视频或应用原命令。

临时GE2D、Overlay与guard均清除，恢复最新默认NEON，包/固件、26个启动
文件、帧池归零、unit enabled/active、原五容器及另一个无关容器保留，四项
HTTP200与containerd启动/累计重启数核对通过。OpenList恢复曾超出首次短
HTTP等待窗口，后续读取为200，保留检查失败，未新增containerd重启。

随后将`f053ed2`完整运行包及对应ARM客户端部署保留；核对所有模块/固件
逐字节不变后分阶段替换包，避免为客户端/文档更新再次卸载内核模块或重启
业务，前包另存，安装state未改变。encoder仍为SHA256
`3cbf0b9bb6d90b02b3c0d020cd04efd9c4a471371b622e38b543cf149b70c27b`；
decoder/runtime/默认Overlay和原版FFmpeg字节不变。不启用生产GE2D、未改
boot DT/CMA或重启设备，不证明1.3×、零拷贝全链或历史运行时异常已关闭。
记录标识`shared-ge2d-encoder-f053ed2`；原件、前后包/state、源码、工具和
失败/恢复记录仅在工作区外私有目录SHA256校验归档，无永久公开附件。

## 11-26 GE2D 缩放后共享编码输入

客户端源码`926d0c05721ccdbb20b5c8a7070d40ac823899ec`新增`-S WxH`：CPU
生成该尺寸的GE2D源，GE2D缩小后写入encoder导入的同一NV12 DMA-BUF，位置
参数仍为编码输出尺寸。每轴只允许1～4倍缩小，拒绝奇数、越界和非法参数；
REF保存源尺寸，供工作机独立缩放参考。共享目的面仍不经CPU重写，交接遵循
此前两引擎的QBUF/DQBUF所有权顺序，不发布completion fence。

146项Host及独立提交源码包检查、C ASan/UBSan和ARM静态客户端构建通过。
真实客户端替身同时验证原尺寸与128×64→64×32源布局/像素、恢复输出几何、
目的面不被CPU写入和既有六种错误终止；错源几何、错误恢复输出几何、放宽
源尺寸上限三项行为故障注入均检出。此步没有修改驱动或微码。

原版5.15.79-meson/S805实机临时加载既有独立GE2D与匹配Overlay，decoder保持
NEON。9组47幅覆盖640×384→320×192/480×288、1080p→720p、854×480→640×288/
640×360/426×240、1280×768→320×192四倍边界、同fd编码队列重开及JPEG。
工作机用官方FFmpeg独立bilinear缩放源，再完整软解全部输出，47/47幅与顺序
通过，各组Y/U/V平面PSNR均>30 dB，最低30.36 dB；一组设备源REF与工作机源
逐字节一致。41幅encoder直接读取且copied/copy_ns均为0，360行高6幅按预期
复制。该质量比较包含缩放与有损编码，不要求位流或滤波器逐字节相同。

临时GE2D/Overlay与恢复timer清除后，原五业务容器、四项HTTP200、unit
enabled/active、26个启动文件、原state及containerd字节/启动/累计重启数
核对通过，帧池归零。随后完整运行包与匹配客户端正式更新保留为`926d0c0`；
更新前验证模块/固件逐字节不变，包刷新没有再次卸载模块或重启业务，前包
留作回退。encoder/runtime/decoder与上节哈希相同；独立GE2D SHA256
`f5c42f654ad737b2bf4c3e5bf9525b225e29a5439c684b089c15f992648802c3`，客户端
SHA256 `3f50da2303ac6fe476e66998a96ca773ceca2eea74ae48abba53fa3fa9cada6a`。

正式环境仍默认NEON、GE2D关闭，官方FFmpeg字节不变；未接入decoder、完整
音视频/应用链、跨设备并发复用或长时压力，不宣称端到端零拷贝、1.3×或历史
运行时异常已修复。记录标识`shared-ge2d-scale-926d0c0`；源包、客户端、
原始媒体/报告及前后包/state仅在工作区外SHA256校验归档，无永久公开附件。

## 11-26 真实解码缩放与共享编码交接

客户端源码`a6f3fc8cb96cbe75d704b72c440d69629b48bbe3`扩展现有stateful解码
验证入口：`ENCODE_DEVICE`/`ENCODE_STREAM`把CAPTURE导入的两个NV12M DMA-BUF
直接交给H264编码器，等编码器CAPTURE和OUTPUT都返回后才复用decoder面。
比较双方尺寸、stride、容量和payload，检查错误、时间戳与有界出队；尺寸
切换排空并关闭consumer后才释放旧面，提前退出先停止consumer。只有显式
dump/hash才在用户态同步并读取采集像素，没有CPU重新填充共享目的面。
未新增completion fence，应用仍须串行保持上述所有权。

148项Host及独立提交源码包检查通过，ARM静态客户端和ASan/UBSan替身覆盖
同fd交接、目的面不被改写、两引擎完成顺序、drain/释放及十类错误。错共享
fd、跳过输入出队和接受短payload三项故障注入均检出。原5.15.79 ARM外部/
additive双入口与补丁一致性复核通过；此最终增量没有改变任何内核/微码字节。

原版5.15.79-meson/S805/64 MiB CMA上临时启用decoder GE2D，主机生成六份
有运动纹理的H264/HEVC样片，各12/12/8幅（640×384、854×480、1080p），
独立软件解码后再bilinear缩放作参考。先两组24幅缩放冒烟与两组24幅完整
交接通过，再完成24组272幅独立decoder矩阵：MMAP及meson-drm连续DMA-BUF、
原尺寸、640→480/160、854→640×288/426×240、1080p→720p。完整帧序与各组
Y/U/V PSNR>30 dB（最低30.07），MMAP/导入原始字节相同，结束帧池归零。
首次导入脚本误选lima card，dumb创建在分配阶段失败；改按实际驱动名选择
meson-drm后完成矩阵，失败及恢复记录保留。

完整共享转码矩阵20组220幅均出队，encoder direct=220、copied/copy_ns=0。
其中18组172幅静态尺寸及两种提前STREAMOFF顺序完整软解、帧序、全平面
质量通过，最低PSNR30.10 dB。另两组尺寸切换共48幅未通过内容/顺序门槛：
640×384→854×480切换后均缩到320×192，第二段出现采样对齐差异。补充两份
独立854→320静态流与切换流的decoder原始输出逐字节相同；因此不能把最近
软件帧索引的偏移直接判为固件重排，也不能把完整帧数当作正确内容。

为检验采样中心假设曾临时测试相位候选（GE2D SHA256
`9bfa7326b17de6b420804cd2eef339065e2194cb8b6c2e2c8aa867355bc76b32`），
Host及双构建通过但真实854→320质量/顺序仍失败，Y PSNR约28.11 dB。
该候选已撤回，源码/additive补丁恢复；最终GE2D恢复原SHA256
`f5c42f654ad737b2bf4c3e5bf9525b225e29a5439c684b089c15f992648802c3`。
失败输出和参考保留，不降低门槛或声称任意比例/切换质量通过。

启动前发现四核load约9、CPU采样约97%、温度约71°C，保存进程现场后按
测试流程暂时停OpenList，CPU降至约20%。CrashCore确认是既有代理程序。
每组前5 s采样CPU、可用内存及温度，过载停止提交新任务并轮询；必要硬件
任务串行且有超时/恢复timer。各批结束均恢复原NEON、OpenList及五业务，
四项HTTP200、26启动文件/原state、containerd字节/启动/累计重启数不变，
GE2D卸载、帧池归零；未新增系统重启或持续压力测试。

完整运行包和匹配客户端已更新保留为`a6f3fc8`；刷新前验证模块/固件逐字节
不变，包更新无须再次卸载模块或重启业务，原包另存。客户端SHA256
`e65140feb5bc7eb1e93c8a265b3b89bc9f9c0ccdc3a68c9e87a6200a755feb1c`。
正式GE2D仍关闭，官方FFmpeg字节不变；标准诊断链通过子集不证明官方工具/
OpenList、音视频、1.3×、并发或长期稳定性，#14/#32保持开放。记录标识
`decoder-shared-a6f3fc8`；原件、失败候选、软件参考与包/state在工作区外
SHA256校验归档，无永久公开附件。

## 11-26 GE2D 滤波首样本重复修复

继`a6f3fc8`的854×480→320×192失败，固定S805厂商
[`stretchblt.c`](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/display/ge2d/stretchblt.c)
设置`hsc_rpt_p0_num`/`vsc_rpt_l0_num`各1，
[`ge2d_hw.c`](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/display/ge2d/ge2d_hw.c)
将其写入INI_CTRL高位；当前移植遗漏，两个寄存器均写0。四抽头滤波读取
起点因此偏移，运动纹理的空间偏移还会干扰最近软件帧的顺序判据。
源码`2fea36e2474d709fb205b48a5f23edb6d08df1ae`仅在缩小的对应轴写首样本
重复1，保持相位步长、原尺寸/裁剪、颜色和字节序路径。此前只加中心相位
的失败候选不再采用，原始失败及对照继续保留。

148项Host和独立提交源码包、ASan/UBSan、strict checkpatch、原5.15.79 ARM
外部/additive双入口与补丁一致性通过。真实MMIO回归覆盖横纵缩小、只缩一轴、
unity/crop和既有错误清理；分别删去横/纵首样本重复的两项故障注入均检出。
GE2D SHA256 `b838485a571d1f302077f7cb89e20dd996967b5a4558ec66269b9eeb3f480b1b`。

实机先对原失败静态/切换四组72幅完整软解、顺序及独立bilinear参考验收，
854→320静态H264/HEVC输出Y PSNR约36.34/36.38 dB。随后24组272幅独立decoder
重验全部通过，最低组/平面PSNR34.70 dB，MMAP与meson-drm DMA-BUF原始字节
相同。22组244幅真实解码→GE2D→共享编码输入重验也全部通过，最低平面
PSNR34.88 dB，含原尺寸、四倍/非等比/crop、1080p→720p、两种输入的源尺寸
切换及两种提前STREAMOFF顺序。244幅encoder direct、copied/copy_ns=0；
提前取消可能让decoder额外完成未交给encoder的图片，不将其算成已编码输出。

各组前继续采样CPU/可用内存/温度，任务串行、有界并带恢复timer。一次
OpenList启动超过首次HTTP等待窗，停止新硬件工作后轮询恢复四项HTTP200，
原五业务、containerd字节/启动/累计重启数正常，非新崩溃。各批结束卸载
GE2D/临时Overlay、恢复NEON，原state、26启动文件及固件完整校验通过。

完整运行包已更新保留为`2fea36e`，同时在部署目录单独保存上述可选GE2D
二进制与来源/哈希；默认包仍只自动加载原三个模块，不改其字节/固件或
FFmpeg，不启用生产GE2D。旧包/state和修复前模块另存，更新不再次重启业务。
此修复关闭的是本轮采样偏移，#14/#32仍需完整回压、同步/超时和客户端/
应用收益门槛；未证明任意格式/比例、并发、1.3×或长期稳定性。记录标识
`ge2d-repeat-2fea36e`；源码、输入/软件参考、输出、失败、完整包/state与
服务恢复原件仅在工作区外SHA256校验归档，无永久公开附件。

## 11-26 六十秒输入诊断与存储恢复

运行包`2fea36e`、原版5.15.79-meson/64 MiB CMA，官方未修改7.0.2工具，默认
NEON/GE2D关闭。工作机固定运动纹理的1080p30 H264/HEVC输入各60 s、1800幅，
分别独立软解得到完整参考。H264直接转码CAPTURE4/encoder OUTPUT4退出0，
但decoder converted=1441、encoder copied=1437，工作机完整软解只得1437幅。
CAPTURE12/OUTPUT2重复仍仅1448/1436，完整软解1436幅。两份已输出部分逐幅
全YUV与输入连续前缀对齐，最低帧/平面PSNR38.84 dB；未看到中间丢图/乱序，
仍不能据此前缀结果证明缺失尾部原因。日志出现官方包装器
“All capture buffers returned to userspace”告警；不能从约55.29/54.32 s计算
有效吞吐，也未因此把历史299/300归为同一问题。HEVC性能组尚未执行。

直接V4L2客户端在相同H264输入交付1800幅、帧池归零，约45.18 s；此组只
记录交付计数，没有导出像素，不作为正确内容或吞吐验收。随后已验证的
GE2D→共享NV12M→编码客户端在完整1080p输入上出队1800幅，GE2D/encoder
direct各1800、copied/copy_ns=0，约53.25 s、子进程CPU约2.16 s，转换累计
约42.92 s。原始编码输出仍待工作机完整软解/质量/顺序验证，不能声明有效
全链吞吐；仅从当前耗时也未达到约46 s门槛，不继承到官方工具/OpenList。

首次恢复OpenList失败明确为Docker创建目录ENOSPC：SSD普通可用空间0，
containerd active、累计重启43和启动时间未变，没有新SIGSEGV/OOM证据。
实际containerd/dockerd/FFmpeg字节已另存，连续读取哈希一致；原失败媒体、
内核/journal与容器状态设备外保存。停止期间日志先完整归档校验再清空后
OpenList恢复；随后只回收逐文件匹配外部旧归档的镜像/源包和实验副本。
另将64份未使用的旧实验文件约285.64 MB逐文件复制到系统分区暂存，源与
副本SHA256及落盘核对后迁出SSD，保留原件等待设备外归档。SSD普通余量
恢复到约337 MB，系统分区清理已归档副本后约431 MB；未调整保留空间比例，
不清理业务下载/音乐、容器卷、当前安装或回退资料。各次操作后原五业务、
四项HTTP200、原state/26启动文件及模块/固件核对通过。

最后一次原生转码记录恢复命令成功，随后Tailscale SSH认证与exec请求仍
成功，但`true`/`uname`/Python均以1退出且无输出，PTY/SFTP也失败；只读TCP
转发诊断返回`ssh-monitor: RPC channel closed`。Tailnet ping及外部四项
HTTP仍正常。已停止新的硬件工作并保存协议现场，当前不能独立重读设备
状态或取回上述1800幅媒体；不据此断言整机卡死、DMA损坏或已定位#34根因。
记录标识`long-input-storage-2fea36e`，原件与失败仅在工作区外私有目录按
SHA256归档，无永久公开附件。尚未设备外转存的暂存原件继续保留在设备上。

## 11-26 慢消费与官方 H263 工具候选

`3817a3a`在现有解码客户端增加严格0～1000 ms的`CAPTURE_DELAY_MS`，仅延迟
非空图片的归还；ASan/UBSan实际函数检查解析、非法输入不污染状态、零延迟
和非空图片停留，两项故障注入检出缺失停留与放宽上限。ARM静态构建通过。

`b97a0b3`仅为独立官方7.0.2工具启用已有H263 demux/mux/parser、软件及V4L2
decoder，保持源码原版。实际组件列表/构建配置通过，工作机ARM仿真完整软解
352×288 baseline、704×396 PLUS与1280×720 PLUS各12幅，全部NV12像素与主机
原生软件参考逐字节相同。FFmpeg SHA256
`124efdcbccdd472f4ec7552ba479c5c012fbddda0dde043822977315f836e151`；ffprobe
`270c5682c713c9037404405c670ca9e02c63040351fdac6b0eade70d4ccc3a2c`。

`3c55bda`补齐运行包中遗漏的SAR bug补丁输入，与已有drain/input-error补丁
一同保留，清单覆盖64项；正常打包仍是未修改的upstream工具。既有可选
`--bugfixes`版本另存供诊断，没有进入生产或正常打包入口。

149项Host及独立提交源码包检查通过，候选尚未安装或实机验收；两槽慢消费、固件失败
恢复及HD内容门槛仍保留，不能用ARM软件解码替代S805硬解。远程执行恢复后
再开展有界验收，生产来源仍为上节`2fea36e`，官方旧工具字节未替换。

## 11-26 慢消费、H263 与输入 PTS 实机增量

恢复远程访问后，原2fea36e驱动与已验GE2D完成两槽、每幅延迟50 ms的慢消费
矩阵，H264/HEVC小尺寸、1080p→720p及源尺寸切换6组88幅，完整软解/顺序及
全YUV质量通过，最低组/平面PSNR37.27 dB，encoder direct=88、copied/copy_ns=0。

H263固件缺失与32字节截断分别明确失败ENOENT/EINVAL，每次恢复原固件后
baseline12幅内容正确。原生baseline/PLUS/720p各12、32×32/1080p/1916×1080
各6幅，加两次恢复及官方未修改H263工具baseline/PLUS/720p各12幅，共11组
114幅全内容/顺序通过，平面最大像素差3。原固件哈希、原NEON包/state、
26启动文件、业务与HTTP恢复核对通过。此部分闭环缺失/截断固件及已测HD，
更多畸形/GOB/容量组合仍待覆盖，#16保持开放。

完整1800幅原生转码的工作机检查发现最后两幅互换。现有直接客户端给所有
H264/HEVC输入零PTS，而驱动EOS批次依靠真实PTS排序。`d6c7aa7`加入显式
`INPUT_PTS`：每AU一项非负微秒、保持码流解码顺序传入，严格检查数值、长度、
额外/缺失项及32-bit timeval范围。参考PTS来自独立软解帧的pkt_pos与呈现
序，1800项边界逐项匹配真实客户端分帧和官方parser，没有事后排序输出。
150项Host检查、ASan/UBSan和两项行为故障注入通过。

取原失败尾部60幅完整IDR GOP做相同硬件A/B，零PTS稳定复现58/59互换，
仅提供正确输入PTS后全部内容/顺序及每平面PSNR>30 dB通过，无驱动修改。
这定位本次验证客户端输入缺口，不能据此关闭历史299/300或认定驱动任意
码流都正确。随后的带PTS完整1800幅重复遇到下节根分区只读失败，未取得
有效完成/像素/性能结果。上述客户端和H263工具候选尚未更新生产运行包，
设备仍保留2fea36e，硬件工作已暂停；通过/失败原件均私有外部SHA256归档。

## 11-26 根分区只读与缓存字节差异现场

21:59:24 UTC长输入检查期间，系统分区出现错误，候选脚本写results/dmesg
均报EROFS，且报告写失败阻断原finally恢复步骤；不把保护timer当作已恢复。
Tailscale SSH随后认证/exec成功但空退出，现有ttyd备用终端确认根分区
`/dev/mmcblk1p2` ext4以ro挂载；superblock first error为
`ext4_validate_block_bitmap`，last为`ext4_lookup` inode205 checksum invalid，
已记16次错误。没有足够证据区分存储、内存、供电或具体DMA原因。

在只读分区上不删除临时文件，先核对三个已部署模块/默认Overlay哈希，
手动卸载临时GE2D并恢复默认NEON。Docker失效时现有OpenList进程仍在其
原cgroup freezer，核对PID/进程及cgroup后只将该组FROZEN改THAWED，外部
四项HTTP200恢复；未重启网络、设备或终止其他容器shim。

本轮首次保留实际差异字节：containerd/dockerd的普通缓存读与O_DIRECT读
分别相差65/95个4 KiB页，540006个字节，两种原始页均传工作机并逐页校验、
外部归档。O_DIRECT的整个文件哈希仍分别匹配健康记录`91d408a9…`/
`1545c4e2…`，普通读却不同；先前两次普通读也可能不一致。tailscaled普通/
直接读相同，但与先前健康快照不符，未替换或重启它。只能确认本次缓存/
直接读取差异与文件系统元数据错误，不能因此证明具体驱动根因。

差异保全后，仅对两个runtime文件执行POSIX_FADV_DONTNEED，未全机清缓存、
写二进制或强制根分区可写；普通读恢复健康哈希，containerd恢复active。
Docker标准启动仍失败，直接输出显示containerd缺少namespace服务。进一步
检查发现元数据bolt等插件因只读根分区无法正常初始化；不能把daemon进程
active当作功能恢复。全部硬件实验停止，不对挂载根分区做在线fsck、盲目
remount rw或无救援重启。
记录标识`readonly-native-pts-failure`；实际差异页、校验和、内核/服务与
恢复现场私有外部归档，无永久公开附件。#34继续开放，离线核验与完整恢复
须在可靠备份和救援条件下执行。

11-27 01:35 UTC保全并逐文件核对原containerd根目录10项、587148字节后，
将同一份数据复制到`/run`，再临时bind到原元数据路径；根ext4保持ro，
原元数据未写入。全部必需插件及moby namespace恢复，随后标准Docker启动
成功。守护进程重新接管时将旧容器判为退出，原五业务重新启动；Arcane
被旧docker-proxy端口占用阻挡，核对该代理的PID代际、父进程、完整参数和
Arcane原端口绑定后仅终止该遗留代理，Arcane恢复。02:01 UTC原五容器及
四项HTTP200、Docker/containerd active、原模块/固件哈希、GE2D关闭和帧池
归零均核对通过。codec为手动加载，unit仍inactive，未伪造active状态。

更新后的RAM元数据在containerd主进程短暂停止约0.25 s期间制作一致副本，
带20 s恢复保护，未暂停任何业务容器；新11项checkpoint已保存到SSD，并
在主机逐文件校验归档。该恢复是易失的临时措施，不修复ext4，不保证重启
后可用。用户确认没有串口、可控电源、备用S805或额外本地终端，因此
原厂系统切换、冷启动/异常重启与离线修复无法在当前条件下验收。继续
只读取证和必要服务轮询，生产硬件实验保持停止。

## 11-27 解码器 DMA-BUF 栅栏与 padding 清理

只读恢复后的 30 分钟主机侧被动轮询完成（30 轮四项 HTTP 200、6 轮 SSH
`uname -r` 正常），05:59 UTC 再次只读复核五容器、Docker/containerd
`NRestarts=0`、模块/固件哈希、GE2D 关闭与 `pool_bytes=0` 均保持。随后在
工作机推进 #14/#32 离线候选，未连接/修改或安装实机，生产继续保留恢复后
的 `2fea36e` 状态。

- **导入栅栏等待**：`vdec/meson8b-capture.c` 新增 `amvdec_capture_wait()`，
  在显式 GE2D 或 MJPEG CPU 回退写入导入 CAPTURE DMA-BUF 前等待所有读写者
  栅栏（`dma_resv_wait_timeout(..., true, true, 1 s)`）；`vdec/esparser.c`
  为导入 OUTPUT DMA-BUF 在准备与写操作前等待写者栅栏（`all=false, 1 s`）。
  超时或中断直接返回 `-ETIMEDOUT` / `-ERESTARTSYS` 并中止当前输出，不回退
  CPU 重试。
- **消除冗余 CPU 访问/清零**：导入 CAPTURE DMA-BUF 在可见宽高与对齐一致且
  无尾部的精确布局下跳过 `dma_buf_begin_cpu_access`、`vb2_plane_vaddr`
  （`dma_buf_vmap`）、`memset` 与 `dma_buf_end_cpu_access`；有行尾或尾部
  padding 时仅清理对应区域。MMAP 共享暂存面在 `amvdec_shadow` 记录最近已
  清零输出宽高，仅在首次分配或输出尺寸变化时清零，避免稳态逐帧重复清零。

真实函数 ASan/UBSan 回归覆盖 CAPTURE 双平面/缩放/MJPEG 栅栏超时与中断、
精确导入缓冲零 CPU 访问/无 `vmap` 通过、同容量尺寸缩小重清暂存面，以及
OUTPUT 导入栅栏超时/中断中止且不触发 ESPARSER；3 项故障注入（撤除 CAPTURE
栅栏等待、撤除暂存尺寸变化重清、撤除 OUTPUT 栅栏等待）均被检出。`make test`
全部 150 项主机测试与文档检查、严格 `checkpatch.pl` 零告警、5.15.79 ARM 完整
内核、外部与 additive 模块构建及补丁零 fuzz/源码一致性通过；`venc`/
`runtime`/`ge2d` 模块字节未变，外部与 additive `meson-vdec.ko` SHA256 均为
`b51d67379869d6fdfca135f05a7cabc45ea18d44c39b78d5fb05cfeb7c43a9ff`。

本轮仅工作机验证，未实机测试真实导出器栅栏、DMA 像素或吞吐；#14/#32 实机
验收与 #34/#4/#5/#6 等问题仍保持开放，待后续具备安全条件再验。

## 11-27 编码器 DMA-BUF 边界与 JPEG CMA 缩减

继续在工作机离线推进 #14（未连接、修改或安装实机，生产继续保留恢复后
的 `2fea36e` 状态与上表在役模块）：

- **JPEG 免除 H.264 专用 CMA**：`venc/venc.c` 的 `venc_alloc_buffers()`、`venc_buffspec_init()`
  与 `venc_hw_init()` 在 `V4L2_PIX_FMT_JPEG` 帧内编码会话跳过未使用的
  `VENC_REF0`、`VENC_REF1`、`VENC_ANALYSIS` 分配及参考 canvas 初始化，并在
  `venc_free_buffers()` 失败/释放路径一并清零各槽位 `paddr`/`size`。1080p
  JPEG 编码会话单路节省约 `7.06 MiB` CMA（720p 约 `3.70 MiB`）。
- **多平面 DMA-BUF 32 位与容量校验**：`venc/input.c` 的 `venc_in_map()` 增加
  空 `sg_table`、零基址及 `(u64)dma_addr + size <= U32_MAX + 1` 的 32 位 DMA
  范围校验；`venc/venc.c` 的 `venc_stage_input()` 对双平面 `NV12M`/`NV21M`
  直接通道补齐平面容量 `vb2_plane_size >= width * (rows / vsub)` 与 32 位
  上限检查，越界或容积不足回退安全 staging 路径。

工作机 ASan/UBSan 回归新增 `venc_in_map()` 空表/非连续/4 GiB 跨界检查、`NV12M`
双平面 4 GiB 边界及短容积回退用例，以及 JPEG 仅 3 项分配与部分失败全清理校验；
`make test` 全部 151 项主机测试与文档检查、`git diff` 严格 `checkpatch.pl`（0
errors/warnings/checks）、5.15.79 ARM 完整内核/外部/additive 模块构建与
[0001-meson8b-runtime-codecs.patch](../patches/0001-meson8b-runtime-codecs.patch)
一致性通过；外部与 additive `meson-venc.ko` SHA256 均为
`01c8adb5ccdfcb4d62a78b0abde91701a5bdb63f08273b76208880490de7efa4`，`vdec`/
`ge2d`/`runtime` 字节未变。本轮仍仅限工作机检查，#14/#32 实机与全链吞吐验收
保持开放。

## 11-27 同 fd 重开清零与 GE2D CREATE_BUFS

继续在工作机离线推进 #32/#14（未连接、修改或安装实机，生产继续保留恢复后
的 `2fea36e` 状态）：

- **解码器同 `fd` 重开清零缩放几何**：`vdec/vdec.c` 的 `vdec_start_streaming_locked()`
  从 `STATUS_STOPPED` 重建新会话时一并清零 `sess->capture`，防止同 `fd`
  经 `STREAMOFF`/`REQBUFS(0)` 后未重新 `S_FMT(OUTPUT)` 就启动同尺寸新流时
  沿用上一会话的缩放配置。
- **GE2D 补齐 `PREPARE_BUF`/`CREATE_BUFS`**：`ge2d/meson8b-ge2d.c` 的
  `ge2d_ioctl_ops` 接入 `v4l2_m2m_ioctl_prepare_buf` 与 `v4l2_m2m_ioctl_create_bufs`，
  与 `ge2d_queue_setup()` 的既有容量校验配合以支持按需扩展连续缓冲。

工作机 ASan/UBSan 回归新增 `vdec_start_streaming_locked()` 同 `fd` 重开清零
`sess->capture` 与 `ge2d_queue_setup()` 扩容接受用例；`git diff` 严格
`checkpatch.pl` 零告警，5.15.79 ARM 完整内核/外部/additive 模块构建与
[0001-meson8b-runtime-codecs.patch](../patches/0001-meson8b-runtime-codecs.patch)
一致性通过，外部与 additive 模块 SHA256 一致为 `meson-vdec.ko`
`1885d1b85e25f40fb15cc28f6205745d8b44ca3cae91822b704b7a562f85b7a5`、`meson8b-ge2d.ko`
`60973f85714e6e1a66033516072f2829905997d2c7ad4ae1d5e18a660fb5f1cf`，`venc`/
`runtime` 未变；最后运行 `make test` 覆盖全部 152 项主机与文档测试通过。
实机硬件重开、队列扩容与全链吞吐仍在 #14/#32 保持开放。

## 11-27 码控上限测量与 HEVC/H.263 切片边界

继续在工作机离线推进 #24、#15 与 #16（未连接、修改或安装实机，生产继续保留恢复后
的 `2fea36e` 状态）：

- **码控测量上限一致性**：`venc/rate-control.h` 提取 `venc_rc_p_ceiling()`
  供 `venc_rc_clamp_p()` 与 `venc_rc_measure()` 共享，并向 `venc_rc_measure()`
  （及 `venc/venc.c` 调用点）传入 `bool idr`：长 GOP 首个 IDR 使用 `qp_max`
  （而非 P 帧 `32`）作为饱和判据，且当 `qp_min > VENC_RC_QP_CEILING` 时与实际
  P-QP 限幅保持同一上限，消除误计饱和帧与误报风险。
- **HEVC 首 slice 依赖标志校验**：`vdec/codec_hevc.c` 的 `codec_hevc_process_rpm()`
  拒绝 `slice_segment_address == 0` 且 `dependent_slice_segment_flag != 0` 的
  非法输入，防止为无前驱独立 slice 的首包配置 `MPRED_CTRL0_NEW_PIC | MPRED_CTRL0_NEW_SLI_SEG`。
- **H.263 首行 `GN=0` GOB 头拒绝**：`vdec/h263-vlc.h` 的 `h263_translate()`
  要求检测到的 GOB 头号 `gob != 0`，拒绝首宏块行（`y == 0`）出现非法 `GN=0`
  GOB 头。

工作机 ASan/UBSan 回归扩展 [test_rate_control.c](../tests/test_rate_control.c)、
[test_rate_control_state.py](../tests/test_rate_control_state.py)、
[test_hevc_rpm.py](../tests/test_hevc_rpm.py)、
[test_hevc_tile_registers.py](../tests/test_hevc_tile_registers.py) 与
[test_h263_vlc.c](../tests/test_h263_vlc.c)（涵盖首个 `QP 36` IDR 不计饱和、
`qp_min = 45` 测量上限、首 slice `dependent_slice_segment_flag=1` 拒绝、跨 tile
混合 slice 标志及 `GN=0` GOB 拒绝）；`git diff -- venc/ vdec/` 严格
`checkpatch.pl` 零告警（0 errors/warnings/checks），5.15.79 ARM 完整内核/外部/
additive 模块构建与 [0001-meson8b-runtime-codecs.patch](../patches/0001-meson8b-runtime-codecs.patch)
一致性通过，外部与 additive 模块 SHA256 一致为 `meson-vdec.ko`
`8f7f07a0ad874947df99c6d569e7f6c71b7c05db79de7f8510e292bc2ffb05b7`、`meson-venc.ko`
`e6b1aa08d4c071f1b0507f9303dbca7f8d25bd3e6660a36133a02bba530e9595`，`runtime`/
`ge2d` 字节未变；最后运行 `make test` 覆盖全部 152 项主机与文档测试通过。实机
多 slice/HD/码控验收仍在 #15/#16/#24 保持开放。

## 11-27 停流缩放清零修复与阶段一/二实机验收

实机复现 `v4l2-accept` 同 `fd` 重开场景时发现：`vdec` 的 `OUTPUT` 队列设置
`min_buffers_needed = 1`，导致仅调用 `VIDIOC_STREAMON(OUTPUT)` 而尚未
`VIDIOC_QBUF(OUTPUT)` 时会延迟执行 `vdec_start_streaming_locked()`，从而使停流后
立即查询 `G_FMT(CAPTURE)` 或 `REQBUFS(CAPTURE)` 仍读到旧会话的缩放尺寸。遂在
`vdec/vdec.c` 的 `vdec_stop_streaming_locked()` 进入 `STATUS_STOPPED` 路径同步
清零 `sess->capture` 与 `sess->dpb_size`（同时保持 `STATUS_NEEDS_RESUME`
动态分辨率切换期间 `STREAMOFF(CAPTURE)` 的缩放几何不变），并在
[test_capture_scaling.py](../tests/test_capture_scaling.py) 增补停流清零与保留
测试。

- **工作机与双构建验证**：`make test` 全部 153 项主机测试（含 ASan/UBSan）与
  文档检查通过；`vdec/vdec.c` 变更通过严格 `checkpatch.pl`（0 告警）；5.15.79 ARM
  外部与 additive 模块构建及 [0001-meson8b-runtime-codecs.patch](../patches/0001-meson8b-runtime-codecs.patch)
  同步通过（`meson-vdec.ko` SHA256 `3b6308f0ce7ecb2fa57a2ebf1f8567dd2d9cfb638d55eb47f47431d79f8fba38`、
  `meson-venc.ko` `e6b1aa08d4c071f1b0507f9303dbca7f8d25bd3e6660a36133a02bba530e9595`、
  `meson8b-ge2d.ko` `60973f85714e6e1a66033516072f2829905997d2c7ad4ae1d5e18a660fb5f1cf`）。
- **Stage 2 实机验收（临时加载 `meson8b-ge2d.ko` + `capture_ge2d=1`）**：
  - `ge2d-copy` 640×360 同尺寸及 320×180 缩放各 5 帧通过；`GE2D`
    `VIDIOC_CREATE_BUFS`、过小缓冲 `EINVAL` 拒绝、`VIDIOC_PREPARE_BUF` 及对新创建
    `index=1` 缓冲实际执行转换全部通过。
  - `vdec` 同 `fd` 重开（H.264 640×360 先协商 `320×180` 解码，双队列 `STREAMOFF`
    + `REQBUFS(0)` 后不重设 `S_FMT(OUTPUT)` 仅 `STREAMON(OUTPUT)`）在 `QBUF` 前
    即刻 `G_FMT(CAPTURE)` 与二次 `SOURCE_CHANGE` 后均恢复为 `640×360`。
  - `vdec`（`capture_ge2d=1`）+ DRM dumb `CAPTURE_DMABUF` + 共享 `venc` 端到端
    转码：640×360 30/30（`GE2D=30, DIRECT=30, COPIED=0`）及缩放 320×180 30/30
    （`GE2D=30, DIRECT=30, COPIED=0`）通过；`HEVC` 2-slice 640×384 经
    `capture_ge2d=1` + DRM dumb `CAPTURE_DMABUF` 输出 20/20 与软件参考逐帧可见像素
    MD5 精确一致，结束后 `pool_bytes=0`。
  - `GE2D -> venc` 宏块对齐 320×192 `NV12-1` 直读 10/10（`DIRECT=10, COPIED=0`），
    非对齐 320×180 按预期回退安全复制（`COPIED=10`）；`NV21M` dumb DMA-BUF
    直读 10/10（`DIRECT=10, COPIED=0`），非连续 `lima` GEM DMA-BUF 回退安全复制
    5/5（`DIRECT=0, COPIED=5`）。
  - `JPEG` 1080p 5 帧（quality=85，无 `REF0`/`REF1`/`ANALYSIS` CMA）解码输出全平面
    平均 PSNR `30.73 dB`（`y:29.47 u:35.63 v:35.56`）；`RC` `qp-min=45`
    （`i-qp=48, p-qp=45`, 15 帧）报告 `qp=45`、`saturated_frames=14`（首帧 IDR
    不误计饱和）。
  - `H.263` 4CIF（704×576，12 帧，平均 PSNR `66.50 dB`）与 PLUS（164×100，3 帧，
    平均 PSNR `65.16 dB`）全平面接近软件参考；首行 `GN=0` 非法 GOB 头在实机安全
    拒绝并中止异常会话，后续会话可正常恢复解码。
- **未关闭边界**：默认 `ffmpeg h263p` 输出默认开启 Annex K Slice Structured
  （`SS=1`），仍按既有能力边界以 `-EOPNOTSUPP` 拒绝；HEVC 首 slice
  `dependent_slice_segment_flag=1` 仍仅工作机回归，尚无实机异常码流用例；1080p 1.3×
  实时目标（#7）及历史故障调查（#4/#5/#6/#34）继续开放。

## 11-27 生产部署升级与 Stage 1 默认 NEON 复验

完成上述 Stage 2 与宿主回归后，将正式默认 NEON 运行包升级部署至目标机（保留
`2fea36e` 设备外校验备份，生产继续保持 GE2D 关闭），并在正式包下完成 Stage 1
有界复验与五业务健康核对：

- **默认 NEON 复验**：`HEVC` 2-slice 640×384 20/20 与 `H.264` 360p 30/30
  可见像素 MD5 逐帧精确一致；`JPEG` 1080p 5 帧、编码 `NV12M` dumb DMA-BUF
  15 帧直读（`DIRECT=15, COPIED=0`）、`RC`（`i-qp=36` 首个 IDR 不误计饱和，
  `qp=32`, `saturated_frames=26`）与 `H.263` 4CIF/PLUS 解码通过，结束后
  `pool_bytes=0`。

## 11-27 GE2D 格式色彩矩阵翻转旋转与缓存暂存验收

完成 #31 GE2D 多格式（`NV12`/`NV21`/`NV21M`/`YUV420`/`YUV420M`/`YVU420`/
`YVU420M`/`UYVY`/`RGB24`/`BGR24`/`XBGR32`/`RGBX32`/`XRGB32`）、BT.601/BT.709
有限与全量程矩阵、`HFLIP`/`VFLIP`/`ROTATE(90/180/270)` 及 `vdec` 显式 GE2D
MMAP 缓存别名 `capture_stage`（配合 `dma_sync_single_for_cpu`）的宿主回归与
S805 实机临时加载验收：

- **工作机与双构建验证**：`make test`（153 项主机测试含 ASan/UBSan 与文档检查）
  通过；`ge2d/ge2d-layout.h`、`ge2d/meson8b-ge2d.c` 与 `vdec/meson8b-capture.c`
  通过严格 `checkpatch.pl`（0 告警）；5.15.79 ARM 外部/additive 模块构建与
  [0001-meson8b-runtime-codecs.patch](../patches/0001-meson8b-runtime-codecs.patch)
  同步通过（`meson8b-ge2d.ko` SHA256
  `cd5e2e5b29f3a09ecb2d86bdb13f6601285013cb8c8dbd2b41b21e5fe9201157`、`meson-vdec.ko`
  `5d4dfb9005ed71a06a41a9fc71e5c8613a418a452fe99bd90e43917477f6d3af`、
  `meson8b-runtime.ko` `e88dd31947056dcc416357ac25cfdbd1eb99a43d53d5c4e65a6be3e1b28c1b02`、
  `meson-venc.ko` `e6b1aa08d4c071f1b0507f9303dbca7f8d25bd3e6660a36133a02bba530e9595`）。
- **S805 实机临时验证（`meson8b-ge2d.ko` + `capture_ge2d=1`）**：
  - `RGB24/BGR24/XBGR32/RGBX32/XRGB32` 互转全部全像素精确匹配（按 V4L2 字节序）；
    `NV12 -> NV12M` 走 `GREY` 平面直拷逐字节零误差，`UYVY -> NV12M` 通过，
    `NV21/NV21M/YUV420/YUV420M/YVU420/YVU420M -> NV12M` 经由 `ge2d_blit_one()`
    硬件 4:2:0 色度相位插值后亮度逐像素一致、平滑色度最大差 `<= 4`（需注意
    `SRC_FMT` `0x4c` 垂直色度相位在阶跃边界处约有 `-0.75` 行插值）。
  - `BT.601` 有限/全量程与 `BT.709` 有限/全量程 `RGB24 -> NV12M -> RGB24`
    回环色块及绿条 luma（`140`/`145`/`164`/`173`）实机通过；`HFLIP`、`VFLIP`、
    `ROT90`、`ROT180`、`ROT270` 对 64×32 `RGB24` 全像素精确一致。
  - `vdec` 缓存 `capture_stage` MMAP 输出与软件参考逐帧精确一致：`H.264` 360p
    30/30 及 `HEVC` 2-slice 640×384 20/20 可见像素 MD5 精确一致，`320×180`
    MMAP 缩放 30/30 通过；`meson-drm` 哑帧 DMA-BUF `320×192` 经 `vdec -> venc`
    共享转码 30/30（`DIRECT=30, COPIED=0`），`v4l2-accept`（`CREATE_BUFS`/
    `PREPARE_BUF`/同 `fd` 重开清零缩放/`H.263 GN=0` 拒绝）通过，结束后
    `pool_bytes=0`。
- **还原与未关闭边界**：验收结束后已卸载 `meson8b-ge2d.ko` 并恢复在役默认
  NEON（`capture_ge2d=N`、`meson8b-vcodec`/`containerd`/`docker` `active` 且
  `NRestarts=0`、五容器运行、四项本地 HTTP `200`、`pool_bytes=0`）。双源/alpha
  混合（#31 剩余范围）与生产默认 GE2D 启用继续保留开放。

## 11-27 1080p 阶段拆解、GE2D alpha 混合与网络超时现场

按 #14/#32/#7/#31 推进两项验证（临时数据与报告均存于外置存储）：

- **1080p 300 帧/10 秒阶段基线（#14/#32/#7）**：
  - 官方原版 `FFmpeg 7.0.2`：`.h264` 裸流因缺有效 PTS 仅输出 `3/300`；有效 PTS
    `.mp4` 在 `-num_capture_buffers 16 -num_output_buffers 12` 下于第 58 帧因解码
    缓冲耗尽提前退出；改用 decoder `-num_capture_buffers 24` 与 encoder
    `-num_output_buffers 4` 后完成 **300/300** 转码，`wall=11.667 s`（**0.857×**，
    `child_cpu=2.795 s`，`decoder.convert_ns=3.221 s`，`encoder.copy_ns=1.366 s`，
    `CmaFree` 最低 `12 KiB`）。同源 60 帧 `1080p->720p` 官方 `-vf scale=1280:720`
    CPU 缩放为 `5.055 s`（**0.396×**，`child_cpu=8.028 s`）。
  - 解码至空 300 帧：默认 NEON `ffmpeg -f null -` `6.932 s`（`43.3 fps`），
    `res-switch-test` MMAP `7.024 s`（`convert_ns=2.534 s`）。临时 `capture_ge2d=1`
    下 `capture_stage` MMAP 为 `8.574 s`（`convert_ns=8.063 s`）；DRM dumb
    DMA-BUF(4) `1080p->1080p` **`6.942 s`**（`43.2 fps`，`convert_ns=6.082 s`）、
    `1080p->720p` **`6.816 s`**（`44.0 fps`，`convert_ns=4.909 s`）。
  - 独立 300 帧 `1080p` 编码（`encode-test` `NV12M`）：`-p motion` MMAP `9.409 s`
    （`1.06×`，`copy_ns=1.116 s`）；后续高系统负载下（`load avg ~10.6`）`-p static`
    MMAP 为 `14.991 s`（`0.667×`，`child_cpu=4.241 s`，`copy_ns=1.555 s`）、
    `-d dumb` 为 `15.573 s`（`0.642×`，`direct_frames=300, copy_ns=0`，`CmaFree`
    最低 `0–401 KiB`）。
- **#31 二阶段 Alpha 格式与混合实机验收**：
  - 新增 `ABGR32`/`RGBA32`/`ARGB32`（V4L2 字节序 `cmap_le` `1/2/3`）、
    `V4L2_CID_ALPHA_COMPONENT`、`V4L2_CID_BG_COLOR` 与
    `V4L2_CID_MESON8B_GE2D_BLEND`（`COPY`/`CONST`/`OVER`，`SRC2_DEF_COLOR` /
    `ALU_CONST_COLOR` / `SRC2` 画布）。
  - `make test`（153 项主机与文档检查，含 ASan/UBSan）、严格 `checkpatch.pl`
    （`ge2d/ge2d-layout.h`、`ge2d/meson8b-ge2d.c` 均 0 告警）与 5.15.79 ARM
    模块构建（`meson8b-ge2d.ko` SHA256
    `eff02e33fcf6b7763f73f8df9c1637ea87fdab0e1575f37eb3e080b62212cf1d`）通过。
  - S805 实机临时加载 `meson8b-ge2d.ko`（64×16）：`ARGB32->ARGB32`、
    `ABGR32<->ARGB32`、`RGBA32<->ARGB32` 五向像素复制逐字节精确一致；
    `BLEND_CONST`（逐像素 alpha 及 `XBGR32` 全局 `alpha=128` 叠底）与
    `BLEND_OVER`（`ABGR32` 及全局 `alpha=128` 叠合预填充目标缓冲）均通过（实测
    `0xff755244`，与理论 `0xff745244` 差 1 LSB）；混合输出 `NV12M` 于 `STREAMON`
    返回 `EINVAL`，单队列 `QBUF` 后 `STREAMOFF` + 关闭恢复通过。
- **高负载与网络超时异常现场（#4/#7 相关保护）**：
  - 将 `ge2d_blit_one()` 的 `readl_poll_timeout` 间隔改为 `10 us` 进行 `1080p`
    DMA-BUF 测试时，因高负载与频繁 hrtimer 唤醒且目标机 `CmaFree` 曾跌至 `464 KiB`，
    触发 25 秒解码超时及内核 `NETDEV WATCHDOG: eth0 (meson8b-dwmac): transmit queue 0 timed out`
    链路复位，遂回退保持 `50 us` 轮询并立即停止 `1080p` 高压试验。测试全期亦观察到
    目标机 `tailscaled`（v1.104.5）持续向系统日志刷写崩溃日志并推高负载
    （实机 `load avg ~10.6`），仅在不改动其二进制与服务的前提下清理日志保空间。
- **还原与开放边界**：清理临时 GE2D 模块与测试媒体，恢复在役默认 NEON
  （`meson-vdec.ko` `3b6308f0ce7ecb2fa57a2ebf1f8567dd2d9cfb638d55eb47f47431d79f8fba38`、
  `meson-venc.ko` `e6b1aa08d4c071f1b0507f9303dbca7f8d25bd3e6660a36133a02bba530e9595`、
  `meson8b-runtime.ko` `e88dd31947056dcc416357ac25cfdbd1eb99a43d53d5c4e65a6be3e1b28c1b02`、
  `capture_ge2d=N`、`pool_bytes=0`），`meson8b-vcodec`/`containerd`/`docker` 均
  `active`，四项本地服务返回 HTTP `200`。#14/#32/#7/#31 仍保持开放。

## 11-28 GE2D 旋转混成、格式尾帧与独立 JPEG 实机验证

在工作机源码修改并通过有界实机临时加载验证，生产服务在每次测试后立即按
回退钩子恢复默认 NEON 与原始在役状态（目标机 `/lib/firmware/meson/vdec/meson8b_jpeg.bin`
与 `meson8b-ge2d.ko` 测试后已移除）：

- **#31 GE2D 翻转/旋转与双源混合修复**：
  - 根因与修复：`ge2d_blit_one()` 原对 `SRC_Y` 固定写入 `y + 1`（垂直反向时产生
    行偏移），且 `CMD_CTRL` 开启 `BLEND_OVER` 仅置位 `dst_x_rev`/`dst_y_rev`
    而未同步设置 `src2_x_rev`/`src2_y_rev`；此外 S805 GE2D 硬件 `CMD_CTRL` 仅支持
    `dst_xy_swap` 而无 `src2_xy_swap`。现已区分 `y_rev` 行界、为 `BLEND_OVER` 同步
    `BIT(4)/BIT(3)`，并在 `ge2d_blit()` 中对 `BLEND_OVER` + `90°/270°` 通过缓存的
    `blend_stage`（`ARGB32`）执行两遍旋转后混成，同时补充主机命令/状态回归。
  - 实机临时验证（`meson8b-ge2d.ko`）：`ge2d-alpha-test` 11/11 全通过；
    `ge2d-rot-alpha-check` 7/7 全通过（含 `rot=90 BLEND_CONST ga=160`、
    `rot=180 hf=1 BLEND_OVER ga=200` 与 `rot=270 vf=1 dmabuf=1 BLEND_OVER ga=128`，
    全项 `max_err <= 1, bad=0`）。
- **#8 / #10 / #11 / #16 P2 解码修正与边界定位**：
  - **#8 MPEG-2 drain 静默基线**：将 `drain_work` 静默基准锚定到
    `max(last_irq_jiffies, drain_jiffies) + 100 ms`，补充主机回归。实机
    `m2v-bf-150f` 连跑三轮全部 `EOS frames=150 resolutions=1`，三份逐帧哈希文件
    （各 150 行）字节级完全一致。
  - **#16 H.263+ 720p 与固件错误处理**：`h263p-720p-noslice` 实机 `EOS frames=15
    resolutions=1`，15 帧逐帧 `Y:MAD=0.002–0.010, PSNR=65.5–75.4 dB`；移除或
    破坏 `meson8b_h263.bin` 时分别失败并恢复后重新输出 15 帧（仍保持禁用
    Slice Structured 模式）。
  - **#10 / #11 MPEG-4 工作区修正与微码边界**：将 `codec_mpeg4.c` 中 `MESON8B`
    工作区基址/大小修正为与硬件表对齐的 `0x01f00000` / `2 MiB`。实机测试：
    `m4v-ip-50f` 输出 `48/50`（前 48 帧 `max_Y_MAD=0.030, avg_Y_MAD=0.015`，
    尾 2 帧缺失）；`m4v-bf-testsrc-vflip`（`28/30, max_Y_MAD=1.336`）与
    `m4v-bf-testsrc2-q2`（`28/30, max_Y_MAD=5.244`）均无全零破坏帧；而
    `m4v-bf-testsrc-q2`（`28/30`）I/P 帧 `MAD~0.012`，B 帧仍在行 11 宏块 `(6,11)`
    处终止写入（`my=12..14` 全零），属固件/内容相关限制并保留记录。
- **#30 独立 JPEG（`V4L2_PIX_FMT_JPEG`）+ `PSCALE` + `V4L2_CID_ROTATE`**：
  - 实现 `codec_jpeg.c`、`jpeg-header.h`、`meson8b_jpeg.bin` 提取及 `esparser.c`
    尾字节推动（为 JPEG 负载后追加 `esparser_queue_eos` 填充，解决 VLD 末尾约
    `140 B` 预取窗口滞留导致的相位二 `0x340` 超时），并在暂存回写路径按 S805
    `PSCALE` 32 字节色度跨距及 `swab64` 解包输出 `YU12M`（含 `DMA-BUF` 同步与灰度
    `U/V=0x80` 填充）。
  - 实机 9 组测试全通过（均 `EOS frames=1 resolutions=1`）：
    - `640×480 4:2:0`：`Y MAD=0.013 (PSNR 67.08 dB), U=0.384 (52.26), V=0.339 (52.79)`
    - `640×480 4:2:2`（`21/11/11`）：`Y MAD=0.016 (66.09), U=0.582 (49.90), V=0.451 (49.72)`
    - `640×480 4:4:4`（`11/11/11`）：`Y MAD=0.016 (66.09), U=0.693 (47.65), V=0.619 (46.48)`
    - `640×480 gray`：`Y MAD=0.269 (53.84), U/V MAD=0.000`（全部 `0x80`）
    - `640×480 rot90 / rot270`（`480×640`）：`Y MAD=0.013 (67.08), U=0.384 (52.26), V=0.339 (52.79)`
    - `640×480 rot180`：`Y MAD=0.013 (67.08), U=0.384 (52.26), V=0.339 (52.79)`
    - `1280×720 4:2:0`：`Y MAD=0.010 (68.06), U=0.369 (52.43), V=0.324 (52.99)`
    - `1280×720 -> 640×360` 缩放：`Y MAD=0.287 (46.20), U=0.697 (43.85), V=0.878 (41.05)`
- **工作机与双构建校验**：最终源码同步更新
  [0001-meson8b-runtime-codecs.patch](../patches/0001-meson8b-runtime-codecs.patch)，
  并完成严格 `checkpatch.pl`、`make test` 及 `scripts/build-kernel.sh` 双构建验证；
  实机测试结束后已卸载 `meson8b-ge2d`、清除临时 staged 文件与 `meson8b_jpeg.bin`，
  核对 `meson8b-vcodec`/`containerd`/`docker` 均 `active`、原有五业务容器全部正常。

## 11-28 稳态 DMA-BUF 清理与 HEVC tiles 组合验证

在工作机源码实施优化并通过临时加载有界实机验证（测试后立即卸载临时模块并恢复在役默认 NEON）：

- **#14 / #32 稳态导入 DMA-BUF 零 CPU padding 复用与 GE2D 单次复位**：
  - 实现：`amvdec_frame_pool` 新增 `pad_cleared[32][2]`，仅在 `ge2d_api->convert()` 成功返回后
    记录 `(dbuf, dma, size, width, height)`，并于几何变更、`dbuf`/`dma`/`size` 变更、转换失败及
    `amvdec_pool_capture_stop()` 时清零失效；`ge2d_blit_one_cmd()` 抽取 `do_reset` 参数，使
    半平面 `NV12->NV12` UV 平面及 `BLEND_OVER` `90°/270°` 第二遍复用第一遍空闲状态跳过重复复位。
  - 60 帧 `1080p` H.264 `CAPTURE_DMABUF`（`meson-drm` 哑缓冲）三轮有界 A/B 对照：
    - 基线：`r1` `wall=2842 ms / convert=1822 ms`，`r2` `1813 / 1375 ms`，`r3` `1689 / 1307 ms`；
    - 优化：`r1` `1685 / 1219 ms`，`r2` `1663 / 1238 ms`，`r3` `1617 / 1213 ms`
      （稳态 `convert_ms` 均值 `1341 -> 1225 ms`，`20.42 ms/frame`，当前受 `clk81=159.375 MHz`
      下 GE2D 读写约 6 MiB/帧的内存带宽限制）。
  - 12 帧 `854×480`（`stride=864`）连续输出复用尾部填充零字节校验：`nonzero_padding_bytes=0`。
- **#15 HEVC tiles 多维度实机组合验证（Kvazaar `--slices tiles` 独立条带流）**：
  - `tile-ms-1080p`（`1920×1080`，`2×2` 均匀 tiles、4 独立 slice）：`EOS frames=12`，`bad_frames=0, max_abs_diff=0`；
  - `tile-crop-854×480`（`854×480`，非 CTU/16 倍数裁剪 + `3×2` tiles）：`EOS frames=12`，`bad_frames=0, max_abs_diff=0`；
  - `tile-nonuni-640×384`（`640×384`，`128,448 × 128` 非均匀 `3×2` tiles）：`EOS frames=12`，`bad_frames=0, max_abs_diff=0`；
  - `CAPTURE_BUFFERS=4 CAPTURE_DELAY_MS=20` 回压复用（`854×480`）：`EOS frames=12`，逐帧哈希与无回压完全一致；
  - `tile-switch`（`1280×720 2×2` 8 帧 -> `854×480 3×2` 12 帧）：`EOS frames=20 resolutions=2`，`bad_frames=0, max_abs_diff=0`；
  - 提前取消与重开：`STREAMOFF_AFTER=3` 分别测试 `STREAMOFF_CAPTURE_FIRST=0` 与 `1` 后同节点重开 `tile-nonuni-640×384`（`EOS frames=12`，逐帧哈希完全一致）。
- **收尾与双构建校验**：同步导出 [0001-meson8b-runtime-codecs.patch](../patches/0001-meson8b-runtime-codecs.patch)，
  清理目标机临时目录与覆盖文件并确认在役默认 NEON、5 个业务容器与硬件设备健康。

## 11-28 P1/P2/P3 补齐实机验证与一手源码审计

在 `24ef933` 基础上补充 `VC1_REPEAT_COUNT` 诊断与 `jpegdec_mc` 主机校验后，完成 `5.15.79-meson` 构建、
`154` 项主机回归（`make test`）及目标机临时模块有界验收（测试后均卸载临时 `meson8b-ge2d`、清理覆盖文件并恢复在役默认 NEON 与业务容器）：

- **#8 MPEG-2 B 帧（`m2v-bf-150f` / `m2v-bf-90f`）**：
  - `m2v-bf-150f` 连续 5 轮均交付 `150/150` 帧且逐帧哈希完全一致（`81f0ce9933ae2572a6d3c9720e451c42`），
    对比独立软件参考 `0..149` 全平面：`max_Y_MAD=0.0255`、`min_Y_PSNR=63.92 dB`、`max_U_MAD=0.0442`、`max_V_MAD=0.0479`；
  - `m2v-bf-90f` `90/90`（`max_Y_MAD=0.0255`、`min_Y_PSNR=63.92 dB`、`max_U_MAD=0.0442`、`max_V_MAD=0.0465`）；
  - `CAPTURE_BUFFERS=4 CAPTURE_DELAY_MS=20` 慢消费回压 `150/150`（哈希同上）及 `STREAMOFF_AFTER=10` 两种停流顺序（`0/1`）+ 重开 `150/150`（哈希同上）全通过。
- **#16 H.263**：
  - 定位此前 `h263p` 失败原因：`ffmpeg -c:v h263p` 默认多线程切片触发 H.263 Slice Structured 拒绝（`-EOPNOTSUPP` / `-95`），
    `-threads 1` 生成标准无切片 H.263+；
  - `h263p-1080p-clean.h263`（`1920×1080`、10 帧）`EOS frames=10`（`max_Y_MAD=0.0008`、`min_Y_PSNR=79.34 dB`）；
  - `h263p-720p-clean.h263`（`1280×720`、12 帧）`EOS frames=12`（`max_Y_MAD=0.0019`、`min_Y_PSNR=74.79 dB`），
    `CAPTURE_BUFFERS=4 CAPTURE_DELAY_MS=20` 回压 `12/12` 及 `STREAMOFF_AFTER=4`（`0/1`）+ 重开 `12/12` 通过；
  - 官方配套容器 FFmpeg 7.0.2（`-f h263 -c:v h263_v4l2m2m`）处理 `h263p-720p-clean.h263` 通过。
- **#30 独立 JPEG（`V4L2_PIX_FMT_JPEG`）**：
  - 补充验证 `SOF2` 渐进 JPEG 明确拒绝（`frames=0`），随后同节点运行 `SOF0` `640×480` `1/1`（`Y_MAD=0.0158`、`Y_PSNR=66.16 dB`），
    `STREAMOFF_AFTER=1`（`0/1`）+ 重开 `1/1`，以及 `JPEG -> H.264` `60/60` 通过（`pool_bytes=0`）；
  - 主机 `tests/test_firmware.py` 新增 `jpegdec_mc` 1295 字全部匹配 `firmware/meson/vdec/meson8b_jpeg.bin` 检查。
- **#31 GE2D 纹理混合与队列取消**：
  - `ge2d-copy 512 32 5` 与 `ge2d-cancel-test`（单队列 `QBUF` 后 `STREAMOFF`，`0/1`）通过；
  - `ge2d-alpha-v2` 9 组纹理图案覆盖 `BLEND_COPY`、`BLEND_CONST`、`BLEND_OVER`（逐像素 `ga=255` 及全局 `ga=128/160/200`）、
    `rot=0/90/180/270`、`HFLIP`/`VFLIP` 及 `DMABUF=0/1`，全部 9/9 通过（copy `max_err=0`，其余 8 组 `max_err=1, bad=0`）。
  - 硬件超时复位注入矩阵与生产默认 GE2D 启用仍在 #31 保持开放。
- **#14 / #32 / #7 直接 `vdec(capture_ge2d=1) -> venc` 缩小链路与 CMA 边界**：
  - 确认 `/dev/dri/card0`（`lima`）对 dumb create 返回 `ENOSYS`，`/dev/dri/card1`（`meson-drm`）支持连续 dumb 分配；
    12+ 个 `1080p` dumb 缓冲会耗尽 64 MiB CMA（`cma_alloc failed 765 pages / 3133440 bytes`）；
  - `CAPTURE_BUFFERS=4 SCALE_W=1280 SCALE_H=720` `1080p-60f` `vdec -> venc` 转码：`EOS frames=60 resolutions=1`，
    `wall_ms=6342`，`vdec: converted=60, convert_ns=5.270 s, ge2d_frames=60, pool_bytes=0`，`venc: direct_frames=60, copied_frames=0, copy_ns=0`，`CmaFree=55524 KiB`；
  - 同 `1080p->720p` 独立解码缩小亦通过 `CAPTURE_BUFFERS=4 CAPTURE_DELAY_MS=20` 回压 `60/60` 与 `STREAMOFF_AFTER=10`（`0/1`）+ 重开 `60/60`。
- **#9 / #17 / #10 / #11 / #24 未关闭项最新实机复核**：
  - `VC-1`：`SA00040.vc1` 交付 `6/7` 唯一图像、`SA00050.vc1` 交付 `14/15` 唯一图像，已交付帧逐像素零误差（`Y/U/V_mad=0.0000`），
    新增 `VC1_REPEAT_COUNT` 诊断且明确 V4L2 有状态每缓冲一幅解码图像语义；尾图缺失仍开放。
  - `WMV3`：`320×240` 5 帧 RCV 交付 `3/5`（`0..2` `max_Y_MAD=0.0017`、`min_Y_PSNR=72.24 dB`），官方 FFmpeg 7.0.2 无 `wmv3_v4l2m2m`。
  - `MPEG-4`：`m4v-repro` `88/90`（`max_Y_MAD=0.0449`、`min_Y_PSNR=60.98 dB`）；`m4v-bf-testsrc-q2` `28/30`（`min_Y_PSNR=11.26 dB`，行 11 起宏块写入停止仍在）。
  - `H.264 RC`：`NV12` `-p motion -r 30/1` 下 `640×360 @ 500k` `60/60`（`current_bps=1232701`、`qp=32`、`saturated=57/60`），
    `640×360 @ 1600k` `60/60`（`current_bps=1496926`、`qp=26`、`saturated=0`），`1080p @ 1000k` `30/30`（`current_bps=11414056`、`qp=32`、`saturated=28/30`），均完成软解核对。
- **P3 一手源码/UAPI/FFmpeg 边界审计（#18 / #20 / #21 / #22 / #27 / #28 / #29）**：
  - 核对固定 Hardkernel `amports`、`linux-5.15.79` `videodev2.h` 与官方 FFmpeg 7.0.2：
    `#20`（`B_Slice`/`HENC_B_PICTURE` 仅出现在 `encoder.h`，`encoder.c` 未使用且 `MESON8B` 只选 `mix_dump_mc*`）、
    `#21`（`vh265.c` 将 `LongTerm_Curr/Col/Ref` 与 `HEVC_MPRED_LT_REF` 硬编码为 `0` 并发 `TODO`）、
    `#22`（`encoder.c` 仅发整帧 IRQ 并每帧读取一次 `VLC_TOTAL_BYTES`，无 slice-ready 中断/偏移寄存器）、
    `#18/#27/#28/#29`（`5.15.79` UAPI 缺 `AVS`/`RV30`/`RV40`/`DIV3`，FFmpeg 7.0.2 缺 `wmv3`/`avs`/`rv*`/`div3`/`h264_mvc`/`jpeg` M2M 包装；
    `vreal.c` 需 `rmparser` + RV8 `LMEM_DMA`，`vh264mvc.c` 需 CCPU `CPC_P=0xc00` + 双视图 DPB）。上述均保留研究/未实现边界并开放跟踪。

## 11-28 #15 HEVC tiles 与多 dependent slice 混合收尾验收

在工作机用 JCT-VC `HM` 编译 `TAppEncoder` 生成三组含**`tiles_enabled_flag=1` 与 `dependent_slice_segment_flag=1` 混合**的 Main 8-bit 码流
（全部 12 帧经独立 `ffmpeg` 软解逐帧哈希确认为 `12` 幅唯一图像），并在目标机临时加载 `HEAD` 默认 NEON `meson-vdec.ko`
（SHA256 `6743a295fcef19cca1a3630581c6fef6ac01a6a237dc8dc8e4f203349990dc76`）完成有界实机比对（测试后已卸载并恢复在役服务）：

- **`tile-dslice-nonuni-640x384`**（`640×384`，低延迟 B 帧、非均匀 `2×2` tiles、`60` 独立 + `108` 依赖 slice segment）：`EOS frames=12 resolutions=1`，可见全平面 Y/U/V 与 `ffmpeg` 参考逐帧 SHA256 `12/12` 精确一致；
- **`tile-dslice-crop-854x480`**（`854×480`，非 CTU 对齐 conformance 裁剪 + 均匀 `2×2` tiles、`84` 独立 + `144` 依赖 slice segment）：`EOS frames=12 resolutions=1`，可见全平面逐帧 SHA256 `12/12` 精确一致；
- **`tile-dslice-720p-3x2`**（`1280×720`，非均匀 `3×2` tiles、`132` 独立 + `324` 依赖 slice segment）：`EOS frames=12 resolutions=1`，可见全平面逐帧 SHA256 `12/12` 精确一致；
- **慢消费回压**（`tile-dslice-crop-854x480`，`CAPTURE_BUFFERS=4 CAPTURE_DELAY_MS=20`）：`EOS frames=12`，`12/12` 精确一致；
- **提前取消与重开**（`tile-dslice-nonuni-640x384`，`STREAMOFF_AFTER=3` 分别以 `STREAMOFF_CAPTURE_FIRST=0` 与 `1` 后同节点重开）：两轮均 `EOS frames=12`、`12/12` 精确一致；
- **动态分辨率切换**（`tile-dslice-720p-3x2` -> `tile-dslice-crop-854x480`）：`EOS frames=24 resolutions=2`，两段全平面分别 `12/12` 精确一致，`pool_bytes=0`、`dmesg` 无错误/警告。

## 11-28 LMEM 尾帧交付候选与 P0 现场记录

1. **#9 / #10 / #17 共享 `amvdec_flush_lmem_tail()` 候选（工作机实现 + 目标机临时模块有界实测）**：
   - 在 `vdec/vdec_helpers.c` 提取共享 `amvdec_flush_lmem_tail()`：等待 `MC_STATUS0`（bit 0 清零）与 `MCW_DBLK_WRRSP_CNT`（`& ~BIT(31)`，硬件空闲时 bit 31 常置 `0x80000000`）写回完成，暂停 `MPSR=0` 并通过 `MDB_CTRL=2` / `MDB_ADDR_REG` / `MDB_DATA_REG` 读取 `LMEM[0x52..0x57]`（`pending_kind`、`slot_mask`、`b_slot`、`new_ref`、`old_ref`），按显示顺序交付未释放槽位，并保留本轮已推入缓冲池的 `keep_mask` 在 `LMEM[0x53]` 直至 `pool_work` 回收、清理 `0x52/0x54..0x57` 与 `AV_SCRATCH_8` 后恢复 `MPSR=1`；
   - `codec_mpeg4` 在非 `H263` 会话的 `drain_work` 中调用该辅助函数并将静态 `in_flight` 判定放宽到 `<= 2`（避免固定在 `in_flight == 2` 上空等 3 s），保留 `H263` 既有 `00 00 01 B6` 尾帧行为；`codec_vc1` 将 `eos_sequence` 简化为 `{ 0x00, 0x00, 0x01, 0x0A }` 后走同一套 `amvdec_flush_lmem_tail()`；
   - **临时实机全平面像素比对通过**：`wmv3` `5/5`（`Y:MAD=0.002`、`min_Y_PSNR=72.39 dB`、`U:MAD=0.000`、`V:MAD=0.000`、`0.188 s`）、`wmv3` `CAPTURE_BUFFERS=1` `5/5`（哈希全一致）、`ip-1f` `1/1`（`Y:MAD=0.006`、`Y_PSNR=70.65 dB`）、`ip-50f` `50/50`（`max_Y_MAD=0.009`、`min_Y_PSNR=68.74 dB`）、`mpeg4-ip` `30/30`（`max_Y_MAD=0.029`、`min_Y_PSNR=63.07 dB`）、`mpeg4-b` `30/30`（`max_Y_MAD=0.011`、`min_Y_PSNR=67.65 dB`），以及 `mpeg4-b` `CAPTURE_BUFFERS=1`（`30/30`）、`STREAMOFF_AFTER=3` 两种顺序（`0/1`）+ 重开（`30/30`）逐帧哈希全一致；`h263`（`128×96` `2/2`、`164×100` `3/3`）无回归；
   - **#11 补充定位与实机矩阵比对**：用 `--ref-format nv12` 核对 `testsrc-q2` 确认 I 帧零偏差；对比实验定位该缺陷触发条件为 `vmpeg4_mc_5` B-VOP 内的 `0000` `resync_marker`——`-threads 1`（`ts-q2-1t`，0 个 resync marker）实机 `30/30` 全匹配、0 像素误差（`PSNR >= 66.5 dB`）；`-threads 1 -ps 500`（仅 I/P 含 resync marker、B 帧无）`30/30` 全匹配、0 像素误差（`PSNR >= 66.0 dB`）；`-threads 1 -ps 100`（B 帧亦含 resync marker）I/P 正常、仅 B 帧自 MB `186..196` 后在 band 5..7 退化（`PSNR 25..32 dB`）；多线程 `ts-q2`/`ts-q6` 均 `11/30`、`ts-bf1` `29/30`、`ts-q2-vflip` `30/30`；
   - **#10 `DEC_CMD_STOP -> DEC_CMD_START` 与 drain 时延修复**：实测证实 S805 上 `MDB_DATA_REG` 对 LMEM 只读（写入后回读保持原值），且 `amvdec_pool_picture_done()` 在 `can't match offset`（如 `B11` `0xdc40` 略滞后于 `WP`）时跳过 `atomic_dec(&sess->esparser_queued_bufs)` 会使 `drain_work` 满轮询等待 `6 s`；同时 `V4L2_DEC_CMD_START` 未调用 `vb2_clear_last_buffer_dequeued()` 导致 `pass=1` `poll()` `EPOLLIN` 空转、且 `0xB1` 停滞/未复位 LMEM 会重复发射尾帧。现移除无效 `MDB_DATA_REG` 写操作并恢复 `MDB_CTRL=0`，在 `amvdec_pool_picture_done()` 失配时回退 `amvdec_take_oldest_ts()`，并在 `vdec_decoder_cmd(V4L2_DEC_CMD_START)` 调用 `vb2_clear_last_buffer_dequeued()` 与 `vdec_restart_legacy_decoder()`（仅针对 `MPEG4`/`VC1_ANNEX_G`/`VC1_ANNEX_L`，同步清空回收队列/时间戳与画布并执行 `resume()` 清零 `BUFFERIN/OUT`）。实机复验：`ts-q2-1t`、`ts-q2-ps500` 与 `MPEG-2` drain 耗时由 `~6.1 s` 降至 `0.18–0.21 s`，闭环 GOP `ts-cgop.m4v`（`SPLIT=13` `DEC_CMD_STOP -> START`）`pass=0 LAST frames=13`（`0.156 s`）-> `pass=1 EOS frames=30`（`0.119 s`）`30/30` 逐帧哈希完全一致，`MPEG-2` `30/30`、`H.264` `30/30`、`H.263` `2/2`&`3/3`、`MJPEG` `yuvj420p` `15/15`、`HEVC` `15/15` 无回归；
   - **#14 / #7 客户机缓冲并发扩展**：`tests/res-switch-test.c` 新增 `ENCODE_BUFFERS=1..4` 流水线支持，主机 `test_transcode_client` / `test_capture_client` 全通过；
   - **主机回归与静态检查**：`tests/test_decoder_drain.py` 扩展验证 `V4L2_DEC_CMD_START` 清理 `last_buffer_dequeued` 与重启传统解码器，并保留 `amvdec_flush_lmem_tail` 的 `MCW_DBLK_WRRSP_CNT` bit31/顺序/`MDB_CTRL=0` 同步回归；`vdec/` 变更通过 `checkpatch.pl --strict` 0 错误/0 警告/0 检查。
2. **#34 与 #4 现场记录与恢复进展**：
   - 在前置多缓冲 `vdec->venc` 转码压测后，目标机 `meson8b-vcodec.service` 曾因 `/usr/bin/python3.8` 启动报错 `_PySys_InitCore` 失败；经对比页 516 缓存读取与 `iflag=direct` 磁盘读取发现 2119 B 页缓存瞬时差异（同期伴随大量 CMA 迁移扫描），执行 `echo 1 > /proc/sys/vm/drop_caches` 后缓存恢复与磁盘 `md5` 一致，`meson8b-vcodec.service` 与全部五业务容器恢复正常；
   - 随后目标机经 Tailnet 短暂失联（#4 再现），用户重启设备后恢复在线并保持在役默认 NEON 正常运行；在卸载临时测试模块并恢复生产模块后，本轮完成上述 #10/#11 实机验证；`WVC1`（`SA00040`/`SA00050`）新候选重测仍待样片可用窗口续测。


## 11-28 VC-1 FOURCC 复验与取消矩阵中断

基于 `d657d5a` 加工作区中的 drain/START 修复，在原 `5.15.79-meson`、CMA 64 MiB
上临时加载；候选 `meson-vdec.ko` SHA256
`1d0736bca1974e70325310a48d88060f717d7586162d0b2c2aaf8147e75b702c`，
`meson8b-runtime.ko` SHA256
`6b213613461e76e8dbb442eae8abd599ddb4a55ce824ce3a285fa344e384a4ee`。
客户端 SHA256 `5b63f6305cc7e7bde84ba3169973e4a93144dc33446a2a5330002ef482636231`；
仓库 VC-1 固件 SHA256 `af8166265eccd516d3a6bf43aaa58c2e6bc35e5869634f39d43c1c30555e1976`；
设备日志确认加载 `meson8b_vc1.bin`（16384 B），本轮未独立回读设备固件哈希。

- 上轮命令误将媒体标签 `WVC1` / `WMV3` 当作 V4L2 FOURCC，驱动按标准协商回退到
  `MPG2`；对应零帧结果无效。`res-switch-test` 现检查 `S_FMT(OUTPUT)` 返回格式，
  不一致时在分配缓冲前失败；真实设备亦验证这两个错误标签被拒绝。正确输入为
  `VC1G`（advanced）与 `VC1L`（WMV3/RCV）。
- 工作机用发行版原版 FFmpeg 6.1.1 重新解码同一素材作为 YUV420P 参考。
  `SA00040` / `SA00050` 软件显示图像 15 / 30 幅、连续去重后 7 / 15 幅；硬件
  唯一图像 `7/7`、`15/15` 按序全 Y/U/V 逐像素一致。`SA00040` 的 176 宽请求被
  当前驱动协商为 256 宽画布，比较使用 256 stride 并提取左侧 176 像素，不能算作
  精确 176 宽协商通过。两例总耗时约 8.04 / 7.04 s，尚未定位分段耗时与根因。
- WMV3 `320×240` RCV 为完整 `5/5`，逐帧对应；最大 Y/U/V MAD 为
  `0.002318 / 0 / 0.000104`，最低 Y PSNR `72.24 dB`。基础三例结束后池占用为 0，
  新增内核日志无驱动错误/警告；生产三个模块文件 SHA256 校验通过，
  `meson8b-vcodec` / `containerd` / `docker` 为 active，四项 HTTP 均 200。
- 随后的独立恢复矩阵先返回 WMV3 `CAPTURE_BUFFERS=1 CAPTURE_DELAY_MS=20` 的
  `EOS frames=5`；按脚本下一项是 `STREAMOFF_AFTER=3`（OUTPUT 优先），该阶段未再回传。
  SSH 连接超时，13:18 UTC 主机只读检查仍不可达。**取消/重开矩阵未通过，末次
  生产回退未确认**；不能将基础轮次的恢复结果继承至此。未收到设备现场栈或
  内核日志，不能确定停在哪个内核操作，也不能据此认定 DMA/共享时钟或网络根因。
- 主机 `make test` 157 项及 C ASan/UBSan、文档检查通过，原内核符号、外部/additive
  ARM 构建和 patch/source 一致性通过。原始基础输出已回传并逐文件 SHA256 校验；
  中断轮次的设备侧日志尚未取回。隔行/HD、重复显示时间戳、取消恢复、生产整包
  发布与完整厂商能力追平仍未验收；硬件续测先恢复生产并取证。


用户重启后于 13:36 UTC 完成只读恢复核对：原三个生产模块已加载，安装文件
SHA256 与基础轮次前一致；三个服务为 active、五业务容器运行、四项 HTTP 200，
`pool_bytes=0`。重连初期曾再次超时，后续上述检查全部返回；本轮未装载候选或
重跑取消矩阵。当前 `/sys/fs/pstore` 为空，上一启动的内核 journal 未返回条目；
取回的中断目录仅保留测试前内核信息、dmesg 与生产模块清单，WMV3 单缓冲哈希、
取消日志及回退记录未留存，不能进一步缩小阻塞位置。原件校验后独立归档，
SSH/业务恢复不代表取消路径已修复，#4/#9/#17 验证边界保持开放。


## 11-28 取消路径主机诊断与停机候选

针对 WMV3 取消阶段中断，在 `d657d5a` 加前述工作区修复上，提取真实
`vdec_stop_streaming_locked()`、`vdec_1_stop()`、VC-1 drain 与尾帧辅助函数，
以 pthread 条件变量固定工作线程和停机线程的交错，使用 ASan/UBSan 验证。
这证明下述软件顺序缺陷存在，不等同于重现 S805 整机失联。

- **原现场阶段不可确定**：最后回传的只是单缓冲 `EOS frames=5`；脚本在该行后
  还要检查帧数、比较哈希，随后才进入取消测试，失败又会执行 EXIT 回退。上述
  阶段没有预先回传的边界标记，且新文件未持久保存，因此无法区分哈希检查后的
  回退、首个 STREAMOFF、后续清理等位置。客户端现为提前停止的两次 STREAMOFF
  在 stderr 输出调用前/后的阶段标记；后续报告须实时回传至主机并记录回退阶段，
  不能仅在设备重定向后等待测试结束才 `cat`。
- **异步 drain 越过硬件生命周期**：停机先取消 `pool.work`，VDEC_1 复位、隔离、
  关电和关时钟后才由 codec `stop()` 取消 drain。暂停在 MC 状态读取前的 drain
  可在关时钟后继续执行；修复前模型记录 16 次越界 MMIO、两幅尾图和两次重新
  排入已取消交付工作。候选以独立、可重复调用的 `quiesce` 回调，在停止 IRQ 后
  先等待 drain/watchdog，再等待交付工作、停止回收线程，最后停硬件和释放资源。
  VDEC_1/HEVC 引擎错误清理入口也在复位前调用该回调；六个异步 codec 均接入。
- **尾帧忙超时仍按成功交付**：分别注入 `MC_STATUS0.bit0` 与
  `MCW_DBLK_WRRSP_CNT[30:0]` 持续忙，旧代码只警告，仍读 LMEM、恢复 MPSR 并
  发布尾图。候选返回 `-ETIMEDOUT`，MPEG-4/VC-1 drain 转为会话错误，不发布成功
  EOS；失败路径不再操作 LMEM 或恢复处理器。
- **排除 esparser 假阳性**：初版模型遗漏 V4L2 队列锁，曾得到“释放 VIFIFO 后
  继续提交”的结果；核对匹配 5.15 的 `v4l2_ioctl_get_lock()`、M2M `q_lock` 和
  两队列的 `sess->lock` 后补齐调用约束，该现象消失。正常 STREAMOFF 的提交
  已由队列锁串行化，关闭路径也先取消提交工作，未因此额外增加嵌套锁。
- **另有多线程命令锁缺口，尚未修复**：`VIDIOC_DECODER_CMD` 使用 `core->lock`，
  STREAMOFF 使用 `sess->lock`，两者没有覆盖整个命令的共同生命周期锁。真实 STOP
  函数在 `vdec_wait_inactive()` 处暂停，另一线程按 STREAMOFF 完成状态释放后，
  STOP 仍进入 codec drain（VC-1 随即访问已清空的 `sess->priv`）。主机实验模拟了
  资源释放边界，未在设备触发；原失败客户端是单线程，不能把该问题归为原现场
  的原因。后续须统一命令与停机的锁顺序，避免新增 `sess->lock`/`session_lock`
  反向获取；本轮候选不宣称已覆盖多线程命令取消安全。
- **VC-1 显示事件仍不完整**：重新核对 `SA00040` / `SA00050`，输入为 15 / 30
  个访问单元，其中 8 / 15 个为 `00 00 01 0d f2` 五字节 skipped P-picture。
  软件参考输出 15 / 30 幅，`repeat_pict=0`；FFmpeg 7.0.2 原版
  `ff_vc1_parse_frame_header_adv()` 将 progressive PTYPE 的四个前导 1 识别为
  skipped P-picture，并仍沿正常帧输出路径交付。此前硬件 7 / 15 幅去重图像的
  像素一致只证明唯一内容齐全，不能替代这 15 / 30 个显示事件。不得将遗漏的
  skipped picture 视为单纯 RPTFRM pulldown；缓冲交付、时间戳、槽位引用与
  提交计数语义需另行修复，原始带序列的完整帧数应作为后续验收口径。
- 可复用回归保留两种 STREAMOFF 顺序、正在运行的 drain、队列锁串行化、MC/DBLK
  独立超时与调用者不发布成功 EOS。候选未加载设备，不继承旧模块的像素、取消、
  重开或生产验收。整机失联仍缺现场栈及持久内核日志，#4/#17 根因未关闭。
- 本次只读设备快照中三个服务 active、`pool_bytes=0`，未见新 Oops/panic。另有
  USB bus 2 的 `usbfs -121`，而磁盘在 bus 1，不能直接归为同一存储故障；
  `CmaFree=272 KiB` 仅是即时空闲页数，不能等同于 codec 已占满 CMA，也不能
  据此认定 DMA 破坏。硬件复验应先补独立日志与恢复入口，再安排有界窗口。


该停机候选通过 `make test` 158 项、ASan/UBSan、严格 checkpatch（0 错误/警告/
检查项），以及从干净 5.15.79 树完成原符号、外部/additive ARM 双构建、补丁与
源码一致性校验。完整构建仍有基线显示驱动未使用函数及通用 overlay 的 DTC
警告；未将生成的 overlay 或候选模块部署设备。新的安全关闭行为与上述未修复
问题仍需独立验收，完整厂商能力追平未完成。


## 11-28 完整显示事件与命令停机验收

基于 `d657d5a` 加工作区修复，原 `5.15.79-meson` / S805 / CMA 64 MiB 上临时
加载；最终解码模块 SHA256
`ca52787d52ec446b9242ee07624610c937f52f29060d522bcf99e2169269c727`，
runtime 模块 `e88dd31947056dcc416357ac25cfdbd1eb99a43d53d5c4e65a6be3e1b28c1b02`，
设备实读 VC-1 固件 `af8166265eccd516d3a6bf43aaa58c2e6bc35e5869634f39d43c1c30555e1976`。
诊断客户端 `0e509c41df85a15b475be6c025ffa1539c7f840a7e775f7e52d4e4100da98957`，
并发取消客户端 `67a557aa2124dce5910c4bf3b702956437e29548a43cfc94b234c26f2ba6c3fe`。

- 命令在访问/重启 codec、提交终止符与发起 drain 时持有两队列共享锁；输入
  提交阶段允许工作线程运行，重新取锁后核对流状态及会话代数，旧 STOP 不再
  操作已停机或重新启动的会话。主机覆盖等待期间取消、提交期间取消/重开及
  START 的锁约束，不新增队列锁/硬件 owner 锁的反向获取。
- VC-1 显式 skipped P-picture 保留每个输入的时间戳与标志，使用最近的参考图像；
  按硬件显示顺序交付同槽事件链，全部事件复制结束后才交回固件，取消/重新
  配置会释放剩余事件。VC-1 与 WMV3 自行匹配输入记录，避免通用时间戳队列将
  被跳过的输入当作遗漏图像；drain 等待未完成的独立图像数。
- WMV3 尾帧依据解析出的 B/参考类型与 LMEM 尾状态匹配，而不是盲取最旧输入。
  测试输入按编码顺序提供非单调 PTS，输出按软件参考的显示顺序逐项核对。
  客户端同时修复末尾五字节 VC-1 访问单元被合并的扫描边界，并记录返回 PTS。
- 最终模块三例的正常、`CAPTURE_BUFFERS=1 CAPTURE_DELAY_MS=20`、两种提前
  STREAMOFF 顺序后的重开，共 12 次完整解码、200 幅内容通过：`SA00040` 每次
  `15/15`、`SA00050` 每次 `30/30`，合计 180 幅全 Y/U/V 逐像素一致；WMV3 每次
  `5/5`，20 幅最大 Y/U/V MAD `0.002318 / 0 / 0.000104`。全部返回 PTS 与完整
  软件参考顺序一致，未使用去重图像数替代完整帧数。
- 三例各完成两种 STREAMOFF 顺序的提前取消（每次 3 幅）和两次同 fd 双线程
  STOP/STREAMOFF，共 6 次提前取消、6 次并发取消均成功，随后可正常重开。
  阶段信息实时回传工作机；本轮没有再次失联，新增内核日志无驱动错误。
- 同一最终模块的公共帧池回归：H.264 `50/50`、HEVC `10/10` 全平面精确一致；
  MPEG-2/4 各 `10/10`、MJPEG `3/3`、H.263 `2/2` 与 `3/3` 均逐帧对应，最大
  单平面 MAD 分别不超过 `0.0396 / 0.0339 / 0.0117 / 0.04`，共 88 幅通过。
- 主机 `make test` 158 项、C ASan/UBSan、VC-1 头解析和长 skip/重排/内存回收
  回归通过，原符号与外部/additive ARM 双构建、补丁一致性及严格 checkpatch
  通过。软件参考由发行版原版 FFmpeg 生成；未修改生产 FFmpeg。
- 所有临时测试结束后恢复原生产模块，安装文件逐项 SHA256 与测试前一致，
  三个服务 active、五业务容器运行、四项 HTTP 200、`pool_bytes=0`，boot id 未变。
  原始输出已按设备生成的清单逐文件校验，报告标识 `complete-cancel-vc1`；原件
  校验后保存于工作区外的本地主机归档，非永久公开附件。

上述停机、并发命令、完整 skipped picture 与尾帧 PTS 缺口在此有界范围闭环；
历史整机失联仍无当时现场栈，不能反推唯一根因。候选尚未替换生产整包，
完整 simple/main、隔行/HD、pan-scan、长稳及厂商全部能力仍未验收；176 宽例
仍按协商后的 256 stride 提取可见区域，不计精确 176 宽格式协商通过。


## 11-28 v0.5.0 正式包部署验收

S805 / 原 `5.15.79-meson`，源码 `77b3dbf48ab75f2d73e5648f14f587d7689925b0`。
主分支和标签 CI 通过；安装所用归档与正式发行资产逐字节一致，整个安装清单在
服务重载后再次校验。解码模块与上一节相同；发行 runtime 模块 SHA256 为
`366d80f9b875b6f3f9d7cb339079455cf0b7e31478cd27315ad8702a5024961a`。

安装后再次验证 200 帧 VC-1/WMV3 内容和 PTS、6 次提前取消、6 次并发取消以及
88 帧跨格式回归。安装输出逐字节匹配上一节已核验的内容。包内原版 FFmpeg
H.264 硬解 50/50 帧哈希一致，硬件转码 50/50 帧通过主机软件解码，最低 Y PSNR
42.04 dB；直接 H.264/JPEG 编码分别 12/12、3/3。

热升级前完整备份旧包、unit 和固件 state，并在工作机逐文件校验。升级后原系统
启动文件未改，服务已启用并通过重载，三个服务、五个容器、四项 HTTP 200，
`pool_bytes=0`。启动恢复与实际整包降级仍由 #6 跟踪，历史失联原因仍开放。


## 11-29 COMPOSE 与共享面取消增量

基于 v0.5.0 后 `a70903d` 加工作区候选，在 S805 原 `5.15.79-meson`、CMA64 MiB
上临时加载。解码模块 SHA256
`03db00dba859194a16ec5cca77763c5db6dc922d3058ea8e59e7f639411414f1`，
GE2D `9989439eaa76af4569f6c471b593f6bdbb616b63864a423391a24139e91b034f`。
原始记录标识 `standard-shared-chain`，原件保留在忽略目录并校验归档；没有公开
永久原始附件。候选不替换 v0.5.0 生产包，不更新启动树或默认启用 GE2D。

- 新增标准 S_SELECTION(COMPOSE)：可见区域与 CAPTURE 缓冲布局分离，完整源
  参考几何、缓冲 stride/sizeimage/payload 不变；重新 S_FMT 及源尺寸变化重置。
  主机真实 ioctl 覆盖 GE/LE、越界/分配后/默认 NEON 拒绝、非等比 SAR 与重置；
  真实 GE2D 交付函数覆盖小视图与区域外填充、超时错误及 stride 缓存失效。
- 共享客户端提前取消先停止编码器，再停止解码器，主机交错回归验证两个共享
  编码输入仍在使用时的停机顺序，避免先释放解码面。
- 12 幅 1080p H.264：大缓冲 COMPOSE=720p 的 MMAP、同尺寸 DMA-BUF 与直接
  S_FMT=720p 三次完整交付。36 幅可见 Y/U/V 逐字节相同，PTS 完整一致，区域外
  填充全部清零；不是将大缓冲 stride 偷改为720p布局。
- 共享缩放编码双缓冲下，两种提前取消顺序（各5幅）及随后重开（各12幅）
  通过，重开24幅独立软解/顺序正确，相对硬件缩放参考最低平面 PSNR 41.65 dB。
  编码器累计直接读取33幅，copied_frames/copy_ns 为0；取消期间未完成图片
  不计完整输出。这不证明无 DMA 搬运或端到端零拷贝。
- **独立质量门槛未通过**：该高色度边缘素材对预先设定的 FFmpeg bilinear
  参考，最低 Y/U/V PSNR 为 `41.02 / 29.44 / 29.56 dB`，U/V 低于30 dB门槛。
  原 S_FMT、MMAP COMPOSE 和导入 COMPOSE 全部相同，未修改滤波寄存器，不能
  宣称新路径修复了已有色度采样差异。仅主机首帧的显式采样位置对照可改变
  参考误差，不用于替换原门槛或追认通过；后续须固定色度位置、完整多帧复核。
- 官方未修改 FFmpeg 在恢复生产 NEON 后完成同输入12帧1080p→CPU720p→H.264
  的完整软解计数基线，驱动计数为 decoder12、encoder复制12、直接0；没有
  使用 GE2D。短命令、编码设置与共享客户端不同，不作相对加速或1.3×结论，
  更不替代 OpenList 原命令的60秒媒体/46秒目标及音频/HLS验收。
- 首轮 DMA-BUF 准备误选 Lima card0，创建 dumb buffer 返回 ENOSYS，测试立即
  停止并恢复生产；按驱动身份选择 meson-drm 后完整短矩阵通过。设备号不固定。
  测试后卸载临时四模块与独立 overlay，v0.5.0 安装包校验、三个服务、五业务
  容器、四项 HTTP 200、pool_bytes=0 与 boot id 均核对正常。

#14/#32 仍缺标准应用端到端接入、纹理色度质量和故障/长稳覆盖，#7完整收益
仍未验收。所有构建和软件参考在工作机完成，设备仅承担有界硬件检查。


## 11-29 GE2D 色度分段对齐修复

在 `a70903d` 加上节 COMPOSE 工作区候选上继续诊断。输入仍为同一份12帧
1920×1080 H.264，chroma_location=left，软件参考与SHA256未改，原单平面
最低PSNR >30 dB门槛未放宽。最终GE2D模块SHA256
`2a7fb4c67e329587ee3f9ab725a5d685404c35c47d9401fd18b2c22daac01d88`；
解码模块仍为 `03db00dba859194a16ec5cca77763c5db6dc922d3058ea8e59e7f639411414f1`。
硬件为原S805/5.15.79-meson、CMA64 MiB，独立临时overlay，生产默认不变。

- **机制证据**：独立GE2D软件解码输入与VDEC→GE2D的首帧输出完全相同，
  排除解码器/输入字节序差异。相同U/V条纹的两分量输出相同，排除分量串扰。
  水平384→256/1920→1280的3:2分段长度原为82输出像素，HSC_ADV为123源像素；
  15个连续41色度像素分组精确表现为源采样偏移0/-1交替，无均匀全局位移。
- **修复**：按量化的HSC_STEP求可容纳的最小偶数输出周期，使总源推进为偶数
  整像素。3:2得到80输出/120源推进，保持原缩放步长、滤波系数、源色度格式器
  相位与目的discard配置。GREY/RGB不缩短分段；精确周期无法放入行缓冲的
  比例仍沿用原厂分段与相位累加，不增加近似比例误差。此分数周期路径尚无
  广泛质量验收，不将本修复宣称为所有比例的完备解。
- **完整原门槛复验**：12帧最低Y/U/V PSNR从41.02/29.44/29.56提升到
  **41.02/40.86/35.29 dB**，全部通过。旧/新12帧亮度平面（含padding）逐字节
  相同。MMAP COMPOSE、大缓冲DMA-BUF COMPOSE、S_FMT=720p三条路径36幅可见
  Y/U/V完全相同、区域外填充零、PTS完整；没有平移图片或替换参考来追认通过。
- **真实链与反例回归**：两种共享编码提前取消及重开24帧通过，相对最终GE2D
  可见图像最低平面PSNR41.67 dB；编码器直接33幅、复制/copy_ns为0。新增
  `GE2D_CHROMA_PATTERN=1` 的NV12/NV12M两组各3幅移动条纹，检查所有可见字节和
  时间戳，原缺陷分段被该图案覆盖；复制与2:1对照各2幅通过。独立全宽水平
  条纹的每个像素与精确3:2标量参考零误差。
- **工作机验证与恢复**：真实命令寄存器回归核对YUV使用80/120，GREY仍82/123；
  对合法尺寸组合检查分段不越行缓冲、改变的源推进必为偶数整像素。
  完整主机测试、ASan/UBSan、ARM外部/additive双构建和补丁一致性通过，实验
  相位/目的discard探针仅留忽略报告目录，最终源码和模块不含实验参数。
  每轮恢复v0.5.0完整包SHA256，最终三个服务active、五容器运行、四项HTTP200，
  capture_ge2d=N、pool_bytes=0、boot id未变。原始输出按设备清单校验并在工作区
  外归档，报告标识 `chroma-quality`，无永久公开原件附件。

本轮解决上述3:2高色度边缘素材的既有质量失败；标准应用DMA-BUF接入、其他
分数比例、隔行/旋转的纹理覆盖与完整OpenList/AAC/HLS吞吐目标仍按#14/#32/#7
继续验收。候选未替换生产包，GE2D默认关闭。


## 11-29 分数比例色度网格与滤波验收

延续 `a70903d` 加 COMPOSE/色度候选，固定 S805、原 `5.15.79-meson`、64 MiB CMA。
最终 GE2D 模块 SHA256
`a20812130463dac33347f0558dd2acb58d2534fce507744afc41edd63a2654b1`；
VDEC 模块仍为 `03db00dba859194a16ec5cca77763c5db6dc922d3058ea8e59e7f639411414f1`。
所有候选均临时加载、分阶段实时回传，未替换生产安装包/启动树。输入为固定
3帧 testsrc2 NV12；独立工作机原版 FFmpeg bilinear 参考在硬件验证前生成，
原每帧每平面 PSNR >30 dB 门槛保持不变。报告标识 `fractional-chroma`，原始
失败、全部候选和最终输出清单一并校验归档，非永久公开附件。

- **不再依赖有限相位周期**：4:2:0 源与 NV12/NV21 目的缩放使用串行 Y/UV
  硬件命令，UV在独立采样网格上缩放，关闭色度展开和目的子采样discard，
  保持原缓冲stride与UV地址；无CPU图像复制和额外像素面。两命令同锁、只在
  首条复位，第二条失败按既有路径硬复位并返回ERROR，禁止缓冲提前回收。
- **相位与抗混叠**：按目标像素中心计算初始相位；依据比例和硬件2×预滤波
  生成四抽头三角重建系数，量化至Q7后保持总和128，常量平面不变。UV网格
  仅比2:1多一个边缘样本时直接滤波，避免奇数配对起点错误；较大比例保留
  预滤波并以首样本重复及初相位补偿垂直配对起点。步长以未舍弃的原UV范围
  计算，不能把奇数范围向上取整后改写全图采样比例。
- **纯纵向缺陷**：额外纵向用例发现原路径在水平1:1时未做行缓冲分段，宽图
  发生严重像素错误。现在只要任一轴过滤，就启用水平1:1或缩小及分段，
  保留原有滤波系数和完整图像范围。
- **保留失败与修正过程**：初版原生UV候选失败3组；中心相位及抗混叠修正后
  仍有482×274→240×136不足30 dB。改动SRC_Y末行没有修复，已撤回；一组
  三分支隔离对照证实UV预滤波是误差来源，直接网格滤波恢复U/V63.39/59.48
  dB。全面禁用预滤波又使四分之一用例失败，已撤回，最终按上述网格边界
  选择预滤波。没有删除用例、移动输出、重排帧或替换参考追认通过。
- **22组66幅完整通过**：包括1920→1366/1440/1280/960/640/480、1280→854/480、
  854→640/428/426/320、640→638/426/160、482→240；各组同时缩放纵轴，并含
  纯横/纵缩放、非零偶数crop（其UV起点为奇数样本）、单平面NV12与NV21M。
  输入输出每幅内容/顺序独立核对，所有平面超过30 dB；全矩阵最低Y/U/V为
  **32.91/36.80/31.55 dB**。当前主机穷举覆盖色度尺寸1..960的合法比例算法，
  硬件接受范围仍是现有每轴1–1/4，不声称穷举了每个尺寸的全部纹理。
- **真实解码链复验**：此前12帧1080p H.264→720p固定参考最低Y/U/V为
  41.02/65.90/65.07 dB；MMAP COMPOSE、DMA-BUF COMPOSE和紧布局S_FMT三种路径
  36幅可见字节一致、padding为0、PTS完整。两种提前取消及共享重开24幅通过，
  相对最终缩放参考最低平面PSNR41.72 dB，编码器直接33幅、复制/copy_ns为0。
  两组移动UV条纹各3幅、复制和2:1对照各2幅通过，条纹参考为独立像素中心
  三角重建、所有字节误差不超过3，恒定平面/复制继续精确核对。
- **验证与生产边界**：真实命令回归覆盖Y/UV地址/网格/相位/分段、奇数色度
  范围、纯纵向和第二条命令失败停机；独立浮点模型覆盖生成系数与DC守恒，
  C ASan/UBSan、完整主机测试、严格checkpatch和ARM外部/additive双构建通过。
  最终模块字节与硬件测试一致，实验参数仅在忽略报告目录，不进入正式源码。
  所有轮次后安装包SHA256校验、enabled/active、五容器、四项HTTP200、
  capture_ge2d=N、pool_bytes=0和boot id均核对正常。

色度路径额外使用一次硬件命令，未以短任务/不同现场计数声明吞吐改善；没有
完成OpenList原命令、AAC/HLS及1.3×目标。当前矩阵聚焦逐行YUV缩小，旋转/
混成组合、全部纹理与长稳不从本结果继承；生产GE2D默认仍关闭。


## 11-29 标准应用容量与完整命令增量

基于 `5204e9b` 的工作区候选，S805 / 原 `5.15.79-meson` / CMA64 MiB。
GE2D仍为 `a20812130463dac33347f0558dd2acb58d2534fce507744afc41edd63a2654b1`，
最后编码容量候选为
`3890394afc24e6f1d2f5c7df49508073e12d2be204039b604a3aa832bfcfde97`。
原生产安装包仍为v0.5.0；候选只临时加载，无boot、CMA或父钟变更。

- 官方未修改FFmpeg8.1.3使用OpenList实际参数构造器输出的H.264/AAC/HLS命令。
  2秒三组各60幅，原参数、decoder CAPTURE24/encoder OUTPUT4及另减decoder
  OUTPUT2，全部主机软解、逐帧Y/U/V和音画连续性通过；三组输出相同，最低
  Y/U/V为35.78/42.98/36.96 dB。没有从不同现场的短耗时计算优化倍数。
- 完整输入由工作机固定生成/软解为1800幅1080p30与60秒48kHz立体声AAC；
  直接重封装旧裸流的时间戳异常版本保留为失败。应用原参数在100秒超时，
  驱动仅计1320/1316次解码/编码；保存进程/内核现场后只终止该测试残留的
  FFmpeg，pool归零，三个服务、五容器和四项HTTP200恢复。
- CAPTURE24/decoder OUTPUT2/encoder OUTPUT4完整命令退出0，计数1800/1800，
  墙钟73.657秒，encoder copied1800、copy_ns9.779秒；未达46秒/1.3×门槛。
  全部30个分段随后逐项SHA256回传，工作机独立软解1800幅、原时间线及所有
  平面>30 dB通过，最低Y/U/V为35.11/43.01/36.92 dB；音画首/尾偏差分别
  21.33/10.67 ms。固定997Hz音轨的598个内部100ms窗口均核对，最低信噪比
  32.94 dB、双声道振幅比0.99995；不扩大到任意音轨波形质量。
  请求视频4Mbps而实际含封装约11.05Mbps，既有码控饱和边界仍保留。工具
  内部墙钟72.71秒、CPU44.30秒，容器调用总墙钟73.657秒；无新调频或降质。
- 未修改的Ubuntu GStreamer1.16.3在独立工具目录运行，不安装系统包。原生产
  NEON的硬解→MMAP硬编60幅通过主机软解和全平面质量。GE2D缩放链需显式
  保持BT.709；隐式bt601协商失败保留。旧编码器要求的软件帧padding与GE2D
  最小输出容量不同，DMA-BUF QBUF EINVAL有完整ioctl证据。首次容量候选的
  直交编码60幅质量通过（最低34.33/45.75/36.63 dB），但MMAP首幅U仅5.97 dB，
  该中间版本判失败。最终统一G_FMT和队列分配容量，direct路径继续检查真实
  宏块容量，不能直接读时仍走已有同步复制。
- 完整HEVC/AAC/HLS原队列候选在188次解码/183次编码后停滞，180秒超时；
  编码器报告所有CAPTURE被用户态持有。按固定上游封装源码，默认10秒交错
  缓冲可长期持有硬件压缩包；增加标准 `max_interleave_delta=1` 的12秒对照
  完整输出360幅，最低Y/U/V35.82/43.01/37.01 dB及音画时序通过。该参数在
  应用硬件编码分支设置，软件编码分支保留默认，没有修改FFmpeg源码。
  最终参数的H.264/HEVC完整命令均退出0且计1800/1800，容器调用墙钟分别
  79.631/73.753秒；两组各30个分段已在主机全量软解/验音画，均1800幅及
  固定音轨通过。最低Y/U/V分别35.11/43.01/36.91和35.02/43.01/37.01 dB。
  上述非受控业务负载下的串行短/长测不用于宣称参数优化倍数；1.3×门槛
  均未达到。
- 最后候选163项主机测试、ASan/UBSan、ARM外部/additive、补丁一致性及严格
  checkpatch通过；标准GStreamer DMA-BUF短链已返回60幅、direct60/copied0。
  其后远程连接超时，最后MMAP/官方7.0.2输出与恢复记录当时未取回；独立120秒
  恢复timer已注册，但不以timer存在冒充最终服务确认。此前候选轮次均已核对
  完整包哈希、四项HTTP200与pool0。Tailscale后来显示离线；不能将早先用户
  确认局域网正常继承为最后时刻的生产状态。随后重连回读确认原boot id、
  pool0和三个服务active；journal证实首次恢复因模块占用失败，120秒timer后
  成功恢复。最后MMAP/官方工具复验改为独立systemd任务，正常退出并再次恢复。
  最终GE2D→encoder的DMA-BUF/MMAP各60幅已在主机完整软解及逐平面验证，
  最低34.33/45.75/36.63 dB；官方未改7.0.2的1080p MMAP转码60幅也通过，
  最低35.59/43.49/37.22 dB。DMA-BUF编码direct60、copied0，MMAP仍复制。
  另测NEON decoder导出DMA-BUF到encoder，60幅质量通过，但非连续导出仍
  回退复制，不能宣称decoder到encoder已直接DMA。标准GStreamer AAC/HLS
  的两次短队列预滚动超时保留；音频队列覆盖2秒启动延迟后60幅与音画时序
  通过，不计入OpenList原命令或1.3×结论。HEVC标准GE2D→DMA-BUF编码也
  完成60幅主机验图，最低34.29/45.88/36.64 dB、encoder direct60/copied0。

报告标识 `standard-application`，原始成功/失败媒体、参数、源码与传输中断记录
保留在本地忽略报告并按SHA256在工作区外归档；没有永久公开原件附件。
#14/#32/#7继续开放：标准GE2D链仍有decoder到转换器输入的CPU搬运；完整
1080p吞吐、任意音轨质量和长稳仍未闭环。最终核对原boot id、65个安装文件
完整清单、enabled/active、五容器、四项HTTP200、GE2D关闭与pool0，containerd
重启计数仍为0。官方FFmpeg源码与生产安装包均未替换。


## 11-29 连续 CAPTURE 生命周期主机候选

以 `b1e428b` 为基线的主机增量，仍针对 S805 / `5.15.79-meson` / 原64 MiB CMA。
本轮仅在工作机实现、回归和构建，新模块未上传或运行；不替换生产包。
候选VDEC SHA256为
`41b4b6a20f2f91a9b9d7aa1458ef726e0c1db4b83e69d80347fa991c3c8df766`。

- 显式 `capture_ge2d=1 capture_contiguous=1` 使用标准vb2-dma-contig分配和
  导出MMAP面，GE2D直接写入，跳过共享中转面分配、缓存别名和CPU图片复制。
  未启用GE2D时参数组合返回EINVAL；默认NEON、缓存GE2D MMAP及导入模式
  保留原策略。连续面分配/初始化失败直接返回错误，不切换为分散分配。
- vb2的buffer cleanup失效该index的padding清零缓存，覆盖REQBUFS释放重建、
  DMA-BUF替换/重新映射与prepare失败。真实函数回归逐个检查32个index、
  双平面、重复清理、非法index及OUTPUT不误清理；STREAMOFF继续清空全部缓存。
  固件帧池、GE2D排空和交付锁规则不变；导出面由标准分配器引用计数保活。
- 新增成功路径计数 `ge2d_direct_frames` 和中转面的 `capture_copy_ns`；导入/
  连续MMAP成功直接写入才增加前者，中转同步和memcpy才计后者。真实交付函数
  验证连续模式不分配stage、不复制图片、同几何复用不再CPU清理padding，
  错误路径不增长成功计数，缩放超时保持ERROR返回并失效缓存。测量脚本支持
  新计数并兼容旧模块缺少这些节点，计数不能替代完整像素/帧序验收。
- 内存预算按实际源函数核算：1080p NV12M每幅CAPTURE3 MiB、720p1.40625 MiB；
  24幅1080p本身72 MiB，不含参考池/VIFIFO/编码器，不能复用官方缓存MMAP的
  CAPTURE24设置。COMPOSE不缩小已分配的缓冲；`pool_bytes=0`仅代表固件池/
  stage释放，不能证明用户态不再持有导出面。详细预算见[性能说明](performance.md#连续-mmap-capture-主机候选)。
- 主机164项回归及ASan/UBSan、严格checkpatch、原ARM外部/additive双入口与补丁/
  源码一致性核对；测试只覆盖可离线证明的分配选择、错误处理、地址/stride、
  清理和计数，不将其称为真实DMA缓存一致性、吞吐或最终恢复验收。

此前单独临时加载的连续模式模块为
`e0a720f717b83e5dbf2ec0104e787e13c8412f2c2609b85470a4cea620866df8`，
已有轮询取回的原记录显示H.264/HEVC各60次交付、GE2D60和encoder direct60/
copied0；原始媒体尚未完成独立工作机验图，不计通过。该次测试期间journal
报告损坏，恢复时systemctl段错误、codec节点缺失，业务HTTP曾200，属于部分
恢复；这些时序事实不证明连续分配导致故障，也不等于仅负载过高。

报告标识 `contiguous-capture-host-followup`；主机候选源码/模块、测试和构建
日志按SHA256独立归档，原始设备现场由单独只读轮询继续保存，无永久公开原件
附件。实机硬件测试暂停；完整生产恢复后再用匹配二进制验图、核对导出寿命、
CMA、回压/取消、尺寸切换及默认配置回退。#14/#32/#7与历史可靠性问题保持开放。


## 11-29 生产恢复与加载器 core 取证

S805 / 原5.15.79-meson，生产仍为v0.5.0 / `77b3dbf`、默认NEON。连续CAPTURE
临时模块测试后，恢复期间systemctl段错误、codec节点缺失；Docker连续崩溃
触发systemd限流，containerd累计重启80次后保持运行。完成现场保存后，启动
已校验的原codec与Docker服务，再启动原五业务容器。连续两轮核对原boot id、
65个安装文件、模块哈希、三个服务、五容器、四项业务HTTP200与终端HTTP200，
GE2D关闭、pool0；没有重启系统或安装候选。容器启动时媒体页面曾超时，随后
单独两次和完整健康检查均200，未重启该媒体服务。服务恢复不证明崩溃根因消除。

随后只读取得事发时保留的15,376,384字节ARM ELF32 core，SHA256
`e712bef52b8e03ab55ab4bbc52e23e3a77c931aa38ed24cc34f8c8cb0e406826`。
工作机GDB按转储映射加载同设备的glibc2.31符号：containerd线程在动态加载器
`elf_machine_rel_relative()` / `_dl_relocate_object()`、程序main之前触发
SIGSEGV/SEGV_ACCERR。core记录PC位于加载器文件偏移0x9dc8，故障地址0x400000，
该地址属于只读可执行的ELF头映射。寄存器r2为0；按当前匹配加载器的反汇编，
该写入使用重定位offset0。对应当前containerd文件偏移0x131f88处记录为
`r_offset=0x0254ede0`、`R_ARM_RELATIVE`，不是零。ELF头页与core逐字节相同。
这些证据限定了故障阶段和非法写入对象；故障代码页/重定位表页未包含在core，
反汇编来自当前同构建加载器，不能据此排除当时指令、文件缓存、匿名数据或
其他内存破坏，也不能将异常归因于某个DMA命令或仅CPU负载。RELRO页经加载器
重定位后出现差异属正常现象，不能把其与磁盘的原始差异直接判为损坏。

读取对照采用[compare-file-reads.py](../scripts/compare-file-reads.py)：只读比较
普通读取和O_DIRECT，不清理缓存、不改文件、不重启服务，差异页保存两套原始
字节和哈希；文件更换/修改、短读、直接I/O不支持或证据容量耗尽均报失败。
本次完整检查containerd、dockerd和动态加载器，两种读取均一致；前两者也
匹配历史已保存的文件哈希。当前一致不反证历史未发生差异，不改变#34原结论。
工具通过真实O_DIRECT尾部读取、差异页、变化文件、失败路径及私有独占报告
回归；不依赖第三方库，不把设备压力测试作为诊断步骤。

报告标识 `runtime-forensics`，core、匹配库、寄存器/符号化结果、原始页字节与
读取对照均在忽略报告及工作区外私有SHA256归档，core可能包含运行时敏感数据，
不公开提交。硬件验收继续等待可靠性条件；#4/#34不因文件当前一致或服务已恢复
关闭，不以修补FFmpeg、全局drop_caches或调频代替故障机制。


## 11-29 导出寿命、CMA失败与自动加载恢复主机增量

基于 `1da9fb4`，本轮只在工作机开发/测试，不加载新模块或改动WanOS服务。
连续CAPTURE模块仍为此前主机构建的
`41b4b6a20f2f91a9b9d7aa1458ef726e0c1db4b83e69d80347fa991c3c8df766`，
不继承该模块以外的实机结果，也不把回调测试称为DMA一致性验收。

- 固定Linux5.15.79的真实vb2-dma-contig分配、put、mmap、导出/释放与VMA引用
  函数提升为有来源/哈希的最小fixture。真实函数表明：释放队列所有权后，
  映射和每个导出fd独立保活内存，最后引用才释放一次DMA块/设备引用；两种
  引用归还顺序、CMA不足、wrapper/SG/导出/mmap失败与后续重试均通过。
- 直接执行当前驱动帧池prepare/free函数，在NEON/GE2D两种策略下对初次6槽
  分配的每个失败点、3→6槽扩容、几何更换逐项注入ENOMEM，确认部分槽完整
  清理、pool计数归零且可重试；成功同几何扩容保留原参考和待交付图片。
  ASan/UBSan通过，两个C回归亦按ARMv7静态交叉编译、QEMU执行；删除导出
  引用计数和忽略CMA分配失败的两个反例均被检出。真实硬件DMA/碎片未测试。
- 新增 `runtime-device.py restore-autoload`，先校验原安装包、目标内核/板型、
  unit副本及无drop-in覆盖，再按消费者到供应者卸载临时模块，停止/reset-failed/
  启动已安装服务，最后核对enabled/active、实际模块/设备、GE2D关闭、pool0
  和安装清单未变化。忙卸载、命令失败/超时、启动成功但设备缺失、默认参数
  错误或清单变化均返回失败；不强制卸载、不操作Docker、容器或boot。
- 原临时EXIT流程曾在恢复失败时撤销备用timer，导致无法自动续试。新恢复
  入口不取消外部timer；调用协议明确同一flock串行退出处理和独立回退任务，
  只有codec恢复及原业务检查全部通过后才撤销。相关主机故障回归覆盖每个
  命令阶段、部分卸载及真实状态拒绝；不将它说成已解决systemctl段错误来源。

完整 `make test` 共177项通过；新增8项针对性测试在无Git、无内核checkout和
无本机build/reports的独立源码目录再次通过。新fixture和测试不依赖工作机
生成的报告；原Linux完整源码仅用于本次比对fixture来源，未成为新clone依赖。

报告标识 `recovery-lifetime`，源码、fixture来源、C/ARM故障回归、反例与完整
主机日志在忽略报告及工作区外SHA256归档；无永久公开原始附件。后续先验证
上述恢复入口的独立执行与失败重试，再对小队列连续CAPTURE做逐帧/回压/取消/
导出引用/CMA验收。实际冷启动、整包降级、运行时内存破坏和1.3×目标仍开放。

## 11-29 连续 CAPTURE 与独立恢复验收

在 S805、Linux 5.15.79-meson 上临时加载 `97fcbfa` 解码器
（SHA-256 `ebc47afbad052b528c401171e5540f531c2f8d2f8c1ad4fa023cc73870e5dedc`），
启用 GE2D 与连续 CAPTURE。单 CAPTURE 缓冲、15 ms 用户态持有下，
320×240 H.264 50/50、HEVC 10/10，1080p H.264 和 HEVC 各 12/12；
NV12M 两平面含 padding 的逐帧哈希与软件解码及零填充参考一致。
每次出队用 EXPBUF 映射写入对齐尾部，下一帧重用时归零。导出引用在
STREAMOFF、REQBUFS(0) 和关闭 decoder 后仍可读，释放后可以重开。
两种 STREAMOFF 顺序及重开通过，84 幅对应 84 次直接写入，
中转复制计数无增加，每次关闭后 decoder pool 归零。

独立 systemd 定时任务恢复 v0.5.0，复核安装包、默认 NEON、两个设备、
三个服务、五个容器和五个 HTTP 200。1080p 首次脚本因计时命令不存在在
解码前退出，定时任务恢复后复跑通过。此记录覆盖短片与单缓冲，
长稳、1.3× 吞吐目标及历史运行时破坏来源仍待验证。

## 11-29 EXPBUF 共享转码、旧格式与码控复验

S805 / 5.15.79-meson / CMA 64 MiB，生产 v0.6.0。延用发布的解码与编码模块，
临时启用 GE2D（SHA-256
`a20812130463dac33347f0558dd2acb58d2534fce507744afc41edd63a2654b1`）。
标准 V4L2 客户端用两个 MMAP CAPTURE 缓冲、EXPBUF、编码端两个 DMA-BUF
输入槽和 10 ms 回压测试 1080p→720p。H.264 与 HEVC 输入各 12/12 幅，
解码直写和编码直读均为 12，解码中转复制耗时与编码复制帧数均无增加。
以同源软件 bilinear 缩放参考比较，输出最低 Y/U/V PSNR 分别为
40.12/42.71/41.89 dB 和 40.52/42.56/41.45 dB。

两种 STREAMOFF 顺序均于 3 幅后结束，解码池归零。重开输出完整 12 幅，
与首次编码比对 Y/U 逐字节相同，V 最低 PSNR 为 69.97 dB。压缩码流
`cmp` 退出失败，保留该差异。独立恢复服务恢复默认 NEON 和原业务，
五个 HTTP 端点返回 200。主机 GE2D 命令回归新增 busy 位、写响应计数
及旋转混合两遍的超时注入，验证 reset assert、离线状态和阻止后续命令。
真实硬件卡死复位、长稳与队列容量峰值仍待验收。

默认 NEON 复验：新生成的 320×240 MPEG-4 I/P 50 与 90 VOP 全数交付，
全序列最大全平面帧 MAE 分别低于 0.10 和 0.11。无 resync 的 30 幅 I/P/B
对照最大样本误差为 2。有 resync 的对照也交付 30 幅，18 幅出现至少一个
16 行亮度分区 MAE 大于 2，峰值样本误差 253。历史原始复现样片和
resync 损坏修复仍待闭环。已有 WMV3 样片 5/5，PTS 一致，最大帧 MAE
低于 0.003。

编码器 640×360、30 fps、GOP 30、QP 20–32，三组均独立软解 60/60。
500 kbps 目标下静态与运动全片平均为 159.5 和 1323.0 kbps，运动达到
QP 32 的帧数为 58/60。运动目标 1600 kbps 得 1560.7 kbps，全片无 QP
饱和。VBR 跟踪和严格 CBR 的硬件条件继续按 #24 跟踪。

## 11-29 v0.6.1 动态切换与恢复候选

S805 / Linux 5.15.79-meson / 64 MiB CMA。共享转码以同一解码 fd 输入
1080p → 960×544 → 1080p，输出固定 640×360，两个连续 MMAP CAPTURE
及两个编码输入槽。H.264 与 HEVC 各完整 36 幅，全部 PTS 对应输入，
解码直写和编码直读各 36 次，中转复制和编码输入复制均无增量。
候选输出逐帧对照同源软件双线性缩放，最低单平面 PSNR 分别为
34.37、34.29 dB。前一轮同配置的 `CmaFree` 采样最低 512、564 KiB，
实际低水位可能更低。旧序列 drain 超时、DQBUF 失败或 ERROR 均使
验证客户端退出，避免继续切换后将不完整输出计作成功。

GE2D 初始化复位失败和命令超时均请求硬件保持复位并停止接受命令。
工作机注入复位与忙位错误。实机试验模块在 DMA 排空后注入超时返回，
同一模块的第二次任务失败且无第二次注入，重新加载候选后 3/3 幅
NV12M 缩放通过。真实 DMA 挂起时的停机仍待验证。正式候选 GE2D SHA-256
`2eda0292828e632ba23a10c51cfaad22507aed2cffc0d6bd15047983823794a7`。

旧 MPEG-4 对照用临时固件邮箱诊断复跑，各交付 30 幅。正常及已知
损坏两条流的 28 次常规完成 IRQ 中，固件错误计数均为零，该计数
无法用于识别 B-VOP resync 像素损坏。固件和解码器的行为保持原样。

编码器候选 SHA-256
`b0cb2d980adcb1fb097c03991aa29f1278376e562d522220e4695d77ed34fd2b`。
在 GOP 30 / 500 kbps / 640×360 运动流上，隔离的 IDR 保留 P 帧饱和计时。
70/70 幅独立软解，66 幅饱和，内核仅发出一次 QP 32 持续饱和告警。
低码率可达性、严格 CBR 和长片全链吞吐仍待完成。三次临时试验均恢复
原服务，五个 HTTP 端点通过。

## 11-29 v0.6.2 共享转码与 CMA

S805 / Linux 5.15.79-meson / CMA 64 MiB，使用 v0.6.1 已验收模块。
输入为同一组已校验的 1080p30 H.264、HEVC 运动样片，输出 H.264 640×360。
共享链使用固定 QP 26 / GOP 12，以 `OUTPUT` / 解码 CAPTURE / 编码队列
配置 4/2/2、2/2/2 和 2/1/1 分别测试。每组两条流均交付 300/300 幅，
PTS 与原输入排序后的展示顺序一致，编码直读计数各 300。

短队列 2/1/1 墙钟 8.08 / 8.66 秒，用户态与系统态子进程 CPU 合计
0.50 / 0.55 秒。原版 FFmpeg NEON 解码、CPU 双线性缩放、硬编码
对照墙钟 17.41 / 16.72 秒，子进程 CPU 合计 13.86 / 14.10 秒。
两条路径均采用固定 QP 及 GOP 12。解码和彩色转换的具体路径、队列
和应用进程不同，结果反映这两条完整视频命令。

2/1/1 配置完成 H.264、HEVC 各 1800/1800 幅，PTS 全部匹配，
解码直写与编码直读均为 1800，复制计数均无增量，结束后 `pool_bytes=0`。
墙钟 45.92 / 49.20 秒，分别约 1.31× / 1.22× 实时。这里是视频原生
链路，原版 FFmpeg / OpenList 的 1080p 视频＋AAC/HLS 门槛由 #7 跟踪。
独立 FFmpeg 软件验图在设备空闲时低优先级运行，计时区间外逐帧与
软件双线性参考核对，两个长片最低单平面 PSNR 为 34.09 / 34.08 dB。
HEVC 300 包按编码顺序截断后跨展示边界，先前连续参考的末两帧对照
失败。按输入 PTS 选取对应参考帧后，原输出 300 幅最低为 34.15 dB。

独立 CMA trace 实例完整捕获两次会话的分配和释放。按物理页配对后
峰值为 36.90 / 33.65 MiB，跟踪的分配均已归还。主要项目为压缩输入
2 MiB、VIFIFO 4 MiB、1080p 参考池 21 / 18 MiB、640×360 共享采集面
384 KiB，以及编码参考、staging、工作区与压缩输出。全局
`CmaFree` 最低采样 40 / 0 KiB，试验同时有正常业务与临时扫描容器，
不能从此数据推导分配失败门槛。扫描容器结束后一度触发恢复检查重试，
随后默认 NEON、原五个容器及五个 HTTP 端点已复核。

## 11-29 解码器启动失败与同一会话重试

固定内核的 vb2 在启动失败后将本次失败队列的缓冲重新交给驱动。
回归在旧实现复现 OUTPUT 分配失败时也丢失已启动 CAPTURE 队列的缓冲。
修复仅归还本次失败队列的缓冲，并保留对侧队列的流送状态。

WanOS 原 5.15.79-meson、默认 NEON。临时诊断模块在第一次 OUTPUT
启动时模拟 VIFIFO 分配返回 ENOMEM。已排队的 CAPTURE 保持流送，同一
fd 直接重试 OUTPUT 后 MPEG-4 输出 30/30 帧，与在役模块基准逐帧哈希
一致。未注入的正式候选同样通过 30/30 帧，池归零。独立回退任务恢复
v0.6.2 后，五个持久容器和五项 HTTP 检查通过。实机注入覆盖驱动失败
路径，真实 CMA 耗尽和碎片压力验收仍在 #14。

## 11-29 CMA 部分分配回收与动态切换复验

在同一台设备临时启用 v0.6.2 的 GE2D 连续 CAPTURE。H.264 320×240
用 `VIDIOC_CREATE_BUFS` 请求正常的亮度平面和 65 MiB 的色度平面，
第二次分配返回 ENOMEM。CMA trace 记录首平面 32 页（128 KiB）释放，
随后同一 fd 按正常尺寸分配并复用同一段物理页。重试输出 50/50 帧，
逐帧哈希与无失败基准一致，解码池归零。此试验验证部分分配回收与
重试，持续负载下的 CMA 碎片仍待验证。

同一构建运行 H.264 和 HEVC 共享转码，输入按
1920×1080 → 960×544 → 1920×1080 切换，每段 120 帧，输出固定
640×360，队列配置为 2/1/1。两条流各 360/360 帧，PTS 匹配，
GE2D 直写和编码器直读均为 360，复制计数无增量，解码池归零。
工作机独立软件解码并与双线性参考逐帧核对，最低单平面 PSNR
分别为 34.27 和 34.38 dB。两次试验结束后均恢复默认 NEON 并确认
五个持久容器和五项 HTTP 检查通过。

## 11-29 GE2D 离线队列与重载恢复

独立 GE2D 的命令错误将设备置为离线。驱动在等待栅栏前检查离线状态，
提交命令前仍在硬件锁内复核。失败时两侧队列均以错误状态归还，CAPTURE
各平面有效长度为零。主机回归覆盖离线时跳过两侧共四个 DMA-BUF 栅栏、
缺少配对 OUTPUT 时清零 CAPTURE，以及在线时等待栅栏再提交。

WanOS 在命令排空之后只注入一次 `ETIMEDOUT`。MMAP 和导入 DMA-BUF
各提交三组 320×240→160×120 NV12M，六组的 OUTPUT 和 CAPTURE 均
带错误标志，CAPTURE 两个平面的有效长度均为零且时间戳匹配。卸载测试
模块并加载正式候选后，GREY、NV12、NV12M 的原尺寸纹理复制和
DMA-BUF 2:1 缩放共 18/18 帧通过像素与时间戳检查。

结束后恢复 v0.6.3，确认默认 NEON、解码池归零，原五个持久容器和五项
HTTP 检查通过。设备验证覆盖 DMA 已排空时的错误隔离与重载恢复，
真实总线或 DMA 停滞仍待外部恢复手段齐备后验证。

## 11-29 解码缩放异常交付与同一文件描述符恢复

在 v0.6.3 解码器上临时加载 GE2D 候选。H.264 320×240 输入缩放至
192×128，CAPTURE 为连续 MMAP 并经 EXPBUF 导出。首条缩放命令在
DMA 排空后注入一次超时，随后 11 条转换因 GE2D 离线被拒绝。
12 个 CAPTURE 缓冲均带错误标志、两平面长度为零，序号与原 PTS 匹配。
客户端收到 LAST，出队后收到 EOS，关闭后解码帧池归零。

重载正式 GE2D 候选后，连续 MMAP 直写与缓存 MMAP 中转各交付
12/12 帧，PTS 和像素数据一致。工作机使用独立双线性参考，最低
Y/U/V PSNR 为 33.68/59.90/57.29 dB。两种缓冲配置分别验证
OUTPUT 先停和 CAPTURE 先停。每组在单采集缓冲回压下交付三帧后
停止，帧池立即归零，释放队列后在同一文件描述符重新协商并启动。
四组各交付 12/12 帧，像素和 PTS 与无取消基准一致，LAST/EOS 正常。
恢复 v0.6.3 后，默认 NEON、解码池、原五个持久容器和五项 HTTP 均复核通过。

## 11-29 OpenList 自动构建与 WanOS 验收

[onecloud-v4.2.10-1](https://github.com/YoungSx/OpenList/releases/tag/onecloud-v4.2.10-1)
从固定的后端 `e5268237` 和前端 `1b8dac51` 构建 ARMv7 镜像及 worker，
附源码、许可证和校验和。CI 固定 Go 1.27.3、Node 24.14.1、pnpm 11.28.11
及官方底座摘要。镜像的 FFmpeg 8.1.3 与 ffprobe 和底座逐字节一致。
镜像归档 SHA-256 为 `0677f87e4597e690c79451ea688e2e79530693b8028bb1391001d7281e335af0`。

OpenList 为每个独立 MPEG-TS 分块明确连续计数重置，并统一视频时间戳原点。
播放错误只传达公开状态，原始编码错误保留在服务端。HLS 回归验证六个分片、
末片 1.28 秒、282 幅连续视频帧、缓存回读、取消与重开。Chromium 验证
播放、前后跳转及切换下一视频后的播放器替换。

同一镜像在 WanOS 的独立容器用在役 v0.6.4 完成 320×180 H.264→H.264/AAC/HLS。
硬解计数增加 288，硬编输入增加 282，解码池归零。工作机独立软解 282/282
幅并与输入逐帧核对，Y/U/V 最低 PSNR 为 41.90/38.83/38.92 dB。
两个分块边界 AAC DTS 均仍有约 10.7 ms 回退，由 #13 跟踪。
20:48 UTC 完成生产切换和业务复查，原镜像、配置和数据备份已核验。

## 11-30 OpenList AAC 分块时序与硬件取消

[onecloud-v4.2.10-2](https://github.com/YoungSx/OpenList/releases/tag/onecloud-v4.2.10-2)
移除独立 AAC 编码的后续分块中 DTS 为负的预滚包，保留首块预滚。
镜像归档 SHA-256 为
`bb62652132bcbe0177d47d215bb8fca771172f56790cd5d897b8402f73d98184`。
原版 FFmpeg 8.1.3 和 ffprobe 与上一版逐字节一致。

标签 CI 通过软件 HLS 六片、短尾、缓存回读、取消与重开，以及
Chromium 播放、前后跳转和播放器替换。后端回归覆盖失败、超时、
错误脱敏和旧进程退出前保持设备占用。

WanOS 隔离实例使用在役 v0.6.10 硬解硬编 320×180 样片，
完成六片、282/282 幅和 531 个 AAC 包，DTS 全程递增。独立软解
最低 Y/U/V PSNR 为 41.73/39.02/38.94 dB。取消时确认一个 FFmpeg
进程持有硬件，2.47 秒后进程退出、帧池归零，重新发起播放后首片
正常返回。生产切换后五项 HTTP 检查通过，旧镜像和备份已核验。
见 [#13](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/13)。

## 11-29 MPEG-4 图像与时间戳匹配

按 S805 厂商实现，MPEG-4 固件偏移用于 I/P 帧。驱动解析输入 VOP 类型，
并根据固件的图像完成通知和尾帧类型选取时间戳。B 帧完成时使用队列中
最早的 B 帧记录。图像完成时移除已匹配的时间戳记录。

v0.6.4 上，30 帧 B-VOP 流的像素顺序正确，第 3、4 帧和最后两帧的
PTS 分别互换。在 WanOS 临时加载 ARM 候选，解码模块 SHA-256 为
`ef36697e62d313b8afe40eff0d2361a05d5ddf26f8abc0cab4674706b93ba9a6`。
以单 CAPTURE 缓冲分别解码 90 帧与 50 帧的 I/P 流、30 帧的 B-VOP 流，
共 170 帧的 PTS 与展示顺序一致，LAST 后均收到 EOS，NV12 输出与
v0.6.4 像素记录逐字节匹配。以独立软解为参考，三组的最低单平面
PSNR 依次为 57.05、57.43、65.47 dB。官方 FFmpeg 7.0.2 H.264 硬解
50/50 帧哈希匹配，解码池归零，试验完成后恢复 v0.6.4 并复查五项 HTTP。

本次 90 帧 I/P 流是构造的覆盖样片。早期复现中有单独散列记录的
90 帧原件仍待找回。见 [#10](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/10)。

## 11-29 WMV3 Annex L 内容复验

在役 v0.6.4（`5e83ba1`）用一个 CAPTURE 缓冲解码四组公开样片，
均收到 LAST 和 EOS。工作机使用原版 FFmpeg 解码 Annex L 参考，
按解码器原始帧序比较三个可见平面。

| 样片 | 尺寸 | 输出帧数 | 最低 Y/U/V PSNR |
| --- | --- | ---: | --- |
| `sample-wmv9-simple-SP@ML.wmv` Simple | 352×288 | 24/24 | 4.30/6.07/6.06 dB |
| `sample-wmv9-main-MP@LL.wmv` Main | 352×288 | 24/24 | 4.31/6.07/6.06 dB |
| `sb-main-q60.avi` Main | 640×480 | 10/10 | 三平面逐字节一致 |
| `bloodyback.wmv` Main，含 B 帧 | 320×240 | 24/24 | 29.58/55.27/56.18 dB |

两组 352×288 样片的首帧亮度一致，部分后续帧亮度接近零。在 v0.6.5
源码上临时把 Annex L 内部参考面宽度对齐到 64 字节，保持 CAPTURE
几何和步幅。四组输出的像素及 PTS 与基线逐字节一致，352×288
仍失败。试验后恢复 v0.6.5，解码池归零，五项 HTTP 检查通过。
见 [#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17) 和
[样片来源](https://samples.ffmpeg.org/V-codecs/WMV9/)。

同属早期 WMV3 语法的 `niceday.wmv` 在 v0.6.5 上输出 16/16 幅。
320×240 首帧亮度与软解一致，后续帧最低亮度 PSNR 为 7.39 dB。
这三条损坏流的序列头均为 `RES_RTM_FLAG=0`，启用了可变大小变换。
FFmpeg 7.0.2 根据该标志选择预测块解析规则，单独翻转序列标志会让
软件解码报告读位越界。当前证据把差异缩小到早期语法，固件内的
具体解析路径仍待确认。正式版语法的 `bloodyback.wmv` 用编码顺序
PTS sidecar 验证 24/24 时间戳按展示顺序交付。

## 11-29 VC-1 Advanced 隔行与场序

驱动按 Annex G 的 FCM 区分逐行、帧隔行和场隔行编码。解析 PTYPE
或 FPTYPE，保留跳过帧的显示语义，并将头部场序保留到 CAPTURE，
包括通过 LMEM 交付的尾帧。

S805 / Linux 5.15.79-meson 单 CAPTURE 缓冲实机验收。ARM 候选
`meson-vdec.ko` SHA-256 为
`aea82ab4943b629b9fee834416d5485bd86802035e37f9873042db7904bf4434`。
四组 [FFmpeg FATE 样片](https://fate-suite.ffmpeg.org/vc1/) 共 103/103 帧，
全 Y/U/V 与独立软件解码逐像素一致，逐帧 PTS 与场序均对齐。

| 样片 | 格式 | 帧数 |
| --- | --- | ---: |
| `SA00050.vc1` | 320×240 逐行 | 30/30 |
| `SA10091.vc1` | 720×480 逐行 | 30/30 |
| `SA10143.vc1` | 720×480 隔行 | 30/30 |
| `ilaced_twomv.vc1` | 1920×1080 隔行 | 13/13 |

四组均收到 LAST/EOS，池归零。试验后恢复 v0.6.5，五项 HTTP
检查通过。下场优先由主机解析和交付回归覆盖。见
[#9](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/9)。

## 11-29 VC-1 Advanced 176×144 协商

Annex G 的宽度下限为 176，帧尺寸枚举和格式协商使用同一值。
S805 / Linux 5.15.79-meson 单 CAPTURE 缓冲复验 `SA00040.vc1`。
OUTPUT 和 CAPTURE 原样协商为 176×144，输出 15/15 个显示事件，
其中 7 幅唯一图像。全 Y/U/V 与软解逐像素一致，收到 LAST/EOS，
退出后帧池归零。最终 ARM 模块 SHA-256 为
`05476fed41a073a004805c234b06dea6a37e5600307231e229897e9cb8d17692`，
其输出像素与时间戳散列同试验模块一致。

部署 v0.6.7 后，对 `SA00040.vc1` 和 `SA00050.vc1` 分别核对 15/15
和 30/30 个显示事件及 7 和 15 幅唯一图像，逐帧像素散列、PTS 和场序
均与参考一致，两组收到 LAST/EOS。此前 v0.6.6 部署后的 1080i
13/13 帧复验亦通过。

## 11-29 MPEG-4 B-VOP 与 CAPTURE 队列深度

用在役 v0.6.7（`66c1ceb`，解码模块 SHA-256
`05476fed41a073a004805c234b06dea6a37e5600307231e229897e9cb8d17692`）
在 S805 / Linux 5.15.79-meson 复验两条 320×240、30 VOP 流。

| 样片 | 输入 SHA-256 | 16 行亮度分区 MAE 大于 2 |
| --- | --- | ---: |
| `b-resync.m4v` | `f78556fab81b6b302a6d9e1391670ce9edc7b07a2b465199ad5cada7c93603c5` | 17 幅 B 帧 |
| `b-no-resync.m4v` | `70c852daba8cffd654cdd07dd1829b0ee15c8a7f63896d841c6a5b46773a2504` | 0 幅 |

两条流分别以 1 和 4 个 CAPTURE 缓冲各跑一次。四次均交付 30/30，
按软件展示顺序核对 PTS，通过 LAST/EOS，帧池归零。每条流的两次
可见像素逐字节一致。与独立软解比较，带 resync 流最大亮度分区 MAE
为 126，最大样本误差为 253。无 resync 对照最大样本误差为 2。
五项 HTTP 检查通过。像素缺陷继续由
[#11](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/11) 跟踪。

后续在同一板上用临时 ARM 模块把 ESPARSER 最小负载填充从 4 KiB
提高到 8 KiB，保留 512 字节搜索窗口。两条原始码流分别用一个
CAPTURE 缓冲交付 30/30 帧并收到 LAST/EOS。两条流的 NV12 和 PTS
均与对应的 4 KiB 基线散列一致，带 resync 的 17 幅损坏图像原样复现。
试验后恢复 v0.6.7，解码帧池归零，五项 HTTP 检查通过。

## 11-30 编码目标切换与码率窗口

S805 / Linux 5.15.79-meson，v0.6.7 与 ARM 编码候选对照。候选
`meson-venc.ko` SHA-256 为
`dd41a3f4153f4f60645e23de89ee887db3af7ccaee86dffc5c0f53e5dc8bab3b`。
640×360 NV12、QP 20–32。运动流为 30000/1001 fps、GOP 90，第
0/30/60 帧目标依次为 4/0.5/4 Mbps（零起始帧号）。候选从收到新目标
后的第一幅重新计算 QP。降码率首幅从 17753 降至 7090 字节，随后
30 幅总码量从 161253 降至 147623 字节，仍高于 500 kbps 目标。

30 fps 固定目标场景流的测量窗口从约 1.033 秒修正为 1 秒，
30000/1001 fps 的 30 帧窗口精确计为 1.001 秒。四组各 90/90 帧，
PTS 和 LAST/EOS 通过，工作机原版 FFmpeg 完整软解。候选运动流
最低 Y/U/V PSNR 为 36.45/44.83/36.83 dB，固定目标流为
30.29/43.94/33.49 dB。试验结束后恢复 v0.6.7，五项 HTTP 检查通过。
复杂运动低码率和严格 CBR 仍由
[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24) 跟踪。

正式部署 v0.6.8 后，重跑 90 帧运动流，降目标后的首幅码量为
7094 字节，窗口为 1.001 秒，工作机独立软解 90/90 帧通过。

## 11-30 MPEG-4 B-VOP 视频包与坏区位置

复用 [CAPTURE 队列深度试验](#11-29-mpeg-4-b-vop-与-capture-队列深度)
中的 `b-resync.m4v` 和 v0.6.7 实机输出。
在工作机用 FFmpeg 7.0.2 的临时诊断构建记录成功读出的
`video_packet_header` 宏块号，按 VOP 时间对齐原版 FFmpeg
软解参考及硬件输出。像素比较以每个 16×16 亮度宏块的 MAE 大于
2 为阈值。此前按全宽 16 行分区判定为 17 帧，这次按宏块检出
19 帧，全部为 B 帧。

这 19 帧的首个坏宏块位于首个 resync 包头指定的宏块处或其后
1–4 个宏块，之前的宏块均在容差内。该样片的全部 19 个 B 帧
都包含包头，前缀均为 17 个零位；首个包头覆盖宏块 233–252。
诊断构建只添加包头日志，像素参考继续由原版 FFmpeg 生成。
后续可从固件处理首个 B-VOP 视频包头后的解码路径入手。
见 [#11](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/11)。

## 11-30 MPEG-4 B-VOP 运动矢量码长对照

在役 v0.6.8（`8070e19`）的 S805 / Linux 5.15.79-meson 实机对照。
解码模块 SHA-256 为
`05476fed41a073a004805c234b06dea6a37e5600307231e229897e9cb8d17692`。
工作机用同一段 `testsrc` 生成 320×240、25 fps 的 30 帧输入，
以 FFmpeg 7.0.2 的临时诊断编码器固定 B 帧的前向和后向运动矢量码长，
设置 `-threads 1 -q:v 2 -bf 2 -g 12 -ps 100`。标准样片各用原版
FFmpeg 生成逐帧参考。实机使用一个 CAPTURE 缓冲，以 16×16 亮度
宏块 MAE 大于 2 判定像素异常。

| 前向 / 后向码长 | 首个视频包标记的前导零位 | 有异常宏块的帧 |
| --- | ---: | ---: |
| 1 / 1 | 17 | 19 |
| 1 / 2 | 17 | 19 |
| 2 / 1 | 17 | 0 |
| 2 / 2 | 17 | 0 |
| 3 / 3 | 18 | 0 |

码长对照显示异常随前向码长为 1 复现。同一编码参数的单独诊断样片
将前向码长为 1 的 B 帧包标记缩短一位，实机输出对比对应合规流的
软解，最低 Y/U/V PSNR 为 65.47/67.44/67.44 dB。该诊断码流仅用于
检验固件计算包标记长度的行为。六组各 30/30，PTS 和 LAST/EOS
通过，帧池归零，五项 HTTP 通过。标准样片的固件修复仍由
[#11](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/11) 跟踪。

### 临时微码试验

固定的 `vmpeg4_mc_5` 微码在读出运动矢量码长后写入
`RESYNC_MARKER_LENGTH`。跳转后原样执行写入的对照交付 30/30 帧。
调整写入的一版在 1/1 和 1/2 两组均恢复正常像素，最低亮度 PSNR
为 65.47 dB。2/1 组从首帧起出现回归，移到首个会话后还出现零帧
退出。保留 I 帧原入口的候选以 3/30 帧结束。对照使用相同会话顺序
重跑原固件，八组均交付 30/30，2/1 三次输出均与原通过哈希一致。

试验使用独立固件文件，结束后均恢复在役 v0.6.8。候选仍需通过
2/1 像素回归和会话重启验收。样片及试验原件已校验归档。

两组后续试验沿用上述 320×240 标准样片、队列深度和 S805 / Linux
5.15.79-meson，临时解码模块 SHA-256 为
`cbaa7196c493d035a7541b317c9f02e4820db1b9e53caed04a6ec3d3218109ec`。
恢复包标记写入后的原版清零指令，2/1 对照仍在 28/30 帧收到 EOS，
首幅 I 帧即有像素异常。把修改移到 B-VOP 独有的路径后，2/1 交付
30/30 且 PTS、LAST/EOS 通过，按原版 FFmpeg 软解参考检出 4 幅坏帧，
从首个 B 帧开始。1/1 交付 29/30，其中 18 幅亮度块超差。
两组试验均恢复 v0.6.8，帧池归零，五项 HTTP 检查通过。

验图工具的 `--max-luma-block-mad 2` 已用正式固件样片验证。1/2 的
19 幅坏帧全部检出，2/1 的 30 幅均通过。原件已校验归档。

## 11-30 MPEG-4 B-VOP 视频包标记修正

S805 / Linux 5.15.79-meson，在役基线为 v0.6.8（`8070e19`）。
临时模块 SHA-256 为
`237571595dc00bf8c6cb69070f00908171f6afee39e626caa783332ec4a29f06`。
候选 `meson8b_mpeg4.bin` SHA-256 为
`41e617877633cce8b444521e7377890de1ce978b8894d9c3ab4223063d19cf1a`。

保留原标记值但改变 B-VOP 路径寄存器访问顺序的对照仍少帧。
保留访问顺序后，2/1 交付 30/30，像素与原固件逐字节一致。
修正版仅在 B-VOP 使用前后向码长与 2 的最大值。过长的有符号
条件跳转曾使 2/7 在 2/30 时结束，修正版逐段使用短跳转，主机
检查全部 49 种合法组合。

320×240 标准样片的前后向码长为 1/1、1/2、1/3、2/1、2/2、2/3、
2/7、3/1、3/3、4/5、5/6、6/4、7/2。13 组各 30/30，PTS、
LAST/EOS 和原版 FFmpeg 逐帧像素比较通过，最大可见亮度块 MAD ≤ 2。
使用单 CAPTURE 缓冲重开 1/1 和 2/1 会话，以及 320×240 无包标记、
352×288 水平翻转、256×192 `testsrc2` 样片，均通过完整帧数、PTS
和像素检查。包括重开在内，候选共通过 600 帧完整验收。
256×192 全 I 帧对照（输入 SHA-256
`00b47929f0f91901e06f31021d3aed0206fb4d9a114934fcdc13c44cbf86487b`）
在两版固件上均交付 29/30，PTS 和硬件输出逐字节相同，最后交付
的缓冲实际含第 30 幅像素和第 29 幅 PTS，尾帧问题继续由
[#10](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/10) 跟踪。
各次试验后恢复 v0.6.8，帧池归零，五项 HTTP 检查通过。

v0.6.9 正式包部署后，四次会话共 120/120 帧通过。用原版 FFmpeg
6.1.1 生成的单线程 q5 和四线程 q2 样片各通过 30/30、PTS、
LAST/EOS 与像素比对。见 [#11](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/11)。

## 11-30 MPEG-4 全 I 帧的待交付参考槽

S805 / Linux 5.15.79-meson，以 v0.6.8 的 `vmpeg4_mc_5` 为固件基线。
两条 256×192、30 幅 I-VOP 的输入分别启用和关闭视频包标记，均在
最后一个缓冲交付第 30 幅像素和第 29 幅 PTS。EOS 时 LMEM 状态为 1，
新旧参考槽都在固件占用掩码中。驱动现在按先旧后新的顺序交付，
要求两个槽有效、不同且仍由固件占用。

正式候选模块 SHA-256 为
`fc7c1d88240aaa624419750508327ee85fdce712abaae7ea51d119a016bb05e7`。
使用单 CAPTURE 缓冲，两个全 I 样片各 30/30，短流 1/1、2/2，
I/P 流 50/50、90/90，无包标记 B 流 30/30。233 帧的 PTS、LAST/EOS、
原版 FFmpeg 全平面与 16×16 亮度块比对通过。重开全 I 流再交付
30/30。VC-1 Advanced `SA00040` 和 `SA00050` 的 15/30 个显示事件
与此前像素散列、场序和 PTS 一致。试验后恢复 v0.6.8 并复查帧池
与五项 HTTP。历史 90 VOP 原件仍待找回。见
[#10](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/10)。

同一候选与 v0.6.9 固件交叉复验，256×192 全 I 流前后两次及
320×240 的 1/1、2/7 带标记 B 流共 120/120 帧通过 PTS、LAST/EOS
和像素比对。两次全 I 流输出逐字节一致。回退到 v0.6.9 后五项
HTTP 检查通过，帧池归零。

v0.6.10 正式包复验四次会话，共交付 120/120 帧。256×192 全 I 流
在重启 codec 服务前后分别输出 30/30，输出逐字节一致。320×240
两组带标记的 B 帧流各 30/30，像素、PTS、LAST/EOS 通过。原版
FFmpeg 7.0.2 硬解和硬转码各 50/50，五项 HTTP 检查通过。

## 11-30 WMV3 早期预测块语法对照

在工作机以 FFmpeg 7.0.2 的临时日志构建定位仅早期语法读取的子块
模式。三条 11-29 的早期样片首个预测帧均触发该分支。按从零计数的
宏块坐标，`niceday` 首次读取位于 (7, 4)，实机首个超差亮度块
在 (8, 4)。另外两条流首次读取均在 (1, 0)，实机首个超差块
分别在 (0, 0) 和 (4, 0)。正式版语法的 640×480 对照未进入该分支。
像素参考由原版 FFmpeg 生成。

S805 / Linux 5.15.79-meson，以 v0.6.10 为基线，临时模块
SHA-256 为 `3cd289734f05960b9e4b5e23e43d3fb7606f2628f07f24135b11968727e53849`。
单 CAPTURE 缓冲下，正式版 640×480、早期 `niceday` 和早期 Main
各交付 10/10、16/16、24/24，并收到 LAST/EOS。输出像素和 PTS
与 11-29 基线逐字节一致。44 次固件完成中断的错误计数均为 0。
寄存器在中断时采样，固件可能已读入后续图像。试验后恢复
v0.6.10，帧池归零，五项 HTTP 检查通过。见
[#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17)。

在 WMV3 序列头出口增加一条观测写入后，正式版 640×480 流记录
`RES_RTM_FLAG=1`，两条早期流记录为 0。三组帧数、PTS 和像素
均与原版微码一致。原版在后续基本块中覆盖读取该位的寄存器，
未把值保存在序列状态中。固定厂商树的 M6、M6TV 和 M6TVD 微码
使用相同出口，M8M2 引用 M8 微码。

工作机分别切换原版 FFmpeg 的两条早期语法规则。只切换四运动
矢量预测位置时，三条早期样片与原软解逐字节一致。跳过早期
子块模式读取则三条均从首个预测帧出现码流错误，错误输出与实机
像素有差异。640×480 对照在各组软件试验中逐字节一致。
见 [FFmpeg 早期语法修复](https://ffmpeg.org/pipermail/ffmpeg-devel/2019-January/238745.html)。

## 11-30 H.264 运动搜索与低码率对照

S805 / Linux 5.15.79-meson，在役 v0.6.10，640×360 NV12、
30 fps、GOP 60。两版临时编码模块分别应用厂商的另一组运动搜索
寄存器值（SHA-256 `1c2117b0ad12633d7ed72a92730a4e0d219ba3485b6dd8759fcc50860a06682e`）
和仅提高 50% 的强制跳过 SAD 阈值（SHA-256
`bf19f061fa3f4019067f6e88d708db2a7ab207efe45506724e5b0f64f8f2d440`）。
在 500 kbps、QP 20–32 下观察最后一秒的实际码率。

| 640×360 样片 | v0.6.10 | 厂商另一组值 | SAD 阈值 +50% |
| --- | ---: | ---: | ---: |
| 运动 | 1188 kbps | 1246 kbps | 1163 kbps |
| 场景切换 | 2269 kbps | 2208 kbps | 2312 kbps |
| 静态 | 6.58 kbps | 5.97 kbps | 6.58 kbps |
| 噪声 | 44.72 Mbps | 44.84 Mbps | — |

固定 QP 36 的运动流使用厂商另一组值时，两秒码量从 306401 降到
278050 字节，平均亮度 PSNR 从 32.58 升到 33.02 dB。该组合的
平均码率仍为 1.11 Mbps，且需单独验证其他内容的高 QP 行为。
17 组均经原版 FFmpeg 独立软解 60/60。两次试验均恢复 v0.6.10，
帧池归零且五项 HTTP 检查通过。见
[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)。

## 11-30 v0.6.10 的 GE2D 独立 CAPTURE 缩放

S805 / Linux 5.15.79-meson，临时启用正式 v0.6.10 的 GE2D 和连续
MMAP CAPTURE。解码、编码和 GE2D 模块 SHA-256 分别为
`fc7c1d88240aaa624419750508327ee85fdce712abaae7ea51d119a016bb05e7`、
`dd41a3f4153f4f60645e23de89ee887db3af7ccaee86dffc5c0f53e5dc8bab3b` 和
`272b154b310e5c763206da8d72f9a0af16a156b89dea18eb11ee44ff4dd0896b`。
1080p25 BT.709 合成运动样片使用原版 FFmpeg 生成，H.264 和 HEVC 的
SHA-256 分别为
`c9309a0b3159c5085fc48be8341b00c7a6d52534bc94426efe74d19186a9ec70` 和
`f42104917f461cace8ccd06bea05e5f5f7f65a3f7bd3f951f36cd82f44ef6af7`。

通过标准 V4L2 ioctl 协商独立输出尺寸，导出两平面并交给编码器，
解码 OUTPUT/CAPTURE 和编码输入队列大小为 2/1/1。每组均通过
24/24 帧、PTS 和 EOS。GE2D 直写与编码直读计数各增加 24，编码输入
复制计数均无增量。工作机用原版 FFmpeg 独立软解，与同源双线性参考
比较最低单平面 PSNR。

| 输出尺寸 | H.264 耗时 / 最低 PSNR | HEVC 耗时 / 最低 PSNR |
| --- | ---: | ---: |
| 1280×720 | 0.96 秒 / 39.81 dB | 1.02 秒 / 40.16 dB |
| 768×576 | 0.79 秒 / 39.97 dB | 0.81 秒 / 39.94 dB |
| 480×270 | 0.82 秒 / 35.72 dB | 0.75 秒 / 35.77 dB |

回退到 v0.6.10 默认路径后帧池归零，五项 HTTP 检查通过。
标准应用接入、真实 DMA 停滞恢复和 60 秒全链性能继续跟踪。
见 [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)。

## 11-30 WMV3 早期变换语法改写对照

在工作机记录早期样片的 TTBLK 和独立子块模式。三个样片中，
早期规则额外读取的 10311 个子块模式都有独立 TTBLK。离线试验用
正式语法的单半块或双半块 TTBLK 表示同一变换，去除被其表达的
子块模式，保留系数、时间戳和帧顺序。三条改写流由原版 FFmpeg
严格软解，64 幅可见像素均与原始输入的软解逐字节一致。

在役 v0.6.13 使用单 CAPTURE 缓冲解码三条改写流。
`niceday`、Main、Simple 分别交付 16/16、24/24、24/24，
最大 16×16 亮度块 MAD 为 0.328、0.355、0。PTS 与原流试验一致，
三组均由客户端报告 LAST 和 EOS。帧池归零，五项 HTTP 检查通过。
改写试验依赖软件解码取得变换码的精确比特位置，尚需实现原生
早期 WMV3 输入的兼容路径。见 [#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17)。

同版模块用未修改的 GStreamer 1.16.3，通过
`v4l2h264dec → v4l2convert → v4l2h264enc` 验收两段 DMA-BUF 交接。
GE2D 和编码器在两组中各成功收到 36 次 DMA-BUF QBUF。
独立软解确认 720p→640×360 和 1080p→1280×720 均为 36/36，最低
单平面 PSNR 分别为 36.72 和 39.66 dB。720p 输出的输入面容量按
360 行协商，编码器所需的宏块高度为 368，36 帧走内部复制。
1080p 样片声明一个参考帧和零重排，编码器直读 36 次，复制为零。

1080p 测试采样最低 `CmaFree=0 KiB`。另一个 1080p 样片声明四个
参考帧和两帧重排，编码会话在 CMA 分配时返回 `-ENOMEM`。
输出验证仍使用相同的 64 MiB CMA 及固定时钟。试验后帧池归零，
五项 HTTP 检查通过。普通源的 CMA 余量、长片和完整应用性能仍
由 [#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14)
和 [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7) 跟踪。

同一四参考帧样片临时设置 `h264_extra_buffers=1` 后，GStreamer
交付 60/60，编码直读 60 次、复制为零，最低 Y/U/V PSNR 为
34.33/45.75/36.63 dB。启动成功后仍观测到 GE2D CAPTURE
`VIDIOC_CREATE_BUFS` 为额外缓冲分配亮度面时返回 `ENOMEM`。
回退后帧池归零，五项 HTTP 检查通过。该对照不足以改变 H.264
参考池的默认余量。

## 11-30 GE2D JPEG 默认量程

S805 / Linux 5.15.79-meson，基线为 v0.6.10。以 320×240 NV12M
亮度纹理和中性色度，通过 V4L2 请求 JPEG 色彩空间并转换为 RGB24。
默认量程在原模块的最大 RGB 样本误差为 20，修正为 V4L2 默认映射后
为 0。显式全量程、有限量程对照在两版的最大误差分别为 0 和 1。
六组各交付三帧，像素、PTS、序号和有效长度逐帧检查。

候选 GE2D 模块 SHA-256 为
`1229929b3174ec56b3a19cc2c9a5779ae6042d78d835a9a6a390ddf565fbe806`。
候选另通过原尺寸 NV12M 复制 3/3 和 DMA-BUF 缩至 160×120 的 3/3。
回退到 v0.6.10 后帧池归零，五项 HTTP 检查通过。见
[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)。

安装 v0.6.11 后，用包内 GE2D 模块重跑三种量程各 3/3 帧，最大 RGB
误差依次为 0、0、1。NV12M 复制和 DMA-BUF 缩放各通过 3/3。恢复
默认服务后帧池归零，五项 HTTP 检查通过。默认路径另通过 H.264 硬解
和硬转码各 50/50，以及 MPEG-4 120/120 帧的像素、PTS 与 LAST/EOS。

## 11-30 编码输入按需分配与 CMA 对照

S805 / Linux 5.15.79-meson，在役 v0.6.11。临时编码模块在完成
序列、图像头及每幅编码后读取 QDCT 指针。1080p→720p DMA-BUF
直读和 640×360 MMAP 复制各交付 24/24，两组各 26 次采样的读写
指针均等于各自的起始地址。采样点位于完成时刻。

保留一页独立 QDCT DMA 缓冲，试验将整帧中转面延迟到首次需要复制。
模块 SHA-256 为
`0f0eb6a11ec32226c0ad2098e1a06a89c3e5f0c03625f6367a02e4f5f64ea6f1`。
直读会话省去整帧中转面，MMAP 会话首次复制分配 356352 字节，两组
独立软解各通过 24/24。按原分配、按需分配、原分配的顺序复跑，
三组直读均通过 24/24、PTS 和 EOS，亮度逐字节一致。两次原分配
之间也存在色度变化，与候选相比的最低 V 平面 PSNR 分别为 56.83
和 56.34 dB。

同一组模块顺序复跑四参考帧、两帧重排的 GStreamer 1080p→720p
样片，三组编码会话均因 CMA 不足在首幅交付前失败。两次原分配
均无法申请 1048576 字节的码流缓冲，候选无法申请 1114112 字节的
分析缓冲。生产恢复 v0.6.11，帧池归零，五项 HTTP 检查通过。
见 [#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14)。

用独立 tracefs 实例复跑同一样片，按 4 KiB 页匹配 CMA 分配和释放。
正式模块在两次 256 页申请失败时，本轮尚持有 15278 页（59.68 MiB）。
其中解码内部画布为七张、解码 CAPTURE 为五张，每张 3 MiB。
GE2D 的四张 720p NV12M 输出面共占 1352 页。编码器的大块申请
按 256 页对齐，零散空间无法满足连续 256 页的请求。

临时模块将六个编码区按当前分辨率合并到一个页对齐的 DMA 分配，
SHA-256 为 `ea3fd9a915e4ab87ba865970fc8e9643d830342d9ab0285d664e3cca2187663b`。
申请 1734 页时，本轮持有 14072 页（54.97 MiB），仍在首幅编码前失败。
两轮分别记录 127、100 个事件，无丢失，退出后本轮持有页数均为零。
生产恢复 v0.6.11，帧池归零，五项 HTTP 检查通过。

## 11-30 DivX 固件对照

S805 / Linux 5.15.79-meson，以 v0.6.11 为基线。临时解码模块
（SHA-256 `df8c8c212653c3658f8ca72a2dab4535e39c1836616a94458d5bff974f99c911`）
仅改 MPEG-4 固件文件名。两条 352×240 的 MPEG-4 Part 2 `DIVX` I/P
样片各取 50 帧。厂商 `vmpeg4_mc_4`、原版 `vmpeg4_mc_5` 和在役
视频包标记修正版三组各 100/100，完整 NV12M 输出逐字节一致，PTS
顺序正确，每条流各收到一次 LAST 后 EOS。对独立 FFmpeg 参考，
`odivx.avi` 和 `10-short.avi` 的最大 16×16 亮度块 MAD 分别为
1.656 和 0.441，均通过 2 的门槛。样片来自
[FFmpeg testsuite](https://samples.ffmpeg.org/testsuite/odivx.avi)
和 [OpenDivX 样片库](https://samples.ffmpeg.org/V-codecs/OpenDivX/10-short.avi)。

厂商 `vmpeg4_mc_311` 使用尺寸前缀及逐帧长度封装，320×240、
352×288 两条合成 MSMPEG4v3 I/P 流均交付 14/14，PTS 和 LAST/EOS
正确。以同一亮度块门槛验收，分别有 14、13 幅超差，最大 MAD
为 4.402、6.203。FFmpeg 的 int、simple、faani、xvid 四种 IDCT
均检出同样的失败帧。两次试验结束后恢复 v0.6.11，删除临时固件，
帧池归零，五项 HTTP 检查通过。见
[#29](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/29)。

以 v0.6.13 为基线复测 [FFmpeg testsuite](https://samples.ffmpeg.org/testsuite/)
的 `div3.avi`、`div4.avi`。两条均为 352×240 的 `DIV3` I/P 流。
隔离模块使用厂商 `_311` 和尺寸及逐帧长度前缀，两组均 50/50，
PTS 与 LAST/EOS 通过。最大 16×16 亮度块 MAD 分别为 0.938 和
1.020，均通过独立软解对照。合成流超差及标准输入接口仍待处理。
试验后恢复在役包，移除试验固件，帧池归零，五项 HTTP 检查通过。

12-02 用原版 ffprobe 6.1.1 和 [封装脚本](../scripts/divx3-frame.py) 重建
两条归档试验输入。各 50 个访问单元，输出分别为 165748 和 102441 字节。
封装码流与编码顺序的 PTS 文件均逐字节匹配实机试验所用输入。

12-03 DivX 3.11 标准输入接口在役 v0.6.25
（`1c61fb49d47830eb40960606502d60bb55123250`）基线复测。驱动新增
`V4L2_PIX_FMT_DIV3` 格式（固件 `meson8b_mpeg4_3.bin`，SHA-256
`6dd985d9124b070db985c72d122df61154f71f7ffee33e1c10fdf157ed029b3f`），
`inspect_input` 自动补 10 字节尺寸前缀并在每幅前补 16 字节
`DIVX3.11` chunk 长度头，ESPARSER 为该格式预留增长空间。隔离模块
（SHA-256 `62a8a85436fbb09c473d131e1074149667f753a7b0d9e931f2a501a8cb9b2315`）
以 `res-switch-test` 的 `DIV3` fourcc 走标准 m2m 输入，两条 352×240
归档样片各 50/50，PTS 与 LAST/EOS 正确，帧池归零，dmesg 仅余预期
探测与固件加载记录。对同一独立软解参考，最大 16×16 亮度块 MAD 分别
为 0.938 和 1.020，均通过门槛 2，完整 NV12M 输出与隔离模块试验逐
字节一致。试验后恢复在役包、移除试验固件，五项 HTTP 检查通过。
两条合成 MSMPEG4v3 流的本地亮度超差仍未处理；该格式尚未随生产
安装包部署。

### 12-03 DivX 3.11 取消与非法包恢复

OneCloud S805 / Linux 5.15.79-meson 以 v0.6.25 为在役基线，临时加载
`b4856f0` 解码模块，SHA-256 为
`62a8a85436fbb09c473d131e1074149667f753a7b0d9e931f2a501a8cb9b2315`。
固件与上节一致。客户端新增 `RESTART_AFTER_STREAMOFF=1`，取消后释放
两队列映射与缓冲，在同一 fd 重新协商并重播输入，输出文件保留两次运行。
初次动态链接客户端因设备缺少 `GLIBC_2.34` 启动失败，自动回退通过。
改用静态 ARM 客户端后完成以下矩阵。

- 两条归档 352×240 I/P 样片分别以两种 STREAMOFF 顺序在第三幅取消。
  一个 CAPTURE 缓冲、两个 OUTPUT 缓冲和 10 ms 归还延迟下，四轮同 fd
  重播均完整交付 50/50，加上取消前各三幅，输出与既有正确捕获逐字节一致。
- 在第一包与第四包负载嵌入 `00 00 01`，驱动拒绝输入并终止队列。
  两次关闭后新 fd 重播均 50/50，随后另一条 DivX 样片也交付 50/50。
- 主机原版 FFmpeg 6.1.1 独立参考与全部输出逐帧比较。七轮完整 DivX
  输出及取消前图像共 362 幅，Y/U/V、顺序、PTS 和 LAST/EOS 通过，
  最大 16×16 亮度块 MAD 为 0.938/1.020，门槛为 2。MPEG-4、XVID
  和 H.263 分别 6/6、6/6、3/3，全平面、时间戳和结束事件通过。

每轮结束帧池归零。内核增量包含两次预期的非法包会话中止，其他条目为
模块探测与固件加载。独立定时器恢复 v0.6.25，已加载模块 build ID、
启动标识与容器列表匹配试验前，五项 HTTP 200，临时固件移除、定时器停止。
主机 210 项测试、C ASan/UBSan、ARM 双构建和 additive 补丁一致性通过。
上传曾超时，设备端完整载荷校验后继续。原件和失败记录经 SHA-256 校验后
在工作区外本地归档。损坏负载进入固件后的恢复与两条合成流画质仍待验收。
[#29](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/29)

## 11-30 HEVC SPS 长期参考表对照

原版 FFmpeg 严格软解 FATE 的
[`LTRPSPS_A_Qualcomm_1.bit`](https://fate-suite.ffmpeg.org/hevc-conformance/LTRPSPS_A_Qualcomm_1.bit)
得到 500 帧。416×240 Main 样片的 SPS 有 8 项长期参考表，首个非零
`num_long_term_sps` 出现在第 11 个访问单元。

S805 / Linux 5.15.79-meson 的 v0.6.11 在原始 10、18 单元前缀均
交付 0 帧。仅增加观测日志的模块（SHA-256
`a418aaec27fdd89604fc7a8b002015e6fcba61a4b5072dfcd04a7f035fd2c9cb`）
显示首次进入图像配置时收到 POC 8，参考列表要求尚未入池的 POC 0。
单独改变首个 IDR 的 NAL 类型或起始码长度均复现失败。

以下对照保留前 10 个访问单元，各版原版 FFmpeg 输出逐字节一致。

| SPS 长期参考表 | 硬解交付 | 结果 |
| --- | ---: | --- |
| 无长期参考标志 | 10/10 | 可见 Y/U/V 逐像素一致，PTS 和 LAST/EOS 通过 |
| 保留标志，0 项 | 10/10 | 可见 Y/U/V 逐像素一致，PTS 和 LAST/EOS 通过 |
| 1 项 | 0/10 | 停滞，内核 watchdog 终止会话 |
| 7 项 | 0/10 | 会话中止 |
| 原片 8 项 | 0/10 | 缺短期参考 POC 0，会话中止 |

该样片的非空 SPS 表在 slice 首次使用长期参考之前即可触发问题。
这些对照未触及长期参考列表、POC wrap 或 MPRED 的实现验收。
试验结束后确认在役 v0.6.11、帧池归零及五项 HTTP 检查。
见 [#21](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/21)。

## 11-30 HCODEC 多 slice 帧内状态

S805 / Linux 5.15.79-meson，以 v0.6.11 为基线。临时编码模块
（SHA-256 `f41ad929774ea365b0593348a5d66b2a5762e0cf9116a4ec56f3752c6c6da547`）
在编码期间按约 3 ms 间隔读取命令状态、VLC 写指针、累计字节数和
图像位置，并记录 mailbox 中断。两组各编码 6 幅 720p 运动画面，
固定 QP 27、GOP 3，分别生成每幅 1 和 12 个 slice NAL。两组均
通过 PTS、EOS 和原版 FFmpeg 严格软解 6/6。

单 slice 与多 slice 的每幅图均只记录一次图像完成中断，状态为
`ENCODER_IDR_DONE`，包括 P 图。多 slice 可见图像位置和写指针
在完成前变化。例如一幅 IDR 在第 6.71 ms 读到写指针偏移 22656、
累计 22709 字节，此时采样的状态是厂商定义的
`ENCODER_NON_IDR_INTRA`。中断时两个字节读数为 42752 和 42748。
采样只记录寄存器，尚未建立提前可读的完整 NAL 边界或 DMA 发布协议。
试验后恢复 v0.6.11，帧池归零，五项 HTTP 检查通过。见
[#22](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/22)。

## 11-30 MPEG-4 历史尾帧样片复验

找回 320×240、3 I + 87 P 的原件，MD5 为
`02eab497726be0633a58b962e4198d14`，与历史记录一致。原版 FFmpeg
用 `testsrc2=size=320x240:rate=30:duration=3`、`-c:v mpeg4 -q:v 4 -g 30`
重新生成的码流与原件逐字节一致。另按历史脚本用
`testsrc=size=320x240:rate=25`、`-t 2 -c:v mpeg4 -q:v 5`
生成 50 VOP I/P 流。

S805 / Linux 5.15.79-meson，在役 v0.6.11，单 CAPTURE 缓冲。
原件全部 90/90 幅交付，重建的短流 50/50 幅交付。两组对原版
FFmpeg 参考均无漏帧、重复或乱序，最大 16×16 亮度块 MAD 分别
为 0.754 和 0.676。PTS 全匹配，每条流各收到一次 LAST 后 EOS。
会话释放后帧池归零，两次前后五项 HTTP 检查通过。全 I 和 B 流验收
见[全 I 帧的待交付参考槽](#11-30-mpeg-4-全-i-帧的待交付参考槽)。
见 [#10](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/10)。

## 11-30 H.264 高 QP 码量边界

S805 / Linux 5.15.79-meson，在役 v0.6.11。640×360 NV12、
30 fps、GOP 60、固定 I/P QP。各组原版 FFmpeg 严格软解 60/60。
码率按最后 30 帧计，亮度 PSNR 按完整 60 帧对输入计算。

| QP | 运动 kbps | 运动 Y PSNR | 场景切换 kbps | 场景切换 Y PSNR |
| ---: | ---: | ---: | ---: | ---: |
| 32 | 1162.6 | 35.01 dB | 2289.0 | 35.27 dB |
| 36 | 1135.5 | 32.57 dB | 2629.9 | 32.05 dB |
| 40 | 1040.6 | 31.38 dB | 2558.1 | 30.60 dB |
| 44 | 741.4 | 28.55 dB | 2106.9 | 27.54 dB |
| 48 | 707.3 | 27.73 dB | 1872.3 | 26.41 dB |
| 51 | 732.6 | 27.29 dB | 1868.0 | 25.68 dB |

两类样片的码率在 QP 扫点中均有反升，最低观测值仍高于 500 kbps。
试验前后帧池为空，五项 HTTP 检查通过。见
[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)。

原版 FFmpeg 的宏块类型日志显示，末 30 帧的跳过比例随输入和 QP
变化。运动流在 QP 32、48、51 为 7.3%、12.5%、12.2%，场景
切换流为 0.0%、2.0%、1.8%。这两条流的码量变化无法仅由
跳过块数量解释。

以 v0.6.13 为基线，临时编码模块仅切换 `ME_F_SKIP_WEIGHT`。
640×360、30 fps、GOP 60、目标 500 kbps、QP 20–32，六组各
严格软解 60/60。按最后 30 帧计算码率，PSNR 取完整 60 帧。

| 权重 | 运动 kbps / Y PSNR | 场景切换 kbps / Y PSNR |
| --- | ---: | ---: |
| `0x18181818` | 1188.0 / 35.93 dB | 2268.5 / 36.28 dB |
| `0x00081818` | 1247.2 / 36.27 dB | 2214.7 / 36.32 dB |
| `0x24242424` | 1178.4 / 35.72 dB | 2320.6 / 35.98 dB |

两组候选均未达到目标。试验结束后恢复 v0.6.13，帧池归零，
五项 HTTP 检查通过。

## 11-30 编码缓冲拆分与首次复制分配

S805 / Linux 5.15.79-meson，基线 v0.6.11。四参考帧、两帧重排的
1080p 样片经未修改的 GStreamer 1.16.3 缩放至 720p。对照中，
3 MiB VIFIFO 仍无法分配 272 页分析缓冲，配合六区合并仍无法分配
1734 页。分析区拆分后配合 3 MiB VIFIFO 交付 60/60，仍有一次
GE2D 额外缓冲分配失败。仅拆分分析区并保持 4 MiB VIFIFO 时，
在 256 页码流缓冲处失败。

正式候选恢复 4 MiB VIFIFO，按四个独立固件地址分配分析区，
并在首次需要复制时才分配输入中转面。为 QDCT 单独保留一页。
候选编码模块 SHA-256 为
`f0ddde05b07f23e0f56e4274cb600cdb85d0a543d8151f476bd6204342863b1d`。
四参考帧链路交付 60/60，GE2D 直接输出 60，编码直读 60、复制 0。
该轮未记录 CMA 分配失败，原版 FFmpeg 严格软解通过，Y/U/V
PSNR 为 35.32/47.04/37.62 dB。640×360 MMAP H.264 12/12 与
JPEG 4/4 均通过同一文件描述符停流重开，软解帧散列与基线一致。
试验后恢复 v0.6.11，帧池归零，五项 HTTP 检查通过。
持续负载下的 CMA 余量继续见
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14)。

v0.6.12 正式包编码模块与候选逐字节一致。安装后原版 FFmpeg
7.0.2 H.264 硬解 50/50 哈希匹配，硬转码 50/50 严格软解通过，
平均亮度 PSNR 为 43.63 dB。MMAP H.264 12/12 与 JPEG 4/4 的
软解帧散列匹配候选。用正式包临时复测四参考帧链路，60/60
完整交付，编码直读 60、复制 0，Y/U/V PSNR 为
35.32/47.04/37.62 dB，CMA 跟踪无丢失事件和分配失败。
恢复默认 NEON 后帧池归零，五项 HTTP 检查通过。

## 11-30 v0.6.12 OpenList 1080p 全链复验

在役 v0.6.12、默认 NEON，OpenList v4.2.10-2 内的原版 FFmpeg 8.1.3。
沿用已验收的 60 秒 H.264 输入和应用参数，输出 1080p30 H.264、
48 kHz 双声道 AAC 和 30 段 HLS。独立软解 1800/1800，解码帧序列
哈希与历史基线相同。最低 Y/U/V PSNR 为 35.11/43.01/36.92 dB。
视频时长 60.000 秒，音频 60.032 秒，音画起尾偏差为
21.33 和 10.67 ms。固定音频参考的 598 个 100 ms 区间通过。

容器命令墙钟 106.33 秒，约 0.564×，低于 1.3× 目标。历史同参
基线为 79.63 秒，两个任务结束时的一分钟负载分别是 12.77 和
6.56，缺少同负载重复对照。两轮均复制 1800 幅，编码器累计复制
耗时为 10.83、10.67 秒，两轮采样最低 CmaFree 均为 0 KiB。
退出后帧池归零，五项 HTTP 检查通过。见
[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)。

## 11-30 GE2D RGB565

S805 / Linux 5.15.79-meson，以 v0.6.12 为基线。候选 GE2D 模块
SHA-256 为 `3c5af2e23c845a9ad17fc6c3e714e7428abcba70f2a7945fa5fe22bfa959d654`。
318×178 动态纹理覆盖 RGB565 原样复制和 RGB565 与 RGB24 双向转换。
MMAP 和 DMA-BUF 各三组，每组 3/3，行尾有填充，可见区逐像素与
整数参考一致，序号、时间戳和有效载荷均通过。NV12M 原尺寸复制与
DMA-BUF 160×120 缩小对照各 3/3。试验后恢复 v0.6.12，帧池归零，
五项 HTTP 检查通过。见 [#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)。

v0.6.13 正式 GE2D 模块与候选逐字节一致，部署后复测 RGB565
18/18，NV12M 原尺寸复制和 DMA-BUF 缩小各 3/3。临时启用解码器
GE2D 和连续 CAPTURE，以标准 S_FMT、S_SELECTION(COMPOSE)
及 EXPBUF 将 1080p H.264 和 HEVC 缩至 720p 后直接交给编码器。
两组各 24/24，PTS 和 EOS 检查通过，GE2D 直接交付和编码直读各 24、
编码复制为零。独立软解与软件缩放参考的平均 Y/U/V PSNR 分别为
40.12/43.82/42.97 dB 和 40.61/43.69/42.86 dB。
结束后恢复 v0.6.13 默认 NEON，帧池归零，五项 HTTP 检查通过。
见 [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)。

## 11-30 v0.6.13 四参考帧共享转码

将原四参考帧 H.264 的 2 秒样片无重编码拼接为 16 秒。用 v0.6.13
的正式模块临时启用 GE2D，以未修改的 GStreamer 1.16.3 完成
1080p→720p，两段经标准 DMA-BUF 交接。480/480 帧通过原版 FFmpeg
严格软解，GE2D 直接输出和编码直读均为 480 次，编码复制为零。
软件缩放对照的逐帧最低 Y/U/V PSNR 为 34.30/45.75/36.63 dB。

墙钟 19.61 秒，约 0.816×。64 MiB CMA 在 200 ms 采样中的最低
空闲值为 48 KiB。跟踪期间成功分配的页面峰值为 15471 页，无
分配失败或事件丢失，退出后跟踪到的页面全部释放。恢复默认
NEON 后帧池归零，五项 HTTP 检查通过。测试范围为单路重复样片，
持续负载和完整应用链仍分别由
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) 和
[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7) 跟踪。

## 12-01 GE2D 矩阵协商

GE2D 按 V4L2 的默认 YCbCr 编码选择 BT.601 或 BT.709 矩阵。
未实现的 RGB/YUV 矩阵转换在 STREAMON 返回 EOPNOTSUPP。
同类 YUV 复制和缩放保留颜色元数据。

以 v0.6.14 为基线的 WanOS 实测中，BT.2020、SMPTE 240M 和
BT.2020 恒定亮度各验证两个方向，共六次正确拒绝。JPEG 默认、
全量程和有限量程各 3/3，最大 RGB 误差为 0、0、1。RGB565
18/18，NV12M 复制和 DMA-BUF 缩放各 3/3。结束后恢复默认
NEON，帧池归零，五项 HTTP 通过。
见 [#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)。

## 网心云 V2.5.1 恢复包内核

从官网下载链接分段取得 USB 镜像的 boot 项及其校验记录。按分区表
截取 11,567,803 字节，SHA-1 `6e003e909dba6fc9411d5998d8007583294626eb`
与镜像内 `VERIFY boot` 一致，SHA-256 为
`fbe64ea0838d7d11be3fd704407b1f6b33f00aed76b62f12cd0bd55d9e546542`。
Android boot 摘要和 U-Boot 内核 CRC 均通过，内嵌设备树与镜像单独的
DTB 项逐字节一致。整包的官方 MD5 和迅雷消费版的同机运行基准仍待取得。
[官方下载说明](https://help.onethingcloud.com/7cb4/ca20/acbc)

内核标为 Linux 3.10.33 XL-V2.5.1，设备树标识为 `m8b_m201_1G`。
内核配置将 H.264 MVC、RealVideo、AVS、HEVC、VC-1 和 GE2D 编译入内核。
通用 CMA 编译默认值为 8 MiB，设备树另为 `codec_mm` 声明 65 MiB
预留区域。启动后各子系统的实际内存占用仍需同机核对。

符号定位确认了 RV8、RV9、AVS 和四段 MVC 微码。与固定 Hardkernel
版本逐字比较，MVC 的 MMCO 段在有效字范围内完全一致，其余三个 MVC
段以及 RV8、RV9 和 AVS 微码均存在字差异。当前项目所取的 HEVC、
VC-1、MJPEG、JPEG 解码和 JPEG 编码微码在内核内各找到一份完整的
有效字匹配。恢复包的 RealVideo 初始化调用 RM parser，分别为格式
8 和 9 加载微码。HCODEC IRQ 只为状态 7–10 调度完成处理，仍缺少
可用于提前发布 slice 的独立完成事件证据。原件仅在本地归档。
见 [#33](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/33)、
[#27](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/27)、
[#28](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/28)、
[#18](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/18) 和
[#22](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/22)。

v0.6.15 正式 GE2D 模块与候选逐字节一致。正式包复跑同一矩阵，
六次拒绝结果及 JPEG 量程、RGB565、NV12M 的验收结果均与候选
相同。恢复默认 NEON 后帧池归零，五项 HTTP 检查通过。

### 网心云 V2.5.1 系统分区与播放器接口

官网下载的 512 MiB ext4 `system` 分区 SHA-1
`e5371a0f9acd0753354b66765c317ada36babb36` 与镜像内 `VERIFY system`
一致，SHA-256 为
`c5815b661194dd3f74a3aa1d3e4e898c7daf31504bf49d8ae12046ab669622e0`。
只读提取确认 `/.sys_ver` 为 `V2.5.1`。播放器 `kplayer` 链接
`libamplayer.so`、`libamcodec.so` 及 FFmpeg 53 系列的
`libavcodec.so.53.16.0` 和 `libavformat.so.53.11.0`。

| 组件 | SHA-256 |
| --- | --- |
| `kplayer` | `92147b3724c612fdc6f8ff2546c821948345ba811961efb2b840b0332626052f` |
| `libamplayer.so` | `e850c759c592a5cbb99e92c2c1506c346d55c0b9e6538d6db0775cf685c6920c` |
| `libamcodec.so` | `67dacf51ca691d6ff3e0daa997e73448a312c5ded253d70836b93be1d83edc45` |

恢复包的 `libamcodec.so` 包含 `/dev/amstream_rm`、`/dev/amstream_vbuf`
及 `/dev/amvideo` 接口，内核未启用 `CONFIG_V4L_MEM2MEM_DRIVERS`。
对照时需分别使用恢复包播放器和当前 V4L2 客户端。同机帧内容与性能、
运行时钟和内存占用，以及迅雷消费版的用户态仍待验证。
[#33](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/33)

`libamplayer.so` 的 WMV3 分支在 `0x23f2c` 至 `0x23f3c` 检查
`extradata[3] & 1`。有 extradata 且该位为 0 时，播放器打印
`can only support wmv3 version number 1`，并清除视频有效标记。
该检查与公开厂商源码一致。`niceday` 和 Halo 2 的原始头分别为
`4f f9 18 00` 和 `4f f1 18 00`，都触发这项限制。该用户态路径
无法作为这两条早期原流的硬件参考。
[#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17)

同一库的 `video_codec_type_convert` 将 RV30（71）映射到硬件格式 8，
RV40（72）映射到 9。播放器另拒绝 RealVideo 裸流，仍需在实机核对
RM 解复用后的 FIFO 字节和 RV30 尺寸表。
[#27](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/27)

## 12-01 GE2D 逐帧控制

主机回归在 GE2D 作业中途改变翻转设置，核对当前作业各遍使用同一份
设置，下一作业读到新值。驱动在等待 DMA 栅栏后获取控制快照，取得硬件
锁前释放控制锁。STREAMOFF 继续等待运行中的 DMA 完成再释放队列。

在 WanOS（S805 / Linux 5.15.79-meson）以 v0.6.15 为基线，临时加载
候选 GE2D 模块，SHA-256 为
`54a796727323f4871808601a995448d99e5251ae1431eecef521fa07910b9d69`。
STREAMON 后逐帧切换水平和垂直翻转，覆盖四种组合、RGB565 复制及
RGB565 与 RGB24 双向转换。MMAP 和导入 DMA-BUF 共 24/24 幅逐像素
匹配，PTS 与两个 STREAMOFF 均通过。NV12M 原尺寸复制和 DMA-BUF
缩至 160×120 各 3/3，后者使用恒定 Y/UV 对照。恢复默认 NEON 后
帧池归零，五项 HTTP 检查通过。真实 DMA 停滞恢复继续由
[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31) 跟踪。

v0.6.16 正式 GE2D 模块 SHA-256 为
`058a2156f9ac047f875cd897375d652df40377ac4c87a7730469e1ac43776106`。
用相同的 strip 选项处理后与首次实测模块逐字节一致。热部署后用正式
模块复跑翻转 24/24、复制及缩放各 3/3，核对加载的 build ID 并恢复
默认 NEON。解码帧池归零，五项 HTTP 检查通过。

## 12-01 实机 DMA-BUF 栅栏

S805 / Linux 5.15.79-meson，解码与编码使用 v0.6.15 发布模块。独立
GE2D 和解码缩放使用未剥离的逐帧控制候选，SHA-256 为
`058a2156f9ac047f875cd897375d652df40377ac4c87a7730469e1ac43776106`。
临时加载同内核源码的 DRM vGEM，给实际导入的 DMA-BUF 色度面加读写
栅栏，测后卸载。

- 独立 GE2D 的源读栅栏保持等待时可完成复制。源写栅栏和目标读栅栏
  各等到 150 ms 后解除才交付。两种超时分别在 1071 和 1024 ms
  归还两侧 ERROR，CAPTURE 两平面的有效长度为零。解除栅栏后同一组
  缓冲可复用。正常交付的六幅 NV12M 均逐像素一致。
- 解码器将 H.264 和 HEVC 从 640×368 缩至 320×184，直接写入一个
  导入的双平面 CAPTURE 缓冲。目标读栅栏解除后各交付 12/12，完整帧
  散列和 PTS 匹配无栅栏基线。超时分别为 1037 和 1068 ms，PTS 33333
  µs 的一幅各以 ERROR、零有效长度返回。其余 11/12 和基线一致，
  两组 LAST、EOS 通过。无栅栏基线与原版 FFmpeg 软解缩放参考的最低
  Y/U/V PSNR 分别为 34.79/63.25/63.21 和 34.98/62.07/62.60 dB。
- 编码器从导入的 640×368 NV12M 直读。源写栅栏解除后 8/8，码流与
  基线逐字节一致。超时用例在 1006 ms 归还两侧 ERROR，CAPTURE 长度
  为零。下一幅为 IDR，共 7/8 通过原版 FFmpeg 独立软解和 PTS 检查，
  最低 Y/U/V PSNR 为 38.70/48.25/40.32 dB。三组编码输入均无复制。

测后恢复默认 NEON，帧池归零，五项 HTTP 检查通过。真实 DMA 引擎
停滞和持续负载验收仍由
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14)、
[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31) 和
[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32) 跟踪。

## 12-01 GE2D 命令完成中断

S805 / Linux 5.15.79-meson 的临时对照使用同一模块分别运行轮询和
GIC SPI 150 上升沿中断。包括探测自检在内，两组各执行 60 条命令。
中断组收到 60 次，完成等待中的 STATUS0 读取由 2540 次降至 60 次，
累计等待从 285.71 ms 降至 228.50 ms。本轮只测量 GE2D 命令等待。

最终候选的 GE2D 模块 SHA-256 为
`6a5cf90da2430c3aa419aee91ea71d5048017d15089da2d1568adc8538a230fc`。
在 v0.6.15 基线分别使用旧 overlay 和带 IRQ 的 overlay，RGB 翻转
24/24、NV12M 复制 3/3 和 DMA-BUF 1080p→720p 移动色度纹理 12/12
均通过像素和 PTS 检查。从探测结束开始计数，54 条用户态测试命令收到
54 次中断。试验后恢复默认 NEON，帧池归零，五项 HTTP 通过。

驱动每次收到中断后仍检查忙位和未完成的写响应。主机回归覆盖提前中断、
命令已排空但中断未到、截止时仍有写响应三个场景。完整应用收益和真实 DMA
停滞恢复分别见 [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)
和 [#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)。

同一最终候选使用原版 GStreamer 1.16.3 和相同的 1080p30 H.264
输入，按轮询、中断、轮询顺序缩放至 720p 并硬编码。墙钟分别为
7.742、7.696、7.722 秒。三轮各 180/180 幅均通过独立软解，最低逐帧
Y/U/V PSNR 同为 34.30/45.75/36.63 dB。每轮解码器 GE2D 直写和编码
直读各 180 次，编码复制为零。CMA 采样最低值分别为 116、8、0 KiB，
结束后帧池归零。三轮耗时接近，尚无完整应用吞吐改善的证据。

v0.6.17 发布模块与最终候选逐字节一致。热部署后分别用旧 overlay 和
带中断的 overlay 复测。翻转 24/24、复制 3/3 和移动色度纹理缩放
12/12 通过，用户态测试收到 54 次中断。恢复默认 NEON 后帧池归零，
五项 HTTP 检查通过。

## 12-01 H.264 连续 IDR 的码控估计

主机回归重复输入易编码 IDR 和高复杂度的场景切换 IDR。旧的 P 帧复杂度
估计反复外推，最终使整数运算回绕。候选将外推值限制在既有 P 帧估计和
当前 IDR 样本的较大值以内，连续 IDR 后恢复 P 帧时仍选用有效 QP。

S805 / Linux 5.15.79-meson，以 v0.6.16 为基线，临时编码模块
SHA-256 为 `ed466c50560eb07e7b41a451a47c49c8e5c845cf9270bc77ad7a737c0b2c87f0`。
640×360 NV12M、30 fps、500 kbps VBR、QP 20–40，运动和场景切换
样片各 90 帧，按基线、候选、基线顺序执行。六组各 90/90 通过原版
FFmpeg 严格软解，IDR 均位于第 0、30、60 帧，V4L2 PTS 和 EOS 通过。
三组运动对照的末秒码率同为 1294.904 kbps，亮度 PSNR 同为 36.58 dB。
三组场景切换对照分别使用相同的 2138.472 kbps 和 33.23 dB。
超低码率可达性继续由 [#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)
跟踪。试验后恢复 v0.6.16，帧池归零，五项 HTTP 检查通过。

v0.6.18 发布模块与候选逐字节一致。热部署后，两组各 90/90 帧通过独立
软解、PTS、EOS 和 IDR 位置复验，末秒码率与候选一致。亮度 PSNR 分别
为 36.58 和 33.23 dB。五项 HTTP 检查通过，帧池归零。

## 12-01 WMV3 早期变换语法的额外样片

公开 WMV9 Complex 和 640×384 Halo 2 Main 样片中，分别观察到 11899
和 3226 个附带独立 TTBLK 的早期子块模式。按现有规则改写后，原版
FFmpeg 严格软解的前 40 和 70 帧与原流逐帧散列一致。

WanOS v0.6.17 用单 CAPTURE 缓冲对照 Halo 2 Main 的前 20 帧。
原流和改写流各交付 20/20，PTS 一致，LAST/EOS 通过。按参考图像
匹配，原流只有 5/20 能找到对应帧。改写流 20 幅的可见 Y/U/V 与按时间戳
直通导出的软解参考逐字节一致。帧池归零，五项 HTTP 检查通过。见
[#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17)。

更正：本节初版记录改写流有 18 幅超过 16×16 亮度块 MAD 2，最大为
93.590，第三幅最大误差在从零计数的宏块 (22, 10)。当时的参考按 FFmpeg
默认帧率模式导出，第 2 幅重复一次，从第 3 幅起与硬解错开一帧。
改用 `-fps_mode passthrough` 导出后，这些误差全部消失。

Halo 2 前 20 帧的软解切换早期运动矢量预测规则或关闭环路滤波后，
图像均与普通软解逐字节一致。

## 12-01 HEVC 重排帧几何

HEVC 将每幅重排帧的可见尺寸、参考尺寸和裁剪直接交给帧池。主机回归在
旧帧交付时检查会话仍保留当前尺寸，并核对旧帧几何和 LAST 标记。

WanOS / Linux 5.15.79-meson 以 v0.6.18 在役模块作对照，临时加载
候选解码模块，SHA-256 为
`0ee62480ceb0d50a6c7e70e1b6bdb2ba5fe31dba75f83d3f165321d547ace52b`。
含 B 帧的 HEVC 样片从 640×368 切至 320×240，两段均用一个
连续 CAPTURE 缓冲由 GE2D 缩至 160×96，缓冲出队后延迟 3 ms 再归还。
两组各 24/24，CAPTURE 字节和 PTS 一致，GE2D 直写各 24 次。旧段末幅
带 LAST，新段结束时先收到空 LAST，再收到 EOS。与独立 FFmpeg 双线性
缩放参考对照，两段逐帧最低 Y/U/V PSNR 分别为 33.58/37.74/33.42 和
33.85/32.81/29.33 dB，两段均与在役模块相同。随后恢复默认 NEON，
帧池归零，五项 HTTP 检查通过。
见 [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)。

v0.6.19 发布模块与候选逐字节一致。热部署后再用正式模块验证同一尺寸切换，
24/24 幅完整输出的字节和 PTS 与候选一致，旧段 LAST 及最终 LAST/EOS
通过。恢复默认 NEON 后帧池归零，五项 HTTP 检查通过。

## 12-01 瞬时读取差异的参考副本

读取比较工具可用独立参考文件保留三份差异页。主机回归用一字节的末页差异
确认普通读取和 `O_DIRECT` 一致时也能保留证据，并验证参考散列错误会使报告
失败。WanOS v0.6.18 上的健康 `ffprobe` 样本三路均匹配正式包散列，报告
权限为 0600。本次验证取证工具，历史异常仍由
[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34) 跟踪。

## 12-01 解码器 DMA-BUF 平面重叠检查

解码器在写入填充区、提交 GE2D 或进入 CPU 回退前，检查 NV12M 目标
两平面的完整输出范围。主机回归覆盖同一个 DMA-BUF 对象、两个 DMA
地址范围仅在填充区重叠，以及原尺寸与缩小路径。

WanOS / Linux 5.15.79-meson 以 v0.6.19 为基线，候选解码模块的
SHA-256 为 `697a098dbcaa332c598a29b30582394e780ff741bc95a23e4567144ca3b522fb`。
640×368 H.264 解码分别输出 640×368 和 320×184。重复导入同一
DMA-BUF 的两组均返回 ERROR、两平面有效长度为零、测试缓冲内容未变，
GE2D 直写计数无增量。随后用独立缓冲重开，原尺寸和缩小各交付 12/12，
全缓冲散列和 PTS 与在役模块一致，GE2D 各直写 12 次，LAST/EOS 通过。
恢复默认 NEON 后帧池归零，五项 HTTP 检查通过。
见 [#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14)
和 [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)。

v0.6.20 正式解码模块与候选逐字节一致。热部署后重复两组重叠平面和两组
独立平面用例。拒绝行为、正常输出的散列和 PTS 均与候选一致。恢复默认
NEON 后帧池归零，五项 HTTP 检查通过。

## 12-01 源切换后重试 CAPTURE

源切换等待重新协商时，CAPTURE 的 `STREAMON` 先检查缓冲容量。
容量不足返回 `EINVAL`，归还本队列缓冲，保留 OUTPUT 和等待恢复状态。
主机回归确认释放旧缓冲后可用正确容量在同一会话重试。

WanOS / Linux 5.15.79-meson 以 v0.6.19 为基线，候选解码模块
SHA-256 为 `2034f00768031f5d6fc243c1462b00dcc75db6d61ca7b1b7187921349b52c4d2`。
含 B 帧的 H.264 从 320×240 切至 640×368。启用 GE2D，用一个连续
CAPTURE 缓冲并延迟归还 3 ms。基线正常重新分配缓冲。候选尝试用旧
缓冲启动，收到 `EINVAL` 后在同一文件描述符重新分配。两组均 24/24，
帧散列和 PTS 一致，GE2D 各直写 24 次，旧段 LAST 与最终 LAST/EOS
通过。恢复默认 NEON 后帧池归零，五项 HTTP 检查通过。
见 [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)。

v0.6.21 正式解码模块与候选逐字节一致。热部署后复验旧缓冲 `EINVAL`，
同一文件描述符重新分配缓冲后交付 24/24，散列和 PTS 与候选一致，
旧段 LAST 及最终 LAST/EOS 顺序正确。恢复默认 NEON 后帧池归零，五项
HTTP 检查通过。

## 12-01 GE2D 离线作业检查

GE2D 在作业入口检查离线状态。主机回归确认离线时，旋转混合作业在
申请中转缓冲和写入命令前返回 EIO。

WanOS / Linux 5.15.79-meson 以 v0.6.21 为基线，临时加载候选模块，
SHA-256 为 `047a270d3575675e23aff9fa2385a25b64c47b556dd6f14b56fc3321d065a2c7`。
正常路径通过 RGB565 与 RGB24 翻转 24/24，NV12M 复制与 DMA-BUF
缩放各 3/3。测试后恢复默认 NEON，帧池归零，五项 HTTP 检查通过。
真实 DMA 停滞恢复继续由 [#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31) 跟踪。

v0.6.22 正式 GE2D 模块与候选逐字节一致，热部署后复跑上述 30 幅正常路径
结果一致。恢复默认 NEON 后帧池归零，五项 HTTP 检查通过。

## 12-01 v0.6.22 OpenList 1080p 全链复验

WanOS v0.6.22 默认 NEON，OpenList v4.2.10-2 的原版 FFmpeg 8.1.3。
输入 SHA-256 与 11-30 的 60 秒 H.264 样片一致，应用 FFmpeg 参数逐项相同。
工作机独立软解 1800/1800 帧及 30 个 HLS 分段，最低逐帧 Y/U/V PSNR 为
35.11/43.01/36.92 dB。视频 60.000 秒，音频 60.032 秒，起尾偏差为 21.33
和 10.67 ms。固定音轨的 598 个 100 ms 区间均通过，封装总码率为 11.05 Mbps。

整条容器命令墙钟 71.40 秒，约 0.840×，低于 1.3× 目标。命令前后一分钟
负载为 1.09 和 4.55，整机累计 CPU 用户态 78.82 秒、内核态 84.99 秒。
驱动交付 1800 帧，转换累计 31.29 秒，编码输入复制 1800 帧、累计 10.01 秒。
采样的最低 CmaFree 为 0 KiB，结束后帧池归零，五项 HTTP 检查通过。
不同负载的跨版本结果尚不足以量化驱动提速，见
[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)。

对同一输入另做两轮 4 秒阶段测量，仅第二轮启用 tracefs。两轮各交付 120/120，
从第 3 帧起输出散列存在差异，但相对同一软件参考的最低逐帧 Y/U/V PSNR 均为
35.73/43.01/36.96 dB。两轮视频均为 4.000 秒，音频均为 4.032 秒，起尾偏差
分别为 21.33 和 10.67 ms。无探针与有探针墙钟分别为 8.48 和 8.77 秒，
任务前一分钟负载分别为 1.16 和 1.74，尚不足以量化探针开销。

跟踪中 120 次图像命令均配对到编码 IRQ，另有两次序列及图像头命令。图像命令
入口至 IRQ 累计 2.141 秒，中位数 17.58 ms，包含提交寄存器的时间。输入准备
累计 0.842 秒，中位数 5.09 ms，驱动输入复制计数累计 0.805 秒。命令提交
函数本身累计 5.66 ms。跟踪无丢失，退出后帧池归零，五项 HTTP 检查通过。

## 12-01 v0.6.22 WMV3 尾帧复验

WanOS 的在役解码模块用单 CAPTURE 缓冲处理 320×240 Annex L 样片，
出队后延迟 20 ms 归还。初次解码及两次重开各交付 5/5，三次均以空 LAST
结束，再收到 EOS。两次分别在第 3 帧先停 OUTPUT 和先停 CAPTURE，已交付
帧与完整解码的对应帧一致。三次完整输出逐字节相同，PTS 按显示顺序匹配。

原版 FFmpeg 软解参考用时间戳直通导出五帧。硬解最低亮度 PSNR 为 72.24 dB，
最大 16×16 亮度块 MAD 为 0.109。各轮退出后帧池归零，五项 HTTP 检查通过。
早期语法样片的像素误差继续由 [#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17) 跟踪。

## 12-01 v0.6.22 WMV3 早期语法 70 帧复验

WanOS 在役 v0.6.22 解码模块的 SHA-256 为
`2034f00768031f5d6fc243c1462b00dcc75db6d61ca7b1b7187921349b52c4d2`。
单 CAPTURE 缓冲解码 640×384 Halo 2 Main 的前 70 帧，原流和 TTBLK
改写流各交付 70/70。PTS 与输入逐帧一致，两组均以空 LAST 结束，再收到 EOS。
原版 FFmpeg 严格软解按时间戳直通导出参考，原流与改写流的软解结果逐字节相同。

改写流 70 幅的可见 Y/U/V 全部与参考逐字节一致。原流只有首幅精确，
其余 69 幅都有 16×16 亮度块 MAD 超过 2，最大为 218.723。因此，Halo 2
的硬解误差同样来自早期 TTBLK 语法，改写后不再有剩余误差。

同轮的 352×288 WMV9 Complex 改写流在首个 OUTPUT QBUF 被现有
Simple/Main 档次检查拒绝，不交付图像，符合当前能力边界。退出后帧池归零，
五项 HTTP 检查通过。原件仅在本地归档。原生早期语法输入的兼容路径仍由
[#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17) 跟踪。

## 12-01 WMV3 早期语法长片段对照

在工作机扩大原流与 TTBLK 改写流的对照。原版 FFmpeg 按时间戳直通
导出逐帧 SHA-256。Simple、Main、Halo 2 Main、Complex 样片分别有
500、550、400、380 帧的 Y/U/V 与输出 PTS 完全一致。上述有界结果
在 FFmpeg 6.1.1 与 7.0.2 上一致。7.0.2 在读到截取的 Annex L 文件
末尾时另报 demux I/O 错误，计数和散列以已导出的指定帧数为准。

`niceday` 原流通过 480 帧软解，改写流从第 161 幅起出现像素差异，
输出 235 幅后严格软解报读位越界。保留早期 TTBLK，仅切换到正式版
的四运动矢量预测规则，在前 220 幅中同样从第 161 幅开始出现差异，
且 220 幅均与改写流逐字节一致。原生兼容需保留早期子块模式和四运动
矢量预测两项规则。固定厂商寄存器表与当前微码对照尚未定位到控制
这两项行为的接口。以上是工作机对照，原件仅在本地归档。
见 [#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17)。

较早的预测规则单变量对照中，`niceday`、Main 和 Simple 的 16、24、24 幅
原始像素均一致。扩大 `niceday` 的范围后，切换预测规则使第 161 至
220 幅全部出现差异，覆盖了短片段未达到的预测路径。

补充核对网心云 V2.5.1 已归档内核的 `amvdec_vc1_probe`。
格式 10（WMV3）和格式 11（WVC1）分别向 DOS `AV_SCRATCH_4`
（偏移 `0x2710`）写入 0 和 1，之后共用 `amvdec_loadmc(vc1_mc)`。
该符号的前 3293 个字与本项目 VC-1 微码的有效字逐字节一致，SHA-256 为
`6b4b4f2c4a09c897fe9efd6a58092f49b92a2c2affd43e0f5324036f54ed3573`。
固定 Hardkernel 的 `vvc1_init` 和当前驱动使用相同的格式选择值。这些
初始化路径中未见早期 WMV3 的独立选择值。原厂 `vvc1_dec_status` 在
`0xc0661484` 读取初始化写入的同一 MMIO 地址 `0xfe452710`，把寄存器值
原样写入状态结构。微码中 `0x9c4` 的直接读取位于字索引 1333
（`0x0649c402`），邻近画布表读取。该读取的完整控制流仍未确定，
状态回调也没有提供逐帧语法解释。原厂用户态送入微码的码流字节及其对
早期样片的解码结果仍待对照。
[固定 Hardkernel 实现](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/amports/vvc1.c#L823)

### 12-03 WMV3 四运动矢量补偿与尾帧复验

对 320×240 的早期 WMV3 Main 样片 `niceday`，在 TTBLK 改写上
补偿正式版四运动矢量预测与原预测的差值。日志定位 33 个块，其中
25 个有显式 MVD，6 个经 CBPCY 隐含运动，2 个在压缩 SKIPMB 平面
中标记为跳过。改写后用原版 FFmpeg 7.0.2 解码，前 480 幅可见 NV12
与原流软解逐字节相同，SHA-256 为
`31422e18ffd4c7606c304edcc9dc214e2b27702370d880b733572555954997b5`。

OneCloud S805 / Linux 5.15.79-meson 用在役 v0.6.25 解码模块
（`eafd44fc92c76ce29a661fcd086353f212e74958dda71f5a3ee052769dc68096`）
以单 CAPTURE、两个 OUTPUT 缓冲解码。截到第 480 包的输入交付 479 幅，
第 480 包已出队但对应 PTS 未交付，随后收到空 LAST 和一次 EOS。
加入同一源的后续 9 包后交付 489/489，PTS 全部匹配，收到 LAST 和一次
EOS。两次硬解前 478 幅的可见像素散列一致。489 包输入 SHA-256 为
`f34557be7d94404d82583d484ff3001e37afcf131e2002b65cf10d8754b5e99d`。
第 155–170 幅可见 Y/U/V 与软件参考的误差均通过，16×16 亮度块
最大 MAD 为 0.320。试验前后服务检查一致，默认 NEON，帧池归零。
全片硬件像素及通用早期语法兼容仍待验证。改写工具和原件仅在本地归档。
见 [#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17)。

### 12-03 WMV3 以 I 画面结尾时交付两个参考槽

从上述流的第 476 包关键帧开始，取 5 包与 14 包两组。5 包输入
SHA-256 为 `55c8a4c50e3b966581ec13bd799bed69e8cb0b0099339517f292ed4448756760`。
临时诊断模块复现 4/5。排空时有两个待交付参考输入，固件 LMEM
类型为 1，占用掩码为 `0x9`，旧槽为 3、新槽为 0。旧逻辑只交付
槽 0，导致末幅关键帧带上前一幅的 PTS。

正式候选仅在 Annex L 有两个待完成参考输入且占用位确认两个不同槽时，
沿用旧槽、新槽的交付顺序。模块 SHA-256 为
`53ba2535a85a8f697f4a0f65b641a668a4fd7b326ceeb7c6007f35d42c3ffcd1`。
单 CAPTURE 缓冲下，5 包和 14 包均全数交付，短组散列和 PTS 与长组
对应图像一致，两组均收到 LAST 和一次 EOS；随后以同一 `53ba2535...` 模块
补测该长段完整 480 包输入，实际交付 `EOS frames=480 resolutions=1`，
仅收到 1 次 `DQEVENT type=2`，480 帧 NV12 散列与 PTS 均与参考组逐帧一致，
`dmesg` 无新增异常。既有 320×240 与 640×480
Main、同一会话排空后续播、Advanced 样片分别交付 5、10、20、15 幅，
整组 NV12 散列均匹配归档。试验后恢复在役 v0.6.25，帧池归零，服务
状态一致。通用早期语法支持继续由 [#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17)
跟踪。

## 12-01 并行转换与编码预拷贝候选

OneCloud S805 / Linux 5.15.79-meson 临时加载基于 `a2d5a84` 的工作区候选。
解码器在大尺寸、无裁剪的 MMAP 帧上按页边界并行转换。H.264 编码器在
当前图像命令运行时将下一幅已排队的 MMAP 图像拷入另一张暂存面，在结束
当前 M2M 任务前等待拷贝完成。备用面分配失败时回退到单张暂存面。

候选解码模块 SHA-256 为
`099a72f5658265c5b96ad68e1c5d60bf85868d3de38ba0c1219b23bc73e75c25`，
编码模块为 `7a02035f92ef7f060ec2e5103967d495ae2b7072a86cce0f9bc260015d2395b9`。
OpenList 的原版 FFmpeg 8.1.3 使用 1080p H.264/AAC 固定样片的前 10 秒。
工作机独立软解候选全部 5 个 HLS 分段，得到 300/300 帧。最低逐帧
Y/U/V PSNR 为 35.73/43.01/36.92 dB，音视频起尾偏差为 21.33/5.33 ms。

在役 v0.6.22 和候选墙钟分别为 20.38/19.41 秒，候选约 0.515×。
两轮起始一分钟负载分别为 2.34/6.17，最低 CmaFree 均为 0 KiB。
候选仍出现 CAPTURE 缓冲耗尽提示。单轮对照不足以确认稳定提速，
完整 60 秒应用链与 1.3× 门槛仍待验收。测后恢复 v0.6.22 默认 NEON，
帧池归零，五项 HTTP 探测通过。原件仅在本地归档。
见 [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)。

## 12-01 CAPTURE 缓冲等待跟踪

OneCloud S805 / Linux 5.15.79-meson 临时加载基于 `a2d5a84` 的工作区候选，
解码模块 SHA-256 为 `810dc8ee15a499c9f9186e8dfec9a8458762d4dfc12d96d58769c5d0875e1fbc`。
固定 `1920×1088` H.264 样片 SHA-256 为
`f653b585622d8daecbfb73b6ac0dd5227c27071671c50f3b7f449edb675c9c56`。
直接 V4L2 客户端用 8 个 CAPTURE 缓冲和一个延迟归还 20 ms 的
CAPTURE 缓冲各解码 36/36 帧。两组逐帧散列均匹配工作机原版
FFmpeg 软解参考，PTS 和 LAST/EOS 完整。

按同一图的首次等待和随后取得缓冲配对，8 缓冲组有 12 幅等待，
单缓冲组有 35 幅等待，两组全部恢复交付，跟踪未丢事件。该对照
使用 V4L2 直连客户端和逐帧校验，应用负载下的吞吐与历史
299/300 的因果关系仍待验证。测试后恢复 v0.6.22 默认 NEON，
帧池归零，五项 HTTP 探测通过。原件仅在本地归档。
见 [#5](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/5)、
[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)。

同一候选以 OpenList 的原版 FFmpeg 8.1.3 跑固定 1080p H.264/AAC
样片的前 4 秒。高负载一轮用时 30.18 秒并出现 CAPTURE 耗尽提示。
解码器 128 次取得缓冲均成功，用户态最多同时持有解码 CAPTURE 的
7/24 个缓冲，编码端曾持有全部 4 个 CAPTURE 缓冲。

随后仅调整编码端 `num_capture_buffers`，同次加载按 4、8 顺序对照，
分别用时 8.08、8.00 秒。起始一分钟负载为 2.97、3.04，编码端两轮
最多均持有 3 个缓冲，无耗尽提示。三轮完整输出各 120/120 帧，最低
逐帧 Y/U/V PSNR 均为 35.73/43.01/36.96 dB，音视频时间线通过。
增大队列对高负载耗尽的影响以及 60 秒吞吐仍待验证。

重查同三轮的编码 OUTPUT 事件，每轮均只有索引 0 在用，第二幅
未在前一幅出队前排入，候选预拷贝在这些运行中无法重叠 HCODEC。
三轮各有 119 对按索引和 PTS 匹配的 QBUF/DQBUF，高负载轮累计
16.23 秒，两轮短对照累计 3.47、3.32 秒。该区间包括驱动工作、
硬件等待和用户线程唤醒。短对照另有 1.06、1.33 秒发生在一次
出队至下一次排队之间，此时编码 OUTPUT 队列为空。

## 12-01 GE2D 受控超时后重载

候选 GE2D 模块 SHA-256 为
`199889899cbfeee73865ce4d20abeeb6ee373603cee11fed774e88068faa832d`。
临时加载后，`1920×1088` NV12 复制 4/4 的全部可见像素和时间戳通过。
将命令等待阈值压到 1 µs 后，驱动记录 `-ETIMEDOUT`，客户端收到
ERROR；调回 100 ms 后新作业仍返回 ERROR。卸载并重载 GE2D 后，
相同复制重新通过 4/4。测试后恢复 v0.6.22 默认 NEON、帧池归零，
五项 HTTP 检查通过。真实 DMA 停滞的停机和恢复仍待验证。
见 [#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)。

### 12-03 GE2D 隔离后拒绝启动新队列

在 WanOS 上临时加载候选 GE2D 模块（SHA-256
`bb869d31ee099e3c712a0a921d2d665e086aed7a0b709b523d4a2fd6325889bd`），
先验证 1920×1088 NV12 原尺寸复制 3/3。将命令等待阈值设为 1 µs 后触发
`-ETIMEDOUT`。调回 100 ms 后，新会话的 OUTPUT `STREAMON` 返回
`EIO`。重载同一模块后，NV12 复制再通过 3/3 帧的可见像素和时间戳比较。
随后恢复在役 v0.6.25 和默认 NEON，试验前后服务检查一致，解码帧池归零。
主机回归覆盖两种队列的隔离检查。真实 DMA 停滞后的恢复仍待验证。
[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)

### 12-03 连续 CAPTURE 导出与共享转码复验

OneCloud S805 / Linux 5.15.79-meson 临时加载 `fc1da61` 的模块，启用
`capture_ge2d=1 capture_contiguous=1`。解码、编码、GE2D 模块的
SHA-256 分别为
`dd007ef0b2eda0c23aed660a13c3c0207bd2380719b6056f2846b773664c1f2c`、
`88c77911baf6db9251f2f463ab31c10acf3b59c0bbef1147603e35a14165d9ea` 和
`bb869d31ee099e3c712a0a921d2d665e086aed7a0b709b523d4a2fd6325889bd`。
固定 1920×1080 H.264 和 HEVC 输入的 SHA-256 分别为
`049b4623279834caeeadb6e92c4c633331f7f96e4bf5df091afff0e4b9a3828c` 和
`f83e96552d14d4dee3bf359093c8a481e42fd96b8e94e07901b158ee99703b36`。

直接 V4L2 客户端以两组 CAPTURE 缓冲交替出队，延迟 10 ms 归还。
解码 CAPTURE 以 `EXPBUF` 导出 NV12M 两平面，编码器以 DMA-BUF 导入。
H.264 和 HEVC 分别复验 1280×720 与非等比 768×576。两种 STREAMOFF
顺序各在第三幅停止 H.264，再重新打开设备。六轮完整会话各通过 12/12，
PTS 与输入一致，均收到最终 LAST 和一次 EOS。每轮 GE2D 直写及编码直读
均增加 12，解码中转复制耗时和编码复制计数无增量。

工作机按设备记录的 SHA-256 核对码流，再用原版 FFmpeg 完整软解。
最低逐帧 Y/U/V PSNR 分别为 40.08/41.49/40.78 dB。四组首次完成耗时
0.479–0.568 秒，两次重开为 0.477 和 1.488 秒，两轮最低采样
`CmaFree=0`。这些是有界 V4L2 链路数据，完整应用吞吐、持续负载余量
及实际 DMA 停滞恢复仍需证据。

试验中间歇出现 SSH 超时。分批取回的日志确认试验和独立回退均完成，
恢复在役 v0.6.25 默认 NEON、帧池归零，设备端试验前后服务检查相同。
所查内核日志无新增分配失败、看门狗或 GE2D 命令错误。SSH 波动原因
尚未确定。见 [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)、
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14)。

同一组 `fc1da61` 模块补测 H.264 1920×1080 → 480×270 和带左上
偏移裁剪的 HEVC 1920×1088 → 948×532，后者可见源为 1896×1064，
输入 SHA-256 为
`68cd3641c0fa284761c043cbafa8121dbedbec5944a81f48191398b384377dd9`。
两组均交付 12/12，PTS、LAST 和单次 EOS 通过。GE2D 直写与编码器
直接读入各增加 12，复制计数无增量。原版 FFmpeg 独立解码后与
软解和缩放参考比较，最低逐帧 Y/U/V PSNR 分别为
37.90/38.82/35.75 和 37.99/42.13/41.08 dB。最低采样空闲 CMA
分别为 192 和 60 KiB。试验后恢复 v0.6.25 默认 NEON，帧池归零，
服务探测与试验前一致。原件仅在本地归档。

### 12-03 独立 GE2D 裁剪协商

OneCloud S805 / Linux 5.15.79-meson 上，在役 v0.6.25 的独立 GE2D
通过 854×480 原尺寸纹理复制。目标为 64×48 时，旧模块拒绝对
854×480 先设 CAPTURE，也拒绝先将源裁至 160×96。候选模块 SHA-256 为
`af0cb71fca797963bf2b61d3793cbb1c63e7f0fb94935c6c81fcb4c3a995c2c4`。
候选在左上偏移 (2, 4) 的同一裁剪下，MMAP 和 DMA-BUF 各交付 3/3 幅，
所有可见 Y/UV 与预期常量值一致，时间戳通过。160×96 原比例纹理裁剪
的全部可见像素也通过，38×48 的超限缩放返回 `EINVAL`。
在役模块、默认 NEON、空解码帧池和测试前服务状态均已恢复。原件仅在
本地归档。该轮验证独立 GE2D，解码器 CAPTURE 缩放另见
[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)。

## GE2D 导入 DMA-BUF 重新排队

在 OneCloud S805、Linux 5.15.79-meson 上用一个 DRM DMA-BUF CAPTURE
缓冲解码 320×192 H.264，保持原缓冲 stride，将 COMPOSE 设为 176×112。
每次出队后经 DMA-BUF CPU 同步写入两平面的行尾和对齐尾部，再排回同一
缓冲。旧候选在第 2 帧返回写入的 `0xa5`。逐幅清零的候选完整直写
10/10，所有填充字节为零，整帧散列逐帧匹配未写入哨兵的基线。
PTS、LAST、EOS 均通过，工作机独立双线性参考的最低 Y/U/V PSNR
为 33.02/57.69/57.32 dB。

基线与候选 VDEC 模块 SHA-256 分别为
`810dc8ee15a499c9f9186e8dfec9a8458762d4dfc12d96d58769c5d0875e1fbc` 和
`210a5a36ee815a905c218ab2056a6a5be42b4c544128cf0180666c5e300ec6d7`。
输入 SHA-256 为
`7f3044811097d06a98fa3c4e1bb3bfb5e1bc37ae1d9e32189d6265046384e8b4`。
试验后恢复在役 v0.6.22 默认 NEON、帧池归零，五项 HTTP 检查通过。
逐幅填充的全链吞吐影响待测，原件仅在本地归档。
见 [#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) 和
[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)。

## H.264 峰值预算超限时的 drain

在 OneCloud S805、Linux 5.15.79-meson 上，用直接 V4L2 客户端提交
一幅 640×368 NV12M，设置 1 KiB CPB，并在编码期间发出 STOP。超预算后，
在役 v0.6.22 和临时候选的 CAPTURE 出队均返回 `EIO`。在役版随后仍接受
STOP 且发出 EOS。候选的后续 STOP 返回 `EIO`，事件队列为空。

两个版本在同一文件描述符上 STREAMOFF/ON，将 CPB 改为 256 KiB 后，
都交付一幅有效码流，PTS、LAST 和 EOS 通过。两份 233,258 字节的码流
逐字节一致，工作机用原版 FFmpeg 严格软解得到一幅。候选编码模块的
SHA-256 为 `811a7e23729a77633a8429be1140a6f40452cd42ebb05562fb1f0383f7381649`，
在役模块为 `ed466c50560eb07e7b41a451a47c49c8e5c845cf9270bc77ad7a737c0b2c87f0`。
试验后恢复 v0.6.22 默认 NEON，帧池归零，五项 HTTP 检查通过。
原件仅在本地归档。见 [#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)。

## H.264 残差阈值与宏块 QP

在 OneCloud S805、Linux 5.15.79-meson 上以临时编码模块对照
640×360 NV12M 运动和场景切换样片。模式为 30 fps、GOP 60、VBR
目标 500 kbps、QP 20–32。表中的码率取末 30 帧，亮度 PSNR 按
全部 60 帧计算。十组各通过 PTS、LAST/EOS 和原版 FFmpeg 严格软解
60/60 帧。

| P 帧残差舍弃设置 | 运动 kbps / Y PSNR | 场景切换 kbps / Y PSNR |
| --- | ---: | ---: |
| 厂商阈值 | 1188.0 / 35.93 dB | 2268.6 / 36.28 dB |
| 中档阈值 | 1208.1 / 35.65 dB | 2251.9 / 36.02 dB |
| 高档阈值 | 968.5 / 32.96 dB | 2139.1 / 32.76 dB |

残差试验只调整 `IGNORE_CONFIG` / `IGNORE_CONFIG_2` 中厂商标注的
P 帧系数阈值。三个配置中，普通单系数阈值为 2/4/8，其他阈值为
1/2/4，`IGNORE_CONFIG_2` 的单系数阈值为 5/8/14。IDR 使用厂商值。
高档阈值降低了两条样片的码率，画质下降且均未达到 500 kbps。

第二项保持厂商残差阈值。在 `P_MB_QUANT_CONFIG` 单独设置目标
18 bit/宏块，上限 32、下限为帧 QP 减 6 后限制在 20–32。
运动和场景切换的码率分别由 1187.9 和 2268.6 上升到 1398.9 和
2328.9 kbps，平均亮度 PSNR 从 35.93 和 36.28 降至 14.26 和
14.03 dB。第一幅 P 帧亮度已降到 29.10 和 28.19 dB。原版
FFmpeg 的宏块 QP 诊断观察到 10–51 的值，超出写入范围。
两项试验改动均未纳入驱动。

残差和宏块 QP 候选模块 SHA-256 分别为
`770f0fbfe12023cae82eb8ae51da09b47a49dd2a176c29ae51c3dfbb4a6010a1`、
`73570cdd6c247a8e25c6a77d77a7be205ed10b32b31b28b44c1ba7a93d7b98e5`。
两轮均恢复 v0.6.22 默认 NEON，帧池归零，五项 HTTP 检查通过。
原件仅在本地归档。见 [#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)。

## RealVideo RM 分包往返与微码对照

工作机从 FATE 的 `rv30.rm` 和 `spygames-2MB.rmvb` 各取 96 个
视频包。按原版 FFmpeg 6.1.1 解复用输出的 slice 偏移拆分，每个
slice 重建一个版本 0 RM 数据包。原版 FFmpeg 再次解复用后，两条
流的 96 个视频包逐字节相同。第一条有 23 个多 slice 包，最多
8 个 slice，第二条 96 个均为多 slice 包，最多 9 个 slice。
两条流各前 80 幅的 Y/U/V 散列和展示时间戳完全一致，样片包含
I/P/B 图像。每条流的验证原型都拒绝了 7 种无效 slice 表，包括截断、
首偏移非零、偏移重复和超出负载范围。
[FATE 样片](https://fate-suite.ffmpeg.org/real/)

RV8 样片的 codec extradata 声明了两组备用尺寸，检查的 96 个包
均使用基础尺寸索引。厂商 `vreal_init()` 经 LMEM DMA 提交尺寸表，
按四个 16 位字一组反转写入顺序。这一对照仍需实际使用备用尺寸
的 RPR 样片、S805 解析器写入 FIFO 的字节和原生 drain/STREAMOFF
证据。
[固定厂商驱动](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/amports/vreal.c)

固定 Hardkernel 源码的 GPL-2.0-or-later 微码声明含 3352 个
RV8 字和 3310 个 RV9 字。下表比较完整声明数组的 ARM 小端字节
与前述已核验网心云 V2.5.1 内核中等长符号区间。两版分别有
1525 个 RV8 字和 1515 个 RV9 字不同。

| 微码 | Hardkernel SHA-256 | V2.5.1 SHA-256 |
| --- | --- | --- |
| RV8 | `c7cfb42bf27d0b91e7fd205342cdd636d0feb37cd32c57d9bec167f17ac386be` | `422595c45bc6a3dc26f10305a0c4cab3cfbda6a5d18ca72b55cc0827f8853b94` |
| RV9 | `5a54615cf755724c3450a4ddccebf4f67167d731829b199ff05df4723477eea5` | `411632ec9a7a4bc8bffe87d1d0471eae4d3d1dfc07817ed77bc3a27434fe74e1` |

原件仅在本地归档。以上是主机分包、软件解码与微码身份验证，
驱动尚未开放 RealVideo。继续跟踪 [#27](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/27)。

### RV30 备用尺寸选择

工作机用原版 ffprobe 6.1.1 解复用。关闭流信息探测以保留容器声明尺寸，
同时读取每个视频包首 slice 的 RPR 索引。常规探测会用首幅解码尺寸更新
流尺寸，掩盖 RPR 选中的尺寸与容器声明之间的差异。

| 样片 | 容器尺寸 | 首 slice RPR 索引 | 选中尺寸 |
| --- | --- | --- | --- |
| `rv30.rm` | 352×240 | 0，109 个包 | 352×240 |
| `rv30_cmsg24_test.rmvb` | 516×384 | 3，791 个包 | 352×288 |
| `BQOBD-Vindicator_RM01.rm` | 640×480 | 1，4945 个包 | 320×480 |

两条非零索引原片各自只使用一个尺寸。将 `rv30_cmsg24_test.rmvb`
的第三组 RPR 尺寸从 352×288 改为 320×240，只改变两字节。工作机
原版解码器报告 791 幅均为 320×240，且出现帧内预测错误。该改写
仅用于验证选择路径。原片和改写片的证据已校验归档。
[RPR 检查工具](../scripts/rm-rpr-scan.py) ·
[FATE 样片](https://fate-suite.ffmpeg.org/real/)

固定厂商 `rmparser.c` 将用户态 RM 字节提交给 `PARSER_FETCH`，
将 `PARSER_SEARCH_MASK` 设为 0，并设置音视频 stream ID。VIFIFO
里的字节仍未直接观测。厂商 RV8 另将重排后的尺寸表送入 LMEM，
写入 COUNT=10 和 CTRL=0xd978。尺寸表的用户态传递见下一节。当前
未注册 RV30/RV40，仍需有效的流内尺寸切换样片和实机输出与排空验证。
[固定 RM 解析器](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/amports/rmparser.c) ·
[#27](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/27)

### 12-03 网心云 V2.5.1 RM 字节路径与 RV30 尺寸表参数

以已校验的 V2.5.1 `system.ext4`（SHA-256
`c5815b661194dd3f74a3aa1d3e4e898c7daf31504bf49d8ae12046ab669622e0`）
和重建内核（`f91ab091019c6f00e35d663909287c33467534790c87bc63acbbf30cd5a15cc0`）
只读核对。`kplayer`、`libamplayer.so`、`libamcodec.so` 与前节相同，
`libavformat.so.53.11.0` 为
`c2296140199277be6e3325c803704fec9cf06918de4dcd5c7b55f63284ebacc5`。

内核 `rmparser` 只做转发。`rmparser_write`（`0xc065bbb0`）把用户
缓冲区原样复制到 `fetchbuf`，写 `PARSER_FETCH_ADDR` 和
`(7 << 27) | len`，单次最多 64 KiB；`rmparser_init` 把
`PARSER_VIDEO_START_PTR` 指向 VIFIFO、清 `PARSER_SEARCH_MASK`，
`rm_set_vasid` 写 `(aid << 8) | vid`。这些与固定 Hardkernel
`rmparser.c` 逐项一致。因此内核不解析 RM 包，也不重排切片；
parser 硬件收到的就是用户态提交的字节，VIFIFO 内容由硬件路径产生。

用户态没有重新封装 RM 容器。OEM `libavformat` 的
`ff_rm_parse_packet`（`0xa19f4`）为视频包生成
`[count-1][{u32 1, u32 offset} × count][slice 字节]`，与仓库工具
已复验的 FFmpeg 切片表相同。`libamplayer.so` 的 `write_av_packet`
（`0x18fdc`）把该包的 data/size 经 `codec_write` 写到
`/dev/amstream_rm`。实机实验应写这些 FFmpeg 解复用后的包字节，
不需要重建版本 0 RM 数据包。

RV30 使用硬件格式 8。`libamplayer.so` 的 RM 初始化（`0x2276c`）
生成 `dec_sysinfo`：`extra = extradata[1] & 7`，
`param[0] = ((width >> 3) - 1) << 8 | ((height >> 3) - 1)`，
`param[i] = ((extradata[6+2i] - 1) << 8) | (extradata[7+2i] - 1)`，
经 40 字节 `AMSTREAM_IOC_SYSINFO`（`0x4004530a`）交给内核。
`vreal_init`（`0xc066f2e8`）取 `n = RPR_size[extra+1]`，复制
`1 << n` 个 16 位字，按每 4 个字倒序写入 `pic_sz_tbl`，再写
`LMEM_DMA_COUNT=10`、`LMEM_DMA_CTRL=0xd978`；`0xd978` 等于固定
源码的 `0xc178 | (3 << 11)`。未被复制的源字来自未初始化栈，不应
作为实验依据。

`scripts/rm-rpr-scan.py` 现同时输出 `vendor_extra`、
`vendor_size_words` 和 `vendor_lmem_words`。三个样片的参数表：

| 样片 | extra | size words | 复制字数 |
| --- | ---: | --- | ---: |
| `rv30.rm` | 2 | `2b1d 3f2b 2b1f` | 4 |
| `rv30_cmsg24_test.rmvb` | 3 | `3f2f 3f33 2b23 5747` | 4 |
| `BQOBD-Vindicator_RM01.rm` | 4 | `4f3b 4f77 4f3b 3b2b 271f` | 8 |

未决：`LMEM_DMA_COUNT=10` 的单位（按 32 位字计为 40 字节，超过
24 字节表；也可能按 16 位字计为 20 字节）、parser 硬件是否按上述
切片表拆包，以及实机 VIFIFO 字节和流内尺寸切换输出。当前仍未
注册 RV30/RV40。
[RM 工具](../scripts/rm-rpr-scan.py) ·
[#27](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/27)

## 1080p 编码连续行拷贝对照

OneCloud S805 / Linux 5.15.79-meson 临时使用编码模块
`cf392d87ca390c32d663474f9d6c8e1fd0974bc0d05e2303c26bb18a549d5eab`。
同一模块切换普通 `memcpy` 和分块 NEON 拷贝。运动样片为 1920×1080、
30 fps、固定 QP 28、GOP 30，NV12 单平面和双平面各跑 60 帧。
原始 NV12 参考 SHA-256 为
`f29198b9a1c0bd7e1848f541a413fe2cc4d1b6c5865b8ef839ab5f4faed2c98d`。

首对照普通拷贝与 NEON 的 `copy_ns` 增量分别为单平面
210.47/308.31 ms、双平面 248.38/251.07 ms，每组 60 帧。
第五组客户端完整交付 60 帧，SSH 会话在该组写出计数前中断。
取回的五组码流均通过 PTS、LAST/EOS 和原版 FFmpeg 严格软解
60/60 帧，最低逐帧 Y/U/V PSNR 为 38.11/46.38/38.41 dB。
完成计时的组未测得拷贝收益，候选仅用于本次隔离试验。

Tailscale SSH 报告子进程段错误，守护进程日志记录本次会话退出
码为 1，取回的内核日志未确认故障进程。试验中断后恢复服务成功
恢复 v0.6.22，启动标识一致，帧池归零，五项 HTTP 检查通过，
恢复定时器已清理。随后对试验模块、测试客户端、`timeout` 和
`tailscaled` 的普通读取与 `O_DIRECT` 读取均无字节差异，
其中前两项同时匹配主机原始 SHA-256。故障时的进程内存与字节
未取得，原件仅在本地归档。
见 [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7) 和
[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34)。

## GE2D 独立 UV 步长

OneCloud S805 / Linux 5.15.79-meson 使用在役 v0.6.22 GE2D 模块
`047a270d3575675e23aff9fa2385a25b64c47b556dd6f14b56fc3321d065a2c7`
复现了 `S_FMT` 返回与请求不同的 NV12M UV 步长。候选模块
`d171076d45607db16937457b3b37574297a98594c49cc305cd9761f9d59707ab`
为各平面计算步长和容量，并在无缩放的独立 UV 命令中使用该平面的
canvas 步长。

源为 384×96，Y/UV 步长为 384/448 字节。MMAP 原尺寸复制的目标
为 384/512 字节，6/6 幅全可见像素精确匹配。DMA-BUF 裁剪及 3:2
缩放到 256×64 的目标为 256/320 字节，两组各 6/6。裁剪逐像素精确，
缩放的移动 UV 条纹通过独立三角滤波参考，单字节误差门槛为 3。
三组均通过 payload、序号和时间戳检查。主机回归同时覆盖
YUV420M 的 Cb/Cr 独立容量。本次实机仅检查 NV12M。

试验后恢复 v0.6.22 默认 NEON，帧池归零，启动标识一致，五项 HTTP
检查通过。原件仅在本地归档。见
[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)。

## GE2D 三平面转换与原生色度采样

OneCloud S805 / Linux 5.15.79-meson 将 384×96 YUV420M、YVU420M
分别转换为 NV12M。源 Y 与两个色度平面的步长为 384/224/256 字节。
独立步长候选 `d171076d45607db16937457b3b37574297a98594c49cc305cd9761f9d59707ab`
在 1:1 转换和裁剪的首个 UV 字节均出现差异，两组 3:2 缩放通过。
寄存器回归复现 1:1 命令仍启用水平和垂直的色度重采样配置。

修复模块 SHA-256 为
`23b35b3d348a93ba8fe66ccd5f47aa0159c3f132b3ef4f9c686716028f8c5d7c`。
1:1 平面转半平面沿用独立 Y/UV 命令，UV 使用原生半分辨率网格。
两种格式各三组，每组 6/6 幅，共 36/36。

- MMAP 原尺寸转换完整匹配可见字节，目标 Y/UV 步长为 384/448。
- DMA-BUF 裁剪到 256×64，偏移为 (2, 4)，目标步长为 256/320，
  全可见字节精确匹配。
- DMA-BUF 缩放到 256×64，目标步长为 256/320，Cb 和 Cr 采用
  互补移动条纹，均通过独立三角滤波参考的单字节误差门槛 3。

六组的 payload、序号与时间戳均通过。两轮结束后恢复 v0.6.22
默认 NEON，帧池归零，启动标识一致，五项 HTTP 检查通过。
原件仅在本地归档。见 [#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)。

## GE2D 半平面 Cb/Cr 色序转换

OneCloud S805 / Linux 5.15.79-meson 使用不同 Cb 和 Cr 图案测试
NV12 与 NV21 双向转换。上一轮三平面修复模块
`23b35b3d348a93ba8fe66ccd5f47aa0159c3f132b3ef4f9c686716028f8c5d7c`
在两个方向的原尺寸转换、裁剪及单平面到多平面转换均出现首字节
色度误差，两组 3:2 缩放通过。

修复模块 `6826fea75e00b90319c021b192d81811010a7fee1127b275ae6be96d238b5a87`
将不同色序的半平面互转加入独立 Y/UV 命令路径。源为 384×96，
多平面源 Y/UV 步长为 384/448 字节。八组各 6/6 幅，共 48/48。

- NV12M 与 NV21M 双向原尺寸转换，目标步长 384/512，逐像素一致。
- 两个方向分别裁剪及缩放到 256×64，采用 DMA-BUF 和目标步长
  256/320。裁剪偏移为 (2, 4)，通过逐像素检查。缩放使用
  互补 Cb/Cr 条纹，通过独立三角滤波参考的单字节误差门槛 3。
- NV12 到 NV21M、NV21 到 NV12M 的原尺寸转换，目标步长
  384/448，逐像素一致。

全部通过 payload、序号和时间戳检查。两轮结束后恢复 v0.6.22
默认 NEON，帧池归零，启动标识一致，五项 HTTP 检查通过。
原件仅在本地归档。见 [#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)。

## GE2D 半平面旋转和翻转

OneCloud S805 / Linux 5.15.79-meson 上，前轮模块
`6826fea75e00b90319c021b192d81811010a7fee1127b275ae6be96d238b5a87`
通过 GREY 的 90°、180°、270° 变换。用相同方向参考检查时，
NV12M 的三个旋转角度和 NV21M 的水平、垂直翻转均出现 UV 字节偏差。
寄存器回归显示同格式变换走了带色度扩展的单命令路径。

修复模块 `53573726db291cae9c804d491e49a53a4c9f41d4ed54df9b6266642fbd52adf3`
在各自采样网格上变换 Y 与 UV，两条命令共用一次复位。用 128×96
源图案复测 10 组，每组 3/3，共 30/30。除上述八组外，还复测了
DMA-BUF NV12M 到 NV21M 的 90° 加水平翻转，以及反向的 270°
加垂直翻转。两组均从 (2, 4) 裁剪 96×64 后输出 64×96。
全部可见字节、payload、序号与时间戳均匹配独立参考。

基线与修复两个有效轮次均恢复 v0.6.22 默认 NEON，帧池归零，
启动标识一致，五项 HTTP 检查通过。原件仅在本地归档。
见 [#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)。

## GE2D STREAMON 拒绝后重试

OneCloud S805 / Linux 5.15.79-meson，源码以 `a2d5a84` 为基线，
试验模块 SHA-256 为
`b0766f0a0577bbab35585b2d948c7f4c2886315c1441693fd21482174a10e4de`。
主机回归在旧回调中检出启动失败后遗留的 M2M 就绪缓冲。修复后，
混合格式或缩放尺寸校验失败时，将本侧缓冲以 `QUEUED` 归还 vb2。

用 128×96 NV12M 纹理分别测试 MMAP 与 DMA-BUF，并分别让 OUTPUT
和 CAPTURE 最后启动。每组预排队，启用不兼容的常量混合后，连续两次
`STREAMON` 均返回 `EINVAL`，`QUERYBUF` 仍报告已排队，未标记完成
或错误。恢复复制模式后在同一文件描述符重试，无需重新 QBUF。
四组各 3/3，共 12/12 帧，可见 Y/UV 字节、payload、序号和时间戳均
通过。试验期间内核日志无新增条目。

试验后恢复 v0.6.22 默认 NEON，启动标识一致，恢复定时器已清理，
帧池归零，五项 HTTP 均 200。原件仅在本地归档。真实 DMA 停滞后的
复位与缓冲释放仍待硬件验收。见 [#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)。

## 解码源尺寸来回切换时复用 CAPTURE

OneCloud S805 / Linux 5.15.79-meson，源码以 `a2d5a84` 为基线。
用 FFmpeg 的 libx264 生成无 B 帧 H.264 纹理样片，按
320×240 → 256×144 → 320×240 拼接，每段 8 帧。首段保留
320×240 的 CAPTURE 布局并设 COMPOSE 为 176×112。两个切换点
均读完旧段 LAST，保留 OUTPUT 和同一文件描述符，停 CAPTURE
后重新排入原来的两个 MMAP 缓冲，无需再次调用 S_FMT 或 REQBUFS。

旧解码模块 `210a5a36ee815a905c218ab2056a6a5be42b4c544128cf0180666c5e300ec6d7`
在第三段重新应用了 176×112。修复模块
`c88af838c198b181f3cf89db9d44dbde935ff1f777c5b4a0fe3b5722c935d8fe`
在不同源尺寸的 CAPTURE 容量检查成功后清除过期选区，第三段
G_FMT 和 COMPOSE 均为 320×240。本源的显式协商和容量拒绝后
重试由主机回归覆盖。

修复轮 24/24 帧和三段独立硬解参考逐字节一致，含 padding。
后两段的可见 Y/UV 共 16/16 帧与原版 FFmpeg 软解逐字节一致。
补测使用相同的尺寸序列与选区，覆盖 H.264 导入 meson-drm DMA-BUF、
HEVC MMAP 和 HEVC 导入 DMA-BUF。三组各 24/24，前后缓冲复用后
G_FMT 与 COMPOSE 均报告当前源尺寸。每种编码的两种缓冲方式逐字节
一致，HEVC 两个原尺寸段各 8/8 与原版 FFmpeg 软解一致。

四组共 96/96 帧，各组的 PTS、两次源切换 LAST 和最终 LAST/EOS
通过。另用 H.264 将首段的实际缓冲布局设为 256×144。旧模块
在第三段再次采用该布局。修复模块报告 320×240，并以 `EINVAL`
拒绝原缓冲。应用保留 OUTPUT 和同一文件描述符，按新尺寸重建
CAPTURE 后，整轮 24/24 帧与各段参考逐字节一致，PTS 和
LAST/EOS 通过。

三轮均恢复 v0.6.22 默认 NEON，帧池归零，启动标识一致，
五项 HTTP 均 200。原件仅在本地归档。真实 DMA 停滞后的恢复
仍待硬件验收。见 [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)。

## WMV3 Annex L 排空后继续解码

OneCloud S805 / Linux 5.15.79-meson，使用正式语法的 WMV3 Main
样片 320×240（5 帧，含 B 帧）和 640×480（10 帧）。每次以单个
CAPTURE 缓冲完整排空一段，收到 LAST 和 EOS 后在同一文件描述符
发出 `V4L2_DEC_CMD_START`，两侧队列保持开启。第二段从同一样片的
关键帧开始，只提交 Annex L 帧包。v0.6.22 在第二段仍正常退回
OUTPUT，但两组分别只交付了总计 5/10 和 10/20 帧。

基于 `a2d5a84` 的候选解码模块 SHA-256 为
`9f97edc46c8c5476895153eddd2206dab7efa8f48de5484487f79db3947f2094`。
固件重启后，由驱动在首包补发已缓存的序列信息。两组分别交付
10/10 和 20/20 帧，每段完整缓冲与各自的独立硬解逐字节一致。
两次空 LAST/EOS 及两段显示顺序 PTS 均通过。640×480 的可见
Y/U/V 与原版 FFmpeg 软解逐字节一致。320×240 保留基线的像素
差异，最低 Y/U/V PSNR 为 72.24 / ∞ / 87.95 dB，最大 16×16
亮度块 MAD 为 0.109。Annex G 的 SA00040 对照 15/15 帧与软解
逐字节一致。

试验后恢复 v0.6.22 默认 NEON，帧池归零，启动标识一致，五项
HTTP 均 200。原件仅在本地归档。本轮覆盖关键帧恢复，跨排空边界
继续使用既有参考帧及早期 WMV3 语法仍待验证。
见 [#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17)。

### WMV3 跨排空边界的预测帧

在同一 640×480 Main 样片（1 帧 I、9 帧 P）的第 5 帧后排空，
收到 LAST/EOS 后发出 START。第 6 帧为依赖前段图像的 P 帧。
保持同一文件描述符和 CAPTURE 缓冲。连续解码的 10 帧可见
Y/U/V 与原版 FFmpeg 软解逐字节一致。以下各轮均交付 10/10 帧，
PTS 与连续解码一致，第 1 至 5 帧也逐字节一致。

| START / drain 路径 | 第 6 至 10 帧中有差异的帧数 | 最大 16×16 亮度块 MAD |
| --- | ---: | ---: |
| 重启固件并补发序列信息 | 5/5 | 136.684 |
| 保留固件状态，仍送 EOS 码，两轮 | 各 3/5 | 0.992、1.961 |
| 保留固件状态并省略 EOS 码 | 3/5 | 1.961 |

两轮保留固件状态使用同一模块（SHA-256
`069cd1e144793c8ad410583862d2eba1485d6ca4dcc349c3936100bb5321567e`），
但有差异的字节数发生变化。省略 EOS 码的模块 SHA-256 为
`082ab24b7ecbc289f75f37d12a5d64d9931e939250f3b20ce40fdda94aa6e14f`。
两种试验仍有像素偏差，跨排空的参考帧保留尚未通过验收。
两轮均恢复 v0.6.22 默认 NEON，帧池归零，五项 HTTP 均 200。
原件仅在本地归档。

### WMV3 跨排空恢复修复验收

S805 / Linux 5.15.79-meson，候选以 `a2d5a84` 为基线。解码模块
SHA-256 为 `bee297a2a55324e7f9e55d26cf95f953f5deef66ccec356483610c5a67181ad9`。
固件在 START 后补报已经从 LMEM 交付的旧尾图。日志确认旧完成
曾被匹配到新输入的时间戳，重复回收同槽也会产生像素差异。
Annex L 继续解码保留固件状态和回收邮箱，按槽位及输入偏移过滤
已交付的完成事件。允许 B 帧的序列还根据固件帧类型匹配输入，
避免偏移略早于包起点时交换 B 帧与参考帧的 PTS。

同一文件描述符和单个 CAPTURE 缓冲下，640×480 Main 在第 5、6
帧后分别排空再继续，每组 10/10。320×240 含 B 帧的 Main 在
第 3 个编码包后排空再继续，交付 5/5。三组完整 NV12 均与相同
样片的连续硬解逐字节一致，显示顺序 PTS 和两次 LAST/EOS 通过。
沿用前次从关键帧恢复的测试，两条样片分别交付 10/10、20/20，
像素和 PTS 与独立硬解匹配。Annex G SA00040 交付 15/15，
输出散列匹配此前逐像素软解验收。

试验后恢复 v0.6.22 默认 NEON，帧池归零，启动标识一致，
五项 HTTP 均 200。原始记录保存在本地归档。早期 WMV3 语法兼容
仍由 [#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17) 跟踪。

v0.6.23 正式发行运行包（源码 `2e33a4fb8712bd87c0785d5511417e32ba697e9a`，
归档 SHA-256 `0b0adcc0789b2ea74253b8f816da1c3673ccf93ba3395f6a876eb428f2e38b94`，
`meson-vdec.ko` SHA-256
`eafd44fc92c76ce29a661fcd086353f212e74958dda71f5a3ee052769dc68096`）于
12-02 10:58 UTC 完成 WanOS 热部署。首次切换设备端烟雾通过，因主机取回
校验列表参数未转义触发自动回退至 v0.6.22；修正后复用同一经校验发行
归档完成二次部署与主从两端复核。在役默认模块 build ID 匹配发布包，
原版 FFmpeg 7.0.2 H.264 硬解 50/50 与硬转码 50/50（最低 Y/U/V PSNR
42.04/40.30/40.08 dB）、MMAP H.264 12/12 与 JPEG 4/4、以及 WMV3
Annex L 跨排空继续解码（640×480 第 5 帧切点 `10/10` 与 320×240 含 B 帧
第 3 包切点 `10/10`，NV12 散列、PTS 与两次 LAST/EOS）均通过。服务重启
后帧池归零，七个容器、五项 HTTP 200 与 v0.6.22 回退包均已校验。

## 12-02 多工作线程 NEON 转换试验

OneCloud S805 / Linux 5.15.79-meson 使用 300 帧 `1080p` H.264 样片评估将
`vdec` 的 `swap64` NEON 输出转换经 `system_unbound_wq` 拆分为 `1..4` 个
工作线程的收益（测试后该实验改动已回退，保持单线程 NEON）：

- 解码至空（300 帧）：`w=1` 耗时 `6.9412 s`（`1.4407×`，`convert=2.5355 s`、
  `8.452 ms/frame`），`w=2` 为 `7.1791 s`（`convert=2.5733 s`），`w=3` 为
  `7.0766 s`（`convert=2.6187 s`），`w=4` 为 `7.0472 s`（`1.419×`，
  `convert=2.3817 s`、`7.939 ms/frame`）；每轮 `pool_bytes=0`。
- 解码逐帧 MD5（300 帧）：`w=1..4` 全部 `300/300` 帧散列匹配参考；总耗时与转换耗时
  分别为 `w=1` `9.1508 s / 3.1724 s`、`w=2` `10.4399 s / 2.9300 s`、
  `w=3` `9.8474 s / 2.6623 s`、`w=4` `10.0349 s / 2.8489 s`。
- 1080p 硬转码（300 帧）：`w=1` 为 `12.2722 s`（`0.8149×`，
  `vdec_convert=3.1072 s`、`venc_copy=1.4796 s`），`w=2` 为 `11.2349 s`
  （`0.8901×`，`vdec_convert=3.1556 s`），`w=3` 为 `11.3023 s`（`0.8848×`，
  `vdec_convert=3.9919 s`），`w=4` 为 `10.9111 s`（`0.9165×`，
  `vdec_convert=3.8694 s`、`venc_copy=1.3016 s`）。

S805 单核 NEON 与缓存维护已接近内存带宽上限，并发转码下多线程唤醒与竞争反而
拉高 `vdec_convert_s`（`3.1072 s` 升至 `3.8694 s`），因此未合并。原始日志保留在
工作区外归档。见 [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)。

## GE2D blend_stage 释放、混叠控制及 1080p EXPBUF 并发故障

基于 `b66323f` 修改 [GE2D 驱动](../ge2d/meson8b-ge2d.c)：为设备跟踪打开计数
`users`，在最后一次文件描述符关闭时加锁释放 `blend_stage` CMA 缓冲，而不再
驻留至卸载模块；并在队列忙且目标非 RGB 格式时，通过 `EINVAL` 拒绝将
`V4L2_CID_MESON8B_GE2D_BLEND` 切离复制模式。新增主机回归覆盖上述两项边界，
严格代码检查、导出内核补丁与 ARM 内核及模块全量构建均通过，候选模块
`meson8b-ge2d.ko` SHA-256 为
`6be3b35096e0e369ea498fad9d224be2231ad4d058f178e2c296df056f10b4da`。

OneCloud S805 / Linux 5.15.79-meson 临时加载上述候选模块（在役默认 NEON 不变），
在后续重并发阶段前已完成部分实机验证：

- GE2D 生命周期与控制（[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)）：
  探针测得 `CmaFree` 变化为 `before=1560 kB`、`after_blit=84 kB`、
  `after_reqbufs0=12624 kB`、`after_close=17184 kB`（末次关闭释放
  `4560 kB`）；队列忙且目标为 YUV 时 `S_CTRL` 设常量混叠返回 `EINVAL`。
  七项 `ge2d-copy` 校验全部通过，覆盖 `1920×1088` 原尺寸、
  `1920×1080→1280×720` MMAP NV12 与 `GE2D_DMABUF=1` NV12M（含条纹图案）、
  `384×96` 非对齐 UV 步长、`128×96→64×96` 90°+水平翻转 DMA-BUF `NV21M`
  及 `384×192` `YUV420M→NV12M`。
- 解码直接 GE2D 验证（在役 v0.6.23 `meson-vdec.ko` 临时启用
  `capture_ge2d=1 capture_contiguous=1`，[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)）：
  `1080p→720p` 60/60 帧（`1.6437 s`）、`1080p→480×272` 1/4 下限 60/60 帧
  （`1.5384 s`）、`COMPOSE 1280×720` 60/60 帧（`1.6935 s`）与 HEVC 动态尺寸切换
  24/24 帧（`0.3661 s`，`resolutions=2`）全部完成，四组均满足
  `ge2d_direct == ge2d_frames`、`pool_bytes == 0`、`CmaFree >= 33988 kB`。
- `1080p→720p` 300 帧 `EXPBUF` 并发编码阶段触发用户态异常（[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34)、
  [#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14)）：
  `meson-venc` 刚加载 `meson8b_avc_enc.bin` 与 `vdec`（`capture_ge2d=1`、
  `capture_contiguous=1`）及 `ge2d` 同时运行时（64 MiB CMA，无内核 Oops/OOM/块设备 I/O
  报错，`oom_kill=0`），测试板上的两个 Go 守护进程同时崩溃：`dockerd` 出现
  `SIGSEGV`（`0xe5dc3c64`），随后 3 次重启均在 `regexp.MustCompile` 读取到偏移后的
  `.rodata` 字符串（`9]+).*gid=([0-9]+)moby.bui`）失败并进入重启限制；`tailscaled`
  退出后前两次重启也因 `runtime.(*moduledata).funcName` 越界失败，第三次于约
  50 秒后恢复。事后恢复 `docker`、五个持久容器与五项 HTTP 200，在役回退到 v0.6.23
  默认 NEON（`capture_ge2d=N`、`pool_bytes=0`、`boot_id` 未变），对两处二进制连读
  两次均得到健康包一致的 SHA-256；内核与驱动 DMA/canvas 检查未见 `venc` MFDIN 或
  `ge2d` 已知越界，超时复位注入测试未执行，本次并发崩溃（DMA、CMA 页迁移、存储或供电）
  的根因仍未定论，按 `#34` 保留现场与完整日志归档于工作区外。

## GE2D BGRA32 与 BGRX32

`886841c` 在独立 GE2D 的 OUTPUT 和 CAPTURE 队列加入 `BGRA32`（`RA24`，
内存字节 A/B/G/R）与 `BGRX32`（`RX24`，X/B/G/R）。主机回归覆盖格式枚举、
奇数宽度的步长和容量、色序寄存器与逐像素 alpha 选择。`make test` 和
Linux 5.15.79 ARM 外部模块、导出补丁构建通过。

OneCloud S805 / Linux 5.15.79-meson 临时加载候选 `meson8b-ge2d.ko`，
SHA-256 为 `fd26042727a2ecebd718519d44141d0d6a015f25e0fefd2f195a4e68ed558343`。
用 65×35 软件图案在 MMAP 和导入 DMA-BUF 各验证 18 幅。与 `ARGB32` 双向
转换及 90° 旋转逐像素匹配，带 alpha 的复制保留 alpha 字节。黑底混合时，
`BGRA32` 按像素 alpha 混合，`BGRX32` 的填充字节不参与混合，RGB 最大误差
不超过 1。NV12M 原尺寸复制和 2:1 缩小各通过 3/3 帧。已卸载候选并恢复
v0.6.23 默认 NEON，包清单、解码池归零、五个容器和五项 HTTP 检查通过。
本次新增格式以短流验收，其他布局和真实 DMA 停滞后的恢复继续由
[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31) 跟踪。

## v0.6.25 GE2D 旋转混合与热部署

v0.6.24 候选在 `BGRX32` 的 90° `BLEND_OVER` 中把 X 字节当成 alpha，
首个红色分量为 45，软件参考为 238。该标签保留，Release 工作流取消。
`1c61fb4` 按源格式的 alpha 语义为两遍混合选择中转格式。主机寄存器回归
可检出旧行为，修复后的 `make test` 与正式 Release CI 通过。

在 OneCloud S805 / Linux 5.15.79-meson 上，正式模块
`meson8b-ge2d.ko`（SHA-256
`45f7774ba1802ba2139114d26b7639f8d1ea2d56ef7fa6c38fb8896a66769ed9`）
以 65×35 软件图案复验 MMAP 与导入 DMA-BUF 各 30 幅。色序转换与旋转复制
逐像素一致，90°/270° `BLEND_OVER` 和常量混合的 RGB 最大误差不超过 1。
输出帧序号、时间戳和有效长度均匹配。NV12M 复制和 2:1 缩小各通过 3/3 帧。

首次热切换的 H.264 硬转码完整软解 50 帧，跨版本有损输出帧哈希从第 27 帧
起出现差异，触发回退至 v0.6.23。两版默认三个模块和原版 FFmpeg 工具字节
一致，两次输出相对同一软件参考的逐帧最低 Y/U/V PSNR 均为
42.04/40.30/40.08 dB。以同一正式包重试后，硬解 50/50 帧散列与软件参考
一致，硬转码 50/50 帧再次达到相同的最低 PSNR，固定参数 MMAP H.264 12/12
和 JPEG 4/4 帧的软解散列与 v0.6.23 一致。在役包与模块身份、固件、启动
文件、系统 FFmpeg、五个容器和五项 HTTP 检查通过，默认 NEON 下帧池归零。
本次为短流和热部署验收，真实 DMA 停滞恢复继续由
[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31) 跟踪。

## 12-02 OpenList 视频缩略图硬解

[onecloud-v4.2.10-3](https://github.com/YoungSx/OpenList/releases/tag/onecloud-v4.2.10-3)
后端 `ccc299a` 在 WanOS 的 v0.6.25 驱动上使用原版 FFmpeg 8.1.3。隔离实例
省略 `video_thumb_hwaccel`，1080p H.264 和 320×180 HEVC 请求的硬解帧计数
分别增加 19 和 5，输出 144×81 PNG，与显式软解的 PNG 逐字节一致。缓存命中
无新增硬解帧。HLS 占用硬件时捕获到缩略图软解进程，HLS 六段独立软解
282/282 帧，视频时间线与跨分段音频 DTS 通过，结束后解码池归零。

该轮冷缓存 H.264 软解与硬解分别为 2.40 s 和 2.36 s，HEVC 分别为
1.03 s 和 1.28 s。短样片结果有波动，未建立稳定的提速或 CPU 降幅。
生产切换中，验收脚本先后因探错 API 端口和 API 尚未开始监听触发回退。
加入就绪等待后，同一发行镜像切换通过。OpenList 初始化 API 返回已初始化，
五项 HTTP 检查通过，保留已校验的 v4.2.10-2 镜像、Compose 和数据备份。

## 12-02 OpenList 视频缩略图批量限流

[onecloud-v4.2.10-4](https://github.com/YoungSx/OpenList/releases/tag/onecloud-v4.2.10-4)
后端 `2bb485e` 在 WanOS v0.6.25 驱动上复用原版 FFmpeg 8.1.3。隔离实例在
三个 Local 挂载分别使用 `auto`、`hardware_only` 和 `none`，每挂载并发上限
均为 16。并发请求同一 320×180 HEVC 样片的 24 个独立缓存键，23.61 秒完成
24/24 张 144×81 PNG，均与参考逐字节一致。691 次进程采样的 FFmpeg 或 ffprobe
子进程峰值为 1，硬解转换计数增加 100 帧。三次复读命中缓存，帧计数无增量。
退出后帧池归零，所查内核日志无新增匹配异常。该测试验证进程上限与内容，
整目录实际媒体的耗时和长期稳定性仍待测量。

## 12-02 连续第二幅 IDR 的逐幅码量预测

OneCloud S805 / Linux 5.15.79-meson 以 v0.6.25 对照基于 `efa7b7e`
的临时编码模块。候选把连续第二幅 IDR 的 QP 预测从孤立 IDR 的突发预算
切换到逐幅预算。640×360 NV12 运动图案采用 30 fps、VBR 500 kbps、
GOP 30、QP 20–51，分别在帧索引 1、6 强制 IDR，以及仅在索引 6
强制 IDR。两版各完成两组 12/12，PTS、LAST/EOS 及工作机原版
FFmpeg 6.1.1 严格软解通过。

连续 IDR 组第二幅从 14,867 降至 8,768 字节，但整段从 82,511 增至
86,282 字节。整段 Y/U/V PSNR 从 37.96/46.05/39.14 降至
34.52/44.17/37.93 dB。仅强制孤立 IDR 的对照码流逐字节一致。
候选因整段码量及画质均退步而撤销。

候选模块 SHA-256 为
`c14e89c130e40495de3bd58e40528cdd90955dda6aa0728f2fa0222656f97afd`。
试验后复核 v0.6.25 编码模块 build ID、默认 NEON、解码池归零、原容器和
五项本机 HTTP 通过。原件仅在本地归档。
见 [#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)。

## 12-03 H.264 IDR 峰值预算重试

OneCloud S805 / Linux 5.15.79-meson 以在役 v0.6.25 对照临时编码模块
（SHA-256 `598792a307071b361a29f22cedd04322608abdc1570ca243204e77247abf2bc4`）。
640×360 NV12 运动图案为 30 fps、目标 500 kbps、GOP 30，在第 2、7 幅
强制 IDR；第 3 幅起将测试用峰值提回 6 Mbps。24 KiB CPB 与 563,280 bps
的峰值给第二幅 14,866 字节额度。原模块的第二幅为 14,867 字节，
按预算结束队列；候选重试后为 13,564 字节，交付 12/12 幅，PTS、
LAST/EOS 及原版 FFmpeg 6.1.1 严格软解均通过。

不启用峰值预算时，两版各 12 幅的输出逐字节相同。预算组最低逐帧
Y/U/V PSNR 为 36.73/44.33/37.21 dB。1 KiB CPB 反例仍返回 `EIO`，
没有 EOS；同一文件描述符 STREAMOFF/ON 后恢复，交付完整图像和
LAST/EOS。原模块及测试前服务状态均已恢复。原件仅在本地归档。
此轮验证显式峰值预算下的 IDR 重试。普通 500 kbps 平均码率可达性与
严格 CBR 继续由 [#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24) 跟踪。

## 12-02 正式客户端的转换失败验收入口

`res-switch-test` 的 `EXPECT_CAPTURE_ERRORS=N` 用于复验 CAPTURE 转换失败。
主机模拟覆盖零载荷、与已提交输入 PTS 一一配对、源切换和终止边界、
非边界错误后的正常图像交付，以及最终 `LAST` 后的 `V4L2_EVENT_EOS`。
实机故障注入后的像素及恢复时序仍待用此客户端复验。
见 [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)。

## 12-02 GE2D 跨 RGB 和 YUV 的量程协商

在 OneCloud S805 / Linux 5.15.79-meson 以 v0.6.25 对照临时 GE2D 模块
（SHA-256 `90a708ed5ab7d176acd26810c10fb364e4d4639b857af5696f1d4848ed0d791f`）。
128×96 的 BGRA32 与 NV12M 双向 V4L2 协商中，基线接受有限量程 RGB，
候选在两种队列的 STREAMON 均返回 `EOPNOTSUPP`。全量程与默认 RGB
转换请求以及有限量程 BGRA32 同格式请求均能启动队列。另实测
320×240 NV12M 复制的 3/3 幅可见像素与时间戳一致。

试验后恢复 v0.6.25，启动标识、容器和 LAN 探测结果与试验前一致，
解码帧池归零。本轮验证协商拒绝与原尺寸复制，真实硬件停滞恢复继续由
[#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31) 跟踪。

## JPEG YUV420M CAPTURE 平面容量

OneCloud S805 / Linux 5.15.79-meson 以在役 v0.6.25 对照临时解码模块
（SHA-256 `dd007ef0b2eda0c23aed660a13c3c0207bd2380719b6056f2846b773664c1f2c`）。
输入为 640×480 baseline JPEG，SHA-256 为
`b7539d7a1d51116ba778f259f25974abb603ce187388e3d280ba4a5bdb607217`。
V4L2 `G_FMT` 的 V 平面容量从 163840 修正为 81920 字节，与 U 平面及
实际出队载荷一致。两版各交付 1/1，完整平面字节、输入 PTS 与 LAST/EOS
均一致。相对原版 FFmpeg 6.1.1，Y/U/V PSNR 为 28.67/27.25/27.00 dB。
试验结束恢复 v0.6.25，解码池归零，启动标识、容器和 LAN 探测结果一致。
原件仅在本地归档。见 [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)。

## OpenList 转码的编码队列空档

12-01 的原版 FFmpeg 8.1.3 短测中，编码 OUTPUT 只有一个在用，
上一幅出队至下一幅入队累计 1.06 和 1.33 秒。原版 7.0.2 源码
显示每次 `v4l2_receive_packet()` 尝试提交一幅再取压缩包，解码的
CAPTURE 映射由 AVFrame 直接引用，编码端会复制到 OUTPUT 映射。
短测未见可供驱动预拷贝重叠的下一幅。上述空档可能涵盖解码供给、用户态
调度、缓冲复制及音视频封装。独立 60 秒实测的墙钟为 71.40 秒，驱动
累计输入复制为 10.01 秒，两组跟踪覆盖不同运行，尚无取消复制的全链实测。

为测量存储影响，可用相同输入、HLS 参数及分段数比较普通存储与 tmpfs，
并核对负载、完整帧数、分段散列和音视频时间线。更换 muxer 需要另做对照。
见 [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)。

### 12-03 HLS 输出存储短测

OneCloud S805 / Linux 5.15.79-meson 运行 v0.6.25 默认 NEON 与
OpenList v4.2.10-4 内的原版 FFmpeg 8.1.3。用 60 秒基线输入的前 6 秒
无重编码截取样片（SHA-256
`a9fac188dc4d0a33c9e82380351314cd3d75d4d201c4162070e3c5c0667c6e74`），
固定转码前 4 秒。保持相同的输入路径、编解码、AAC、HLS 分段和临时文件
参数，输出交替写入 OpenList 的 overlay 可写层与容器 tmpfs。

| 顺序 | 输出位置 | 墙钟秒数 | 试验前一分钟负载 | 整机累计 I/O 等待秒数 |
| --- | --- | ---: | ---: | ---: |
| 1 | overlay | 15.663 | 1.13 | 20.86 |
| 2 | tmpfs | 7.071 | 3.41 | 1.82 |
| 3 | tmpfs | 7.875 | 1.79 | 2.40 |
| 4 | overlay | 6.058 | 2.14 | 0.89 |

第 2 轮转码完成后，取回工具未能读取容器 tmpfs。改用容器内 tar 取回
同一输出，随后继续第 3、4 轮。工作机校验四轮每个分段的散列，独立
解码各 120/120 幅、两段 HLS，音视频时间线通过。四轮最低逐帧 Y/U/V
PSNR 均为 35.73/43.01/36.96 dB。

overlay 两次结果相差 9.605 秒，首轮的整机 I/O 等待也明显较高。
整机计数包含并存任务，换到 tmpfs 未表现出稳定的转码收益。该短测
不足以量化存储开销或替代 60 秒吞吐验收。试验前后启动标识、服务、
容器及 LAN 探测结果一致，解码帧池归零。原件校验后留在本地归档。
[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)

### v0.4.0 整包回退预检

工作机核对已归档的 v0.4.0 运行包（`89dd558cd7cd1c8dc757ab9ec7e6f63b805e201f`）。
运行归档与发行来源文件的散列、解包后的 54 项清单均通过。三个模块的
vermagic 为 `5.15.79-meson SMP mod_unload ARMv7 p2v8`，包内 unit
与 v0.6.25 的 unit 逐字节一致。

v0.4.0 解码模块没有 `capture_ge2d` 参数，原恢复脚本会在该节点读取失败。
修复后，节点缺失时通过 `modinfo` 核对包内模块声明。主机回归分别验证
旧版缺参可通过、新版缺参拒绝、GE2D 已启用或模块仍加载时拒绝。
实机冷启动、异常重启和 v0.4.0 整包降级仍待验收。
[v0.4.0 发行包](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.4.0) ·
[#6](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/6)

## AVS JiZhun 帧边界与软解复验

工作机用两份原版 FFmpeg 对相同裸流执行
`-v error -xerror -err_detect explode -threads 1 -f cavsvideo -i input.avs -fps_mode passthrough -f framecrc output.crc`。
两条短样片来自 [FATE](https://fate-suite.ffmpeg.org/cavs/)，`bunny.es` 从
`bunny.mp4` 用 `dump_extra` 导出。主机分段工具的 AU 范围覆盖全部输入字节。
12-13 更正：该原件以 B0 起始，实际格式为裸 AVS，不是 MP4；以下历史 CRC
对照保持原范围，不再把它解释为容器解复用或 extradata 注入的证据。

| 样片 | 输入 SHA-256 | AU 数 | `f45a79f` 输出 | 8.1.3 输出 |
| --- | --- | ---: | ---: | ---: |
| `jizhun-lowdelay-broadcom.avs` | `7528a2156ce70896ce7c0184084bb0e9cc4698736d373fb702006a600d78ef5e` | 5 | 5 | 0 |
| `jizhun-field-cesi.avs` | `d2be07b5afd527dd2ee2a5db1e18619aa1181a079e33c8265aab844f346a4984` | 7 | 7 | 0 |
| `bunny.es` | `aa6fcbfe3213416060a44502d16a23f4139d321a739bb9b5e8b950ded6a46fe4` | 60 | 60 | 60 |

短样片的 `f45a79f` 帧 CRC 与归档逐帧一致。8.1.3 两轮输出为空，
进程退出码均为 0。两版各自的 `bunny.es` 和 `bunny.mp4` 图像 CRC
均匹配 60/60，跨版本仅 9/60 匹配。重建的 `f45a79f` 和 8.1.3 二进制 SHA-256 分别为
`9ea80f36b7c4f853150215ffc8bb9052d1ffa4c733bb9a72d35ce311484275b7`
和 `80956571cdbf4768ae64c77d0754a65e87d4d42ba25baa16d23cc9d0373fdb4c`。
这轮在工作机执行。S805 的硬件内容、场生命周期和排空尚待验收。
[接口提案](codec-parity.md#avs-接口缺口与旧格式边界) ·
[#18](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/18)

### 12-03 GE2D 启用 3 平面 4:2:0 CAPTURE 与 DST1 UYVY 实机排除

为 [meson8b-ge2d.c](../ge2d/meson8b-ge2d.c) 补齐 `YUV420`/`YUV420M`/`YVU420`/`YVU420M` 的三遍（`GE2D_PASS_LUMA`/`CB`/`CR`）`CAPTURE` 路径，并通过实机排除打包 16-bit `UYVY` 作为 `DST1` 输出：

- **三平面 4:2:0 CAPTURE**：在 `ge2d/ge2d-layout.h`、`ge2d/ge2d-scale.h` 与 `ge2d/meson8b-ge2d.c` 中统一校验色度降采样 2:1 缩放上限（非 4:2:0 输入写入 3 平面 4:2:0 时），对 4:2:0 `planar3` 输入使用 8-bit `GREY->GREY`、对 `NV12`/`NV21` 使用 `sep_en=1`（`dst_mode_8b=1/2`）、对 `RGB*`/`UYVY` 使用全源双线性+`chroma_phase`，并拒绝指向 3 平面 4:2:0 `CAPTURE` 的双源混合；
- **S805 `DST1` `UYVY` 实机核对**：使用独立仅保留 GE2D 的 volatile DT overlay 在 WanOS S805（`c1106280.blitter`）实测 `DST1` 16-bit `YUV422`（`dst_format=1, dst_cmap=0, LE=1`）：无论 `RGB24`、`NV12M`、`YUV420M` 还是 `UYVY` 输入，每像素只写出 `[0x00, Cr]` 而非打包 `[U0, Y0, V0, Y1]`，与 Hardkernel `amlvideo.c` 及主线 `meson-ge2d` 不把 `UYVY` 作为 `DST1` 输出一致，故保留 `UYVY` 仅用于 `OUTPUT`（`cap_supported = false`），`enum_fmt` 对外暴露 `out=21 / cap=20`；
- **WanOS S805 有界实机结果**：临时卸载 `vdec`/`venc` 并通过 volatile overlay 加载 `meson8b-ge2d.ko`（SHA-256 `75be838cc43f0e52d7847c4c6199ad65020bc0b9bb48ad0d80bbd3c49a70e416`、`meson8b-runtime.ko` `e88dd31947056dcc416357ac25cfdbd1eb99a43d53d5c4e65a6be3e1b28c1b02`），自检通过并注册 `/dev/video0`。`ge2d-copy` 全 16 组 3 平面 4:2:0 测试全部 `PASS`（`NV12M`/`NV21M`/`YUV420`/`YUV420M`→`YUV420`/`YUV420M`/`YVU420`/`YVU420M`、自定义 `U/V` 跨距 `512/576`、裁剪、`384x96 -> 256x64` 移动彩条、`ROT90+HFLIP`、`ROT270+VFLIP` 与 `DMA-BUF` 导出）；自研 `RGB`/`UYVY` 探针验证 `enum_fmt` 数量与 `UYVY CAPTURE` 拒绝、非 `3 平面 4:2:0` 混合保护、`RGB24`/`BGRA32 -> NV12M/YUV420M/YVU420/YVU420M`（未缩放及 `ROT90`：`max_yd=1, max_cd=3..4`；2:1 缩小：`max_yd=1, max_cd=9`）以及 `UYVY -> YUV420M/YVU420M/YUV420`（`max_yd=0`, `max_cd=2..6`）；`dmesg` 增量无报错，试验结束后恢复原 `v0.6.25` 正式服务（`1c61fb49d47830eb40960606502d60bb55123250`、`pool_bytes=0`、`capture_ge2d=N`，五项容器及 HTTP `200` 正常），原始日志与校验和已在工作区外归档。

## 12-03 DivX 系数与断流恢复修复

OneCloud S805 / Linux 5.15.79-meson、64 MiB CMA，以 v0.6.25 为在役基线。
`6c743e2` 通过有界 VLC 解析，将 Microsoft v3 intra escape-2 转成等价
escape-3，修正 S805 的系数位置差异。固定 VLC 数据由原版 FFmpeg
n7.0.2 源码复现，来源哈希与许可保留在仓库。准备缓存保留原始输入，
FIFO 准入按规范化后的长度核算；大于 1 MiB 的导入包及 1916×1080
语法在主机回归中验证。

`0def524` 将 Meson8b 全 VDEC 复位放在 SRAM 上电之后，并在断电前
等待 DCAC DMA。对应解码模块 SHA-256 为
`3eb9b2046099018ad31d45d93f5546c2354fb5840dcf8a6ee175a1d4cfb87834`。
536 幅 DivX 画面通过独立原版 FFmpeg 的全部 Y/U/V、显示顺序、PTS
与 LAST/EOS 比对。两条此前超差的 320×240、352×288 合成流各 14/14，
最大 16×16 亮度块 MAD 为 0.27。截断流后新会话连续三轮各 50/50，
恢复首幅 MAD 为 0.094，最大局部亮度 MAD 为 0.938；被固件接受的
纹理位翻转输入及随后正常重开也通过。

此前按任何 `00 00 01` 拒绝负载的检查已移除：合法 352×288 包含
`00 00 01 14`。拒绝以实际语法解析结果为准。既有 512 字节 DMA
预取 padding 已覆盖边界，本次没有额外 DMA 越界修复。
主机 212 项测试、C ASan/UBSan、ARM 双构建及 additive 补丁同步通过。
实机每轮帧池归零，试验后恢复 v0.6.25、移除试验固件，五项 HTTP 健康。
原件在工作区外本地校验归档。官方 FFmpeg 的 MSMPEG4 M2M 映射及
全部旧变体兼容性仍由 [#29](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/29) 跟踪。

## v0.6.26 MPEG-1/2 尾帧修复

OneCloud S805 / Linux 5.15.79-meson、64 MiB CMA，在 v0.6.25 基线上
临时加载驱动提交 `fa787d78bab0b1d5151496d75f802887fa337dd2` 的候选解码模块，SHA-256 为
`74dd7f34129d42e9b90e7b638136999dcb044bb614fdd17c1bce1a65c1bee289`。
MPEG12 固件 SHA-256 为
`b269290ce05f52bcd5f3e784ad33c2b10c688f22d70d07880af3671e053da461`。

固定厂商微码的尾部发布路径缺少邮箱确认，第二参考发布又漏写完整
`FRAME_OFFSET`。修复等待 BUFFEROUT 清零，再发布新元数据；完整复用
原指令组装高、低 16 位偏移，保持调用方寄存器。驱动用合法 B-picture
头完成最后一幅，再发送 sequence-end；MPEG-2 补 picture-coding extension，
人工头编号避开最后输入及参考图像。按最后真实输入的字节边界排除人工
画面，并在所有输入完成后才交付 LAST/EOS，未完成则报错。

| 320×240 progressive 矩阵 | 完整内容与结束事件 |
| --- | --- |
| MPEG-1 B 流五轮及单 I 图像 | 150/150、1/1 |
| MPEG-2 B 长流三轮、I/P 与短 B 五轮 | 450/450、30/30、50/50 |
| 两种 STREAMOFF 顺序的同 fd 重播 | MPEG-1 66/66、MPEG-2 26/26，含取消前图像 |
| 80 ms 慢消费 | 10/10 |

样片为本机生成的 MPEG-1/2 裸流。30 帧 MPEG-1 与 150 帧 MPEG-2
输入 SHA-256 分别为 `d33e8b1385222ac51bf898e0d4d53cb0f09bf5a3dfec7e6fdc9d9469be68e95f`、`9688ffb7cc28e3174c4177c5552ff4a5f88b4178daf7e86ff49f38b0b03e5463`。
工作机原版 FFmpeg 独立软解，ffprobe `+genpts` 提供编码顺序 PTS。
全部 783 幅的 Y/U/V、呈现顺序、PTS、LAST/EOS 通过，最大 16×16
亮度块 MAD 为 0.473（门槛 2）。每轮帧池归零；源码及模块与最终候选
逐字节一致，ARM 双构建、微码指令/寄存器/偏移回归通过。
试验后恢复 v0.6.25、原 MPEG12 固件和默认 NEON，五项 HTTP 健康。
失败候选及原始画面经 SHA-256 校验后在工作区外本地归档；本轮没有
扩展到交错场、其他尺寸或长期压力。发行包与热部署复验另行记录。
[#35](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/35)

### v0.6.26 发行候选的时间戳边界

对相同解码模块的混合 codec 复验中，三轮 MPEG-2 150 帧的第一轮在
显示帧 116/117 将 4.68/4.72 秒 PTS 互换，画面内容及顺序均正确，
另外两轮 PTS 正确。发行草稿撤回，既有标签保留。偏移预取落到 AU
之前时，通用偏移匹配会消费仍在等待的参考时间戳；v0.6.27 候选按
输入 picture type 与固件 PIC_INFO 的 B/参考类型调用既有匹配器。
主机回归覆盖 B 偏移早于自身 AU、参考 PTS 保留及输入/输出类型传递。
后续混合复验见下一节；原件仅在工作区外本地归档。

## v0.6.27 混合编解码复验

OneCloud S805 / Linux 5.15.79-meson、64 MiB CMA，驱动提交
`446e170c217517eea9320343259781dc62549b36`；解码模块 SHA-256 为
`8047e1bdf21173d5fd8d04ef612ac996d1a4b097085252f7a529698b3d2fa892`，
MPEG12 固件仍为 `b269290ce05f52bcd5f3e784ad33c2b10c688f22d70d07880af3671e053da461`。
混合矩阵交付 1357/1357 幅：DivX 536、其他格式 98、MPEG-1/2 723。
全部 Y/U/V、显示顺序、输入 PTS 与 LAST/EOS 经工作机独立比对通过。
包含三轮 MPEG-2 150 帧、两种 STREAMOFF 顺序重播、慢消费及损坏输入后
正常重开。每轮帧池归零，结束后恢复 v0.6.25、原固件与默认 NEON；
启动标识未变，五个容器及五项 HTTP 检查正常。

相同 GE2D/runtime 二进制另行复验 RGB 60/60、NV12M 复制/缩放各 3/3，
16 组平面 4:2:0 及 RGB/UYVY、旋转、DMA-BUF 与混合保护通过。
主机 214 项测试、C ASan/UBSan、ARM 双构建及补丁同步通过。
原始画面、事件与失败候选经 SHA-256 校验后保存在工作区外本地归档。
交错场、其他 MPEG 尺寸及长期压力没有扩展。

### v0.6.27 正式发行包与热部署

主线 CI 和标签 Release 工作流通过。正式包源提交
`72af1e90e23b48935752a657c7f9575943d19a14`，解码模块与混合矩阵逐字节一致。
正式包的 runtime 模块 SHA-256 为
`366d80f9b875b6f3f9d7cb339079455cf0b7e31478cd27315ad8702a5024961a`，
与在役 v0.6.25 的 runtime 相同。正式包的 v4l2-ctl 可枚举设备。

直接 V4L2 交付 DivX 14/14、MPEG-1 30/30、MPEG-2 150/150，逐帧
Y/U/V、顺序、PTS 和 LAST/EOS 均通过。原版 FFmpeg 8.1.3 使用携带
PTS 的 MPEG-TS 输入交付 MPEG-1 30/30、MPEG-2 150/150。输出帧 PTS
与同一容器输入的独立软解逐项一致，画面匹配裸流软解参考。原版 FFmpeg
7.0.2 的 H.264 硬解与硬转码各 50/50，转码最低 Y/U/V PSNR 分别为
42.04/40.30/40.08 dB。直接 H.264/JPEG 编码 12/12、4/4，与既有软解
帧散列一致。

首次用 MPEG 裸流验收 FFmpeg 8.1.3 时，设备完成解码，但时间戳为零。
v0.6.25 对照复现相同的 OUTPUT QBUF 时间戳。该版本 FFmpeg 的裸 MPEG
demuxer 标记 `AVFMT_NOTIMESTAMPS`，CLI 在送入解码器前清除 PTS/DTS，
因此 `+genpts` 生成的裸流 PTS 也不会到达驱动。
见 [官方 FFmpeg 输入用法](ffmpeg-compatibility.md#mpeg-12-解码时间戳)。

演练和自动回退均恢复 v0.6.25 的已加载模块、MPEG12 固件和原安装状态，
并移除临时 DIV3 固件。正式包通过外部逐帧校验后于 06:52 UTC 确认安装，
三个已加载模块与发行包 build ID 一致，默认 NEON 下帧池归零，五项 HTTP
检查正常，启动标识未变。启动文件和系统 FFmpeg 校验通过，旧包保留，
正式切换的回退计时器已撤销。原始输出和审核记录经校验后在工作区外归档。

## 12-04 标准 GStreamer 与导出缓冲寿命

OneCloud S805 / Linux 5.15.79-meson、64 MiB CMA，在 v0.6.27 正式模块上
临时启用 `capture_ge2d=1 capture_contiguous=1`。模块身份与发行包一致，
结束后恢复默认 NEON、帧池归零，五项 HTTP 检查及启动标识通过。

原版 GStreamer 1.16.3 的 `v4l2h264dec` → `v4l2convert` → `v4l2h264enc`
以 DMA-BUF 交接，1080p 源缩小到 640×360、1280×720 各交付 12/12。
全部 Y/U/V 与工作机 bilinear 软解参考比较，最低逐帧 PSNR 分别为
39.74/39.46/35.12 和 39.89/42.05/41.05 dB。两组 decoder GE2D 直写
均为 12，CAPTURE 中转复制无增量。1280×720 编码器直接读入 12 次，
640×360 的单平面 NV12 因不满宏块行而回退复制 12 次。
GStreamer 输入和输出 caps 明确声明 BT.709，首次缺少输出色彩声明的
试验在协商阶段被拒绝，原始失败日志同样保留。

直接客户端新增 `CAPTURE_ORPHAN_CHECK=1`。它保留旧 CAPTURE 的导出 fd、
映射及全平面快照，跨过 `REQBUFS(0)` 和新队列的解码，再核对内容。
最终 ARM 客户端 SHA-256 为
`f4a1cb5cd308461dcb577e7ea2eabb9cba3862089d75776b889f096238319c8e`。
两种 STREAMOFF 顺序均在第 3 幅取消并在同一 fd 重播 12 幅，两组各
15/15 的编码内容及 PTS 通过，最低逐帧 Y/U/V PSNR 为
40.12/42.71/41.89 dB。另以三参考帧、含 B 帧的 320×240→640×368
源切换、固定 160×120 CAPTURE 交付 24/24，旧段 LAST 和最终 EOS
通过。原始输出最低 Y/U/V PSNR 为 32.33/36.34/32.47 dB，编码输出为
32.41/34.70/31.63 dB。各轮结束后 DMA-BUF 对象数为零。

主机回归注入旧导出平面末字节被覆盖，确认检查失败；第二平面快照分配
失败时，已转移的映射和 fd 仅释放一次。短流结果覆盖导出寿命和标准
视频链，完整应用性能、持续 CMA 余量与真实 DMA 停滞恢复仍待完成。
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) ·
[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)

## 12-04 v0.6.27 OpenList 完整基线

在役 v0.6.27 默认 NEON，OpenList 中使用官方原版 FFmpeg 8.1.3。
沿用 12-01 的 60 秒 H.264/AAC 输入与应用参数，输入 SHA-256 为
`043f505ef7ef3d03a57707d410c5be664ceb5418e8c86a03a8f76dcb3c2e2503`。
独立软解通过 1800/1800 幅和 30 个 HLS 分段，最低逐帧 Y/U/V PSNR
为 35.11/43.01/36.92 dB。音视频起尾偏差为 21.33/10.67 ms，固定
997 Hz 音轨的 598 个 100 ms 窗口通过，输出最低信噪比为 32.94 dB。

完整命令墙钟 69.44 秒，0.864×，未达到 1.3×。驱动转换累计 31.02 秒，
编码输入复制 1800 次、累计 9.92 秒，最低采样 CmaFree 为 0 KiB。
试验前后一分钟负载分别为 1.08/3.36，服务与启动标识一致。
该结果作为当前版本基线，跨版本负载和应用镜像不同，未用于量化提速。
原始 HLS、命令、计数和验证结果经校验后在工作区外归档。
[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)

### v0.6.28 正式发行包与热部署

主线 CI 和标签 `v0.6.28` Release 工作流通过，正式发行包源提交
`3fb79155d5c094f8ba99752a36878802e32eb1fa`，运行归档 SHA-256 为
`05e9fab4babee3a236b8f5d49fc71492072a2405a079b383313ad0a9b1b9f749`。
四个内核模块、全部固件、系统服务单元与打包工具均与 v0.6.27 逐字节一致，
另附新的标准链与导出寿命验证文档及主机客户端回归记录。

部署前先在工作区外完整校验 v0.6.27 生产备份（包内清单、全局固件、原厂
备份与安装状态路径），随后使用 `renameat2` 原子交换并保留 900 秒独立
回退计时器。切换后 `v4l2-ctl --list-devices` 正常枚举解码与编码设备，
原版 FFmpeg 7.0.2 的 H.264 硬解与硬转码各 50/50（转码最低 Y/U/V PSNR
为 42.04/40.30/40.08 dB），直接 H.264/JPEG 编码 12/12、4/4，均与既有
软解参考帧散列一致。09:41 UTC 通过外部逐帧校验并确认接受部署，三个已加载
模块与发行包 build ID 一致，默认 NEON、GE2D 关闭且解码帧池归零，
五个容器及五项 HTTP 200 检查通过，启动标识、启动文件与系统 FFmpeg
未变，保留 `v0.6.27` 回退目录并撤销回退计时器。原始输出与校验记录经
SHA-256 核对后保留在工作区外本地归档。

### v0.6.28 OpenList GE2D MMAP 实测与 #34 页缓存取证
- **结论**: 在 `v0.6.28`（源码提交 `3fb79155d5c094f8ba99752a36878802e32eb1fa`）环境启用 `capture_ge2d=1` 执行 OpenList 同款 60 s FFmpeg 1080p 转码时，`31.239 s` 后因 `#34` 运行时崩溃中止（`returncode=-11`）；前 `685` 帧硬件统计为 `decoder.convert_ns=23.848 s`（约 `34.8 ms/frame`，含 `capture_copy_ns=9.016 s` 即约 `13.2 ms/frame`，GE2D 与同步合计约 `21.6 ms/frame`）及 `encoder.copy_ns=3.366 s`（`679` 帧），MMAP 路径下 `1:1` GE2D 慢于默认 NEON（约 `17.2 ms/frame`）同轮发生 `#34` 运行时异常。
- **现场与恢复**: 故障后未重启设备、未立即丢弃页缓存，保留现场并用 `scripts/compare-file-reads.py` 抓到 `/usr/bin/containerd` 瞬时页缓存失配：`7` 个 4 KiB 页（`0x839000`、`0x840000`、`0x848000`、`0x849000`、`0x16b9000`、`0x1e68000`、`0x1e7a000`）共 `11,839` 字节不同，缓存校验和 `6a75939bdcb41e5284b0c2478a6f7de2fa885929eb8379d7e33de3a5ffdebe29`、`O_DIRECT` 校验和 `91d408a9957fd2b7f4ae7ba36749e6e651f58e53ba08e765714f2683167421f6`；根分区 `ext4` 维持 `rw` 且 `dmesg` 无 MMC/block I/O 报错。页内差异均自 8 字节对齐偏移起向前滑移 8 字节整数倍（`+16`/`+80`/`+96`/`+128`/`+184 B`），其中 `0x848000` 尾 `184 B` 与 `0x849000` `O_DIRECT` 头 `184 B` 一致，`0x1e7a000` 末 `80 B`（`0xfb0..0xfff`）残留 `/usr/bin/dockerd` 同页内偏移 `0xa11fb0..0xa11fff` 数据，上述差异与高内存压力及 GE2D 运行同时出现。共享 `clk81`、MMC 读取、DMA 写入或缓存一致性均需继续核对，现有字节证据尚不能确定根因。停止 `containerd`/`docker` 后通过 `POSIX_FADV_DONTNEED` 驱逐页缓存，`/usr/bin/containerd` `O_RDONLY`/`O_DIRECT` 恢复为 `91d408a9...`；重启容器服务并切回默认 NEON（`capture_ge2d=N`）后，核心服务、5 个容器与 5 路 HTTP `200` 全部恢复且 `pool_bytes=0`。
- **关联记录**: [#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34)、[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14)、[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)、[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)

### 12-04 默认 NEON 16 字节对齐与 system_unbound_wq 候选实测

- **测试对象与构造校验**: 本轮仅保留 `vdec/meson8b-swap-neon.c` 16 字节对齐优化与 `vdec/meson8b-capture.c`、`venc/venc.c`、`ge2d/meson8b-ge2d.c` 的 `queue_work(system_unbound_wq, ...)` 派发（经对比 `v0.6.28` `encode-test` `copy_ms=3.326..3.382 ms` 后否决并撤回 `venc` WC NEON 复制）。工作机完成 `arm-linux-gnueabihf-gcc-11` + `qemu-arm-static` 全偏移/尺寸 NEON 验证、`make test`（216 项 Python/C/文档检查全部通过）及清除 `build/kernel` 后的完整 `scripts/build-kernel.sh`（内核配置、补丁导出 `cmp` 一致性、源码树与外部双构建与 `vermagic=5.15.79-meson` 通过）。候选加载模块 `.note.gnu.build-id` SHA-256 为：`meson8b_runtime` `8c4d8e0e261f2128a5a5c9a16676c2be9ca4901c80c79d8b1421731d2dbdfb11`、`meson_vdec` `e49bdc5257328933b35a6e511bce1f7b45c933fdd209a4d31bc9f8f1572bfda6`、`meson_venc` `7c21640a24ac98669f71768513df7bf09334342c47803eb8019926172c6b2751`。
- **实机内容、恢复与计时**（默认 NEON，`capture_ge2d=N`，独立 `systemd-run` 180 秒回退定时保护，5 个在役容器保持运行）：
  - **官方 FFmpeg 烟雾核对**: `h264-smoke.mp4` 硬解逐帧 MD5 通过 `50/50` 匹配 `h264-software.md5`；转码 50 帧完整编码后离线计算最低逐帧 Y/U/V PSNR 为 `43.91 / 43.77 / 42.88 dB`。
  - **`encode-test` 1080p NV12 60 帧**: `wall=1.867 s`（`32.14 fps`）、`copy_ms=3.090 ms`、`loop_us=1611286`（对比同机前测 `v0.6.28` 三轮：`wall=1.965..2.031 s`、`copy_ms=3.326..3.382 ms`、`loop_us=1706727..1805760`）。
  - **OpenList 同参 300 帧阶段实测**: `dec_300`（`-num_capture_buffers 24 -num_output_buffers 2`）为 `8.21 s`（`1.23×`，`dec_conv=9.35 ms`；对比 `v0.6.28` `8.59 s`）；`vonly_300` 为 `13.35 s`（`0.75×`，`dec_conv=15.61 ms`, `enc_copy=5.57 ms`）；`av_300` 为 `12.26 s`（`0.82×`，`dec_conv=17.77 ms`, `enc_copy=5.74 ms`）；双进程并发 `dec 150 + enc 150` 为 `6.06 s`（`dec_f=156`, `enc_f=150`，对比 `v0.6.28` `6.87 s`；另在早先 `v0.6.28` 并发调试期间记录到两次并存会话解码停滞，仍待单独并发定位）。
  - **回退与证据归档**: 试验后自动恢复 `v0.6.28` 已安装模块并复核 `build ID`、`boot_id` 未变、`pool_bytes=0`、`5` 个容器及 `5` 项本地 HTTP `200`；实机结果与原始日志经 `SHA256SUMS` 校验后保存在工作区外本地归档，阶段分析见[性能文档](performance.md#12-04-默认-neon-对齐优化与-unbound-workqueue-分阶段实测)。
- **关联记录**: [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)、[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14)

### v0.6.29 正式发行包与热部署

源提交 `261d8a5af435ec4933cea2493d861745484fc63c` 的主线 CI 与标签
Release 工作流均通过。正式运行包 SHA-256 为
`3f3fc8c49c74df29360428613680b32e8d0f1f1fd703ec8237201aa1ff58754a`。
解码、编码和 GE2D 模块与补充硬件矩阵逐字节一致，SHA-256 分别为
`827d16db737cac41a8aaf753aa027bb604e8dbdc9b874e45a80ab0ab7cc4d0e8`、
`a1e6ec734d1b7834460098e399c13baa73b8f026673b66f1dad80e8f31a27036`、
`b1a8ed9e3e8d730abe55bab3942ce7d3fcb59527b53f5477de0aeda29d733712`。

NEON 回归覆盖源和目的偏移 0–15 的全部组合、8 字节尾部和目的缓冲
保护字节，ARM/QEMU 与 S805 实机均通过。默认 NEON 硬件矩阵中，
H.264/HEVC 各以两种 STREAMOFF 顺序在第 3 幅取消并重播 12 幅，
另以含 B 帧的 320×240→640×368 源切换交付 24 幅。全部 84 幅
可见 Y/U/V 与软解逐字节一致，显示顺序 PTS、LAST 和 EOS 通过。
直接 H.264/JPEG 编码 12/12、4/4 与既有软解帧散列一致，独立 GE2D
原尺寸复制和 DMA-BUF 缩小各 3/3。各轮恢复默认生产服务，帧池归零。

部署前校验 v0.6.28 完整包、全局固件、原厂备份和安装状态的外部备份。
同提交 CI 运行包先通过安装验收并实际回退至 v0.6.28，核对旧模块、
固件、状态和业务服务。标签运行归档与该 CI 运行归档逐字节一致，随后
完成最终切换。正式安装后通过 194 幅 DivX/MPEG 的全部 Y/U/V、顺序、
PTS 与 LAST/EOS，原版 FFmpeg 7.0.2 硬解与硬转码各 50/50。转码
最低逐帧 Y/U/V PSNR 为 42.04/40.30/40.08 dB，直接 H.264/JPEG
编码 12/12、4/4 通过。13:02 UTC 外部校验完成后接受部署，撤销回退
计时器。五个容器及五项 HTTP 正常，启动标识、固件和安装状态保持一致。
v0.6.28 回退包和校验过的原始资料保存在独立归档中。

本版本交付默认 NEON 转换和调度增量。完整应用 1.3× 目标、历史并发
停滞和 #34 运行时异常继续跟踪，阶段访问量估计仍需硬件计数验证。

### 12-04 默认 NEON 共享路径与新异常

本轮使用已安装 v0.6.29（源提交 `261d8a5`、`5.15.79-meson`），
模块哈希同上一节，三个加载模块 build ID 在寿命试验前再次核对。
`capture_ge2d=N`、`capture_contiguous=N`，未加载 GE2D。没有更换内核
模块或修改官方 FFmpeg/GStreamer。

原版 FFmpeg 8.1.3 分别以同时启动、编码先启动和两种 150 ms 延迟顺序
并发解码及编码，每组各 60 幅、命令上限 14 秒。全部 240 幅解码 NV12
与同格式软件参考逐字节一致，240 幅常量源编码输出完整软解且逐平面
PSNR 超过 30 dB，本轮未复现历史停滞。该子集不关闭并发可靠性问题。

默认 vmalloc CAPTURE 可通过 EXPBUF 交给编码器。原生客户端及原版
GStreamer 1.16.3 的 MMAP、DMA-BUF 两种短链各 12/12，独立软解、
逐帧 Y/U/V 质量通过，原生客户端 PTS 匹配。两条 GStreamer 输出相同，
最低 Y/U/V 为 41.18/40.32/39.56 dB。编码器每组复制 12 幅、直读 0，
退出后 DMA-BUF 对象为零；共享消除应用中间搬运的机会不等于硬件直读。

固定基线输入前 300 幅另做 MMAP/DMA-BUF/DMA-BUF/MMAP 对照，保留
MP4 时间戳。设备四轮均退出 0、解码与编码计数各 300，墙钟分别
10.097/9.332/9.522/10.524 秒，子进程 CPU 为
7.014/5.221/5.240/6.864 秒。全部仍走编码 staging 复制，采样最小
CmaFree 为 4/8/8/4 KiB，负载逐轮变化。输出取回中断，完整帧内容、
质量与 PTS 尚未独立验收，以上计时不作为有效提速或 1.3× 通过结论。
随后从部分归档中提取到第一轮完整 MMAP 输出，散列与设备记录一致，
独立通过 300/300、原 MP4 时间戳及最低 Y/U/V PSNR
35.56/43.53/37.24 dB；另外三轮仍待取回，不能用于完整 A/B 结论。

单 CAPTURE/单编码缓冲的 EXPBUF 寿命检查以第 3 幅取消、同 fd 重播
12 幅并保留旧导出映射及快照。H.264 两种取消顺序设备端通过；HEVC
OUTPUT 先停在最终比较时报旧面与快照不一致，余下顺序未运行。
原诊断未独立校验快照，尚不能判定哪一侧变化，也未完成编码内容验收。
客户端现记录首个差异位置和值，并在比较前以保存的 FNV-1a 散列检查
快照自身；主机故障注入分别覆盖两侧变化。216 项主机检查和 ARM 静态
客户端构建通过，新诊断的实机复核尚未运行。

SSH 取回命令随后返回空输出、状态 1。现有 ttyd 入口确认编解码服务、
Docker、containerd、五个容器及五项 HTTP 正常，启动标识未变，帧池
归零。只读比较捕获 `/usr/sbin/tailscaled` 的 `0x530000` 页中前
2,048 字节范围内共 1,885 字节与 O_DIRECT 不同。缓存 SHA-256 为
`b8b607f8477471b1c5d58a0e4832027704627ffb047ebb8bdd45cd914a072b21`，
O_DIRECT 为
`197a2c3f2ae97b33a73c27a6497d0259869a14d02c9c9193155c3cfdde9026a3`，
后者匹配先前完整读取。同期 Bash、containerd 的两种读取一致。
主机下载官方 Tailscale 1.104.5 armhf Debian 包，确认其二进制全文件散列
及该页全部 O_DIRECT 字节一致。缓存异常页包含重复四字节值，尚不能据此
判断写入来源。
差异字节和终端原件已在工作区外逐文件校验归档，未清缓存后再取证。
这次异常发生于默认 NEON，不能把 GE2D 作为 #34 的必要触发条件；
与导出寿命失败的关系及实际写入来源仍未知。

保全差异后，通过独立 systemd 服务停止 Tailscale、仅驱逐目标页并核对
文件，再在 finally 中启动原服务，另设 75 秒启动计时器。执行后 Tailnet
离线，当前无法复核恢复单元结果、文件字节或业务现状。未重启设备，
未改启动文件或发布新版本，后续硬件验收暂停。全部未取回输出继续保留在
设备，主机部分文件不作为完整归档或验收依据。
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) ·
[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7) ·
[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34)

### 12-04 HEVC workspace 停机释放顺序修复

恢复访问后，确认定向缓存恢复单元成功退出，`tailscaled` 恢复官方散列。
五个容器、五项 HTTP、v0.6.29 模块 build ID、默认 NEON 和帧池归零均
通过，启动标识未变。四轮标准链输出全部取回并核对散列：1200/1200 幅
完整软解、原 MP4 PTS、逐帧 Y/U/V PSNR 均通过，最低
35.56/43.53/37.24 dB。MMAP 两轮均值 10.311 秒、DMA-BUF 9.427 秒，
子进程 CPU 均值 6.939/5.230 秒；负载不同，编码仍复制全部输入，
CMA 余量及完整音视频/HLS 的 1.3× 目标继续开放。

源码确认 `vdec_hevc_stop()` 在硬件隔离、内存掉电与关钟前调用 codec
stop 并释放 workspace。现将释放移到这些硬件步骤之后，与 VDEC1 的
释放顺序一致。该修复建立 DMA 内存的停机寿命边界，不据此认定 #34 的
所有历史故障同源。真实停机函数的主机回归覆盖 Meson8b/G12A/SM1、
IMEM DMA busy、无私有状态的启动失败路径；217 项主机检查、ARM 双构建
和 additive 补丁一致性通过。

仅替换 decoder 的 S805 候选 SHA-256 为
`e53f330124736e4c7cdb73e496bfdb08abc66735614ad4d6a1f8b587aaaf36c7`。
默认 NEON、单 CAPTURE/单编码缓冲，H.264/HEVC 两种 STREAMOFF 顺序
各在第 3 幅取消并同 fd 重播 12 幅。60/60 编码输出、显示 PTS、LAST/EOS
和保留旧映射/快照检查通过，最低逐帧 Y/U/V PSNR 为
43.94/42.47/41.46 dB。编码输入仍复制 60 幅、直读 0，结束 DMA-BUF
对象为零。前后 tailscaled、containerd 的缓存/O_DIRECT 散列一致，
独立恢复到 v0.6.29 后全部业务、模块标识与启动标识核对通过。

清理历史工作区时将原件压缩到工作区外、逐文件 SHA-256 核对后删除
重复解包树和输出。`build/` 从约 25 GiB 降到 14 GiB，本机可用空间从
3.7 GiB 增到约 8.0 GiB；当前构建树及未完成试验保留。归档与构建位于
同一主机，本轮不构成异机备份。候选与正式发布包的验收分别记录。

### v0.6.30 正式发行包与热部署

源提交 `46b75b504fee3e7475b1a9a46de9be443378e705` 的主线 CI 和标签
Release 工作流全部通过，217 项主机检查、ARM 双构建及补丁一致性通过。
标签与 CI 的两份完整归档逐字节一致，运行包 SHA-256 为
`2231ef6dbc555cf6855287abbd52926ae1c3556fb2f416d82c34a33cd76e7b13`，
源码包为
`80bba96c22c807311ab85e51ff6b92e50435b18a183b08205b0b471a56851f53`。
正式 decoder 模块 SHA-256 为
`e53f330124736e4c7cdb73e496bfdb08abc66735614ad4d6a1f8b587aaaf36c7`；
runtime、encoder、GE2D、全部固件及官方 FFmpeg 与 v0.6.29 字节一致。

完整生产备份先在设备外验证当前包、全局固件、原厂备份和安装状态。
本地构建安装验收曾在 H.264 OUTPUT 先停的重开输出第 7 幅发现 Y PSNR
25.28 dB，后续 P 图像延续底部失真，原始输出保留并回退 v0.6.29。
单次定位同时保存 decoder 原始像素与编码输出，15 幅精确原始 Y/U/V 和
编码质量通过，未复现。该偶发现象根因未关闭。随后标签包预检因旧待交换
目录残留拒绝执行；保留旧目录后再次运行又因官方 FFmpeg 拒绝覆盖旧输出
退出，独立回退完成。试验脚本增加新输出预检，保留全部失败原件后再验收
同字节标签包，没有降低质量门槛或覆盖失败媒体。

正式安装通过 DivX/MPEG 194/194 幅完整 Y/U/V、显示 PTS 和 LAST/EOS；
官方 FFmpeg 7.0.2 硬解/硬转码各 50/50，转码最低逐帧 Y/U/V 为
42.04/40.30/40.08 dB。直接 H.264/JPEG 编码 12/12、4/4 的独立软解
散列与既有参考一致。H.264/HEVC 两种 STREAMOFF 顺序各在第 3 幅取消并
同 fd 重播 12 幅，60/60 编码输出、PTS、LAST/EOS 和独立旧快照检查通过，
最低逐帧 Y/U/V 为 43.94/42.47/41.46 dB。安装后的 tailscaled、containerd
缓存与 O_DIRECT 读取一致，五个容器、五项 HTTP、模块 build ID 和原启动
标识核对通过。17:14 UTC 接受部署，撤销 900 秒独立回退计时器，默认 NEON
且帧池归零，v0.6.29 回退目录保留。完整资产、生产备份、失败与通过原件在
工作区外逐文件 SHA-256 校验归档。#34、偶发 H.264 内容异常、CMA 持续余量
与完整应用 1.3× 目标仍开放。

### 12-04 编码 CAPTURE 导入同步与读取

v0.6.30 在役、默认 NEON，源码核对确认 H.264/JPEG 编码结果写入
DMA-BUF CAPTURE 前缺少目标 fence 与 CPU 写访问同步。候选统一等待全部
已有读者/写者 fence，成对 CPU 写访问后发布 payload；失败输出零 payload，
H.264 未提交的重建图不成为参考，后续从 IDR 恢复。真实函数主机回归覆盖
容量、超时/中断、begin/end 失败、映射失败及两种编码入口，保持 MMAP 路径。
原 ARM 双入口构建与 additive 同步通过。

首次导入矩阵设备端 12 组全部退出 0，但严格软解发现 320×240 的两种
导出器均在同一 P 图 slice 头出现单字节 `0x48→0x41`，MMAP 对照正常。
内核复制前源/复制后目标以及用户逐字节读取均为 `0x48`，用户散列正确，
最终文件却有不同字节，文件缓存与 O_DIRECT 一致。libc memcpy 对齐对照
稳定复现 write-combine 映射读取误差，普通内存相同尺寸/全部对齐在实机与
QEMU 通过。没有据此认定历史页缓存异常同源，全部失败原件保留。

客户端增加独立 CAPTURE 导入，并在 CPU 读同步区间按字节复制到普通内存
后写文件。修正后 MMAP、meson-drm 连续和 lima 分散结果缓冲，在
320×240 各 6 幅、1920×1080 各 4 幅，分别 H.264/JPEG 编码并在第 2 幅
同 fd 重开。60/60 独立软解、PTS、LAST/EOS、逐帧 Y/U/V 大于 30 dB，
最低为 33.03/35.51/34.29 dB。320×240 H.264 与两尺寸 JPEG 的三个路径
逐字节一致；1080p H.264 两种导入相同、与 MMAP 有差异，各帧质量通过，
未宣称严格确定性。前后 tailscaled/containerd 两种读取一致，DMA-BUF
对象归零，独立恢复 v0.6.30 后模块标识、五业务/五 HTTP、原启动标识通过。
候选测试仅替换 encoder，没有加载 GE2D 或修改官方 FFmpeg。

### 12-05 H.264 编码分析缓冲边界

固定微码每行写入 4 字节/宏块并按 64 字节对齐。1920×1080 和 1920×1088
均需要 34,816 字节，旧的独立 `bits-info` 缓冲仅有 32,768 字节。按微码
指令计算写入长度的主机回归在旧分配上触发 ASan 越界。帧内与帧间缓冲
改为按宏块几何分配后通过，220 项主机测试和 ARM 双构建通过。

在 v0.6.30 运行环境临时换入 encoder 候选（SHA-256
`16620713f839fad1111ed65b8830f181078262fd04de91ac635ff913cc5d8847`）。
320×240、1920×1080、1920×1088 的 H.264 MMAP 和 1920×1080 的
DMA-BUF CAPTURE 各通过 6 幅，另有 JPEG 4 幅。1080p H.264 OUTPUT 先停
并重开的转码通过 15 幅及 PTS、LAST/EOS，受保护快照和旧导出缓冲的两平面
逐字节一致。总计 43/43 幅独立软解通过，最低逐帧 Y/U/V PSNR 为
33.31/36.13/35.21 dB。两份系统文件的缓存与 O_DIRECT 读取一致，帧池及
DMA-BUF 归零，独立回退后 v0.6.30 模块标识、五个容器和五项 HTTP 通过。
[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34) 继续跟踪
历史异常的写入归因和复发情况。

### v0.6.31 正式发行包与热部署

源提交 `4b3325537262e51720a0365264ee97ee8cec1ef6`。main CI 和标签 Release
均通过，标签与主线 CI 的运行、源码归档分别逐字节一致。正式运行包
SHA-256 为 `a8e8a0a6cb43fc066fae38fe12ade98d1a459f0b04ad93e5a36d27620b7c0a08`，
源码包为 `c49ac552784b3bff519d155b9696e35d19aee48facdc24f6057d7a34b1b1bd00`。
正式 encoder 与通过候选验收的模块逐字节一致。decoder、GE2D、固件及官方
FFmpeg 与 v0.6.30 一致。

正式包在 S805 上通过 DivX/MPEG 194/194 幅完整内容、PTS 和 LAST/EOS，
原版 FFmpeg 7.0.2 硬解及硬转码各 50/50 幅，直接编码 H.264/JPEG 12/12
及 4/4 幅。H.264/HEVC 两种取消顺序的 60/60 幅和 H.264/JPEG 编码 CAPTURE
三种内存路径的 60/60 幅均通过独立软解与逐帧 Y/U/V 检查。1920×1088
额外验证 6/6 幅，最低逐帧 PSNR 为 39.47/47.98/40.50 dB。H.264 OUTPUT
先停再开后，受保护快照和旧导出缓冲的两个平面与原始字节一致。

00:56 UTC 接受部署。模块标识、原启动标识、五个容器、五项 HTTP、默认
NEON、帧池及 DMA-BUF 归零均通过。`tailscaled` 与 `containerd` 的缓存和
O_DIRECT 读取一致。已执行候选模块的独立回退，正式安装保留校验过的
v0.6.30 整包回退，接受后撤销独立计时器。#34 继续跟踪历史异常和复发。

### 12-05 编码输入直通判定与同步

DMA-BUF 地址查询原来在完整布局判定前同步整个映射；1080 行单平面、
短平面或不匹配跨距随后仍要进入 CPU 复制路径。设备同步移到所有直通
条件通过后，每次重入队仍刷新各平面；复制路径保留成对 CPU 访问同步。
220 项主机检查覆盖独立平面、重复入队、几何/容量/32 位地址边界与错误
传播，ARM 双构建和 additive 补丁一致性通过。

v0.6.31 基线上临时换入 encoder（SHA-256
`a06abba645232cace2aa0ee6c74c680a081599917be082266461c294c9c91e79`）。
H.264/JPEG 各覆盖 MMAP、连续和分散 DMA-BUF、单/双平面 NV12、三平面
YUV420，以及 1920×1080 回退和 1920×1088 直通。16 组共 84/84 幅通过
独立软解、逐帧 Y/U/V、PTS、LAST/EOS 和第 2 幅同 fd 重开，直通/复制
计数分别为 32/52。最低逐帧 Y/U/V PSNR 为 33.03/35.51/34.25 dB。
两份系统文件的缓存与 O_DIRECT 读取一致，帧池和 DMA-BUF 归零；独立
恢复 v0.6.31 后模块标识、五业务/五 HTTP 和原启动标识通过。本项不构成
完整应用吞吐测量，#7 的原 60 秒/1.3× 目标及 #14 全链验收继续开放。

### v0.6.32 正式发行包与热部署

源提交 `9d4299a6a9d9bd4bade6bb5f3bc0637a9f942ef5`。main CI 和标签 Release
均通过，标签与主线 CI 的运行、源码归档分别逐字节一致。正式运行包
SHA-256 为 `2cedfc60e7476d5b578a29a923afabb6f9a651ee7ac06382fd45db792564df78`，
源码包为 `84288e7f88d2ea8a0c01148a3cddb706fd08fe5e9557a25309931070fd1dd444`。
正式 encoder 与上述候选逐字节一致，其余运行模块、固件和官方工具与
v0.6.31 一致。本地 runtime 的构建路径及 ioctl 工具的 build ID 有差异，
部署采用 CI 产物，没有据此宣称本地完整归档可复现。

正式安装通过上述 84/84 幅输入直通/回退矩阵，计数 32/52，全部逐帧
Y/U/V、PTS、LAST/EOS 和同 fd 重开通过。另通过 DivX/MPEG 194/194 幅，
原版 FFmpeg 7.0.2 硬解及硬转码各 50/50 幅，直接 H.264/JPEG 12/12 和
4/4 幅，H.264/HEVC 两种取消顺序 60/60 幅、编码 CAPTURE 三内存路径
60/60 幅及 1088 行编码 6/6 幅。受保护快照与旧导出平面逐字节一致，
系统文件 buffered/O_DIRECT 一致，帧池和 DMA-BUF 归零，无新增内核异常。

06:55 UTC 接受部署并撤销独立回退计时器。模块 build ID、原启动标识、
五个容器、五项本机 HTTP、默认 NEON 均通过；外部一次 5180 探测未通，
未将其等同于本机服务失败。v0.6.31 整包回退及全局/原厂固件和安装状态
先在设备外校验备份，候选已实际执行独立恢复。完整发布资产、输出与诊断
按 SHA-256 归档。#4/#34 的历史故障归因及 #7/#14/#32 全链目标继续开放。

### 12-05 GE2D 导入映射在 fence 后刷新

目标 Linux 5.15.79 的 vb2 不自动为 DMA-BUF 调用内存 prepare/finish。
GE2D 仅在映射附件时同步，后续重复入队或 fence 等待期间的生产者写入
缺少设备视图刷新。所有平面等待成功后，调用既有 dma-contig prepare
回调刷新映射。主机回归模拟等待期间生产者更新，检查每平面重入队、
混合内存队列和等待失败零 payload；旧驱动编译成功后触发缺少刷新断言。
220 项主机检查、ARM 双构建和 additive 补丁一致性通过。

v0.6.32 基线上临时加载 GE2D（SHA-256
`6f4fe197fb29c13719fc231e92c41acf2420b0618353f960fa9a804179687aea`）。
GREY、单/双平面 NV12、三平面 YUV420 的 MMAP/导入缓冲，加裁剪与
3:2 移动色度纹理，共 40/40 幅内容与时间戳通过。GE2D→编码器共享
单平面 NV12 在 320×192 和 1280×720 各直读 6/4 幅，320×180 回退
复制 6 幅，均通过同 fd 重开、完整软解与逐帧 Y/U/V。
未修改 GStreamer 的 decoder→v4l2convert→encoder 链在 1280×720
交付 12/12 幅，encoder direct=12/copied=0，最低逐帧 Y/U/V 为
39.89/42.06/41.06 dB。整组编码最低逐帧为 35.25/42.06/37.31 dB。
系统文件 buffered/O_DIRECT 一致，帧池/DMA-BUF 归零；独立恢复后
v0.6.32 模块标识、默认 NEON、五业务/五 HTTP 和原启动标识通过。

首次预检在加载候选前因旧 tailscaled 散列断言退出。设备已升级至官方
1.106.4，官方归档与在役文件散列一致，缓存/O_DIRECT 无差异，更新
测试基线后验收通过。真实延迟 fence 的缓存顺序由主机模型覆盖，实机
覆盖重复入队和标准所有权交接；完整应用吞吐与 #32 全矩阵继续跟踪。

### 12-05 当前 decoder 缩放与旧导出复验

同一 GE2D 候选与 v0.6.32 decoder 临时组合，H.264/HEVC 1920×1080
分别协商 1280×720、768×576、480×272，各交付 12 幅；两种停流顺序
各在第 3 幅取消，再以同 fd 重播 12 幅。单 CAPTURE、两个 OUTPUT
缓冲，132/132 幅完整可见 Y/U/V、显示 PTS、LAST/EOS 和旧导出内容
通过独立参考。最低逐帧 Y/U/V 为 39.99/41.90/37.29 dB。COMPOSE
与采集尺寸相同时的重开也通过，独立恢复在役包后模块、默认 NEON、
帧池/DMA-BUF、系统文件及五业务/五 HTTP 通过。

参考由本次完整 12 幅输入在工作机软解后缩放生成。初次检查误用了
含取消前 3 幅的 15 幅历史参考，参考帧数检查立即拒绝；保留原检查，
按实际输入重新生成参考后完成全量校验，设备输出未改写。

### v0.6.33 正式发行包与热部署

源提交 `621d6bc5e5f3610faad006fe8aacc1afa9cb3463`。main CI 与标签 Release
全部通过，运行、源码归档分别与 main 产物逐字节一致。运行包 SHA-256
为 `0e8fef3cf8656cd0204c5841f9ecd76084825a00993bd14fb88ca2561e9498f3`，
源码包为 `3ef32c1fe2eca5dfdaf5043d1b4448017dc6e6bdbb4c4cb74744ec10d253b4b3`。
正式 GE2D 模块与上述候选逐字节一致，其余运行模块、固件和官方工具
与 v0.6.32 一致。

正式安装通过 DivX/MPEG 194 幅、原版 FFmpeg 硬解/转码各 50 幅、直接
H.264/JPEG 12/4 幅、H.264/HEVC 取消重开 60 幅、编码 CAPTURE 导入
60 幅和 1088 行编码 6 幅。随后临时启用正式包 GE2D，完整复验上述
40 幅格式/裁剪、16 幅共享编码、标准 GStreamer 12 幅及 decoder 缩放
132 幅，逐帧内容/质量/PTS、旧导出、模块标识与各次独立恢复通过。

传输归档期间，首次安装的 900 秒独立计时器到期，自动回退 v0.6.32，
模块、系统文件和五业务/五 HTTP 核对通过。保留首次输出和回退日志，
同一正式包再次安装后，原版 FFmpeg 50/50 和直接 H.264/JPEG 12/4 幅
独立内容检查通过。09:46 UTC 接受最终部署，停止独立计时器。默认
NEON、帧池及 DMA-BUF 归零、五业务/五 HTTP、原启动标识、两份系统
文件读取及固件/安装状态一致；v0.6.32 回退目录与设备外完整备份保留。
原件按 SHA-256 归档。完整应用 1.3×、动态源裁剪/尺寸切换、真实延迟
fence 和超时故障的全部硬件矩阵，以及历史故障归因继续由相关 issue 跟踪。

### 12-05 GE2D 混合目的面的双向 DMA

BLEND_OVER 将 CAPTURE 作为 SRC2 背景读取。目标 vb2 默认 CAPTURE
方向为 DMA_FROM_DEVICE，未覆盖 CPU 更新背景后的设备读取；队列改为
双向 DMA，沿用既有 dma-contig prepare/finish 和导出映射。真实队列
初始化回归核对方向，新增可复用 RGB 内容客户端覆盖背景逐帧变化。
221 项主机检查、ARM 双构建和 additive 一致性通过。

v0.6.33 上临时加载候选，MMAP/导入两种路径的 RGB 通道、COPY/CONST/
OVER 及 0/90/180/270 度旋转共 26 组、78 幅通过可见像素检查，混合
容差为 1；NV12M 导入缩放另有 4 幅通过。系统文件读取一致，DMA-BUF
归零，独立恢复后模块、五业务/五 HTTP 和默认 NEON 通过。

P0 本轮完成 20 秒四轮网络与系统文件取证，未见新异常或定位线索，
按用户指令暂时搁置 #4/#34。原 60 秒 OpenList 命令在 v0.6.33 上交付
1800/1800 幅、30 个 HLS 分段，音画时间线与 997 Hz 音轨检查通过；
墙钟 71.94 秒（0.834×），解码转换 32.50 秒、编码输入复制 9.90 秒，
最低 CmaFree 为 0。完整应用 1.3× 目标继续开发。

### 12-05 GE2D 导入完成同步与编码连续输入

vb2 对导入 DMA-BUF 不执行 prepare/finish。GE2D 在 fence 等待后已手工
prepare，现于硬件访问结束、交付缓冲前对同一平面配对 finish。新增只用于
测试的 fence 控制模块和客户端，在源/目的面上挂接人工触发的预留 fence。
meson-venc 新增只读参数 `input_contiguous`，默认关闭；开启后原始 MMAP
输入使用 CMA 写合并缓冲，由 MFDIN 直接读取。主机全量检查与 ARM 构建
通过，构建无警告。

`086fa43` 构建的 GE2D 与编码模块在 v0.6.33 上临时加载。fence 客户端覆盖 GREY、
NV12M、BGRA32，源面/目的面、共享/独占 fence、超时与两种停流顺序，
每次失败或取消后再完整恢复一次，56/56 组内容与时间戳通过。导出方为
非缓存映射，这 56 组只验收 fence 等待，缓存完成配对由主机检查覆盖。RGB/混合
26 组和 NV12M 导入缩放 4 幅同时通过。连续输入下，H.264 320×240、
642×362、1280×720、1920×1080 与 JPEG 320×240、1280×720、1920×1080
共 32 幅全部直读，复制为 0；独立软解完整，最低 Y 分别为 38.86 dB 和
33.03 dB。测试后 DMA-BUF 与帧池归零，独立恢复后模块标识、系统文件
读取和五业务/五 HTTP 通过。

原 60 秒 OpenList 命令使用同一编码模块交付 1800/1800 幅、30 个 HLS
分段，音画时间线和 997 Hz 音轨通过，编码 1800 幅直读、复制 0。同一功能
的早期候选开始前负载为 1.26，墙钟 59.77 秒（1.004×），解码转换 31.23 秒。本次复验
为 68.18 秒（0.880×），解码转换 31.40 秒；开始前 1 分钟负载为 3.06，
另一进程持续占用一个 CPU，不能作为提速对照。两次最低 CmaFree 均为 0。
本次收集时恢复脚本覆盖了运行阶段的健康日志，清单中仅该文件不一致，
其余输出按清单校验。编码复制已消除，解码转换成为主要 CPU 开销，1.3×
目标继续由 #7 跟踪。默认部署仍为 v0.6.33，原件按 SHA-256 归档。

审查发现连续输入模式按硬件画布检查 `VIDIOC_CREATE_BUFS` 的平面尺寸，
高度不是 16 的倍数时会拒绝 `G_FMT` 给出的可见尺寸。修正后画布尺寸只用于
`VIDIOC_REQBUFS` 分配。`4685da1` 的模块在同一套临时加载与恢复流程下复验：
fence 56/56、RGB 26 组、NV12M 4 幅与 32 幅 REQBUFS 直读均通过；H.264/JPEG
642×362 与 1920×1080 用可见尺寸 CREATE_BUFS 共 16 幅走复制路径，直读 0、
复制 16，全部软解且最低 Y 不低于 33 dB。测试后 DMA-BUF 归零，独立恢复与
健康检查通过。

### 12-06 H.264 P 帧峰值预算重试

OneCloud S805 / Linux 5.15.79-meson 以在役 v0.6.33 对照临时编码模块
（SHA-256 `149f44c80b223610090d587c3551425eb4b7a310b995306b9bea8e1426436a47`），
只替换 meson-venc。640×360 NV12 运动图案为 30 fps、目标 500 kbps、GOP 30，
IDR QP 26、P 帧初值 QP 22，第 3 幅起将测试用峰值提回 6 Mbps。19 KiB CPB
与 572,640 bps 的峰值给首个 P 帧 9,785 字节额度，比原模块的 10,437 字节
低约 1/16。原模块在该幅按预算结束队列；候选以 QP 23 重试为 8,448 字节，
交付 12/12 幅，原版 FFmpeg 严格软解通过，仅首幅为关键帧，最低逐帧
Y PSNR 36.01 dB（无预算的原模块流为 36.05 dB）。

硬件重复编码不逐字节一致，同一命令后段 P 帧会差几个字节，因此不以整流
字节相等作对照。不启用预算时，两版逐幅 QP 相同，候选没有重试。原模块
关闭码控、按重试流的 QP 序列直接编码两次，前三幅均与重试流逐字节相同，
其中一次 12/12 幅相同；按 QP 22 序列编码的前三幅与原模块码控流相同。
重试流的第三幅与原模块以 QP 22 图像为参考的第三幅不同。可见重试结果就是 QP 23
直接编码，后续 P 帧以重试后的重建图为参考。PSNR 无法区分参考来源，
质量更好的参考在跳过块中总会提高画质。

测试后独立恢复原模块，模块标识、启动标识、系统文件读取和五业务/五 HTTP
通过。原件按 SHA-256 归档。普通平均码率可达性与严格 CBR 继续由
[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24) 跟踪。

### 12-06 v0.4.0 热回退演练

OneCloud S805 / Linux 5.15.79-meson，在役 v0.6.33（`621d6bc`）上演练
整包退回已发布 v0.4.0（源 `89dd558`，运行包 SHA-256
`32f0e975e800a67d8b96e69c592a79e176d7aa297c1e29454431008195bf77aa`）。
演练套件先在设备上只读预检：v0.4.0 包清单、内核、板级 compatible 和
Overlay provider phandle 全部匹配，生产 state journal 覆盖全部 12 份
在役固件，生成不可变生产快照与演练 state。

独立恢复计时器先行武装。停止编解码 unit 后切换固件与 journal 指针：
`meson8b-runtime.dtbo`、`meson8b_mpeg12.bin`、`meson8b_mpeg4.bin` 换为
v0.4.0 版本，移除 v0.4.0 不存在的 `meson8b_h263.bin`、`meson8b_jpeg.bin`
和 `meson8b_mpeg4_3.bin`，其余九份逐字节相同；随后原子交换运行目录。
v0.4.0 三个模块实测 build ID 为 `5f0c8cd1`、`e05af579`、`2da4bdcc`，
unit 正常启动并 probe 两个设备。包内静态 FFmpeg 6.1.1 的
`h264_v4l2m2m` 解码 `h264-smoke.mp4`，50/50 帧 MD5 与软件参考逐字节一致。
直接 V4L2 客户端编码 320×240 NV12 10 幅，帧数、所有权、时间戳和 EOS
通过；主机严格软解 10/10 幅，仅首幅为关键帧。v0.4.0 下五业务、五项 HTTP、
容器列表和启动标识与演练前一致，解码池归零。

演练结束后恢复流程实际执行：停止 unit、交换回生产运行目录、恢复 12 份
固件与 journal 指针、重启 unit。v0.6.33 模块 build ID、五业务、五项 HTTP、
启动标识和系统文件读取复核通过。首次尝试在自定义健康脚本的
`capture_ge2d` 参数检查处失败（v0.4.0 无此参数），第二次因残留演练目录
使交换后多出一层目录，v0.4.0 的包清单校验正确拒绝加载；两次均由恢复
计时器还原，第三次完整通过。该演练覆盖热降级运行与还原，不包含冷启动、
异常重启或长期停留在 v0.4.0 的验收。原件按 SHA-256 归档。
见 [#6](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/6)。

### 12-06 GE2D 命令超时隔离与重载恢复

OneCloud S805 / Linux 5.15.79-meson，在役 v0.6.33 运行时上临时加载
GE2D 候选（build ID `e289e5ae...`，文件 SHA-256
`c56ce12ed581f6471b4ae9f6aa89b2ed3d2ec058eedd2286e7b1c0a51007a23b`）。
测试 Overlay 只暴露 GE2D 节点，`command_timeout_us` 设为 1，执行
`ge2d-copy` 1920×1088 三幅。第三幅命令等待超时，驱动记录
`command interrupt timed out, switching to polling` 和
`GE2D command failed: -110`（`-ETIMEDOUT`），客户端该幅带
`V4L2_BUF_FLAG_ERROR`；随后再次 STREAMON 被以 `EIO` 拒绝，离线隔离生效。
卸载并重新加载同一模块后，探针自检通过，64×64 五幅复制的内容与时间戳
PASS，说明复位和重初始化可恢复。

之后卸载候选模块，恢复正式编解码服务；三个模块 build ID、五业务、
五项 HTTP、容器列表和启动标识与测试前一致。该轮覆盖独立 GE2D 命令的
强制超时、隔离和重载恢复，不包含 decoder 共享链内的转换超时、复位控制
失败注入或 1080p 完整管道。原件按 SHA-256 归档。
见 [#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31)。


## 12-06 固定连续 CAPTURE 共享池候选

源码 `19a1aa122ecb6dbcd83eb646b15a6caa92c64d00` 增加显式固定连续
CAPTURE 池和共享 HLS 入口。默认服务加载 NEON，工具使用原版 GStreamer
与官方未修改 FFmpeg。228 项主机检查、原 5.15.79-meson ARM 外部/additive
构建及源码一致性通过，main CI 通过。该 1080p 输入的标准 allocation query
请求五个 CAPTURE 缓冲，因此共享配置采用五个约 3 MiB 的导出缓冲。

候选模块 SHA-256 为 decoder
`510877a085eb9d3caf9d7afdf09fc7a1f5509f43eaac91a1bd88dbae78b14e67`、encoder
`149f44c80b223610090d587c3551425eb4b7a310b995306b9bea8e1426436a47`、GE2D
`c56ce12ed581f6471b4ae9f6aa89b2ed3d2ec058eedd2286e7b1c0a51007a23b`。

1080p H.264 共享短链 60/60 幅独立软解及逐帧全平面质量通过，最低
Y/U/V PSNR 为 35.56/43.53/37.24 dB，GE2D 直接交付和编码直接读取均为
60，编码复制为零。但试验后保存到 Tailscale 三页 3,664 字节的缓存读取
与 O_DIRECT 差异，故整体验收未通过。另一轮保存到 FFmpeg 两页 6,050
字节差异，直接磁盘读取与发行包散列一致，保存原件后做定向缓存失效并
恢复 v0.6.33。上述读取差异的机制继续由 #34 调查。

完整 60 秒 H.264/AAC 共享链交付 1800/1800 幅，GE2D 和编码直接计数均为
1800，复制为零，命令墙钟 65.98 秒。后续原版 ffprobe 以 SIGABRT 退出，
HLS 内容、PTS 和音轨验收未完成。首次失败媒体被临时目录清理；入口已
修正为保留失败媒体和 probe stderr，主机回归覆盖保留行为。

设备随后离线，用户重启后根分区仍为只读，ext4 错误计数 13、最后错误
函数为 `ext4_lookup`。通过 RAM 中的 containerd 元数据恢复五个容器，
四项业务/终端 HTTP 曾通过；Nginx/PHP 的 RAM 日志与缓存恢复结果尚未
取回，设备在默认 NEON、未继续硬件试验时再次离线。RAM 恢复在重启后
失效，根文件系统与完整应用验收继续开放。当前正式运行包为 v0.6.33，
本候选未发版或正式部署，#14/#32/#34 保持开放。原始字节、失败输出记录
和恢复记录已按 SHA-256 逐项校验归档至工作区外，保留本机私有原件，
无永久公开附件。用户后续报告设备红灯无法启动，具体启动阶段与原因仍待
启动和存储证据确认。后续工作按用户要求在主机上继续。


## 12-06 恢复顺序与 GE2D 错误传播主机修复

恢复入口在核对目标内核/板型及原 unit 身份后，先按 encoder、decoder、
GE2D、runtime 顺序卸载候选并停止服务，再校验完整安装包。工具或其他
载荷校验失败时返回错误，已卸载的候选和已停止的服务保持该状态。包
校验通过才重启原服务并核对默认模块、节点、帧池和包清单。目标不符、
unit 被覆盖或待 reload 的条件仍在卸载之前拒绝。

解码器 GE2D 调用的错误直接传回 CAPTURE。主机真实转换函数回归覆盖
缓存 MMAP、连续 MMAP 和 DMA-BUF 三种内存的六类引擎错误，成功帧、
GE2D 直接帧和复制计数均无增量。既有交付回归验证 ERROR、零 payload、
源切换 LAST 与最终 EOS 元数据，Motion JPEG 及提交前的分配失败回退
继续通过。分别重新引入校验阻断卸载和超时 CPU 回退，两个回归均检出。

本批完成 229 项 make test，包含 C ASan/UBSan 和文档检查。原 5.15.79-meson ARM 外部/additive 双构建及源码一致性通过。当前工作由
用户限定为主机开发，真实
DMA/cache/fence、客户端错误可见性和设备恢复仍待硬件验收，#31/#34 保持
开放。本批修复没有确定此前红灯、文件系统错误或读取差异的根因。

本批驱动提交 `1f3076b124527cc39ce34b6083c299c01a160ab7`，decoder 模块 SHA-256 为
`8fb556ec9376c46b3ef3e3cdcc80e22b5419852c72e45aa03b1b635f691097b6`。独立源码包验收在同一提交源码上执行。

## 12-06 会话资源与媒体工具主机修复

VDEC 在创建 M2M 队列前初始化会话格式、锁、列表和工作项。控制初始化
失败时先释放 M2M 上下文再释放设备；正常关闭在退出文件句柄、注销事件
后释放控制处理器。真实生产 open/close 函数的 ASan/UBSan 回归覆盖六种
分配失败和 32 次打开/关闭，全部资源配对释放。分别去掉上下文释放和
控制处理器释放时，回归均在运行时检出泄漏。

共享 HLS 入口使用 Linux `renameat2(RENAME_NOREPLACE)` 原子发布，已有
输出目录或悬空符号链接不会被覆盖；失败媒体保留在新建的独立目录中。
输入拒绝非有限时长、无效帧率和尺寸，输出核对包数、H.264 与原尺寸、
可选的双声道 48 kHz AAC 包。性能基线工具在超时、启动失败或中断后
停止并回收采样线程，拒绝非有限质量数值，保留相同帧的正无穷 PSNR
按 99 dB 记录的既有行为。包数和元数据检查不代替独立软解与像素验收。

RV30 工具按官方 FFmpeg 7.0.2 的混合端序偏移和 RPR 前缀规则检查所有
slice，拒绝后续 slice 截断、保留位、越界索引及同一图像内的尺寸不一致。
[FATE rv30.rm](https://fate-suite.ffmpeg.org/real/rv30.rm)（SHA-256
`e448c7720cff6a2eec9c20ce12d577c5d5c2d6748ecd4acc09102e3e08c67106`）
共 109 个图像包、174 个 slice，通过尺寸选择检查，均选中 352×240。
这只验证切片表和 RPR 前缀，S805 FIFO/LMEM、参考回收和硬件内容仍待验收。

本批 238 项 `make test`、C ASan/UBSan 和文档检查通过。全部操作在主机
完成，生产继续使用官方未修改 FFmpeg；没有操作 WanOS、发布版本或部署。
本批修复未确定此前读取差异、文件系统损坏或红灯启动故障的根因。

原 5.15.79-meson 的完整内核、外部/additive 模块、测试模块、补丁/源码
一致性及 vermagic 检查通过。驱动提交
`92d945d3ea205fe807d8d62ebdaac0540f10bbcf`，decoder 模块 SHA-256 为
`5599ff2faad61c8d38c60192729d2c5f3b63f8f7eae6300c975985ee2b7c9134`。
同一提交的独立源码包完成全部文件散列校验；限制 Git 父目录发现、只使用
包内固定源输入后，238 项 `make test` 和文档检查通过。

## 12-07 测量取消与共享入口解析主机修复

提交 `134f65fd872b16a4cf898bae4f341a1712d0e5b7` 修复测量超时只终止
直接子进程的问题。命令使用独立本地进程组，取消时先发送 SIGTERM，
最多等待 5 秒让包装器清理独立会话中的工作进程，再强制清理残留组并
回收直接子进程。真实 Python 进程回归覆盖超时子进程、包装器清理和
测量 CLI 收到 SIGTERM。报告/日志拒绝与输出、参考或待验证测量文件
重合，包括软/硬链接。Docker daemon 或远程任务仍由调用方管理取消。

共享输入文件名按 GStreamer 属性语法转义。真实解析库覆盖普通名、空格、
反斜杠、引号/管道符组合、换行和中文；CI 与构建依赖增加该主机库。
ffprobe 记录媒体错误时即使返回 0 也拒绝探测。主机损坏 MP4 复现中，
ffprobe 返回 0 且记录 AAC 解析错误，新入口明确拒绝；恢复旧解析/忽略
probe 错误时，两个回归分别失败。

官方主机 FFmpeg 的纯软件 HLS 链完成独立测量与验证：30/30 幅软解、
逐帧全 Y/U/V 与输入参考相同；48 个 AAC 帧共 49,152 个 48 kHz 样点，
解码音频 1.024 秒，最大音画起止偏差 21.334 ms，通过 50 ms 门槛。
该结果只验证主机工具流程，不作为 S805 的内容或性能结果。

244 项 `make test`、C ASan/UBSan 和文档检查通过；运行包 69 文件完整
校验通过，FFmpeg 标记为 `upstream`。驱动和固件没有修改，本轮没有
连接 WanOS、进行硬件验收、发版或部署。
同一实现提交的独立源码包完成全部文件散列校验，并在禁止发现父目录
Git、只使用包内固定源码输入的条件下通过 244 项 `make test` 和文档检查。

### 帧哈希验收格式

提交 `42445acfd4ba93704eb9f38149c2878e0171f9cf` 修复独立帧哈希工具将
普通文本或相同 side-data 哈希误判为图像相同的问题。工具验证 FFmpeg
`framemd5` 的完整主字段和可选 side-data 字段，比较主图像 MD5、流号和
帧字节数；尾帧缺失和首个差异帧的诊断保留。回归覆盖普通文本、短/非法
MD5、零字节帧、截断 side-data、相同附加哈希下的不同图像，以及真实
官方 FFmpeg 生成的输出。PTS 和像素几何仍按各自验收入口检查。

本增量主机与独立源码包各 247 项 `make test`、C ASan/UBSan 和文档检查
通过。未连接 WanOS，未新增驱动硬件、根因定位或部署结论。

## 12-07 解码输入容量与停止命令主机修复

提交 `a052be4088992e04fdde1de157cb68a79bf7dd7c` 区分永久超容量与临时
VIFIFO 回压。原始或转换后的输入预留若超过 VIFIFO 扣除 6 KiB 内部
FIFO 后的容量，驱动在图像准备和 DMA 提交前将缓冲标记 ERROR 并终止
两队列。预留包含 4 KiB 最小包、WMV3 最坏头部扩展与 JPEG 尾部窗口，
使用 64 位计算避免 32 位加法回绕。容量足够但暂时缺空间仍返回 EAGAIN，
保持输入排队。该预留边界不表示更大单幅图像可以分段提交。

同一提交将 DECODER_CMD 的 codec 回调读取移入会话锁，避免等待锁期间
另一线程结束旧流、切换格式并启动新流后仍调用旧 drain。真实生产函数
回归覆盖锁前格式切换、停止过程中的 STREAMOFF/重开、EOS 失败、输入
准备与 DMA-BUF 同步失败、永久超容量和临时回压。分别恢复旧容量判断
与锁前回调读取时，回归均在运行时失败。

提交 `aeed117` 的主机码率测试使用 128 位算术核对生产 64 位的预算、
桶容量、满度和下一幅目标。336 组配置、21,504 次更新覆盖最高/最低
码率、最大帧周期、分数帧率、QP 范围和 I/P 偏移边界，全部通过；该宽位
核对在支持 `__int128` 的主机运行。没有改变码率算法、P 帧 QP32 上限
或开放 CBR，低目标可达性继续等待实际内容/码量证据。

本批 247 项 `make test`、C ASan/UBSan 和文档检查通过。全部工作在主机
完成，官方 FFmpeg 和固件没有修改；没有连接 WanOS 或进行硬件验收，
本批修复没有确定历史失联、读取差异、文件系统损坏或红灯故障的根因。
同一实现提交的独立源码包完成全部散列校验，并在禁止发现父目录 Git、
只使用包内固定源码输入的条件下通过 247 项完整检查。恢复 32 位头部
长度加法后，永久超容量回归也在运行时失败。

原 5.15.79-meson 的完整内核、外部/additive 模块、测试模块及 vermagic
检查通过，补丁与 76 份驱动源码一致。decoder 模块 SHA-256 为
`b098526cb7a076101f82558852305b34e1dc5e20af4f2575ad50046a24c56149`。

## 12-07 解码导入 DMA-BUF 同步与格式切换主机修复

提交 `4db8f81907b08f4524e36cd5b90ee86e55ab9173` 在 `amvdec_ge2d_capture`
向导入的 DMA-BUF CAPTURE 缓冲提交 GE2D DMA 之前调用 `mem_ops->prepare`
（在等待隐式 fence 与任何填充清零之后），并在转换返回后无论成败均成对
调用 `mem_ops->finish`，补齐 vb2 对 `V4L2_MEMORY_DMABUF` 跳过的缓存维护。
独立 JPEG 解码在 CPU 解包写入前等待导入 CAPTURE 缓冲 fence，要求 3 个平面，
修复稀疏 `dbuf` 下 `dma_buf_begin_cpu_access` 失败时的索引越界/泄漏，并传播
`dma_buf_end_cpu_access` 错误。`vdec_s_fmt` 在切换 OUTPUT 格式后同步更新
`sess->pixfmt_cap`，避免 `JPEG`（`YUV420M`）与视频格式（`NV12M`）之间
切换后沿用不兼容的 CAPTURE 像素格式与平面数。

真实生产函数 ASan/UBSan 回归覆盖 GE2D 导入缓冲成功与失败路径上的
`prepare`/`finish` 配对、JPEG 3 平面与 fence 超时/中断及稀疏 `dbuf` 清理、
以及 OUTPUT 格式切换时的 CAPTURE 像素格式重协商。分别移除 `prepare`、
`finish`、格式回写、JPEG fence 等待和稀疏 `dbuf` 索引修复后，对应回归
均在运行时失败。

本批主机与同提交独立源码包（全部散列校验、禁止父目录 Git 发现）各 248 项
`make test`、C ASan/UBSan 和文档检查通过；69 文件运行包校验通过，FFmpeg
标记为 `upstream`。原 5.15.79-meson 的完整内核、外部/additive 模块、测试
模块、checkpatch（0 错误/0 警告）及 vermagic 检查通过，补丁与驱动源码一致。
decoder 模块 SHA-256 为
`872179d53421b169af31caa748d8fa4cd55f4cb87973db8480d9fd556acb421b`。
全部工作在主机完成，未连接 WanOS 或进行实机 DMA/缓存/内容验收；本批修复
未确定此前读取差异、文件系统损坏或红灯启动故障的根因。

## 12-07 编码输出发布事务与 DMA-BUF / 固件声明主机修复

提交 `c60a2c514dc635fc372123c18293255273c97a48` 在 `venc_encode_frame` 中将
CPB 速率上限检查置于写入 CAPTURE 之前，并将 `venc_account_picture` 的成功
记账推迟至 `venc_capture_write` 成功之后执行，避免在输出发布失败（如导入
DMA-BUF fence 超时或 CPU 访问错误）时发生二次记账、扣除虚拟 CPB 预算及污染
码率控制、统计和参考帧状态；同时保持 CPB 超限帧在写入 `dst` 前即返回
`-EOVERFLOW`。`venc_in_vaddr` 提取共享 `venc_in_vunmap` 辅助函数并在
`dma_buf_vmap` 返回 `is_iomem` 映射时立即解除映射并清理状态，不再保留至
`venc_in_unmap`。`vdec_platform` 补全 `MODULE_FIRMWARE("meson/vdec/meson8b_jpeg.bin")`，
使每项 Meson8b 格式条目的 `firmware_path` 均有对应模块声明（`modinfo` 验证
通过）。

新增主机 ASan/UBSan 生产函数回归与固件声明检查覆盖：`venc_encode_frame` 与真实
`venc_account_picture` 联调下的发布失败、CPB 超限拒绝与正常记账晋升，
`venc_in_vaddr` 对 `is_iomem` 映射的即时清理及 `venc_in_unmap` 防重复解除，
以及 Meson8b 解码器固件声明完整性。分别回退 `venc/venc.c`、`venc/input.c` 与
`vdec/vdec_platform.c` 修改时，对应测试均在运行时失败。

本批主机与同提交独立源码包（全部散列校验、禁止父目录 Git 发现）各 251 项
`make test`、C ASan/UBSan、shellcheck 和文档检查通过；69 文件运行包校验
通过。原 5.15.79-meson 完整内核、外部/additive 模块、测试模块、
`checkpatch.pl`（0 错误/0 警告）及 vermagic 检查通过，补丁与驱动源码一致；
`vdec/meson-vdec.ko` 与 `venc/meson-venc.ko` SHA-256 分别为
`e29031e7ecf6abab44fdf065673cb2e001704cdd27f837a3a7a727fc450115fc` 与
`56131a225dc35928b3de7246f2fa6e9b4f870c3dcf11b8a3b453bd72d8d3efa4`。
全部工作在主机完成，未连接 WanOS 或进行实机编解码/内存验收。

## 12-07 主机故障回滚与协议检查

驱动提交 `efab7f7` 统一 CAPTURE 的平面数、零偏移和容量检查，保留
SOURCE_CHANGE 时旧缓冲承载 LAST 的流程。H.264 扩展 SAR 任一项为零时
保留最近有效比例。JPEG 编码的无效完成结果执行硬件停机，JPEG 排空仍有
未消费输入时返回错误。解码启动失败释放 canvas 并清空 VIFIFO 指针。
ESPARSER reset 错误传回启动流程，已启动的 decoder 和时钟回滚。HEVC
时钟、电源和隔离设置失败释放此前资源，GE2D probe 失败先断言 reset
再关闭时钟。

真实函数 ASan/UBSan 回归覆盖上述失败点、正常输入、尺寸切换和恢复路径。
恢复零值 SAR、缺少偏移检查、JPEG 错误停机/排空、canvas 清理、parser
启动错误或 GE2D reset 回滚中的旧逻辑时，对应回归在运行时失败。
原 5.15.79-meson 完整内核、外部/additive 模块、测试模块和 vermagic
检查通过，76 份驱动源码及 additive 补丁一致。decoder、encoder 和 GE2D
模块 SHA-256 分别为
`546fd528493fa4d58c4a46865676dae9f89d3795b23ffaa3dcdccc3a04309d8b`、
`9d96eead21193874b2e456c80db08630032e188a211f5b22a61006535f369c2f`、
`efc1bd0a0b5cf0236ca40b8b88c83a319846e017e810e0d416a8c7dde073e986`。

协议工具提交 `e948266` 读取完整 AVS JiZhun 序列头，核对尺寸、采样、
帧率和 marker，检查相邻 start code 截断，保留 AU 原始字节范围。
两条原始 JiZhun 参考分别得到 5 与 7 个图像。RV30 工具增加图像类型、
PTS 和首宏块范围/递增检查，109 个包、174 个 slice 的原始 FATE 样片通过。
LMEM 基准尺寸不能超过 8-bit 分量可表达的范围。MVC 预算工具复现固定
厂商分配公式，1920×1088 双视图 Level 4.1/四参考，加固件工作区与
4 MiB VIFIFO 为 69,085,184 字节。320×240/五个额外 CAPTURE 缓冲通过
64 MiB 预算检查，实际布局与内容仍需接入验收。

WMV3 检查工具区分 FINTERPFLAG 与 RES_RTM_FLAG，固定微码读取与四种
组合通过回归。归档原始 Annex L 的四条输入共 1,960 个图像包通过完整
分包/字段检查。完整早期语法转换仍需 TTBLK 熵边界、SKIPMB/MVTYPE
bitplane、运动预测和系数解析，现有 trace 驱动改写保留为研究材料。
DivX 时间戳转换拒绝空输入、无效时基、零/重复/递减的客户端时间戳。

恢复工具提交 `730651b` 校验并落盘临时固件、备份与回滚日志，原子
替换目标。拷贝中断和校验失败时原文件保持完整，重试回滚通过主机测试。
本批 267 项 `make test`、C ASan/UBSan、shellcheck 和文档检查通过。
同一提交的隔离源码包在完整散列校验、禁止父目录 Git 发现的条件下，
267 项 `make test`、C ASan/UBSan、shellcheck 和文档检查均通过。
全部操作在主机完成，真实 DMA/缓存、编解码内容和设备恢复继续等待
可恢复的硬件入口。

## 12-07 WMV3 独立熵转换与邮箱重放

提交 e851400 加入独立主机 WMV3 Simple/Main 早期语法转换。Annex L
分包后完整读取帧头、bitplane、宏块 DC/AC 熵边界和运动状态，将早期
TTBLK 子块模式转为 RTM 表达，并补偿第一列 4MV 的显式差分、CBP 隐式
零差分和跳过宏块。需要补入差分时改写 skip plane 为 RAW，稳定保留
同一源位位置上的多个宏块标志顺序。原始系数、关键帧和时间戳保持不变；
截断或不支持的工具拒绝，完整转换后原子发布且不覆盖已有文件。

原始 Simple、Main、Halo 2 与 niceday 四条 I/P 输入分别含
503、559、409、489 幅，共 1,960 幅。转换前后均由未修改的 FFmpeg
严格软解，完整 framehash 行的像素散列和时间戳逐一相同；各输入的末尾
均为已知有界 Annex L 的 demux EOF，而非解码器读位/损坏错误。
niceday 处理 33 处 4MV 差分，其余三条未需要运动修正；四条合计
175,925 处 TTBLK 改写，最大尾部填充为七位。再次转换 RTM 输出与输入
逐字节相同。B/BI 的独立合成三图参考通过，仍未穷尽自然 B 流。
multires、resync marker、旧变换与 intra-X8 明确拒绝。

帧头 1,536 组合成输入及上述 1,960 幅逐一对照固定 FFmpeg 7.0.2
实际帧头函数的耗位、字段与 bitplane。七种 bitplane 的 224 组输入、
全部 TTBLK/继承 TTMB/子块组合、渐进 1MV/4MV 预测、八套 AC 码表与
普通/三类 escape、跨块 escape-3 状态均对照原版实际函数，C 参考使用
ASan/UBSan。截断、嵌套 escape、扫描越界、无 LAST、状态失败回滚和
错误输出发布有回归。测试直接读取固定上游归档，不依赖本机 trace。

提交 6900372 的 codec-events 重放 AVS 双场、RV 单显示引用和 MVC
双视图 POC 配对，核对各槽的回收字与邮箱确认。两种场/视图到达顺序、
重复释放、忙邮箱、未配对及未释放所有权的 drain 通过错误回归；
reset 显式放弃旧所有权，缺少策略的 MVC drop 通知拒绝。
提交 ef5eda8 修复被重复方法名隐藏的 CAPTURE 几何回归，删除完全
重复的编码输入映射测试，并使测试发现检查拒绝重复测试方法。

本批 291 项 make test、C ASan/UBSan、shellcheck 和文档检查通过。
make test 与 ARM FFmpeg 工具构建共享固定上游归档下载入口，下载后先
检查 SHA-256 再原子落盘；冷环境不依赖本机预先准备的 FFmpeg 源码。
驱动、固件及 ARM 模块沿用 efab7f7 的构建身份，未发生驱动变更。
主机转换和协议重放不等于驱动透明接入或实机内容验收；WanOS 未连接、
未发版、未部署。新增入口见 [WMV3 主机转换](codec-parity.md#wmv3-主机早期语法转换)。

## 12-07 WMV3 原生输入转换候选

提交 809602d 将独立熵转换移植到 VC1L 输入准备，早期流自动规范化
TTBLK 和 4MV。会话保留原始序列，首包及重发序列头向固件发送 RTM
标志；RTM 输入沿用原有直送行为。输入和序列状态只在完整转换成功后
提交。普通内存暂存不增加 CMA 帧池，ESPARSER 预留额外 2 KiB 增长，
同时检查 OUTPUT 容量及 VIFIFO 边界。早期 multires、resync marker、
旧变换、intra-X8 和 Complex 档次继续拒绝。

四条原始 I/P 长样片的原生 C 输出共 1,960 幅，与独立主机转换器
逐字节一致，原版 FFmpeg 严格软解的全帧散列和时间戳逐一相同。
2,465 个 VLC 符号、全部元数据、224 组 bitplane 和 21,120 组
渐进运动预测通过实际原生函数的 ASan/UBSan 回归；预测参考此前已
对照固定 FFmpeg 实际函数。B/BI 合成参考覆盖跳过、direct 编码、
interpolated、无系数和 intra 宏块，保持三幅内容/时间戳一致。
这些 B 流不扩展为自然 B 流或硬件验收。

首包和缓存序列/重发状态的三处分配失败、合法分包下的熵截断、
基本前缀容量不足，以及前缀可容纳但转换增长不足的失败均保持输入
字节与原序列状态不变，全部临时分配释放。真实 VC1 输入事件及
ESPARSER 增长/排空事务回归通过。

本批 295 项 make test、C ASan/UBSan、shellcheck 和文档检查通过。
原 5.15.79-meson 完整内核、外部/additive 模块与测试模块构建、
79 份源码/补丁一致性和 vermagic 通过；checkpatch 为零错误、
零警告和零检查项。主机候选 decoder SHA-256 为
43d97a4c973a787fd0f827b25c1c8c3f8683090f5cd91cdaf8580403bc181113。
encoder 和 GE2D 延续 efab7f7 的构建身份。所有检查在主机完成，
未连接 WanOS；固件实际执行、全链 DMA/缓存、取消/重开、硬件性能、
发版与部署继续等待实机验收。

## 12-08 GE2D CAPTURE 同步方向与共享引用

decoder 的 GE2D CAPTURE 队列改为双向 DMA。直接写入前由 CPU 清零的
行尾/底部填充，以及 CPU 回退写入，都需要在导入面设备同步时保留；
旧 DMA_FROM_DEVICE 方向在固定 ARMv7 实现中执行缓存失效，不能保证
保留这些 CPU 写入。默认 NEON 和连续 CAPTURE 的分配器选择延续原行为。

新增联调执行真实队列初始化、decoder 转换和固定 5.15.79 的 vb2
prepare/finish 回调，以独立 CPU/设备视图检查填充清零、反复入队、
几何切换及先 prepare、后 GE2D、再 finish 的顺序。fence 超时和容量
不足不提交 DMA；命令失败仍配对 finish，不增加成功帧和复制计数。
仅恢复旧方向时，该回归在运行时失败。

另一项回归执行固定内核的分配、导出、VMA、attach/map/unmap/detach
及真实编码器输入函数。每个下游设备使用独立 SG 映射，两个下游
导入者、fork 后的 VMA 与用户 fd 分别持有引用；源队列释放后新分配
不覆盖旧面，最后引用释放才归还 DMA 内存。四种释放顺序、导入
分配失败、非连续范围、方向切换、缓存映射复用与解除 CPU 映射通过
ASan/UBSan。调用方的 fd 引用取得和 DMA/缓存操作仍为主机替身，
不是实际 STREAMOFF/REQBUFS 全栈或硬件并发验收。

297 项 make test、C ASan/UBSan、shellcheck 和文档检查通过。
原 5.15.79-meson 完整内核、外部/additive 及测试模块构建、
79 份驱动源码一致性和 vermagic 通过。checkpatch 为零错误、
零警告、零检查项。候选 decoder SHA-256 为
75e787a6b98db297d4e43952e1f312d6a611f860f8b07d87aae10213595fe58d。
encoder 与 GE2D 的模块散列延续 12-07 构建。
全部操作在主机完成，未连接 WanOS，未发版或部署。真实 DMA/缓存、
CMA 持续余量、全平面/PTS/EOS、取消重开及标准应用收益继续由
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) 和
[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32) 验收。

## 12-08 WMV3 转换事务与 H.264 CPB 分数额度

`4ce7bed` 直接从 Annex L 原始负载做早期 WMV3 转换，按规范化后的
长度写入，省去额外的整包暂存。先分配 VC1 帧记录，再提交包字节和
序列状态。主机用例覆盖 11,837 组原包、逐位变异和截断，以及 99 组
容量/分配失败及其同状态重试。缩短一字节的 B 帧在恰好容纳最终
输出的容量下成功，原路径返回 ENOSPC。[#17](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/17)

四条早期 I/P 流共 1,960 帧，转换输出散列与已验证的独立转换器一致，
原版 FFmpeg 6.1.1 的像素散列和时间戳逐帧相同。三个 320×240 自然
RTM 样片各取 120 帧，其中 177 幅为 B 帧，重封装前后包字节、全帧
散列和时间戳逐一相同。早期 B/BI 转换覆盖合成输入，仍待自然早期 B 流和
实机内容、尾帧及取消重开验收。[自然样片](https://samples.ffmpeg.org/V-codecs/WMV9/)

`6262662` 在 H.264 CPB 满桶时清除分数额度。30 fps、23,999 bps、
1 KiB CPB 的测试先用满首帧额度，下一帧只补到 799 bit，100 字节 AU
超出预算。独立有理数模型对照 24,800 个状态，覆盖动态控件、分数
帧率、终态与重开、QP 饱和及媒体时间窗口。CAPTURE 发布失败的记账
回归通过。低目标可达性与严格 CBR 继续跟踪。[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)

301 项主机测试、C ASan/UBSan、shellcheck 和文档检查通过。
原 5.15.79-meson 内核、外部/additive 模块、79 份源码一致性及
vermagic 通过，checkpatch 零问题。主机候选模块 SHA-256 为
decoder `36cea739f0d67d0975383f8563a7edf70e687ea011f61927110fa3fd17317af9`，
encoder `e9ef323f7f3edcfb34c2609cf6a0fcdb879804f5cd7a4ddc299af97e914b376e`。
此批仅完成主机验收。实机验收通过后再发版和部署。

## 12-08 HLS 测量保护媒体分段

原测量工具在分离验收时接受与 HLS 分段重合的报告路径。以原版 FFmpeg
生成两段 MPEG-TS，旧工具先通过 30 幅图像和音频时序的验收，再把 JSON 写入
首个分段。修复将列表引用的分段纳入路径检查，并将运行日志暂存至命令结束，
在写报告和正式日志前检查新生成的分段。

主机覆盖原路径、软/硬链接及失败命令留下的非完整列表。两段软件 HLS 的分离
验收通过，碰撞拒绝前后分段 SHA-256 一致。直接测量的正常报告和日志成功发布，
日志路径碰撞后 30 幅图像仍能全部解码。性能目标仍待实机验收。
[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)

## 12-08 09fb5f2 正式部署与实机复验

候选运行包为 CI `v0.0.0-ci` 资产，来源
`09fb5f2cac86569a352479b1399f075eaf75efed`，运行包 SHA-256 为
`26b3848dcb03b367919b98aa43d1ee7277f4ca5777c8c79d916c428be4f3cfe7`。
设备先保存并逐成员校验 `124cc53` 在役包、state、固件和 systemd unit，
再交换目录安装。08:54 UTC 完成接受，设备回读确认 `SOURCE_COMMIT`、模块
build ID 和清单一致。默认 `capture_ge2d=N`、service active/enabled、
pool_bytes=0，根分区为 rw，ext4 错误计数 0，boot_id 不变，5245/8800/8123
均返回 200。设备保留 `124cc53` 整包回退目录，主机保留已校验的独立备份，
验收后独立回退计时器为零。

安装后默认 NEON 验收如下。

- WMV3 早期语法四条长流共 1,960 帧，全部按序交付，PTS/EOS 与软件参考匹配。640×384、352×288、320×240 4MV 和 Simple 均包含在内。另有 640×480 10 帧和 256×144 合成早期 B 帧 3 帧逐字节匹配。
- VC-1 Advanced `SA00040` 15 帧、`SA00050` 30 帧逐字节匹配。`SA00040` 的同 fd 停流重开交付 3+15 帧。
- H.264 官方 FFmpeg 硬解/转码各 50/50。H.264 动态码控 24 帧、窄 CPB 12 帧和超限终态均与模型一致。低目标 640×360 500 kbps 交付 30 帧，QP32 饱和 28/30 帧，实测约 1.42 Mbps。
- 默认输入路径的 H.264/JPEG 和 `lima` 复制回退检查通过。

临时共享验收使用同一正式包的 `--shared-capture`，完成后恢复默认 NEON。

- HEVC 1280×720 16 帧、H.264 1920×1080 共享编码 60 帧、H.264 1280×720→1920×1080 重配 120 帧、HEVC 停流重开 24 帧均核对完整帧哈希、PTS、EOS 和旧导出。
- 1080p 共享编码的 GE2D 直接帧 60/60，编码器直接帧 60/60，复制帧 0。720p 缩放共享编码的最低 PSNR 为 Y/U/V 40.14/42.55/41.78 dB。
- RGB/混合、格式、旋转和 reservation fence 的独立矩阵共 26+26+56 组通过。测后测试模块卸载、GE2D 关闭、pool_bytes 清零。
- 1080p 共享链的 CMA 采样最低 0 KiB，属于当前缓冲预算边界。完整应用 1.3×、持续余量、冷启动和异常重启继续开放。

验收原件分别归档到工作区外，并已逐成员 SHA-256 核对。测试期间发生一次
Tailscale DERP 链路短暂超时，冷却后通过 128 KiB 分片续传恢复。设备最终健康
状态再次确认。Issue #17 已关闭，#7/#14/#24/#27/#31/#32/#34 仍开放。

10:01–10:05 UTC 回读确认仍为已接受的 `09fb5f2`，默认 NEON（`capture_ge2d=N`）、
`pool_bytes=0`、清单和已加载 build ID 一致，三个业务入口正常。同步只读复核运行中
容器 `openlist` 内置官方 FFmpeg 8.1.3（含 `h264_v4l2m2m` / `hevc_v4l2m2m`
编译支持），但其容器配置 `Devices=null`、不存在 `/dev/video*` 设备节点，当前不能
直接在容器内打开 V4L2 硬编解码。

随后补增可复用矩阵客户端 [ge2d-matrix.c](../tests/ge2d-matrix.c) 并接入主机回归
（`make test` 309 项与 C ASan/UBSan 全通过）。10:14 UTC 启用同包 `--shared-capture`
（`capture_ge2d=Y`、5 连续 CAPTURE 缓冲）后，前半程已取回 `ge2d-matrix` 标准输出：
`ENUM_FMT`（`out=21 / cap=20`）、`UYVY` CAPTURE 重写拒绝（回退
`0x59455247` / `GREY`），以及 11 种 RGB 像素格式（`RGB24`、`BGR24`、`XBGR32`、
`ABGR32`、`RGBX32`、`RGBA32`、`XRGB32`、`ARGB32`、`BGRX32`、`BGRA32` 与
`RGB565`）共 31 组原图/互转全像素匹配，实测确认硬件 `RGB565→RGB24` 低位补零为
`(r5<<3, g6<<2, b5<<3)`、无 alpha 源到 `ABGR32` 目标的未混合复制保持 alpha=0。

10:15 UTC 使用修正后含周期 `restore-autoload`（900 s / 30 s）安全计时器的
脚本重新加载 `--shared-capture`：`ge2d-matrix` 以返回码 0 结束并进入
`1080p` 共享长流与超时测试序列，约 10:20 UTC 起设备在 Tailscale 失联，SSH 与
`tailscale ping` 超时，截至 10:31:38 UTC 仍为 `offline, last seen 11m ago`。

**失联原因（设备恢复后由上一启动日志确认）**。失联期间内核日志没有 Oops、
panic、OOM 或 CMA 分配失败，`journald` 在 18:16–18:38 CST 仍持续写入，
说明内核与编解码驱动没有挂死。实际退出的是 `tailscaled`（v1.106.4，
Go 1.27.4）：18:16:33 CST 以 `fatal error: unknown caller pc` 在
`tailscale.com/feature/conn25.(*extension).Init.gowrap1` 的栈展开中终止，
`systemd` 连续重启 6 次后触发 `Start request repeated too quickly` 停止重试。
因此本次掉线是 Tailscale 进程退出叠加重启上限，不是共享 CAPTURE 负载导致的
内核/CMA 死机；也不能据此排除历史 #4/#34 的其他原因。

安全计时器 18:29:56 CST 确实触发，但调用参数多传了安装根目录，
`runtime-device.py restore-autoload` 拒绝未识别参数并以 2 退出，恢复未执行；
设备若未断电会继续停留在 `--shared-capture` 测试配置。包内 CLI 契约本身正确，
该错误来自本轮临时脚本。用户于 18:38 CST 断电重启，`meson8b-vcodec.service`
开机自启恢复生产配置。

**恢复后续测**（11:20–11:41 UTC，同一 `09fb5f2` 包）。上一批脚本把
`CAPTURE_WIDTH`/`CAPTURE_HEIGHT` 传给客户端，而 `res-switch-test` 只解析
`CAPTURE_SIZE`，因此失联前那批输出实为 1080p 直通；本轮改用正确变量复测：

- 1080p→1280×720 与 1080p→640×360 各 120 帧按序交付，输出几何与 `ffprobe`
  一致；`ge2d_direct_frames` 与编码器直接帧均为 120，`capture_copy_ns=0`，
  编码复制帧 0。
- 1080p→640×360 连续 1,800 帧（60 s @ 30 fps）交付 1,800/1,800，
  8,455,272 字节，耗时 39.4 s（约 45.7 fps）；GE2D 直接帧与编码器直接帧
  均为 1,800，CPU 复制为 0。1080p→720p 的 CMA 与 360p 长流两处最低采样
  仍到 0 KiB。
- 解码链内 GE2D 超时注入：`command_timeout_us=1` 后内核记录
  `command interrupt timed out, switching to polling`、
  `GE2D command failed: -110` 和 `dropping 1920x1080 picture: -110`；
  客户端在 0.29 s 内收到 `flags=0x4041`、`bytesused=0` 的 CAPTURE 错误面，
  固件重载后的下一次尝试在 0.29 s 内以 `-EIO` 返回，未挂起、无 Oops。
  该客户端把预期错误面视为失败（返回码 1），错误可见性成立但没有自动化
  通过路径。
- 恢复后 `capture_ge2d=N`、`pool_bytes=0`、ext4 错误 0，编解码在默认模式
  继续工作。

**官方 FFmpeg 与共享池的相容边界**。失联前记录中的
`ffmpeg702_shared_1080_*_120` 只输出 3 帧。复测确认这是客户端参数而非驱动
缺陷：`h264_v4l2m2m` 硬解到硬转码在 1080p 下需要足够的解码 CAPTURE 缓冲，
`-num_capture_buffers` 取 12/16/20/24 时分别交付 18/33/120/120 帧，
5 缓冲时 FFmpeg 自身报
`All capture buffers returned to userspace. Increase num_capture_buffers`。
20 个 1080p 连续 CAPTURE 缓冲需 60 MiB。按七槽 H.264 参考池和五个 MV
参考估算，1080p→720p 使用五缓冲共请求 45.14 MiB，二十缓冲则请求 66.24 MiB，
超出 64 MiB CMA。原版 FFmpeg 缺少设置 decoder CAPTURE 缩放的入口。
直接客户端使用该接口，GStreamer 使用独立 `v4l2convert`。软件解码加硬件编码
120/120、硬件解码 120/120 均正常，说明编解码器本身无回归。

### GE2D 超时、隔离和重载复验

在同一 `09fb5f2` 的 `--shared-capture` 配置下，`res-switch-test` 用六幅
1080p H.264 纹理、三个连续 CAPTURE 缓冲和独立输入 PTS 逐幅核对。
`command_timeout_us=1` 时前三幅哈希和 PTS 与原版 FFmpeg 软解参考相同。
第四幅触发 `-ETIMEDOUT`，第五、六幅因隔离返回 `-EIO`。恢复原超时参数后，
新会话协商 `CAPTURE_SIZE=1280x720`，六幅仍全部返回 `-EIO`。两次均逐幅收到
正确 PTS、两个零载荷平面及 `ERROR`，末幅带 `LAST`，随后收到 `EOS`。

重载 GE2D 后同一输入 6/6 幅的全平面散列、PTS、LAST/EOS 与基线一致。
每次关闭会话后解码池均归零，独立回退计时器在验证默认 NEON、四项核心服务
和三项 HTTP 200 后撤销。记录和载荷经 SHA-256 核对后在设备外归档。
[客户端用法](usage.md#dma-buf-输入) · [#31](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/31) · [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)

### 共享 CMA 实测与 FFmpeg 五缓冲对照

`09fb5f2` 使用同一六幅 1080p H.264 流、五个连续 CAPTURE 缓冲和三个编码导入
缓冲做原尺寸与 720p 对照。tracefs 捕获 190 条事件，两组各 31 项 CMA 分配
均按 PFN 和页数配对释放。会话峰值为 11,583 页（45.246 MiB）和 8,679 页
（33.902 MiB），与四参考槽、两个 MV 参考的 `cma-budget.py` 逐页相符。两组
各交付 6/6，PTS/LAST/EOS 通过，GE2D 和编码各直读六幅，CPU 复制为零。
720p 对双线性参考的最低逐帧 Y/U/V PSNR 为 40.25/44.08/42.96 dB。

另一条 36 幅 1080p 流声明四个参考帧、重排深度为 1。相同五缓冲及管道输入下，
7.0.2 硬解/硬转码交付 6/5 幅，8.1.3 两项各 5 幅。两版均报 CAPTURE 缓冲
耗尽并返回 0。解码前缀的帧散列和 PTS 匹配参考。8.1.3 使用临时容器，映射
编解码节点并附实际设备组。试验后均恢复默认 NEON，帧池归零，业务检查通过。
持续 CMA 余量与完整应用吞吐继续跟踪。
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14#issuecomment-7517952832) · [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32#issuecomment-7517952368) · [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7#issuecomment-7518443894)

## 12-08 RV40、码控回放与连续 CAPTURE 预算

RV30 与 RV40 共用 demux 包的混合端序 slice 偏移检查。RV40 读取标准尺寸、
转义尺寸及继承标志，按图像核对 I/P/B 类型、时间戳、首宏块和后续 slice。
公开 RV40 `spygames-2MB.rmvb` 的 521 个可解复用包包含 1,890 个 slice，
其中 390 幅 B 帧。原版 FFmpeg 严格软解前 480 幅。样片尾部有已知容器截断。
RV30 的原始 FATE 样片 109 包和 174 个 slice 复验通过。[FATE RealVideo 样片](https://fate-suite.ffmpeg.org/real/)

额外核对 42 个公开 WMV3 流的序列头，早期语法样片中未找到带 B 帧的输入。
`Video_Smoothing.wmv` 的 480 幅自然早期 I/P 经原生转换，原版 FFmpeg 的
全帧散列和时间戳逐一相同。早期自然 B/BI 继续等待样片。[WMV3 样片](https://samples.ffmpeg.org/V-codecs/WMV9/Video_smoothing/)

码控回归使用 FFmpeg 生成的 90 个 H.264 AU 回放真实选帧与记账回调。
有理数参考核对目标/帧周期切换、CPB 扩缩、超限终止、重开和待应用控件的时序，
并用三份经过 SHA-256 核对的归档 S805 输出复验 36 个 AU。P 帧 QP 上限和
实际编码码量的验收见 [码控限制](rate-control.md)。

连续 CAPTURE 预算计入解码与编码的已知 DMA 分配、独立连续编码输入和旧导出。
预算的编码参考和工作区与实际分配函数对照，HEVC 工作区与当前源码宏对照。
联合回归执行真实队列布局检查、5.15.79 vb2 分配和编码导入。720p 的旧帧被
编码端持有时，1080p 新帧在模拟额度内成功分配 Y，UV 分配失败。释放临时 Y 后
旧帧内容与额度保留，释放旧导入后重配成功并最终清零。真实 DMA/缓存、CMA
峰值、像素和吞吐仍需实机检查。[用法与边界](performance.md#固定连续-capture-共享池)

## v0.6.34 正式发行包与热部署

发行源为 `159aa3b106ae4bca887d3cc2b9300b09083b2e02`。`make test` 在工作树和
独立解压的源码包各通过 309 项，main 与标签 CI 的主机和 ARM 构建通过。
运行及源码归档分别逐字节一致，包内四个模块与固件匹配 `09fb5f2`。
运行归档 SHA-256 为
`f7e5b89d7705a3286098f81df5f2f5204bc59a87495c6130cc2b5b1ef7cd1bdb`。

发行资产临时加载 GE2D 后，1080p 六幅与主机参考的全平面散列、PTS 和 LAST/EOS
一致。12-08 13:52 UTC 接受安装。包内原版 FFmpeg 7.0.2 硬解 50/50 幅的全平面
散列和 PTS 与独立软解匹配。硬转码 50/50 幅通过完整软解与编码封装前 PTS 比对，
最低逐帧 Y/U/V PSNR 为 42.04/40.30/40.08 dB。

安装后已加载模块 build ID、启动标识、固件和安装状态校验通过。
`tailscaled` 和 `containerd` 的缓存与 O_DIRECT 读取一致。默认 NEON、开机自启、
解码池归零、ext4 错误为零，四项核心服务和三项 HTTP 检查通过。
保留完整 `09fb5f2` 回退包及设备外校验备份，验收后撤销独立回退计时器。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.34) · [主线 CI](https://github.com/YoungSx/onecloud-meson8b-vcodec/actions/runs/48066324904) · [标签 CI](https://github.com/YoungSx/onecloud-meson8b-vcodec/actions/runs/48071085640)

## 12-08 标准共享 HLS 的硬件缩放与静态探测

用 v0.6.34 模块、GStreamer 1.16.3 和重建的原版 FFmpeg 7.0.2 验证
`shared-transcode.py --size`。`v4l2convert` 两端保留源色彩属性。
旧版 GStreamer 将标注 SMPTE 170M 的 HEVC 传递特性报为未知，导致解码器
未开始交付。用标准 `capssetter` 统一到等价的 BT.601 色彩协商后复测通过。

| 输入和输出 | 完整帧数 | 最低逐帧 Y/U/V PSNR (dB) | 会话 CMA 峰值 |
| --- | ---: | --- | ---: |
| H.264 1080p→1080p | 60/60 | 38.35/35.75/34.84 | 47.25 MiB |
| H.264 1080p→720p | 60/60 | 38.29/39.27/38.60 | 49.15 MiB |
| 四参考帧 H.264 1080p→720p | 36/36 | 38.94/39.84/38.83 | 60.39 MiB |
| HEVC 640×480→320×240 | 36/36 | 35.81/43.23/42.02 | 22.04 MiB |

四组均发布完整 HLS，解码 GE2D 直写和编码直读计数等于帧数，驱动
记录的 CPU 帧复制为零。逐帧相对 PTS 偏差最多一个 90 kHz tick，997 Hz
立体声最低块 SNR 约 32.98 dB，音画起止偏差不超过 21.34 ms。可逐笔核对的
CMA 分配全部释放。独立转换面的开销包含在峰值中，持续余量与完整应用吞吐
继续跟踪。[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) · [#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)

旧静态 `ffprobe` 在默认 NEON 下读取同一 HLS 和单个 TS 可复现 SIGABRT。
系统调用跟踪记录到 MPEG-TS 服务名转换加载系统 `ISO_6937.so` 和 glibc 2.31。
以官方 `--disable-iconv` 重新构建后，两种输入均正常返回，跟踪中没有 gconv
模块访问。独立检查按一个视频容器 tick 与音频采样舍入判定连续性，容差低于
一帧。HEVC 首次超时后的即时卸载因引用尚在被拒绝，引用释放后独立计时器
完成恢复。最终默认 NEON、帧池归零、启动标识、ext4 计数与业务均复核。
长时运行与历史瞬时字节差异继续按各自条件验收。
[#34 取证](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34#issuecomment-7522470051)

## v0.6.35 正式发行包与热部署

发行源为 `6644f3571b3c22cea265741f7751c05d0351baf2`。主线 CI 重跑后通过。
标签作业两次在 Ubuntu 依赖下载阶段延迟，采用干净标签本地完整构建。
本地 314 项、ARM 内核与模块、静态工具及打包检查均通过。源码包文件清单
与主线资产一致。本地运行时加载模块和 `v4l2-ctl` 单独核对并通过实机验证。
正式运行归档 SHA-256 为
`bf0826413c98ad5efa7567b7b9828d98ed4240e214551ed1da4ce061e1265fa9`。

正式运行包临时加载共享配置后，四参考帧 H.264 1080p→720p 和 HEVC
640×480→320×240 各完整交付 36/36 幅 HLS，独立软解的逐帧质量、PTS 与
997 Hz 立体声通过。正式包的 CMA 峰值分别为 60.39 和 22.04 MiB，结束时
跟踪的分配全部释放。主线候选完整交付同一四参考帧流，峰值 61.71 MiB 并有
一次转换面扩容失败。持续 CMA 余量与标准应用吞吐继续跟踪。

12-08 17:35 UTC 接受热部署。包内原版 FFmpeg 硬解与硬转码各 50/50 幅，
硬解全平面散列、两路 PTS 及硬转码软解均通过。最低逐帧 Y/U/V PSNR 为
42.04/40.30/40.08 dB。模块 build ID、启动标识、固件、安装状态和
`tailscaled`/`containerd` 的缓存与直接读取一致。默认 NEON、开机自启、
帧池和 ext4 错误计数均为零，四项核心服务和三项 HTTP 通过。
保留完整 v0.6.34 回退包及外部校验备份，验收后撤销独立计时器。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.35) · [主线 CI](https://github.com/YoungSx/onecloud-meson8b-vcodec/actions/runs/48100294674)

## 12-09 共享 HLS 的 CMA 余量与回收

共享工具通过解码器 CAPTURE 缩放交付 DMA-BUF，复用固定五缓冲池。使用原版
GStreamer 1.16.3 和 FFmpeg 7.0.2，在同一 WanOS 上以同一四参考帧 H.264
1080p→720p 样片对照 v0.6.35 与候选，36 幅均通过独立软解、逐帧 Y/U/V、
PTS 和音轨检查。逐笔 CMA 峰值由 60.39 MiB 降至 47.14 MiB。

20 秒四参考帧 H.264 输入连续交付 600/600 幅。CMA 峰值为 47.15 MiB，
以 64 MiB 池容量计，峰值以上余量为 16.85 MiB。34 笔成功分配全部释放，
分配失败为零。解码 GE2D 直写和编码导入直读各 600 次，驱动 CPU 帧复制为零。
最低逐帧 Y/U/V PSNR 为 40.10/37.64/38.13 dB，相对视频 PTS 一致，
997 Hz 立体声音轨通过。HEVC 640×480→320×240 的 36/36 幅独立检查通过，
CMA 峰值为 20.18 MiB。GStreamer 1.16.3 的多平面缓冲在空 LAST 后回收到池时
触发一次尺寸断言，同一 HEVC 输入在 v0.6.35 也可复现。两版完成交付和回收。

直接 V4L2 客户端使用同一尺寸控制。H.264 和 HEVC 各完成 24 幅源尺寸切换，
两种 STREAMOFF 顺序各交付取消前三幅和同 fd 重开后 12 幅，共 108 幅。
逐帧画质、PTS、LAST/EOS 和旧导出全平面快照通过。逐笔核对 CMA 后，
关闭新队列和设备 fd 时只剩被保留的旧面。切换试验保留 96 KiB，重开试验
保留 1.406 MiB，两组旧面的最后映射与 fd 关闭后均归零。每轮结束时
驱动帧池和 DMA-BUF 对象均归零，恢复默认 NEON 和业务入口。

上述余量为试验中跟踪的 CMA 请求量与池容量之差。更高参考槽数量、
同时运行的 CMA 用户、真实缓存导出方和完整 OpenList 吞吐继续单独验收。
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) ·
[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)

### v0.6.36 标签包复验

在 WanOS S805 的原版 5.15.79-meson 内核上临时加载标签包，发行源为
`c10b16114e21b478fac1b864933d4cfb02c77423`。主线和标签 CI 均通过，
运行与源码归档分别逐字节一致。运行归档 SHA-256 为
`465470486910df5f73911891c7d079606ceedcbd9f642c49e2a81558ca2cc096`，
解码模块 SHA-256 为
`9292bf5df4b9adfa2ae48d0a84938c5c321953db30cdc85d2616be63ae4f07bc`。

同源 H.264 短片 36/36 幅，CMA 峰值 47.14 MiB。20 秒四参考帧 H.264
长片 600/600 幅，峰值 47.15 MiB，最低逐帧 Y/U/V PSNR
为 40.03/37.55/38.07 dB。HEVC 640×480→320×240 为 36/36 幅，
峰值 20.18 MiB，空 LAST 回收时复现同一 GStreamer 断言。
三条 HLS 链的 PTS 和 997 Hz 立体声音轨均经独立软解核对。
六组直接 V4L2 源切换与两种停流重开复验通过 108/108 幅，旧导出内容、
PTS 和 LAST/EOS 通过。H.264 矩阵中记录一次未识别的固件中断。
九组共 384 笔 CMA 分配按页地址和页数全部核销，分配失败、退出后的帧池和
DMA-BUF 对象均为零。

试验完成后恢复 v0.6.35 和默认 NEON，启动标识、ext4 计数、四项核心服务
及三项 HTTP 复核通过。此后 Tailscale SSH 会话启动失败，日志记录
`ssh-monitor: RPC channel closed`。到 11:07 UTC，`tailscaled` 的缓存
读取与 O_DIRECT 相差 3 页、2,922 字节。直接读取与经校验的官方 ARM
1.106.4 包一致。三处差异各包含同一二进制从页内更高偏移移来的连续内容，
位移分别为 304、80、40 字节。原始差异页及实机输出已校验归档。
11:54 UTC 连续两次复读匹配，SSH 已恢复，根因由 #34 跟踪。
v0.6.36 保留为草稿，生产仍运行 v0.6.35。
[标签 CI](https://github.com/YoungSx/onecloud-meson8b-vcodec/actions/runs/48274853325) ·
[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34)

## 12-09 参考帧池扩容失败的回收修复

同几何参考池扩容时，旧实现遇到任意新槽分配失败就释放整个帧池。
HEVC 在图像头处增大 DPB 时，旧槽仍由固件引用，失败后只设置队列错误
尚未关闭硬件。修复保留原有参考槽和待交付队列，只回收本次扩容取得的
新槽，旧分配继续由既有停流关闭路径释放。

真实分配函数的主机回归在旧代码上复现旧池被释放。默认与 GE2D 两种模式
逐一注入三个扩容失败点，核对旧帧和中转面内容、引用与待交付状态、
结束标记及 CMA 记账均保持，重试扩容和最终释放通过。HEVC 中断路径在
失败时保留已发布的参考地址表，并终止当前图像处理。

该修复的实机失败路径尚待验收。v0.6.36 试验中的分配失败为零，
系统文件读取异常仍由 #34 独立跟踪。主机审查还发现 HEVC 编码尺寸改变、
可见尺寸相同时可能产生没有对应事件的 LAST，后续继续验证该切换边界。
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) ·
[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)

## v0.6.37 正式发行包与热部署

发行源为 `53f71e5619078da558f964a1f7c4bc43ba8217c9`，包含 decoder
共享 CAPTURE 缩放与参考池扩容失败回滚修复。314 项主机检查、ARMv7/QEMU
分配失败回归、完整 5.15.79-meson 内核与模块双构建通过。主线与标签 CI
通过，两份运行归档、源码归档分别逐字节一致。正式运行包 SHA-256 为
`2a8d63107e90ae80052a4ce62c272317164e873696ab1748b8ad9a58b1921658`。

S805 正式模块的三组共享 HLS 交付 36/36、36/36 和 600/600 幅。
独立软解逐帧 Y/U/V、相对 PTS 与 997 Hz 立体声音轨通过，长片 CMA 峰值
47.15 MiB，最低逐帧 Y/U/V PSNR 为 40.03/37.54/38.03 dB。
六组源尺寸切换、两种 STREAMOFF 顺序和同 fd 重开交付 108/108 幅，
PTS、LAST/EOS、旧导出平面内容通过，最后引用关闭后分配归零。
额外生成 320×192 的连续 I/P 流，SPS DPB 要求由 3 增至 7，同尺寸
增长交付 24/24 幅，原始缩放与编码质量、PTS 和 EOS 通过。
十组共 804 幅，411 笔 CMA 成功分配全部释放，分配失败为零。
GStreamer 1.16.3 空 LAST 的既有尺寸断言和 H.264 未识别中断各保留记录。

本轮前后 `tailscaled` 的缓存/O_DIRECT 读取均匹配官方包。
15:54 UTC 接受热部署。安装后原版 FFmpeg 硬解 50/50 幅的全平面散列与
PTS 精确匹配参考，硬转码 50/50 幅的 PTS 及独立软解质量通过，最低逐帧
Y/U/V PSNR 为 42.04/40.30/40.08 dB。模块 build ID、固件、安装状态、
启动标识及系统文件读取核对通过。默认 NEON、开机加载 enabled，帧池与
DMA-BUF 对象为零，ext4 错误为零，四项核心服务与三项 HTTP 通过。
保留完整 v0.6.35 回退包与设备外校验备份，接受后撤销独立计时器。
扩容失败的真实硬件注入、HEVC 同可见尺寸的参考几何切换与 #34 的历史
瞬时读取差异继续跟踪。完整试验输出与生产备份已按 SHA-256 校验归档。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.37) ·
[主线 CI](https://github.com/YoungSx/onecloud-meson8b-vcodec/actions/runs/48330898276) ·
[标签 CI](https://github.com/YoungSx/onecloud-meson8b-vcodec/actions/runs/48335784544)

## 12-09 HEVC 同可见尺寸的源变更候选

旧实现在 HEVC 编码参考几何改变、可见宽高不变时交付 LAST，却被通用
同尺寸快捷路径直接恢复，缺少对应 SOURCE_CHANGE 事件；同宽高的裁剪
原点移动也未被识别。修复保持源协商状态，发送事件并等待旧 LAST 出队，
支持客户端提前或延后发送 START，复用容量合适的 CAPTURE 缓冲。
协商期间禁止排队回调重试新图像，恢复后清除过期等待状态。

OneCloud S805、5.15.79-meson、64 MiB CMA 临时模块 SHA-256 为
`ab7d078e359d6ae3718e37bc5e372391d46b2ce8d88b88a93213818b5b32a33c`，
build ID 为 `5a47c3760bfa9900a8e8a2cd792a684bcf95511d`。
使用主机 x265 生成含 B 帧的连续片段，仅改写 SPS 显示窗口，分别覆盖
320×192→384×192 编码尺寸改变及 384×192 内裁剪左原点 0→32。
可见尺寸始终为 320×192，GE2D CAPTURE 始终为 160×96。
两种变更各以提前和延后 START 检查，共四组 24/24 幅。
两个 CAPTURE 导出缓冲持续复用，编码器直接导入；两次源事件、旧 LAST、
最终 EOS、全部 PTS 和完整 Y/U/V 内容通过。参考由官方 FFmpeg 独立软解，
裁剪原点样片使用标准 `-flags +unaligned`，再以 bilinear 缩小。
逐帧最低 Y/U/V PSNR 原始缩放为 31.44/60.10/59.98 dB，编码后为
31.46/38.22/37.56 dB。四组 CMA 峰值均为 15.57 MiB，112 笔成功分配
全部释放，无分配失败或 trace 丢失，退出后帧池和 DMA-BUF 对象均为零。
独立恢复 v0.6.37 后，原启动标识、模块、四项服务、三项 HTTP、ext4
计数及试验前后系统文件缓存/O_DIRECT 读取检查通过。

主机真实 IRQ/事件、裁剪解析、早晚 START、出队失败、错误容量及会话
状态回归通过，旧事件实现可复现失败。315 项检查、完整 ARM 内核和
外部/additive 模块构建、补丁同步及严格 checkpatch 通过。最终审查补齐
恢复失败时保留已成功出队 LAST 的语义，并简化 HEVC 等待状态赋值；
最终主机构建 decoder SHA-256 为
`76df7e01a573b91366619fb1e493c8ea885900a5e65435540dcc7e6b9739c00d`，
build ID 为 `5fd5ec15aab33c5335b848759647cbdca936d8a0`，这两处收尾改动
尚未以最终二进制重新实机验收。临时客户端复现标准 START 顺序，未替代
原版 FFmpeg/GStreamer 动态切换完整链、真实扩容失败或长期压力验收。
原件和模块完成本地 SHA-256 归档，无永久公开附件。在役保持 v0.6.37，
#14/#32 的剩余矩阵及 #34 的历史读取异常继续跟踪。
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) ·
[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)

## 12-10 HEVC 标准客户端与共享缓冲复验

OneCloud S805、Linux 5.15.79-meson、64 MiB CMA。在役仍为 v0.6.37；
下列临时模块以 main `1e1fb76` 为基线，未发行或作为生产安装接受。
最终 decoder SHA-256 为
`56afbcdb18cdb27520baead28debe62bb8466a2ef701eca24cb2ebed09a793fc`。
新改动保留跨源协商的最终 STOP/drain，抑制初始协商的假 POLLERR，并先
发布 SOURCE_CHANGE 再交付旧 LAST。旧顺序可复现裁剪原点切换仅交付
12/24 幅；修正后使用隔离的原版 GStreamer 1.24.2，不替换系统库。

- 编码尺寸变化和裁剪原点移动，各以原始缩放与共享编码输出 24/24 幅，
  共 96 幅。独立软解逐帧检查全平面和相对 PTS；容器的固定起始偏移单独记录。
  原始最低 Y/U/V 为 31.44/60.10/59.98 dB，两路编码分别为
  31.46/40.20/39.04 和 31.52/40.46/39.54 dB。134 笔 CMA 分配全部释放，
  峰值 16.31 MiB，短测前后系统文件读取与服务恢复通过。原有 pool-stop
  警告仍保留，不扩大为长期稳定性通过。
- 原版 FFmpeg 7.0.2 两种切换硬解各 24/24，完整帧哈希及 PTS 与已独立
  验图的先前结果一致。编码尺寸切换转码 24/24；裁剪原点切换转码因
  `non-monotonic DTS 0 -> 0` 仅输出 1 幅。最终原版转码门槛未通过。
- 高参考 HEVC 1920×1080、30 fps、600 幅，SPS DPB7/reorder2，使用八个
  参考槽，CAPTURE 缩到 1280×720。共享 HLS 600/600，独立逐帧全平面最低
  Y/U/V 为 40.55/38.05/38.38 dB，相对 PTS 无误差；音画时长/起止偏差通过，
  本轮未独立核对音频内容。GE2D/encoder 直接处理各 600 幅，CPU 输入复制为零。
  33 笔 CMA 分配全部释放，峰值 49.90 MiB，但全局 CmaFree 最低仅 12 KiB。
  墙钟 30.955 秒（0.646×），不满足持续余量或完整应用 1.3×；系统原版
  GStreamer 1.16 的空 LAST resize assertion 仍出现。媒体子项通过不能替代整体通过。

此前同一轮以 decoder
`76df7e01a573b91366619fb1e493c8ea885900a5e65435540dcc7e6b9739c00d`
补齐下列实机矩阵，不将其二进制结论继承给上述最终模块：

- 四个同几何扩容分配点逐一注入 ENOMEM，原四槽均保留至掉电后释放，
  提前释放为零；每次恢复输出 24/24 幅，全平面/PTS 通过，共 96 幅。
- 独立缓存 DMA-BUF 导出方的真实 reservation-fence 矩阵 56 组通过，含
  逐像素、延迟、超时、双顺序停流及恢复。缓存 CAPTURE→encoder 四组
  共 96/96 幅的全平面/PTS 检查通过。两个诊断模块仅在 tests 单独构建，
  不进入 runtime；缓存分配要求 CAP_SYS_ADMIN、设备权限 0600，每次上限 1 MiB。
- 初版 ARM 故障注入模块错误依赖优化 kprobe 的 PC 改写，曾触发一次 Oops，
  正常重启后恢复生产。已用非空 post_handler 禁止优化，增加回归并完成上述
  四点实测；该已知诊断错误与后续文件读取差异分别记录，不据此归为同一根因。

高参考试验后的 tailscaled 缓存读取一页相差 16 字节（页偏移 `0x18ed000`），
直接读取匹配官方 1.106.4 ARM 包；后续该文件复读恢复一致。只读取证还保存
containerd 一页 2,187 字节差异（`0x14c2000`），空闲复读仍存在，直接读取
与独立提取的原包完整散列/页面一致。最长 2,136 字节差异跨度与原文件高
128 字节处连续匹配。读到的 PFN 不在本次 CMA trace 分配内，但缺少完整
CMA 物理范围证据，不能排除所有 DMA/cache/MMC 机制。
本次没有为此驱逐缓存、重启守护进程或重启设备。生产服务恢复默认 NEON，
09:09 UTC 四项服务、两个容器、三项 HTTP、ext4、帧池和 DMA-BUF 归零检查通过。
新硬件试验与发版部署暂停，读取异常继续由 #34 调查。
09:12 UTC 未驱逐缓存的只读复核中，两种文件读取均重新匹配独立原包；
先前差异的出现和消失机制仍未解释，不因此恢复硬件压力。

322 项主机检查（含实际 dequeue 的可选空 LAST 反例）、ARM 内核及
外部/additive/诊断模块构建、补丁同步与严格 checkpatch 通过。
可选 FFmpeg 空 LAST 修复仅有主机和 ARM 对象编译检查，默认工具仍为
未修改 upstream；尚未证明可解决上述实机 DTS 失败。
原始媒体、失败输出、差异页与模块已在工作区外 SHA-256 校验归档，无永久
公开附件。#14/#32/#24 与格式接口项继续开放，不将此记录视为完整 1/2/6/7 验收。

## 12-10 读取差异的跨文件重建与只读观测

OneCloud S805、原 5.15.79-meson、Cortex-A5 r0p1，boot ID 与先前事件一致。
本轮未下发编解码负载，在役仍为 v0.6.37/default NEON。原始差异页以
独立官方 Tailscale 1.106.4 ARM 包核对：containerd 页 `0x14c2000` 严格等于
`direct[:1832] + direct[1960:4096] + tailscaled[0x568f80:0x569000]`。
重建 SHA-256 与原缓存页同为
`2167dad45e53291d82712180cbca6f5ee520a26ebde63794f8a73ec2e9fc700c`。
末尾 128 字节在该官方文件中唯一匹配，恰好是另一代码页末尾，符号为
`RawValue.MarshalJSON`。FIEMAP 显示相关系统盘区段不相邻，不能解释为
简单连续磁盘偏移。另一 tailscaled 全零页尾部的 `sha-1` 和类似指针的
40 字节来源仍未确定，不因结构外观认定对象类型或相同根因。

旧事件也包含固定前移与不同来源尾部，部分推进跨页持续，首次变化大多
处于页内偏移模 32 等于 8 的位置。单凭此形态仍不能定位最初写入源。
同一启动日志确认 CMA 为 `0x3c000000` 起 64 MiB，之前观察的 containerd
PFN 对应物理 `0x21f39000`，在该范围之外；这不排除先前 CMA 页面迁移。

- 独立静态 C 客户端的两文件、四 CPU、七路读取共 56 份原始范围一致，
  含 mmap 逐字节、libc memcpy、对齐/非对齐 pread、O_DIRECT 及前后复读。
  32 次 1 MiB fresh/prefault 用户缓冲对照也一致，无新差异。
- 实际构建内核的 `copy_page.o` 和 `copy_to_user.o` 在 QEMU 通过页内容、
  对齐和边界检查。额外用户态 harness 对真实 copy_to_user 对象模拟 SIGSEGV
  的指令重试与 exception table fixup，QEMU 128 组及四个实物 CPU 各 128 组
  均通过。此法不替代真实内核缺页/迁移/缓存/存储硬件验收。
- 固定原厂 BSP 的 `aml_sdhc_m8.c` 在手动 RX FIFO flush 后等待 DMC
  channel bit15 DDR 完成，再从 coherent bounce 拷到 SG；主线直接 unmap
  streaming SG，缺该等待。仅作候选时序差异，不将 bounce 与等待混作一项修复。
  临时只读诊断模块 SHA-256 为
  `a9ce3c9cb1e20fd7b7a6671901c11208857468ceaa1f91b5258e5a0a85f5588c`，
  在 ARM DMA unmap 前与 mmc_request_done 各采样 150 次，bit15 全部为已完成，
  无请求错误。探针开销可能掩盖竞态；模块上限 512 条、无寄存器写入或延迟，
  已卸载并撤销独立卸载计时器，不进入 runtime。
- 系统日志无新增 MMC timeout/CRC/ext4 错误，VCC_CORE 配置 1140 mV，
  PWM duty 为零。12:27 UTC 保持原 boot ID、v0.6.37、四服务与三 HTTP 正常，
  帧池/DMA-BUF 为零；两文件缓存与直接读取再次匹配官方包。

`read-page` 增加返回失败、私有原始字节和前后 PFN 的可复用入口；主机
覆盖正常七路、差异注入、容量/对齐/CPU 和已有输出拒绝。324 项完整检查、
ARM/QEMU 检查通过。最终客户端 13:23 UTC 的两文件七路再次一致，映射前后
PFN 稳定；containerd 当前 PFN 为 `0x1faa`，与异常时 `0x21f39` 不同。
恢复读取不能说明先前同一物理页已修好，正常回收/迁移参与恢复仍待定位。
最终探针传输前曾有一次 SSH 连接超时，随后恢复、启动标识和四服务不变，
未加载新驱动或执行最终探针；平滑分片重传后才完成上述读取。
- 后续于同在役系统（`0c857fb4`、`v0.6.37`）完成受控对照并复核实际启动
  `/boot/uImage`（SHA-256
  `9bba56f8271913cc288132687bda03d8cbc166954e90ed6ff3e183361130dff0`、
  config 与仓库基线逐字节一致）：实际内核 `copy_page`（112 字节）与
  `copy_to_user`（852 字节）同主机测试对象一致，MMC IRQ 完成回调确在
  PDMA `0x18` 手动 RX flush 后直接 DMA unmap、无显式 DMC bit15 等待，
  `kernel_neon_begin` 保存 VFP owner 后清空状态。同盘与外置盘各 4 轮
  cached/mapped/direct `1 MiB` 对照（24 项）一致；直接链接目标系统
  libc 2.31 的 `memcpy` 四核各 128 组（512 项）一致；独立 `4 MiB` CMA
  分配后 `containerd`/`tailscaled` 读回一致且 PFN 未变；真实 `copy_page`
  `kprobe` 探针在 `8 MiB` CMA 分配期间捕获全部 16 次页复制（`nmissed=0`），
  `page-copy.pages` 离线逐字节校验确认 16/16 完整记录
  `different_bytes=0`、`before_sha256 == after_sha256`；受控探针均通过
  计时器卸载，15:03 UTC 后验确认四服务、三 HTTP 200、七路两文件读取
  （`different_bytes=0`）、帧池与 `ext4` 错误归零。

后续对照中，默认 NEON 的 HEVC 转码读回 80 MiB，GE2D 非连续 CAPTURE 的
HEVC 解码读回 64 MiB，两者均无差异。非连续 CAPTURE 加入 H.264 硬编码后，
缓冲读取捕获一处错误页，重复 `pread` 与错误页逐字节一致，`O_DIRECT`
匹配预生成数据。该页五段数据累计前移 `184/240/328/560/576 B`，
各段起点的页内偏移模 32 均为 8，末尾 600 B 来源未定位。连续共享
CAPTURE 的另一份错误页从偏移 264 B 起前移 8 B，末尾精确匹配下一页
开头的 8 B。两份原始页和对照日志已校验归档。故障请求缺少 RX FIFO 与
DMC 状态，字节形态无法区分存储传输和 DMA 内存路径中的故障机制。

主机用 5.15.79 的 SDHC IRQ 和 MMC 块层原函数验证了完成状态缺陷。
模拟 `RXFIFO_FULL` 时，旧驱动设置 `cmd->error=-EIO` 后仍上报 4096 B，
卡状态正常时块层将这 4096 B 按成功接收。数据 CRC 和超时还会跳过 DMA
解除映射。候选补丁仅对成功的读取执行手动 flush，在控制器清理后解除映射，
命令或数据失败时上报 0 字节。x86_64 ASan/UBSan 和 ARM/QEMU 各 13 组
通过，旧代码在两端各有 9 组失败。目标配置的 ARM 对象编译和严格补丁
检查通过。历史错页是否经过此错误分支仍需取得故障请求的状态。

补充候选传播 `CMD_BUSY` 与 `ESTA[13:11]` 等待错误。发命令前失败即结束
请求，完成阶段失败则在控制器复位后解除 DMA 映射并上报零字节。一次 DMA
映射失败只影响当前请求。使用原 IRQ、请求入口和块层回调的对照覆盖 22 组，
x86_64 ASan/UBSan 与 ARM/QEMU 上旧版各 18 组失败，补丁后均通过。
固定配置的完整 ARM `zImage`、OneCloud DTB、U-Boot `uImage` 头与载荷校验通过。

在役 v0.6.37 默认 NEON 下，独立 tracefs 实例被动观察 eMMC 读错误 240 秒。
块层读完成增加 2,638 次，读取约 29.2 MiB，`mmc_request_done` 没有匹配的读错误，
观察结束后实例已清除。历史错页缺少同一请求的状态，读取差异根因仍待定位。
存储候选完成主机验证。编解码实机验收继续暂停。原件、候选补丁、诊断源码
及输出在工作区外 SHA-256 校验归档，无永久公开附件。

同一在役内核后续观察约 15 分钟，块层完成 2,002 次 eMMC 读取，错误触发器
未触发。三处历史差异页每分钟复读一致。按 EXT_CSD 扇区寻址、分区起点
与文件 extent 计算绝对扇区后，窗口末尾三个对照各配对到同一笔 MMC 请求。
正常读取触发冻结的独立对照保留了完整起止事件，实例已清除。长窗口环形
记录有覆盖，未能用全窗口保留记录逐笔核对请求。

启动脚本只有原 eMMC 内核路径，现有看门狗在 `kexec` 的重启通知中停止，
尚无已验证的启动失败回退。已将原启动 DTB、原内核及候选封装成可由串口
一次性引导的 USB/RAM 验证材料。镜像 CRC、清单及 ARM 只读客户端的正常
与短读检查在主机通过。USB 启动及返回原系统仍需在独立可恢复条件下实测。
[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34)

## 12-11 短 GOP 码控与原厂基线样片实机复验

OneCloud S805、5.15.79-meson，正式包为 v0.6.37（`53f71e5`）。在正式包
源码上仅替换 `venc/rate-control.h`，候选编码模块 SHA-256 为
`61b8ba44c0a3f8db1a4211b0cf057c8863476d33b83ac8ede080a28f99aeff65`。
单路串行使用 320×240 静态 NV12、30000/1001 fps，两组各 12 帧。正式与
候选编码逐帧时间戳、帧数、关键帧标记、LAST/EOS 均通过，两个版本均拒绝
CBR 控件。独立软解的逐帧最低平面 PSNR 均超过 30 dB。

| 编码场景 | 目标 kbps | 正式 kbps | 候选 kbps | 正式最低 Y/U/V dB | 候选最低 Y/U/V dB |
| --- | ---: | ---: | ---: | --- | --- |
| GOP2 | 300 | 1002.358 | 548.352 | 40.21/48.86/46.41 | 34.48/44.10/39.73 |
| 相邻强制 IDR | 500 | 425.734 | 436.384 | 37.66/44.09/39.81 | 34.48/44.10/39.73 |

码率按全片媒体时长与裸 H.264 字节计算。GOP2 的 300 kbps 目标仍超出。
相邻组第二个 IDR 从 QP26、4218 字节变为 QP33、3551 字节，第三个从
QP33、3551 字节变为 QP35、3383 字节。整段平均码率略升，仍低于
500 kbps。复杂 P 帧的低目标可达性与严格 CBR 继续跟踪。

原厂基线共用素材在正式 NEON 解码路径逐个通过 90 帧。原版 FFmpeg 7.0.2
硬解 H.264 50/50、HEVC 10/10 的可见 NV12 哈希和相对 PTS 与主机参考一致。
MPEG-2 使用同一 TS 的原始视频包与 PTS，经直接 V4L2 客户端交付 30/30、
精确 PTS、LAST/EOS，逐帧最低 Y/U/V PSNR 为 64.67/62.68/61.84 dB。
原厂 V2.5.1 一侧的同机内容与性能验收仍待可独立恢复的环境。

试验数据在 tmpfs 中。仅临时替换编码模块，独立定时器和结束回调保护恢复。
结束后正式编码模块的 Build ID 与包内原件一致，启动标识一致，帧池和 ext4
错误计数均为零，三处系统文件页缓冲读与直读相等，五个服务与三项 HTTP
通过。原始输出及校验清单在工作区外归档。
[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24) ·
[#33](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/33)

## 12-11 H.264 混合 GOP 媒体时间预算

OneCloud S805 / 5.15.79-meson，在役 v0.6.37 对照基于 `b56c517` 的
临时编码模块，模块 SHA-256 为
`a7fdfdda43be2be7b8705d5aa07f8a14a0d912aa6d5d621ea09c33f14bb9df99`。
两版各五组 12 帧，均为 320×240 NV12、30000/1001 fps。输入在工作机构造，
自然片来自公开 WMV3 样片 `niceday.wmv`。原版 FFmpeg 独立软解 120/120，
V4L2 客户端逐帧核对 PTS、IDR 与 LAST/EOS。平均码率按完整裸 H.264
字节和媒体时长计算。

| 场景与目标 | 正式 kbps | 候选 kbps | 候选最低 Y/U/V dB |
| --- | ---: | ---: | --- |
| 静态 GOP 2，300 kbps | 1002.4 | 508.4 | 32.83/43.01/39.26 |
| 静态 GOP 2，500 kbps | 1616.9 | 510.5 | 39.70/45.55/40.46 |
| 相邻强制 IDR，500 kbps | 425.7 | 425.7 | 37.66/44.09/39.81 |
| 运动 GOP 30，500 kbps | 570.2 | 552.4 | 36.27/44.77/37.60 |
| 自然片 GOP 4，500 → 800 kbps | 707.0 | 589.5 | 37.02/38.02/37.22 |

自然片在零起始索引 8 切换目标，整段按媒体时间加权的目标为 600 kbps。
相邻 IDR 组码流逐字节一致。两版均拒绝 CBR 后继续完成 VBR。300 kbps
静态片和 500 kbps 运动片仍超出目标，更高分辨率的 P 帧饱和仍有历史
实测。该改动保持 VBR、P 帧 QP 上限及显式峰值/CPB 接口。

试验仅临时替换编码模块，串行运行，结束回调和独立计时器保护恢复。
原模块 Build ID、启动标识、三处系统文件页缓冲/直读及前后 SHA-256、
五项服务、三项 HTTP、帧池和 ext4 错误计数均复核通过。工作区外保留
校验归档。330 项主机检查和 5.15.79 ARM 外部及 additive 构建通过。
[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)

## v0.6.38 正式发行包与热部署

OneCloud S805 / 5.15.79-meson，运行包源 `f97942e`，SHA-256
`6640d1b0e52c3603b2c6018835844abcfea8b1f3105e9e809b82eda0ec077f74`。
标签的运行包与主线 CI 资产逐字节一致。实际编码、解码模块的 SHA-256
分别为 `0ee67547ed499262982649a3783c7929d420e95771595e35674710f1a0d23ad6`
和 `56afbcdb18cdb27520baead28debe62bb8466a2ef701eca24cb2ebed09a793fc`。

- 默认 NEON 临时加载正式模块。320×240 静态 GOP 2 与自然片分别交付
  12/12，码率为 510.5 及 589.5 kbps，与候选实测一致。原版 FFmpeg 7.0.2
  硬解 H.264 的 12 幅像素散列匹配。HEVC 320×192 裁剪原点切换按协商的
  CAPTURE 尺寸复用队列，24/24 的可见 NV12 与软件参考逐字节一致，PTS、
  LAST/EOS 通过。结束后恢复 v0.6.37，并复核加载标识和业务。
- 12-11 05:41 UTC 接受热部署。安装后原版 FFmpeg 硬解和硬转码各 12/12，
  转码 PTS 一致，最低逐帧 Y/U/V PSNR 为 42.04/40.88/40.20 dB。
  GOP 2、500 kbps 复测 12/12，510.5 kbps，最低为 39.70/45.55/40.46 dB。
  安装前后启动标识一致，三处系统文件页缓冲读和直读一致，五项服务和
  三项 HTTP 通过，帧池与 DMA-BUF 对象为零，ext4 错误为零。
  保留已校验的 v0.6.37 整包与设备外备份，验收后撤销独立回退计时器。

共享长片、复杂内容的低目标饱和以及严格 CBR 仍有独立验收条件。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.38) ·
[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)

## 12-11 H.264 300 kbps 与复杂 P 帧的 FULL 模式边界

OneCloud S805 / 5.15.79-meson，在役 v0.6.38（`f97942e`）。NV12
输入由工作机的 `encode-test` 生成，帧率为 30000/1001。成功组均经
V4L2 核对 PTS、LAST/EOS，并用原版 FFmpeg 检查逐帧全平面。完整码率按
裸 H.264 字节和媒体时长计算。

| 320×240 静态，12 帧 | 实测 kbps | 最低 Y/U/V PSNR dB |
| --- | ---: | --- |
| GOP 12，目标 300 kbps | 175.3 | 40.21/48.86/46.41 |
| GOP 2，目标 300 kbps | 508.4 | 32.83/43.01/39.26 |
| GOP 2，固定 I/P QP 51/32 | 835.0 | 22.90/40.07/37.53 |

末组六幅 IDR 的 1,800 个宏块均采用 4×4 帧内预测，非残差宏块语法占
124,674 bit，已超整段 120,120 bit 的目标预算。FULL 模式强制 16×16
后首幅 IDR 的硬件命令以 `ETIMEDOUT` 结束，CAPTURE 载荷为零。

640×360 运动样片在固定 I/P QP32 下取前 6 帧。原模块五幅 P 的
CAVLC 宏块语法中约 65.1% 为非残差开销，已知二维平移在内部块中
命中 83/3990。保留原 IE 管线和参考选择时，各组 6/6 通过。

| 设置 | 五幅 P 按各自媒体时长计 kbps |
| --- | ---: |
| v0.6.38 默认设置 | 1281.2 |
| 半像素位 | 1281.2，整段与原版逐字节一致 |
| 子像素位 | 1293.0 |
| 半像素与子像素位 | 1289.9 |

包含备用 IE 管线、参考选择及阈值的完整设置在首个 P 帧超时。
16×16、完整运动搜索、半像素及隔离双位候选的模块 SHA-256 分别为
`f28d8cb57b7ba85a4e715aa68b0b405eb42fd78df38c44bdcd7ec60f787e45fe`、
`02d11b3cc250b5bc9679e335dc3aa7e9a26291da6c5951933305407132a1facd`、
`23c61b68c9cb15832101b0ceccdf0c161d0851cc5ad2b290aff57e8299bc06bf`、
`428a771b6d9acb199807162060d7a9c4fdff78e375a4d8ea5cfa7038b4946645`。

300 kbps 加 2 KiB CPB 在首幅返回 `EIO`，交付零字节。500 kbps 加
14 KiB CPB 在第三幅返回 `EIO`，先交付的 2 幅与无预算对照的对应
前缀逐字节一致，独立解码通过。两者均记录一次预算违规并进入终态，
重开会话完整交付 6 幅。试验仅串行临时替换编码模块，回退 v0.6.38 后
核对模块标识、启动标识、三处系统文件页、五项服务、三项 HTTP、
帧池和 ext4 错误计数。校验原件保存在工作区外。

工作机使用原版 FFmpeg/libx264，对同一静态 GOP 2 及 60 帧运动 GOP 30
分别得到 290.0 与 497.7 kbps，最低 Y PSNR 分别为 40.41 和 42.04 dB。
厂商的 SW_MIX 有独立的 3040 字微码和 864 字节宏块记录。按厂商发布
写指针的算法，320×240 基础输入环需要 260,096 字节和独立 QP 表，
当前 FULL 使用的 QDCT 环为 4 KiB。SW_MIX 接入还需验证宏块和 QP 的
DMA 发布、模式切换与参考画布交接。GOP 2 的 300 kbps、复杂 P 帧低
目标及严格 CBR 继续由 #24 跟踪。
[厂商 SW_MIX 选择](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/amports/encoder.c#L321) ·
[厂商宏块提交](https://github.com/khadas/libencoder/blob/bfee62dad4f7ebb6d1705df8522da871dcad861e/amvenc_264/bjunion_enc/enc/m8_enc/m8venclib.cpp#L2751) ·
[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)

## 12-11 H.264 SW_MIX 接入验证

OneCloud S805 / 5.15.79-meson，在役 v0.6.38（`f97942e`）。基于
`b234237` 构建独立编码候选。320×240 单帧 NV12 取自前述 300 kbps
静态样片，30000/1001 fps，固定 I/P QP 30。S805 对应 SW_MIX 微码
来自固定厂商源，16 KiB 镜像 SHA-256 为
`89bcab4dcf3b7aa0d0ec0269581d62d2ab8fe0b508a5b763f06026d119ea7715`。

工作机的 ARM/QEMU 对照使用厂商打包例程，核对 2,380 个 864 字节
记录，覆盖 320×240 I16、640×360 IDR/P 和合成运动矢量。主机回归
覆盖 QP 表、短输入、32 位 DMA 边界、发命令后发布 QDCT 写指针、
预编码与微码加载失败、同参考重试和提交后的画布交换。用厂商 C 源和
候选实际函数重放首幅，IDR 和 P 的寄存器写入各 56 笔，完全一致。
写指针对照使用厂商完整输入更新时的终值。324 项主机回归和 ARM 外部、
additive 构建通过。

| 单帧候选 | 观察结果 |
| --- | --- |
| I16 初版 | 首幅命令超时，CAPTURE 零字节 |
| 按首幅命令启动 AMRISC | 首幅超时，QDCT 读偏移 1280，VLC 计数 8 字节 |
| 保持提交顺序的 I4 对照 | 首幅超时，原始状态 5（`ENCODER_MB_HEADER`），读偏移 1280，VLC 8 字节 |
| FULL 预编码后保持供电切换至 I16 | 同样停在 `ENCODER_MB_HEADER`，读偏移 1280，VLC 8 字节 |

带诊断的候选停在微码指令 `0x0bcd`，位于命令状态轮询中，
VLC 图像位置为零，QDCT 写偏移为 260096。四个候选编码模块
SHA-256 按表顺序为
`715f8e18e10e5995711c0c301fa483dcb4166e381c8b767d22c1ba74a124c585`、
`955723c3f6e7b64ac5594d7a82d2d92807c56761bc225dc1fe627c2e87a76e57`、
`09b5b5dddc2ee432452246c50a45ab759a12cf639186e3b4954fc84c78a7447b` 和
`fa0fe19bfaad189ee40d10546f4d55a69dd8124aaca281d30ebdc6039898722b`。
每次只临时替换编码模块，计时器保护回退。原模块 Build ID、
系统文件页、启动标识、ext4 错误计数与业务检查通过。

同一设备与样片的后续对照按 M8 厂商客户端默认两线程的分批规则发布
QDCT 指针。320×240 的八笔主机验证通过，最后一笔保留填充记录和
256 字节对齐。实机第一批发布后读偏移已到 1280，直到写指针到达
260096 和命令超时都保持该位置。换用同源 `enable_dblk=0` 的 FULL
与 SW 微码后，读写位置、VLC 计数 8 字节和图像位置 0 均相同。两者
都在相同的命令轮询代码中停在状态 5，CAPTURE 均交付零字节。

超时快照的 QDCT 宏块就绪位为 1，数据就绪位和 DDR 读取忙位为 0。
MCPU 请求和分组都是 0，掩码为 `0xffe1`。微码在首宏块处理阶段会把
`VLC_INT_CONTROL` 设置为 `0x0f`，要求宏块信息、亮度与色度帧内
预测模式和 CBP 同时就绪。下一步采集首批发布前后的 VLC 输入与
QDCT 暂停状态。该诊断候选已通过主机 ASan/UBSan 和两种 ARM 构建，
实机预检只有 856 KiB 空闲 CMA，门槛为 3460 KiB，试验在装载前终止。

两次对照的编码模块 SHA-256 依次为
`d361b3770ff98d1cd7df2f3cf1b84ab47f09df415e0e40c3482fc73b84125960` 和
`cf7604349fa7e9933a54821ea7ced139c7dc32a7b88fb55b9710449b93ca7a84`。
回退后的原模块、启动标识、三个系统文件页、五个服务、三项 HTTP 和
ext4 错误计数复核通过。原型和校验原件已独立归档。GOP 2 的 300 kbps
和复杂 P 帧的低目标尚待实机验收。
[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)

### SW_MIX 普通页分配对照

保持上一候选的各个 DMA 区尺寸，SW_MIX 会话经 `dma_alloc_pages()`
使用现有的普通连续页，分配标志省去直接回收和 kswapd 唤醒，分配失败
返回错误并回收本次已取得的缓冲。CPU 与硬件交接时显式同步缓存。
主机回归验证 320×240 和 640×360 分别请求 3,460 和 4,688 KiB，
按 buddy 阶数计分别占用 3,752 和 5,680 KiB，包含分配失败、DMA
地址边界和缓存交接检查。候选 `make test` 324 项及 ARM 双构建通过。

在役 v0.6.38、Linux 5.15.79-meson。分配探针成功申请并释放
320×240 所需的全部 3,460 KiB 缓冲，保持原编码模块在役。随后用
相同的 320×240 单帧、QP30 执行一次编码试验，编码候选 SHA-256 为
`648913b02c18bb26e7c0f974b43741405b4e3a8136c07cfff639b5250654eb66`。
两次试验前后的 CMA 成功与失败计数均为 472 / 0，编码试验前
`CmaFree=4408 KiB`。低余量现场和 640×360 普通页分配仍待实机复验。

候选进入 SW_MIX 后再次在首个宏块超时，CAPTURE 为零字节。
首批发布后与超时时 `VLC_INT_CONTROL=0x0f`、
`VLC_INPUT_STATUS=0x08`，四项就绪条件中只有 CBP 就绪。
`VLC_MB_INFO=0x1000000a`，`QDCT_MB_PAUSE_CTL=0x80000000`，
暂停位置为 `(0,0)`。回退后复核原模块、启动标识、三个系统文件页、
服务、HTTP 和 ext4 计数，原始输出已校验归档。
[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)

### SW_MIX 图像命令就绪与 300 kbps 复验

OneCloud S805 / Linux 5.15.79-meson，在役 v0.6.38。保持普通页 DMA
和上一候选的分批间隔，发布首批数据前等待微码进入 `ENCODER_MB_HEADER`
并配置相应 VLC 中断掩码。等待有 20 ms 上限，超时走既有编码器复位。
首帧 IDR 加入等待后，320×240、QP30 实机交付 1,561 字节。独立
软解完成一幅，最低 Y/U/V PSNR 为 40.25/47.07/40.46 dB。

将等待覆盖每个 SW_MIX 图像命令，IDR 掩码为 `0x0f`，P 掩码为
`0x00110000`。候选编码模块 SHA-256 为
`0dad13d00ff9defe50086995a2bb13b20afe14b14874421ccf58adb812f81e97`。
同一 320×240 静态样片以 300 kbps、30000/1001 fps、GOP 2 完整
交付 12/12。关键帧索引为 0/2/4/6/8/10，V4L2 PTS 和 LAST/EOS
通过。全片 14,386 字节，按媒体时长为 287.4 kbps，原版 FFmpeg
逐帧最低 Y/U/V PSNR 为 40.25/46.85/40.39 dB。

640×360、500 kbps、GOP 30 运动前缀交付一幅 5,239 字节的 IDR，
首个 P 图像超时。第一批发布后的 QDCT 读偏移为 32,256，暂停位置
`(36,0)`，VLC 字节计数 466，头部四个就绪位均已置位。该次回收
遇到一次 SSH 连接超时，恢复后启动标识、原模块、三个系统文件页、
五项服务、三项 HTTP 和 ext4 计数复核通过。CMA 成功与失败计数
仍为 472 / 0。640×360 整段低码率及严格 CBR 继续跟踪。
[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)

## 12-11 SW_MIX 低码率验收

OneCloud S805 / Linux 5.15.79-meson。SW_MIX 在每次图像命令进入
`ENCODER_MB_HEADER` 并设置 VLC 掩码后发布 QDCT 数据，等待有 20 ms
上限。P 图像按厂商顺序准备两组 FULL 分析数据，再切换微码。原始亮度
用于运动搜索，重建帧用于残差，只有成功交付才提交两者的参考状态。

同一候选使用普通连续页，在 v0.6.38 上临时替换编码模块。沿用
30000/1001 fps NV12 样片，逐帧 PTS、关键帧位置、LAST/EOS 和原版
FFmpeg 独立解码通过。

| 用例 | 完整帧数 | 实测平均 kbps | 最低 Y/U/V PSNR dB |
| --- | ---: | ---: | --- |
| 320×240 静态，GOP 2，300 kbps | 12/12 | 296.9 | 40.25/46.85/40.39 |
| 640×360 运动，GOP 30，500 kbps | 60/60 | 470.6 | 40.57/50.06/44.05 |

候选模块 SHA-256 为
`932ac3311ec1a9513fd49aa8f34c219be963c97e1e068ffe85ac62a659d92743`。
CMA 分配计数在试验前后保持一致。原模块、启动标识、测试的系统文件页、
业务服务和 ext4 状态复验通过。码率为完整 H.264 字节与媒体时长之比，
CBR 控件保持拒绝。原始证据已校验归档。

正式构建使用独立固件文件和默认低码率 NV12 选择规则。编码模块
SHA-256 为 `821cb4208a5bcac23d4bed63b4d00017863c83b48fddb79a288bf975e799b680`。
一次临时替换中串行重跑两组，分别完整交付 12/12 和 60/60，码率、
关键帧布局与最低逐平面 PSNR 与表中结果一致。试验结束恢复原模块与
固件搜索路径，CMA 分配计数、启动标识、系统文件页及业务检查通过。
[#24](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/24)

## 12-11 HEVC 初次协商与 MPRED 缓冲

OneCloud S805、Linux 5.15.79-meson、64 MiB CMA。在役 v0.6.39 下串行
临时替换 decoder。先测仅修复协商和增加计时的模块，SHA-256 为
`1d6b7641b70442738dc9d3df5d3341005d658c8db016f37f59a0cb4fe22b12c3`。
提前启动 CAPTURE 的直接 V4L2 探针在原版读到零载荷 LAST，候选首个缓冲
含有效图像。两版均完整交付 24 张，逐帧 Y/U/V 与软解精确一致，PTS 和后续
源切换及最终 LAST/EOS 通过。原版 FFmpeg 7.0.2 硬转码裁剪原点和编码尺寸
变化各 24/24，输出相对 PTS 无偏差，逐平面最低 PSNR 均高于 41 dB。
常规命令的在役版对照也完成两组，伪帧差异由确定性早启动探针复现。

加上按参考槽分配 MPRED 后，外部与 additive 的最终 decoder 字节一致，
SHA-256 为 `42ca54ad09f354e4e62aa20798ea50ecfaf471fa7858c09d2393789bf311218e`。
以同一 1080p、八参考槽的 HEVC 源首批 30 帧做独立硬解对照。两版均为
30/30，独立软解的全平面散列和相对 PTS 精确匹配。CMA trace 的峰值从
36.41 MiB 降到 34.41 MiB，两个会话的分配均释放。测试后原模块、启动标识、
已核对的系统文件页、五服务和三项 HTTP 检查通过。此峰值是解码会话的
短测结果，持续共享转码及全局 CMA 余量仍需独立验收。
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) ·
[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)

## 12-11 安装失败回滚主机复验

主机回归覆盖首次安装在卸载、复制、写状态或注册服务时失败。实际加载
调用的替身在首次插入模块后被 `SIGKILL`，systemd 跳过 `ExecStop`；
显式清理后可恢复启动。预先注册的独立定时器可在同一次开机内执行固件
回滚。固件原件和状态日志按目录落盘顺序核对，回滚中断后可重试。
设备在役包的冷启动、异常重启和独立救援入口仍待验收。
[#6](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/6)

## 12-11 OpenList 固定输入的两秒阶段计时

沿用原 60 秒 1080p H.264/AAC 输入（SHA-256
`043f505ef7ef3d03a57707d410c5be664ceb5418e8c86a03a8f76dcb3c2e2503`），
输出时长限定为两秒。生产容器未映射视频节点，测试使用同一镜像并核对
原版 FFmpeg 8.1.3 二进制相同。在役 v0.6.39 的 encoder 临时使用
`input_contiguous=1`，decoder 使用上述最终候选和默认 NEON。各阶段开始
的一分钟负载为 1.56 和 1.43。

| 阶段 | 墙钟秒 | 解码转换幅数 | DMA 缓存同步 ms/幅 | 像素复制和字节序转换 ms/幅 |
| --- | ---: | ---: | ---: | ---: |
| 单独解码 | 3.276 | 63 | 4.80 | 4.44 |
| H.264 + AAC/HLS | 4.993 | 65 | 6.32 | 10.80 |

完整链输出 60/60 幅及一个 HLS 分段，encoder 直读 60 幅，staging 复制
为零。主机独立验证视频时间线和每幅 Y/U/V，最低 PSNR 分别为
35.73/43.01/36.96 dB。音频软解 2.027 秒，997 Hz 最低 SNR 为 33.33 dB，
音画起止偏差为 21.3/5.3 ms。两阶段的全局 CmaFree 最低采样均为零。
独立恢复后原模块、启动标识、系统文件页和业务检查通过。短测结果定位到
并发阶段像素转换等待增加，完整 60 秒的 1.3× 目标仍未验收。
[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)

## 12-11 受管启动与共享进程的回收

主机 systemd 255 使用实际服务控制流程和模拟模块操作。分别在三个
`insmod` 已登记模块启动 ID、加载器尚未继续执行时发送真实 `SIGKILL`，
三次都由 `ExecStopPost` 清理并通过重新启动。忙模块保留启动记录供重试，
混入独立模块时拒绝整组卸载。ARM 外部与 additive 构建均含三个只读模块参数。
WanOS 的 systemd 245 已只读确认提供 `InvocationID`，冷启动和异常重启仍待
独立引导恢复条件具备后验收。
[#6](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/6)

共享转码包装器先退出和管道关闭异常均覆盖两个进程组的回收。主机用持有
文件映射且忽略 TERM 的子进程复现旧版残留，修复后可重新取得该缓冲的锁。
重算现有 GStreamer 1.24.2 实机轨迹，编码尺寸和裁剪原点切换的新旧五缓冲
池分别重叠约 17.38 ms 和 5.48 ms，随后全部释放。600 帧高参考定尺寸
共享转码的全局 CmaFree 从 328 KiB 降至最低 12 KiB，持续余量仍待实机验收。
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) ·
[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)

## 12-11 编码分析缓冲与解码环复验

OneCloud S805 / 5.15.79-meson / 在役 v0.6.39。外部和 additive 的 encoder
字节一致，SHA-256 为 `2aaac8ca9ea22eeb79f9dc54eeb94c2e743a3c687d6a75c225934b9a75919772`。
固定的 FULL 微码使用同一对 DMA 输出游标写入分析结果，驱动每幅图像重置游标。
复用后的 720p FULL 和 640×360 SW_MIX 分别通过 12/12，关键帧位置、时间戳、
EOS 和新旧码流逐字节比较均通过。独立软解的逐帧最低 Y/U/V PSNR 分别为
39.01/48.79/40.51 dB 和 40.57/50.06/44.21 dB。720p FULL 会话的 CMA
峰值少 528 KiB，各次采集的分配均已释放。

试验的普通页 VIFIFO 候选，在原版 FFmpeg 7.0.2 上用 4,792,468 字节的
24 包 HEVC 做跨界检查。两版均为 24/24，全平面散列和相对 PTS 与软解一致。
预检时 Normal 区所有迁移类型在 order 10/11 的空闲块均为零，普通页计数
未增加，CMA trace 仍有 4 MiB 环。普通页候选及原件经校验归档。原 600 帧
高参考流转换到 Annex B 后，单包最大 21,088 字节，历史标准客户端的两张
压缩 OUTPUT 缓冲各保留 2 MiB。
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) ·
[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)

S805 用户态 NEON 微基准以 3 MiB 对齐帧交替执行 6 对、每路 24 帧。
现役 64 字节循环为 2.650 ms/帧，128 字节候选为 3.143 ms/帧，所有输出和
保护字节核对通过。完整 60 秒应用的 1.3× 门槛继续保留。短测后恢复原模块，
启动标识、三处系统文件页和业务复核通过，原件校验归档。
[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)

Ubuntu Focal 的 systemd `245.4-4ubuntu3.24`，armhf 与 arm64 两种隔离
用户空间均通过实际启用、启动、停止和启动超时。以模拟模块操作分别在
三处插入后送真实 `SIGKILL`，两种架构均完成清理并重新启动。遇忙时 unit
记录 `Result=exit-code`，停止命令返回 0，归属记录保留供下一次启动。
原启动归档确认 USB 路径依赖 U-Boot 控制台，WanOS 冷启动及异常重启
仍缺独立远程恢复入口。
[#6](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/6)

## 12-11 共享压缩 OUTPUT 暂存

OneCloud S805 / Linux 5.15.79-meson，正式包 v0.6.39。外部与 additive
构建的候选 decoder 字节一致，SHA-256 为
`303a96d1415ea87db2c50b2f22eb340d4f30d205466fd4ea188ab6195eeb7c25`。
临时共享模式使用直接 V4L2 客户端，压缩 OUTPUT 协商两张 2 MiB MMAP。
GE2D 缩至 160×96，导出的 CAPTURE 经 DMA-BUF 交给原编码器。

| HEVC 源切换 | 候选帧数 | 候选最低 Y/U/V PSNR dB | CMA trace 峰值 MiB（在役／候选） |
| --- | ---: | --- | --- |
| 裁剪原点变化，提前 START 复用 CAPTURE | 24/24 | 31.46/38.22/37.56 | 17.848 / 11.355 |
| 编码尺寸变化，重配并持有旧 CAPTURE 导出 | 24/24 | 31.46/38.25/37.79 | 17.941 / 11.441 |

在役与候选的原始 CAPTURE 散列、逐帧 PTS 完全一致。两版各轮 GE2D 直通和
编码直读均为 24 帧，复制计数无增量。两轮候选均去掉原有的两个 2 MiB
压缩 OUTPUT 分配，各出现一笔 8 KiB 的解析器工作线程暂存分配。峰值变化
同时包含已进入 main 的 HEVC MPRED 减量。各会话的 CMA 分配全部释放，
DMA-BUF 和帧池归零。独立热恢复后核对在役 build ID、启动标识、系统文件页、
ext4 和业务。直接客户端短测通过，GStreamer 持续链路仍待验收。
[#14](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/14) ·
[#32](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/32)

## 12-11 OpenList 编码空档跟踪

在役 v0.6.39 临时设置 encoder `input_contiguous=1`，使用同一 OpenList 镜像、
原版 FFmpeg 8.1.3、固定 1080p H.264/AAC 输入和原参数，限定两秒输出。
HLS 独立软解 60/60 幅，最低 Y/U/V PSNR 为 35.73/43.01/36.96 dB，
音画起止偏差为 21.3/5.3 ms。解出的音频与先前通过验收的样片逐字节一致。

将 OUTPUT QBUF、编码帧 IRQ 和 CAPTURE DQBUF 按序及 PTS 配对，60 幅只使用
OUTPUT 索引 0。59 个帧间窗口中，下一幅均在上幅编码 IRQ 前由解码器交给
FFmpeg，但下一次编码入队均在 IRQ 后。该空档累计 1.170 秒、中位 13.149 ms，
从归还编码 OUTPUT 到下次 QBUF 的区间中位为 7.855 ms。首次解码 CAPTURE
出队到首次编码入队间隔 3.819 秒。该区间包含用户态传输和调度等待。

跟踪缓冲覆盖 887 条事件。完整配对的设备队列和 IRQ 支持上述帧间结果；
调度事件仍不足以分解线程等待。原版编码入口提交输入后从 CAPTURE 取包，
见 [FFmpeg n8.1.3](https://github.com/FFmpeg/FFmpeg/blob/n8.1.3/libavcodec/v4l2_m2m_enc.c#L287)。
采样后的模块、启动标识、系统文件页和业务通过核对。完整 60 秒 1.3× 验收
继续由 [#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7) 跟踪。

## 12-11 失联后重新上电复核

15:50 UTC 启动隔离 GStreamer 1.24.2 的 31 帧视频链后，SSH 和终端服务
失联。试验设置了进程超时、退出回调和独立恢复定时器。状态未取回，无法
确认试验和恢复任务的实际结束结果。用户断电后重新上电，tmpfs 试验目录
消失，指定旧启动及试验 unit 的持久 journal 查询没有记录，pstore 为空。
本次证据不足以确定失联原因。

16:09 UTC 首次复核仍在役 v0.6.39，源码为 `dea8171`，编解码 unit 在
启动后 22.86 秒进入 active。完整包清单、已加载 runtime/decoder/encoder
的 build ID 与安装包匹配。默认 NEON、帧池和 DMA-BUF 归零，根分区可写，
ext4 错误计数为零。两轮五服务、三个业务 HTTP 和三处 containerd/tailscaled
缓存读取与 O_DIRECT 页面均通过。随后原版 FFmpeg 7.0.2 默认硬解小尺寸
H.264 的 12/12 幅完整 Y/U/V 散列及相对 PTS 与独立软解一致，测后服务和
启动标识保持一致。该记录支持在役 v0.6.39 的本次上电与短内容验收。

主机审计发现，忽略目录中的试验恢复脚本在恢复模块前收集 trace，收集或
删除失败会因 `set -e` 提前退出。已修正为记录诊断结果后继续模块恢复。
实际脚本的主机回放覆盖 trace 导出失败、删除失败及正常路径，旧版前两组
没有执行模块恢复，修正后三组都恢复并写入成功标记。缺少本次旧启动日志，
无法判定该缺陷是否实际触发。原脚本、修正版本和取回的证据校验归档。
[#6](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/6) ·
[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34)

## v0.6.40 正式发行包与热部署

OneCloud S805 / Linux 5.15.79-meson。正式标签源码为
`e808e3262789e74176a1cc6eb1676a242381dedf`，main 和 Release 工作流全部
通过。干净标签源码重跑 341 项 Python 检查、C sanitizer、ShellCheck 和
文档核对。原工作区的四项本地存储工具回归独立保留。正式运行和源码包
均由 tag CI 构建，外层 SHA-256、provenance 和内部逐文件清单核对通过。

| 正式资产 | SHA-256 |
| --- | --- |
| runtime | `b8998b102ea7674789e5937416671e3c68f36667c4b9a43f4ea5897c4a7432bc` |
| source | `58e833c860f29d58fe5b862338a5390c5bc99bb8c2077f6de971d5ac857ff148` |
| runtime 模块 | `e5e6f907d576ae1d43d5ab2d566bf88414b17716e999fe952ce04b76d57d8336` |
| decoder 模块 | `303a96d1415ea87db2c50b2f22eb340d4f30d205466fd4ea188ab6195eeb7c25` |
| encoder 模块 | `2aaac8ca9ea22eeb79f9dc54eeb94c2e743a3c687d6a75c225934b9a75919772` |

在役 v0.6.39 的完整运行包、旧 unit、14 份固件安装 journal 和启动文件
先保存并设备外校验。14 份固件与新包一致。正式模块临时加载后串行短测，
独立恢复旧版本并主机验图通过后切换生产运行目录及 unit。新 unit 从实际
systemd 调用记录加载归属，三个模块的只读 cookie 与 unit InvocationID
及运行记录相符。安装前与安装后各完成下列内容验收。

| 用例 | 完整帧数 | 最低逐帧 Y/U/V PSNR dB |
| --- | ---: | --- |
| 原版 FFmpeg 7.0.2 H.264 硬解 | 12/12 | 全平面散列及相对 PTS 与软件参考精确匹配 |
| 原版 FFmpeg H.264 硬转码 | 12/12 | 43.91/43.77/42.88 |
| 320×240 静态，GOP 2，300 kbps | 12/12 | 40.25/46.85/40.39 |
| 640×360 运动，GOP 6，500 kbps | 12/12 | 40.57/50.06/44.21 |
| JPEG | 4/4 | 34.45/37.81/37.87 |
| HEVC 裁剪原点切换，提前 START 复用 CAPTURE | 24/24 | 原始全平面散列及 PTS 与已独立验图的参考一致 |

两路 NV12 编码实测平均码率分别为 296.9 和 708.9 kbps，后者是 12 帧
GOP 6 短段，保留高于 500 kbps 的边界。关键帧布局、输出时间戳、所有权、
LAST/EOS 和完整软解通过。HEVC 使用覆盖初次协商有效图片的直接客户端。

首轮低码率会话在 768 KiB 普通连续页分配失败，未开始编码，恢复旧包。
清理已校验的传输副本并先做低码率短测后通过。临时验证脚本的 JPEG 输入
帧数、初次 HEVC 协商客户端、输出文件匹配与回退计时器重武装均经修正。
重试曾实际回退并核对 v0.6.39，最终正式包完整短测通过。结果归档文件
误进入媒体清单，核对全部原始媒体及日志散列后单独处理该采集文件。

19:17 UTC 接受 v0.6.40 安装，19:18 UTC 发布正式版。在位包清单、模块
build ID、默认 NEON、原固件/state、启动标识和启动文件散列核对通过，
帧池与 DMA-BUF 归零，ext4 错误为零，五服务、业务容器与三项 HTTP 正常。
设备保留完整 v0.6.39 回退目录，独立回退计时器在接受后撤销。证据原件及
完整新旧包已设备外 SHA-256 校验归档。共享长片、完整 1080p 1.3×、历史
读取异常和独立启动失败恢复继续跟踪。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.40)


## 12-12 自动加载中断的持久保护

main `4cf297f` 在 systemd StateDirectory 中先同步 `loading` 意图，完成
包、三个模块归属和 probe 检查后同步 `ready`。未完成记录跨 `/run` 丢失
保留，后续启动在读取包或操作模块前失败；显式 reset 要求 unit 停止、相关
模块卸载和取得同一锁。坏记录、符号链接、FIFO、满盘与只读失败均拒绝加载。

主机 353 项 make test 通过。真实子进程在读取 FIFO 清单时被杀，持久记录
保留，后续新进程立即拒绝读取该清单；另有模块加载中断、归属、并发和显式
复位回归。S805 / Linux 5.15.79-meson 的隔离 systemd unit 使用测试 unit
名称核对 InvocationID，读取测试 FIFO 时 3 秒超时（SIGTERM），记录位于
真实 ext4 且权限 0700。清除测试运行目录后，新 unit 在读取当前包之前拒绝
加载，持久记录逐字节不变。探针不操作模块或固件；在役仍为 v0.6.40，原
boot ID、unit InvocationID、三个模块 build ID、默认 NEON、资源归零、
业务服务、容器与三 HTTP 全部保持一致。原件已设备外校验归档。

设备硬件看门狗为 inactive，systemd RuntimeWatchdogUSec 为 0。本项提供
模块加载中断后再次开机跳过编解码的保护，未触发内核故障或整机重启，也未
证明故障前能自主复位。单内核在用户态启动前失败、独立恢复入口与冷启动
验收仍由 #6/#34 跟踪，不把隔离进程超时作为整机恢复闭环。


## v0.6.41 启动保护与热部署

OneCloud S805 / Linux 5.15.79-meson，源
`0faa5b5d932332f6dfb01d5784309c7971f9e048`。main/tag CI 全部通过，干净
源码 349 项检查、工作区含本地存储工具的 353 项 make test 通过。正式资产
校验和、来源与内部清单通过，tag/main 运行包逐字节一致。

| 正式资产 | SHA-256 |
| --- | --- |
| runtime | `ddee664ffdc60017a181fa103a93da244298132b2cd47208aa9bca479f46581f` |
| source | `9b2cf6099b02d951df24dd2e2b017387b90911066dcf45b55dbe3ab85e11b0c3` |
| runtime 模块 | `2574654bf22b5f296c566246b98e573ac1ba0b05e85562519b63646228904f54` |
| decoder 模块 | `8035224035d0aa2e849ceb2c79ed9f853c669ee9a99832bc087fe8d6c30787cf` |
| encoder 模块 | `b1fef9a046f71302be4c39c24ce8138fbf8b6b4f7b57c4e8cc97b96bacf6fa04` |

GCC 发行包记录由 11.5.0 的 Ubuntu .1 更新到 .2。四模块与三工具在只消去
GNU build ID 和替换该编译器文本后，完整 ELF 逐字节相同；驱动代码、数据、
重定位和 ABI 未改变，固件 14/14 相同。ARM 官方 FFmpeg 的主机模拟器软解
12/12 全画面与 PTS 匹配独立参考。本轮验收集中在加载器，没有运行媒体压力。

完整在役 v0.6.40 包、unit、原固件 state 与启动散列先设备外校验归档。正式
包正常热加载后持久状态为 ready；人工写入未完成记录并停止服务后，下一次
启动返回失败，四个相关模块均未加载，记录不变，业务继续正常。失败证据
归档后，独立 systemd 恢复任务实际交换并加载 v0.6.40。随后采用新回退计时器，
显式解除保护、重新交换到新版，实际包与模块、默认 NEON、state/启动文件、
资源归零、五服务、原业务容器与三项 HTTP 全通过。03:17 UTC 接受并发布，
最后独立核对再次通过，两个回退计时器 inactive，保留完整 v0.6.40 回退目录。

临时预检误要求 runtime 依赖引用为零，修正为两个内核依赖及消费者空闲检查。
辅助脚本导入候选加载器生成字节码缓存，严格清单拒绝升级，保持旧包 active；
改用 -B 并归档清理缓存后通过。备份回传曾 SSH 连接超时，复用连接后恢复，
三处系统文件 cached/O_DIRECT、服务和页面检查通过，不用于解释历史异常。

隔离 systemd 的 3 秒进程超时与丢失运行目录验证同上述主机记录。当前设备
硬件看门狗 inactive、运行看门狗为 0；Meson8b 基线驱动和 sysfs 显示约
8 秒窗口。本轮未验证整机冷启动、硬件复位或内核挂死恢复，单内核在用户态
加载器之前的失败仍缺独立入口。#6/#34 与共享持续余量、完整应用收益继续开放。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.41)

## 12-12 标准共享 caps 与当前模块缩放复验

OneCloud S805、Linux 5.15.79-meson、64 MiB CMA，在役 v0.6.41
（源 `0faa5b5`）保持默认 NEON。客户端 `03b3aae` 限定固件实际输出的
Baseline / Level 4.0；`32710a5` 在解码前规范等价的 BT.601 transfer
标签，避免原版 GStreamer 1.24.2 的 level 遍历提前失败与 caps 交集为空。
工具仍为原版 GStreamer / FFmpeg 7.0.2。当前工作区 361 项检查通过。

临时共享加载使用在役正式模块，其 SHA-256 为：

- decoder：`8035224035d0aa2e849ceb2c79ed9f853c669ee9a99832bc087fe8d6c30787cf`
- encoder：`b1fef9a046f71302be4c39c24ce8138fbf8b6b4f7b57c4e8cc97b96bacf6fa04`
- GE2D：`bb825d3e6296eff83fb1aee8662aca62d3e64c5b242100e58a15abfcc9b3f82d`
- runtime：`2574654bf22b5f296c566246b98e573ac1ba0b05e85562519b63646228904f54`

HEVC 320×192→160×96 的两秒标准共享 HLS 交付 60/60，独立逐帧最低
Y/U/V PSNR 为 31.55/40.04/39.11 dB，相对 PTS 无偏差。解码 GE2D 与
编码直接处理均为 60，CPU 帧复制为零。H.264/HEVC 1080p→1280×720、
768×576、480×272 及两种取消重开共 72/72，全平面/PTS、旧导出通过；
HEVC 编码几何与裁剪原点变化各以早晚 START 复用 CAPTURE，共 96/96，
原始与编码画面、PTS、旧 LAST 与最终 EOS 通过。

三组均同时持有额外 8 MiB Meson DRM 分配，CMA 峰值包含该预留，分别为
18.29/42.96/18.57 MiB；37/276/127 笔分配全部释放，无分配失败或 trace
丢失。各组独立热恢复后模块、原启动标识、五服务、三 HTTP、ext4 和已知
系统文件页的缓存/O_DIRECT 检查通过，帧池归零。原件已在本地完成 SHA-256
归档，无永久公开附件。当前模块的缓存/fence/故障矩阵、标准动态共享 HLS
及同输入完整应用收益仍待补齐；本记录不关闭 #14/#32，不启用生产默认 GE2D。

## 12-12 1080p 共享尾帧失败与重新上电复核

同一 v0.6.41 正式模块、原版 GStreamer 1.24.2 / FFmpeg 7.0.2，
H.264 1920×1080→1280×720 的两秒共享 HLS 输出 60 幅，驱动直通各 60、
复制为零，但独立验收失败：第 55 幅 Y PSNR 27.13 dB，最大相对 PTS
误差 33.334 ms。尾部按图像匹配出现 54/55 及 56/57/58 错序；不能用
输出包数或 FFmpeg 的 DTS 修正代替内容与时间轴通过。34 笔 CMA 分配
全部释放，峰值含额外 8 MiB DRM 预留为 50.67 MiB，trace 无丢失。

随后 SSH/Tailnet 均失联；独立热回退未取得完成标记。用户重新上电后，
v0.6.41 默认 NEON、包/模块散列、五服务、三 HTTP、帧池、ext4 和已知
系统文件页的缓存/O_DIRECT 两轮检查通过。上一启动的 journal 不可用，
pstore 为空，失联原因及发生阶段未定；此后没有再次运行硬件编解码测试。
原始媒体、trace 和复核记录已在本地校验归档，无永久公开附件。

共享工具补充发布前逐包相对 PTS 门槛，拒绝上述已被封装器钳制的时间轴；
先前 HEVC 60 幅与默认 NEON 对照仍通过。该门槛防止误发布，并未修复
H.264 错序或证明历史失联根因。小尺寸同输入对照的共享链还比默认路径
耗时和 CPU 更多，不能据此宣称完整应用收益。#14/#32 继续开放。

## 12-12 仅替换 decoder 的尾帧反例

OneCloud S805、Linux 5.15.79-meson、64 MiB CMA，生产 v0.6.41 默认
NEON。保留 runtime、overlay 和 encoder，仅临时替换 `dfc2403` 的 decoder，
SHA-256 为 `c6a4b2a2946ce40b11122aab1d59779eed07d31deb1600473aebd5b021653a40`。
原版 GStreamer 1.24.2 对主机生成的 H.264 320×192、12 幅、含 B 帧输入
经 MMAP 输出 NV12。独立软解的逐幅全平面 SHA-256 证明，输出对应参考
0–9、11、10：图像内容完整，但末两幅交换，最大相对 PTS 误差 33.334 ms。
候选删除 opaque timestamp 数值排序仍不足以解决固件尾批显示顺序；
主机模型中固件总按显示序报告的假设也不成立，不能据主机通过发版。

仅恢复 decoder 的逐阶段日志完整；原模块与 supplier 标识、启动标识、
帧池、已知系统文件页、五服务、三 HTTP 和 ext4 两轮检查通过，回退
计时器已停止。本轮未做整套 runtime/overlay 卸载，未发生失联；这不解释
之前的失联原因。输入、输出、恢复与独立校验原件已本地校验归档，
无永久公开附件。当前生产保持原 v0.6.41，#14/#32 继续开放。

## 12-13 当前编解码组合与原版 GStreamer 动态链

OneCloud S805、Linux 5.15.79-meson、64 MiB CMA。候选源码为 `f317538`，
decoder SHA-256 为
`c84cb432caef9de025e9a07952a38e2f7bfe1d9966a6fb328fa797930573c6e0`，
GE2D 为
`efc1bd0a0b5cf0236ca40b8b88c83a319846e017e810e0d416a8c7dde073e986`。
各次仅替换 decoder，并按需加载补充 GE2D overlay、GE2D 和诊断模块，
在役 runtime、encoder 保持同一供应者。默认生产仍为 v0.6.41。

H.264 320×192 的 12 幅 B 帧尾序反例经原版 GStreamer 1.24.2 输出的
完整可见 NV12 与独立软解逐字节一致，显示次序 0–11，最大相对 PTS 误差
0.334 微秒。两尺寸 6+6 幅和两种 STREAMOFF 后同 fd 重开各 3+12 幅的
Y/U/V、PTS 与旧导出寿命通过。此前主机 388 项检查及 ARM 双构建通过。

本次补充缩放与生命周期检查如下。

- H.264/HEVC 1080p 分别缩至 1280×720、768×576、480×272，各 6 幅，
  共 36 幅完整内容和 PTS 通过，逐帧最低单平面 PSNR 为 37.42 dB。
  两种 codec 的 720p 缓存 MMAP 各 6 幅与直接 CAPTURE 输出逐字节一致。
- HEVC coded width 与裁剪原点变化各按早、晚 START 复用 CAPTURE，
  共 48 幅。旧尾 LAST、SOURCE_CHANGE、最终 LAST/EOS、完整像素和 PTS
  通过，最低逐帧 Y/U/V 为 31.62/60.43/60.47 dB。最终空 LAST 的时间戳
  不作为图片时间戳，检查其位于全部图片之后且两平面零载荷、无 ERROR。
- 两种 codec、两种 STREAMOFF 顺序各交付 3 幅后取消，同 fd 重开再交付
  6 幅，共 36 幅内容、PTS 和旧导出检查通过。上述各组持有额外 8 MiB
  DRM CMA 分配，trace 最大峰值含预留为 42.96 MiB，分配全部释放，无
  失败、残留或 trace 丢失。
- 独立 GE2D 的 coherent/cached exporter 共 112 个真实 reservation-fence
  用例通过。decoder 导入 cached CAPTURE 的八组另覆盖 Y/UV、共享/独占
  依赖和延迟/超时。图片进入转换入口后，未发信号前无目标写入、GE2D
  计数或 CAPTURE 交付；释放后完整六幅通过。超时组首幅 ERROR、两平面
  零载荷，随后五幅在同一会话恢复，PTS、LAST/EOS 与零填充通过。
- `command_timeout_us=1` 实际触发一次 GE2D `-110`。六幅错误的 PTS、
  零载荷及 LAST/EOS 通过；恢复超时参数后新会话仍交付六个隔离错误。
  仅重载 decoder 和 GE2D 后六幅 720p 恢复，与已验直接路径逐字节一致。

原版 GStreamer 1.24.2 对动态双段输入只输出首段六幅。DEBUG 记录
SOURCE_CHANGE、`finish()`、输出线程停止的次序，与上游
`b7a8f33d3718da8954304cd74ad5aea2270863fe` 修复的竞态一致。官方稳定版
1.28.9 起包含该修复。主机以固定 SHA-256 的四份官方 1.28.10 源码构建
ARM 客户端，7,903 个源码文件与原归档一致，ORC 0.4.38 启用，QEMU
检查版本、所需插件和 MP4 parser PTS 通过。正式构建入口生成的二进制与
实机工具逐项一致，参见[可选客户端构建](build.md#可选的官方-gstreamer-客户端)。

初版动态 MP4 禁用 edit list，导致 segment 在 0.4 秒结束，而图片 PTS
从 0.0667 延续到 0.4333 秒。1.28.10 解码转换 12 幅后按容器 segment
裁掉最后两幅。将样片修正为零基 PTS、负 DTS 和精确 edit list，并在
主机确认全部图片及末帧时长落在 segment 内后，同一标准链的 coded-size
与 crop-origin 变化各 12/12 通过。完整 HLS 独立软解最低 Y/U/V 分别为
31.71/40.28/39.35 和 31.80/40.20/39.31 dB，相对 PTS、decoder/encoder
直接帧均为 12、CPU 帧复制为零。两组实际持有 8 MiB 预留，CMA 峰值
含预留均为 19.31 MiB，53/47 笔分配全部释放。

固定尺寸 H.264/HEVC 1080p→720p 标准共享 HLS 各 6/6 通过。相同
1.28.10、H.264 输入、4 Mbps/GOP 60、demux/parser/mux 与 HLS 包装的
短对照中，共享路径耗时 2.453 秒、子进程 CPU 1.619 秒，软件双线性缩放
对照为 2.766 秒和 1.822 秒。两者逐帧全平面 PSNR 均高于 30 dB、PTS
通过；CMA 峰值含预留分别为 50.67 和 48.88 MiB。六帧样本含启动成本，
尚不足以支持持续吞吐或延迟结论，实测质量值也各自保留。

随后 12 幅 1080p 共享对照在完成前，原版 FFmpeg 7.0.2 封装进程以
SIGSEGV 退出。首次工具文件缓存 SHA-256 为
`126e3d0779877a90154adf8e3c4cf68bd349e24c12df78e9f1636322e659ce78`，
O_DIRECT 为
`5ac344c5f8b6e1718815b374a9ccbe49c72ee49bc101768a52f4af2ce8cd3a4f`，
后者匹配主机原件。随后两次逐页缓存/O_DIRECT 比较均匹配原件，无差异页。
首次未保存差异字节和同轮 inode/mtime，不能确定发生位置、异常模式或
SIGSEGV 与读取差异的因果。没有取得本次新 core，现存 core 早于试验。
该组 CMA 34 次分配全部释放，峰值含预留为 50.67 MiB。

异常后停止新增编解码负载，独立回退恢复 v0.6.41 默认 NEON。两轮模块
build ID/cookie、完整包清单、原启动标识、帧池/DMA-BUF 归零、ext4 错误
计数、三处系统文件页、五服务及三 HTTP 检查通过，全部试验回退计时器
已停止。原始输出、失败日志、构建来源和校验结果在工作区外 SHA-256
归档，本地保留，无永久公开附件。持续 CMA 余量、完整应用收益、实际发行
二进制验收与部署尚待完成，#14/#32 保持开放，读取异常继续由 #34 跟踪。

## 12-13 MMC trace 主机配对工具

新增 `mmc-read-trace.py` 在主机配对 Linux 5.15.79 的 MMC 读取起止事件，
保留请求错误及实际传输字节数，可按扇区范围筛选。丢事件、缺失起始或
请求指针复用有歧义时不提供扇区归属；已出现未完成复用的指针在本次
trace 内保持隔离。七项回归覆盖错误满字节计数、主机区分、边界重叠、
两种丢事件记录及指针复用。工具不访问设备，也不触发读取或编解码。
该工具补充后续故障取证入口，历史读取异常的根因仍未确定。
[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34)

## 12-13 #7 主机性能增量

以 `5aecdab` 为基线，减少四处已确认的重复工作，使用现有正常入口与
回归验证。驱动实现为 `e9efba3`，最终 `make test` 395 项通过。
全部工作在主机完成，实机完整应用的 1.3× 目标仍开放。

- H.264 NAL 头部解析完成、没有待处理零字节且本块剩余至少 32 字节时，
  用 `memchr` 寻找下一个零字节，复用既有起始码扫描。跨块零前缀、VIFIFO
  偏移回绕、原始 cookie、POC、错误锁存和双遍输入事务继续按原逻辑处理。
  主机 sanitizer 与 ARM/QEMU 各 418 组逐次输入的完整状态和事件一致；
  独立保护页复核覆盖 16,381 组尾部边界。链接目标内核的实际 ARM
  `memchr.S`，同一真实流 72,745,500 字节、4 KiB 分片扫描由 1.134 降至
  0.503 秒。单字节分片对照为 0.0518 与 0.0539 秒，保留其小幅回退边界。
- 非 8 字节对齐的裁剪窗口只在首尾做标量复制，中间完整源字复用现有
  swap64/NEON 回调。1912 字节、left=2 的每行标量部分从 1912 降为
  8 字节。196,608 组窗口、完整像素/零填充/保护区、真实 ARM NEON 和
  MJPEG/GE2D 回归通过。x86 主机的同一循环约从 0.166 降为 0.126 秒，
  普通对齐路径约 0.117 秒。该测量未覆盖目标机的 DMA 或缓存耗时。
- 连续 MMAP 编码输入跳过没有右侧 padding 的逐行零长度 `memset`。
  1920×1080 输入每幅省去 1620 个空调用，底部填充仍清零。真实 staging
  函数回归核对可见像素、填充、同步及输入路径，旧实现触发空调用断言。
- 共享转码的 CMA 预检只使用逐包计数与字节数，将被丢弃的逐包 SHA-256
  改为官方 FFmpeg 已支持的 Adler-32。完整输入前后 SHA-256、完整 SPS
  扫描和全部预算/拒绝检查保留。固定 ARM FFmpeg 7.0.2 经 QEMU 执行
  1800 包输入的七轮交错测试中，完整预检中位耗时从 1.106 降至
  0.658 秒，进程及子进程 CPU 从 1.630 降至 1.044 秒，所有预算字段一致。
  新回归直接比较两种摘要下真实 FFmpeg 返回的预算与输入身份。

上述数字分别来自主机 CPU 循环与 ARM 仿真，适用范围随各项方法记录。
本轮主机构建的 decoder SHA-256 为
`14814d44f627035fb05a308fb7d2236cd1a6dea341187c5c0a6e2027aa30f84c`，
encoder 为
`5b65d4954be573a1b1c48e7be4a1bfb81805d70acad4a27e9d450577d0fe73de`。
原 5.15.79-meson 符号、外部/additive 双构建、测试模块、vermagic 及
源码/补丁一致性通过。当前组合的完整实机帧数、音画时序、质量、CPU、
延迟和持续 CMA 余量尚待验收。上轮 FFmpeg SIGSEGV 与瞬时读取差异继续
按 #34 调查，此次没有连接或运行 WanOS 编解码负载。
[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)

## 12-27 编码器阶段计数与调度 A/B

在内核已正式部署的 OneCloud S805（Linux 5.15.79-meson、64 MiB CMA）上，
沿用 v0.6.43 运行包与 GE2D 字复制有界候选（`word_copy=1`、共享五缓冲
CAPTURE、编码 `input_buffers=2`），只给 `meson-venc` 临时加入只读
debugfs 阶段计数，并在每次试验前设置独立恢复计时器、结束后恢复
v0.6.43 默认 NEON。计数无行为变化；1800 帧试验输出 SHA-256 与先前
主机验收通过的结果完全一致（`e6a1e61f...c5f9d1b`）。

- P1 阶段计数（候选模块 SHA-256 `767bfa7a...d0ccdfd3`；补充
  `idle_ns` 的版本 `4fcc17b0...f9f5655d`）：新增 `work_frames`、
  `work_ns`、`idle_ns`、`queue_ns`、`wait_ns`、`stage_ns`、
  `input_wait_ns`、`capture_ns`、`start_ns`、`reset_ns`、`activate_ns`、
  `stop_ns`，均为纳秒累计值，`measure-pipeline.py` 同步采集。
  - 60 帧：6.994 s，60/60 直读，主机独立验收通过（最低 Y/U/V PSNR
    35.73/43.01/36.96 dB，音画起止偏差 21.3/16.0 ms，无 MMC 事件）；
    `work_ns=1.141 s`，其中 `wait_ns=1.036 s`，`activate_ns=81.4 ms`，
    `capture_ns=16.9 ms`，`queue_ns=4.1 ms`，`reset_ns=0.91 ms`。
  - 1800 帧：58.121 s（1.032×，该轮 222 次 eMMC CMD18 重试），输出
    1800/1800、最低 Y/U/V PSNR 35.11/43.01/36.92 dB、音轨 60.032 s、
    音画起止偏差 21.3/10.7 ms，主机独立验收通过；`decoder.convert_ns=
    19.969 s`，编码 `work_ns=38.935 s`（`wait_ns=38.106 s` 占 97.9%），
    `queue_ns=0.178 s`、`capture_ns=0.560 s`、`start_ns=0.041 s`
    （`reset_ns=0.028 s`）、`stage_ns=0.023 s`、`activate_ns=0.065 s`。
  - 带 `idle_ns` 的基线 1800 帧：55.383 s，`work_ns=38.120 s`
    （`wait_ns=37.276 s`，每帧约 20.7 ms），`idle_ns=7.212 s`
    （每帧约 4.0 ms，即上次 work 完成到下次 job 入队的等待），
    `queue_ns=0.146 s`，其余阶段合计不足 1.0 s；work 之外约 10 s
    为进程启动、首帧准备与收尾。该轮 129 次 MMC 重试，输出哈希与验收
    结果完全相同。
- P2 调度 A/B（均 1800 帧，输出哈希一致；每次恢复 `ondemand` 与
  IRQ 0-3 后健康检查通过）：
  - `ondemand` 基线：51.462 s，`convert_ns=13.348 s`，
    `wait_ns=30.845 s`，2 次 MMC；与另一轮 55.383 s 的差异主要来自
    系统负载与 MMC 事件波动。
  - 全部 CPU `performance`：50.731 s（`wait_ns=30.798 s`，8 次 MMC）
    与 50.442 s（1.190×，`convert_ns=12.149 s`，`wait_ns=29.968 s`，
    0 次 MMC）。相比同轮 `ondemand` 仅约 1 s 收益，且已接近现有
    `ondemand` 波动范围，未写入持久配置。
  - `performance` + 拆分 codec/存储 IRQ：54.666 s
    （`convert_ns=16.857 s`，`wait_ns=35.686 s`，74 次 MMC），反而变慢，
    不采用。
- P3 每帧冗余初始化判断：`need_reset` 路径的 `reset_ns` 在 1800 帧
  仅 26–28 ms（约 15 µs/帧），连同 `start_ns` 总计约 40 ms，低于墙钟
  0.1%。没有修改初始化时序；剩余瓶颈是硬件编码等待（每帧 17–21 ms）
  与解码转换/负载争用。
- P4 结论：最好结果 50.442 s（1.190×，目标 46.15 s），1.3× 未达成；
  阶段计数表明队列等待和每帧初始化都不是主因，调度调整收益有限且
  IRQ 拆分有害。该试验阶段未发布或部署新 codec 代码；随后按用户授权
  发布并热部署 v0.6.44，见下节。
- 构建脚本同步修复 `CONFIG_BPFILTER_UMH=m` 时内核 userprog 未加
  `-static` 的问题：`scripts/build-kernel.sh` 传入 `userldflags=-static`
  并用 `arm-linux-gnueabihf-readelf` 检查 `bpfilter_umh` 无 `INTERP`；
  additive 补丁已按当前 `venc` 计数源更新。

[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)

## 12-26 新内核正式部署与内核模块同步

用户授权正式部署后，在 OneCloud S805（64 MiB CMA）将 `3dcebec` 构建的
内核写为启动内核，并同步内核模块与 initramfs。写入前把原 `/boot` 完整
备份到设备外置盘并逐文件校验；原内核模块目录另存
`lib-modules-5.15.79-meson-preformal.tar.gz`（SHA-256
`46029ccdc8a46906f32cce5b23896a05c556cecd23fa9fcae70fd94db5c04264`）。

- 启动载荷：`/boot/uImage` SHA-256
  `0c1510aec307538ad254e1937dd697ad2fc25d1e9449cc441ef968f4aa97471d`
  （内嵌 zImage `8517f74e...`），`/boot/vmlinuz-5.15.79-meson` 与 zImage
  逐字节相同；`/boot/System.map-5.15.79-meson`
  `b35a74e4d4869bf74d9412054c3443677f1a983718959c765783d3e853403ee8`；
  `/boot/config-5.15.79-meson`
  `acdeb79fe4a7d07086c941961054eab120c80369d430dde06c68aafa5c8d649f`。
  DTB 与 `boot.scr` 未改。
- 内核模块：按新配置完整重装 1539 个模块并 `depmod`，模块清单与
  `3dcebec` 构建逐路径一致；外部 codec 模块仍由运行包安装。
  `/boot/uInitrd` 以原 initramfs 的 77 个启动模块路径替换为同一构建，
  重新生成元数据后重打包，SHA-256
  `d9e1ce19231332f5688274bee1ef0863a3ee816bb8ba009970ec7ad6b3c7c3b6`。
- 首次重启（`boot_id 9e78fb94-eac2-490f-8b84-2af6d6f80ea5`）即
  `5.15.79-meson`，`/proc/kallsyms` 与构建 System.map 一致；五服务、
  两个原容器、5245/8800 两项 HTTP、ext4 错误 0 和根分区可写通过。

首次启动发现两处需修正的问题，均已处理：

- `CONFIG_BPFILTER_UMH=m` 的嵌入用户态 helper 虽用交叉编译器编译，但内核
  的 userprogs 规则未加 `-static`，链接结果依赖 armhf `libc.so.6` 的
  `GLIBC_2.34`，而 Ubuntu 20.04 设备为 2.31，导致 `modprobe bpfilter`
  反复失败并持续在 dmesg 输出 `read fail 0`（约每 200 ms 一次）。
  ShellCrash 的 `iptables` 调用因此长时间阻塞，`shellcrash` 服务重启
  6 次，OpenList 的 5245 端口一度不可用。用交叉工具链加
  `userldflags=-static` 重新构建 helper 与 `bpfilter.ko`，经
  `scripts/sign-file` 重签（模块 SHA-256
  `3a4698393dbc82c1941a63ed2f9199d334ada2f28eea2a2eb57bde44d40b3198`）。
  替换后在设备上直接 `insmod` 复核 helper 正常启动，随后 dmesg 中
  bpfilter 行数不再增长，ShellCrash 与 OpenList 恢复。该模块修复目前
  只记录在报告与部署原件中，尚未回写仓库构建脚本。
- 首次以新内核启动时出现
  `uas: module verification failed: signature and/or required key missing`。
  该模块在首次安装时被 `modules_install` 用构建密钥追加签名；随后以
  原始签名产物重装（`modinfo -F signer` 为
  `Build time autogenerated kernel key`），下一次启动的 dmesg 中该告警
  消失。uas 未占用存储，外置盘正常枚举。

部署后做一次 60 帧固定前缀的 GE2D 字复制有界验收：临时加载候选模块，
独立恢复计时器保护，结束后恢复 v0.6.43 默认 NEON。60 帧墙钟 6.864 s，
`convert_ns=453.90 ms`（7.56 ms/幅），60/60 解码直写与编码直读，主机
独立验收通过，最低 Y/U/V PSNR 35.73/43.01/36.96 dB，音画起止偏差
21.3/16.0 ms，MMC 错误与跟踪丢失为零。该轮作为新内核上的功能验收；
完整 1800 帧速度与无 MMC 事件门槛不变。

内核回退材料保存在设备外置盘的校验备份目录：包括原 `/boot` 文件、
原模块归档和 SHA256SUMS，以及更早的 v0.6.43 内核备份。部署写入过程未执行
`kexec`，重启后由 U-Boot 按原 `boot.scr` 加载。

## 12-26 #7 GE2D 字复制候选与准入身份复用

在 `3dcebec` 之上继续工作，未改 `/boot`、未替换在役包。`make test` 448
项及 C 客户端、文档链接检查通过。随后在 OneCloud S805、
Linux 5.15.79-meson、64 MiB CMA 上做有界实机验收；每次只临时加载
候选模块，独立恢复计时器保护，结束后恢复 v0.6.43 默认 NEON，生产未启用
GE2D。

- `ge2d/meson8b-ge2d.c` 增加默认启用的 32 位字复制：把大端 NV12 源平面
  按 32 位像素写入小端目标，每命令处理像素数为 GREY 路径的四倍；仅当
  两端地址、宽度、裁剪原点满足 8 字节对齐且平面高为偶数时启用，否则
  沿用原两次 GREY 命令。probe 自检做 512×32 NV12 逐字节比对，失败会
  退回字节路径；命令错误会复位或拒绝 probe。`word_copy` 为只读模块
  参数，便于设备 A/B；命令回归核对两条命令、单次复位、寄存器字段、
  两平面地址、地址不对齐、little→little 与窄宽回退。
- 首次 13 帧实机自检返回 `EIO` 并安全回退。设备上逐项打印 32 位
  大端源/小端目标颜色映射后，确认大端的颜色映射应按 32 位像素反转
  （`0↔2`、`1↔3`）；修正后源 `ARGB32` 大端映射为 `ARGB8888 (1)`，
  目标 `ARGB32` 小端仍为 `BGRA8888 (3)`，逐字节验证通过。候选模块
  SHA-256 为
  `09446ded3a8cf8f4b5f1c502112847024086c0e294427e024c8c37f8561a6451`。
- 修正后的实机结果均通过主机对完整 HLS、音频时间线和逐帧 Y/U/V 的
  独立验收：
  - 13 帧：墙钟 3.869 s，`convert_ns=88.93 ms`（6.84 ms/幅），
    13/13 直接 GE2D/编码，最低 Y/U/V PSNR 37.18/43.53/37.34 dB。
  - 60 帧：墙钟 5.567 s，`convert_ns=412.49 ms`（6.87 ms/幅），
    60/60 直接 GE2D/编码，最低 Y/U/V PSNR 35.73/43.01/36.96 dB。
  - 1800 帧：墙钟 52.166 s（1.150×），`convert_ns=15.574 s`
    （8.65 ms/幅），1800/1800 直接 GE2D/编码，最低 Y/U/V PSNR
    35.11/43.01/36.92 dB。逐帧内容、完整音频时间线和 HLS 分段均
    通过；`CmaFree` 最低 0。
  - 1800 帧 trace 记录 24 次 eMMC CMD18 `cmd_err=-5`，新内核均报告
    `bytes_xfered=0` 并由块层重试，未造成输出字节差异；试验包装器
    仍因此返回非零状态，不能把该轮当作无 MMC 事件的干净压力验收。
- 为判断剩余瓶颈，另用同源 1800 帧临时测试了不带去块滤波的 FULL
  `mix_dump_mc` 微码：墙钟 50.600 s（1.186×），最低 Y/U/V PSNR
  34.10/43.85/35.61 dB，内容/音频/时间线通过。该质量取舍未采用，
  临时模块与固件已删除；只说明编码器和并发内存仍是 1.3× 的主要边界。
- 共享准入不再重复读取输入：启动器已计算整文件 SHA-256 后，CMA 预检
  以该摘要作为输入身份，只保留扫描前后的一致性复核与 SPS/逐包预算。
  主机 18.5 MB 输入上，预检由 261.8 ms 降至 176.0 ms（本机 sha256 约
  16 ms/次，另省去两次全文件读取）；真实设备为 eMMC，收益取决于存储
  读取速度。新增回归断言只用一次摘要调用且预算字段不变。准入仍保留
  probe、完整 SPS 扫描和全部拒绝检查。

实机试验后模块、启动标识、在役服务、容器、帧池/DMA-BUF 和 ext4 状态均
复核恢复；boot ID 未变。未发版或热部署 GE2D。完整应用 1.3×、无 MMC 事件
长片和持续 CMA 仍开放。

[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)

## 12-13 #7 共享前缀与 MMC 完成修复

驱动候选源 `5c828f8914616243fbd8d34eb7f8e7e3f19022ca`，仍运行原
Linux 5.15.79-meson 与 64 MiB CMA。decoder/encoder SHA-256 分别为
`e736f4f1755b5efcad2c114a03f955c4752302be4615b9a2d7e7bd21555331fe`、
`7b6a8370946ba03256822134713cf0cc506cb192e2d586c0f3512585e550f253`。
独立 native SDK 客户端协议为 2，二进制 SHA-256 为
`bbada1221191b569a8387d225f855bb9a40fe3f94864298bde1d0d6f34861aec`；
GStreamer 1.28.10 与 HLS 封装的官方 FFmpeg 源码保持未修改。
OpenList fork `1b27f14` 已实现有界共享 producer 与既有 HLS 调度、取消和
普通路径回退，但本次设备试验使用独立管线，没有验收实际 OpenList API。
随后主机复审补充 display matrix / rotate 输入拒绝，保持官方 FFmpeg 的
autorotation；真实 90° MP4 的普通软件路径输出 48×64，producer 在 READY
前拒绝该输入。历史前缀结果不继承到这一新 producer。
修复源为 `ece22a8`，另在 READY 前拒绝小尺寸低码率 SW_MIX，最终
`make test` 417 项及后续 C/脚本/文档检查通过。OpenList `20349a6` 去掉
完整共享文件的 HLS 独立 `-t`，以 producer EOS 限定实际输出和校验路，
修复 60 fps/AAC 的校验路 60 包却实际 HLS 59 包缺陷。30/60 fps 官方
FFmpeg 完整 HLS 帧数、像素对照及相关 Go 全回归/race 通过。
OpenList `cc834ca` 在固定官方 Alpine 基镜像中增加 Python 与隔离 SDK
launcher；只读 SDK/helper、uid 1001、drop-all capabilities 的主机检查
通过，FFmpeg/ffprobe 与官方基镜像逐字节相同，仍待设备集成验收。
同源候选镜像与固定 frontend `1b8dac5` 在主机通过软件 API/HLS 282 帧、
6 分片、seek/cache hit/cancel/reopen；Chromium 播放、前后跳转和相邻
视频替换通过，测试容器已清理。这证明软件集成与容器运行条件，不替代
WanOS 的硬件共享路径、持续性能或可靠性验收。

原固定输入完整 SHA-256 为
`043f505ef7ef3d03a57707d410c5be664ceb5418e8c86a03a8f76dcb3c2e2503`：
1920×1080、30 fps、1800 帧、60 秒，stereo AAC 48 kHz。主机重建输入与
设备原件逐字节相同。严格会话禁用 staging/SW_MIX；MV 和仅 GE2D 使用的
参考面在连续 CMA 失败后允许普通连续页 DMA 映射，不改变 DPB 或 CAPTURE
数量。MV 的实际页分配为 4 MiB，3 MiB 参考槽也需要 4 MiB 页 backing；
不能把 CMA 回退说成减少总 RAM。严格模式模型上限为 54.453 MiB、余量
9.55 MiB，仅排除一个潜在 staging 分配，不是已直接输入会话的实测节省。

| 固定输入前缀 | 完整图片 / PTS / GOP | 最低逐帧 Y/U/V PSNR | wall / 短段倍率 |
| --- | --- | --- | --- |
| 13 帧 | 13/13 通过 | 37.18/43.53/37.34 dB | 4.235 s / 0.102× |
| 60 帧 | 60/60 通过 | 35.73/43.01/36.96 dB | 5.751 s / 0.348× |

两组 decoder GE2D direct 与 encoder direct 均等于完整帧数，CPU 帧复制
为零。音轨时序通过；60 帧去除首尾各 2048 samples 后，与主机官方 FFmpeg
HLS 对照的 SNR 为 62.68 dB，997 Hz 拟合分别为 36.55/36.56 dB。
短段全区间差异集中在首尾，保留边界限制，不把截去边界的结果当成完整
60 秒音频验收。4 Mbps 目标在 QP 32 饱和，短段测得约 11.15 Mbps。
上述 wall 含预检和启动，不能推算 1800 帧或证明 1.3×。全局 CmaFree
最低分别为 0/4 KiB，持续 8 MiB 安全余量仍未验证。

13 帧试验记录一次 CMD18 `cmd_err=-5`、其余错误为零却报满 4096 字节，
完整 trace 有丢失，不能给出扇区归属。60 帧只采错误完成事件，记录 20 次
同类 4–16 KiB 请求，零 trace overrun/drop；没有起始事件，同样不能关联
具体文件。两组 ShellCrash 原进程均退出 2。保存的 panic 位于
cryptobyte/x509/utls TLS 健康检查；生成的 start-error 标记阻碍后续启动，
清除该已归档标记后恢复，持久代理配置未变。不能据时间邻近证明 MMC 或
codec DMA 导致该 panic。

后续 containerd 退出 2 并反复重启。首份完整 buffered/O_DIRECT 原件与
可信 Ubuntu armhf 1.7.24 软件包对照证明 18 个 4 KiB 缓存页、46,886 字节
不同，O_DIRECT 与官方包一致。先保存全部原件及 core，再仅停止 containerd、
确认 inode 无映射、定向 DONTNEED 这 18 页并启动一次；未重装或改写文件、
未全局清缓存、未停止 Docker 及原容器。恢复后两种读取均匹配官方包。
12:32/12:33 UTC 两轮五服务、三 HTTP、在役包/cookie、默认 NEON、帧池与
模块引用归零、根目录 RW、ext4 错误 0 和原 FFmpeg 身份通过，全部自有
回退计时器停止，临时日志覆盖撤销。上述是恢复证据，不是异常根因证明。

`e0fc4ac` 正式增加 `baseline/0002-onecloud-sdhc-completion.patch`，SHA-256
`468565ed969512969ffb47c4dd001acccafbfb4235765baadd70e807c8bb7208`。
修复命令/数据/readiness 错误报满字节、错误路径遗漏 DMA unmap、忽略
readiness 返回值和 DMA map 失败污染后续请求。真实 SDHC 与 MMC block
函数在 native ASan/UBSan、ARM32/QEMU 中旧版 18 个场景失败、修复版
22/22 通过；该提交 `make test` 414 项、源码包独立检查及 CI 全通过。
以原配置为输入的新内核完整构建通过，实际配置保留工具链能力和缺失厂商
WiFi 扩展的差异；不宣称与原内核二进制等价。uImage 的 header/data CRC
及与 zImage 的 payload 一致性通过，DTB 与保存的原 DTB 逐字节一致。
该修复阻止错误字节被当作成功读取，不证明物理 FIFO 错误消失，也不证明缓存差异或服务崩溃的唯一原因。

SDHC 为内建驱动，当前内核不能通过卸载模块或标准 livepatch 替换。
用户当前无现场恢复条件，设备也没有已验证的启动失败自动回退；尚未
启动新内核，原 `/boot` 保持不变。主机原件完成独立 SHA-256 归档，本地
保留，无永久公开附件。#7 的完整 1800 帧、同参数 1.3× 前后对照、持续
CMA 余量、OpenList API/播放与最终发行包验收、发布部署仍未完成；
[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7) 与
[#34](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/34) 保持开放。

## v0.6.42 正式发行包与热部署

正式源 `80f23d5baaadd108e300ff9356550a6a7120c479`；main CI
`49125274511` 和 tag Release `49128227443` 全通过，417 项主机检查及
原配置 ARM 构建通过。运行与源码归档分别与 main 同源资产逐字节一致，
外部清单、来源 JSON、72 项运行载荷及 455 个正式源码文件核对通过。
运行归档 SHA-256 为
`7543f04d064956c78d0519e1ec89ec2450b44484523aa7b677e1f1ae2547714c`。
源码归档为
`af493d2bb1142bd7987a525ccfd0112ebaad8e64d678f735a054bd1a04c36a07`。

OneCloud S805、原 Linux 5.15.79-meson/64 MiB CMA、默认 NEON 上，用
固定 320×240/30 fps/12 帧 H.264 输入核对。输入 SHA-256 为
`52c7fd1a0cfffb69c9e8630d5ba4dbe2cb95b6333658dec37603b8805bd1a27f`。
官方未修改 FFmpeg 7.0.2 的硬解完整 YUV/PTS 逐字节匹配独立软件参考。
1 Mbps、GOP 6 的原始 MPEG-TS 硬转码完整 12 帧，相对 PTS 为 0…11/30，
IDR 为第 0/6 帧；最低逐帧 Y/U/V PSNR 为 44.73/43.62/42.71 dB。
主机仅以视频 copy 重封装 MP4，原 TS 的完整帧数、时间线和图像另行验证。
两次有界 trace 均无 MMC 错误及事件丢失，没有运行完整 1080p 压力。

实际 decoder/encoder/GE2D 模块 SHA-256 分别为
`e736f4f1755b5efcad2c114a03f955c4752302be4615b9a2d7e7bd21555331fe`、
`7b6a8370946ba03256822134713cf0cc506cb192e2d586c0f3512585e550f253`、
`bb825d3e6296eff83fb1aee8662aca62d3e64c5b242100e58a15abfcc9b3f82d`。
runtime 为
`2574654bf22b5f296c566246b98e573ac1ba0b05e85562519b63646228904f54`。
相对已验候选，前三模块逐字节相同；runtime 仅诊断源码路径、对应字符串
指针偏移和 build ID 不同，执行代码、重定位和默认值相同。

首次私有验收脚本选择了工具未启用的 MP4 muxer，在编码前失败。保全错误
和 trace 后，16:17:48 UTC 实际回退 v0.6.41；两轮完整健康检查为
16:20:31–16:20:48 和 16:21:16–16:21:28 UTC。修正私有输出格式后，
同一正式包重新安装，只补一次 MPEG-TS 编码。最终两轮健康为
16:25:56–16:26:10 和 16:27:26–16:27:41 UTC，16:28:27 UTC 接受部署。
期间 SSH 建连超时仅做只读核对，没有重复提交回退或以重测压过异常。

完整包、unit/build ID/cookie、默认 NEON、帧池与 consumer 引用归零、
原 boot/固件/state、根目录 RW/ext4 错误 0、五服务、原三个容器 ID 集合与
三 HTTP 均通过。containerd 全文件 39,537,684 字节的缓存/O_DIRECT 读取
均为官方 SHA-256 `91d408a9957fd2b7f4ae7ba36749e6e651f58e53ba08e765714f2683167421f6`，
差异页为零。保留 v0.6.41 整包回退；两组 timer/service 和全部部署临时
句柄均 inactive/not-found，两个 trace 实例移除。

原件在工作区外本地 SHA-256 归档，无永久公开硬件附件。此次不启动新内核、
不改 `/boot` 或 CMA 配置，OpenList 保持 v4.2.10-4。SDHC 完成语义补丁
只作为源码交付，尚未进入在役内核。完整 1800 帧/1.3×、持续 8 MiB 余量、
共享链生产、冷启动恢复及历史缓存/服务异常归因仍由 #7/#34 等继续跟踪。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.42)

## 12-13 原生输入与协议组件主机增量

以 `59d5229` 为开发基线，在主机补齐三种格式的原生组件，未连接设备。
AVS JiZhun 检查单 AU、序列重发/结束、字段和失败事务；RV30/RV40 检查
原始 extradata、混合端序 slice 表、RPR、全 slice 身份与容量，并执行
40,000 次有界 fuzz。它们保留原始输入字节，未注册格式或接入硬件 handler。
完整 AVS/RealVideo handler 候选的 workspace、LMEM、block 画布、参考寿命
和末帧 EOS 仍未证明，不随本次源码增量开放能力。

MVC 原生组件解析两视图 subset SPS 与扩展切片，按 epoch/POC 配对、保留
基础视图时间戳，整对释放后分别等待回收 ACK。独立审查复现并修正了依赖
切片误用不同/已变化 SPS、取消后旧 release token 命中新图片两项缺陷。
854 字节的完整最小输入及生成器进入 fixtures；固定 JMVC 8.5 两路各 9 幅
与编码重建逐字节一致，原生解析的 18 个视图/POC 均匹配独立参考。
硬件 handler、EOF、CAPTURE 布局和客户端协商未建立；S805 仅有 ANC0–31，
40 个源槽的配置须拒绝，预算适合不代表画布寄存器可用。

`e844492` 加强 H.264 场身份与几何校验，在任何队列变化之前拒绝未配对
有效场封口；真实 I_PCM 成对场有独立软件参考。元数据配对不能证明第二场
DMA/像素完成，原 IRQ 安全门槛保留。`dd0861a` 让硬件专用 GE2D 参考槽
优先使用普通连续页；失败回退 coherent，CPU 读取和暂存路径保持 coherent。
混合后端生命周期测试显式注入普通页分配失败，继续核对取消与停机后释放。
这些主机修正不关闭 #36 或证明 #7 的持续 CMA/吞吐目标。

#37 的样片检索覆盖 WMV9/FATE 的 40 个 URL 和公共总索引的 208 个 URL，
每次前缀探测最多 128 KiB；四项探测仍有未决边界。未找到自然早期
Simple/Main B/BI。新增早期 `Video_Smoothing` 的 480 幅 I/P 前缀独立全平面
与 PTS 通过，但原片完整参考损坏；两条自然 RTM B/BI 的原始软解也不完整。
这些前缀不作为全片或自然早期 B/BI 验收，不改写已完成 #17 的声明范围。

新增回归自包含于源码，主机与 ARM 验证使用 `make test` 和
`scripts/build-kernel.sh`。研究原件仅在工作区外本地校验归档，无永久公开
附件。当前正式安装仍以 v0.6.42 记录为准；未试启动新内核、发布或部署本批。

## 12-13 SDHC pending 中断与 FFmpeg 逐包标志

在 `1fea3e1` 基线上进一步审查发现，SDHC `start_cmd()` 原先先启用 ICTL，
再清 ISTA。若已有匹配的 pending 状态，IRQ/thread 可在 SEND 之前完成刚发布
的请求、解除 DMA 映射；被抢占的 starter 返回后仍发送该请求。新源码先清
pending 再启用中断，不增加猜测性的超时、复位或 DMA 模式。
实际原始/仅 completion/最终 ordering 三版函数在 native ASan/UBSan 与
ARM32 QEMU 中对照：旧 DATA_XFER_OK、RESP_TIMEOUT 两场景均否决前两版，
最终版正常请求的 SEND 先于唯一 unmap/done，idle duplicate 不二次释放。
既有 22 个完成语义及独立源码包回归继续通过；完整目标内核与模块构建通过。
这只证明该软件竞争窗口被修正，不证明失 IRQ、长期 busy、物理 DMA 停止，
或历史 CMD18、缓存差异与服务退出的唯一原因。新内核仍未启动。

#29 固定上游 FFmpeg `409cb783` 的真实转换/enqueue 对象进一步复现了
KEYFRAME 残留：同一 OUTPUT 缓冲的 key 包后，non-key 包仍携带旧 KEYFRAME。
独立提案每次成功拷贝后从当前 AVPacket 重设 flags；新旧 UAPI 头、单/多平面、
失败拷贝不变、QBUF 重试以及容量补丁叠加通过。7.0.2 的正式 fixture 保持
原版，新回归在临时目录前向应用可选补丁，检查逐包 flags、字节和 PTS；
ARM32 QEMU 同样通过。该补丁仅供显式 `--bugfixes`，默认工具和生产 FFmpeg
仍未修改；真实 wrapper 的内容/完整帧数/LAST/EOS/取消恢复与上游接受仍缺。

前一提交 `1fea3e1` 的 CI 已全部通过，包含主机、ARM 构建和交付包。上述
本批原件仅在工作区外校验归档；未操作 WanOS、未改 `/boot`、未发版部署。

## 12-13 共享显示比例与 MVC 预算复查

以 `12be34e` 为基线，主机复查发现共享链只核对尺寸/帧数，没有明确设置或
核对 SAR。已知驱动输出在官方 GStreamer 1.28.10 中仅改 caps 的反例仍缺
码流 SAR；旧校验接受，候选拒绝。修正使用现有标准 H.264 VUI 控件，
精确保留输入显示比例及独立轴缩放后的 SAR，输出核对实际码流。
原版 FFmpeg 的 320×240/SAR4:3 软件缩放参考、16:15 码流经官方 GStreamer
保留六帧 SAR/DAR，以及真实 native 同 fd 控件读回均通过。流式协议升为 3，
ARM hard-float 构建/QEMU 版本核对通过；没有运行新的硬件转码。

SPS 预检保留 SAR 变化，所需输出 SAR 一致的转场继续支持；若会话必须改变
SAR 或精确分数超出 16-bit 控件，则 READY 前拒绝。未知 SAR 按方形像素处理，
不通过重标 caps、舍入比例或拒绝所有源尺寸切换掩盖缺口。

MVC 预算不再按单视图尺寸推定 CAPTURE。非零缓冲数必须提供完整单缓冲
字节数，并分别报告 64 MiB 内存与 32 ANC 槽约束；320×240/Level1.3 为 24
ANC，Level4.1 为 40，即使内存够也不可直接移植。七项回归在 sanitizer 下与
原生 C 几何/资源函数交叉核对 3,201 组输入。这不建立正式双视图 CAPTURE ABI。

`12be34e` 的 CI、原始 ZIP digest、运行/源码清单与 476 个源码文件对照通过。
其运行包漏收新可选 FFmpeg flags 补丁，本次补齐打包入口；默认 FFmpeg 仍为
upstream。原始候选/报告已工作区外校验归档，#7/#14/#32/#28 的硬件内容、
持续 CMA、1.3× 与恢复门槛保留，生产安装仍以 v0.6.42 为准。

## 12-13 OEM 完整恢复镜像与共享 SDK 交付

从官方 `armWky3` 软件包接口刷新 V2.5.1 链接，完成 616,335,540 字节镜像下载。
588 个分段核对精确 HTTP Range、长度与同一 ETag；全文件 MD5
`47c60fee7202f27c5ebf7e86a39abc3b` 与官方值一致，SHA-256 为
`32b3d0d81b6d86a8f7153d61118b0b7fd55be97cfea85ff824bdfe82cabf6aa3`。
独立全文件重读及工作区外归档副本均通过。此前部分下载/重定向和临时进度
记录失败保留，未用部分哈希代替官方整包 MD5。此为网心云恢复环境来源，
不证明迅雷消费版或 OEM 同机内容/性能、USB/RAM 启动和自动回退。

独立载荷复核确认版本 1 的 13 项表范围与外层补码 CRC32、四份 VERIFY
SHA1 均一致；boot/system 与此前分析原件逐字节相同。Android boot ID、
内层 uImage 头/数据 CRC、内嵌与独立 DTB 也一致。解压内核 SHA-256
`f48010226719b5a29d08f8b0b2971895d4d199793e23c2ffbbd7d6222395cea7`
与先前微码/调用路径分析输入相同，补齐该分析的完整镜像来源关联。
这些校验没有执行或挂载镜像，不构成 OEM 内容、性能或引导恢复验收。

共享 helper 与协议 3 SDK 完整交付包已本地校验归档。先验证原 SDK 69 项
清单，再只替换自有 launcher 二进制/源码、BUILD_INFO 和 SHA256SUMS；
22 个官方库及插件保持字节不变，ARM/QEMU 协议通过。OpenList fork
`08abfff` 的只读 runtime 检查调用 helper 自身的契约校验：现有官方 Alpine
镜像、新 SDK/helper 通过，旧 helper 或旧 SDK 两种错配均在插件检查前拒绝。
helper/SDK 外置挂载，既有 v5 镜像无需重打。测试容器/临时加载镜像已清理；
没有上传或安装到设备，没有新的硬件 API/播放验收。

`7c015c1` 的 CI 全部通过。原始资产 ZIP digest、运行包 73 项载荷、源码包
498 项清单与 477 正式源码文件对照通过，FFmpeg 保持 upstream；原件已归档。
随后 `aa22cc0` 的 [CI](https://github.com/YoungSx/onecloud-meson8b-vcodec/actions/runs/49168607749)
也全部通过；独立下载核对 ZIP digest、同样的两份完整包清单与 477 项提交
源码均一致，原件已另行归档。这些包未进入新的设备验收。
剩余 issue 继续保留各自硬件协议、完整内容、持续性能和独立恢复条件。

## 12-13 AVS 接口候选与 RealVideo LMEM 边界

固定 Linux `e1a93c1918306748a44cba93fdb3acc0cbfc2c68` 和 FFmpeg
`409cb78332fd2988443a192450fec3eb6bd02d35` 的独立审查候选定义 AVS1 原始
单图像 AU，并添加 CAVS M2M 映射与 `cavs_sequence` 过滤器。原先复用
`dump_extra=freq=all` 会在新 B0 后重新注入旧 extradata，使后续 P 图尺寸
回退；新候选保留最新 in-band 序列，处理 NEW_EXTRADATA，并在 flush 后
重发最近序列。真实库对象的 ASan/UBSan 检查通过原始 AU/属性保留、
序列变化、失败事务、QBUF 重试/回压和 STOP。新旧导出头文件分别启用/禁用
新增包装器，原有 H.264/MPEG-4 不变；补丁从未修改的固定源应用并核对。
候选未提交上游，AVS1 未获正式分配，生产 FFmpeg 未改变；真实媒体互操作、
固件内容、DMA/参考寿命与恢复仍不能由这些对象检查证明。跨序列 seek
须由调用者提供适用的 B0 或 NEW_EXTRADATA。

真实媒体随后使用同一固定版的未修改 demux/decoder API 独立复核。5/7 图
裸流的过滤输出保持原字节及完整像素；60 图 `bunny.mp4` 实为裸 AVS。
该流经标准 MPEG-TS 封装、真实解复用和过滤往返后 ES 逐字节相同，60 个
包的 PTS/DTS/duration 与 60 幅 Y/U/V、帧时间字段按有理数换算均一致。
裸流时间是软件产生的时钟，不能当原始容器时间线；未覆盖真实 MP4
extradata 或跨序列随机访问。独立 API 未出现 sanitizer 诊断，但保留解码器
的普通 `no frame decoded` 日志。原 CLI 的统计路径 NOPTS 整数溢出和
前端生成时间线差异另行保留：裸流的 `AVFMT_NOTIMESTAMPS` 会触发
`TS_UNRELIABLE` 并清除生成时间戳，TS 不走该路径，CLI framehash 的
时间线因而不能直接对照；这不改写上述真实 API 的结果。

CLI 统计溢出另有独立 guard 候选，跳过 `AV_NOPTS_VALUE` 的减法。实际
`ffmpeg.o` 重编及链接后，裸流/TS 各 60 图与原 CLI 的完整 framehash/PTS
一致，严格 UBSan 检查无诊断。本轮原版也未触发；此前同一原 CLI 的三份
溢出日志保留，故障按非确定性记录。该研究补丁未进入生产或提交上游。

RealVideo 的实际配置函数对 max_rpr=0..7 完成布局检查；最大表经四个 u16
倒序后，最后必要尺寸字位于 backing 的 u16[11]，至少需要 24 字节。
固定 `LMEM_DMA_COUNT=10` 的单位仍未确定：若单位为 16 bit，会漏掉末字；
若为 32 bit，会超出旧 24 字节数组。候选 4 KiB backing 只解决源范围，
不证明目的 LMEM 覆盖或传输端序，未猜改 COUNT。选定微码的内部 `.RMF`
插入与基准尺寸算术按原字节核对，不能推导实际 FIFO/显示完成；既有 OEM
直接提交 demux 包的结论保留。workspace、尾帧及 RV9/RV10 范围继续开放。

自然早期 WMV3 B/BI 又核对五个此前未筛入的 MOV 来源，均为 RTM/B=0；
两个未决 ASF 完整下载后官方工具仍拒绝，不能提供完整参考或证明样片不存在。
未改序列标志、未提交下载媒体，#37 的自然样片与内容/生命周期门槛保留。

## 12-14 共享输出时间线与旧格式主机增量

OpenList fork `0eeefe1` 的共享路径修复源于完整 12 图软件反例，PTS 跨度
翻倍仍被只计数的校验
接受，两个输出的全部像素相同。修复按已准入源帧率与 framehash 时间基进行
精确有理数比较，保留常量时间偏移和一 tick 舍入容差；重复、倒退、漂移、
缺失时间戳或时间基均报错。报错仍排空管道并完成进程组清理，不在 READY
后回退。官方 FFmpeg 的完整正确/错误时钟 HLS 回归、分数帧率及 int64
边界、转码子系统全套与定向 race 检查通过，已推送 fork；生产 FFmpeg
未修改。这是应用输出校验，不能证明硬件吞吐或
播放验收，#7/#14/#32 的原门槛保留。

自然 MPEG-PS `cavs.mpg` 的完整原件为 2,048,000 字节，SHA-256
`e87983a123d63aeafdc408f330ad502476a5defd7e35f909b782f57546422b34`。
同一固定原版 FFmpeg 启用官方 `extract_extradata` 后得到 46 字节配置，
真实首包的抽取/恢复、全部 171 包的字节与属性、重组 ES 和 BSF EOF
通过；此前零 extradata 来自最小构建未启用该过滤器。原 PS 与过滤后 TS
均在包 170、PTS/DTS 628200 严格解码失败，不能作为全片内容验收。
独立 PES 拼接与完整 ES 相同；仅增加日志的实际 decoder 定位到有效输入
位结束之后。单独的前 170 包能交付 170 图并达到软件 EOF，前 169 图
全平面与原失败输出相同；这是有界前缀，未修改生产尾包或补造结束码。

固定 RV8/RV9 相同指令分支给出工作区地址表达式
`base + 0x00f00000 + 32 * (prior_row_term + column)`。选定非溢出算术
与原微码逐字核对通过，实际状态范围、传输长度与其他 DMA 路径仍未知；
16 MiB 候选不能仅依据画布缩减。已核对的固定厂商源码、寄存器及独立
反汇编资料仍未定义 `LMEM_DMA_COUNT=10` 的单位，未猜改参数。
本轮没有设备操作，#18/#27 的完整硬件协议、内容与恢复继续开放。

### 12-14 共享链源音频保留

OpenList fork `4687c95` 修复了另一组真实软件反例，AAC 源的 24 图完整像素和相对 PTS
正确，但 producer 丢失音频后，可选 `0:a:0?` 映射仍让任务成功。共享
consumer 现在按源探测选择映射：源有音频时要求 `0:a:0`，源无音频时
不映射音频。缺少已准入音频在 READY 后报错，不能软件回退；管道排空与
进程组清理保持原流程。官方 FFmpeg 的完整 AV、缺音频、静音源和意外
音频四组回归通过，原视频内容和时间线检查保留；独立审查、转码子系统
全套、定向 race 与 vet 通过，已推送 fork。

此修复只约束音频存在性，不能证明完整 PCM、音频尾部或 A/V 时间线。
生产 FFmpeg 未修改，#7 的 1800 图、1.3×、持续 CMA 与设备播放条件
仍开放。本轮另核对 H.264 `LMEM[0x79]` 到 header bit8/raw bit9 的
状态路径，未取得第二场像素完成规则，未放宽 #36 单场门槛。

### 12-14 完整音频内容与源音画同步

完整主机基准包含 60 秒/1800 图及全部 48 kHz 双声道 PCM，另覆盖原音频
偏移、44.1 kHz 单声道转换、30000/1001 视频与音频原本较短/较长的情况。
旧共享 producer 转发 AAC 时，实际 GStreamer 1.28.10 的
`qtdemux/aacparse/mpegtsmux` 路径缺少原 MP4 的解码预热信息，首 1024
样本与直接输入不同；已有流存在性/视频节奏检查也接受 300 ms 音频平移
和约 704 ms 截尾。

OpenList fork `a6a397c` 的新链路由共享 TS 提供视频，官方 FFmpeg 直接从原 MP4 读取音频，保留
SkipSamples/edit 信息；按原容器起点与视频起点补偿输入偏移，保留音频
领先或延后关系。一次音频编码经 tee 同时写 HLS 和 framehash，核对原源
样本数、48 kHz AAC 节奏、相对起点与完整尾部。源文件在探测前后及消费
前后核对 SHA-256；旧 helper 缺少版本 2 音频清单时在 consumer 启动前
回退。READY 后时间线、源身份、输出或清理错误不得回退。

八组新链路的完整 HLS PCM 与同设置普通路径逐字节相同，包括 60 秒主流
2,881,536 个双声道样本帧；producer 音频平移/截尾不再影响直接源音频。
音频先于视频 200 ms 的独立反例已修正输入起点并通过；编码包平移、漂移、
间断、缺尾、缺清单、源变化和 HLS 发布失败有针对性检查。

新增主机入口 `scripts/verify-audio-sync.py` 解码完整源与 HLS，比较每个
样本、半秒内容窗口、原音画关系和最终标记，核对播放列表及全部片段身份。
完整 60 秒与 44.1 kHz 转换通过；旧 300 ms 平移和截尾输出被拒绝。
AAC 编码延迟、尾部帧填充与真实内容分别记录，不用独立归零音视频或
剪掉原样本制造同步。该有界合同使用 AAC LC 的 1024 样本帧，未验证
模式在共享准入前回退；完整硬件 producer、WanOS 播放与 #7 性能条件
尚未由主机音频结果证明。

## v0.6.43 正式发行包与热部署

标签源 `4a7629b78652dd123391a79f990f87e07712d7c9`；main CI
`49247876770` 与 tag Release `49254592770` 全通过。444 项主机回归与
后续 C、sanitizer、脚本、文档检查通过，原配置 ARM 构建与打包通过。
外层来源/清单、74 项运行载荷、502 项源码清单和 481 个提交文件核对
通过；运行和源码归档分别与同源 main 资产逐字节相同。运行归档 SHA-256
为 `c7ff8d7cfdeba31b2c2ad8d9045889fa1d7d13aa04dad10926f2eafa8a5534b4`；
源码归档为
`6074de9f9f94d5e11c55012a3e363faaf1d4119b50e28da5688a7ef83094cdab`。
生产 FFmpeg 仍为未修改的 upstream 7.0.2。

OneCloud S805、原 Linux 5.15.79-meson/64 MiB CMA、默认 NEON 上，
以同一 320×240/30 fps/12 图 H.264 输入验证实际标签二进制。输入 SHA-256
为 `52c7fd1a0cfffb69c9e8630d5ba4dbe2cb95b6333658dec37603b8805bd1a27f`。
首次切换和正式安装后均独立核对硬解完整 YUV/PTS 与软件参考逐字节相同。
1 Mbps、GOP 6 的原始 MPEG-TS 硬转码各 12/12，相对 PTS 为 0…11/30，
IDR 为 0/6；最低逐帧 Y/U/V PSNR 均为 44.73/43.62/42.71 dB。
两阶段各自的解码/编码 trace 无 MMC 错误或事件丢失；主机 copy 重封装
MP4 后的完整内容与原 TS 相同。未运行长片压力或完整共享链。

实际 decoder/encoder/GE2D/runtime 模块 SHA-256 分别为：

- `f3471994a1896516f84f3f3e3bc9fca3e8ecf07501ed3b0c52bb27326aa6a128`
- `7b6a8370946ba03256822134713cf0cc506cb192e2d586c0f3512585e550f253`
- `bb825d3e6296eff83fb1aee8662aca62d3e64c5b242100e58a15abfcc9b3f82d`
- `2574654bf22b5f296c566246b98e573ac1ba0b05e85562519b63646228904f54`

切换前完整旧包、固件与 autoload state 已取回主机并在工作区外校验归档。
独立恢复计时器在卸载前建立，首次内容通过后实际回退 v0.6.42，完成两轮
完整健康，再安装新版并复验内容、两轮最终健康。10:45:34 UTC 接受常驻
部署；旧 v0.6.42 整包保留，两个恢复计时器停止，四个 trace 实例移除。
包、模块 build ID/cookie、原启动文件/固件/state、帧池与 consumer 引用
归零、根目录 RW/ext4 错误 0、五服务、原在役容器 ID 集合和三 HTTP
均通过。四轮 containerd 全文件缓存/O_DIRECT 读取匹配官方 SHA-256
`91d408a9957fd2b7f4ae7ba36749e6e651f58e53ba08e765714f2683167421f6`。
部署来源与验收范围已持久记录。

OpenList 在役容器保持 v4.2.10-5。fork `a6a397c` 镜像与配套源码、ARM
worker、官方 FFmpeg/ffprobe 和五个运行工具已通过主机 CI/字节核验。
完整音频软件链的 60 秒/1800 图及八组矩阵通过；这次默认 NEON 热部署
不证明完整硬件共享音频、持续 CMA、1080p 1.3× 或独立启动失败恢复。
SDHC 新内核仍未试启动，`/boot` 与 CMA 配置未改。
原件已在工作区外本地 SHA-256 归档，没有永久公开硬件附件。
[标签源码](https://github.com/YoungSx/onecloud-meson8b-vcodec/tree/v0.6.43)

## 12-28 GE2D 共享模式默认上线准备

按用户要求推进 GE2D 上线：把运行包开机模式做成可审计的
`config/autoload-mode`，新包默认 `shared`，旧包缺省为 `neon`。`shared`
模式由 `runtime-device.py` 校验包清单、共享 Overlay 和 GE2D 模块，按
runtime→GE2D→decoder→encoder 顺序加载，decoder 带
`capture_ge2d=1 capture_contiguous=1 capture_buffers=5`，encoder 带
`input_buffers=2`；GE2D 模块新增只读 `autoload_cookie`，卸载/重试仍按
cookie 归属，混入其他模块时拒绝。`restore-autoload` 按模式核对四个
模块、三个设备节点、帧池归零和上述参数，失败保留独立重试。`load --neon`
可在共享包上做有界 NEON 对照。

有界实机验证（OneCloud S805、已部署 Linux 5.15.79-meson、64 MiB CMA、
v0.6.44 生产包为基线）：

- 候选模块 `meson8b-ge2d.ko` SHA-256
  `68096379c1e065b40b29eb06a7d8af3557d8895109bdef7bdd6ac123ca89f9d8`
  （含 `autoload_cookie` 和已验证的 32 位字复制）；候选加载器
  `runtime-device.py` SHA-256
  `8fac5881cdd7ef5f96f817aecf24083317ff0db599801d834f04494c44529cc9`。
- 用真实加载器加载候选包后，GE2D/decoder/encoder 三个节点和四个模块
  齐全，参数为 `capture_ge2d=Y`、`capture_contiguous=Y`、
  `capture_buffers=5`、`input_buffers=2`；错误 cookie 的卸载被拒绝，
  正确 cookie 按 encoder→decoder→GE2D→runtime 全部卸载，随后
  `restore-autoload` 恢复 v0.6.44 默认 NEON（`capture_ge2d=N`、
  `pool_bytes=0`）。试验前均建立独立恢复计时器。
- OpenList 共享运行时：v0.6.44 运行包脚本与 OpenList 镜像
  `openlist-onecloud:v0.0.0-ci.23c9a232a2bc` 在隔离只读容器中通过
  `test-onecloud-shared-runtime.sh`（Python 3.14、官方 FFmpeg 8.1.3、
  SDK 插件与协议 3 启动器）。设备安装了从本仓库 `GST_BUILD_STREAM=1`
  产物复制并逐文件校验的 `/opt/meson8b-gst-sdk`（69 项清单，SHA256SUMS
  全通过）；试装目录里另有一个来源/契约不清的 SDK，未采用。
- 同一容器以 root 映射三个 video 节点和只读 SDK，直接运行
  `shared-transcode.py --stream-ts` 完成 1080p/4 Mbps/GOP60 的 60 帧：
  `MESON8B_SHARED_READY frames=60`，输出 H.264 1920×1080、60 包、
  PTS 单调、跨度 1.967 s；主机独立软解最低 Y/U/V PSNR
  35.73/43.01/36.96 dB，与已有 GE2D 有界验收一致，音画起止偏差未超
  系列门槛。该 TS 测试不含音频（`--stream-ts` 由官方 FFmpeg 另取源
  音轨），完整音频链仍以 OpenList 实链为条件。
- 容器权限边界：以镜像默认 `--user 1001` 映射设备时 `/dev/video2`
  返回 EACCES；OpenList compose 本身以 root 运行，本次按相同边界改成
  root 后通过。文档已写明不得用 1001 用户挂载设备。

- 同一共享配置的 1800 帧 1080p 容器长测：`full-source.mp4`（60.000 s，
  H.264 High/AAC 48 kHz）经 `shared-transcode.py --stream-ts` 输出 1800 包，
  PTS 单调、跨度 59.967 s；主机软解最低 Y/U/V PSNR
  35.11/43.01/36.92 dB。容器内墙钟 71.352 s（含拉容器和在本机同时
  运行的 CMA 采样；不是应用同口径 1.3× 计时）。解码计数
  `convert_ns=17.300 s`、`ge2d_frames=ge2d_direct_frames=1800`、
  `capture_copy_ns=0`；编码直读 1800、`wait_ns=34.293 s`、
  `idle_ns=23.506 s`。CMA 200 ms 采样最低 `CmaFree=0`。
- 该长测暴露两个明确门槛：共享模式下编码 `idle_ns` 明显高于独立
  shared 试验（每帧约 13 ms 对比 4 ms），且 64 MiB CMA 在五缓冲连续
  CAPTURE 链上最低余量仍为 0；因此不能凭 1800 帧内容通过就宣布生产
  shared 默认可接受，需先解释排队来源并完成持续余量/正式包验收。

- OpenList 真实 API 链：用 OpenList fork `feat/transcode-v4l2m2m` 的
  本地源码定位到共享准入此前依赖的 `ffprobe` 探测被移除（`23c9a23`），
  导致 `/api/fs/transcode/play` 调度时 `Probe` 为空、共享 producer 永远不会
  被选中。修复将本地源探测限定在显式 `OPENLIST_MESON8B_SHARED=true` 且
  `transcode_run_mode=local` 时进行，远程/普通会话继续不探测；同时给
  shared producer 增加 pixel-format 必须已知的准入守卫。修复提交
  `b86e09cd29b4da169813768846b17397486307c8`，CI 镜像
  `openlist-onecloud:v0.0.0-ci.b86e09cd29b4`（镜像 ID
  `sha256:c41155812dea843e6fe918e1452942627ea22663c540da61bb384b1d4a8d0208`，
  前端 `1b8dac5149587d3b993e9312c99a915f5a3c1ae1`）构建和全部主机单元
  测试通过。
- 用该镜像在设备上运行真实 `/api/fs/transcode/play`、HLS playlist、切片
  下载全链：`full-source.mp4` 60.000 s 输入，输出 10 个 6 s 分段、1800 帧
  H.264 1920×1080 和 AAC 48 kHz 双声道（总时长 60.032 s）。主机独立
  软解最低 Y/U/V PSNR 35.11/43.01/36.92 dB；`verify-audio-sync.py` 完整
  PCM 验收通过：源样本 2,880,512、输出样本 2,881,536、未解释尾部 0、
  音画时钟误差 0.0 s、最低窗口相关 0.98。设备侧计数
  `ge2d_frames=ge2d_direct_frames=1800`（GE2D 直通），`converted_frames=1800`；
  容器内墙钟约 59.8 s，包括 API/分段拉取，不是同口径 1.3× 计时。
- API 链此前失败原因已定位：旧镜像 `23c9a232a2bc` 的
  `/api/fs/transcode/play` 在没有 probe 时调度的普通 FFmpeg 路径，且
  共享配置下普通硬解被关闭，因此 API 接口返回过普通 FFmpeg 失败/慢路径；
  上述 `b86e09cd29b4` 才使共享 producer 真正被选中。
- 8 MiB 预留有界复验：同一 OpenList API HLS 1800 帧链同时持有
  `cma-reserve` 的 8,388,608 字节 DRM CMA 分配，输出 10 个分段、1800/1800
  GE2D 直读直写、墙钟 57.875 s；解码 `convert_ns=14.725 s`、编码
  `wait_ns=32.482 s`、`idle_ns=10.610 s`。CMA 200 ms 采样 370 次，1 次
  采样到 0，P10/P50/P90 为 16/256/4512 kB，预留释放标记和独立恢复
  `restore-autoload` 均通过。该轮说明 8 MiB 预留可在该内容/时长下同时
  持有，但仍有瞬时 0 采样，持续余量和不同内容/码流下的 CMA 安全余量
  仍未闭环。
- 仍开放：持续 CMA 余量（1800 帧容器采样 321 次，7 次为 0，P10/P50/P90
  为 48/384/4780 kB）、shared 模式下编码 `idle_ns` 排队来源、OpenList
  生产 compose 的只读运行包/SDK 挂载和 `OPENLIST_MESON8B_SHARED=true`
  切换（本轮试验容器已映射三视频节点、root 运行并验证 API，但生产
  compose 尚未修改），以及正式 `v0.6.45` 默认 `shared` 发版/热部署和回退。
  当前生产仍是 v0.6.44 默认 NEON；本记录完成的是候选模式、加载器、API
  共享链与 1800 帧内容/音频验收，不是生产默认启用。

[#7](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/7)

## v0.6.44 正式发行包与热部署

标签源 `dd31d364542c2118c9830d9a3aad32ec6e4de5d0`；main CI
`52087127595` 与 tag Release `52091322166` 全通过，原配置 ARM 构建、
打包和标签草稿生成通过。运行归档 SHA-256 为
`3661a3ecd60104d563e18dd071238479258fe14e544b3c3a4515741b47cacd75`；
源码归档为
`bca4417e0b5fd064f34c2a2286020d5a464518d26dd8599dbb0ece2833a5d7dd`；
外层与包内清单、来源 JSON 和源码提交核对通过。生产 FFmpeg 仍为未修改
的 upstream 7.0.2。

OneCloud S805、已部署 Linux 5.15.79-meson/64 MiB CMA、默认 NEON 上，
以同一 320×240/30 fps/12 图 H.264 输入验证实际标签二进制。输入 SHA-256
为 `52c7fd1a0cfffb69c9e8630d5ba4dbe2cb95b6333658dec37603b8805bd1a27f`。
首次切换和正式安装后均独立核对硬解完整 YUV/PTS 与软件参考逐字节相同
（仅 `#software` 字段不同）；1 Mbps、GOP 6 原始 MPEG-TS 硬转码各 12/12，
H.264 320×240，最低逐帧 Y/U/V PSNR 均为 44.73/43.62/42.71 dB。
两阶段各自解码/编码 trace 无 MMC 错误或事件丢失。不同次运行的编码 TS
字节受码率控制窗口计时影响略有差异，逐帧解码与最低 PSNR 一致。

实际 decoder/encoder/GE2D/runtime 模块 SHA-256 分别为：

- `700f4e96a4a20e8b33b625d525826bb4af2fae1b22a683a422e01b9004032bd3`
- `4fcc17b0c29323301328bda1cee3cb63cfc7299c620510150260e0679cf5655d`
- `09446ded3a8cf8f4b5f1c502112847024086c0e294427e024c8c37f8561a6451`
- `2574654bf22b5f296c566246b98e573ac1ba0b05e85562519b63646228904f54`

切换前完整 v0.6.43 旧包、固件状态、autoload state、systemd unit 和
启动/业务基线已取回主机并校验归档（`baseline-snapshot.tar.gz` SHA-256
`9691a02c8177dd45077c595dd48e436f89d25d34fc5b4bfba32fd4d7290243e3`）。
两个基线健康检查通过后，使用独立恢复计时器切换到 v0.6.44；内容通过后
实际回退 v0.6.43，完成两轮回退后健康检查，再安装 v0.6.44 并完成两轮
最终健康。11:57:49 UTC 接受常驻部署，恢复计时器停止。旧 v0.6.43 整包
保留在 `/opt/meson8b-vcodec/rollback-v0.6.43-from-v0.6.44`。

包、模块 build ID/cookie、原启动文件/固件/state、帧池与引用归零、根目录
RW/ext4 错误 0、五服务、HTTP 5245/8800 以及包含 `containerd` 在内多轮
全文件缓存/O_DIRECT 读取匹配官方 SHA-256
`91d408a9957fd2b7f4ae7ba36749e6e651f58e53ba08e765714f2683167421f6`
均通过。OpenList 容器未变；部署窗口内 arcane-agent 容器被外部镜像
更新重建（`getarcaneapp/agent:next`，12:00:49 UTC），本次部署未操作 Docker。
替换后的最终审计（12:18:02 UTC）与接受后健康补检（12:27:28 UTC）
均通过。部署来源与验收范围已持久记录；默认 NEON、GE2D 未加载，
内核、`/boot` 与 CMA 配置未改。

这次默认 NEON 热部署不证明完整硬件共享音频、持续 CMA、1080p 1.3×
或独立启动失败恢复。原件与部署日志保存在忽略目录，发行资产已随
正式发布保留。
[标签源码](https://github.com/YoungSx/onecloud-meson8b-vcodec/tree/v0.6.44)

## v0.6.46 GE2D 自动模式正式部署

标签源 `605bdf34a271309915c816bb844bd038494ffd47`；main CI
`52315463895` 与 tag Release `52319204978` 全通过。标签运行包 SHA-256
`f963e7633103b9725e070e56182832c8a8bd0724a1ddeaa94dd9a9a33ade5d8a`，
与 main 资产逐字节一致。454 项 Python 回归、C sanitizer、文档检查、
完整 ARM 构建、源码树/外部模块和 additive 补丁一致性通过。

默认 `auto` 加载 GE2D 供应者，但仅在共享 producer 显式设置
`V4L2_CID_USER_BASE + 0x2002` 后切换该 decoder 会话。切换发生于缓冲
分配前，并同步两个队列的 allocator 和双向 DMA；共享 CAPTURE 固定五槽，
严格直接编码输入固定两槽。普通 FFmpeg 会话保留 NEON、vmalloc CAPTURE
与原编码队列。全局固定共享模式不作为生产默认，v0.6.45 仅保留候选标签。

实际发行模块 SHA-256：

| 模块 | SHA-256 |
| --- | --- |
| decoder | `0774e53c9d9077c3e9a6d421cb9ef9dbcb3e5206ca4b865847acf1033298df51` |
| encoder | `de72d12de983756092f3d97fcfb3be9be1e5dd58be718fe57a190f9f127ab65c` |
| GE2D | `68096379c1e065b40b29eb06a7d8af3557d8895109bdef7bdd6ac123ca89f9d8` |
| runtime | `2574654bf22b5f296c566246b98e573ac1ba0b05e85562519b63646228904f54` |

设备为 S805/Linux 5.15.79-meson、原 64 MiB CMA，启动内核沿用 12-26
SDHC 修复版，本次未改内核或 `/boot`。OpenList 后端
`df0496b61d7d60cc388196371ed3445df54ddaea` 区分共享可用性与全局共享
激活，普通 FFmpeg 保留回退；此前 `3c22535` 在首个封闭 `.ts` 出现后
即可发布 HLS，`.ts.tmp` 不作为完成分段。前端源
`1b8dac5149587d3b993e9312c99a915f5a3c1ae1`。Go 1.27.3/ARMv7 主机构建的
本地增量镜像以已核验的生产镜像为基础，继承相同官方 FFmpeg 8.1.3 和库，
不是 CI 镜像资产；后端二进制 SHA-256
`debabe8e816acce7d13f63329f907eae657d5e2f466d94284ce7ed90ad08a561`。

真实生产容器 API 以固定 1080p/30 fps、60 秒 H.264/AAC MP4 为输入，
完整源 SHA-256
`043f505ef7ef3d03a57707d410c5be664ceb5418e8c86a03a8f76dcb3c2e2503`，
输出 4 Mbps 目标、GOP 60、2 秒 HLS 分段，共 1800 帧/30 段。试运行
墙钟 51.57 s（1.163×），GE2D 转换 13.091 s、编码等待 31.084 s、编码
空闲 10.053 s。直写/直读各 1800，驱动 CPU 帧复制为零；全程持有
8 MiB DRM DMA 预留。所有 API 下载分段的 SHA-256 与缓存硬链接一致，
传回主机后重新核对，再用独立软件完整解码，逐帧三平面 PSNR 最低
35.11/43.01/36.92 dB。音频完整 PCM 相关性 0.9999947、SNR 49.73 dB，
尾部保留，音画起止偏差 -21.33/+10.67 ms，内容时钟误差 0，PTS 连续。

实际回退 v0.6.44 并恢复原应用镜像/compose，两轮基线健康后再安装新版。
正式安装后重复生产 API 60/1800 帧与持续预留，完整内容复验通过。
1800 帧墙钟 61.87 s（0.970×），转换 16.992 s、编码等待 34.933 s、
编码空闲 12.385 s，吞吐仍有波动，不作为稳定实时或 1.3× 通过。官方
FFmpeg 8.1.3 的普通 MKV/TS 硬解与 MP4 硬转码各 12/12，通过内容与
相对 PTS，普通解码未增加 GE2D 帧数。最终两轮健康覆盖包/加载模块
build ID/cookie、受保护启动文件/固件/state、其他服务/容器身份、HTTP
5245/8800、帧池/消费者归零、根目录 RW/ext4 错误 0，以及 containerd
全文件缓存/O_DIRECT 核对。接受后停止恢复计时器，保留 v0.6.44 整包回退
并持久记录部署身份，接受时间为 12-28 16:32:52 UTC；生产备份已在设备外
校验，原件按仓库规则独立归档。

本次关闭当前 H.264 生产共享链的完整音视频与有界持续 8 MiB 预留条件。
1.3×（60 秒媒体需 ≤46.15 s）、HEVC 高参考/任意并发、长期稳定性和
独立启动失败恢复仍开放。较早独立 1800 帧试验记录 41 次 MMC 重试，
正式验收窗口的 trace 记录 102 次 MMC 错误完成，全部 `bytes_xfered=0`，
跟踪丢失/overrun 为零。最终文件/业务检查通过；错误完成修复不消除 MMC
重试，也不据此关闭 #34 或宣称长期可靠性已通过。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.46)

## v0.6.47 共享视频启动探测与计时修复

发行源 `536e41d721a45a703e3e77868d30acbc4d1e018b`；main CI
`52349489487`、tag Release `52353588130` 全通过，运行归档逐字节一致。
运行包 SHA-256 为 `f10cb4a571bd34819182d3c268868298bfe6405e27385d8933ff961e0dd9b6d5`。454 项 Python 回归、C sanitizer、
文档检查、完整 ARM 构建、源码树/外部模块和 additive 补丁一致性通过。

encoder 在向 M2M 交还任务前完成工作/空闲计时，防止下一任务读取旧结束
时间。真实函数回归在旧实现触发失败，修复后通过；编码参数和 DMA 路径不变。
配套 OpenList `3bb56a11795394851c7c0aa0786c08191c6d2429` 将已准入视频
MPEG-TS 的探测限制为 100 ms/128 KiB，并使用已验证的帧时钟；原始 AAC
输入和普通 FFmpeg 路径不变。主机只送入 18/48 帧并保持管道打开时，旧探测
等待 EOF，新实现约 61 ms 发布封闭分段；完整 48 帧全平面内容和相对 PTS
与源一致。这是主机短流复现，不是实机首段时延。

实际发行模块 SHA-256：

| 模块 | SHA-256 |
| --- | --- |
| decoder | `0774e53c9d9077c3e9a6d421cb9ef9dbcb3e5206ca4b865847acf1033298df51` |
| encoder | `0775be49d61562b255b62aa1771722a8d17eb570ba223a71f6c1a105400aa690` |
| GE2D | `68096379c1e065b40b29eb06a7d8af3557d8895109bdef7bdd6ac123ca89f9d8` |
| runtime | `2574654bf22b5f296c566246b98e573ac1ba0b05e85562519b63646228904f54` |

设备为 S805/Linux 5.15.79-meson、原 64 MiB CMA，本次未改启动内核、
`/boot` 或时钟。固定 60 秒/1800 帧 1080p H.264/AAC 输入，目标 4 Mbps、
GOP 60、2 秒 HLS，源 SHA-256
`043f505ef7ef3d03a57707d410c5be664ceb5418e8c86a03a8f76dcb3c2e2503`。
同窗口 v0.6.46 API 为 53.41 s，新组合试运行 51.75 s、正式安装 48.80 s
（1.229×）。硬件等待、转换与系统负载也有变化，不认定稳定吞吐收益。
正式安装的转换 13.048 s、编码等待 31.056 s、空闲 8.788 s；计数有重叠，
不相加作为墙钟时间。五槽 CAPTURE、两槽严格编码输入和单幅中间队列保留。
加深队列未显示稳定收益，四槽候选在 GStreamer 首帧处理失败，未进入发行。

试运行和正式安装各完成 API 60/1800 帧；30 段全部下载、核对 SHA-256 后
在主机独立软解。1800 帧最低 Y/U/V PSNR 35.11/43.01/36.92 dB，完整 PCM
相关性 0.9999947、SNR 49.73 dB，尾部保留，内容时钟误差 0，音画起止
偏差 -21.33/+10.67 ms，PTS 连续。两次长片全程持有 8 MiB DRM DMA
预留，GE2D 直写与编码直读各 1800 次，CPU 帧复制为零，作业状态 finished。
正式安装首段取回约 10.92 s，当时编码 111/1800 帧，证实生产者尚未结束；
VOD 的 ENDLIST 标记不单独作为生产完成证据。官方 FFmpeg 8.1.3 普通
MKV/TS 硬解与 H.264 硬转码各 12/12，HEVC 短片 10/10；解码全平面与
相对 PTS 一致，转码最低 Y/U/V PSNR 44.73/43.62/42.71 dB。

配套前端为 `1b8dac5149587d3b993e9312c99a915f5a3c1ae1`，设备使用主机构建
的本地增量镜像，继承相同官方 FFmpeg 和库，不是 CI 下载镜像。实际镜像 ID
`sha256:a39443cde41741458ccbb1727ced6433b6d73272e8e5337b271c76a6ad1a9d68`，
后端二进制 SHA-256
`667c74cdc9994f5cf8567f0b34bad2a282006f383f8409efdfa2c4eb2b630619`；
OpenList 源回归与镜像 CI `52347098561`/`52347098575` 全通过。

实际回退 v0.6.46 并恢复原应用后完成两轮基线健康，再安装同提交 CI 包，
标签归档/模块一致性核对后，于 2026-12-28 18:22:30 UTC 接受部署。两轮最终健康及
接受后核对覆盖包/加载模块 build ID/cookie、原启动文件/固件/state、其他
服务和容器身份、HTTP 5245/8800、帧池/消费者归零、根目录 RW/ext4 错误 0、
containerd 全文件缓存/O_DIRECT 一致。正式验收窗口记录 11 次 MMC 错误完成，
全部 bytes_xfered=0，trace 无丢失；不关闭 #34。恢复计时器已停止，v0.6.46
整包回退保留，生产备份和原件已设备外校验归档。

1.3×（≤46.15 s）、HEVC 更广持续余量、任意并发、长稳和独立启动失败
恢复仍开放，#7 保持 open。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.47)

## v0.6.48 编码等待追踪与供帧准入

发行源 `0130c6da8d81eca2cd3c7c54098101a9d5e66059`；main CI `52378523707`
和 tag Release `52383107642` 全通过。460 项 Python 回归、C sanitizer、
文档检查、完整 ARM 双构建与补丁一致性通过。main/tag 运行和源码归档分别
逐字节一致，运行包 SHA-256
`ecda5413fc09ec9fe20f96370bc819ec8d19378c0e5ad09e7283ce697a60cd95`，源码包
`3d84f4c34e458e31c218a7519797103b2e0242085eb3d60c3a60fc7594fbbb1a`。

实际模块 SHA-256：

| 模块 | SHA-256 |
| --- | --- |
| decoder | `0774e53c9d9077c3e9a6d421cb9ef9dbcb3e5206ca4b865847acf1033298df51` |
| encoder | `c003f2e72269ebea9f3964059bd606b0ccdccb91b170a747717d8cf65fdcafd0` |
| GE2D | `68096379c1e065b40b29eb06a7d8af3557d8895109bdef7bdd6ac123ca89f9d8` |
| runtime | `2574654bf22b5f296c566246b98e573ac1ba0b05e85562519b63646228904f54` |

追踪默认关闭，仅有界试验启用。基线 60 幅命令至 IRQ 平均 18.85 ms，
IRQ 至等待返回 0.14 ms，就绪 M2M 派发约 73 μs；最长 485 ms 间隙在等
CAPTURE。启动握手没有改善，未进入发行源码。离线分析器分开记录缓冲
供给/派发/worker，处理 FULL 微码 P 命令的 IDR_DONE 别名，拒绝丢失、
截断和未交还的任务；命令计数不替代完整图像或吞吐验收。

配套 OpenList `0bf799d30bf8e25b8cf06f8ab73eaadbd0b57ae3` 将完整独立 SHA
校验前置到 producer 启动前，以 inode/大小/mtime/ctime 绑定准入，结束后
再次完整校验。现有 Python/OpenSSL 读取已打开的 FD，保留取消、源变化和
失败拒绝。相同 18.5 MB 源的 Go 两次 1.138/1.045 s、原生两次 0.443/0.432 s，
摘要均为 `043f505ef7ef3d03a57707d410c5be664ceb5418e8c86a03a8f76dcb3c2e2503`。
零起点 MP4 音轨跳过重复 stream-info 探测；非零起点必须保留 FFmpeg 时间线
归一化。主机音频领先/非零起点的编码包及 PTS 对照、改写/替换文件、取消和
工作进程错误回归通过，OpenList 两项 CI `52386717077`/`52386717112` 全通过。

设备 S805/Linux 5.15.79-meson、原 64 MiB CMA，固定 1080p 60 秒/1800 帧
H.264/AAC 输入，4 Mbps、GOP 60、2 秒 HLS；五槽 CAPTURE、两槽严格输入
和单幅中间队列保留。最终试运行前七次交接就绪，旧第 5/6 幅约 0.8–1.2 s
等待消失；最大启动 CAPTURE 间隙约 261 ms，稳态仍有供帧空闲。

试运行及正式安装各 60/1800 帧、30 段，GE2D 直写/编码直读完整、CPU 帧
复制为零，两次长片全程持有 8 MiB DRM DMA 预留。全部分段取回并核对 SHA，
主机独立软件解码及全平面质量验证：1800 帧最低 Y/U/V PSNR
35.11/43.01/36.92 dB，PCM 相关性 0.9999947、SNR 49.73 dB，尾部完整，
内容时钟误差 0，音画起止偏差 -21.33/+10.67 ms。作业 finished，源身份与
消费者归零通过。试运行 50.72 s，正式 56.93 s（1.054×），编码等待
39.515 s、空闲 7.054 s、转换 21.322 s；窗口有波动，不声称稳定整链提速。
普通官方 FFmpeg MKV/TS 硬解各 12/12、H.264 硬转码 12/12、HEVC 短片
10/10；解码全平面/相对 PTS 一致，转码最低 Y/U/V PSNR 44.73/43.62/42.71 dB。

前端 `1b8dac5149587d3b993e9312c99a915f5a3c1ae1`，本地增量镜像 ID
`sha256:e7b64387b19ca2bcd0846ef61ba85a2e722ba2d4ba1351850f7fb1d39718e573`，
后端二进制 SHA-256
`b30c1d24ca63b563eb9a7e087666285945654e1bb762441544ab86d8e70c7917`；官方
FFmpeg 8.1.3/库未修改，实际验收的是此镜像，不是另一份 CI 镜像。

实际回退 v0.6.47 后两轮基线健康通过。正式安装前预检捕获 shellcrash 在
05:30 的正常外部重启（active、Result=success、NRestarts=0）；安装未执行，
重新制作并设备外校验基线后继续。于 2026-12-28 21:44:12 UTC 接受部署，
包/加载 build ID/cookie、原启动文件/固件/state、其他服务/容器、HTTP、
帧池/消费者、根目录 RW/ext4 错误 0 与 containerd 全文件缓存/O_DIRECT
核对通过。部署身份持久记录，恢复计时器停止，v0.6.47 整包回退保留。
本次未改 `/boot`、内核、CMA 或时钟。原件已在设备外校验归档，仅本机保留。
1.3×、HEVC 更广持续余量、任意并发、长稳、#34 与独立启动失败恢复仍开放。
[发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.48)

## 12-29 P 帧等待与稳态供帧追踪

诊断源 `9b7f31d1cfcb999eadc81640c1db9806763b1cb0` 在 v0.6.48 上增加默认
关闭的 `pool_capture_done`，位置为转换结束、元数据赋值后、CAPTURE 交还前。
不改变转换、DMA 所有权、码控或时钟。465 项 Python 回归、C sanitizer、
文档检查、完整 ARM 内核与外部/源码树模块、additive patch 一致性通过。
诊断 decoder SHA-256 为
`272c935d68995257eadead7a35c735f4d87f88b6f25d96d6494d0a767241496b`；
encoder/GE2D/runtime 与 v0.6.48 相同。

S805/Linux 5.15.79-meson、原 64 MiB CMA，固定 1080p30 H.264/AAC 输入
`043f505ef7ef3d03a57707d410c5be664ceb5418e8c86a03a8f76dcb3c2e2503`，
4 Mbps、GOP 60、2 秒 HLS，保留五槽共享 CAPTURE、两槽严格编码输入和
单幅原始帧队列。三组 API 均 finished，1800 幅/30 段、全程 8 MiB DMA
预留、GE2D 直写和编码直读 1800 次、CPU 原始帧复制零；联合事件和各 CPU
统计无丢失。默认跳过前 30 幅，以下为其余 1770 幅的时序拆分：

| 诊断管道 | API 墙钟 s | 稳态 P 命令至 IRQ ms/幅 | 交还至下一派发 s | CAPTURE 选择 s | 剩余转换 s | 完成至源入队 s | 后续编码 CAPTURE 等待 s | 派发 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 原管道 | 53.513 | 18.947 | 5.548 | 0.310 | 2.621 | 2.494 | 0.012 | 0.112 |
| encoder 后单幅压缩队列 | 55.054 | 20.173 | 5.788 | 0.158 | 1.126 | 2.132 | 2.207 | 0.165 |
| mux 后 64 KiB TS 字节队列 | 56.188 | 21.337 | 4.730 | 0.125 | 1.049 | 2.366 | 1.043 | 0.147 |

五项仅覆盖交还后尚未结束的阶段，合计为交还至下一派发，不把与前一幅编码
重叠的完整转换算成空闲。源与编码 CAPTURE 可同时未就绪，先划分源就绪前
的时间，再划分其后的 CAPTURE 等待；该表说明时序，不独立证明根因。
IDR 平均约 28 ms，P 等待随窗口波动。压缩队列增加 CAPTURE 持有/等待；
TS 队列减少部分供帧等待但没有形成可确认的端到端收益，两者均未进入生产
实现。不改变参考模式、质量阈值、去块滤波或固定安全时钟。

离线分析器增加 `--join-capture` 和启动帧排除，校验 minor/槽/CAPTURE
index/时间戳/连续 sequence、完整一一对应和阶段顺序。拒绝缺失、错误、
重开、多会话与重编码；编码事件无帧身份，因此调用者仍须确认原始链逐帧
保序和无丢弃。主机回归覆盖重叠时间去重、CAPTURE 背压、零时差、启动期
与无效链拒绝；入口见[验证说明](validation.md#编码硬件等待与稳态供帧)。

每轮临时模块/管道均已回退 v0.6.48，并通过两轮基线健康检查。一次缺少
compose 候选文件的激活失败已恢复原应用，后续将 compose 与工具检查前置
并在激活前安装清理 trap。原启动文件、固件、模块身份/cookie、其他服务/
容器、HTTP、帧池及消费者归零核对通过。本轮仅取回 trace/报告，未重新
独立解码全部媒体，故这些诊断结果不构成新发行二进制的内容验收或稳定
提速证明。原件按仓库规则在设备外校验归档，仅本机保留；生产仍为 v0.6.48，
1.3×、长稳、#34 与独立启动失败恢复仍开放。

## v0.6.49 直连供帧与启动预检优化

- **发行身份**：标签 [v0.6.49](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.49)，
  源 `f29d795e1e51e3b4b60a40cf1c5b40da19abd1b9`，main CI `52567375194` 与
  tag Release `52570784281` 全部通过；运行包与源码包与 main CI 产物逐字节
  一致（运行包 SHA-256
  `80f617ad2f7674a8652ed4b162830a84af6ad832900a61362d3deda7a95a2cec`，
  源码包 SHA-256
  `cf6d80ca4fee08bc60c9ed0a2ebfc5ffce431d59308da6446b70b7c1d81442ef`）。
- **变更范围**：移除 `meson8b-video-queue` 改为共享 CAPTURE 直连编码器；
  预检并行 `ffprobe`/首轮 SHA-256、去除中间重复哈希（`cma-budget.py` 默认
  不变）、时间与 AAC 清单改用精确整数交叉相乘、以仅作并发调度提示的 MP4
  `stsd` 标签重叠 CMA 预算扫描；分析器增加编码状态与转换争用拆分。本机
  `make test` 通过 **467/467** 与全部 C/NEON/文档检查。
- **实机验收与部署**（12-29 17:47:56 UTC 接受热部署，未改 `/boot`、内核、
  时钟、CMA 或 OpenList 镜像；原件按仓库规则在设备外校验归档）：
  - `trial` 试运行与正式在役的 60/1800 帧（30 段、8 MiB DMA 预留、零 CPU
    帧复制）均通过容器内官方 FFmpeg 8.1.3 独立解码核验（因原片色彩范围为
    `unknown`、输出为 `tv/bt709`，在 `psnr` 前对两路同时加不改像素的
    `setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709`
    避免 FFmpeg 8.1.3 隐式范围转换）：
    - 正式 60 帧：最低 Y/U/V PSNR `35.73/43.01/36.96 dB`，PCM SNR
      `38.93 dB`、相关系数 `0.999937`、时钟误差 `0.0 s`、尾部保留，
      API 墙钟 `6.517 s`（`endlist` `6.473 s`、`play` `0.593 s`）。
    - 正式 1800 帧：最低 Y/U/V PSNR `35.11/43.01/36.92 dB`，PCM SNR
      `49.73 dB`、相关系数 `0.999995`、时钟误差 `0.0 s`、尾部保留，
      API 墙钟 `48.758 s`（`endlist` `8.702 s`、`play` `0.662 s`）。
  - 普通 FFmpeg 路径（官方 8.1.3）：MKV/TS 硬解各 `12/12`、HEVC 短片
    `10/10` 平面与相对 PTS 全部精确一致；H.264 硬转码 `12/12` 最低 Y/U/V
    PSNR `44.73/43.62/42.71 dB`。
  - 已完成 `trial` 自动回退 `v0.6.48` 演练与两轮最终健康检查（包/模块
    `build-id`/`cookie`、`boot_id`、受保护文件、服务/容器、HTTP、帧池/
    消费者归零、根目录 RW 与 ext4 错误 0），恢复计时器已停止，保留
    `/opt/meson8b-vcodec/rollback-v0.6.48-from-v0.6.49-f29d795`。
  - 1.3×（≤46.15 s）、长稳、#34 与独立启动失败恢复仍开放。

## v0.6.50 H.264 解码输入元数据稀疏事务优化

- **发行身份**：标签 [v0.6.50](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.50)，
  源 `d86e3ce40d97f53e5bc4f5a64c9e21c9410e395f`，main CI `52585638337` 与
  tag Release `52590435451` 全部通过；运行包与源码包与 main CI 产物逐字节
  一致（运行包 SHA-256
  `c32a5731399702f4003d48c7578345b3118ba4acaf0cfb74f1b754c4a53ad68c`，
  源码包 SHA-256
  `640fc7f4884d7836a3cb93b09e8a6436b120c4d0289ae19e3889485257fce644`）。
- **变更范围**：[h264-order.h](../vdec/h264-order.h)、
  [h264-metadata.h](../vdec/h264-metadata.h)、
  [h264-input.h](../vdec/h264-input.h)、
  [h264-output.h](../vdec/h264-output.h) 与
  [codec_h264.c](../vdec/codec_h264.c) 消除 H.264 输入元数据整表拷贝与
  2048 槽全表线性扫描，并同步更新导出内核补丁
  `patches/0001-meson8b-runtime-codecs.patch`。本机 `make test` 通过
  **467/467** 与全部 C/NEON/文档检查。
- **实机验收与部署**（12-29 19:27:17 UTC 接受热部署，未改 `/boot`、内核、
  时钟、CMA 或 OpenList 镜像；原件按仓库规则在设备外校验归档）：
  - `trial` 试运行与正式在役的 60/1800 帧（30 段、8 MiB DMA 预留、零 CPU
    帧复制）均通过容器内官方 FFmpeg 8.1.3 独立解码核验（同 `v0.6.49`，
    `psnr` 前两路加不改像素的 `setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709`）：
    - 试运行 1800 帧：最低 Y/U/V PSNR `35.11/43.01/36.92 dB`，PCM SNR
      `49.73 dB`、相关系数 `0.999995`、时钟误差 `0.0 s`、尾部保留，
      API 墙钟 **`44.708 s`**（`endlist` `6.667 s`、`play` `0.606 s`）。
    - 正式 60 帧：最低 Y/U/V PSNR `35.73/43.01/36.96 dB`，PCM SNR
      `38.93 dB`、相关系数 `0.999937`、时钟误差 `0.0 s`、尾部保留，
      API 墙钟 `7.186 s`（`endlist` `7.129 s`、`play` `0.601 s`）。
    - 正式 1800 帧：最低 Y/U/V PSNR `35.11/43.01/36.92 dB`，PCM SNR
      `49.73 dB`、相关系数 `0.999995`、时钟误差 `0.0 s`、尾部保留，
      API 墙钟 `50.952 s`（`endlist` `11.771 s`、`play` `1.615 s`）。
  - 普通 FFmpeg 路径（官方 8.1.3）：MKV/TS 硬解各 `12/12`、HEVC 短片
    `10/10` 平面与相对 PTS 全部精确一致；H.264 硬转码 `12/12` 最低 Y/U/V
    PSNR `44.73/43.62/42.71 dB`。
  - 已完成 `trial` 自动回退 `v0.6.49` 演练与两轮最终健康检查（包/模块
    `build-id`/`cookie`、`boot_id`、受保护文件、服务/容器、HTTP、帧池/
    消费者归零、根目录 RW 与 ext4 错误 0），恢复计时器已停止，保留
    `/opt/meson8b-vcodec/rollback-v0.6.49-from-v0.6.50`。
  - 单次试运行低于 `46.15 s` 不代表稳定达标；持续 1.3×、长稳、#34 与独立
    启动失败恢复仍开放。

## v0.6.51 ESPARSER 与 H.264 输入锁范围拆短

- **发行身份**：标签 [v0.6.51](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.51)，
  源 `f1a5b4f9a47f7ac0fc3083425291a039c9438525`，main CI `52674858795` 与
  tag Release `52678434946` 全部通过；运行包与源码包与 main CI 产物逐字节
  一致（运行包 SHA-256
  `b612d70a5ed5dcfbbf4c6e43fb3eff5707550b0be9bd1713bd0663793d411236`，
  源码包 SHA-256
  `673c50fbc400b0375980a306e40c2073c50a729d250f4174428866ce840988d2`）。
- **变更范围**：[vdec.h](../vdec/vdec.h)、[vdec.c](../vdec/vdec.c)、
  [esparser.h](../vdec/esparser.h)、[esparser.c](../vdec/esparser.c)、
  [h264-input.h](../vdec/h264-input.h) 与 [h264-output.h](../vdec/h264-output.h)
  拆短 `sess->lock` 与 `input->lock` 临界区、消除同步发布冗余唤醒、并在
  `prepare_input_size()` 前预检 VIFIFO 空间，同步更新导出内核补丁
  `patches/0001-meson8b-runtime-codecs.patch`。本机 `make test` 通过
  **467/467** 与全部 C/NEON/文档检查。
- **实机验收与部署**（12-30 05:24:11 UTC 接受热部署，未改 `/boot`、内核、
  时钟、CMA 或 OpenList 镜像；原件按仓库规则在设备外校验归档）：
  - `trial` 试运行与正式在役的 60/1800 帧（30 段、8 MiB DMA 预留准入、零
    CPU 帧复制）均通过容器内官方 FFmpeg 8.1.3 独立核验（对已校验分片顺序
    拼接为 `joined.ts` 后执行单线程 `-an` `psnr` 与 `verify-audio-sync.py`，
    避免 FFmpeg 8.1.3 HLS 解复用器在 `filter_complex` 下触发 OOM；`psnr` 前两路
    仍加不改像素的 `setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709`）：
    - 试运行 1800 帧：最低 Y/U/V PSNR `35.11/43.01/36.92 dB`，PCM SNR
      `49.73 dB`、相关系数 `0.999995`、时钟误差 `0.0 s`、尾部保留，
      API 墙钟 **`44.539 s`**（`endlist` `6.606 s`、`play` `0.590 s`）。
    - 正式 60 帧：最低 Y/U/V PSNR `35.73/43.01/36.96 dB`，PCM SNR
      `38.93 dB`、相关系数 `0.999937`、时钟误差 `0.0 s`、尾部保留，
      API 墙钟 `7.093 s`（`endlist` `7.019 s`、`play` `1.203 s`）。
    - 正式 1800 帧：最低 Y/U/V PSNR `35.11/43.01/36.92 dB`，PCM SNR
      `49.73 dB`、相关系数 `0.999995`、时钟误差 `0.0 s`、尾部保留，
      API 墙钟 **`47.760 s`**（`endlist` `6.616 s`、`play` `0.581 s`）。
  - 普通 FFmpeg 路径（官方 8.1.3）：MKV/TS 硬解各 `12/12`、HEVC 短片
    `10/10` 平面与相对 PTS 全部精确一致（且 `ge2d_frames` 未增长）；H.264
    硬转码 `12/12` 最低 Y/U/V PSNR `44.73/43.62/42.71 dB`。
  - 已完成 `trial` 自动回退 `v0.6.50` 演练与两轮最终健康检查（包/模块
    `build-id`/`cookie`、`boot_id`、受保护文件、服务/容器、HTTP、帧池/
    消费者归零、根目录 RW 与 ext4 错误 0），恢复计时器已停止，保留
    `/opt/meson8b-vcodec/rollback-v0.6.50-from-v0.6.51`。
  - 持续 1.3×（≤46.15 s）、长稳、#34 与独立启动失败恢复仍开放。

## v0.6.52 VDEC1 255 MHz 与 venc 批处理续跑

- **发行身份**：标签 [v0.6.52](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.52)，
  源 `eda0609bd43e0a7335d8172ebe7527981b017b53`，main CI `52702145393` 与
  tag Release `52704429775` 全部通过；运行包与源码包与 main CI 产物逐字节
  一致（运行包 SHA-256
  `fe470644d99f6147379dc6a9dae3a6ee328f2ce4d833e78357077b4bb0a040b6`，
  源码包 SHA-256
  `bec8fb2fde9f817bfe7822b3f665f721039a9e522b52e8169b2ef914461dcb02`）。
- **变更范围**：[vdec_platform.c](../vdec/vdec_platform.c) 与
  [vdec_1.c](../vdec/vdec_1.c) 将 Meson8b `VDEC_1` 切至固定父时钟
  `fclk_div5 / 2 = 255.00 MHz`（复用已有 `hevc_parent`，切换后经
  `clk_is_match()` 与分频回读校验，拒绝传播至共享 MPLL）；
  [venc.h](../venc/venc.h) 与 [venc.c](../venc/venc.c) 在单上下文下于
  `venc_work()` 有界批处理续跑（≤16 帧，遇 `job_abort`、错误、排空末帧、
  多实例或 `need_resched()` 立即回退原路径），同步更新
  `patches/0001-meson8b-runtime-codecs.patch`。本机 `make test` 通过
  **467/467** 与全部 C/NEON/文档检查。
- **实机验收与部署**（12-30 08:25:44 UTC 接受热部署，未改 `/boot`、内核、
  DT overlay、CMA 或 OpenList 镜像；原件按仓库规则在设备外校验归档）：
  - `clk_summary` 核对：`vdec_1=255000000`、`vdec_hevc=255000000`、
    `vdec_hcodec=318750000`、`vpu=182142857`、`clk81=159375000`、
    `mpll2=499996410`、`rgmii_tx_en=124999102`（非目标时钟全程零变化）。
  - `trial` 试运行与正式在役的 60/1800 帧（30 段、8 MiB DMA 预留准入、零
    CPU 帧复制）均通过容器内官方 FFmpeg 8.1.3 独立核验（`joined.ts` 单线程
    `-an` `psnr` 与 `verify-audio-sync.py`）：
    - 试运行 60 帧：最低 Y/U/V PSNR `35.73/43.01/36.96 dB`，PCM SNR
      `38.93 dB`、相关系数 `0.999937`、时钟误差 `0.0 s`、尾部保留，
      API 墙钟 `6.497 s`（`endlist` `6.447 s`、`play` `1.112 s`）。
    - 试运行 1800 帧：最低 Y/U/V PSNR `35.11/43.01/36.92 dB`，PCM SNR
      `49.73 dB`、相关系数 `0.999995`、时钟误差 `0.0 s`、尾部保留，
      API 墙钟 **`45.219 s`**（`endlist` `9.633 s`、`play` `1.052 s`、
      `idle_s` `1.311 s`）。
    - 正式 60 帧：最低 Y/U/V PSNR `35.73/43.01/36.96 dB`，PCM SNR
      `38.93 dB`、相关系数 `0.999937`、时钟误差 `0.0 s`、尾部保留，
      API 墙钟 `6.842 s`（`endlist` `6.773 s`、`play` `0.720 s`）。
    - 正式 1800 帧：最低 Y/U/V PSNR `35.11/43.01/36.92 dB`，PCM SNR
      `49.73 dB`、相关系数 `0.999995`、时钟误差 `0.0 s`、尾部保留，
      API 墙钟 **`43.325 s`**（**1.385×**，`endlist` `9.292 s`、`play`
      `1.055 s`、`idle_s` `0.509 s`、`wait_s` `34.875 s`、`conv_s`
      `19.357 s`）。
  - 普通 FFmpeg 路径（官方 8.1.3）：MKV/TS 硬解各 `12/12`、HEVC 短片
    `10/10` 平面与相对 PTS 全部精确一致（且 `ge2d_frames` 未增长）；H.264
    硬转码 `12/12` 最低 Y/U/V PSNR `44.73/43.62/42.71 dB`。
  - 已完成 `trial` 自动回退 `v0.6.51` 演练与两轮最终健康检查（包/模块
    `build-id`/`cookie`、`boot_id`、受保护文件、服务/容器、HTTP、帧池/
    消费者归零、根目录 RW 与 ext4 错误 0），恢复计时器已停止，保留
    `/opt/meson8b-vcodec/rollback-v0.6.51-from-v0.6.52`。
  - 独立 120 帧纯解码 `framehash` 在 `182` 与 `255 MHz` 间逐字节一致；
    直调 `shared-transcode.py --stream-ts`（1800 帧）A-B-A-B 从
    `42.846 s` 降至 `36.984 s`（**1.622×**）。长稳与独立启动失败恢复仍开放。

## v0.6.55 零 GE2D raw BE64 直通与 identity size 归一化

- **发行身份**：标签 [v0.6.55](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.55)，
  源 `c4ce9813c82879fe1271d173949d8c100d181a5c`，main CI `52742477033` 与
  tag Release `52745288466` 全部通过；运行包与源码包与 main CI 产物逐字节
  一致（运行包 SHA-256
  `63736f8b56c19c2525d7a235031d49b757e27fbb47a80e7ffce223bddb877e11`，
  源码包 SHA-256
  `b8727f4d0eb0512d9ddc5a6165d27873d50ff30a0a11740b4324339179efc856`）。
  四个内核模块 `.note.gnu.build-id` SHA-256：`meson8b_runtime`
  `d0bd47065c682c34c2a3d0b11f04e6aba5b0cd1fdda3754ea4b070994d4d53d4`、
  `meson8b_ge2d`
  `752019605e5a407429d0e7c2b211fe09d0d4e5e2942467d3458121a340ccd4b2`、
  `meson_vdec`
  `84f22380dc99092a17c15835523efbd65e3cee15e25245360ef2e0fcf53e49de`、
  `meson_venc`
  `0219e6885447c09d7fa5100fcc96408c99e5d7a1f9c9d7bf0ad8956cae414ca0`。
  前序标签 `v0.6.53`（`020e875`，Release `52733490853` 取消）与 `v0.6.54`
  （`18fab3c`，Release `52739059533` 取消）均在试运行门禁中检出共享准入回退
  （分别为未扣减未分配 `CAPTURE` 槽的 CMA 预算，以及 OpenList 对 `source`
  分辨率仍显式传入等同源宽高的 `--size` 参数）并安全回退 `v0.6.52`，未发布
  Release，统一由 `v0.6.55` 替代。
- **变更范围**：
  - [vdec.c](../vdec/vdec.c)、[meson8b-capture.c](../vdec/meson8b-capture.c)、
    [meson8b-capture-mem.c](../vdec/meson8b-capture-mem.c)、
    [venc.c](../venc/venc.c) 新增默认关闭的模块参数 `capture_raw_be64` /
    `input_raw_be64`：在未缩放、无旋转共享转码中将 `HIGHMEM` 参考池以
    `meson8b-raw-be64` DMA-BUF 直接导出至 `HCODEC`（`ENDN 0..7`），逐缓冲
    校验 `dma_buf->exp_name` 与 `.owner = THIS_MODULE`，阻断 CPU 映射/复制，
    并在 `--size` 降采样、旋转、HEVC 或普通 `h264_v4l2m2m` 路径自动回退
    `ge2d_capture` / 默认字节序。
  - 修正原型 `cached = !sess->ge2d_capture` 导致的误分配 `dma_alloc_coherent + vmap`
    及 `vmap` 泄漏（改为 `!sess->ge2d_capture && !sess->raw_be64` 并在释放路径
    补齐防御性 `vunmap`）；新增 `VENC_STREAM` noncoherent 缓存分配（带
    coherent 回退）并同步 JPEG 路径；移除冗余 `ME_STEP0_CLOSE_MV` 与
    `HENC_SCRATCH_L` MMIO 写入；补齐 `vdec_hevc_start()` 时钟匹配与分频回读
    守卫；在 [meson8b-gst-stream.c](../scripts/meson8b-gst-stream.c) 中将
    FIFO `stdout` 管道扩至 `512 KiB`。
  - 默认自动加载模式 `config/autoload-mode` 设为 `auto-be64`
    （`capture_shared=1`、`capture_raw_be64=1`、`h264_extra_buffers=3`、
    `input_raw_be64=1`）；[cma-budget.py](../scripts/cma-budget.py) 在
    `raw_be64=True` 时清零未分配的 `decoder_capture` / `retained_capture`
    并保留全量参考帧最坏预算（1080p `extra=3` 为 `42.45 MiB`，剩余
    `21.55 MiB`）；[shared-transcode.py](../scripts/shared-transcode.py) 将
    与源分辨率相等的 `--size WxH` 归一化为未缩放输出并重算投机预算（无额外
    FFmpeg 扫描）。
  - 本机 `make test` 通过 **469/469** 与全部 C/NEON/码控/SPS/文档检查。
- **实机验收与部署**（12-30 12:30:43 UTC 接受热部署，未改 `/boot`、内核、
  DT overlay、CMA 或 OpenList 镜像；原件按仓库规则在设备外校验归档）：
  - `trial` 试运行与正式在役的 60/1800 帧（30 段、8 MiB DMA 预留准入、零
    `GE2D`、零 CPU 帧复制）均通过容器内官方 FFmpeg 8.1.3 独立核验
    （`joined.ts` 单线程 `-an` `psnr` 与 `verify-audio-sync.py`）：
    - 试运行 60 帧：最低 Y/U/V PSNR `35.72/43.04/36.99 dB`，PCM SNR
      `38.93 dB`、相关系数 `0.999937`、时钟误差 `0.0 s`、尾部保留，
      `conv_s` `0.0`、`capture_ms` `4.72`、API 墙钟 `5.959 s`（`endlist`
      `5.912 s`、`play` `0.835 s`）。
    - 试运行 1800 帧：最低 Y/U/V PSNR `35.11/43.04/36.91 dB`，PCM SNR
      `49.73 dB`、相关系数 `0.999995`、时钟误差 `0.0 s`、尾部保留，
      `conv_s` `0.0`、`capture_ms` `153.56`、API 墙钟 **`40.930 s`**
      （`endlist` `8.952 s`、`play` `0.833 s`、`wait_s` `32.820 s`、
      `idle_s` `0.873 s`、`work_s` `33.431 s`）。
    - 正式 60 帧：最低 Y/U/V PSNR `35.72/43.04/36.99 dB`，PCM SNR
      `38.93 dB`、相关系数 `0.999937`、时钟误差 `0.0 s`、尾部保留，
      `conv_s` `0.0`、`capture_ms` `4.08`、API 墙钟 `5.702 s`（`endlist`
      `5.650 s`、`play` `0.588 s`）。
    - 正式 1800 帧：最低 Y/U/V PSNR `35.11/43.04/36.91 dB`，PCM SNR
      `49.73 dB`、相关系数 `0.999995`、时钟误差 `0.0 s`、尾部保留，
      `conv_s` `0.0`、`capture_ms` `156.57`、API 墙钟 **`40.745 s`**
      （**1.473×** / `44.18 fps`，`endlist` `6.711 s`、`play` `0.620 s`、
      `wait_s` `33.540 s`、`idle_s` `0.785 s`、`work_s` `34.155 s`）。
  - 直调 `shared-transcode.py --stream-ts`（1800 帧）与 `v0.6.52` 同机对照：
    `v0.6.52` 默认路径 `36.511 s`（`49.30 fps`、`1.643×`、`ge2d=1800`）
    降至 **`33.422–33.506 s`**（**`53.72–53.86 fps`**、**`1.791–1.795×`**、
    `ge2d=0`、`direct=1800`）；`--size 1280x720` 下自动回退 `ge2d=1800`
    并通过 1800 帧核验；非目标时钟保持 `fclk_div4=637.5 MHz`、
    `fclk_div5=510 MHz`、`clk81=159.375 MHz`、`mpll2=499.996 MHz`。
  - 普通 FFmpeg 路径（官方 8.1.3）：MKV/TS 硬解各 `12/12`、HEVC 短片
    `10/10` 平面与相对 PTS 全部精确一致；H.264 硬转码 `12/12` 最低 Y/U/V
    PSNR `44.73/43.62/42.71 dB`。
  - 已完成 `trial` 自动回退 `v0.6.52` 演练与两轮最终健康检查（包/模块
    `build-id`/`cookie`、`boot_id`、受保护文件、服务/容器、HTTP、帧池/
    消费者归零、根目录 RW 与 ext4 错误 0），恢复计时器已停止，保留
    `/opt/meson8b-vcodec/rollback-v0.6.52-from-v0.6.55`。长稳与独立启动失败
    恢复仍开放。

### v0.6.56 P0/P1 审计修复与 pycache 清单容错

- **版本与身份**：标签 `v0.6.56`（源 `bb9f7d35b4babb97b86767b84a9cbb2701dc9b6e`，
  [发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.56)），
  main CI `52800984888` 与 tag Release `52804537473` 全通过。
  - 运行包 SHA-256：`c8a765503d51a11275c890ea1d7b27752d00f3d24f92b645d05ea795db4fe28f`
  - 源码包 SHA-256：`6877456423b21dcd8186d91ebaeb27eb157f6a8faac428d70f289960fac6add6`
  - 在役模块 `build-id` SHA-256：`meson8b_runtime` `d0bd4706...`、
    `meson8b_ge2d` `f840e8c6...`、`meson_vdec` `b7cdfc9b...`、
    `meson_venc` `5731db3e...`（默认 `auto-be64`）。
- **主机验证**：`make test` `472/472` 通过（含 C / NEON / 文档检查）并覆盖
  JPEG coherent、H.264/HEVC `raw_be64` 门控与 `S_FMT` 重算、`vdec_dqbuf` 不重复
  加锁、`venc_vb2_ops` `.wait_prepare`/`.wait_finish`、`split_page()` 尾部释放、
  `ge2d` 跳过 `meson_vdec` `"meson8b-raw-be64"` 同步、`ge2d_wait_command()` 超时
  分支与 `scripts/__pycache__/*.pyc` 清单校验。
- **实机验证与正式验收（12-31 01:52:59 UTC）**：
  - 同窗口 A-B-A-B（`v0.6.55` vs 候选，`1800f` 直跑 `/dev/null`）：
    `A1` `34.660 s`（`wait` `29.144 s`、`idle` `0.223 s`）、
    `B1` `32.679 s`（`wait` `29.061 s`、`idle` `0.174 s`）、
    `A2` `34.504 s`（`wait` `30.599 s`、`idle` `0.192 s`）、
    `B2` `36.933 s`（`wait` `30.460 s`、`idle` `1.941 s`），确认无驱动吞吐回退。
  - 在役验收：基线 `v0.6.55` 复现 JPEG 608 B 头丢 506–513 B（FFmpeg 解码失败），
    `v0.6.56` 非阻塞/阻塞 JPEG 均解码通过；`scripts/__pycache__/*.pyc`
    清单校验通过；HEVC 60f 走 `ge2d_capture`（`ge2d=60`、`direct=60`）；
    H.264 1080p 60f/1800f 零 GE2D 零拷贝（`ge2d +0`、`direct +1860`、
    `copied +0`），1800 帧墙钟 **`31.965 s`**（`wait` `28.354 s`、
    `idle` `0.122 s`、`work` `28.872 s`、`cap` `119 ms`）；1080p→720p GE2D
    60f 通过（`ge2d +60`）。
  - 收尾 `pool_bytes=0`、`pool_slots=0`、`dmesg` 零异常、OpenList
    `HTTP 5245=200`；恢复定时器已撤销，保留
    `/opt/meson8b-vcodec/rollback-v0.6.55-from-v0.6.56`，`v0.6.55` 整包备份已
    在设备外校验留档。

### v0.6.56 四组性能对照（12-31）

Meson8b 实机运行 `5.15.79-meson`，以 v0.6.56 `auto-be64` 为基线。
使用同一 1080p30 H.264 + AAC 样片（60 s，源 SHA-256
`043f505ef7ef3d03a57707d410c5be664ceb5418e8c86a03a8f76dcb3c2e2503`）。
视频直跑与 OpenList 播放各自交错运行原版三次、每种候选两次。每轮
1800 帧，`direct_frames=1800`，GE2D 和像素拷贝计数均无增长。
直跑开启驱动追踪，稳态排除前 30 帧，P 帧时延取命令发出至完成 IRQ。

| 方案 | 直跑耗时范围（秒） | 稳态 P 帧 P50 范围（毫秒） | OpenList 耗时范围（秒） | OpenList 中位数（秒） |
| --- | ---: | ---: | ---: | ---: |
| 原版 | 43.557–47.303 | 19.693–21.229 | 35.180–39.108 | 37.172 |
| FULL 模式 REF1 的 UV 在前 | 45.915–46.080 | 20.123–21.436 | 35.022–38.948 | 36.985 |
| 内嵌单项 SG 表 | 45.210–46.430 | 19.997–20.432 | 35.187–39.893 | 37.540 |
| H.264 私有暂存区单次解析 | 45.982–46.504 | 21.043–21.147 | 39.972–41.180 | 40.576 |

OpenList 计时从播放请求开始，到完整取回 30 个分片为止。两种测试的
计时边界、追踪开销和运行时段不同，分别与当组原版比较。内嵌 SG 使
编码输入准备累计耗时的中位数在直跑中减少 10.62 ms，在 OpenList 中减少
8.03 ms（15.5%），每帧约省 4.5 µs，整链未提速。REF1 调整在 OpenList
中少用 0.187 s，直跑多用 0.247 s，变化方向不一致。单次解析在 OpenList
中多用 3.404 s，编码空闲累计 1.23–1.50 s（原版 0.25–0.30 s）。直跑的
稳态空闲主要发生在解码 CAPTURE 选择之前。编码阶段计数不能单独量化
解码解析成本，未将全部耗时差归因于解析。

独立对照使用固定、预填充的 1080p NV12M DMA-BUF，编码 420 帧，分别
单跑和并发硬解 600 帧，保持时钟和编码配置一致。按同一 P 帧配对，在
解码首尾完成事件之间分别得到 383/395 对有效样本，命令至 IRQ 的配对
时延中位数增加 3.122/3.199 ms。IRQ 至等待返回约 0.08 ms。该结果证明
编码硬件执行区间对解码并发敏感，尚无 DDR 计数器数据确定具体争用来源，
也不能直接折算为 `raw_be64` 生产链路的提速空间。

直跑只产生视频，旧轮次的候选媒体已清理。独立软解原版两次直跑的
1800 帧输出，PTS 一致，1423 帧的像素哈希不同，差异限于 V 平面，
两次输出之间逐帧 V 平面 PSNR 最低 52.03 dB。

音画复验使用重新采集的 OpenList 最终 HLS。九轮均收到 `ENDLIST`，
按播放列表顺序校验并拼接分片，每轮 1800 个视频包、2814 个 AAC 包，
PTS 连续。请求 4 Mbps 时，原版和候选均达到 P 帧 QP 32 上限，实际视频
码率约 10.53 Mbps。官方 FFmpeg 8.1.3 独立软解全部 16,200 帧，
逐帧对照源片，九轮的最低 Y/U/V PSNR 分别为 35.11、43.04 和
36.91–36.92 dB。各轮 Y、U 平面逐帧校验值相同。三轮原版两两比较，
V 平面有 1288–1373 帧的校验值不同；候选与原版比较为 1282–1472 帧。
没有观察到明确的额外画质损失，无法确认逐像素等价。

逐轮核对音频包、时间戳和流 SHA-256，九轮 AAC
均与源音轨转封装为 ADTS 后一致。主机用
[音频同步验证器](../scripts/verify-audio-sync.py) 的 PCM 比较逻辑核验
相同音轨和时间线。补偿 AAC 的 1024 个采样后，48 kHz 双声道的
2,880,512 个采样帧逐样本一致，时钟误差为零，尾音完整。

三种候选均未获得可重复的整链提速，保留 v0.6.56。全局
`CmaFree` 按 250 ms 采样最低为零，8 MiB 的预算准入不能保证持续
空闲余量。结束后确认在役模块身份与 v0.6.56 一致，编解码引用及帧池
归零，OpenList 设置及临时挂载已恢复，HTTP 200，恢复定时器已撤销。
实验输出及报告仅保留在私有归档。

### H.264 编码参考帧分块与解码并发（12-31）

Meson8b / `5.15.79-meson`，以 v0.6.56 为基线，沿用上节 1080p30 素材。
[编码器](../venc/venc.c) 仅对严格直读的 1920×1080 H.264 FULL 会话，
将两组内部重建和参考 Canvas 同时设为 32×32 分块。Y 为 1920×1088，
UV 为 1920×544，均为完整块。输入面、分配大小、码控、参考帧数、
VDEC 255 MHz 和 HCODEC 318.75 MHz 均不变。SW_MIX 和普通输入保持线性。

每种布局分别运行三轮，表中为各指标的轮次中位数。直跑在同一实验模块
中逐会话切换布局并采集无丢失的命令和供帧追踪，排除前 30 帧后统计
1741 个 P 帧。OpenList 使用原版模块与移除实验开关的候选模块交错运行，
计时从播放请求到取完 30 个 HLS 分片。

| 指标 | 线性 | 32×32 分块 |
| --- | ---: | ---: |
| 直跑 P 帧命令至 IRQ，P50 | 19.422 ms | 15.065 ms |
| 直跑 P 帧命令至 IRQ，P95 | 22.498 ms | 16.790 ms |
| 直跑稳态交还至下次派发累计空闲 | 0.109 s | 0.338 s |
| 直跑 1800 帧总耗时 | 42.887 s | 34.724 s |
| OpenList 编码等待累计耗时 | 33.899 s | 28.396 s |
| OpenList 完整播放转码耗时 | 43.843 s | 37.280 s |

OpenList 三轮耗时范围分别为 42.529–45.739 s 和 37.253–37.452 s，
中位耗时减少 15.0%，吞吐提高 17.6%。单独把 H.264 额外解码槽从
3 增至 4 时，稳态 P 帧 P50 从 19.111 ms 变为 19.078 ms，差异很小，
保留 3 个额外槽。

另用预填充的 NV12M 直读输入编码 420 帧，分别单跑和并发硬解 600 帧。
两轮各取 384 个同序号的稳态 P 帧，要求两次并发测试的编码命令都落在
解码首尾完成事件之间。对每帧先计算并发相比单跑多用的时间，再对两种
布局作差。分块使该差值的中位数分别减少 0.537 和 0.544 ms。单跑也有
收益，尚无 DDR 控制器计数器数据可量化具体带宽变化。

OpenList 六轮均完成 30 个分片和 `ENDLIST`，每轮 1800 帧直读，零
GE2D、零 CPU 帧拷贝。官方 FFmpeg 8.1.3 软解 10,800 帧，PTS 连续，
相对源片最低 Y/U/V PSNR 为 35.11/43.04/36.91–36.92 dB。长片的
Y/U 校验值逐帧一致，V 在原版重复编码时也有差异。每轮 2814 个 AAC 包，
补偿预留采样后 PCM 逐样本匹配，音画时钟误差为零，尾音完整。请求
4 Mbps 时仍触及 P 帧 QP 32 上限，实际约 10.53 Mbps。全局
`CmaFree` 采样最低为零，持续余量尚未验证。

OpenList 测试模块 SHA-256 为
`39d84d2f38fe213ee65fd08cd6e3d4ba4e5d5b28c98b242d799998438ad190dc`，
完整 ARM 构建产物为
`7a925ef84b598c7ce19dc5fcb729a45a421df6c419c714d918c8efd0678d0fab`。
两者构建目录不同，`.text` 逐字节一致。用完整构建产物与原版各跑两轮
120 帧移动色条，四轮最低 Y/U/V PSNR 均为 49.00/50.05/49.39 dB。
两种布局均存在重复编码差异，本次未观察到明确的画质下降，无法保证
逐像素等价。主机 473 项测试及补丁一致性检查通过。测试后恢复
v0.6.56 模块、OpenList 设置和挂载，引用与帧池归零，HTTP 200，
恢复定时器已撤销。候选未发布，原始数据仅在私有归档中保留。

## v0.6.57 参考帧分块正式包与热部署

- [发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.57)，源 `25efc384caa56f02b04854fc2a52b504b5c27f4e`。
  main CI `52976314640`、tag Release `52978800893` 全通过。主机 473 项测试
  通过。两组 CI 的运行包与源码包分别逐字节一致，SHA-256 为
  `74a7700b532a282649e70be282d2966afb0489eb282f8ca940f2903cc2c53fa4`（运行）和
  `cd06dde7b2d82d718d84310db28981d52f3befbe2326d8c9ebe0df285433c96a`（源码）。
  编码模块 `build-id` SHA-256 为
  `2a2e85df7c05a383d417215b737aaa5fc3a9f8644172a7681c3ed7ec512996c2`。
  runtime、VDEC、GE2D、固件、配置、服务与运行脚本均与 v0.6.56 相同。
- S805、Linux `5.15.79-meson`，沿用上节样片与 OpenList 镜像。正式包
  临时试运行后恢复 v0.6.56 并复查系统健康。热部署后再次用 60 秒 H.264/AAC
  1080p30 源完成 1800 帧、30 个 HLS 分片及 `ENDLIST`，两轮完整取回
  分别耗时 `35.378 s` 和 `35.169 s`（`1.706×`）。
  安装后编码累计等待 `28.895 s`，累计空闲
  `0.729 s`。两轮均直读 1800 帧，
  GE2D 和 CPU 帧复制为零，PTS 连续。软解逐帧相对源片最低 Y/U/V PSNR
  为 `35.11/43.04/36.91 dB` 和 `35.11/43.04/36.92 dB`。
  每轮 2814 个 AAC 包，补偿编解码延迟后 PCM 逐样本一致，音画时钟误差
  为零，尾音完整。安装后实际视频码率 `10.53 Mbps`
  （目标请求 4 Mbps），采样最低 `CmaFree=0 KiB`。
  正式包复验是单轮安装检查，提速幅度以上节交错对照为准。
- 官方 FFmpeg 8.1.3 普通路径复验。H.264 MKV/TS 各
  `12/12`、
  `12/12` 和 HEVC
  `10/10` 硬解的可见
  YUV 和相对 PTS 与软解精确一致。H.264 硬转码
  `12/12`，最低 Y/U/V PSNR
  `44.73/43.62/42.71 dB`。JPEG 320×240 独立软解通过。
- 12-31 14:48:03 UTC 接受正式热部署。正式包、在役模块 build-id 与 autoload cookie 核对
  通过，保留已校验的 v0.6.56 整包备份及回退包。安装后两轮健康检查及接受后
  复检通过。编解码引用与帧池归零，根分区 RW，ext4 错误为 0，业务 HTTP
  200，保持原服务与容器身份。未更新内核、`/boot`、固件、DT、时钟或
  CMA 配置。临时 API 设置与挂载已恢复，恢复定时器已停止。原件仅保留在
  私有归档。持续 CMA 余量、长稳和独立启动失败恢复仍待验证。

## v0.6.58 HEVC 直通正式包与热部署

- [发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.58)，
  源 `7a4ebf722593bb19ec619d41d335c0f32531603b`。main CI `53005040937`、
  tag Release `53008886155`、主机 475 项测试和 ARM 构建均通过。两组
  CI 的运行包与源码包分别逐字节一致，SHA-256 为
  `cc26bf6a4b7a646dc62d2431fbe5298ee2f6c107c205aba35bbe63c5b49643ba`（运行）
  和 `d55d5655315aba6998ff87352b2738f00ad996102f4d38f9744417005e05d1ba`（源码）。
  在役解码模块 build-id SHA-256 为
  `b9cb64d7a1d8dd3d3e0c610eea4bf7b150a9d2f702ad5e8cb295be70ad49d085`。
- S805、Linux `5.15.79-meson`、64 MiB CMA。固定 1280×720 HEVC Main
  8-bit 4:2:0 MP4 经完整 SPS 检查及内存预算后，编码器读取解码器的同一
  帧缓冲。预算增加五个可由消费者持有的槽，直至解码端、待交付队列和
  消费者均放手后才可复用。1080p、裁剪、缩放等不满足直通条件的共享
  输入使用 GE2D。
- 同一候选、同一 240 帧样片与码控配置，预热后交错各测四轮。GE2D
  转换由 240 次降至零，累计转换时间中位数由 `1.006 s` 降至零，
  编码工作时间中位数由 `1.814 s` 降至 `1.660 s`，整体耗时中位数
  由 `4.4445 s` 降至 `4.2898 s`（减少 `3.48%`）。
  另外将两条路径的输出独立软解后与源片比较，最低 Y/U/V PSNR 在报告
  精度下相同，为 `39.61/38.01/36.91 dB`，相对 PTS 一致。请求 4 Mbps，
  直通实际约 `3.972 Mbps`。
- 发布前在设备上试运行正式包。直通、慢消费（`14.924 s`）和重开
  均完整输出 240 帧，验证了在第 67 帧后中断与随后回收。裁剪
  1088→1080 的回退样片交付 24 帧，GE2D 计数 24，随后恢复 v0.6.57
  并核对健康。安装后直通、裁剪回退和取消重开复验通过，取消发生在
  第 184 帧后。官方 FFmpeg 8.1.3 普通 MKV/TS 硬解各 12 帧、HEVC
  短片硬解 10 帧，全平面及相对 PTS 与软解精确一致。普通 H.264
  硬转码 12 帧，最低 Y/U/V PSNR 为 `44.73/43.62/42.71 dB`。
- 安装后临时允许 MP4 和按源分辨率输出，通过 OpenList API 拉取
  完整 HLS。240 帧、4 段、`ENDLIST`，相对 PTS 精确一致，最低
  Y/U/V PSNR 为 `39.61/38.01/36.91 dB`。GE2D 和 CPU 帧复制均为零。
  对齐 AAC 编码延迟后，384,000 个源 PCM 样本逐样本一致，尾音完整，
  音画时钟误差为零。安装后单次取回耗时 `5.354 s`，v0.6.57 单次
  基线为 `4.814 s`。这两轮用于内容验收，未测得 OpenList 整体提速。
  最低 `CmaFree=2296 KiB`，持续 CMA 余量与长稳仍未验证。
- 12-31 17:59:00 UTC 接受热部署。OpenList 为刷新脚本挂载用同一镜像
  重建，容器内外脚本哈希一致。临时挂载和设置已恢复，自动转码规则
  仍排除 MP4 且目标为 1920×1080。接受后复查通过，业务 HTTP 200、
  帧池和引用归零、根分区 RW、ext4 错误为 0。恢复定时器已停止，
  保留已校验的 v0.6.57 回退包。此次未修改内核、启动文件、固件、
  时钟或 CMA 配置。独立启动失败恢复仍待验证。原件保留在私有归档。

## 12-31 HEVC 1080p 直通候选

- S805、Linux `5.15.79-meson`、64 MiB CMA。外部 ARM 构建的候选
  解码模块 build-id SHA-256 为
  `eacd8cb9e480f190bec94c8ee93e9374e0c2f7f19d58de56330e9f33ab329642`。
  相同的 1920 字节行宽允许可见 1080p 的编码输入读取解码器原始
  1088 行缓冲。只移除底部八行时起始地址不变，H.264 仍标记为可见
  1080 行。两份样片直通预算约 49.5 MiB，模型余量约 14.5 MiB。
  源 SPS 变化、顶部或左右裁剪、缩放及直通超预算仍保留原准入与回退。
  新启动器只在驱动声明 1080p 能力时使用该路径。
- 用同一候选模块、同一 240 帧底部裁剪合成样片及码控交错各测四轮。
  GE2D 转换计数从 240 降至零，累计转换时间中位数从 `1.776 s`
  降至零。整段耗时中位数从 `7.842 s` 降到 `7.639 s`（少用
  `2.58%`，约 `31.4 fps`）。全部 1920 帧软解可见尺寸及相对 PTS
  一致，两组最低 Y/U/V PSNR 均为 `37.51/33.89/34.13 dB`。
  单独核验底部 32 行，未发现错行，最低 PSNR 为
  `37.19/32.94/33.64 dB`（直通）、`37.18/32.83/33.72 dB`（GE2D）。
  两组实际码率约 5.50 和 5.52 Mbps，目标请求 4 Mbps。
- 原生 1080p 24 帧和底部裁剪 240 帧均直通。旧驱动、顶部裁剪和
  缩放各走 GE2D 24 帧。第 42 帧后取消及随后重开通过，慢消费
  `19.829 s` 完整交付 240 帧，720p 直通 240 帧及普通 FFmpeg
  8.1.3 短片复验通过。主机 477 项测试通过。测试后恢复 v0.6.58、
  帧池与引用归零、业务 HTTP 200，恢复定时器已停止。此轮用于验证
  视频直通，OpenList HLS 音轨、长稳和持续 CMA 余量仍需另验。

## v0.6.59 HEVC 1080p 直通正式包与热部署

- [发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.59)，
  源 `0c521f530026a9d6fa55ce84d379f6f81bb5ac43`。main CI `53020315356`、
  tag Release `53022899350`、477 项主机测试、完整 ARM 构建及补丁核验
  通过。两组运行包和源码包分别逐字节一致，SHA-256 为
  `66adc4baa1bd17d895a93ab3add2f39d02b24b2fb4b0691930fd3d86b42a0bfd`（运行）
  和 `917753c2e4d38b512ae85ced98f9639626a7574a5b2c76db820ddf162f833b3a`（源码）。
  正式解码模块与上节候选逐字节一致，文件 SHA-256 为
  `08e2b024f514f51b1aad53a4031f5b400cb6db5efa3d49d43cb3e9af1802ccc3`。
- S805、Linux `5.15.79-meson`、64 MiB CMA。试运行和安装后均通过
  原生 1080p 直通 24 帧、底部裁剪直通 240 帧及顶部裁剪 GE2D 回退
  24 帧，分别在第 73 和 75 帧后取消，随后重开均交付 240 帧。
  试运行慢消费 `20.019 s`，240 帧完整，通过后恢复 v0.6.58 并核对健康。
  两轮普通官方 FFmpeg 8.1.3 短片复验通过，MKV/TS 各 12 帧、HEVC
  10 帧硬解画面和相对 PTS 精确一致，H.264 硬转码 12 帧通过。
- 安装后临时允许 MP4，保持 1920×1080 输出。OpenList API 取回上节
  8 秒 HEVC/AAC 样片的 4 个 HLS 分片和 `ENDLIST`，耗时 `8.328 s`。
  编码直读 240 帧，GE2D 和 CPU 帧复制为零。相对 PTS 精确一致，
  最低 Y/U/V PSNR 为 `37.51/33.89/34.13 dB`。对齐 AAC 编码延迟后
  384,000 个源 PCM 样本逐样本匹配，音画时钟误差为零，尾音完整。
  实际视频码率约 5.50 Mbps（请求 4 Mbps），全局 `CmaFree` 采样最低
  为零。短片未证明持续实时、长期余量或高参考并发能力。
- 12-31 19:32:31 UTC 接受正式热部署。以原镜像重建 OpenList 刷新脚本
  挂载，启动后两项业务 HTTP 200，容器内外两个脚本的哈希一致。测试
  设置和挂载已恢复，自动转码仍排除 MP4。根分区 RW、ext4 错误为零、
  帧池和引用归零，恢复定时器已停止，保留 v0.6.58 回退包。内核、
  启动文件、固件、时钟和 CMA 配置未改。原件保留在私有归档。

## v0.6.60 HEVC 共享帧分块与热部署

- [发行版](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/tag/v0.6.60)，
  源 `8f3ca0a9a0c71cd2f024096439f6eff19f0ef707`。main CI `53032470399`、
  tag Release `53035883013`、478 项主机测试及 ARM 构建通过。两组运行包与
  源码包分别逐字节一致，SHA-256 为
  `fecc4ec6c2e1c780c6265508305c84048b3bbb4d0ba032314a6ad9da0b18a4ed`（运行）
  和 `3f7b76a0515488e79f834bf2cc1f9a342fe735f8b06cc0a0fe1f55a3bbc32885`（源码）。
  在役 VDEC、VENC build-id SHA-256 分别为
  `65dbb9f02fe0b05bd5f1d92217e6204c90244fa4fade017c738dfa300c5f3ec5`、
  `b67b8da3da52279a69539d8f9c3f77c02ec41578c04c724141c0f4dc3500bed3`。
- S805、Linux `5.15.79-meson`、64 MiB CMA。共享启动器同时查询两端，
  仅在已获准直通的 1080p HEVC 会话启用分块。解码写出、预测读取、编码输入
  使用相同的 64×32 布局，编码器私有参考帧仍为 32×32。两平面布局不匹配
  时拒绝编码。时钟、帧池、QP 和码率配置不变。
- 同一对开发模块、8 秒 1080p30 HEVC Main 8-bit 合成片、4 Mbps 请求、
  GOP 60，线性与分块交错各四轮。每轮 240 帧，排除前 30 帧，剩余
  207 个 P 帧。各轮 P 帧命令到 IRQ 的 P50 中位数由 13.904 降至
  13.139 ms，P95 由 15.107 降至 13.615 ms。稳态交还到下一次派发累计
  空闲中位数由 417.6 降至 277.0 ms，其中解码 CAPTURE 选择前为
  300.3 和 189.7 ms。首个画面命令到末帧 IRQ 由 4.097 降至 3.741 s。
  含启动的视频直跑中位数为 6.741 和 6.385 s。全部 1920 帧独立软解、
  相对 PTS 通过，最低 Y/U/V PSNR 均为 37.51/33.89/34.13 dB。
  开发与正式编码模块的构建路径不同，`.text` 逐字节一致。
- 正式包临时试运行后恢复 v0.6.59，再热部署。原生 1080 行与只裁底部
  八行的 1088 行分别分块直读 24、240 帧，顶部裁剪 GE2D 回退 24 帧。
  试运行与安装后分别在第 36、73 帧后取消，重开均完整输出 240 帧。
  试运行另验 720p 线性直通及慢消费各 240 帧。两轮普通官方 FFmpeg
  8.1.3 短片硬解和硬转码通过。
- OpenList 临时允许 MP4，保持 1920×1080 输出，使用 2 秒 HLS 分片。
  同一 60 秒 HEVC/AAC 合成样片，v0.6.59 和 v0.6.60 各测一次。
  从请求到取回 30 段用时 40.419 和 33.785 s（1.484× 和 1.776×），
  编码累计等待 28.714 和 24.412 s，累计空闲 4.383 和 3.071 s。
  该样片两版均达到 1.3×，单次差值不能代表稳定提速幅度。两轮各
  1800 帧，最低 Y/U/V PSNR 均为 37.05/33.85/33.80 dB，实际约
  5.37 Mbps。新版 8 秒短片取回 4 段用时 7.920 s，未达到 1.3×。
  新版两轮 `tiled_input_frames` 分别增加 1800、240，零 GE2D 和 CPU
  帧复制，`ENDLIST`、逐帧相对 PTS 和尾音完整，对齐 AAC 延迟后 PCM
  逐样本一致，音画时钟误差为零。两轮全局 `CmaFree` 最低均为零。
- 12-31 21:16:05 UTC 接受部署。OpenList 以原镜像重建，两个挂载脚本
  与宿主机一致，临时设置与挂载已恢复。业务 HTTP 200，帧池与引用归零，
  ext4 错误为零，恢复定时器已停止。保留 v0.6.59 回退包，未修改启动
  文件、内核、固件、时钟或 CMA 配置。原件仅在私有归档中保留。

## v0.6.61 短片启动与 HEVC 帧池

- 启动器按需加载批量输出依赖，使用紧凑的 ffprobe JSON，并在 FFmpeg
  扫描参数集期间核验时间戳和音频。保留两次全文件 SHA-256、全部包和
  SPS 检查。曾尝试缩短探测窗口，实机无法确认 AAC LC，已排除。
- 仅 1080p 分块直通在解码器支持时设置会话控制
  `meson8b_hevc_compact=1`。保留五个 CAPTURE 描述符、SPS 所需参考帧、
  重排和交付槽，另为两个编码输入及交接中的一帧分配三个物理槽。
  旧启动器或旧模块仍按五个额外槽工作。准入始终先按五槽核算。
- 同一 8 秒 1080p30 HEVC Main 8-bit 合成片，4 Mbps 请求，持续持有
  8 MiB DRM 缓冲。按旧、新、新、旧、旧、新串行交错。首轮对照为
  v0.6.60 整包，后两轮对照在新模块运行旧启动器，三次对照均确认
  11 槽。按 trace 的 Python 启动至首次 CAPTURE 完成计，中位数从
  2.116 s 降到 1.960 s。含容器调用的视频单路耗时从 6.506 s 降到
  6.305 s（1.269×）。编码器累计空闲中位数从 345 ms 增至 388 ms，
  本次收益主要在启动。各轮 240 帧，逐帧相对 PTS 精确一致，最低
  Y/U/V PSNR 均为 37.51/33.89/34.13 dB。慢消费、强制取消、重开通过。
- 帧池实测 11→9 槽（33→27 MiB），每个槽另配 256 KiB 运动矢量，
  合计节省 6.5 MiB。这六轮配对的 CMA 分配与释放事件显示，转码新增的
  CMA 峰值从 36.50 降至 30.00 MiB，不含预先持有的 8 MiB。图像可从
  HIGHMEM 分配，CMA 实际占用会波动。按全部回落到 CMA 估算，短片预算
  49.50→43.00 MiB。全局 `CmaFree` 是采样时的空闲页数。
- 版本源 `119f5c08536c9c058b79a312cf4ffd642bca3774`，本地完整 ARM 构建、481 项
  单元测试、C 检查和两轮 CI 通过。正式包与主分支 CI 的运行包及源码包
  分别逐字节一致。解码模块 SHA-256 为
  `e5a771a168471978fdae425f83eb9a9d7d9340508778fefdd9d10288eae6a300`，
  其余模块与 v0.6.60 一致。实机试运行后恢复 v0.6.60，再热部署。
- 在同一新版解码模块上，旧、新启动器分别以 11、9 槽慢消费。开始编码后
  再申请连续 8 MiB，分别在第 31、28 帧取得并持有到片尾。分配和释放
  跟踪确认同一段 2048 页。新版申请前 `CmaFree` 为 16 KiB。两轮各
  240 帧通过。单次成功不能保证任意时刻都能分配。
- 试运行和安装后均验证原生 1080 行、仅裁底部、顶部裁剪回退 GE2D、
  中途取消后重开和普通官方 FFmpeg 8.1.3。试运行另测 720p 线性直通和
  慢消费。原生和回退各 24 帧，重开 240 帧，普通硬解各平面精确一致。
- OpenList 临时允许 MP4，输出 1920×1080，按两秒分段。先测 v0.6.60，
  再测 v0.6.61，每版各自从首轮前到末轮结束持续持有 8 MiB DRM 缓冲。
  同一 8 秒 HEVC/AAC 合成片，从请求到取回 4 段，旧版三次为
  9.515、7.490、7.393 s，新版为 7.522、7.249、7.158 s。
  中位数缩短 0.241 s（3.2%），仍未达到 1.3×。两版同一 60 秒样片
  各测一次，取回 30 段用时 34.780、34.860 s，未观察到长片提速。
  两版的 4 Mbps 请求均触及 QP 32 上限，短、长片视频实际约为 5.50、
  5.37 Mbps。各轮 240 或 1800 帧均为分块直读，零 GE2D 和 CPU 帧复制。`ENDLIST`、
  逐帧相对 PTS、画质及尾音通过。去除编码延迟后，短、长片分别有
  384000、2880512 个源采样，PCM 与参考逐样本相同。全局空闲 CMA
  采样最低为零，预留结果限于这些单路负载。
- 2027-01-01 05:51:27 UTC 接受部署，恢复定时器已停止，服务、帧池、挂载和
  回退包复检通过。完整原件保留在私有归档。

## 2027-01-01 GE2D 辅助编码实验

OneCloud S805、Linux 5.15.79-meson、64 MiB CMA，基于 v0.6.61
（`119f5c0`）。使用共享启动器、GStreamer、官方 FFmpeg 及编码器
命令和解码交付追踪，测试 1080p30 HEVC Main 8-bit 到 H.264 的视频路径。
输入为既有 8 秒和 60 秒合成片，另用 testsrc2 制作 8 秒切换片。
4 Mbps 请求、GOP 60、时钟和量化策略不变。编码阶段从首条画面命令
计至末帧 IRQ，整段计入容器和启动开销。实验没有改动生产配置。正式解码、
编码和 GE2D 模块文件 SHA-256 前 16 位依次为 `e5a771a168471978`、
`7da6a46685935538`、`d2b168ae086f1e15`。临时 GE2D 为
`ad189abc665324cb`，四版解码探针依次为 `afb0d58ba8d081b9`、
`f9c94669ea0214da`、`1e2b237af14ab5b2`、`b9c53ad109be3104`。

- **运动分析与码控**。GE2D 对亮度做两次缩小，CPU 计算 120×68 的帧差
  和边缘。把横向四字节作为一个像素处理，单帧分析中位数由 16.37
  降到 6.39 ms。两轮快速分析的编码阶段中位数 3.900 s，配对直通
  3.829 s。切换片 15 处明显变化全部检出。每片前后各取 116 个
  P 帧拟合及检验包长，缩略图相对仅用上一帧包长的平均绝对误差在
  切换片从 45904 降到 6687 字节，在常规片从 879 增到 1138 字节。
  两片均触及 QP 32，未发现可以省掉的同帧重编码。预测仅作离线评估，
  未按缩略图跳块、改 QP 或减少搜索。
- **缩放并行**。生产模块将 1080p 缩到 720p，解码和编码间增加一帧
  队列。短片交错各四轮，整段中位数 7.368→7.265 s。长片有效对照
  各一次，编码阶段 33.043→33.251 s。排除前 30 帧后，等待转换
  少约 0.328 s，转换完成到编码入队的空闲多约 0.462 s。未确认稳定收益。
- **内存布局**。临时解码和 GE2D 模块把线性帧重排成 64×32 后交给
  编码器。四块临时面不足，按五个队列索引绑定也遇到未释放映射，
  分别只交付 237、234 帧，均淘汰。改用六块独立面且仅复用已释放的面，
  与直接分块、线性直通交错各两轮，均交付 240 帧。编码阶段中位数
  分别为 4.994、3.959、4.501 s。该组三路均未额外持有 8 MiB。
  缩放时另测分块源，编码阶段也未缩短。
- **运动矢量复用**。常规片中，236 个输出 P 帧仅 80 个对应的 HEVC
  参考列表包含前一画面。读取解码器 MPRED 缓冲统计非零记录的中位开销
  为 8.02 ms/帧，抽取 1/16 后为 0.52 ms。未确认 FULL 固件有外部
  运动提示入口，未把原始记录解释成 H.264 矢量。在 S805 用户态用
  已知平移直接替代 SW_MIX 的搜索，九轮中位耗时 163.94→113.18 ms/帧，
  宏块数据逐字节一致。仅打包就已超过 30 fps 的帧预算。
- 两轮使用正式模块的缩放测试出现 eMMC 预读错误，均排除并停止当批。
  首次复读一致，随后 190 秒被动监测无新错误。长片第三轮再次出现读错，
  停止后续硬件测试。两处复读均一致，根因未定。已复核在役 v0.6.61
  模块、服务、HTTP、帧池归零及根分区可写，ext4 错误计数为零。
  独立恢复定时器已停止。没有发布实验模块。排除两轮预读异常及两轮
  丢帧实验后，39 轮共 12480 帧，逐帧相对 PTS 一致，各帧 Y/U/V
  PSNR 均超过 30 dB。完整哈希、临时探针和实测数据仅在私有归档中保留。

## 2027-01-01 eMMC 预读与 SDHC 接收 FIFO 验证

沿用上一节 OneCloud S805、正式 v0.6.61 模块和 8 秒 HEVC 样片。
启动内核为含 SDHC 完成修复的 `3dcebec` 构建。先前两条块层读错误
带 `REQ_RAHEAD`，按分区起点、ext4 块和文件 extent 定位到
`tailscaled` 的两个不同文件页。当时缺少同一请求的控制器状态，
不能将旧日志的时间直接与 `mono` 追踪对齐，也无法还原重试次数。

- 新的独立 tracefs 实例用同一时钟记录 MMC 请求、SDHC 中断状态
  （ISTA）、块层结果、解码交付及编码命令。150 秒被动观察、整文件
  校验、四轮交错直读（其中两轮另做约 128 MiB/s 内存复制）和原分辨率
  直通均未捕获读错误。两轮转码各 240 帧，直通及缩放分别执行了
  768、83 次定向 4 KiB 直读，每次返回内容均与官方包相符。
- 1080p 缩到 720p 时，首笔异常直读的 ISTA 为 `0x1199`，重试一次
  成功。随即停止定向读取。约 3.8 秒后另一个文件页的系统预读连续
  三次失败（`0x1119/0x5119/0x1999`），第四次成功。四次 CMD18 失败
  均置位 `RXFIFO_FULL`，无 CRC 或超时位，均为 `cmd_err=-5`、
  `bytes_xfered=0`。两笔请求最终各成功交付 4096 字节。该窗口
  486 次读命令完整配对，482 笔块层读取全部成功，无追踪丢失。
  四次失败均在 GE2D 缩放交付与 P 帧命令重叠期间。两笔请求样本有限，
  尚不能确认 DDR 仲裁、DMA 或控制器配置中哪一环导致 FIFO 满。
- 复现前后，缓存读取与 `O_DIRECT` 读取的整文件 SHA-256 均匹配经
  仓库签名及包摘要验证的 1.106.4 armhf 版本。两轮输出经主机 FFmpeg
  独立解码，各 240 帧相对 PTS 一致，各平面最低 PSNR 均超过 30 dB。
  没有新增块层 I/O 错误，ext4 错误为零，根分区可写，帧池及编解码
  引用归零，五项服务正常，两处 HTTP 均返回 200。未更换内核、模块
  或调整时钟。原件仅在本地私有归档保留。
- 主机回放两组中断顺序并模拟连续六次失败。修复版在每次失败后
  拒收错误字节，耗尽重试后返回 I/O 错误。原版在首个失败时即误收
  4096 字节。原函数测试在 ASan/UBSan 及 ARM32 QEMU 下修复版均
  25/25 通过。模拟只验证错误处理，存储可靠性仍未闭环。

## 2027-01-01 并发转码时的 eMMC 外设优先级候选

同一 OneCloud S805、5.15.79-meson、64 MiB CMA、v0.6.61 基线。
正式模块一次普通缩放中，2949 次 MMC 读命令里有 73 次
`RXFIFO_FULL`，来自 53 笔系统预读，最终均重试成功。73 次都落在
缩放交付期间，其中 67 次与 P 帧命令重叠。未继续无保护的压力对照。

候选沿用[厂商 SDHC 驱动的可选设置](https://github.com/hardkernel/linux/blob/5aed95d35d252cafc75ce613a3a0052285662de2/drivers/amlogic/mmc/aml_sdhc_m8.c#L471-L484)，
在使用 GE2D 的解码会话启动时提高 DMC 外设通道 AM7 的优先级，启动失败
或停机时撤销本会话的修改。原始分块直通不触碰该寄存器。另测缩短 GE2D
突发读取与调整水平分段，交错各四轮，缩放时间中位数每帧少 0.26 ms，
编码阶段却多用 65 ms，未采用。保留的候选仅替换解码模块，SHA-256
`2fecccaff3cf889052d7f205e585477999e0676abae430b6374762201be3a1cd`。
编码、GE2D、运行时均为正式模块，时钟、搜索范围、QP 和重试次数不变。

- 使用正式共享启动器、GStreamer 和同源 HEVC Main 1080p30 合成片。
  各批持续持有 8 MiB DRM 缓冲。两轮并发读取共 5400 次 MMC 读命令
  完整配对，其中 1586 次在缩放交付和 P 帧编码重叠时发起，FIFO 满、
  命令错误、块层错误和追踪丢失均为零。1536 次定向读取均匹配参考。
  其余七轮只采集存储错误事件，均未触发。样本不足以证明长期零错误。
- 主机 FFmpeg 独立解码全部 9 轮、3720 帧，相对 PTS 逐帧一致。
  3480 帧缩到 720p，最低 Y/U/V PSNR 为 38.66/37.02/37.30 dB。
  另 240 帧同尺寸直通，GE2D 帧数为零，最低为 37.51/33.89/34.13 dB。
- 不加定向读取时，8 秒缩放五轮中位耗时 7.485 s，60 秒缩放单轮
  38.392 s；此前同源正式模块无块层报错的四轮短片和一轮长片分别为
  7.368 和 37.258 s。首帧命令到末帧 IRQ 分别为 4.592 和 34.288 s，
  历史为 4.518 和 33.043 s。长片两次解码交付之间的空闲累计从
  1.146 增至 2.089 s。对照跨时段，无法把差异全部归因于优先级设置。
  **尚未通过转码性能无回退验收。**
- 设备已恢复正式模块，AM7 读回原值，编解码引用与帧池归零，恢复
  定时器停止。五项服务正常、两处 HTTP 200、根分区可写、ext4 错误零，
  未新增块层 I/O 错误。再次核对完整系统文件与官方包一致。主机
  `make test`、ARM 内核与模块构建及补丁一致性检查通过。未发布或
  持久部署。原始追踪和视频仅在本地私有归档保留。

## 2027-01-01 720p 编码参考帧和 HEVC 收尾

同一 S805、Linux 5.15.79-meson、64 MiB CMA、v0.6.61 基线
（`119f5c0`）。两侧均使用上一节的 AM7 保护和正式 GE2D 模块。共享
启动器、GStreamer、4 Mbps 请求、GOP 60、搜索和量化策略、时钟不变。
各批串行执行，持续持有 8 MiB DRM 缓冲。最终候选解码、编码模块
SHA-256 前 16 位为 `996eae0f62fb3e05`、`f3b1773719d65787`。

- 1080p30 HEVC Main 缩到 720p 后编码为 H.264。解码帧池从 6 槽
  增到 7、8 槽，短片各两轮编码阶段中位耗时 4.831、4.834、4.825 s，
  保留 6 槽。编码器私有参考帧分块对 P 帧等待更有效。选用 32×32，
  每个参考面的亮度和色度分别对齐至 736、384 行，两个面合计多用
  96 KiB，输入与可见尺寸不变。单独交错比较线性与分块各四轮，
  稳态 P 帧等待中位数 8.861→7.368 ms，整段 7.911→7.864 s。
- 前五轮长片都在约第 1522 帧发生交接停顿。提交结束标记时临时
  申请两页 CMA，最慢一次耗时 449 ms。其余四轮分配仅 0.55–1.27 ms，
  仍有持锁等待。现在 STOP 在输入提交结束后复用容量足够的暂存区，
  不足时保留原分配路径。HEVC 由固件报告 EOS，提交成功后不再持有
  队列锁等待中断静默。排空期间拒绝重复 STOP 和提前 START，保留
  分辨率切换的恢复处理。其他编码格式的停机等待不变。
- 最终以仅 AM7 保护为对照，8 秒样片交错各三轮，60 秒样片各一轮。
  首幅画面命令到末帧 IRQ 的耗时分别为 4.764→4.550 s 和
  35.671→34.221 s。含容器启动和收尾的整段分别为 7.806→7.581 s
  和 40.426→39.128 s。排除前 30 帧后，长片 1741 个 P 帧命令至
  IRQ 中位数 9.008→7.526 ms。缩放完成到编码命令的最大间隔
  150.561→13.799 ms，超过 100 ms 的帧数 4→0。另一次候选长片
  最大间隔 37.874 ms，两轮均没有在编码中途申请两页 CMA。
  缩放仍是瓶颈，编码器稳态空闲中的转换等待从 16.02 增至 17.25 s。
- 两轮并发直读配对 4246 次 MMC 请求，926 次发起时缩放和 P 帧编码
  同时进行。1536 次定向读取内容一致，未捕获 FIFO 满或 MMC 错误。
  早期探针有一轮追踪覆盖，排除后增加追踪容量重测。全部有效实验
  48 轮共 24000 帧，最终模块占 12 轮、6000 帧，包含两种分辨率的
  HEVC 直通和 H.264 缩放。主机 FFmpeg 解码后逐帧相对 PTS 一致，
  最终模块最低 Y/U/V PSNR 为 32.95/33.89/34.13 dB。H.264 缩放
  和 HEVC 1080p 直通触及 QP 32，码率超过目标，不作码率达标结论。
- 较早无保护的 60 秒样片曾耗时 37.258 s。跨时段的启动与系统负载
  波动较大，无法据本次结果确认相对在役版本无回退或长期无错误。
  ARM 构建、补丁一致性和 481 项主机测试通过。未改启动内核，测试后
  还原在役模块与 AM7，释放预留，五项服务与两处 HTTP 正常，ext4
  计数为零，系统文件复核无差异。未发布候选，原件仅保留在私有归档。

## 2027-01-01 GE2D 缩放与解码供帧间隔

沿用上一节的 AM7 保护、720p 分块参考帧和 HEVC 收尾改动。S805 上用
1080p30 HEVC Main 转 720p H.264，转码期间预留 8 MiB DRM，时钟不变。
仅对 3:2 缩放的亮度试验缩短滤波器，保留色度采样、相位和排空规则。
临时 GE2D 模块 SHA-256 前 16 位为 `9808638f77a22e48`。

- 四抽头基线排除前 30 帧后，亮度和色度命令至 IRQ 中位数分别为
  13.566 和 3.411 ms。两次写系数各 0.013 和 0.036 ms，两次命令
  处理之间为 0.016 ms。三抽头保留首样本重复，两抽头把中间两个
  系数前移并取消重复。四组各四幅图案覆盖 NV12、NV12M、NV21M、
  底部裁剪、MMAP 和 DMA-BUF，两种方案的可见 Y/UV 均与基线逐字节一致。
- 两种方案分别与四抽头交错各测三轮 240 帧，再各测一对 1800 帧。
  从首幅命令到末帧 IRQ，三抽头短片中位数 4.519→4.476 s，长片
  35.073→35.656 s。两抽头短片 4.667→4.722 s，长片
  34.934→35.073 s。两抽头长片每帧转换均值 18.162→17.862 ms，
  但排除前 30 帧后，相邻转换间隔累计 2.172→2.873 s，稳态耗时
  34.348→34.519 s。两组长片启动均变短，整段耗时不能单独证明收益。
  两个实验配置均未采用。
- 新增默认关闭的 `pool_picture_ready` 事件，在帧池锁内记录画面入队。
  最终解码模块 `679bffda5c8d1950` 配合正式 GE2D 重测两轮 240 帧。
  排除各自前 30 帧，420 个相邻转换间隔共 454.404 ms，画面入队前
  占 424.472 ms（93.4%），入队后至选中缓冲占 29.932 ms。前者包含
  解码、重排与中断处理，不能据此归因于单独的 DDR 或某一硬件单元。
- 共 22 轮 11520 帧转码，全部 GE2D 直接写入、编码直读，无 CPU 帧复制。
  主机 FFmpeg 逐帧复核相对 PTS 全部一致，最低 Y/U/V PSNR 为
  38.62/36.99/37.29 dB。追踪无覆盖，未捕获 FIFO 满或新增 MMC 错误。
  恢复 v0.6.61 后复核系统文件，缓存与直接读取均匹配参考，3327 次
  MMC 读取全部配对。五项服务及两处 HTTP 正常，未发布或持久部署。

## 2027-01-01 HEVC 缩放与解码中断延迟

S805、Linux 5.15.79-meson，沿用 AM7 保护、分块参考帧和正式 GE2D。
单路共享转码，1080p30 HEVC Main 缩至 720p H.264，4 Mbps，预留
8 MiB DRM 缓冲。每轮使用统一单调时钟，排除前 30 帧。解码中断延迟
从硬中断入口计到对应线程被调度，剔除片尾通知。编码稳态从第 31 个
画面命令计到最后一帧 IRQ。整段包含容器启动、媒体检查和收尾。

- 初始两轮共 420 个稳态样本。20 次中断落在 CPU 0 正执行
  `dbs_work_handler` 的区间，全部等待超过 1 ms。四核共用
  `ondemand` 策略，调频时临时切换到晶振。会话级试验分别申请
  600 和 1008 MHz 的下限。600 MHz 未缩短短片稳态。1008 MHz
  的两对长片稳态分别缩短 0.169 和 0.362 s，含启动的整段均变慢。
  首对伴随文件回传，第二对在回传结束后调换顺序测量。
- 最终改为仅在对应尺寸的首个切片提交后续期。使用内核频率 QoS，
  不改调频器、最高频率、编解码器时钟或 IRQ 亲和性。申请失败仍可解码。
  单次请求影响整个 CPU 集群，功耗未测。开发构建与仓库构建的解码模块
  SHA-256 前 16 位分别为 `6ec87a5844b4a533`、`65cdf3f49d05394f`，
  构建路径不同，`.text` 一致。
- 开发构建与仅增加帧入队追踪的对照交错各三轮 240 帧。每轮中断延迟
  P95 的中位数 2.362→0.085 ms。六轮中每侧 630 次稳态中断，超过
  1 ms 的次数 63→6。稳态耗时中位数 4.010→3.872 s，整段
  7.387→7.286 s。另测 240 帧原尺寸分块直通，CPU 下限保持 96 MHz。
- 最终 1800 帧各一轮，稳态 34.289→33.413 s，中断延迟 P95
  1.906→0.240 ms，最大值 72.030→14.385 ms。等待画面入队累计
  1.881→2.174 s，说明供帧仍有空闲。首次解码中断出现在启动后
  3.960 和 8.641 s，此时尚未申请下限。含启动整段 39.687→43.337 s，
  尚无端到端提速结论。采样最高温度分别为 57.2 和 60.9°C。
- 仓库构建暂停读取输出约 2.5 s，第 90 帧停顿时下限恢复到 96 MHz，
  恢复消费后重新升至 1008 MHz，完整交付 240 帧并撤销请求。另一次
  开发构建并发直读 768 次内容匹配，配对 5497 个 MMC 请求，424 次发起时
  缩放与 P 帧编码重叠，未捕获 FIFO 满或 MMC 错误。未发布或持久部署。
- 23 轮共 14880 帧，主机 FFmpeg 复核帧数与逐帧相对 PTS 一致。
  其中 14640 帧缩放最低 Y/U/V PSNR 为 38.62/37.03/37.29 dB。
  直通片实际约 5.50 Mbps，未达到
  4 Mbps 目标。主机 484 项测试、ARM 构建与补丁一致性检查通过。
  恢复 v0.6.61 模块和原 CPU 策略后，系统文件缓存读取与直接读取
  均匹配参考，3733 个 MMC 请求全部配对，五项服务及两处 HTTP 正常。

## 2027-01-01 共享转码启动时的探测输出缓冲

S805 上使用同一组开发模块、8 MiB DRM 预留与官方 FFmpeg 工具，分别
对照新旧启动器。ffprobe 通过 AVIO 输出 JSON，FFmpeg 合并包大小报告的
写入，关闭横幅和进度。对大段 ASCII 日志先检查错误关键词，可能命中
或含非 ASCII 字符时仍用原规则核对大小写和单词边界。无需缓存历史结果。

- 单独测量启动前检查，60 秒片交错各三轮。从 Python 计时入口到就绪的
  中位数 2.926→2.561 s。接收并处理探测结果和预算报告的两个 Python
  线程各自 CPU 时间中位数为 458→96 ms、514→165 ms。两线程并行，
  省下的 CPU 时间不能直接折算成启动耗时。
- 1080p30 HEVC/AAC 缩至 720p H.264，视频流直接交给测试端，按相反顺序
  各跑两组。60 秒片新旧各两轮，从 Python 启动至首次 CAPTURE 完成
  分别为 4.023→3.720 s、3.674→3.161 s。中位数 3.848→3.441 s。
  8 秒片各六轮，中位数 2.245→2.229 s。短片的改善很小。
- 计入 `docker exec` 后，长片到首帧中位数 4.323→4.277 s，整段
  38.370→38.555 s。短片到首帧 2.781→3.032 s，整段 7.608→7.880 s。
  包含各轮启动波动，尚无整段提速结论。OpenList 在容器内直接启动
  Python，本轮没有计量应用首段，也未测试 HLS 音频输出。
- 16 轮共 10080 帧，主机用官方 FFmpeg 独立解码，帧数及逐帧相对 PTS
  一致。两侧最低 Y/U/V PSNR 均为 38.62/37.00/37.29 dB，同一输入的
  AAC 清单与源文件摘要一致。486 项主机测试通过。追踪无覆盖，未捕获
  FIFO 满或新增块层读错。恢复 v0.6.61 及原 CPU 策略后，系统文件缓存
  与直接读取均匹配参考，10159 次 MMC 请求全部配对。未发布或持久部署。

## 2027-01-01 Rust 共享启动器与 OpenList 对接

ARMv7 hard-float 静态启动器 SHA-256 为
`5a4df70536b481f377878a6c0cf105579bf06be0752dcd604e2f68d943620aff`。
沿用前一节的开发模块和 8 MiB DRM 预留。在 S805 的 Alpine 容器里，
对 8 秒缩放、原尺寸直通和 60 秒缩放三种输入，新旧入口传出的
GStreamer 参数列表、音频清单内容和帧数相同。文件独立校验改用
同一原生程序的标准输入模式，OpenList 仍自行打开文件并检查文件身份。

- 1080p30 HEVC Main 缩到 720p H.264。短片交错各三轮，启动到首次
  CAPTURE 完成的中位数 2.512→1.311 s，含测试容器调用的整段
  7.946→7.073 s。60 秒片各一轮，启动到首次 CAPTURE 完成
  4.494→3.924 s，含容器调用整段 40.086→45.790 s。长片没有整段
  提速结论。另测原尺寸直通 240 帧，GE2D 计数为零。
- 在现有容器里临时运行修改后的 OpenList 转码包 ARMv7 测试程序。
  共享生产、启动前独立摘要和结束后复核均使用 Rust，进程事件没有
  Python。8 秒 HEVC/AAC 样片生成 4 个 HLS 分片和 ENDLIST，
  240 帧视频相对 PTS 一致。对齐 AAC 延迟后 384000 个采样与参考
  一致，尾音完整，音画时钟误差为零。这是转码包集成测试，未替换服务镜像。
- 以上 10 轮独立解码 5520 帧，其中 Rust 入口 3000 帧，最低
  Y/U/V PSNR 为 37.51/33.89/34.13 dB。帧数与相对 PTS 全部匹配。
  1080p 直通样片实际约 5.50 Mbps，高于 4 Mbps 请求。未捕获 FIFO 满或
  新增 MMC 错误。恢复在役模块与 CPU 策略后，系统文件与参考匹配，
  7375 次读取全部配对。未发版或持久部署。

## v0.6.62 Rust 启动器与 OpenList 联合部署

- 驱动主分支与标签的 ARM 运行包、源码包均逐字节一致。正式包先配合
  OpenList `onecloud-v4.2.10-5` 在独立容器中试运行。HEVC 直通、缩至
  720p、顶部裁剪回退 GE2D 分别交付 240、240、24 帧。随后恢复旧模块，
  校验回退包，再一起切换运行包和镜像。发布包内 Rust 程序 SHA-256 为
  `3b44ced945dda557ffe6a822373c10986b9a17cd36c9f6efd8f7baf8f15e0fa4`。
- 正式安装后通过 OpenList API 发起 1080p30 HEVC/AAC 转码，临时允许
  MP4，2 秒分片，4 Mbps 请求，每批持续持有 8 MiB DRM 缓冲。从请求到
  取回全部分片，8 秒原尺寸直通三轮为 8.595、8.235、6.766 s，缩放至
  720p 一轮为 6.607 s。60 秒直通一轮为 34.461 s。短片未达到 1.3×。
  全局空闲 CMA 最低为零，未证明长期余量或多路稳定性。
- 五轮共 46 段、2760 帧，均有 ENDLIST 和完成状态。主机独立解码确认
  相对 PTS 一致，最低 Y/U/V PSNR 为 37.05/33.85/33.80 dB。对齐 AAC
  延迟后 PCM 逐样本一致，音画时钟误差为零，尾音完整。直通输出约
  5.37–5.50 Mbps，缩放约 3.96 Mbps。首次三轮捕获九次原生程序执行，
  无 Python 进程启动。普通 FFmpeg 的 MKV、TS 和 HEVC 短片解码各平面
  精确匹配，12 帧硬转码最低 Y/U/V 为 44.73/43.62/42.71 dB。
- 试运行和正式 HLS 追踪未见 FIFO 满或新增 MMC 错误。设置与测试挂载
  已恢复，CPU 调频策略及下限还原，设备引用和帧池归零，ext4 错误计数
  为零。模块及镜像身份、回退信息见[部署快照](rollout-status.md)。

## 2027-01-01 驱动实验 · GE2D 亮度成对缩放

- 在 `5.15.79-meson`、v0.6.62 上临时换模块，沿用同一发行镜像里的原生
  启动器、GStreamer 和官方 FFmpeg。每批保留 8 MiB DRM 缓冲。输入为
  1080p30 HEVC Main/AAC MP4，测到 H.264 视频 TS 输出，未经过 HLS。
  GE2D 源文件 SHA-256 为
  `88c0ce5c76936d56b0f2c749afffe18b389ab8a0931d4a210591f38498c7dc7d`，
  候选模块为 `2a39d33255c0095ccd0b43d062daa98df5c3164beff7ea71411a1dad0958fadc`。
- 只对 BE64 NV12 从左上角 1920×1080 缩至小端 NV12 1280×720 的无变换
  亮度面启用。每三个字节经纵向滤波后由矩阵输出两个样本。四种图案
  含随机纹理，选定通道顺序的 Y、UV 与原路径逐字节一致。
- 首轮实验模块对照中，8 秒片各四次，转换均值的中位数由每帧 17.49
  降至 8.53 ms，进程用时中位数 6.768 → 6.688 s。去掉实验开关后，
  预热一次，交错加载在役和候选 GE2D 各四次。每帧 17.73 → 8.86 ms，
  编码区间（工作、排队及空闲之和）4.486 → 4.264 s，整段 7.125 →
  6.593 s。实验模块 60 秒片各两次，编码区间 33.029 → 32.705 s，
  整段 37.308 → 35.862 s。长片分组有波动，不能将转换节省直接折算到整片。
- 原尺寸直通四组各四次。32×32 共享面和 1008 MHz CPU 下限均未稳定
  提速。提前申请帧池使首次格式通知到首幅就绪中位数 214 → 142 ms，
  但会在客户端完成协商前占用帧池。三项均只作实验。
- 含预热和并发读盘共 40 轮 15840 帧，主机逐帧复核帧数和相对 PTS，
  最低 Y/U/V PSNR 为 37.51/33.89/34.13 dB。候选模块下两轮缩放及一轮
  直通共校验 2304 次 eMMC 直接读取，未见 FIFO 满或新增 I/O 错误。
  各批恢复在役模块、时钟及调频策略，引用和帧池归零，服务正常。
  未发版或持久部署。

## v0.6.63 GE2D 亮度成对缩放正式包部署

- main 和标签 `0bf7a4df7cab7a4175cb5bbd4ff375586b18570c` 的 CI 全部通过，
  运行包及源码包逐字节一致。运行包 SHA-256 为
  `9de15eab79f1616e3be313327f1892524f71bf175810205de32c152ec8e150f6`。
  GE2D 模块 SHA-256 为
  `2a39d33255c0095ccd0b43d062daa98df5c3164beff7ea71411a1dad0958fadc`。
  编解码及 runtime 模块、Rust 启动器与 v0.6.62 保持逐字节一致。
- 正式包先在独立容器临时试运行，直通和 720p 缩放各 240 帧、
  顶部裁剪回退 24 帧。主机独立解码确认帧数、几何、相对 PTS，
  最低 Y/U/V PSNR 为 37.51/33.89/34.13 dB。随后恢复在役模块。
- 2027-01-02 05:38:30 UTC 接受热部署。安装后真实 OpenList HLS
  持续保留 8 MiB DRM 缓冲，1080p30 HEVC/AAC 输入，4 Mbps 请求、
  2 秒分片。8 秒原尺寸直通一轮 9.085 s，缩至 720p 两轮
  6.497、6.260 s，60 秒原尺寸直通一轮 34.163 s。共 42 段、
  2520 帧，最低 Y/U/V PSNR 为 37.05/33.85/33.80 dB，相对 PTS
  一致，AAC 延迟对齐后 PCM 逐样本一致，音画时钟误差为零，尾音完整。
- 官方 FFmpeg 8.1.3 的 MKV、TS、HEVC 解码各平面精确匹配，
  12 帧硬转码最低 Y/U/V 为 44.73/43.62/42.71 dB。OpenList 容器身份、
  启动时间、镜像、配置、FFmpeg/ffprobe 及原生程序哈希均未变。
  系统未重启，启动文件、固件、时钟和调频策略保持原样。
- 测试规则与挂载已恢复，引用和帧池归零，五项服务及 HTTP 正常，
  ext4 错误为零，没有新增 MMC I/O 错误或 FIFO 满。保留旧整包及
  设备外回退快照，独立回退计时器已停止。短片尚未稳定达到 1.3×，
  全局空闲 CMA 最低为零，多路和长期余量仍未验证。

## 2027-01-02 HEVC 输入扫描与 S805 工作区缩减

在 v0.6.63 上临时替换解码模块，仍使用 `5.15.79-meson`、64 MiB CMA、
同一发行镜像、官方 FFmpeg 和原生启动器。每批持续保留 8 MiB DRM
缓冲。没有修改 OpenList、FFmpeg、GStreamer、编码参数或硬件时钟。
候选代码提交为 `a1a10a0dd6fa9e057b39d1340e51f50e2c44b943`，解码模块 SHA-256 为
`6995e4f203b48fc62a9681d866e95551a244461343e0566349f2430f1cdf8970`，
对应 `codec_hevc.c` 和 `hevc-sps.h` SHA-256 分别为
`58beb54e88fda66cddbbf46fec88b70a16e74fe4b3cd8040868270fb88973507`、
`77b87fae5d2c47c24c6a291b4336053a82c63eb4146e2d4de41f0956c9655626`。

- 查找下一处 Annex B 起始码时，先用内核 `memchr` 定位零字节，再检查
  相邻字节。参数集、边界、错误处理和锁的范围保持原样。实际 ARM 内核
  `memchr` 是逐字节实现，不能套用主机 glibc 的向量化结果。实验模块
  原尺寸 240 帧交错各三轮，扫描累计耗时中位数 28.167→16.969 ms；
  720p 缩放各四轮为 26.378→17.616 ms，分别减少 39.8% 和 33.2%。
  60 秒原尺寸片，扫描与紧凑工作区组合各两轮，扫描 380.227→240.196 ms，
  编码区间 29.094→28.760 s，含启动整段 32.818→34.045 s。启动与调度
  波动仍大，不能认定完整转码稳定提速，也不能把扫描节省量直接当吞吐收益。
- 仅 S805 删除工作区中未寻址的 DBLK_DATA2 和 MMU_VBH 间隔，保留所有
  使用区域的大小和对齐，移动 MPRED/RPM 地址并按实际分配大小释放。
  分配从 1472 KiB 降至 896 KiB，每会话少占 576 KiB CMA。单独测试该
  改动时，原尺寸分配耗时中位数 8.373→2.967 ms，缩放为
  5.534→2.314 ms。其他芯片版本保持原布局。这是工作区节省量，
  不代表全局空闲 CMA 或长期余量已经得到保证。
- 将扫描移到锁外虽然降低持锁时间，但原 IRQ 等锁累计仅约毫秒级，
  未确认稳定整片收益；不采用。先裁尾再手动清零的缩放实验中，保留页
  清零耗时 21.248 ms，原分配为 8.464 ms；不采用。正式候选仅保留
  扫描与工作区两项改动，没有实验参数或统计接口。
- 仓库候选与在役模块各测七组普通 HEVC 解码，帧数和相对 PTS 一致，
  候选与旧版的 220 帧 NV12 SHA-256 全部一致。其中 CTU32/64 三 slice、
  small、854×480 crop、1080p 和顶部裁剪共 196 帧精确匹配软件参考。
  **CTU16 三 slice 的 12 帧样片有 10 帧像素误差，旧版和候选完全相同**；
  这是本轮新发现的既有缺陷，不能据此宣称 CTU16 多 slice 内容验收通过。
  官方 FFmpeg 7.0.2 与 8.1.3 的软件解码逐帧 SHA-256 相同，确认不是
  软件参考版本差异。缺陷尚未定位和修复。
  候选主动终止后重新转码 240 帧通过，并发 eMMC 直接读取两轮共
  1536 次逐页 SHA-256 匹配，没有捕获 FIFO 满或新增 I/O 错误。
- 包含被否决的实验，共 53 轮、28320 帧，主机独立解码复核帧数和逐帧
  相对 PTS。最低 Y/U/V PSNR 为 37.05/33.85/33.80 dB。最终仓库二进制
  八轮 3480 帧通过，覆盖原尺寸直通、缩放、停止重开、并发读盘和
  1800 帧长片。最终长片旧版/候选整段为 34.915/32.629 s，编码区间为
  29.477/29.705 s；结合此前相反的波动，仍无稳定整片或编码区间提速结论。
- 主机 `make test` 的 487 项测试通过，ASan/UBSan 覆盖两种布局的实际
  设置和 RPM 读取函数、分配失败及边界，
  ARM 构建与补丁同步检查通过。各批恢复 v0.6.63，引用和帧池归零，
  CPU 策略、容器身份与启动时间保持原样，五项服务和 HTTP 正常。
  原件保留在校验后的本地归档，无公开下载入口。未发版或持久部署。


## 2027-01-02 CTU16 与官方参考解码器复核

**更正上一节的缺陷判断**：原 CTU16 三 slice、320×192 的 12 帧样片，
在役 v0.6.63 的可见 NV12 与官方 HM-16.24 参考解码结果逐字节完全一致。
先前将 FFmpeg 软件参考差异解释为驱动缺陷不准确。FFmpeg 7.0.2 和
8.1.3 的软件解码在十幅图、合计二十个色度样本上与 HM 不同，最大差值
为 7；亮度面一致。这只说明该样片的参考差异，不扩大为任意 HEVC 的结论。

HM 来自官方 JVET 仓库的 HM-16.24 标签，提交
`fd452ecd7a0bbeb0dffb0121050416d091f3d6fb`。主机 ARM64 构建仅去掉
x86 编译选项并选择标量源文件，全部 C++ 与头文件保持原样。输入经过
无重编码的 Annex B 转封装，输出按显示顺序与 NV12 全平面比较。
libde265 1.0.15 在争议样本上也与硬件一致，但在其他位置有自己的差异，
所以本轮以官方 HM 为这些 CTU 样片的参考。

仓库最终二进制复验十组、188 帧，全部可见 NV12 SHA-256 与逐帧相对 PTS
通过。CTU16 共 90 帧：原三 slice 小片 12 帧、320×192 单 slice 30 帧、
854×480 三 slice 裁剪 24 帧、1920×1080 三 slice 24 帧；另有 CTU32/64
各 12 帧。这 114 帧以官方 HM 为参考。其余 small、crop、1080p 和顶部裁剪
共 74 帧仍精确匹配软件 FFmpeg。每批持有 8 MiB DRM 缓冲，随后恢复
v0.6.63 的模块、CPU 策略、容器和服务。没有捕获新增 MMC 错误。


缓存重置、调整运动向量寄存器顺序、SAO scratch 间距和局部强制时钟等
实验没有消除与 FFmpeg 的差异，均未纳入正式驱动。最终模块恢复为
`6995e4f203b48fc62a9681d866e95551a244461343e0566349f2430f1cdf8970`，
保留此前扫描与工作区两项性能优化。OpenList、官方 FFmpeg、GStreamer、
固件、启动内核和硬件时钟频率没有修改。


## v0.6.64 HEVC 扫描、工作区与 CTU16 验收部署

- main 与标签提交 `be7ca7ed1de847d0ca142af9273d810df012fee2` 的 CI 全部通过，运行包和源码包
  均逐字节一致。运行包 SHA-256 为
  `44c15e6c3b1be131362ee5b80e5462e1dcd4d66ca68cbead3ed09a4135fc1d20`，解码模块 SHA-256 为
  `c5153c01969093aea469b49bdf4d36bc7aa020f0053f62988e23da504beed3ea`。仅解码器实现改变，编码器、GE2D、runtime 模块以及原生
  启动器与 v0.6.63 保持原样。
- 实际发行模块试运行的直通、720p 缩放和顶部裁剪回退共 504 帧，通过
  独立解码、质量与相对 PTS 检查。顶部裁剪首轮因漏上传测试素材退出，
  已恢复在役模块、补齐素材并仅重跑该项。另十组普通解码共 188 帧通过，
  CTU16 的 90 帧与官方 HM-16.24 全平面逐帧 SHA-256 精确一致。
- 2027-01-02 11:07:19 UTC 确认热部署。真实 OpenList HLS 每批持有
  8 MiB DRM 缓冲，1080p30 HEVC/AAC 输入、4 Mbps 请求、2 秒分片。
  8 秒原尺寸直通为 8.058 s，两轮缩至 720p 为 6.537、6.583 s，
  60 秒直通为 34.690 s。共 42 段、2520 帧，最低 Y/U/V PSNR 为
  37.05/33.85/33.80 dB，相对 PTS 一致。对齐 AAC 延迟后 PCM 逐样本
  一致，音画时钟误差为零，尾音完整。全局空闲 CMA 最低仍为零，
  不构成持续余量或短片稳定 1.3× 的证明。
- 安装后的普通 FFmpeg MKV、TS、HEVC 解码各平面精确匹配，12 帧
  H.264 硬转码通过。另复验十组、188 帧普通解码，CTU16 的 90 帧
  再次与官方 HM 精确一致。最初 CTU16 缺陷判断已按上一节更正，
  没有针对错误的软件参考修改硬件像素或画质参数。
- OpenList 容器身份、启动时间、镜像和二进制未变；设置与测试挂载
  已恢复。没有重启、修改固件或硬件时钟频率。模块引用和帧池归零，
  根分区 RW、ext4 错误为零，五项服务及 HTTP 正常，没有新增存储
  错误。旧脚本固定要求历史 I/O 错误数为二，日志环滚动后不再成立；
  已改为核对当前实际存储错误。独立回退计时器已停止，保留已校验的
  v0.6.63 整包和设备外备份。原件在本地校验归档，无公开下载入口。


## 2027-01-02 编码器参考面普通页验证

实现提交 `5506b1ecf00f516a1e74bc6c3f8ef6f3f4e19daa`，实机为
OneCloud S805、Linux 5.15.79-meson、64 MiB CMA。在役对照为
v0.6.64。正式候选编码模块 SHA-256 为
`8c373330889c5a199bd3310361ecc6d885bc9fa8673212713e2e515c65e9d260`，
build-ID section SHA-256 为
`b026b6d52690a212b8591d6ee04b81687b005ddeab96296bceb3cdd0db8d09a7`。
实验计量模块仅增加原分配/普通页选择和只读统计，不随正式实现发布。

- 仅已有的 tiled FULL 私有参考面尝试普通连续页。Y、UV 分别分配并
  映射，降低单块连续内存要求；保持参考数量、Canvas 布局和完整清零。
  没有 CPU 映射，硬件停止后才解除 DMA 映射和释放。任一平面失败均
  回退 coherent；普通输入、SW_MIX、JPEG 保持原路径。首次整帧普通页
  原型在 1080p 回退，最终实现采用分平面方案。准入预算仍保留 CMA
  回退成本，不能按实验命中率降低安全预算。
- 每批持有 8 MiB DRM。8 秒 HEVC/AAC、4 Mbps 请求的原尺寸和 720p
  缩放，各按旧/新/新/旧交错两轮。候选每轮两张参考面均命中普通页。
  参考面分配耗时中位数分别为 24.061→10.623 ms、30.186→13.380 ms。
  追踪的 CMA 申请峰值（不含提前持有的 DRM）分别为
  41.426→35.449 MiB、35.445→32.711 MiB；减少量为
  5.9766/2.7344 MiB。这是 CMA 申请转移到普通内存，不能当成总 RAM
  节省量，也不能直接当成全局空闲 CMA 增量。
- 原生视频 TS 链路的短片整段中位数分别为 6.189→5.559 s、
  6.349→6.002 s；编码区间分别为 3.927→3.797 s、4.427→4.216 s。
  每种分辨率仅各两轮，启动和调度有波动。这些计时不包含真实 HLS
  请求、分片交付和音频，不能据此宣称完整应用稳定提速或达到 1.3×。
- 60 秒原尺寸片另按旧/新/新/旧四轮。整段中位数为
  33.708→31.781 s（耗时减少 5.72%），编码区间为
  29.627→28.438 s（减少 4.01%）。1770 个 P 帧的提交至 IRQ 时长，
  每轮中位数的中位数为 13.917→13.163 ms，p95 为
  15.018→13.811 ms；追踪无丢失。地址和内存分配改变后的硬件等待
  有改善，但尚不能据此确定 DDR bank/通道机制。两轮候选的全局
  空闲 CMA 最低均为零，持续余量仍未解决。
- 分平面方案的短片/长片对照和最终二进制重开/并发读取共 15 轮、
  9840 帧，独立软件解码、全平面 PSNR≥30 dB、逐帧相对 PTS 和
  完整尾帧通过；候选占 9 轮、5280 帧。最低 Y/U/V PSNR 为
  37.05/33.85/33.80 dB，其中最终无实验接口二进制验证了 720 帧。
  最终二进制主动终止后重新转码 240 帧，随后原尺寸/缩放并发 eMMC
  直接读取共 1536 次，逐页 SHA-256 匹配；过滤追踪没有 FIFO 满、MMC
  或块层错误。各批恢复 v0.6.64，引用和帧池归零，CPU 策略、硬件
  时钟、OpenList 容器身份/启动时间、五项服务和 HTTP 均正常。
- 主机 `make test` 的 488 项通过，ASan/UBSan 检查实际分配/释放函数的
  清零、裁尾、独立映射、映射失败/越界回退和部分分配回滚；ARM 完整
  构建与增量补丁同步通过。全局空闲 CMA 的采样低水位仍接近零，
  持续余量尚未解决。OpenList、官方 FFmpeg、GStreamer、Rust 启动器、
  固件、启动内核和时钟频率均未修改。原件仅本地保留，无公开下载入口。


## v0.6.65 编码器参考面普通页正式包验收部署

- main 与标签提交 `055f9af04b40ffc4521a136089289256e5fa49e8` 的 CI
  全部通过，运行包和源码包逐字节一致。运行包 SHA-256 为
  `ec2f380f18d29898f83e9296ee6caab2771d17202d045ab988353f405062ff46`，
  编码模块 SHA-256 为
  `534ec3e69ab0b991bb0f4a9ab98d00b46f38897a52bf368b8fb06c06702947c4`，
  build-ID section SHA-256 为
  `51ab49ef33906040d921f2029a07110a590c390002084aa1fd3d4b552c4d909c`。
  解码器、GE2D、runtime、Rust 启动器和工具与 v0.6.64 逐字节一致。
  本机构建使用另一 Rust 版本，实际发布和部署均采用 CI 资产。
- 实际发行编码器试运行的原尺寸、720p 缩放、顶部裁剪回退分别为
  240/240/24 帧，独立解码、全平面 PSNR≥30 dB、相对 PTS 与完整尾帧
  通过。首轮因验收包漏带 DRM 预留工具，在编码前退出并恢复旧模块；
  补齐后重跑上述三项。上传连接超时和暂存素材问题均发生在部署准备
  阶段，未作为驱动性能或像素失败处理。
- 2027-01-02 15:30:56 UTC 接受热部署。真实 OpenList HLS 每批持有
  8 MiB DRM，输入为 1080p30 HEVC/AAC，4 Mbps 请求、2 秒分片。
  8 秒原尺寸为 7.937741 s，两轮缩至 720p 为 6.174140/6.112237 s，
  60 秒原尺寸为 32.710542 s。共 42 段、2520 帧，独立复核每段字节
  与总文件 SHA-256、完整帧数和相对 PTS，最低 Y/U/V PSNR 为
  37.05/33.85/33.80 dB。对齐 AAC 延迟后的 PCM 逐样本一致，音画
  内容时钟误差为零，尾音完整。这些计时包含请求和完整分片获取；
  不作为更广码流的稳定吞吐保证。
- CMA 追踪无丢失。首次原尺寸短片有两次 765 页参考面申请，即普通页
  分配失败后回退 CMA；两轮缩放和长片没有参考面 CMA 申请。第二轮
  缩放还少了一次既有解码帧 CMA 申请，不能把它归为本次编码器改动的固定
  收益。此前交错对照的 5.9766/2.7344 MiB 节省量只在参考面普通页
  分配成功时成立，不能当作总 RAM 节省或持续空闲 CMA 保证。全局
  空闲 CMA 最低仍为零；两轮缩放约 1.296×/1.309×，短片尚未稳定
  达到 1.3×。准入预算仍计入完整 coherent 回退成本。
- 安装后普通 FFmpeg MKV、TS、HEVC 的 12/12/10 帧逐平面精确匹配，
  12 帧 H.264 硬转码质量与 PTS 通过。OpenList 容器、镜像、启动时间
  和二进制保持原样，测试设置与挂载恢复，模块引用和帧池归零，五项
  服务与 HTTP 正常。没有新增 FIFO、MMC、块层或 ext4 错误，没有
  重启或修改启动文件、固件内容与硬件时钟频率。独立回退定时器已
  停止，v0.6.64 整包与设备外实际快照均已校验保留。
- 实现和最终主机回归的 488 项测试、匹配 ARM 构建及补丁同步通过。
  原始比较、恢复、发行资产和安装内容在工作区外校验归档，仅本地
  保留，无公开下载入口。
