#!/usr/bin/env python3
"""Report newer published releases of pinned dependencies; never change pins."""
import json, pathlib, re, sys
from pip._vendor.packaging.version import Version
from urllib.request import urlopen

pins = {}
for path in sys.argv[1:]:
    for line in pathlib.Path(path).read_text().splitlines():
        m = re.fullmatch(r'([\w.-]+)==([^\s]+)', line.strip())
        if m:
            pins.setdefault(m[1], set()).add(m[2])
results = []
for name, versions in sorted(pins.items()):
    with urlopen(f'https://pypi.org/pypi/{name}/json', timeout=30) as response:
        data = json.load(response)
    latest = data['info']['version']
    if any(Version(latest) > Version(v) for v in versions):
        results.append({'package': name, 'pinned': sorted(versions), 'latest_published': latest})
print(json.dumps(results, indent=2))
