#!/usr/bin/env python3
"""Follow-up after a build: notifications and the GitHub release.

Notifications are comments on one open issue, "Gateway updates" (label
gateway-updates), created and assigned to the repository owner on first use.
Each comment notifies the issue's subscribers.

  release-followup.py edge --previous <upstream sha or ''> --digest sha256:...
      After a new edge image: comment if the upstream commits since the
      previous edge change the image (the paths the upstream Dockerfile
      copies). Base-image-only updates and upstream changes outside the image
      stay silent.

  release-followup.py upstream-release
      Comment once for each upstream release tag vX.Y.Z that contains the
      gateway and is newer than every stable image released so far, with the
      command to release it.

  release-followup.py release --version X.Y.Z --digest sha256:... --tags "..."
                               [--previous-digest sha256:...]
      After a stable publication: create the GitHub release vX.Y.Z with the
      upstream version, image digest and tags, and the image-relevant upstream
      commits since the previous release. After a rebuild (--previous-digest:
      the index X.Y.Z pointed to before) the release this workflow created is
      updated to the new image; a release made by hand is left untouched.

Needs IMAGE, SOURCE_URL, GITHUB_REPOSITORY, an upstream clone with full
history and tags (UPSTREAM, default ./upstream), `gh` and `docker buildx`.
With --dry-run nothing is written to GitHub; the planned writes are printed.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys

LABEL = 'gateway-updates'
MARKER = '<!-- gateway-updates:v1 -->'
RELEASE_MARKER = '<!-- upstream-release:{} -->'
GATEWAY_RELEASE_MARKER = '<!-- gateway-release:v1 -->'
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


def get_or_none(path):
    """The JSON of GET path, or None on 404; anything else is fatal."""
    p = run(['gh', 'api', path, '-H', 'Accept: application/vnd.github+json'], check=False)
    if p.returncode == 0:
        return json.loads(p.stdout) if p.stdout.strip() else {}
    if 'HTTP 404' in p.stderr:
        return None
    sys.exit(f'GET {path}: {p.stderr.strip()}')


def exists(path):
    """True if GET path succeeds, False on 404; anything else is fatal."""
    return get_or_none(path) is not None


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

def stable_tags():
    """The stable-tags.py module next to this script."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'stable-tags.py')
    spec = importlib.util.spec_from_file_location('stable_tags', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def updates_issue(create):
    """Number of the open "Gateway updates" issue; create it if asked."""
    issues = gh('GET', f'repos/{REPO}/issues?labels={LABEL}&state=open&per_page=100')
    issues = [i for i in issues if 'pull_request' not in i and MARKER in (i.get('body') or '')]
    if issues:
        return min(i['number'] for i in issues)
    if not create:
        return None
    if not exists(f'repos/{REPO}/labels/{LABEL}'):
        gh('POST', f'repos/{REPO}/labels', {'name': LABEL, 'color': '1d76db',
                                            'description': 'New upstream releases and edge images'}, write=True)
    body = (f'{MARKER}\nThe build workflow comments here when upstream tags a new Melodious release that '
            'contains the web gateway, and when a new `edge` image contains upstream changes to the gateway. '
            'Subscribe to this issue to be notified; keep it open.')
    created = gh('POST', f'repos/{REPO}/issues', {
        'title': 'Gateway updates', 'body': body, 'labels': [LABEL],
        'assignees': [os.environ.get('GITHUB_REPOSITORY_OWNER', REPO.split('/')[0])]}, write=True)
    return created.get('number', '<new>')


def comment(body):
    gh('POST', f'repos/{REPO}/issues/{updates_issue(create=True)}/comments', {'body': body}, write=True)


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
    comment(f"""New `edge`: upstream [`{new[:12]}`]({SOURCE_URL}/commit/{new}), index `{args.digest}`.

{intro}

`edge` follows upstream `main`, i.e. the next Melodious release in development; it may need a hub running that
pre-release. Test with `GATEWAY_IMAGE=ghcr.io/{short_image()}@{args.digest}`. Stable images are built only from
upstream release tags; you will get a separate comment here when upstream tags one.

[Build run]({RUN_URL})""")


def upstream_release(_args):
    st = stable_tags()
    released = set(st.releases(st.registry_tags()))
    newest = max(released, default=None)
    tags = run(['git', '-C', UPSTREAM, 'tag', '--list', 'v*']).stdout.split()
    pending = []
    for tag in tags:
        m = re.fullmatch(r'v(\d+)\.(\d+)\.(\d+)', tag)
        if not m:
            continue
        key = tuple(map(int, m.groups()))
        if key in released or (newest and key < newest):
            continue
        if run(['git', '-C', UPSTREAM, 'cat-file', '-e', f'{tag}:web-gateway/Dockerfile'], check=False).returncode:
            continue  # this release has no web gateway
        pending.append((key, tag))
    if not pending:
        print('No unreleased upstream release with a web gateway.')
        return
    number = updates_issue(create=False)
    seen = ''
    if number:
        page = 1
        while True:
            batch = gh('GET', f'repos/{REPO}/issues/{number}/comments?per_page=100&page={page}')
            seen += ''.join(c.get('body') or '' for c in batch)
            if len(batch) < 100:
                break
            page += 1
    for _, tag in sorted(pending):
        if RELEASE_MARKER.format(tag) in seen:
            print(f'{tag} already announced.')
            continue
        sha = run(['git', '-C', UPSTREAM, 'rev-parse', f'{tag}^{{commit}}']).stdout.strip()
        version = tag[1:]
        comment(f"""{RELEASE_MARKER.format(tag)}
Upstream released [Melodious {version}]({SOURCE_URL}/releases/tag/{tag}) (commit [`{sha[:12]}`]({SOURCE_URL}/commit/{sha})), which contains the web gateway.

Release the matching gateway image `{version}` (also `{'.'.join(version.split('.')[:2])}` and `latest` if it is the newest release):
```sh
gh workflow run build.yml -R {REPO} -f channel=stable -f source_ref={tag}
```
Check the upstream release notes for configuration changes before releasing, and test on hardware running Melodious {version}.""")


def release(args):
    tag = f'v{args.version}'
    existing = get_or_none(f'repos/{REPO}/releases/tags/{tag}')
    if existing is not None and GATEWAY_RELEASE_MARKER not in (existing.get('body') or ''):
        print(f'::notice::GitHub release {tag} was not created by this workflow; left unchanged.')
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
        listed = commit_list(commits(previous['revision'], new)) or 'No image-relevant upstream changes.'
        changes = f"### Upstream changes since {previous['version']}\n{listed}\n\n{compare_link(previous['revision'], new)}"
    else:
        changes = 'No previous release image to compare with.'
    img = f'ghcr.io/{short_image()}'
    tags = [t for t in args.tags.split() if not t.startswith('sha-')]  # without the build tag
    build_tag = next((t for t in args.tags.split() if t.startswith('sha-')), '')
    rebuild = ''
    if args.previous_digest:
        rebuild = (f"\n**Rebuilt** on a newer base image, same upstream commit. `{args.version}` now points to this "
                   f"image; the previous one, `{args.previous_digest}`, stays available by digest and under its "
                   "build tag.\n")
    body = f"""{GATEWAY_RELEASE_MARKER}
Web gateway container image for [Melodious {args.version}]({SOURCE_URL}/releases/tag/v{args.version}), linux/amd64 and linux/arm64.
{rebuild}
| | |
|---|---|
| Tags | {', '.join(f'`{t}`' for t in tags)} |
| Build tag | `{build_tag}` |
| Index digest | `{args.digest}` |
| Upstream | `v{args.version}`, commit [`{new}`]({SOURCE_URL}/commit/{new}) |
| Base image | `{current['base']}` |

Use `GATEWAY_IMAGE={img}:{args.version}`; a rebuild on a newer base image moves this tag. To pin exactly this image,
use `GATEWAY_IMAGE={img}@{args.digest}`. Each platform has SLSA provenance and an SPDX SBOM:
```sh
docker buildx imagetools inspect {img}@{args.digest} --format '{{{{json .Provenance}}}}'
docker buildx imagetools inspect {img}@{args.digest} --format '{{{{json .SBOM}}}}'
```

{changes}

Built by [this workflow run]({RUN_URL}).
"""
    fields = {'name': f'Melodious Web Gateway {args.version}', 'body': body,
              'make_latest': 'true' if 'latest' in tags else 'false'}
    if existing is None:
        gh('POST', f'repos/{REPO}/releases', {'tag_name': tag, 'target_commitish': os.environ.get('GITHUB_SHA', 'main'),
                                              **fields}, write=True)
    else:
        if 'latest' not in tags:
            del fields['make_latest']  # a rebuild keeps whatever latest status the release has
        gh('PATCH', f"repos/{REPO}/releases/{existing['id']}", fields, write=True)


def main():
    global DRY_RUN
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--dry-run', action='store_true')
    sub = ap.add_subparsers(dest='command', required=True)
    e = sub.add_parser('edge')
    e.add_argument('--previous', default='')
    e.add_argument('--digest', required=True)
    sub.add_parser('upstream-release')
    r = sub.add_parser('release')
    r.add_argument('--version', required=True)
    r.add_argument('--digest', required=True)
    r.add_argument('--tags', required=True)
    r.add_argument('--previous-digest', default='')
    args = ap.parse_args()
    DRY_RUN = args.dry_run
    for name, value in (('IMAGE', IMAGE), ('SOURCE_URL', SOURCE_URL), ('GITHUB_REPOSITORY', REPO)):
        if not value:
            sys.exit(f'{name} is not set')
    if args.command != 'upstream-release' and not re.fullmatch(r'sha256:[0-9a-f]{64}', args.digest):
        sys.exit('--digest must be sha256:<64 hex>')
    if args.command == 'release':
        if not re.fullmatch(r'\d+\.\d+\.\d+', args.version):
            sys.exit('--version must be X.Y.Z')
        if args.previous_digest and not re.fullmatch(r'sha256:[0-9a-f]{64}', args.previous_digest):
            sys.exit('--previous-digest must be empty or sha256:<64 hex>')
    {'edge': edge, 'upstream-release': upstream_release, 'release': release}[args.command](args)


if __name__ == '__main__':
    main()
