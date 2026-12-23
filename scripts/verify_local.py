#!/usr/bin/env python3
"""Verify built images and inspect their actual sysupgrade root filesystems."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile


REQUIRED = {
    'base-files', 'wpad-openssl', 'usteer', 'luci-app-usteer',
    'luci-theme-vantage', 'luci-app-vantage',
    'luci-i18n-vantage-zh-cn', 'luci-i18n-vantage-theme-zh-cn',
    'luci-proto-wireguard', 'wireguard-tools', 'kmod-wireguard', 'kmod-tun',
    'kmod-ath11k-ahb', 'kmod-usb3', 'kmod-usb-dwc3-qcom',
    'kmod-usb-storage-uas', 'kmod-fs-ext4', 'kmod-fs-exfat',
    'block-mount', 'usbutils', 'iperf3', 'tcpdump-mini',
    'kmod-inet-diag', 'kmod-netlink-diag', 'ip-full', 'dnsmasq-full',
    'nftables-json', 'kmod-nfnetlink-log',
    'kmod-fs-cifs', 'cifsmount', 'kmod-fs-ksmbd', 'ksmbd-server', 'luci-app-ksmbd',
    'kmod-fs-nfs-v3', 'kmod-fs-nfs-v4', 'kmod-fs-nfsd',
    'nfs-utils-v4', 'nfs-kernel-server-v4', 'nfs-kernel-server-utils', 'luci-app-nfs',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def output(argv):
    return subprocess.check_output(list(map(str, argv)), text=True).strip()


def aarch64(path):
    with path.open('rb') as stream:
        header = stream.read(20)
    require(header[:6] == b'\x7fELF\x02\x01' and
            int.from_bytes(header[18:20], 'little') == 183,
            f'Not an AArch64 ELF: {path}')


def verify_uhttpd(entries, expected):
    for package in ('uhttpd', 'uhttpd-mod-ubus'):
        actual = entries.get(package, {}).get('V')
        require(actual == expected, f'{package}: expected {expected}, got {actual}')


def verify_web_payload(source, artifact, fs, directory, version):
    """Compare the installed server and plugin with the signed APK payloads."""
    keys, root = directory / 'keys', directory / 'web-payload'
    keys.mkdir()
    root.mkdir()
    key = source / 'public-key.pem'
    require((fs / 'etc/apk/keys/public-key.pem').read_bytes() == key.read_bytes(),
            'Image APK key differs from the build key')
    shutil.copy2(key, keys)
    apk = [source / 'staging_dir/host/bin/apk', '--no-network', '--keys-dir', keys]
    for package, path in (('uhttpd', 'usr/sbin/uhttpd'), ('uhttpd-mod-ubus', 'usr/lib/uhttpd_ubus.so')):
        packages = list((artifact / 'bin/packages').glob(f'*/base/{package}-{version}.apk'))
        require(len(packages) == 1, f'Expected one matching APK for {package}')
        output([*apk, 'verify', packages[0]])
        output([*apk, 'extract', '--no-chown', '--destination', root, packages[0]])
        aarch64(fs / path)
        require((fs / path).read_bytes() == (root / path).read_bytes(),
                f'{path} differs from the signed APK')


def verify_ramoops(dtb, compatible):
    """Check the deployed reservation against every other static DT range."""
    def cells(node, name):
        return [int(x, 16) for x in output(['fdtget', '-t', 'x', dtb, node, name]).split()]

    require(output(['fdtget', '-t', 's', dtb, '/', 'compatible']).split()[0] == compatible,
            'Wrong device tree in FIT')
    root = '/reserved-memory'
    require(cells(root, '#address-cells') == cells(root, '#size-cells') == [2],
            'Unexpected reserved-memory cell width')
    name = 'ramoops@52000000'
    node = root + '/' + name
    require(output(['fdtget', '-t', 's', dtb, node, 'compatible']) == 'ramoops',
            'Missing ramoops backend')
    require(cells(node, 'reg') == [0, 0x52000000, 0, 0x100000] and
            cells(node, 'record-size') == cells(node, 'console-size') == [0x40000],
            'Unexpected ramoops geometry')
    for other in output(['fdtget', '-l', dtb, root]).split():
        if other == name:
            continue
        values = cells(root + '/' + other, 'reg')
        require(values and len(values) % 4 == 0, f'Unexpected reserved range: {other}')
        for i in range(0, len(values), 4):
            hi, lo, size_hi, size_lo = values[i:i + 4]
            base = (hi << 32) | lo
            size = (size_hi << 32) | size_lo
            require(base >= 0x52100000 or base + size <= 0x52000000,
                    f'ramoops overlaps {other}')


def verify_fit(fit, directory, compatible):
    config = output(['fdtget', '-t', 's', fit, '/configurations', 'default'])
    image = output(['fdtget', '-t', 's', fit, '/configurations/' + config, 'fdt'])
    data = output(['fdtget', '-t', 'bx', fit, '/images/' + image, 'data'])
    dtb = directory / 'board.dtb'
    dtb.write_bytes(bytes(int(x, 16) for x in data.split()))
    verify_ramoops(dtb, compatible)


def verify_r9(fs, packages, selected, modules):
    require(selected <= packages, f'Missing requested packages: {sorted(selected - packages)}')
    conflicts = {'iw', 'ethtool', 'batctl-default', 'batctl-tiny', 'tc-tiny', 'tc-bpf'} & packages
    require(not conflicts, f'Conflicting utility variants: {sorted(conflicts)}')
    # CONFIG_WIFI_SCRIPTS_UCODE supplies the iwinfo CLI through wifi-scripts.
    cli = fs / 'usr/bin/iwinfo'
    require(cli.stat().st_mode & 0o111 and cli.read_bytes().startswith(b'#!/usr/bin/ucode\n') and
            all((fs / 'usr/share/ucode' / p).is_file() for p in ('iwinfo.uc', 'wifi/utils.uc')),
            'Missing executable iwinfo frontend or its ucode dependencies')
    for binary in ('usr/sbin/iw', 'usr/bin/ucode', 'usr/sbin/bridge', 'usr/sbin/hostapd_cli',
                   'usr/sbin/ethtool', 'usr/bin/etherwake',
                   'usr/sbin/lldpd', 'usr/sbin/lldpcli', 'usr/sbin/mtr', 'usr/bin/fping', 'usr/bin/picocom',
                   'usr/sbin/bmon', 'usr/libexec/tc-full',
                   'usr/libexec/batctl-full', 'usr/sbin/usbmuxd', 'usr/bin/idevicepair',
                   'usr/sbin/usbip', 'usr/sbin/usbipd'):
        aarch64(fs / binary)
    tc = fs / 'usr/libexec/tc-full'
    # The firmware strips section headers. Read the loader's dynamic tables.
    require('libbpf.so' in output(['readelf', '-d', tc]) and
            'bpf_object__load' in output(['readelf', '--use-dynamic', '-s', '-W', tc]),
            'tc-full lacks libbpf support')
    for alias, command in (('sbin/tc', 'tc-full'), ('usr/sbin/batctl', 'batctl-full')):
        require((fs / alias).readlink().name == command, f'Unexpected target for {alias}')
    for name in ('batman-adv', 'sch_cake', 'ifb', 'act_bpf', 'cls_bpf', 'vxlan',
                 'pstore', 'ramoops', 'rndis_host', 'cdc_ether', 'cdc_ncm', 'ipheth',
                 'cdc-acm', 'ch341', 'cp210x', 'ftdi_sio', 'pl2303',
                 'usbip-core', 'vhci-hcd', 'usbip-host'):
        aarch64(modules / (name + '.ko'))
    for driver in ('pstore', 'ramoops'):
        require(any(path.is_file() and driver in path.read_text().split()
                    for path in (fs / 'etc/modules-boot.d').glob('*-' + driver)),
                f'{driver} not set to load at boot')
    require("option enable '0'" in (fs / 'etc/config/usbipd').read_text(),
            'USB/IP must be opt-in')
    require("option enabled '0'" in (fs / 'etc/config/sqm').read_text(),
            'SQM must be opt-in')
    lldp = (fs / 'etc/config/lldpd').read_text()
    require("option readonly_mode '1'" in lldp and "list interface 'lan'" in lldp,
            'LLDP must default to receive-only on LAN')
    for service in ('lldpd', 'wifihistory'):
        require(any(p.is_symlink() and p.readlink().name == service
                    for p in (fs / 'etc/rc.d').glob('S[0-9][0-9]' + service)),
                f'{service} not set to start on clean install')


def verify(work, variant):
    source = work / 'sources' / ('immortalwrt' if variant == 'baseline' else 'immortalwrt-nss')
    artifact = work / 'artifacts' / variant
    target = artifact / 'bin/targets/qualcommax/ipq807x'
    host = source / 'staging_dir/host/bin'
    profiles = json.loads((target / 'profiles.json').read_text())
    lock = json.loads((artifact / 'build-record/sources.lock.json').read_text())
    requested = (artifact / 'build-record/requested.config').read_text()
    nft_packages = set(re.findall(r'^CONFIG_PACKAGE_(kmod-nft-[^=\n]+)=y$', requested, re.M))
    available = set(re.findall(r'^Package: (.+)$', (source / 'tmp/.packageinfo').read_text(), re.M))
    available_nft = {name for name in available if name.startswith('kmod-nft-')}
    # CONFIG_PACKAGE_* also includes non-package flags such as dnsmasq_full_nftset.
    selected = set(re.findall(r'^CONFIG_PACKAGE_([^=\n]+)=y$', requested, re.M)) & available
    require(nft_packages == available_nft, 'Not all nftables extension packages are selected')
    require(profiles['git_commit'] == lock['source']['commit'], 'Source commit mismatch')
    expected_code = f'local-{variant}-{lock["source"]["commit"][:12]}-r{lock["build_revision"]}'
    require(profiles['version_code'] == expected_code, 'Build record and image revision differ')
    module_cache = None
    if lock['build_revision'] >= 3:
        module_cache = json.loads((artifact / 'build-record/kernel-module-cache.json').read_text())
        require(module_cache['schema'] == 1 and module_cache['source_commit'] == profiles['git_commit'],
                'Missing compatible external-module rebuild record')
        require(module_cache['vermagic'] == profiles['linux_kernel']['vermagic'] and
                module_cache['kernel'] == 'linux-' + profiles['linux_kernel']['version'],
                'External-module cache ABI differs from image kernel')
    require(profiles['target'] == 'qualcommax/ipq807x', 'Wrong image target')
    require(set(profiles['profiles']) == {'linksys_homewrk', 'linksys_mx4300'}, 'Wrong device set')
    subprocess.run(['sha256sum', '--check', '--quiet', 'sha256sums'], cwd=target, check=True)
    reports = []
    scratch = work / 'verification'
    scratch.mkdir(exist_ok=True)
    for device, profile in profiles['profiles'].items():
        compatible = device.replace('_', ',', 1)
        for image in profile['images']:
            path = target / image['name']
            require(path.is_file() and path.stat().st_size == image['size'], f'Wrong size: {path}')
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            require(digest == image['sha256'], f'Wrong checksum: {path}')
        image = next(i for i in profile['images'] if i['type'] == 'sysupgrade')
        with tempfile.TemporaryDirectory(prefix=f'{variant}-{device}-', dir=scratch) as directory:
            directory = Path(directory)
            metadata = directory / 'metadata.json'
            subprocess.run([host / 'fwtool', '-i', metadata, target / image['name']], check=True)
            meta = json.loads(metadata.read_text())
            require(meta['supported_devices'] == [compatible], f'Wrong sysupgrade identity: {device}')
            # fwtool stores REVISION from getver.sh, whereas profiles.json uses
            # CONFIG_VERSION_CODE. A pinned shallow clone has an r0-<sha> ID.
            revision = subprocess.check_output([source / 'scripts/getver.sh'], cwd=source, text=True).strip()
            require(meta['version']['revision'] == revision, 'Wrong image source revision')
            require(meta['version']['board'] == device and meta['version']['target'] == profiles['target'],
                    'Wrong image board or target')
            with tarfile.open(target / image['name']) as archive:
                with archive.extractfile(f'sysupgrade-{device}/root') as stream:
                    with (directory / 'root.squashfs').open('wb') as destination:
                        shutil.copyfileobj(stream, destination)
                if lock['build_revision'] >= 9:
                    fit = directory / 'kernel.itb'
                    with archive.extractfile(f'sysupgrade-{device}/kernel') as stream:
                        fit.write_bytes(stream.read())
                    verify_fit(fit, directory, compatible)
                    ram = next(i for i in profile['images'] if 'initramfs' in i['name'])
                    verify_fit(target / ram['name'], directory, compatible)
            fs = directory / 'fs'
            # Device nodes are irrelevant to this payload inspection and need
            # root privileges to extract. All checked files live outside dev/.
            subprocess.run([host / 'unsquashfs4', '-no-progress', '-processors', '2',
                            '-excludes', '-dest', fs, directory / 'root.squashfs', 'dev'],
                           check=True, stdout=subprocess.DEVNULL)
            installed = (fs / 'lib/apk/db/installed').read_text()
            entries = {}
            for block in installed.split('\n\n'):
                fields = dict(re.findall(r'^([PVD]):(.*)$', block, re.M))
                if 'P' in fields:
                    entries[fields['P']] = fields
            packages = set(entries)
            if lock['build_revision'] >= 8:
                verify_uhttpd(entries, lock['uhttpd']['version'])
                verify_web_payload(source, artifact, fs, directory, lock['uhttpd']['version'])
            # Inspect the delivered filesystem, including executable modes;
            # source overlays alone do not prove that the image contains them.
            overlay_files = {}
            for overlay in ('files', 'nss-files') if variant == 'nss' else ('files',):
                root = artifact / 'build-record/local-inputs' / overlay
                for item in root.rglob('*'):
                    if item.is_file():
                        overlay_files[item.relative_to(root)] = item
            for relative, original in overlay_files.items():
                delivered = fs / relative
                require(delivered.is_file() and delivered.read_bytes() == original.read_bytes(),
                        f'Custom image payload differs: {relative}')
                require(delivered.stat().st_mode & 0o111 == original.stat().st_mode & 0o111,
                        f'Custom executable mode differs: {relative}')
            require(profiles['version_code'] in (fs / 'usr/lib/os-release').read_text(),
                    'Wrong local firmware version')
            require(REQUIRED <= packages, f'{device}: missing packages {sorted(REQUIRED - packages)}')
            require('luci-theme-argon' not in packages, 'Old Argon package remains installed')
            require(not (fs / 'www/luci-static/argon/css/mx4300.css').exists(),
                    'Deleted Argon overlay remains in the image')
            require(not (fs / 'usr/share/ucode/luci/template/themes/argon/sysauth.ut').exists(),
                    'Deleted Argon login template remains in the image')
            require('/luci-static/vantage' in (fs / 'etc/uci-defaults/99-mx4300').read_text(),
                    'Vantage is not the clean-install default')
            require("option theme 'auto'" in (fs / 'etc/config/vantage_theme').read_text(),
                    'Vantage does not default to automatic colour mode')
            # The modern CSS must not be mangled by the legacy CSS minifier.
            css = source / 'feeds/vantage/luci-theme-vantage/htdocs/luci-static/vantage/vantage.css'
            require((fs / 'www/luci-static/vantage/vantage.css').read_bytes() == css.read_bytes(),
                    'Vantage CSS differs from the pinned source')
            menu = json.loads((fs / 'usr/share/luci/menu.d/zz-luci-app-vantage.json').read_text())
            require('admin/dashboard' in menu and 'admin/network/firewall/overview' not in menu,
                    'Incompatible optional Vantage firewall overview must not be exposed')
            require(nft_packages <= packages, f'{device}: missing nftables extensions')
            require(not {'sing-box', 'sing-box-tiny', 'luci-app-homeproxy', 'luci-app-openclash',
                         'luci-app-passwall', 'luci-app-passwall2'} & packages,
                    'Proxy applications must remain a separate user choice')
            require(not {'nfs-utils', 'nfs-kernel-server', 'dnsmasq'} & packages,
                    'Conflicting package variants in rootfs')
            require('luci-app-advanced-reboot' not in packages, 'Unexpected reboot partition selector')
            kernel = profiles['linux_kernel']['version']
            kernel_abi = (f'{kernel}~{profiles["linux_kernel"]["vermagic"]}'
                          f'-r{profiles["linux_kernel"]["release"]}')
            require(entries['kernel']['V'] == kernel_abi, 'Installed kernel ABI differs from image metadata')
            for name, fields in entries.items():
                if name.startswith('kmod-'):
                    require(f'kernel={kernel_abi}' in fields.get('D', '').split(),
                            f'Package {name} does not match the installed kernel ABI')
            modules = fs / 'lib/modules' / kernel
            if lock['build_revision'] >= 9:
                verify_r9(fs, packages, selected, modules)
            if lock['build_revision'] >= 7:
                for module_name, handler in (('cfg80211', 'nl80211_testmode_do'),
                                             ('mac80211', 'ieee80211_testmode_cmd'),
                                             ('ath11k', 'ath11k_tm_cmd')):
                    symbols = output(['nm', '--defined-only', modules / f'{module_name}.ko'])
                    require(re.search(rf'^[0-9a-fA-F]+ [tT] {handler}$', symbols, re.M),
                            f'{device}: {module_name} lacks {handler}')
            for name in ('wireguard', 'ath11k', 'ath11k_ahb', 'xhci-hcd', 'dwc3-qcom', 'uas',
                         'tun', 'nft_tproxy', 'nft_socket', 'nft_meta_bridge',
                         'nft_queue', 'nft_compat', 'nfnetlink_log',
                         'cifs', 'ksmbd', 'nfs', 'nfsv3', 'nfsv4', 'nfsd'):
                module = modules / f'{name}.ko'
                aarch64(module)
                require(output(['modinfo', '-F', 'vermagic', module]).startswith(kernel + ' '),
                        f'Kernel mismatch: {name}')
            aarch64(fs / 'usr/bin/wg')
            aarch64(fs / 'usr/sbin/wpad')
            for binary in ('usr/sbin/mount.cifs', 'sbin/mount.nfs', 'usr/libexec/ksmbd.tools',
                           'usr/sbin/rpc.nfsd', 'usr/sbin/exportfs'):
                aarch64(fs / binary)
            require((fs / 'etc/uci-defaults/98-local-mesh').is_file(), 'Missing roaming startup policy')
            steering = (fs / 'etc/uci-defaults/98-local-mesh').read_text()
            require('/etc/init.d/usteer enable' in steering and
                    'usteer.@usteer[0].enabled=1' in steering and
                    '/tmp/mx4300-config-restored' in steering,
                    'Wrong usteer clean-install/upgrade policy')
            aarch64(fs / 'sbin/usteerd')
            service_policy = fs / 'etc/uci-defaults/99-local-services'
            original_policy = artifact / 'build-record/local-inputs/files/etc/uci-defaults/99-local-services'
            require(service_policy.read_bytes() == original_policy.read_bytes() and
                    service_policy.stat().st_mode & 0o111, 'Missing sharing startup policy')
            require(not re.search(r'^\s*[^#\s]', (fs / 'etc/exports').read_text(), re.M),
                    'Unexpected preconfigured NFS exports')
            require(not re.search(r'^\s*config\s+share\b', (fs / 'etc/config/ksmbd').read_text(), re.M),
                    'Unexpected preconfigured SMB shares')
            params = output(['modinfo', '-p', modules / 'ath11k.ko'])
            if variant == 'nss':
                require({'kmod-nss-wifi-drv', 'nss-firmware-ipq807x', 'ppe-help'} <= packages,
                        'Missing NSS payload')
                aarch64(modules / 'nss-wifi-drv.ko')
                require(output(['modinfo', '-F', 'vermagic', modules / 'nss-wifi-drv.ko']).startswith(kernel + ' '),
                        'NSS driver kernel mismatch')
                require('nss_offload:' in params, 'ath11k lacks NSS support')
                config = (fs / 'etc/config/nss-wifi').read_text()
                require("option offload '1'" in config and "option firmware '11.4'" in config,
                        'Wrong NSS defaults')
                for core in (0, 1):
                    require((fs / f'lib/firmware/qca-nss{core}-retail-11.4.bin').stat().st_size > 4096,
                            'Missing mesh-capable NSS firmware')
            else:
                require('kmod-nss-wifi-drv' not in packages and 'nss_offload:' not in params,
                        'Baseline unexpectedly contains NSS offload')
            reports.append({'device': device, 'compatible': compatible, 'images_verified': len(profile['images']),
                            'installed_packages': len(packages), 'kernel': kernel,
                            'uhttpd_packages': {p: entries[p]['V'] for p in ('uhttpd', 'uhttpd-mod-ubus')
                                                if p in entries},
                            'sysupgrade_sha256': image['sha256'], 'nss_default_on': variant == 'nss',
                            'nft_extensions': sorted(nft_packages), 'sharing_default_off': True,
                            'theme': 'vantage', 'usteer_default_on': True,
                            'kernel_package_abi': kernel_abi})
            if lock['build_revision'] >= 9:
                reports[-1].update(ramoops_address='0x52000000', ramoops_bytes=0x100000,
                                   checked_fits=['sysupgrade', 'initramfs'],
                                   requested_packages_verified=sorted(selected),
                                   usbipd_default_on=False, sqm_default_on=False,
                                   lldpd_default='lan receive only')
    report = {'variant': variant, 'source_commit': profiles['git_commit'],
              'version_code': profiles['version_code'],
              'kernel': profiles['linux_kernel'], 'hardware_tested': False, 'devices': reports,
              'external_module_cache': module_cache}
    (artifact / 'build-record/verification.json').write_text(json.dumps(report, indent=2) + '\n')
    shutil.copy2(source / 'public-key.pem', artifact / 'build-record/public-key.pem')
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('variant', choices=('baseline', 'nss', 'all'))
    parser.add_argument('--work', type=Path, default=Path('/data/mx4300-op'))
    args = parser.parse_args()
    for variant in ('baseline', 'nss') if args.variant == 'all' else (args.variant,):
        verify(args.work.resolve(), variant)
