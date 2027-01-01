#!/usr/bin/python3
"""Read-only vzdump export and verified pulls between the two standalone hosts."""

import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LOCAL = Path('/mnt/backups')
INCOMING = Path('/mnt/peer-backups')
STAMP = r'[0-9]{4}_[0-9]{2}_[0-9]{2}-[0-9]{2}_[0-9]{2}_[0-9]{2}'
PATTERN = {
    '200': re.compile(r'vzdump-qemu-200-' + STAMP + r'\.vma\.zst'),
    '203': re.compile(r'vzdump-lxc-203-' + STAMP + r'\.tar\.zst'),
}
SSH = ['ssh', '-F', '/dev/null', '-i', '/etc/peer-backup/id_ed25519',
       '-oBatchMode=yes', '-oIdentitiesOnly=yes', '-oStrictHostKeyChecking=yes',
       '-oUserKnownHostsFile=/etc/peer-backup/known_hosts', '-oConnectTimeout=15',
       '-oServerAliveInterval=30', '-oServerAliveCountMax=3']


def mounted(root):
    if not root.is_mount() or not (root / 'dump').is_dir():
        raise RuntimeError(f'Missing backup storage at {root}')
    return root / 'dump'


def archives(folder, guest):
    # vzdump uses a temporary extension while writing. Only expose final names.
    return {p.name: p.stat().st_size for p in folder.iterdir()
            if PATTERN[guest].fullmatch(p.name) and not p.is_symlink() and p.is_file()}


def digest(path):
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            sha.update(block)
    return sha.hexdigest()


def export(folder, guest, command):
    files = archives(folder, guest)
    if command == 'list':
        print(json.dumps(files))
        return
    action, _, name = command.rpartition(' ')
    if name not in files:
        raise ValueError('Only completed guest archives may be read')
    if action == 'hash':
        print(digest(folder / name))
    elif re.fullmatch(r'rsync --server --sender -tIe\.[a-zA-Z]+ --inplace \.', action):
        os.execv('/usr/bin/rrsync', ['rrsync', '-ro', str(folder)])
    else:
        raise ValueError('Unsupported export command')


def pool():
    raw = subprocess.check_output(['lvs', '--units', 'b', '--nosuffix', '--noheadings',
                                   '-o', 'lv_size,data_percent,metadata_percent', 'pve/data'])
    total, used, metadata = map(float, raw.split())
    if metadata >= 80:
        raise RuntimeError(f'Thin pool metadata at {metadata}%')
    return total, total * used / 100


def check_space(size, available, total, used):
    if size > available or used + size > total * 0.90:
        raise RuntimeError('Not enough space for a new copy with 10% pool reserve')


def receipt(path):
    return Path(str(path) + '.sha256')


def publish(part, dest, expected):
    if digest(part) != expected:
        raise ValueError(f'Checksum mismatch for {dest.name}')
    part.chmod(0o600)
    part.replace(dest)
    receipt(dest).write_text(f'{expected}  {dest.name}\n')


def prune(folder, guest, keep):
    verified = [folder / name for name in sorted(archives(folder, guest), reverse=True)
                if receipt(folder / name).is_file()]
    for path in verified[keep:]:
        if Path(str(path) + '.protected').exists():
            continue
        print('Expiring', path.name, flush=True)
        path.unlink()
        receipt(path).unlink()
        Path(str(path) + '.notes').unlink(missing_ok=True)


def notify(marker):
    # systemd also calls this after timeouts and crashes. A long outage gets
    # one reminder per day. A successful check resets the throttle.
    if marker.exists() and time.time() - marker.stat().st_mtime < 86400:
        return
    admin = subprocess.check_output(['pvesh', 'get', '/access/users/root@pam',
                                     '--output-format', 'json'])
    message = ('Check the incoming backups and thin pool on this node. '
               'See journalctl -u peer-backup.service for the error. '
               'The timer retries every 15 minutes.')
    subprocess.run(['mail', '-s', f'{socket.gethostname()} backup check failed',
                    json.loads(admin)['email']], input=message, text=True, check=True)
    marker.touch()


def pull(peer, guest):
    folder = mounted(INCOMING)
    keep = 2 if guest == '203' else 1
    files = json.loads(subprocess.check_output(SSH + [peer, 'list']))
    if not files or any(not PATTERN[guest].fullmatch(n) or size <= 0
                        for n, size in files.items()):
        raise ValueError('No valid source archive inventory')
    wanted = sorted(files, reverse=True)[:keep]
    for name in wanted:
        dest = folder / name
        if dest.exists():
            if not receipt(dest).is_file() or dest.stat().st_size != files[name]:
                raise ValueError(f'Inspect existing copy {name} before retrying')
            continue
        part = INCOMING / '.partial'
        # Reuse incomplete data, but never expose it to Proxmox as an archive.
        allocated = part.stat().st_blocks * 512 if part.exists() else 0
        check_space(max(0, files[name] - allocated), shutil.disk_usage(folder).free, *pool())
        print('Pulling', name, flush=True)
        with ThreadPoolExecutor(1) as executor:
            source = executor.submit(subprocess.check_output, SSH + [peer, 'hash', name])
            subprocess.run(['rsync', '-tI', '--inplace', '-e', shlex.join(SSH),
                            f'{peer}:{name}', str(part)], check=True)
            expected = source.result().decode().strip()
        if part.stat().st_size != files[name]:
            raise ValueError(f'Size mismatch for {name}')
        publish(part, dest, expected)
        print('Verified', name, expected, flush=True)
    newest = folder / wanted[0]
    if time.time() - newest.stat().st_mtime > (36 if guest == '203' else 192) * 3600:
        raise RuntimeError('Latest source archive is overdue')
    prune(folder, guest, keep)


if __name__ == '__main__':
    os.umask(0o077)
    marker = Path('/run/peer-backup-notified')
    if sys.argv[1:] == ['notify']:
        notify(marker)
        sys.exit(0)
    mode, guest = sys.argv[1:3]
    if mode == 'export':
        export(mounted(LOCAL), guest, os.environ.get('SSH_ORIGINAL_COMMAND', ''))
    elif mode == 'pull':
        pull('root@' + sys.argv[3], guest)
        total, used = pool()
        if used >= total * 0.80:
            raise RuntimeError(f'Thin pool at {used / total:.1%}')
        marker.unlink(missing_ok=True)
    else:
        raise SystemExit('Expected export or pull')
