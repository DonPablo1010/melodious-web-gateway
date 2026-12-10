#!/usr/bin/env python3
"""Release follow-up after a publish: candidate issue and GitHub release.

  release-followup.py candidate
      Compare the upstream revision of `edge` with that of `latest`. When
      upstream commits that change the image are not released yet, keep one
      open issue (label release-candidate) that lists them, flags changes that
      may need deployment documentation updates, and says exactly how to
      release. A new issue or a comment (both notify) is only written when new
      image-relevant upstream commits arrive; anything else only edits the
      issue body, which does not notify. With nothing left to release the
      issue is closed.

  release-followup.py release --version X.Y.Z --digest sha256:...
      After a stable publication: create the GitHub release vX.Y.Z with the
      image digest, upstream revision and the upstream changes since the
      previous release, and close the candidate issue. An existing release of
      that name is left untouched.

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

LABEL = 'release-candidate'
MARKER = re.compile(r'<!-- release-candidate:v1 relevant-head=([0-9a-f]{40}) -->')
MARKER_TEXT = '<!-- release-candidate:v1 relevant-head={} -->'
# What the upstream Dockerfile copies into the image (Dockerfile.dockerignore).
IMAGE_PATHS = [
    'web-gateway/Dockerfile', 'web-gateway/Dockerfile.dockerignore', 'web-gateway/melodious_gateway',
    'web-gateway/ui', 'web-gateway/requirements.txt', 'web-gateway/LICENSE', 'web-gateway/PROVENANCE.md',
    'tools/webui-sim/public', 'third_party/material-icons/LICENSE', 'LICENSE',
]
# Upstream files whose changes may need updates to this repository's
# compose.yaml, .env.example or docs.
CONFIG_FILES = [
    'web-gateway/melodious_gateway/config.py', 'web-gateway/Dockerfile', 'web-gateway/Dockerfile.dockerignore',
    'web-gateway/requirements.txt', 'web-gateway/README.md',
]
EXCERPT_FILES = {'web-gateway/Dockerfile', 'web-gateway/Dockerfile.dockerignore', 'web-gateway/requirements.txt'}
LOCAL_DOCS = ['README.md', 'compose.yaml', '.env.example', 'docs']
MAX_COMMITS, MAX_EXCERPT = 100, 60

DRY_RUN = False
UPSTREAM = os.environ.get('UPSTREAM', 'upstream')
IMAGE = os.environ.get('IMAGE', '')
SOURCE_URL = os.environ.get('SOURCE_URL', '').removesuffix('.git')
REPO = os.environ.get('GITHUB_REPOSITORY', '')


def run(cmd, stdin=None, check=True):
    p = subprocess.run(cmd, input=stdin, capture_output=True, text=True)
    if check and p.returncode:
        sys.exit(f"{' '.join(cmd[:4])} failed: {p.stderr.strip()[:500]}")
    return p


# --- GitHub ---------------------------------------------------------------

def gh(method, path, body=None, write=False):
    if write and DRY_RUN:
        print(f'[dry-run] {method} {path}')
        if body:
            for key, value in body.items():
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


def open_issue():
    issues = gh('GET', f'repos/{REPO}/issues?labels={LABEL}&state=open&per_page=100')
    issues = [i for i in issues if 'pull_request' not in i and MARKER.search(i.get('body') or '')]
    return min(issues, key=lambda i: i['number']) if issues else None


def ensure_label():
    if not exists(f'repos/{REPO}/labels/{LABEL}'):
        gh('POST', f'repos/{REPO}/labels', {'name': LABEL, 'color': '0e8a16',
                                            'description': 'Unreleased upstream changes on edge'}, write=True)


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
        amd64 = [m['digest'] for m in doc['manifests'] if (m.get('platform') or {}).get('architecture') == 'amd64'
                 and (m.get('platform') or {}).get('os') == 'linux']
        if len(amd64) != 1:
            sys.exit(f'{IMAGE}:{tag} has no single linux/amd64 image')
        platform = amd64[0]
    cfg = json.loads(run(['docker', 'buildx', 'imagetools', 'inspect', f'{IMAGE}@{platform}',
                          '--format', '{{json .Image}}']).stdout)
    labels = (cfg.get('config') or {}).get('Labels') or {}
    return {'tag': tag, 'digest': digest, 'revision': labels.get('org.opencontainers.image.revision', ''),
            'version': labels.get('org.opencontainers.image.version', ''), 'base': labels.get('io.melodious.base', '')}


# --- Upstream history -----------------------------------------------------

def git(*args, check=True):
    return run(['git', '-C', UPSTREAM, *args], check=check)


def known(rev):
    return bool(rev) and re.fullmatch(r'[0-9a-f]{40}', rev) and git('cat-file', '-e', f'{rev}^{{commit}}', check=False).returncode == 0


def linear(old, new):
    """True if `old` is an ancestor of (or equal to) `new`."""
    return known(old) and known(new) and git('merge-base', '--is-ancestor', old, new, check=False).returncode == 0


def commits(old, new):
    out = git('log', '--no-merges', '--format=%H%x1f%s%x1f%an%x1f%cs', f'{old}..{new}', '--', *IMAGE_PATHS).stdout
    return [dict(zip(('sha', 'subject', 'author', 'date'), line.split('\x1f'))) for line in out.splitlines()]


def env_names(rev):
    p = git('show', f'{rev}:web-gateway/melodious_gateway/config.py', check=False)
    return set(re.findall(r'"([A-Z][A-Z0-9_]{2,})"', p.stdout)) if p.returncode == 0 else set()


def documented(name):
    for path in LOCAL_DOCS:
        files = [os.path.join(d, f) for d, _, fs in os.walk(path) for f in fs] if os.path.isdir(path) else [path]
        for f in files:
            if os.path.isfile(f) and name in open(f, encoding='utf-8', errors='replace').read():
                return True
    return False


def compare_url(old, new):
    return f'{SOURCE_URL}/compare/{old[:12]}...{new[:12]}'


def commit_list(items):
    lines = [f"- [`{c['sha'][:7]}`]({SOURCE_URL}/commit/{c['sha']}) {c['subject']} ({c['author']}, {c['date']})"
             for c in items[:MAX_COMMITS]]
    if len(items) > MAX_COMMITS:
        lines.append(f'- … and {len(items) - MAX_COMMITS} more')
    return '\n'.join(lines)


def config_review(old, new):
    """Markdown on upstream changes that may affect deployment docs."""
    out = []
    added, removed = sorted(env_names(new) - env_names(old)), sorted(env_names(old) - env_names(new))
    if added or removed:
        out.append('**Environment variables read by the gateway** (from `config.py`):')
        out += [f"- added `{n}`" + ('' if documented(n) else ' — not mentioned in this repository yet') for n in added]
        out += [f"- removed `{n}`" + (' — still mentioned in this repository' if documented(n) else '') for n in removed]
        out.append('')
    stat = git('diff', '--numstat', old, new, '--', *CONFIG_FILES).stdout.splitlines()
    if stat:
        out.append('**Changed files to review:**')
        for line in stat:
            plus, minus, path = line.split('\t', 2)
            anchor = 'diff-' + hashlib.sha256(path.encode()).hexdigest()
            out.append(f'- [`{path}`]({compare_url(old, new)}#{anchor}) +{plus} −{minus}')
        out.append('')
        for path in CONFIG_FILES:
            if path not in EXCERPT_FILES:
                continue
            diff = git('diff', '--unified=1', old, new, '--', path).stdout.splitlines()
            diff = diff[next((i + 1 for i, line in enumerate(diff) if line.startswith('+++ ')), len(diff)):]
            if diff:
                more = len(diff) - MAX_EXCERPT
                body = '\n'.join(diff[:MAX_EXCERPT]) + (f'\n… {more} more lines' if more > 0 else '')
                out.append(f'<details><summary><code>{path}</code></summary>\n\n```diff\n{body}\n```\n</details>\n')
    if not out:
        return 'No changes to configuration, Dockerfile, requirements or the gateway README.'
    return '\n'.join(out) + '\nCheck `compose.yaml`, `.env.example`, `README.md` and `docs/` against these changes.'


def next_patch(version):
    m = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)', version or '')
    return f'{m[1]}.{m[2]}.{int(m[3]) + 1}' if m else 'X.Y.Z'


# --- Commands -------------------------------------------------------------

def candidate(_args):
    edge, latest = image_info('edge'), image_info('latest')
    if not edge or not known(edge['revision']):
        print('No edge image with a known upstream revision; nothing to do.')
        return
    new = edge['revision']
    if not latest:
        sys.exit('No latest image to compare edge with; publish the first stable release manually.')
    old = latest['revision']
    if linear(new, old):
        pending = []  # latest already contains edge's upstream revision
    elif linear(old, new):
        pending = commits(old, new)
    else:
        sys.exit(f'Upstream revisions of latest ({old[:12]}) and edge ({new[:12]}) are not in one line; check manually.')
    issue = open_issue()

    if not pending:
        print('latest contains every image-relevant upstream change on edge.')
        if issue:
            gh('POST', f"repos/{REPO}/issues/{issue['number']}/comments",
               {'body': f"`latest` ({latest['version']}) now contains every image-relevant upstream change on `edge`. Closing."}, write=True)
            gh('PATCH', f"repos/{REPO}/issues/{issue['number']}", {'state': 'closed', 'state_reason': 'completed'}, write=True)
        return

    head = pending[0]['sha']
    version = next_patch(latest['version'])
    rows = [('', '`latest`', '`edge`')]
    for key, name in (('version', 'Image version'), ('revision', 'Upstream revision'), ('base', 'Base image'), ('digest', 'Index digest')):
        rows.append((name, f'`{latest[key]}`', f'`{edge[key]}`'))
    table = '\n'.join(['| ' + ' | '.join(r) + ' |' for r in rows[:1]] + ['|---|---|---|'] + ['| ' + ' | '.join(r) + ' |' for r in rows[1:]])
    body = f"""{MARKER_TEXT.format(head)}
