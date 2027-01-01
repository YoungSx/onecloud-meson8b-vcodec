# 外部构建与源码补丁

目标为 ARMv7 hard-float 和原版 `5.15.79-meson`。在外部 Ubuntu 24.04
x86_64/ARM64 主机执行，不在约 990 MiB 的生产设备上构建。

## 从新工作区开始

```sh
git clone https://github.com/YoungSx/onecloud-meson8b-vcodec.git
cd onecloud-meson8b-vcodec
```

构建仅依赖仓库和脚本固定的公开输入，不依赖旧工作区路径、SSH或原机headers。
离线重建和精确部署二进制的保留方法见[工作区迁移](workspace-migration.md)。
构建/测试日志写入忽略的 `build/`，逐次报告放到 `build/reports/`；不得提交
输出日志、视频或临时部署脚本，详见[仓库规则](repository-policy.md)。

## 依赖与源码

```sh
sudo apt-get update
sudo apt-get install -y gcc-11-arm-linux-gnueabihf g++-11-arm-linux-gnueabihf \
  gcc-11-plugin-dev-arm-linux-gnueabihf build-essential flex bison bc \
  libssl-dev libelf-dev device-tree-compiler kmod curl xz-utils bzip2 \
  pkg-config shellcheck ffmpeg libgstreamer1.0-dev libglib2.0-dev
```

主机还需通过 rustup 安装稳定版 Rust、Cargo 和 ARMv7 musl 标准库。
锁定的依赖见 [Cargo.lock](../launcher/Cargo.lock)。从 Git 构建时首次运行
Cargo 需要联网。使用源码包离线重建时，先将包内的 `sources/` 复制到
`source/` 下，保留 `source/.cargo/config.toml`。在 `source/` 下运行
`CARGO_NET_OFFLINE=true bash scripts/build-shared.sh`。工具链和上述目标
标准库须提前安装。运行包打包脚本会构建静态启动器。

```sh
rustup target add armv7-unknown-linux-musleabihf
bash scripts/build-shared.sh
```

主机的 FFmpeg/ffprobe 用于生成测试输入和独立软解参考；与运行包中的
ARM FFmpeg 测试构建分别安装和验证。
主机 GStreamer 库用于验证共享入口文件名属性的真实解析，不需要硬件设备。

Linux 官方 5.15.79 tarball SHA-256 为
`cba39031dbc0eed0785b8afdc8c58cf23df83e47001b2354fa44486ae699c154`。
[Armbian 基线补丁](../baseline/0001-armbian-onecloud-5.15.79.patch)哈希为
`3d2b062d672124b798fd3379fd53a28ce8563e86528f9643306d6cfde415d33f`。
它重建 hzyitc/armbian-onecloud `ci-20221118-033748-UTC` 的源码线，Armbian
提交 `d01e3519a87ab6a3b8df3f71da81d7040137b49f`。

内核脚本额外传入 `userldflags=-static` 并检查 `bpfilter_umh` 无
`INTERP`，覆盖内核 `CONFIG_BPFILTER_UMH=m` 时其 Makefile 未加 `-static`
的问题，避免辅助程序依赖目标设备较旧的 glibc。
随后应用 [SDHC 完成修复](../baseline/0002-onecloud-sdhc-completion.patch)，
使命令、数据或就绪轮询失败时上报零传输字节，并在完成路径释放 DMA 映射；
单次 DMA 映射失败不影响后续请求；新请求先清除旧 pending 状态再启用中断，
避免尚未 SEND 就被旧事件完成并释放 DMA。原 Armbian 基线补丁保持不变。
`make test` 使用固定 Linux 源码中的实际 SDHC 与 MMC block 函数验证
25 个完成场景及两种 pending 中断竞争，包括接收 FIFO 满后重试成功和
耗尽重试的处理。测试无需下载内核或读取本机报告。有 ARM 交叉工具链和
`qemu-arm` 时同时运行 ARM32 检查。这不证明硬件读取内容或缓存一致性。
SDHC 在原配置中为内建驱动，使用该修复需要重新构建并启动内核；
运行包的模块安装不能应用它。该构建已于 12-26 正式部署，但启动失败
回退与完整硬件压力验收仍未完成。

## 一次构建

```sh
make test
JOBS=4 bash scripts/build-kernel.sh
JOBS=4 bash scripts/build-ffmpeg-test.sh
JOBS=4 bash scripts/build-v4l2-ctl.sh
make dtbo
```

