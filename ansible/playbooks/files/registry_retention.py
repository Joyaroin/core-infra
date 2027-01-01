"""Daily Forgejo cleanup on Hermit. Without --apply, only print the plan."""

import argparse
import json
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen

PREFIX = 'git.tailf69bc5.ts.net/projects/'
APPS = ('heaven-door', 'lab', 'resume-agent')


def api(path, method='GET'):
    token = Path('/etc/forgejo-retention.token').read_text().strip()
    req = Request('https://git.tailf69bc5.ts.net/api/v1/packages/projects' + path,
                  headers={'Authorization': 'token ' + token}, method=method)
    with urlopen(req, timeout=20) as response:
        if method == 'DELETE':
            if response.status != 204:
                raise RuntimeError(f'Deletion failed for {path}')
            return
        data = json.load(response)
        if path.startswith('?'):
            return data, int(response.headers['X-Total-Count'])
        return data


def inventory():
    rows = []
    page = 1
    while True:
        batch, total = api(f'?type=container&limit=50&page={page}')
        rows.extend(batch)
        if len(rows) == total and len({p['id'] for p in rows}) == total:
            return rows
        if not batch or len(rows) >= total:
            raise RuntimeError('Inconsistent package listing')
        page += 1


def timestamp(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def candidates(rows, now):
    result = []
    for app in APPS:
        builds = [p for p in rows if p['name'] == app and p['type'] == 'container'
                  and re.fullmatch('[0-9a-f]{40}', p['version'])]
        builds.sort(key=lambda p: (timestamp(p['created_at']), p['id']), reverse=True)
        result.extend(p for p in builds[5:]
                      if timestamp(p['created_at']) < now - timedelta(days=7))
    return result


def kubectl(resources):
    output = subprocess.check_output(['/usr/local/bin/k3s', 'kubectl', 'get', resources,
                                      '-A', '-o', 'json'], timeout=30)
    return json.loads(output)['items']


def live_images():
    expected = {f'{app}-{env}' for app in APPS for env in ('production', 'staging')}
    apps = {a['metadata']['name']: a['status'] for a in kubectl('applications.argoproj.io')
            if a['metadata']['namespace'] == 'argocd'}
    refs = set()
    for name in expected:
        status = apps.get(name, {})
        if (status.get('sync', {}).get('status') != 'Synced'
                or status['health']['status'] != 'Healthy'
                or timestamp(status['reconciledAt']) < datetime.now(timezone.utc) - timedelta(minutes=15)):
            raise RuntimeError(f'Cannot verify current deployment of {name}')
        refs.update(status.get('summary', {}).get('images') or [])

    workloads = kubectl('deploy,sts,ds,job,cronjob,pod')
    for item in workloads:
        spec = item['spec']
        if item['kind'] == 'CronJob':
            spec = spec['jobTemplate']['spec']
        if item['kind'] != 'Pod':
            spec = spec['template']['spec']
        images = {c['image'] for key in ('containers', 'initContainers', 'ephemeralContainers')
                  for c in spec.get(key, [])}
        refs.update(images)
        for key in ('containerStatuses', 'initContainerStatuses', 'ephemeralContainerStatuses'):
            refs.update(c.get('imageID', '') for c in item.get('status', {}).get(key, []))
        if item['kind'] == 'Deployment':
            meta = item['metadata']
            app = meta['name']
            for env in ('production', 'staging'):
                name = f'{app}-{env}'
                if meta['namespace'] == 'proj-' + name and any(
                        i.startswith((PREFIX + app + ':', PREFIX + app + '@')) for i in images):
                    expected.discard(name)
    if expected:
        raise RuntimeError(f'Missing project deployments: {sorted(expected)}')
    return {ref for ref in refs if ref.startswith(PREFIX)}


def package_path(p):
    return f"/container/{p['name']}/{p['version']}"


def in_use(p, refs):
    repo = PREFIX + p['name']
    digests = set()
    for ref in refs:
        tag, _, digest = ref.partition('@')
        if tag == repo + ':' + p['version']:
            return True
        if digest and (tag == repo or tag.startswith(repo + ':')):
            digests.add(digest)
    if not digests:
        return False
    files = api(package_path(p) + '/files')
    if not any(f['name'] == 'manifest.json' for f in files):
        raise RuntimeError('Cannot verify manifest for ' + package_path(p))
    return any('sha256:' + f['sha256'] in digests for f in files)


def run(apply):
    rows = candidates(inventory(), datetime.now(timezone.utc))
    refs = live_images()
    plan = [p for p in rows if not in_use(p, refs)]
    print(f'{len(plan)} eligible builds. Protected {len(rows) - len(plan)} older builds in use.')
    for p in plan:
        path = package_path(p)
        if apply:
            # A rollout or a republished tag invalidates this plan.
            if live_images() != refs:
                raise RuntimeError('Project images changed during cleanup')
            current = api(path)
            if (current['id'], current['created_at']) != (p['id'], p['created_at']):
                raise RuntimeError('Package changed during cleanup')
            api(path, 'DELETE')
        print('Deleted' if apply else 'Would delete', path, p['created_at'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    run(parser.parse_args().apply)
