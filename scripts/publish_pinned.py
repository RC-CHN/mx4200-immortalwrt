#!/usr/bin/env python3
"""Publish a new GitHub prerelease from an immutable tag without replacing an existing release."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from pinned_release import ROOT, commit, read, require, revision, sha


def check_remote(release, tag, target, expected, draft):
    require(release['tagName'] == tag and release['targetCommitish'] == target and
            release['isDraft'] is draft and release['isPrerelease'] is True, 'Wrong GitHub release')
    actual = {a['name']: (a['size'], a['digest']) for a in release['assets'] if a['state'] == 'uploaded'}
    require(len(release['assets']) == len(expected) and actual == expected, 'Remote asset digest mismatch')


def publish(folder):
    repo = os.environ['GITHUB_REPOSITORY']
    tag = revision(read(ROOT / 'local/sources.lock.json'))
    target = commit()
    require(os.environ['GITHUB_EVENT_NAME'] == 'push' and os.environ['GITHUB_REF'] == 'refs/tags/' + tag
            and target == os.environ['GITHUB_SHA'], 'Only publish the pushed tag')
    manifest = read(folder / 'release-manifest.json')
    require(manifest['release_tag'] == tag and manifest['source_commit'] == target,
            'Release manifest does not match tag')
    expected = {p.name: (p.stat().st_size, 'sha256:' + sha(p)) for p in folder.iterdir()}
    require(len(expected) == 18, 'Expected 18 release assets')

    def gh(*args):
        return subprocess.check_output(['gh', *args, '--repo', repo], text=True).strip()

    def view():
        return json.loads(gh('release', 'view', tag, '--json',
                            'tagName,targetCommitish,isDraft,isPrerelease,assets,url'))

    def verify(draft):
        for attempt in range(5):
            try:
                data = view()
                check_remote(data, tag, target, expected, draft)
                return data
            except (ValueError, subprocess.CalledProcessError):
                if attempt == 4:
                    raise
                time.sleep(5 * (attempt + 1))

    url = f'https://github.com/{repo}'
    notes = (f'**{tag} 预发布**，含 NSS 和 baseline 两版，尚未实机刷写验证。\n\n'
             '升级前请备份配置，运行 `cat /tmp/sysinfo/board_name` 核对板型。'
             'HomeWRK 与标准 MX4300 分区布局不同，禁止混刷。请使用同版对应变体的内核模块。\n\n'
             f'[固件说明]({url}/blob/{tag}/README.md) · '
             f'[安装与恢复]({url}/blob/{tag}/docs/homewrk-recovery.md) · '
             f'[校验清单]({url}/releases/download/{tag}/SHA256SUMS)')
    # A second draft for the same tag must never cause edits to an unrelated release.
    listing = subprocess.check_output(['gh', 'api', '--paginate', f'repos/{repo}/releases?per_page=100',
                                       '--jq', '.[].tag_name'], text=True)
    require(tag not in listing.splitlines(), 'Tag already has a release or draft')
    gh('release', 'create', tag, '--verify-tag', '--target', target, '--draft', '--prerelease',
       '--title', 'MX4300 / HomeWRK ' + tag.removeprefix('mx4300-'), '--notes', notes)
    gh('release', 'upload', tag, *(str(folder / name) for name in sorted(expected)))
    verify(True)
    gh('release', 'edit', tag, '--draft=false', '--prerelease')
    print(verify(False)['url'])


if __name__ == '__main__':
    publish(Path(sys.argv[1]).resolve())