内核脚本下载并校验固定源码，应用基线与当前 additive 补丁，使用
[原配置](../config/target-5.15.79-meson.config)完整构建 `vmlinux modules`，
然后构建外部模块和补丁目录，检查 vermagic、模块依赖、补丁/源码同步。
默认构建目录 `build/kernel/`。仅 `modules_prepare` 不生成 `Module.symvers`，
不能代替导出符号与依赖检查。原配置的 `CONFIG_MODVERSIONS` 未开启。

已有匹配的完整内核输出目录时，也可直接：

```sh
KDIR=/absolute/path/to/kernel-output make modules -j4
```

工具版本、源码哈希和选项固定在构建脚本。FFmpeg 默认为未修改的官方
源码测试构建，包含 H.264/HEVC M2M、AAC、HLS/MPEG-TS 和
文件/HTTP及官方h264_metadata过滤器；没有 HTTPS/TLS、libx264/libx265 或完整格式覆盖，保留生产
FFmpeg。v4l2-ctl 为静态 ioctl 工具。所有构建日志与产物位于忽略的
`build/`，CI 将上传交付归档。

只有复现明确 bug 时才使用 `bash scripts/build-ffmpeg-test.sh --bugfixes`：
它只应用 drain、缓冲/错误、逐包 KEYFRAME、空 LAST 和 CROPCAP/SAR 方向修复，
没有私有选项或峰值映射。产物记录
`BUILD_VARIANT`，运行包附 `FFMPEG_BUILD_VARIANT`；旧的私有码控实验
不再作为兼容或发布基线。详见 [官方 FFmpeg 适配](ffmpeg-compatibility.md)。

## 可选的官方 GStreamer 客户端

标准共享转码使用 GStreamer 的 V4L2 插件。动态源变化与最终排空同时发生时，
旧版 1.24.2 可能把旧源 LAST 当成整个流结束。官方 1.28.9 已修复该竞态，
本项目固定构建未修改的 1.28.10，使用独立 loader、库和插件目录。
默认运行包和 CI 构建不依赖此可选工具。

主机需要 Meson 1.4 以上、Ninja、pkg-config、Python 3，以及可在主机运行的
`glib-mkenums` 和 `glib-genmarshal`。准备独立 ARMv7 hard-float sysroot，
包含 libc 开发文件、GLib 2.64 以上、ORC 0.4.34 以上、libffi、PCRE2 和
zlib 的头文件、ARM 共享库和 pkg-config 文件。脚本只在该 sysroot 内安装
新构建的 GStreamer，不使用目标设备的文件。

`GST_DEPENDENCY_METADATA` 是以共享库 SONAME 为键的 JSON，例如：

```json
{
  "libglib-2.0.so.0": {
    "package": "libglib2.0-0t64",
    "version": "2.80.0-6ubuntu3.10",
    "source_url": "https://launchpad.net/ubuntu/+source/glib2.0/2.80.0-6ubuntu3.10",
    "copyright": "usr/share/doc/libglib2.0-0t64/copyright"
  }
}
```

为依赖闭包内每个非 GStreamer 库提供实际包版本、对应源码地址，以及
sysroot 内的版权文件相对路径，包括 libc loader、libgcc、GLib、ORC、
libffi、PCRE2、zlib。复用发行版依赖时，从已校验的软件包和其源码元数据
生成此清单，保留对应来源，避免混入宿主架构的库。版权文件引用的
`usr/share/common-licenses/` 正文也须在 sysroot 内，脚本会复制引用文本。

```sh
GST_SYSROOT=/path/to/armhf-sysroot \
GST_DEPENDENCY_METADATA=/path/to/dependency-sources.json \
JOBS=4 bash scripts/build-gstreamer.sh
build/gstreamer/gst-inspect-local --version
```

ARM 入口在 ARM 主机或设备执行；其他构建主机可通过 QEMU ARM 检查。
产物位于 `build/gstreamer/`，包括 `gst-local`、`gst-inspect-local`、依赖闭包、
四份固定 SHA256 的官方原始源码归档、版权文本、`BUILD_INFO.json` 和文件校验和。
它可作为单独工具归档交付。共享转码用 `--gst-launch /path/to/gstreamer/gst-local`
显式选择该客户端，原版 FFmpeg/ffprobe 仍通过各自参数指定。

