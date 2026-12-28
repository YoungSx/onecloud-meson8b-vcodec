# CI 与发版流程

采用 SemVer 标签 `vMAJOR.MINOR.PATCH` 和 Conventional Commits。版本
绑定记录的 OneCloud 内核/设备树 ABI。版本标签生成 Release 草稿，发布者
审阅后作为正式版发布；只有确实需要标注不稳定时才手工勾选 pre-release。

## CI

`CI` 在 push 到 main、pull request 和手动触发时运行：

| Job | 检查 |
| --- | --- |
| Host checks | 固定微码复现、Python tests、C ASan/UBSan、ShellCheck、本地文档链接 |
| ARM build and packages | 原配置内核完整构建、外部/源码树 codec、补丁同步、vermagic/依赖、静态 FFmpeg/v4l2-ctl、包校验 |

底层 reusable workflow 同时被 tag Release 调用。Actions 使用固定 commit
SHA，构建读权限；只发布草稿的 job 获得 contents write。生产机不参与 CI。
源码 tarball 缓存只保存输入，解压构建每次检查哈希，避免旧对象冒充新构建。

Actions artifact `release-assets` 包含运行包、源码包、`SHA256SUMS` 和
`PROVENANCE.json`；日志单独保留。CI 成功不等于当前二进制完成新的硬件验收。
日志和原始验收附件仅保存为 CI artifact 或工作区外归档，不提交到 Git，
也不随源码包携带。[仓库规则](repository-policy.md)规定摘要与长期原件的留存。

## 发布一个版本

1. 按 [Contributing](../CONTRIBUTING.md)完成改动和测试。更新
   [CHANGELOG](../CHANGELOG.md)，保持双语 README 一致。driver 变化补实际
   S805 内容/恢复/服务/回滚验收。
2. 提交推送 main，确认该 commit 的 CI 通过。不要用另一 commit 的绿色状态。
3. 建立注释版本标签并推送：

   ```sh
   git tag -a vX.Y.Z -m 'vX.Y.Z'
   git push origin vX.Y.Z
   ```

4. `Release` 工作流重跑全部检查，从标签同一提交构建并创建 **draft**。
   草稿附运行包、包含上游源码的完整 source 包、外部校验和与来源 JSON。
   草稿不标 pre-release，也不自动替换目标机上的版本。
5. 下载校验资产，检查 changelog、source commit、历史硬件验收范围和
   [安装/回滚说明](installation.md)，再把草稿发布为正式版。

重试失败 workflow 时，先修复来源明确的问题。已存在的 Release 不自动
覆盖资产；不要复用已发布版本标签，修复应递增版本。维护者可清理自己
未发布的失败草稿后重试，保留已发布版本不变。

标签事件没有启动工作流时，可用现有手动 CI 入口对同一标签执行完整验证：
`gh workflow run ci.yml --ref vX.Y.Z`。确认资产的 `SOURCE_COMMIT`、版本和
校验和后，使用同一资产创建 Release 草稿。Runner 不可用时，也可采用
下述本地复现流程；要求标签对应提交的 main CI 已通过，在干净标签源码上
重跑 `make test` 和完整构建，记录本地来源，并验收实际发行二进制。
不移动已有标签，也不把取消的工作流记为成功。

## 本地复现

在已提交、干净工作树上运行[构建流程](build.md)，然后：

```sh
bash scripts/package-release.sh vX.Y.Z build/release-vX.Y.Z
```

脚本拒绝已有输出目录、未提交源码与缺失工具。两个 archive 来源同一提交，
内部清单覆盖全部文件，外部清单覆盖归档与来源 JSON。打包规范化 tar 的
排序、时间和 owner；跨工具链版本仍应比较 provenance，不假定字节一致。

## 发布和安装是两件事

当前在役构建来源和验收范围在
[部署快照](rollout-status.md)维护。推送代码、CI通过或创建Release不会自动部署。
新稳定版仍需对应二进制的硬件验收；设备验收保持有界、串行，并保留整包回退。

## Research checks

The separate Research kernel workflow pins Linux 7.3.4, checks every research
patch, builds vmlinux/modules and validates the board binding. Its artifact
is for compile review; it is not a production-kernel upgrade or hardware
acceptance. Production recovery and pending runtime gates are in
[validation.md](validation.md).
