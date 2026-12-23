# MX4300 / HomeWRK ImmortalWrt

面向 Linksys MX4300 与 HomeWRK 的固定版本定制固件。默认使用 **NSS 版、Vantage 主题与仪表盘、usteer 漫游协调**，另提供不含 NSS 的 baseline 版。当前构建版本为 **r9**，沿用 r8 的 ImmortalWrt 基线、feeds、Linux **6.18.60** 和 uHTTPd 安全修复。两版新增[回程、USB 和诊断工具](#r9-新增功能)，均保留 `CONFIG_PACKAGE_CFG80211_TESTMODE=y`，正常启动仍使用 AP 模式。FTM 启动和发射功率控制需另外实测。

**安全更新**　r8 将 `uhttpd` 和 `uhttpd-mod-ubus` 一起升级到 `2026.11.05~93b05e0b-r1`，修复 [GHSA-788h-w5m4-j5xv](https://github.com/openwrt/uhttpd/security/advisories/GHSA-788h-w5m4-j5xv)。管理页面仍应仅允许受信网络访问。升级后可运行 `apk list --installed | grep '^uhttpd'` 核对两个包。

这是 [yahuisme/mx4200-immortalwrt](https://github.com/yahuisme/mx4200-immortalwrt) 的派生项目，保留 ImmortalWrt 应用生态，并整合 NSS 无线支持。标准 MX4300 与 HomeWRK 的分区布局不同，**镜像不可混刷**。外壳型号或卖家描述不能代替设备树和分区核实。

## 下载固件

[下载 r9 预发布版](https://github.com/RC-CHN/mx4200-immortalwrt/releases/tag/mx4300-r9) · [r9 校验清单](https://github.com/RC-CHN/mx4200-immortalwrt/releases/download/mx4300-r9/SHA256SUMS) · [构建与验证记录](docs/validation.md)

新增内核配置改变了模块 ABI，安装内核模块时请匹配同次构建、同一变体的 r9 包。需要回退时可下载[上一版 r8](https://github.com/RC-CHN/mx4200-immortalwrt/releases/tag/mx4300-r8)。

已装兼容系统时，运行 `cat /tmp/sysinfo/board_name`，按结果选择对应的 `sysupgrade.bin`。板级标识 `linksys,homewrk` 对应文件名中的 `linksys_homewrk`，`linksys,mx4300` 对应 `linksys_mx4300`。建议沿用现有的 NSS 或 baseline 变体。r9 已完成离线镜像核验，尚未实机刷写测试。

[r7](https://github.com/RC-CHN/mx4200-immortalwrt/releases/tag/mx4300-r7) 和 [r6](https://github.com/RC-CHN/mx4200-immortalwrt/releases/tag/mx4300-r6) 使用受影响的旧组件，仅供历史对照与应急回退。

## 默认设置

| 项目 | 全新安装 / 恢复出厂的默认值 |
| --- | --- |
| 管理入口 | `http://192.168.1.1`；`root` / `Mx4300CN` |
| Wi-Fi 密码 | `Mx4300CN`，三频 WPA2-PSK，默认开启 |
| 主机名 | `mx4300-<出厂 MAC 后六位>` |
| Wi-Fi 名称 | `MX4300-<后六位>-2G`、`-5G`、`-5G2` |
| 地区、信道与带宽 | CN；2.4G：6 / HE20，5G：36 / HE80，5G2：149 / HE80 |
| 发射功率 | 当前源码默认三频自动。已发布的 r6、r7 默认设为 17 dBm，见[旧配置迁移与验证](docs/wifi-txpower.md) |
| 界面 | Vantage v1.0.19 + 中文翻译；自动明暗、网格背景，显示主机名 |
| 时区、WAN | Asia/Shanghai；DHCP 客户端 |
| NSS | NSS 版默认启用；LuCI 中可关闭，重启生效 |
| usteer | 默认启动，在 LAN 上协调 AP；保留上游策略 |
| SMB / NFS 服务 | 已安装，默认不启动，无预设共享目录 |

这些公开密码用于首次连接，配置网络时请改成自己的密码。配置保留升级不重置密码、SSID、主机名或用户的服务开关。r5 升级到 r6 时新主题会被选中；如果原来关闭了 usteer，需在“系统 → 启动项”启用，并检查其配置中的 `enabled` 开关。

主机名首次初始化时从出厂 MAC 生成：HomeWRK 读取 `devinfo/mac_address`，标准 MX4300 读取 `hw_mac_addr`。WebUI 登录页和登录后标题读取当前主机名，手动改名后随之变化。MAC 后六位不是绝对唯一标识；克隆配置到另一节点也会复制主机名，需逐台改名。身份读取失败时无线保持关闭，可经有线管理。

界面型号统一显示 MX4300；HomeWRK 的实际设备树、分区和升级校验身份仍是 `linksys,homewrk`。

### 底部按键

[Linksys 的 MX4300 说明](https://support.linksys.com/kb/article/1010-en/)把无标按钮列为预留键。r9 的 MX4300 与 HomeWRK 共用以下按键定义，行为取自设备树及默认脚本，尚未在实机上按键验证。

| 控件 | 正常进入 r9 后的行为 |
| --- | --- |
| 无标按钮 | GPIO 67，事件名 `wps`。短按不足 3 秒时脚本尝试 AP 端配对，按满 3 秒松开时尝试客户端配对。默认 AP 配置未启用 WPS。按键入口为 `/etc/rc.button/wps`。 |
| Reset | GPIO 52，事件名 `reset`。不足 1 秒松开会重启。已挂载 `/overlay` 时，按满 5 秒松开会清除配置并重启。详见 `/etc/rc.button/reset`。 |
| 电源滑块 | 控制供电。写入固件时保持通电。 |

## 包含的功能

- 完整 `wpad-openssl`：SAE、802.11s、802.11r 支持；usteer + LuCI，在运行时启用 hostapd 的 k/v 协调能力。
- WireGuard、TUN、全部 15 个已固定源码提供的 `kmod-nft-*`，含 TPROXY、socket、bridge、netdev、queue、compat、xfrm；另有 NFLOG、`ip-full`、支持 nftset 的 `dnsmasq-full`。
- 只预装代理所需内核与网络支持，代理客户端和订阅由用户自行选择。
- USB3、UAS、ext4、exFAT、块设备挂载；SMB 的 CIFS 客户端与 ksmbd 服务端；NFS v3/v4 客户端、v4 服务端及 LuCI 管理。
- iperf3、tcpdump-mini、conntrack，方便测量和排障。

**usteer 不会自动建立无线回程。** 无网线的节点仍需设置 802.11s 回程、主路由或桥接节点角色、信道和加密。默认 SSID 用于逐台初始化。漫游网络应设置一致的 SSID 与安全配置，再按需要配置 802.11r。当前未验证多节点回程、终端漫游及无线满载。

Vantage 的附加“防火墙概览”页暂不开放：它按 OpenWrt 25.12 的旧语义推断规则，与本构建 fw4 对否定协议（如 `!tcp`）的处理不同。主题、仪表盘和 LuCI 原生防火墙管理不受影响；避免把该附加页的推断当成实际防火墙结论。

## r9 新增功能

NSS 与 baseline 均预装下表中的功能。表中列出全新安装的默认行为，保留配置升级时以设备已有设置为准。

| 用途 | 新增支持 | 首次使用 |
| --- | --- | --- |
| 二层回程 | batman-adv、BATMAN V、BLA、batctl-full、LuCI 协议页、VXLAN | 不自动建接口或改桥。叠加 batman-adv 时先规划转发路径，避免在同一无线链路同时使用两套多跳转发。 |
| 流量整形 | CAKE、IFB、SQM 和 LuCI、带 libbpf 的 tc-full、内核 BPF 分类器和动作 | SQM 默认关闭。`tc-full` 已支持 BPF，与 `tc-bpf` 互斥。开启整形后用 `tc -s qdisc show` 确认流量命中队列，尤其要检查加速路径。 |
| 手机应急上网 | Android 的 RNDIS、CDC Ethernet、NCM，以及 iPhone 的 ipheth、usbmuxd 和配对工具 | 接线后在手机开启共享，必要时确认信任。用 `ip link` 查看接口，自行配置 DHCP 和路由优先级。不会自动切 WAN。 |
| USB 串口和远程设备 | CDC ACM、CH341、CP210x、FTDI、PL2303、picocom、USB/IP 客户端与服务端 | 用 `ls /dev/ttyUSB* /dev/ttyACM*` 查串口。USB/IP 服务端默认关闭，未导出设备。仅在受信网络按需开启。 |
| 无线与邻居 | iw-full、iwinfo、hostapd-utils、bridge、ethtool-full、lldpd 和 LuCI、WiFi History | LLDP 只在 LAN 接收。运行 `lldpcli show neighbors` 查看邻居。无线记录每 30 秒更新到内存中的 `/var/lib/wifihistory/history.json`，重启清空。 |
| 链路排障与唤醒 | mtr-nojson、fping、bmon、etherwake 和 LuCI 网络唤醒 | 用 `mtr` 看路径、`bmon` 看各接口流量。在 LuCI 按需发送唤醒包。 |
| 内核异常记录 | pstore、ramoops 和板级设备树预留 | 预留 1 MiB RAM。异常重启后先查 `dmesg \| grep -E 'pstore\|ramoops'` 和 `ls /sys/fs/pstore`。 |

[ramoops](https://docs.kernel.org/admin-guide/ramoops.html) 使用物理地址 `0x52000000–0x520fffff`，控制台占 256 KiB，内核日志每条最多使用 256 KiB 的记录区。实际能否恢复日志取决于重启期间引导程序是否保留这段内存。断电后不能依赖它恢复记录。

## NSS 的开关与边界

默认 NSS 镜像使用支持 Mesh 的 **NSS 固件 11.4**。在 **网络 → NSS 无线加速** 查看保存的设置、实际运行状态与启动保护状态，保存后重启生效。命令行关闭：

```sh
uci set nss-wifi.general.offload='0'
uci commit nss-wifi
reboot
```

改为 `1` 并重启可恢复。不要在线卸载、重载 ath11k 总线驱动。NSS 无线加速与 PPE 有线流卸载分别控制；关闭 NSS 不等于关闭 PPE。也不承诺 NSS 加速 WireGuard 加密或所有透明代理路径。

启动保护会在正常启动约两分钟后清除标记；若异常启动留下标记，下次使用普通无线驱动。页面提供清除旧标记并在下次启动重试的入口。此保护不等于双内核自动回滚。

## GitHub Actions 编译与发布

[MX4300 pinned firmware](https://github.com/RC-CHN/mx4200-immortalwrt/actions/workflows/pinned-release.yml) 使用 `local/sources.lock.json` 和同一套本地构建脚本。在两台独立的 GitHub 托管运行器上并行编译 NSS 和 baseline，每台分别生成 HomeWRK 与 MX4300 的三种镜像。

- **试编译**，在 Actions 中选择该工作流，点击 Run workflow。默认完整编译，下载页的 `nss` 和 `baseline` 两份构建产物保留三天。勾选 `prepare_only` 可仅检查环境、源码、补丁与配置。手动运行不发布版本。
- **发布新版**，先把源码锁里的 `build_revision` 递增并提交。确认提交后推送对应标签，例如版本号为 10 时用 `mx4300-r10`。工作流会核对标签与源码锁，验证两套固件、APK 签名和内核 ABI，汇总对应源码与 SHA-256 清单，再创建预发布草稿。全部 18 个附件的大小和 GitHub 返回的 SHA-256 都吻合才公开。
- **排查失败**，在 Actions 中查看失败步骤。已有同名发布或草稿时流程会停止，请先核对该版本的提交和附件。勿移动已发布的标签。运行器在每次构建时生成签名密钥，附件只包含对应公钥。重编同版本也要分别保留配套软件包。

普通分支推送只进行轻量检查。旧的滚动构建工作流另行保留，使用 `user/default` 配置。

## 本地构建

使用普通用户在 Linux 上编译。Debian/Ubuntu 所需依赖可按下例安装：

```sh
sudo apt-get update
sudo apt-get install build-essential clang flex bison g++ gawk gcc-multilib \
  gettext git libncurses-dev libssl-dev libelf-dev python3 python3-setuptools \
  rsync swig unzip zlib1g-dev file wget curl cpio patch perl pkgconf \
  time bzip2 xz-utils zstd kmod device-tree-compiler

git clone https://github.com/RC-CHN/mx4200-immortalwrt.git
cd mx4200-immortalwrt
python3 scripts/build_local.py nss all --work "$HOME/mx4300-build" -j 32
python3 scripts/build_local.py baseline all --work "$HOME/mx4300-build" -j 32
python3 scripts/verify_local.py all --work "$HOME/mx4300-build"
```

ARM64 主机无需 `gcc-multilib`。至少预留 30 GiB；两套完整构建建议预留 80 GiB 以上，实际需求随缓存与归档增长。按 CPU 和内存调整 `-j`；52 核 / 104 线程、64 GiB 主机使用两套各 `-j32`，合计最多 64 个编译任务。可同时运行两条构建命令，下载缓存与构建目录相互独立。

`all` 可替换为 `prepare`、`download`、`toolchain`、`compile` 或 `collect`。默认继承代理环境变量，也可用 `--proxy http://HOST:PORT` 或 `--no-proxy`。大型源码、日志、签名密钥和产物均写入 `--work`，不要提交该目录。

构建入口为 [scripts/build_local.py](scripts/build_local.py)，版本锁为 [local/sources.lock.json](local/sources.lock.json)，通用配置为 [local/mesh.config](local/mesh.config)。本地构建不执行 `user/default/custom.sh`。

- `artifacts/<variant>/bin/targets/qualcommax/ipq807x/`：各机型的临时启动、安装和升级镜像。
- `artifacts/<variant>/bin/packages/`：同次构建的软件包仓库。
- `artifacts/<variant>/build-record/`：源码锁、解析配置、定制文件、模块缓存记录、镜像校验报告和仓库公钥。
- `logs/`：构建日志。旧产物应先归档，选择镜像时以当前 `profiles.json` 为准。

使用同次构建的 kmod 包，不能强装其他 snapshot 的模块。构建脚本先核对实际内核 ABI，再决定是否重编外置模块；仅看版本字符串或 vermagic 不能证明缓存正确。定制覆盖文件也有归属记录，删除旧主题会同步清理，而遇到手动改过的文件会停止，不直接覆盖。

旧滚动构建工作流的说明见[历史上游 README](docs/upstream-README.md)。

## 刷机、验证与许可

先阅读 [安装与恢复要点](docs/homewrk-recovery.md) 和 [测试记录](docs/validation.md)。首次写 NAND 前必须核实身份、离线保存完整分区备份、验证恢复入口，并先从内存启动待刷镜像。已经运行兼容 ImmortalWrt 后通常可通过 LAN / LuCI / SSH 升级；TTL 留作启动失败时的恢复手段。

r5 曾在一台 HomeWRK 完成 NAND 安装、保留配置网络升级、NSS 开关/启动保护和有线负载测试。各版本的实测范围见 [测试记录](docs/validation.md)。

本仓库保留 [GPLv3 许可文本](LICENSE)。包含与引用的各项目按各自许可分发，详见 [第三方来源与修改说明](THIRD_PARTY_NOTICES.md)。NSS 固件为上游提供的二进制固件，使用自身发行许可；整套镜像并非所有组件都采用同一许可。
