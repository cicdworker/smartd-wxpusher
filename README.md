# Linux NAS 硬盘告警，保留 smartd 邮件并给手机发一条简短提醒

收到「读取硬盘健康状态失败」，就要换盘吗？先看 smartd 报的是哪种事件。手机帮助区分排查方向，设备标识和详细日志留在原有邮件与本地记录中。

本例使用 smartmontools 的 `-M exec`，无需另设定时扫描。由 WxPusher 团队制作，AI 辅助编写与离线验证。测试使用合成数据，未接硬盘、未改服务、未实际发邮件或手机消息。

## 1. 先在普通账号下演练

下载并审阅示例，进入解压目录。需要 Python 3.9 或更新版本和 `/bin/sh`，无需安装依赖、连接 NAS 或填写令牌。

```sh
python3 -I -S -B notify.py Health FailedHealthCheck EmailTest
python3 -I -S -B test_notify.py
```

第一条命令只预览。第二条用临时文件与模拟接口测试权限检查、消息筛选、邮件转交顺序、超时和失败分支。

| 合成事件 | 手机上会显示的固定文案 | 回到 NAS 后先核对 |
| --- | --- | --- |
| `Health` | smartd：硬盘健康状态异常，请尽快核对 NAS 和备份。 | 核对原告警和可用备份，尽快评估风险 |
| `FailedHealthCheck` | smartd：读取硬盘健康状态失败，请检查监控链路。 | 查看命令报错、设备连接和访问权限，单凭这条消息无法判断硬盘健康状况 |
| `EmailTest` | smartd：这是一次通知测试。 | 确认是否为预期的测试 |

还可以执行 `python3 -I -S -B notify.py Temperature SelfTest CurrentPendingSector`。其他未识别的实际事件由包装脚本归为 `Other`，发送通用提示。预览不会读取令牌文件。

## 2. 先确认能否原样保留邮件

**只有同时符合以下条件才使用这个接法。** 如果不满足，保留现有配置，仅做离线演练。

- Linux 上的 smartd 以 root 运行，使用上游标准通知流程。原有 `-m` 为普通邮件收件地址，发信程序确实是 `/usr/bin/mail`，参数为 `-s`、邮件主题和收件地址，正文来自标准输入。
- 当前设备、默认规则和发行版配置中均没有其他 `-M exec`、`@插件` 或自定义通知程序。若原来已有 `smartd-runner` 或 NAS 厂商的告警脚本，**不要替换它**。也不要新增第二条扫描同一块盘的规则。
- 本机有 `/usr/bin/env`、`/usr/sbin/runuser`、GNU `/usr/bin/timeout` 和 `/usr/bin/python3`。服务的安全策略允许调用这些程序，允许普通账号对外使用 HTTPS。请勿为本示例关闭安全策略。

`-M exec` 会接管投递。这里的 [smartd-wxpusher](smartd-wxpusher) 先把参数和标准输入原样交给原来的邮件程序，随后才尝试手机提醒。它会返回邮件程序的退出码，邮件失败时仍尝试手机提醒。**不要用 `-m <nomailer>`**，这种方式不提供邮件参数和正文，本示例会直接返回 64。

## 3. 准备接收端并确认首次收件

