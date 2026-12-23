"""Build and validate the actual ramoops hunks without a firmware checkout."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from scripts.build_local import ROOT, apply_locked_patch
from scripts.verify_local import verify_ramoops


PATCH = ROOT / 'local/patches/ipq8174-ramoops.patch'
PIN = json.loads((ROOT / 'local/sources.lock.json').read_text())['ramoops']


class NetworkTools(unittest.TestCase):
    def test_both_layouts_and_overlap_guard(self):
        self.assertEqual(hashlib.sha256(PATCH.read_bytes()).hexdigest(), PIN['patch_sha256'])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dts = root / 'target/linux/qualcommax/dts'
            dts.mkdir(parents=True)
            for name, model in (('homewrk', 'HomeWRK'), ('mx4300', 'MX4300')):
                # Only the chosen-node context differs between the two patches.
                chosen = ('bootargs-append = " root=/dev/ubiblock0_1";'
                          if name == 'homewrk' else '/*\n\t\t */')
                source = f'''/dts-v1/;

/ {{
	reserved-memory {{
		#address-cells = <2>;
		#size-cells = <2>;
		dump@51000000 {{ reg = <0 0x51000000 0 0x100000>; }};
	}};
}};
/ {{
	model = "Linksys {model}";
	compatible = "linksys,{name}", "qcom,ipq8074";

	chosen {{
		{chosen}
	}};
}};
'''
                (dts / f'ipq8174-{name}.dts').write_text(source)

            def run(label, argv):
                subprocess.run(argv, cwd=root, check=True)

            for _ in range(2):
                apply_locked_patch(root, PATCH, PIN['patch_sha256'], 'ramoops', run)
            for board in ('homewrk', 'mx4300'):
                content = (dts / f'ipq8174-{board}.dts').read_text()
                self.assertEqual(content.count('ramoops@'), 1)
                dtb = root / 'test.dtb'
                for start, overlaps in [('51000000', False), ('51f80000', True), ('52100000', False)]:
                    subprocess.run(['dtc', '-q', '-I', 'dts', '-O', 'dtb', '-o', dtb, '-'],
                                   input=content.replace('51000000', start), text=True, check=True)
                    if overlaps:
                        with self.assertRaisesRegex(ValueError, 'overlaps'):
                            verify_ramoops(dtb, 'linksys,' + board)
                    else:
                        verify_ramoops(dtb, 'linksys,' + board)

    def test_common_profile(self):
        config = (ROOT / 'local/mesh.config').read_text()
        packages = set(re.findall(r'^CONFIG_PACKAGE_(.+)=y$', config, re.M))
        wanted = set('''batctl-full kmod-batman-adv luci-proto-batman-adv
            kmod-sched-cake kmod-ifb tc-full kmod-sched-bpf kmod-vxlan vxlan
            kmod-pstore kmod-ramoops kmod-usb-net-rndis kmod-usb-net-cdc-ether
            kmod-usb-net-cdc-ncm kmod-usb-net-ipheth usbmuxd libimobiledevice-utils
            kmod-usb-serial-ch341 kmod-usb-serial-cp210x kmod-usb-serial-ftdi kmod-usb-serial-pl2303
            usbip-client usbip-server kmod-usbip-client kmod-usbip-server
            iw-full iwinfo hostapd-utils ip-bridge ethtool-full lldpd luci-app-lldpd
            luci-app-wifihistory mtr-nojson fping picocom etherwake luci-app-wol bmon'''.split())
        self.assertFalse(wanted - packages, sorted(wanted - packages))
        self.assertFalse({'iw', 'ethtool', 'tc-tiny', 'tc-bpf', 'batctl-default'} & packages)

    def test_network_defaults(self):
        cfg = ROOT / 'local/files/etc/config'
        self.assertEqual(re.findall(r"option enable '(\d)'", (cfg / 'usbipd').read_text()), ['0'])
        text = (cfg / 'lldpd').read_text()
        self.assertEqual(re.findall(r"list interface '([^']+)'", text), ['lan'])
        self.assertIn("option readonly_mode '1'", text)
