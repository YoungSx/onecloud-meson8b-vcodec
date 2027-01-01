# 玩客云 Meson8b V4L2 硬件编解码

[English](README.md) · [简体中文](README.zh-CN.md)

为玩客云 Amlogic S805（Meson8b）提供硬件视频解码与 H.264/JPEG 编码。
三个外部模块通过可移除的运行时设备树 Overlay，在 WanOS/HiNAS 原版
**Linux 5.15.79-meson** 上暴露标准 V4L2 Memory-to-Memory 设备，无需替换启动内核。

## 能做什么

| 路径 | 范围 |
| --- | --- |
| 解码 | H.264、HEVC Main 8-bit（含 tiles/依赖 slice）、MPEG-1/2、MPEG-4 Part 2、DivX 3.11 I/P、H.263、VC-1 Advanced（含隔行）、WMV3 Annex L、MJPEG 和独立 JPEG 已通过短样片的有界内容、尾帧与取消检查。早期语法的 WMV3 原流仍有像素误差。MPEG-1/2 场编码与其他尺寸、HEVC Main10 和长期参考未覆盖。 |
| H.264 编码 | Baseline/Level 4.0；固定 QP 或 VBR 目标；YUV/RGB 输入、DMA-BUF、多分片、SPS 裁剪/VUI。 |
| JPEG 编码 | 质量 1–100，全量程 YCbCr 输入，使用直接 V4L2 客户端。 |
| 转码 | 已部署一个解码会话加一个编码会话；已验收的 1080p 样片可在原 64 MiB CMA 内运行。共享 HCODEC 调度已通过两会话有界内容检查，吞吐与长稳仍待验收。 |

适配目标为**官方原版 FFmpeg**。OpenList fork 自动发现 V4L2 格式并串行使用
硬件；Docker 仍需映射设备。不提供 HEVC 硬编、Main10、H.264 Main/High/B 帧
编码、端到端零拷贝或实时吞吐保证。完整边界见[能力与验收](docs/validation.md)。

安装与回滚使用完整且校验过的运行包。在 `auto-be64` 模式下，共享启动器可把
未缩放的 H.264 和符合条件的固定 720p、1080p HEVC Main 8-bit 解码帧
直接交给编码器。1080p 直通也支持编码高度为 1088、仅裁掉底部八行的
视频。编解码两端都支持时，1080p 直通使用 64×32 分块，否则保留线性
布局。解码器支持紧凑帧池时，1080p 分块直通保留五个 CAPTURE 缓冲区，
只为交接额外分配三个物理槽，节省 6.5 MiB，码流要求的参考帧数不变。
其他通过准入的 HEVC 视频走 GE2D，普通 FFmpeg 会话保留 NEON。
设备在役版本、实测数据和能力边界见[部署快照](docs/rollout-status.md)。

## 快速开始

1. 获取[发行包](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases)，
   或在外部机器[交叉构建](docs/build.md)。
2. 阅读[安装与回滚](docs/installation.md)。包须匹配内核 ABI、板型及运行中
   设备树的 phandle；指南包含下载传输、安装前检查、内容验收、卸载和旧版回退。
3. 结束编解码客户端，使用新的备份路径安装：

   ```sh
   sudo python3 runtime-package/scripts/runtime-device.py check runtime-package
   sudo bash runtime-package/scripts/install-autoload.sh runtime-package /root/new-codec-state
   ```

使用包含对应包装器的 FFmpeg：

```sh
ffmpeg -nostdin -c:v h264_v4l2m2m -i input.mp4 -an \
  -c:v h264_v4l2m2m -pix_fmt nv12 -b:v 2M -g 30 output.mp4
```

默认 CAPTURE 数即可，无需板型专用缓冲调参。码率是 VBR 目标，低目标可能不可达；
原版 FFmpeg 未转发峰值/CPB 控件。[使用指南](docs/usage.md)包含设备枚举、JPEG
和其他输入；[FFmpeg 适配](docs/ffmpeg-compatibility.md)解释标准参数语义。

## 开发与维护

[文档目录](docs/README.md) · [架构](docs/architecture.md) ·
[构建](docs/build.md) · [故障排查](docs/troubleshooting.md) ·
[路线图](ROADMAP.md) · [CI/发版](docs/release.md) ·
[贡献指南](CONTRIBUTING.md) · [变更记录](CHANGELOG.md)

重新 clone 即可取得源码、固件、测试样片和精简验证记录。运行报告和私有备份
不进入 Git，提交要求见[仓库规则](docs/repository-policy.md)。Git 无法恢复的私有备份和精确
部署产物见[工作区迁移](docs/workspace-migration.md)。Linux 7.3.4 研究补丁仅通过
构建检查，尚未在板上启动。

代码按各文件 SPDX 使用 GPL-2.0/GPL-2.0+；见[固件来源与许可](docs/firmware.md)。