从 [WxPusher 官网](https://wxpusher.zjiecode.com/?utm_source=smartd&utm_medium=integration&utm_campaign=smart-disk&utm_content=guide-home)选择自己的收件端，按[个人推送教程](https://wxpusher.zjiecode.com/docs/spt.html?utm_source=smartd&utm_medium=integration&utm_campaign=smart-spt&utm_content=guide-spt#get)获取个人推送令牌（SPT）。请先确认有权将此类告警发送到外部服务。

1. 由管理员按本机规范创建专用普通用户和同名组 `wxpsmart`。禁用交互登录，不授予磁盘、管理员或其他额外权限。联网的 [notify.py](notify.py) 拒绝以 root 身份发送。
2. 审阅本地两个脚本的完整内容，核对来源及完整性。以下仅供受信任的管理员在**首次安装、路径未被占用**时参考。不要直接以 root 执行下载的示例或远程脚本。确保目录及其上级不可被普通用户写入。
3. 安装已审阅的副本。仅复制文件，这一步不改 smartd。

```sh
sudo install -d -o root -g root -m 0755 /usr/local/libexec/wxpsmart
sudo install -o root -g root -m 0644 notify.py /usr/local/libexec/wxpsmart/notify.py
sudo install -o root -g root -m 0755 smartd-wxpusher /usr/local/libexec/wxpsmart/smartd-wxpusher
sudo install -d -o root -g wxpsmart -m 0750 /etc/wxpsmart
```

4. 通过可信的密钥管理工具写入 `/etc/wxpsmart/spt`，属主为 `wxpsmart`，权限 `0400` 或 `0600`。仅存一行完整的 SPT，可带一个行尾换行。拒绝软链接、多个硬链接和超过 512 字节的文件。别把令牌放进命令行、环境变量、监控配置、截图或仓库。

**下面这一步会真实推送一次。** 确认令牌只指向本人后再执行。此命令直接测试发送端，跳过邮件和 smartd，不依赖自动提醒开关。

```sh
sudo /usr/sbin/runuser -u wxpsmart -- /usr/bin/timeout -k 2s 10s \
  /usr/bin/python3 -I -S -B /usr/local/libexec/wxpsmart/notify.py --send EmailTest
echo "$?"
```

成功时脚本不输出内容。返回 0 说明接口和唯一收件结果均报告受理，请再到客户端确认收到「smartd：这是一次通知测试。」。返回 2 请核对账号、令牌文件和权限，3 请检查网络、TLS 或 HTTP 状态，4 表示未能确认业务受理，64 表示参数不符。超时可能返回 124 或 137，请先检查收件情况再决定是否重试。

## 4. 让已有告警复用这条通道

先备份现有规则并确认邮件可用。由管理员在原设备规则**同一行**保留所有设备参数、原有 `-m` 和提醒频率，仅追加以下片段。此行是配置片段，请勿在终端中执行。

```text
-M exec /usr/local/libexec/wxpsmart/smartd-wxpusher
```

- 按发行版文档校验并加载规则。此时先不创建 `/etc/wxpsmart/enabled`，核对原邮件仍可收到。若需使用 `-M test`，请先确认维护窗口和收件人。它会在启动时为配置的设备产生真实测试通知，可能触发多封邮件，验证后及时移除。不要为测试制造磁盘故障。
- 确认邮件链路正常后，管理员可在新建的 `/etc/wxpsmart` 中创建 root 所有的空普通文件 `enabled`。下一次 smartd 产生通知时才会追加手机推送。用原有邮件与手机到达时间核对结果。重复频率沿用原规则，多盘告警可能出现相同文案，需回到本地确认设备。
- 暂停自动手机提醒时，将 `enabled` 改名为 `enabled.off`，保留脚本和邮件配置。彻底撤销时，先恢复原规则并加载、核对邮件，再处理不再需要的脚本和凭据。

包装脚本不把原告警环境、邮件地址或正文传给发送端。手机请求体只有认证所需的 SPT、文本类型和固定提示，不含磁盘名、主机名、序列号、温度数值或日志。只发一次 HTTPS 请求，不跟随重定向，不自动重试。smartd 会等待外部程序返回，Python 发送阶段由 `timeout` 在 10 秒后要求终止，必要时再等 2 秒强制结束。这个限制不覆盖原邮件程序。手机提醒失败时仅向标准错误写入固定提示与状态码，供本机排查。

## 依据

- [smartmontools 的 smartd.conf 手册源码](https://github.com/smartmontools/smartmontools/blob/main/src/smartd.conf.5.in) 说明了 `-m`、`-M exec`、`-M test` 和 `SMARTD_FAILTYPE`。请以本机 `man 5 smartd.conf` 为准。
- [上游 smartd_warning.sh](https://github.com/smartmontools/smartmontools/blob/main/src/smartd_warning.sh.in) 展示邮件地址和 `<nomailer>` 两种调用方式。
- [runuser 手册](https://man7.org/linux/man-pages/man1/runuser.1.html) 与 [GNU timeout 手册](https://www.gnu.org/software/coreutils/manual/html_node/timeout-invocation.html) 说明权限切换和超时行为。
