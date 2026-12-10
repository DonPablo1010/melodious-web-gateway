#!/usr/bin/env python3
"""Follow-up after a publication: edge notification and GitHub release.

  release-followup.py edge --previous <upstream sha or ''> --digest sha256:...
      After a new edge image: if the upstream commits since the previous edge
      change the image (the paths the upstream Dockerfile copies), comment on
      the open "Edge updates" issue, which notifies its subscribers. The issue
      is created, assigned to the repository owner, if there is none. Edge
      updates without such commits (base image only, or upstream commits
      outside the image) stay silent.

  release-followup.py release --version X.Y.Z --digest sha256:...
      After a stable publication: create the GitHub release vX.Y.Z with the
      image digest, upstream revision and the image-relevant upstream commits
      since the previous release. An existing release of that name is left
      untouched.

Needs IMAGE, SOURCE_URL, GITHUB_REPOSITORY, an upstream clone with full
history (UPSTREAM, default ./upstream), `gh` and `docker buildx`. With
--dry-run nothing is written to GitHub; the planned writes are printed.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

LABEL = 'edge-updates'
MARKER = '<!-- edge-updates:v1 -->'
# What the upstream Dockerfile copies into the image (Dockerfile.dockerignore).
IMAGE_PATHS = [
    'web-gateway/Dockerfile', 'web-gateway/Dockerfile.dockerignore', 'web-gateway/melodious_gateway',
    'web-gateway/ui', 'web-gateway/requirements.txt', 'web-gateway/LICENSE', 'web-gateway/PROVENANCE.md',
    'tools/webui-sim/public', 'third_party/material-icons/LICENSE', 'LICENSE',
]
MAX_COMMITS = 100

DRY_RUN = False
UPSTREAM = os.environ.get('UPSTREAM', 'upstream')
IMAGE = os.environ.get('IMAGE', '')
SOURCE_URL = os.environ.get('SOURCE_URL', '').removesuffix('.git')
REPO = os.environ.get('GITHUB_REPOSITORY', '')
RUN_URL = f"https://github.com/{REPO}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"


def run(cmd, stdin=None, check=True):
    p = subprocess.run(cmd, input=stdin, capture_output=True, text=True)
    if check and p.returncode:
        sys.exit(f"{' '.join(cmd[:4])} failed: {p.stderr.strip()[:500]}")
    return p


# --- GitHub ---------------------------------------------------------------

def gh(method, path, body=None, write=False):
    if write and DRY_RUN:
        print(f'[dry-run] {method} {path}')
        for key, value in (body or {}).items():
            print(f'  {key}:', value if key == 'body' else json.dumps(value))
        return {}
    cmd = ['gh', 'api', '-X', method, path, '-H', 'Accept: application/vnd.github+json']
    if body is not None:
        cmd += ['--input', '-']
    out = run(cmd, json.dumps(body) if body is not None else None).stdout
    return json.loads(out) if out.strip() else {}


def exists(path):
    """True if GET path succeeds, False on 404; anything else is fatal."""
    p = run(['gh', 'api', path, '--silent'], check=False)
    if p.returncode == 0:
        return True
    if 'HTTP 404' in p.stderr:
        return False
    sys.exit(f'GET {path}: {p.stderr.strip()}')


# --- Registry -------------------------------------------------------------

def image_info(tag):
    """Index digest and labels of IMAGE:tag (linux/amd64), or None if absent."""
    p = subprocess.run(['docker', 'buildx', 'imagetools', 'inspect', '--raw', f'{IMAGE}:{tag}'], capture_output=True)
    if p.returncode:
        err = p.stderr.decode(errors='replace')
        if re.search(r'not found|manifest unknown', err, re.I):
            return None
        sys.exit(f'Inspecting {IMAGE}:{tag}: {err.strip()}')
    digest = 'sha256:' + hashlib.sha256(p.stdout).hexdigest()
    doc = json.loads(p.stdout)
    platform = digest
    if 'manifests' in doc:
        amd64 = [m['digest'] for m in doc['manifests']
                 if (m.get('platform') or {}).get('os') == 'linux' and (m.get('platform') or {}).get('architecture') == 'amd64']
        if len(amd64) != 1:
            sys.exit(f'{IMAGE}:{tag} has no single linux/amd64 image')
        platform = amd64[0]
    cfg = json.loads(run(['docker', 'buildx', 'imagetools', 'inspect', f'{IMAGE}@{platform}',
                          '--format', '{{json .Image}}']).stdout)
    labels = (cfg.get('config') or {}).get('Labels') or {}
    return {'digest': digest, 'revision': labels.get('org.opencontainers.image.revision', ''),
            'version': labels.get('org.opencontainers.image.version', ''), 'base': labels.get('io.melodious.base', '')}


# --- Upstream history -----------------------------------------------------

def known(rev):
    return bool(re.fullmatch(r'[0-9a-f]{40}', rev or '')) and run(
        ['git', '-C', UPSTREAM, 'cat-file', '-e', f'{rev}^{{commit}}'], check=False).returncode == 0


def ancestor(old, new):
    """True if `old` is an ancestor of (or equal to) `new`."""
    return known(old) and known(new) and run(
        ['git', '-C', UPSTREAM, 'merge-base', '--is-ancestor', old, new], check=False).returncode == 0


def commits(old, new):
    out = run(['git', '-C', UPSTREAM, 'log', '--no-merges', '--format=%H%x1f%s%x1f%an%x1f%cs',
               f'{old}..{new}', '--', *IMAGE_PATHS]).stdout
    return [dict(zip(('sha', 'subject', 'author', 'date'), line.split('\x1f'))) for line in out.splitlines()]


def commit_list(items):
    lines = [f"- [`{c['sha'][:7]}`]({SOURCE_URL}/commit/{c['sha']}) {c['subject']} ({c['author']}, {c['date']})"
             for c in items[:MAX_COMMITS]]
    if len(items) > MAX_COMMITS:
        lines.append(f'- … and {len(items) - MAX_COMMITS} more')
    return '\n'.join(lines)


def compare_link(old, new):
    return f'[Full upstream comparison]({SOURCE_URL}/compare/{old[:12]}...{new[:12]})'


def short_image():
    return IMAGE.removeprefix('ghcr.io/')


# --- Commands -------------------------------------------------------------

def edge(args):
    current = image_info('edge')
    if not current or current['digest'] != args.digest or not known(current['revision']):
        sys.exit(f'edge does not point to {args.digest} with a known upstream revision')
    new = current['revision']
    if args.previous == new:
        print('Same upstream revision as the previous edge (base image update); no notification.')
        return
    if ancestor(args.previous, new):
        changes = commits(args.previous, new)
        if not changes:
            print('No image-relevant upstream commits since the previous edge; no notification.')
            return
        intro = (f'{len(changes)} upstream commit(s) changing the image since the previous edge:\n\n'
                 f'{commit_list(changes)}\n\n{compare_link(args.previous, new)}')
    else:
        intro = 'The previous edge revision is unknown or not an ancestor of this one; see the upstream history.'

    latest = image_info('latest')
    version = 'X.Y.Z'
    m = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)', (latest or {}).get('version', ''))
    if m:
        version = f'{m[1]}.{m[2]}.{int(m[3]) + 1}'
    comment = f"""New `edge`: upstream [`{new[:12]}`]({SOURCE_URL}/commit/{new}), index `{args.digest}`.

