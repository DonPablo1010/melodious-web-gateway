#!/usr/bin/env python3
"""Stable image versions that follow upstream Melodious releases.

A stable image built from upstream tag vX.Y.Z is published as X.Y.Z-rN, where
N counts this repository's builds of that upstream release (r1, then r2 for a
rebuild on a newer base image, ...). X.Y.Z-rN is never reused or moved. The
floating tags follow the highest revision:

  X.Y.Z   highest revision of upstream X.Y.Z
  X.Y     highest X.Y.* release
  latest  highest release overall

  stable-tags.py next X.Y.Z         print the next revision tag, e.g. 2.6.0-r1
  stable-tags.py floating X.Y.Z-rN  print the floating tags it should take
  stable-tags.py released           print the released upstream versions

Older tags that do not have the X.Y.Z-rN form (0.1.0, 0.1.0-test.1, edge,
build tags) are ignored. Reads the registry tags of IMAGE (ghcr.io/...),
authenticating with GH_TOKEN or GITHUB_TOKEN if set.
"""
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

REVISION = re.compile(r'(\d+)\.(\d+)\.(\d+)-r(\d+)')
UPSTREAM = re.compile(r'(\d+)\.(\d+)\.(\d+)')


def registry_tags():
    image = os.environ.get('IMAGE', '')
    host, _, repo = image.partition('/')
    if host != 'ghcr.io' or not repo:
        sys.exit('IMAGE must be ghcr.io/<owner>/<name>')
    headers = {}
    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    if token:
        headers['Authorization'] = 'Basic ' + base64.b64encode(f'token:{token}'.encode()).decode()
    url = 'https://ghcr.io/token?service=ghcr.io&scope=' + urllib.parse.quote(f'repository:{repo}:pull')
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
        bearer = json.load(r)['token']
    tags, url = [], f'https://ghcr.io/v2/{repo}/tags/list?n=1000'
    while url:
        req = urllib.request.Request(url, headers={'Authorization': f'Bearer {bearer}'})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                tags += json.load(r).get('tags') or []
                link = r.headers.get('Link', '')
        except urllib.error.HTTPError as err:
            if err.code == 404 and not tags:
                return []  # repository without any tag yet
            raise
        m = re.search(r'<([^>]+)>;\s*rel="next"', link)
        url = urllib.parse.urljoin('https://ghcr.io', m[1]) if m else None
    return tags


def revisions(tags):
    return sorted(tuple(map(int, m.groups())) for t in tags if (m := REVISION.fullmatch(t)))


def next_revision(upstream, tags):
    m = UPSTREAM.fullmatch(upstream)
    if not m:
        sys.exit(f'Not an upstream version X.Y.Z: {upstream}')
    key = tuple(map(int, m.groups()))
    n = max((r[3] for r in revisions(tags) if r[:3] == key), default=0) + 1
    return f'{upstream}-r{n}'


def floating(version, tags):
    m = REVISION.fullmatch(version)
    if not m:
        sys.exit(f'Not a stable version X.Y.Z-rN: {version}')
    v = tuple(map(int, m.groups()))
    others = [r for r in revisions(tags) if r != v]
    out = []
    if all(r <= v for r in others if r[:3] == v[:3]):
        out.append('{}.{}.{}'.format(*v))
    if all(r <= v for r in others if r[:2] == v[:2]):
        out.append('{}.{}'.format(*v))
    if all(r <= v for r in others):
        out.append('latest')
    return out


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ('next', 'floating', 'released'):
        sys.exit(__doc__)
    tags = registry_tags()
    if sys.argv[1] == 'next':
        print(next_revision(sys.argv[2], tags))
    elif sys.argv[1] == 'floating':
        print(' '.join(floating(sys.argv[2], tags)))
    else:
        print('\n'.join(sorted({'{}.{}.{}'.format(*r[:3]) for r in revisions(tags)})))


if __name__ == '__main__':
    main()