`edge` contains {len(pending)} upstream commit(s) that change the image and are not in `latest`.

{table}

### Upstream changes affecting the image
{commit_list(pending)}

[Full upstream comparison]({compare_url(old, new)})

### Deployment and configuration review
{config_review(old, new)}

### Release
- [ ] Test `ghcr.io/{IMAGE.split('/', 1)[1]}@{edge['digest']}` on real hardware (amd64 and arm64 where possible).
- [ ] Update `compose.yaml`, `.env.example` and `docs/` if the review above requires it.
- [ ] Run [Gateway build and dependency watch](https://github.com/{REPO}/actions/workflows/build.yml) with `channel: stable`, `version: {version}` and `source_ref: {edge['revision']}`:
  ```sh
  gh workflow run build.yml -R {REPO} -f channel=stable -f version={version} -f source_ref={edge['revision']}
  ```
The workflow publishes `{version}` and `latest`, creates the GitHub release `v{version}` and closes this issue.

_This issue is maintained by the build workflow. It is updated silently on base image updates; a comment is added when new upstream changes arrive._
"""
    title = f"Stable release candidate: upstream {edge['revision'][:12]}"
    if issue is None:
        ensure_label()
        gh('POST', f'repos/{REPO}/issues', {'title': title, 'body': body, 'labels': [LABEL],
                                            'assignees': [os.environ.get('GITHUB_REPOSITORY_OWNER', REPO.split('/')[0])]}, write=True)
        return
    seen = MARKER.search(issue['body'])[1]
    if seen != head:
        arrived = commits(seen, new) if linear(seen, new) else pending
        gh('POST', f"repos/{REPO}/issues/{issue['number']}/comments",
           {'body': f'New upstream changes on `edge` affecting the image:\n\n{commit_list(arrived)}'}, write=True)
    if issue['body'] != body or issue['title'] != title:
        gh('PATCH', f"repos/{REPO}/issues/{issue['number']}", {'title': title, 'body': body}, write=True)


def release(args):
    tag = f'v{args.version}'
    if exists(f'repos/{REPO}/releases/tags/{tag}'):
        print(f'::notice::GitHub release {tag} already exists; left unchanged.')
    else:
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
        if previous and linear(previous['revision'], new):
            changes = (f"### Upstream changes since {previous['version']}\n"
                       f"{commit_list(commits(previous['revision'], new)) or 'No image-relevant upstream changes; rebuilt on a newer base image.'}\n\n"
                       f"[Full upstream comparison]({compare_url(previous['revision'], new)})\n\n"
                       f"### Deployment and configuration review\n{config_review(previous['revision'], new)}")
        else:
            changes = 'No previous release image to compare with.'
        short = IMAGE.split('/', 1)[1]
        body = f"""Container image `ghcr.io/{short}:{args.version}` (also `latest`), linux/amd64 and linux/arm64.

| | |
|---|---|
| Index digest | `{args.digest}` |
| Upstream revision | [`{new}`]({SOURCE_URL}/commit/{new}) |
| Base image | `{current['base']}` |

Pin it with `GATEWAY_IMAGE=ghcr.io/{short}@{args.digest}`. Each platform has SLSA provenance and an SPDX SBOM:
```sh
docker buildx imagetools inspect ghcr.io/{short}:{args.version} --format '{{{{json .Provenance}}}}'
docker buildx imagetools inspect ghcr.io/{short}:{args.version} --format '{{{{json .SBOM}}}}'
```

{changes}

Built by [workflow run {os.environ.get('GITHUB_RUN_ID', '?')}](https://github.com/{REPO}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}).
"""
        gh('POST', f'repos/{REPO}/releases', {'tag_name': tag, 'target_commitish': os.environ.get('GITHUB_SHA', 'main'),
                                              'name': f'Melodious Web Gateway {tag}', 'body': body,
                                              'make_latest': 'true'}, write=True)
    issue = open_issue()
    if issue:
        gh('POST', f"repos/{REPO}/issues/{issue['number']}/comments",
           {'body': f'Released as [{tag}](https://github.com/{REPO}/releases/tag/{tag}) (`{args.digest}`).'}, write=True)
        gh('PATCH', f"repos/{REPO}/issues/{issue['number']}", {'state': 'closed', 'state_reason': 'completed'}, write=True)


def main():
    global DRY_RUN
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--dry-run', action='store_true')
    sub = ap.add_subparsers(dest='command', required=True)
    sub.add_parser('candidate')
    rel = sub.add_parser('release')
    rel.add_argument('--version', required=True)
    rel.add_argument('--digest', required=True)
    args = ap.parse_args()
    DRY_RUN = args.dry_run
    for name, value in (('IMAGE', IMAGE), ('SOURCE_URL', SOURCE_URL), ('GITHUB_REPOSITORY', REPO)):
        if not value:
            sys.exit(f'{name} is not set')
    if args.command == 'release' and not re.fullmatch(r'\d+\.\d+\.\d+', args.version):
        sys.exit('--version must be X.Y.Z')
    {'candidate': candidate, 'release': release}[args.command](args)


if __name__ == '__main__':
    main()
