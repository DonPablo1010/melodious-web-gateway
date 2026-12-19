#!/usr/bin/env python3
"""Stable image versions that follow upstream Melodious releases.

A stable image built from upstream tag vX.Y.Z is published as X.Y.Z, the
upstream version itself. A rebuild of the same upstream release (for example
on a newer base image) moves X.Y.Z to the new image; the unique build tag and
the digest stay the immutable references. The floating tags follow the
highest release:

  X.Y     highest X.Y.* release
  latest  highest release overall

  stable-tags.py floating X.Y.Z   print the floating tags X.Y.Z should take
  stable-tags.py released         print the released upstream versions

Tags of the earlier schemes (0.1.0, 0.1.0-test.1, edge, build tags) are
ignored. Reads the registry tags of IMAGE (ghcr.io/...), authenticating with
GH_TOKEN or GITHUB_TOKEN if set.
"""
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

RELEASE = re.compile(r'(\d+)\.(\d+)\.(\d+)')
# Built from upstream main before the first upstream release with the gateway;
# not a release of upstream 0.1.0.
LEGACY = {'0.1.0'}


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


def releases(tags):
    """Released upstream versions, as sorted (X, Y, Z) tuples."""
    return sorted(tuple(map(int, m.groups())) for t in tags if t not in LEGACY and (m := RELEASE.fullmatch(t)))


def parse(version):
    m = RELEASE.fullmatch(version)
    if not m:
        sys.exit(f'Not an upstream version X.Y.Z: {version}')
    return tuple(map(int, m.groups()))


def floating(version, tags):
    v = parse(version)
    others = [r for r in releases(tags) if r != v]
    out = []
    if all(r < v for r in others if r[:2] == v[:2]):
        out.append('{}.{}'.format(*v))
    if all(r < v for r in others):
        out.append('latest')
    return out


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ('floating', 'released') or len(sys.argv) != (3 if sys.argv[1] == 'floating' else 2):
        sys.exit(__doc__)
    tags = registry_tags()
    if sys.argv[1] == 'floating':
        print(' '.join(floating(sys.argv[2], tags)))
    else:
        print('\n'.join('{}.{}.{}'.format(*r) for r in releases(tags)))


if __name__ == '__main__':
    main()
