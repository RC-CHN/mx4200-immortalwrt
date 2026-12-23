#!/usr/bin/env python3
"""Stage each pinned build separately, then verify and join the two CI artifacts."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = ('nss', 'baseline')
BOARDS = {'linksys_homewrk', 'linksys_mx4300'}
RECORDS = ('sources.lock.json', 'feeds.conf', 'requested.config', 'resolved.config',
           'source.diff', 'kernel-module-cache.json', 'verification.json', 'public-key.pem')
SCRIPTS = ('build_local.py', 'homewrk_dts.py', 'check_defaults.py', 'kernel_module_cache.py',
           'local_overlay.py', 'verify_local.py', 'check_vantage.py', 'pinned_release.py')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_text())


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def sha(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def checksums(folder, filename):
    paths = sorted(f for f in folder.rglob('*') if f.is_file() and f != folder / filename)
    (folder / filename).write_text(''.join(f'{sha(f)}  {f.relative_to(folder)}\n' for f in paths))


def copy(path, dest):
    require(path.is_file() and not path.is_symlink(), f'Expected regular file {path}')
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)


def pack(folder, path):
    subprocess.run(['tar', '--sort=name', '--owner=0', '--group=0', '--numeric-owner',
                    '-I', 'zstd -T2 -3', '-cf', path, '-C', folder.parent, folder.name], check=True)
    require(0 < path.stat().st_size < 2**31, f'Invalid release asset size for {path.name}')


def commit(path=ROOT):
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=path, text=True).strip()


def revision(lock):
    number = lock['build_revision']
    require(type(number) is int and number > 0, 'Invalid build_revision')
    return f'mx4300-r{number}'


def image_list(profile, variant, lock):
    version = f'local-{variant}-{lock["source"]["commit"][:12]}-r{lock["build_revision"]}'
    require(profile['version_code'] == version and profile['git_commit'] == lock['source']['commit'],
            'Build revision or pinned source mismatch')
    require(set(profile['profiles']) == BOARDS, 'Missing or unexpected board')
    images = []
    for board, spec in profile['profiles'].items():
        wanted = {'squashfs-sysupgrade.bin', 'initramfs-uImage.itb',
                  'squashfs-factory.' + ('ubi' if board == 'linksys_homewrk' else 'bin')}
        names = {f'immortalwrt-snapshot-{version}-qualcommax-ipq807x-{board}-{suffix}'
                 for suffix in wanted}
        require(len(spec['images']) == 3 and {i['name'] for i in spec['images']} == names,
                f'Unexpected image set for {board}')
        images.extend(spec['images'])
    return images


def signed_packages(artifact, apk, bundle, abi):
    import yaml
    keys = bundle / 'keys'
    copy(artifact / 'build-record/public-key.pem', keys / 'public-key.pem')
    verify = [apk, '--keys-dir', keys, '--no-network', 'verify']
    count = 0
    kernel = False
    for index in sorted((artifact / 'bin').rglob('packages.adb')):
        subprocess.run([*verify, index], stdout=subprocess.DEVNULL, check=True)
        dest = bundle / index.relative_to(artifact / 'bin')
        copy(index, dest)
        packages = yaml.safe_load(subprocess.check_output([apk, 'adbdump', index], text=True))
        files = []
        for item in packages['packages']:
            name = f'{item["name"]}-{item["version"]}.apk'
            require(Path(name).name == name and not name.startswith('-'), 'Invalid APK filename')
            if item['name'] == 'kernel':
                require(item['version'] == abi, 'Kernel package ABI mismatch')
                kernel = True
            if item['name'].startswith('kmod-'):
                require('kernel=' + abi in item.get('depends', []), f'Wrong module ABI for {name}')
            src = index.parent / name
            require(src.stat().st_size == item['file-size'], f'Unexpected size for {name}')
            copy(src, dest.parent / name)
            files.append(src)
        if files:
            subprocess.run([*verify, *files], stdout=subprocess.DEVNULL, check=True)
        count += len(files)
    require(count and kernel, 'No signed kernel repository')
    checksums(bundle, 'PACKAGE-SHA256SUMS')
    return count


def downloads(work, variant):
    result = {}
    for path in sorted((work / 'downloads' / variant).iterdir()):
        require(path.is_file() and not path.is_symlink() and
                re.fullmatch(r'[A-Za-z0-9_+~.@-]+\.(?:gz|xz|bz2|zst|tgz|zip)', path.name),
                f'Unexpected download {path.name}')
        result[path.name] = sha(path)
    require(result, 'Empty source downloads')
    return result


def source_archive(work, source, lock, hashes, folder):
    snapshots = folder / 'source-snapshots'
    snapshots.mkdir(parents=True)
    repos = [('customization', ROOT, commit()), ('immortalwrt', source, lock['source']['commit'])]
    repos += [('feed-' + name, source / 'feeds' / name, spec['commit'])
              for name, spec in lock['feeds'].items()]
    for name, repo, expected in repos:
        require(commit(repo) == expected, f'Revision mismatch for {name}')
        subprocess.run(['git', 'archive', '--format=tar', f'--prefix={name}/',
                        '--output', snapshots / (name + '.tar'), expected], cwd=repo, check=True)
    for name in hashes:
        copy(work / 'downloads/nss' / name, folder / 'downloads' / name)
    copy(ROOT / 'local/sources.lock.json', folder / 'sources.lock.json')
    (folder / 'README.txt').write_text(
        f'Customization commit {commit()}\nExtract source-snapshots/customization.tar and follow '
        'customization/README.md. The archive contains the pinned upstream and feed snapshots, '
        'downloaded inputs, patches and overlays. Rebuilds create new signing keys.\n')
    checksums(folder, 'SOURCE-SHA256SUMS')


def stage(work, variant, out, lock):
    tag = revision(lock)
    artifact = work / 'artifacts' / variant
    source = work / 'sources' / ('immortalwrt-nss' if variant == 'nss' else 'immortalwrt')
    target = artifact / 'bin/targets/qualcommax/ipq807x'
    profile = read(target / 'profiles.json')
    images = image_list(profile, variant, lock)
    require(read(artifact / 'build-record/sources.lock.json') == lock, 'Source lock mismatch')
    out.mkdir(parents=True)
    record = out / 'records'
    for name in RECORDS:
        copy(artifact / 'build-record' / name, record / name)
    for name in SCRIPTS:
        copy(ROOT / 'scripts' / name, record / name)
    copy(target / 'profiles.json', record / 'profiles.json')
    report = read(record / 'verification.json')
    require(report['version_code'] == profile['version_code'] and report['variant'] == variant and
            {d['device'] for d in report['devices']} == BOARDS, 'Missing verification report')
    abi = report['devices'][0]['kernel_package_abi']
    for d in report['devices']:
        require(d['kernel_package_abi'] == abi and d['images_verified'] == 3, 'Incomplete checks')
        require(any(i['type'] == 'sysupgrade' and i['sha256'] == d['sysupgrade_sha256']
                    for i in profile['profiles'][d['device']]['images']), 'Stale verification report')
    for item in images:
        src = target / item['name']
        require(src.stat().st_size == item['size'] and sha(src) == item['sha256'], 'Image mismatch')
        copy(src, out / item['name'])
    for src in target.glob('*.manifest'):
        if profile['version_code'] in src.name:
            copy(src, record / src.name)
    for path in record.iterdir():
        require(not re.search(rb'-----BEGIN [^-]*PRIVATE KEY-----|(?:ghp_|gho_|github_pat_)[A-Za-z0-9_]{30,}',
                              path.read_bytes()), f'Unexpected sensitive data in {path.name}')
    hashes = downloads(work, variant)
    with tempfile.TemporaryDirectory(dir=work) as temp:
        bundle = Path(temp) / f'{tag}-{variant}-packages'
        count = signed_packages(artifact, source / 'staging_dir/host/bin/apk', bundle, abi)
        pack(bundle, out / (bundle.name + '.tar.zst'))
        if variant == 'nss':
            folder = Path(temp) / (tag + '-sources')
            source_archive(work, source, lock, hashes, folder)
            pack(folder, out / (folder.name + '.tar.zst'))
    save(record / 'input-hashes.json', hashes)
    save(record / 'ci.json', dict(tag=tag, variant=variant, source_commit=commit(), packages=count,
                                  assets={p.name: sha(p) for p in out.iterdir() if p.is_file()}))
    checksums(out, 'SHA256SUMS')


def assemble(parts, out, lock):
    tag = revision(lock)
    manifest = dict(release_tag=tag, source_commit=commit(), hardware_tested=False,
                    uhttpd=lock['uhttpd']['version'], variants={}, assets=[])
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        records = Path(temp) / (tag + '-build-records')
        for variant in VARIANTS:
            folder = parts / variant
            require(not any(p.is_symlink() for p in folder.rglob('*')), 'Unexpected symlink')
            record = folder / 'records'
            ci = read(record / 'ci.json')
            require(ci['tag'] == tag and ci['variant'] == variant and ci['source_commit'] == commit()
                    and read(record / 'sources.lock.json') == lock, 'Mismatched build inputs')
            profile = read(record / 'profiles.json')
            images = image_list(profile, variant, lock)
            expected = {i['name'] for i in images} | {f'{tag}-{variant}-packages.tar.zst'}
            if variant == 'nss':
                expected.add(tag + '-sources.tar.zst')
            require(set(ci['assets']) == expected, 'Unexpected release assets')
            for name in expected:
                require(sha(folder / name) == ci['assets'][name], f'Wrong checksum for {name}')
                copy(folder / name, out / name)
            for i in images:
                require(i['sha256'] == ci['assets'][i['name']], 'Wrong image in build artifact')
            manifest['variants'][variant] = dict(version_code=profile['version_code'],
                                                packages=ci['packages'], images=images)
            shutil.copytree(record, records / variant)
        source_files = read(records / 'nss/input-hashes.json')
        for name, digest in read(records / 'baseline/input-hashes.json').items():
            require(source_files.get(name) == digest, f'Missing baseline input {name} in source archive')
        pack(records, out / (records.name + '.tar.zst'))
    for item in sorted(out.iterdir()):
        manifest['assets'].append(dict(name=item.name, size=item.stat().st_size, sha256=sha(item)))
    require(len(manifest['assets']) == 16, 'Incomplete release')
    save(out / 'release-manifest.json', manifest)
    checksums(out, 'SHA256SUMS')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=(*VARIANTS, 'assemble', 'tag'))
    parser.add_argument('--input', type=Path)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    lock = read(ROOT / 'local/sources.lock.json')
    if args.mode == 'tag':
        print(revision(lock))
    elif not args.input or not args.out:
        parser.error('--input and --out required')
    elif args.mode == 'assemble':
        assemble(args.input.resolve(), args.out.resolve(), lock)
    else:
        stage(args.input.resolve(), args.mode, args.out.resolve(), lock)
