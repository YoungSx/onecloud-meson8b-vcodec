# OneCloud 部署、卸载与版本回退

适用于玩客云 S805/Meson8b、原版 **Linux 5.15.79-meson**。运行包安装基础
外部模块、固件和可移除的运行时设备树 Overlay；另附 `meson8b-ge2d.ko`
及 GE2D Overlay。运行包的 `config/autoload-mode` 决定开机服务模式：
`neon` 或缺少该文件的旧包加载三个基础模块；v0.6.46 包默认 `auto`，
加载 GE2D 供应模块，普通会话保留 NEON 与原 CAPTURE 分配器，兼容官方
FFmpeg。通过准入的共享会话用 `Meson8b shared capture` 控制单独请求
五缓冲连续 CAPTURE，严格直通编码会话单独限制为二缓冲输入队列。
显式 `shared` 模式使用全局固定五缓冲连续 CAPTURE
和二缓冲编码输入队列，只用于经过准入的共享 GStreamer 链。回退旧包
恢复 NEON；有界试用可选 `load --auto`、`load --shared-capture` 或 `load --neon`。
`load --ge2d` 保留普通 CAPTURE 的中转面复制路径，仅用于诊断对照。
加载 GE2D 后的设备名顺序为 `/dev/video0`（`meson8b-ge2d`）、`/dev/video1`
（decoder）、`/dev/video2`（encoder）；使用共享 GStreamer 链的容器需映射
三个节点。无需替换系统、启动内核、boot DT 或调整 CMA。构建在外部机器
完成，目标机只负责检查和安装。