{intro}

Test with `GATEWAY_IMAGE=ghcr.io/{short_image()}@{args.digest}`. To release exactly this upstream revision as stable:
```sh
gh workflow run build.yml -R {REPO} -f channel=stable -f version={version} -f source_ref={new}
```
[Build run]({RUN_URL})"""

    issues = gh('GET', f'repos/{REPO}/issues?labels={LABEL}&state=open&per_page=100')
    issues = [i for i in issues if 'pull_request' not in i and MARKER in (i.get('body') or '')]
    if issues:
        number = min(i['number'] for i in issues)
    else:
        if not exists(f'repos/{REPO}/labels/{LABEL}'):
            gh('POST', f'repos/{REPO}/labels', {'name': LABEL, 'color': '1d76db',
                                                'description': 'Notifications about new edge images'}, write=True)
        body = (f'{MARKER}\nThe build workflow comments here whenever a new `edge` image contains upstream changes '
                'to the gateway image. Subscribe to this issue to be notified; keep it open.')
        created = gh('POST', f'repos/{REPO}/issues', {
            'title': 'Edge updates', 'body': body, 'labels': [LABEL],
            'assignees': [os.environ.get('GITHUB_REPOSITORY_OWNER', REPO.split('/')[0])]}, write=True)
        number = created.get('number', '<new>')
    gh('POST', f'repos/{REPO}/issues/{number}/comments', {'body': comment}, write=True)


def release(args):
    tag = f'v{args.version}'
    if exists(f'repos/{REPO}/releases/tags/{tag}'):
        print(f'::notice::GitHub release {tag} already exists; left unchanged.')
        return
    current = image_info(args.version)
    if not current or current['digest'] != args.digest:
        sys.exit(f'{IMAGE}:{args.version} does not point to {args.digest}')
    previous = None
    for r in gh('GET', f'repos/{REPO}/releases?per_page=100'):
        if not r['draft'] and not r['prerelease'] and r['tag_name'] != tag:
            previous = image_info(r['tag_name'].removeprefix('v'))
            if previous:
                break
    new = current['revision']
    if previous and ancestor(previous['revision'], new):
        listed = (commit_list(commits(previous['revision'], new))
                  or 'No image-relevant upstream changes; rebuilt on a newer base image.')
        changes = f"### Upstream changes since {previous['version']}\n{listed}\n\n{compare_link(previous['revision'], new)}"
    else:
        changes = 'No previous release image to compare with.'
    img = f'ghcr.io/{short_image()}'
    body = f"""Container image `{img}:{args.version}` (also `latest`), linux/amd64 and linux/arm64.

