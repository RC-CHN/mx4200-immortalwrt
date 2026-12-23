"""Check the pinned uHTTPd update and reject partially upgraded sysupgrade images."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts.build_local import ROOT, apply_locked_patch
from scripts.verify_local import verify_uhttpd


PATCH = ROOT / 'local/patches/uhttpd-security.patch'
PIN = json.loads((ROOT / 'local/sources.lock.json').read_text())['uhttpd']


class UhttpdUpdate(unittest.TestCase):
    def test_patch_is_locked_and_repeatable(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            recipe = source / 'package/network/services/uhttpd/Makefile'
            recipe.parent.mkdir(parents=True)
            # Reconstruct the original hunk without depending on an OpenWrt checkout.
            lines = PATCH.read_text().splitlines(keepends=True)[3:]
            recipe.write_text(''.join(line[1:] for line in lines if line.startswith((' ', '-'))))

            def run(label, argv):
                subprocess.run(argv, cwd=source, check=True, capture_output=True)

            with self.assertRaisesRegex(ValueError, 'patch hash'):
                apply_locked_patch(source, PATCH, '0' * 64, 'uhttpd', run)
            for _ in range(2):
                apply_locked_patch(source, PATCH, PIN['patch_sha256'], 'uhttpd', run)
            fields = dict(line.split(':=', 1) for line in recipe.read_text().splitlines()
                          if ':=' in line)
            version = fields['PKG_SOURCE_DATE'].replace('-', '.') + '~' + fields['PKG_SOURCE_VERSION'][:8]
            self.assertEqual(PIN['version'].split('-r')[0], version)
            self.assertEqual(fields['PKG_MIRROR_HASH'],
                             '8305c6d4c63aa3c8f6471c55256a378dd9ee3b2898e0b3c096540ba4ec23f2db')

    def test_server_and_module_must_both_match(self):
        version = PIN['version']
        entries = {name: {'V': version} for name in ('uhttpd', 'uhttpd-mod-ubus')}
        verify_uhttpd(entries, version)
        for name in entries:
            with self.subTest(package=name):
                for faulty in ({}, {'V': '2026.10.19~ca796d7d-r1'}):
                    with self.assertRaisesRegex(ValueError, name):
                        verify_uhttpd({**entries, name: faulty}, version)