流式共享入口另外需要原生 `meson8b-gst-stream` 启动器。使用
`GST_BUILD_STREAM=1` 运行同一构建脚本，会加入隔离 `gst-stream` 入口、
启动器源码、许可证和 provenance；四份上游 GStreamer 源码仍保持原版。
应用可通过 `--gst-launch /path/to/gstreamer/gst-stream` 选择它。普通
`gst-local` 不提供严格直通控制读回契约，不能替代这个流式入口。

当前 `meson8b-gst-stream --meson8b-direct-contract` 返回协议版本 3，
包含同 fd 的直接输入、码率/GOP 与标准 H.264 SAR 控件读回。共享 helper
需要匹配该启动器；更新源代码后重新构建 SDK，不用旧二进制冒充新契约。

## 独立诊断模块

匹配内核已完整构建后，单独构建测试模块，不将其加入运行包或开机加载：

```sh
make -C build/kernel/linux-5.15.79 M="$PWD/tests/kernel" ARCH=arm \
  CROSS_COMPILE=arm-linux-gnueabihf- CC=arm-linux-gnueabihf-gcc-11 modules
```

`meson8b-test-pool` 仅在 ARM/KPROBES 配置下构建，`fail_at` 指定同几何
扩容中的单次分配失败点，保留初始分配；统计旧槽提前释放，不修改生产分配器。
`meson8b-test-cached` 提供 mode 0600、CAP_SYS_ADMIN 限制的缓存连续
DMA-BUF 导出，每次不超过 1 MiB。客户端 `ge2d-fence` 的 `CACHED_EXPORTER`
及 `res-switch-test` 的 `CAPTURE_CACHED` 可使用该设备路径；CPU 访问仍须
遵循 DMA-BUF 同步。诊断只证明指定矩阵，不代替完整链可靠性验收。

## Overlay

默认 [meson8b-runtime.dts](../meson8b-runtime.dts)是原验收设备快照。
其他设备或设备树先在目标机生成新的 DTS，再在外部主机编译并替换构建输入：

```sh
python3 scripts/make-overlay.py --tree /sys/firmware/devicetree/base --output my.dts
# 外部主机
cp my.dts meson8b-runtime.dts
make dtbo
```

安装器校验 phandle。[配置片段](../config/runtime-codecs.config)和
[patches/series](../patches/series)用于同样实现的源码树集成，入口为
`CONFIG_VIDEO_MESON8B_VCODEC=m`。`patches/research/` 是单独的Linux v7.3.4研究系列，包含独立帧池和现有解码格式，
不应用到5.15运行包；仅完成编译级移植验证
（见[移植记录](research-validation.md)）。未验证新的启动
内核；运行包只安装模块/固件，不改 `/boot`。

主线系列的可复现检查需要一份未打补丁的内核源码树：

```sh
bash scripts/check-mainline-port.sh /path/to/linux-7.3.4
```

脚本只把系列涉及的文件复制到临时目录，按序以 `patch -p1 -F0` 应用并对每个
补丁运行 `checkpatch.pl --strict`，不修改源码树本身，也不需要交叉工具链。
源码树必须带 `scripts/checkpatch.pl`，否则脚本直接失败而不是跳过风格检查。
模块与 DTB 的实际编译见移植记录，两者都不代表 S805 硬件可用。

"未打补丁"要自己保证。脚本不会检查，所以一个此前已经应用过研究系列的树会报
`Reversed (or previously applied) patch detected`，看起来像系列本身坏了。重新
从 tarball 解一份最省事：

```sh
tar xf linux-7.3.4.tar.xz -C /tmp/new     # 而不是复用旧的构建树
```

## 打包和来源

```sh
bash scripts/package-runtime.sh build/runtime-package
bash scripts/package-source.sh build/source-package
python3 scripts/verify-package.py build/runtime-package
```

运行包包含模块、全部固件、Overlay、双语 README、使用/回滚文档、配置、
当前补丁及独立工具。源码包使用提交归档，附原 Linux/FFmpeg/v4l-utils
源码 tarball、固定微码源与测试样片，记录 `SOURCE_COMMIT`。
默认打包当前提交；需为已验收旧模块补源码时，在完整 Git 历史上指定：

```sh
bash scripts/package-source.sh build/old-source-package bd1cb79ad502d0b8cdcf9667a0ceb0ca0f7876ab
```

归档源码无需 Git：解压 source-package，将 `sources/` 复制到 `source/`，
在 `source/` 内运行相同脚本。不要将新脚本、旧固件和另一提交的模块混为
一个已验收版本。历史产物哈希与复現记录见[部署快照](rollout-status.md)。
