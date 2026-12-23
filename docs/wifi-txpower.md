# MX4300 / HomeWRK 三频发射功率

**已刷 r6、r7 的设备直接改无线配置就能取消固定的 17 dBm，无需重刷或恢复出厂。** 每台路由器单独操作。建议用网线登录，应用时 Wi-Fi 会短暂中断，无线回程下的节点也会暂时离线。

## 已刷好的设备

### 用 LuCI 调整

1. 打开「网络 → 无线」，在第一个无线设备下点「编辑」。
2. 在「设备配置 → 常规设置」里把「最大传输功率」改为「驱动默认」，保留国家代码 `CN`，点「保存」。
3. 对另两个无线设备重复操作，最后统一点「保存并应用」。同一射频上的多个 SSID 共用这个设置。

### 用 SSH 调整

以下命令在路由器上以 root 执行。先检查设备名和现有设置，不会打印 Wi-Fi 密码。

```sh
uci show wireless | grep -E '=wifi-device$|\.(country|channel|txpower)='
```

下面这段适用于默认的 `radio0`、`radio1`、`radio2`。只清除数值恰好为 `17` 的设备级 `txpower`，保留其他值。如果有意让某个频段保持 17 dBm，先从循环列表中移除该设备名。LuCI 和 SSH 两种方法任选一种即可。

```sh
(
    set -e
    pending="$(uci changes wireless)"
    [ -z "$pending" ] || { echo '请先处理未提交的无线配置'; exit 1; }
    targets=""
    for r in radio0 radio1 radio2; do
        [ "$(uci -q get wireless.$r)" = wifi-device ] || continue
        [ "$(uci -q get wireless.$r.txpower)" = 17 ] || continue
        targets="$targets $r"
    done
    [ -n "$targets" ] || { echo '没有需要清除的 17 dBm 设置'; exit 0; }
    umask 077
    backup="$(mktemp /root/wireless.before-auto.XXXXXX)"
    cat /etc/config/wireless > "$backup"
    echo "无线配置备份保存在 $backup"
    for r in $targets; do
        uci delete "wireless.$r.txpower"
    done
    uci commit wireless
    wifi reload
)
```

备份里含无线密码，请妥善保管。如果需要立即回滚，且之后没改过其他无线设置，把下面的文件名替换成刚才显示的实际路径再执行。恢复会覆盖整份无线配置。

```sh
cp /root/wireless.before-auto.XXXXXX /etc/config/wireless && wifi reload
```

## 验证

等三个频段重新上线后执行以下命令。

```sh
uci show wireless | grep -E '=wifi-device$|\.(country|txpower)='
iw dev | grep -E 'phy#|Interface |channel |txpower '
iw reg get
```

- 目标设备的 `.txpower` 行消失就表示已经清除了固定值。正常重启后仍然有效。
- `iw dev` 显示驱动报告的当前功率。即使仍显示 17 dBm，也可能已经处于自动模式。实际功率受信道、地区规则、硬件校准和驱动限制，自动模式不保证提高功率。
- `iw reg get` 可查看各射频的地区规则。出现 `self-managed` 时，检查对应的 `phy#` 段。

例如，5.8 GHz 的「当前功率」从 17 dBm 变为 25 dBm，读数增加 8 dB，对应功率从约 50 mW 增至 316 mW。这个数值来自驱动，不能用来推算覆盖面积。比较无线回程时，保持节点位置、信道和带宽不变，分别测试两个方向的吞吐量和丢包率。

## 哪些固件会写入固定值

| 场景 | 行为 |
| --- | --- |
| 用本次修改后的源码重新构建，首次初始化或恢复出厂 | NSS 和 baseline 两版的三频都省略 `txpower`，由驱动自动管理。国家代码仍为 `CN`，信道和带宽保持原值。 |
| 已发布的 r6、r7 镜像首次初始化或恢复出厂 | 旧脚本仍会写入 17 dBm，需再次按上面的方法调整。 |
| 正常重启或保留配置升级 | 保留现有无线配置，包括已保存的 17 dBm。升级后如有旧值，手动清除一次即可。 |

[初始化入口](../local/files/etc/uci-defaults/99-mx4300) 设置首次启动标记。[三频初始化脚本](../local/files/etc/init.d/mx4300-firstboot) 只在 `wifi_pending=1` 时执行，成功后将标记清零。无需禁用该服务或删除脚本。