**版本先选清楚：** 以下首次安装命令以 v0.5.0 为可复核示例。安装较新版本时，
统一替换下载版本、归档文件名和备份目录名。
已有安装的 WanOS 应走第8节的整包切换流程，不要直接照抄首次安装或降级。版本与模块哈希见[部署快照](rollout-status.md)。新版只完成热更新和
有界检查；新的冷启动、异常重启与回退实机验收仍由
[#6](https://github.com/YoungSx/onecloud-meson8b-vcodec/issues/6)追踪。

## 1. 安装前：在目标 OneCloud 检查

下文“目标机”命令都在 SSH 登录后以 root 执行；普通账号先用 `sudo -i`。
“外部主机”是下载/交叉构建的电脑。为目标机配置 SSH 别名 `onecloud`，或把
示例中的 `root@onecloud` 换成自己的入口，不在公开文档填写设备地址或密码。
除首次检查明确说明的“不存在”外，命令失败都先停止后续步骤并调查。

```sh
uname -r
tr '\000' '\n' < /sys/firmware/devicetree/base/compatible
df -h / /lib/firmware /root
df -i / /lib/firmware /root
command -v python3 bash realpath systemctl modprobe insmod rmmod tar sha256sum
systemctl status meson8b-vcodec.service --no-pager
ls -ld /opt/meson8b-vcodec /etc/systemd/system/meson8b-vcodec.service
awk '$1 ~ /^(meson8b_runtime|meson_vdec|meson_venc)$/ {print}' /proc/modules
```

预期内核为 `5.15.79-meson`，compatible 同时包含 `xunlei,onecloud` 和
`amlogic,meson8b`。首次安装时 unit、`/opt/meson8b-vcodec` 和三个模块均不应
存在；上述 `status`/`ls` 因不存在而报错是正常的。若已存在，改走后面的
升级流程，不能先删目录“解除”安装器的保护。

目标机需要 Python 3、Bash、systemd、kmod、coreutils 和 tar。Ubuntu/HiNAS
若确实缺少工具，在确认磁盘空间后安装相应系统包：

```sh
apt-get update
apt-get install --no-install-recommends python3 bash systemd kmod coreutils tar
```

存放包、`/opt`、固件和 state 的文件系统都要有空间及空闲 inode。至少为运行包
解压目录、安装副本、原文件备份、日志和短片输出留出余量；可用 `du -sh`
查看解压后大小，再核对 `df`。不要在已满盘上安装，也不要把备份放在 `/tmp`。
备份应位于开机可用的持久目录，并另存一份到外部机器。

安装、卸载和版本切换前，暂停 OpenList 硬件转码任务及其他持有 codec 的客户端；
业务服务可以继续运行，但此时不能提交新的硬件任务。用设备名称找到实际节点：

```sh
for name in /sys/class/video4linux/video*/name; do
    [ -f "$name" ] && printf '%s: %s\n' "$name" "$(cat "$name")"
done
# 把枚举到的本项目节点代入；若有 fuser，可检查持有进程，不加 -k。
fuser -v /dev/video0 /dev/video1
```

首次安装没有 video 节点时不需要运行 `fuser`。`video0/video1` 只是原验收设备
的编号，不是固定约定。通过应用正常取消任务，不强制 rmmod 或杀死无关服务。

## 2. 外部主机：下载并核对运行包

以下在驱动仓库的外部主机工作树执行，`build/` 为忽略目录。使用新的目录，
不要复用曾放过另一版本模块的目录。

```sh
version=v0.5.0
archive="onecloud-meson8b-runtime-$version.tar.gz"
mkdir -p build
mkdir "build/deploy-$version"
cd "build/deploy-$version"
release="https://github.com/YoungSx/onecloud-meson8b-vcodec/releases/download/$version"
curl -fL --retry 3 "$release/$archive" -o "$archive"
curl -fL --retry 3 "$release/SHA256SUMS" -o SHA256SUMS
awk -v archive="$archive" '$2 == archive || $2 == "./" archive' \
  SHA256SUMS > runtime.sha256
test "$(wc -l < runtime.sha256)" -eq 1
sha256sum -c runtime.sha256
```

Release 的外层 `SHA256SUMS` 同时列出源码包和 provenance；这里只取本次下载的
运行归档一项，不能因其他资产未下载而忽略运行包的校验失败。
源码包用于外部重建，不需要传到约 990 MiB 内存的 OneCloud 上编译。
从源码构建则按[构建指南](build.md)生成运行包，保留 `SOURCE_COMMIT` 和清单；
自定义包不使用这里的 v0.5.0 下载地址或文件名。

运行包的 Overlay provider phandle 必须匹配目标机运行树，同型号也要检查。
若目标检查报不匹配，应按构建指南从**未加载本项目 overlay 的**目标树生成 DTS，
在外部主机重建 Overlay、匹配包及清单；不要直接改解压包或只修改 manifest。
内核版本不同须按对应 ABI 重新移植/构建，不能只改 vermagic 强制加载。

## 3. 传输、解压与只读检查

继续在外部主机刚才的下载目录执行：

```sh
ssh root@onecloud 'mkdir -m 700 /root/codec-deploy-v0.5.0'
scp "$archive" runtime.sha256 SHA256SUMS \
  root@onecloud:/root/codec-deploy-v0.5.0/
# 随包准备短冒烟样片和逐帧比较工具，它们位于仓库中。
scp ../../samples/h264-320x240-smoke.mp4 ../../scripts/verify-hashes.py \
  root@onecloud:/root/codec-deploy-v0.5.0/
```

目录已存在时先核查其用途，再改用新的目录名，不覆盖旧备份。
然后在目标机执行：

```sh
cd /root/codec-deploy-v0.5.0
sha256sum -c runtime.sha256
mkdir runtime-package
tar -xzf onecloud-meson8b-runtime-v0.5.0.tar.gz -C runtime-package
python3 runtime-package/scripts/runtime-device.py check runtime-package
cat runtime-package/KERNEL_RELEASE runtime-package/SOURCE_COMMIT
```

`check` 不加载模块、不修改固件；检查包内全部文件的清单、内核版本、板型和
phandle。它不是图像正确性测试或完整 ABI 证明。失败时停止安装，按
[故障排查](troubleshooting.md)处理，不跳过保护。

## 4. 保存基线并安装自动加载

仍在目标机的部署目录。先记录当前内核、启动文件哈希，以及业务服务的访问
结果；业务地址/端口因环境而异，使用自己的健康检查，记录在私有目录中。
例如 OpenList 的当前 HTTP 状态、Home Assistant 和其他原有服务状态。

```sh
uname -r > kernel-before.txt
find /boot -type f -exec sha256sum {} + > boot-before.sha256
for file in /uImage /uInitrd /dtb/meson8b-onecloud.dtb; do
    [ ! -f "$file" ] || sha256sum "$file" >> boot-before.sha256
done
install -d -m 700 /root/codec-backups
# state 最后一级必须不存在，父目录须已存在，且不能位于 /opt/meson8b-vcodec 内。
state=/root/codec-backups/install-v0.5.0
bash runtime-package/scripts/install-autoload.sh runtime-package "$state"
```

成功时：`/opt/meson8b-vcodec/current` 保存安装副本，`state-path` 保存本次备份路径；
state 中记录原固件/Overlay及其哈希。systemd 启用并立即加载设备，后续开机自动
加载。它不替换原内核、boot DT、生产 FFmpeg，也不修改 OpenList 配置。

```sh
systemctl is-enabled meson8b-vcodec.service
systemctl is-active meson8b-vcodec.service
systemctl status meson8b-vcodec.service --no-pager
cat /opt/meson8b-vcodec/state-path
```

预期 `enabled`、`active (exited)`、退出状态成功；该 unit 是 oneshot，
`exited` 不表示驱动已经卸载。外部主机仍在第2节下载目录时，可另存本次state和
目标机基线；原运行归档已经保留在该目录。若自定义了state路径，相应替换：

```sh
# 外部主机执行，不是在OneCloud上执行。
umask 077
ssh root@onecloud 'cat /opt/meson8b-vcodec/state-path' > state-path.txt
scp -r root@onecloud:/root/codec-backups/install-v0.5.0 ./state-backup-v0.5.0
scp root@onecloud:/root/codec-deploy-v0.5.0/kernel-before.txt \
  root@onecloud:/root/codec-deploy-v0.5.0/boot-before.sha256 .
```

后面的安装后验收、暂停和卸载步骤仍在**目标机**部署目录执行。

安装脚本在最终 unit 启动失败时尝试回滚；不承诺所有中途断电、满盘或复制失败
都会自动收尾。任何失败都先保留 state、包、日志和现场，核对模块/unit/固件，
不能直接重复首次安装或手动删除 state。

## 5. 安装后：枚举、固件和短内容检查

```sh
journalctl -u meson8b-vcodec.service -b --no-pager -n 80
dmesg | tail -n 100
for name in /sys/class/video4linux/video*/name; do
    [ -f "$name" ] && printf '%s: %s\n' "$name" "$(cat "$name")"
done
/opt/meson8b-vcodec/current/tools/v4l2-ctl --list-devices
```

应看到 `meson-video-decoder` 和 `meson-video-encoder`，按名字选择它们的实际
节点，分别枚举格式/控件：

```sh
# 按上一步结果替换编号。
/opt/meson8b-vcodec/current/tools/v4l2-ctl -d /dev/video0 \
  --list-formats-out --list-formats --list-ctrls
/opt/meson8b-vcodec/current/tools/v4l2-ctl -d /dev/video1 \
  --list-formats-out --list-formats --list-ctrls
```

probe成功不代表微码已执行；某些固件到第一次STREAMON才加载。接下来在所有
其他codec客户端空闲时，用未修改的官方工具检查已传入的 **320×240、50帧**
H.264样片。以下仍在部署目录，选用宿主已有的官方完整FFmpeg/ffprobe；
不替换系统程序，也不默认假设包内工具功能相同。v0.5.0 配套工具基于未修改
官方 FFmpeg 7.0.2，包含 H.264/HEVC M2M 与 H.264 编码器，但仍是裁剪功能的
测试工具；历史 v0.4.0 工具不具备相同能力。先核对版本及能力，需要时使用另行准备的官方完整构建。
详见[FFmpeg适配](ffmpeg-compatibility.md)。

```sh
command -v ffmpeg ffprobe
ffmpeg=$(command -v ffmpeg)
ffprobe=$(command -v ffprobe)
"$ffmpeg" -version
"$ffmpeg" -hide_banner -decoders
"$ffmpeg" -hide_banner -encoders
"$ffmpeg" -hide_banner -muxers
# 确认有h264软件解码、h264_v4l2m2m解码/编码，以及framemd5/h264/null输出后继续。
"$ffmpeg" -nostdin -v error -filter_threads 1 -c:v h264 \
  -i h264-320x240-smoke.mp4 -map 0:v:0 -an -pix_fmt nv12 \
  -threads:v 1 -f framemd5 software.md5
"$ffmpeg" -nostdin -v error -filter_threads 1 -c:v h264_v4l2m2m \
  -i h264-320x240-smoke.mp4 -map 0:v:0 -an -pix_fmt nv12 \
  -threads:v 1 -f framemd5 hardware.md5
python3 verify-hashes.py software.md5 hardware.md5
"$ffmpeg" -nostdin -v error -c:v h264_v4l2m2m \
  -i h264-320x240-smoke.mp4 -an -c:v h264_v4l2m2m \
  -pix_fmt nv12 -b:v 0 -fps_mode passthrough -f h264 encoded.h264
"$ffprobe" -v error -select_streams v:0 -count_frames \
  -show_entries stream=codec_name,width,height,nb_read_frames -of json encoded.h264
"$ffmpeg" -nostdin -v error -c:v h264 -i encoded.h264 -an -f null -
dmesg | tail -n 100
uname -r
sha256sum -c boot-before.sha256
```

预期哈希比较为 `50/50`，编码结果H.264、320×240、`nb_read_frames=50`，软件
完整解码无错误；首次会话日志可核对固件加载/引擎启动，不能只凭包内有bin文件
判定成功。原始H.264不验证封装时长；帧率/时间线另按[使用指南](usage.md)验收。
本地包若未附v4l2-ctl，按[构建指南](build.md)先生成或使用系统版本。
JPEG/HEVC及更多格式按使用指南检查。

重新检查原有业务服务，确认安装前后正常；随后才恢复硬件任务。Docker 中按
实际设备节点配置 `--device`，权限与应用设置见[平台边界](portability.md)。
此短片是部署冒烟，不代替1080p完整回归、实时性或长期稳定性验收。
当前生产持续负载实验仍暂停；更新文档不意味着已完成新重启验收。

## 6. 暂停与恢复驱动

先正常结束codec客户端，再执行：

```sh
systemctl stop meson8b-vcodec.service
systemctl start meson8b-vcodec.service
```

`stop` 卸载项目模块和运行时Overlay，但保留安装文件、已启用的开机加载和
固件。临时停止不等于卸载，重启后仍会加载。若 `module busy`，检查设备持有者，
不要强制卸载；如果先前的stop失败，恢复前先核对模块状态，避免重叠加载。

## 7. 完整卸载并恢复本次安装前固件

先暂停硬件任务、确认设备无持有者。**移除脚本会删除 `/opt/meson8b-vcodec`**，
故先在目标机保存state路径，并将安装副本留在该目录之外：

```sh
state=$(cat /opt/meson8b-vcodec/state-path)
printf '%s\n' "$state"
test -f "$state/state.json"
test ! -e ./installed-package-backup
cp -a /opt/meson8b-vcodec/current ./installed-package-backup
bash /opt/meson8b-vcodec/current/scripts/remove-autoload.sh
```

`installed-package-backup`须为新的目录，复制前先确认空间；另存外部副本。
脚本禁用并停止unit，按encoder→decoder→runtime卸载，再根据state恢复固件；
成功后移除unit和安装目录，保留state。不卸载可能被其他驱动共享的vb2依赖。

卸载后逐项检查：

```sh
systemctl show meson8b-vcodec.service -p LoadState
# 预期 LoadState=not-found；旧journal记录仍会保留。
test ! -e /etc/systemd/system/meson8b-vcodec.service
test ! -e /opt/meson8b-vcodec
awk '$1 ~ /^(meson8b_runtime|meson_vdec|meson_venc)$/ {print}' /proc/modules
for name in /sys/class/video4linux/video*/name; do
    [ -f "$name" ] && printf '%s: %s\n' "$name" "$(cat "$name")"
done
```

模块查询应无输出，设备列表不再包含本项目两个名字；其他video设备可以保留。
用保留的state逐项确认原文件哈希恢复、新增文件移除：

```sh
python3 - "$state" <<'PY'
import hashlib, json, sys
from pathlib import Path
state = Path(sys.argv[1])
data = json.loads((state / 'state.json').read_text())
assert data['status'] == 'rolled_back', data['status']
for entry in data['files']:
    target = Path(data['firmware_root']) / entry['path']
    if entry['original'] is None:
        assert not target.exists(), str(target)
    else:
        assert hashlib.sha256(target.read_bytes()).hexdigest() == entry['original'], str(target)
print('PASS: pre-install firmware restored')
PY
uname -r
sha256sum -c boot-before.sha256
```

最后再核对原有业务服务。卸载后应用不能继续使用本项目硬件编码器，须按应用
能力切回软件或关闭转码；OpenList及其他业务配置不会被卸载脚本自动改写。

若固件在安装后被另行更新，回滚会拒绝覆盖；此时unit可能已被禁用，但安装和
state仍保留。先调查差异，不删除备份、不手动强改哈希。若仅unit清理阶段失败，
保留原包和state，参考[故障排查](troubleshooting.md)处理后再核查最终状态。

## 8. 升级或降级到旧版本

**卸载恢复固件，不自动恢复旧驱动安装。** 退回v0.4.0需要v0.4.0完整运行包、
对应固件/Overlay和新的安装state；把新模块删掉并不等于切回旧包。

对使用本安装器、具有完整一致state的标准安装，按以下顺序操作：

1. 取得目标版本包，完成外层/包内清单、目标内核和phandle检查。
2. 保存当前完整包、`SOURCE_COMMIT`、固件state、unit和启动/业务基线，另存外部。
3. 暂停硬件任务，按第7节完整卸载并确认恢复成功；任何一步失败都先停止切换。
4. 用目标版本的脚本安装，使用**新的、不存在的**state目录。例如在已核对的
   `older-runtime-package/`上执行：

   ```sh
   bash older-runtime-package/scripts/install-autoload.sh \
     older-runtime-package /root/codec-backups/reinstall-v0.4.0
   ```

5. 按第5节验证设备、内容和业务。若新版本失败，先核对失败清理是否完成；恢复
   保留的上一包时同样使用另一个新state，不复用已`rolled_back`的state目录。

不要改写`current/`里的模块、Overlay或SHA256SUMS来模拟升级；下一次校验会拒绝。
WanOS 已实际演练 v0.6.33 热降级至 v0.4.0 并恢复原版本，核对了模块、
固件、短内容和业务。当前版本的备份位置及模块身份以[部署快照](rollout-status.md)
为准。当前包冷启动、异常重启和旧包持续运行仍待实机验收。

首次安装在写运行包、写状态路径或注册服务等步骤失败时，会尝试回滚固件和
清理本次安装。固件回滚失败时应保留状态和已经写入的安装文件供恢复。
安装进程被强制结束后，可用持久的固件状态目录执行手动回滚。

新版开机服务在装载前记录本次服务启动 ID，三个模块以只读参数记录该 ID。
启动进程中断后，`ExecStopPost` 按依赖顺序清理该次启动装载的模块。
混入手动或试验模块时，服务拒绝自动卸载整组。模块仍忙时，会保留记录供
下次服务启动重试。`/run/meson8b-vcodec/` 中的记录随系统重启清除。
旧版 systemd 245 在服务回收失败时，`systemctl stop` 仍可能返回 0。继续换包前
同时核对 unit 的 `Result` 和编解码模块是否已卸载。

## 手动一次性安装（不注册unit）

仅用于没有systemd安装、三个模块也未加载的设备。先完成目标/包/占用检查：

```sh
python3 runtime-package/scripts/runtime-device.py apply runtime-package /root/manual-codec-state
# 结束客户端后恢复，保留state。
python3 runtime-package/scripts/runtime-device.py rollback /root/manual-codec-state
```

state最后一级必须不存在，位于持久存储且父目录存在。`apply`复制固件并加载，
不注册开机加载；`rollback`卸载并恢复原文件。不要与已安装unit混用。

## 开发用临时Overlay

发生运行时段错误或文件哈希异常时，先在工作机保全内核/服务日志和core。
可用[只读读取对照](../scripts/compare-file-reads.py)保存普通读取与O_DIRECT
的差异页，报告必须为新文件，父目录先建在有空间的私有诊断存储：

```sh
python3 scripts/compare-file-reads.py /usr/bin/containerd \
  --report /path/to/private-diagnostics/containerd-reads.json
```

有可信包内SHA256时增加 `--expected-sha256`。每个文件单独运行，报告权限0600；
直接I/O不可用、文件变化或短读均失败，不自动回退为普通读。工具不清理缓存、
不修改输入文件或服务；当前两种读取一致不代表历史故障已消除。

以下是有救援入口的开发设备流程，不是普通部署或生产压力测试。不要为实验
覆盖规范固件路径的Overlay：异常重启可能使原安装校验失败。

配套新版runtime支持只读`overlay_file`参数，新加载器可为已校验包生成独立
临时Overlay；其余微码必须与已部署文件一致。主机清理和交叉构建通过，
异常重启尚未实机验收。

旧的设备特定 `dev-swap.sh` 已随试验脚本归档，不再作为安装入口。
在设备空闲、原服务已停且模块已卸载时使用新版
`runtime-device.py load CHECKED_PACKAGE --temporary-overlay`；测试后用该加载器
`unload`，核查清理结果，再启动原服务。此操作不安装自动加载或替换规范固件。

### 临时测试后恢复已安装服务

较新的工作机源码工具提供以下统一恢复入口，供测试退出处理和独立回退任务
调用；旧安装包中的脚本未必已有此子命令，使用已校验的新工具副本：

```sh
flock -n /run/lock/meson8b-codec-restore.lock \
  python3 scripts/runtime-device.py restore-autoload
```

先结束测试客户端，确保它们归还缓冲。命令检查内核/板型、unit与
包内副本且systemd实际加载的unit路径一致、无drop-in或待reload变更，再按
encoder、decoder、GE2D、runtime顺序卸载并停止原unit。随后校验完整安装包，
校验通过后reset-failed/启动原unit。包校验失败时保留候选模块已卸载、服务
已停止的状态并返回失败，独立恢复任务继续重试。最后检查enabled/active、实际模块与设备、
`pool_bytes=0`及包清单仍一致。若解码器提供 `capture_ge2d`，其值须与包内
`config/autoload-mode` 一致（`neon` 为 `N`；`shared` 为 `Y`，并核对 GE2D
节点、五缓冲 CAPTURE 和二缓冲 encoder 输入）。节点缺失时以 `modinfo`
核对已校验的包内模块，允许 v0.4.0 等没有声明该参数的旧版本。全部检查通过才返回 0。每条外部
命令有45秒超时；模块忙、服务命令失败/段错误/超时或设备未恢复都返回失败，
不强卸载、不覆盖原固件，不由一次systemctl启动成功推断恢复完成。

回退定时器须独立于SSH和主测试进程；测试退出处理与定时器使用同一flock锁。
**恢复失败时保留定时器重试，不能在无条件finally/EXIT清理中撤销它。**
这个入口只恢复编解码服务；原Docker/容器及业务页面仍须另行核对，全部通过
后才能取消独立回退任务。主机故障回归不替代原设备上的实际回退/重启验收。

回退脚本的 trace 导出和临时实例清理须单独记录结果。诊断收集失败后仍执行
模块恢复和健康核对，避免启用 `set -e` 的脚本在恢复前退出。设备掉电会清除
tmpfs 中的媒体与诊断文件，恢复后应核对实际保留下来的旧启动记录。

### 自动加载失败后的再次启动保护

后续运行包的 unit 使用 `StateDirectory=meson8b-vcodec`，在
`/var/lib/meson8b-vcodec/state.json` 保存启动状态。加载器在校验包和操作模块
之前原子写入并同步 `loading`；三个模块的归属、probe 和设备检查全部成功
后才写 `ready`。失败或进程被终止时保留 `loading`，`ExecStopPost` 仍只清理
属于本次调用的模块。

下一次服务启动，包括重新上电后，遇到未完成记录便在读取运行包、加载或
卸载模块之前返回失败。`/run` 丢失不清除该保护；切换包也不自动清除。
编解码 unit 只是 `multi-user.target` 的可选依赖，失败不会主动停止网络和
业务服务。状态目录不可写或状态损坏时同样拒绝加载，保留现场检查。

恢复时先保存状态和 journal，结束客户端并停止 unit，核对旧包与固件备份，
按现有回退流程选择已验证的运行包。确认所有编解码模块已卸载后，使用带有
本功能的已校验加载器显式解除保护，再启动服务：

```sh
systemctl stop meson8b-vcodec.service
python3 /opt/meson8b-vcodec/current/scripts/runtime-device.py reset-autoload
systemctl reset-failed meson8b-vcodec.service
systemctl start meson8b-vcodec.service
```

`reset-autoload` 与加载器共用锁，要求 unit 为 inactive/failed 且四个相关模块
均未加载；它不卸载模块、不改固件，也不启动服务。不要把清除失败记录作为
未经检查的自动重试。损坏的记录需要先设备外归档并人工核对。

此保护针对用户态加载流程中断，提供再次开机时跳过编解码的路径，未证明
当前设备可以自主从内核挂死中重启。若故障发生在启动加载器之前，或者内核
挂死且没有已验证的硬件复位入口，仍需要独立恢复手段。仅有 SSH、同一内核
中的定时器或进程超时不能替代该入口。当前在役版本与验收范围以
[部署快照](rollout-status.md)为准。