| | |
|---|---|
| Index digest | `{args.digest}` |
| Upstream revision | [`{new}`]({SOURCE_URL}/commit/{new}) |
| Base image | `{current['base']}` |

Pin it with `GATEWAY_IMAGE={img}@{args.digest}`. Each platform has SLSA provenance and an SPDX SBOM:
```sh
docker buildx imagetools inspect {img}:{args.version} --format '{{{{json .Provenance}}}}'
docker buildx imagetools inspect {img}:{args.version} --format '{{{{json .SBOM}}}}'
```

{changes}

Built by [this workflow run]({RUN_URL}).
"""
    gh('POST', f'repos/{REPO}/releases', {'tag_name': tag, 'target_commitish': os.environ.get('GITHUB_SHA', 'main'),
                                          'name': f'Melodious Web Gateway {tag}', 'body': body,
                                          'make_latest': 'true'}, write=True)


def main():
    global DRY_RUN
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--dry-run', action='store_true')
    sub = ap.add_subparsers(dest='command', required=True)
    e = sub.add_parser('edge')
    e.add_argument('--previous', default='')
    e.add_argument('--digest', required=True)
    r = sub.add_parser('release')
    r.add_argument('--version', required=True)
    r.add_argument('--digest', required=True)
    args = ap.parse_args()
    DRY_RUN = args.dry_run
    for name, value in (('IMAGE', IMAGE), ('SOURCE_URL', SOURCE_URL), ('GITHUB_REPOSITORY', REPO)):
        if not value:
            sys.exit(f'{name} is not set')
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', args.digest):
        sys.exit('--digest must be sha256:<64 hex>')
    if args.command == 'release' and not re.fullmatch(r'\d+\.\d+\.\d+', args.version):
        sys.exit('--version must be X.Y.Z')
    {'edge': edge, 'release': release}[args.command](args)


if __name__ == '__main__':
    main()
