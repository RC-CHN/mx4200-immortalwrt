import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import pinned_release as release

sys.path.insert(0, str(release.ROOT / 'scripts'))
from publish_pinned import check_remote


class PinnedRelease(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lock = {'build_revision': 12, 'source': {'commit': 'a' * 40}, 'uhttpd': {'version': 'x'}}
        self.tag = release.revision(self.lock)
        for variant in release.VARIANTS:
            folder = self.root / variant
            records = folder / 'records'
            records.mkdir(parents=True)
            version = f'local-{variant}-aaaaaaaaaaaa-r12'
            profile = dict(version_code=version, git_commit='a' * 40, profiles={})
            for board, ext in [('linksys_mx4300', 'bin'), ('linksys_homewrk', 'ubi')]:
                items = []
                for suffix in ('squashfs-sysupgrade.bin', 'initramfs-uImage.itb', 'squashfs-factory.' + ext):
                    name = f'immortalwrt-snapshot-{version}-qualcommax-ipq807x-{board}-{suffix}'
                    (folder / name).write_text('firmware')
                    items.append(dict(name=name, sha256=release.sha(folder / name)))
                profile['profiles'][board] = dict(images=items)
            (folder / f'{self.tag}-{variant}-packages.tar.zst').write_text('packages')
            if variant == 'nss':
                (folder / f'{self.tag}-sources.tar.zst').write_text('sources')
            release.save(records / 'profiles.json', profile)
            release.save(records / 'input-hashes.json', {'common': 'sha'})
            release.save(records / 'sources.lock.json', self.lock)
            release.save(records / 'ci.json', dict(tag=self.tag, variant=variant, source_commit='ref',
                                                  packages=1, assets={p.name: release.sha(p)
                                                                      for p in folder.iterdir() if p.is_file()}))

    def assemble(self):
        with patch.object(release, 'commit', return_value='ref'):
            release.assemble(self.root, self.root / 'output', self.lock)

    def test_complete_release(self):
        self.assemble()
        out = self.root / 'output'
        self.assertEqual(len(list(out.iterdir())), 18)
        self.assertEqual(json.loads((out / 'release-manifest.json').read_text())['release_tag'], 'mx4300-r12')

    def test_wrong_commit(self):
        ci = self.root / 'baseline/records/ci.json'
        release.save(ci, dict(release.read(ci), source_commit='stale'))
        with self.assertRaisesRegex(ValueError, 'Mismatched build'):
            self.assemble()

    def test_corrupt_image(self):
        next((self.root / 'nss').glob('*sysupgrade.bin')).write_text('corrupt')
        with self.assertRaisesRegex(ValueError, 'Wrong checksum'):
            self.assemble()

    def test_missing_source(self):
        release.save(self.root / 'baseline/records/input-hashes.json', {'unshared': 'abc'})
        with self.assertRaisesRegex(ValueError, 'Missing baseline'):
            self.assemble()

    def test_draft_digests(self):
        asset = dict(name='file', size=10, state='uploaded', digest='sha256:abc')
        data = dict(tagName=self.tag, targetCommitish='ref', isDraft=True, isPrerelease=True, assets=[asset])
        expected = {'file': (10, 'sha256:abc')}
        check_remote(data, self.tag, 'ref', expected, True)
        for key, value in [('state', 'starter'), ('size', 11), ('digest', 'sha256:wrong')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_remote(dict(data, assets=[dict(asset, **{key: value})]), self.tag, 'ref', expected, True)
