#!/usr/bin/env python3
"""Refresh every dependency pin in the Zoose build: image digests and action commits.

Reads Dockerfile, check_docker.sh and .github/workflows/*.yml as text. No docker and no
build: image digests come from the registries over HTTP and action commits from the GitHub
API, so the script runs anywhere with network access.

    python3 .github/bump-pins.py            # report drift, change nothing
    python3 .github/bump-pins.py --write    # rewrite the drifted pins in place

A pin keeps its tag. A digest pin keeps `ubuntu:24.04` and only the digest moves; an
action pin keeps its `# vN` comment, which is the tag the commit is resolved from. Moving
to a newer tag is a release decision, not a digest refresh.

Set GITHUB_TOKEN (or GH_TOKEN) to lift the GitHub API rate limit. Exit codes: 0 no drift,
or the drifted pins written; 1 drift found in report mode; 2 a pin could not be resolved,
in which case nothing is written.
"""

import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

FILES = ("Dockerfile", "check_docker.sh")
WORKFLOW_DIR = Path(".github", "workflows")
IMAGE_PIN = re.compile(
    r"(?<![\w./-])((?:[a-z0-9-]+(?::[0-9]+)?/)?[a-z0-9][a-z0-9._/-]*):"
    r"([A-Za-z0-9._-]+)@(sha256:[0-9a-f]{64})"
)
ACTION_PIN = re.compile(
    r"uses:\s*([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+)@([0-9a-f]{40})(?:\s*#\s*(\S+))?"
)
ACCEPT = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    )
)
SHORT = 12


def split_ref(name):
    """Return (registry, repository) for an image name, with the docker.io library rule."""
    first, sep, rest = name.partition("/")
    if sep and ("." in first or ":" in first or first == "localhost"):
        registry, repo = first, rest
    else:
        registry, repo = "docker.io", name
    if registry == "docker.io" and "/" not in repo:
        repo = "library/" + repo
    return registry, repo


def registry_token(registry, repo):
    scope = urllib.parse.quote(repo, safe="/")
    if registry == "docker.io":
        url = "https://auth.docker.io/token?service=registry.docker.io&scope=repository:%s:pull" % scope
    else:
        url = "https://%s/token?scope=repository:%s:pull" % (registry, scope)
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.load(response)["token"]


def image_digest(name, tag):
    """Return the current manifest digest for name:tag."""
    registry, repo = split_ref(name)
    host = "registry-1.docker.io" if registry == "docker.io" else registry
    token = registry_token(registry, repo)
    request = urllib.request.Request(
        "https://%s/v2/%s/manifests/%s" % (host, repo, tag),
        headers={"Authorization": "Bearer " + token, "Accept": ACCEPT},
        method="HEAD",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        digest = response.headers.get("Docker-Content-Digest")
    if not digest:
        raise RuntimeError("no Docker-Content-Digest for %s:%s" % (name, tag))
    return digest


def action_sha(owner, repo, tag):
    """Return the commit a tag points at now, annotated tags included."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "zoose-bump-pins"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    url = "https://api.github.com/repos/%s/%s/commits/%s" % (
        owner,
        repo,
        urllib.parse.quote(tag, safe=""),
    )
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
        return json.load(response)["sha"]


def scan_files(root):
    paths = [root / name for name in FILES]
    paths += sorted((root / WORKFLOW_DIR).glob("*.yml"))
    return [p for p in paths if p.is_file()]


def collect(paths):
    """Return one record per pin: (path, line number, current, label, resolve callable)."""
    pins = []
    for path in paths:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for match in IMAGE_PIN.finditer(line):
                name, tag, digest = match.group(1), match.group(2), match.group(3)
                pins.append(
                    {
                        "path": path,
                        "line": number,
                        "current": digest,
                        "label": "%s:%s" % (name, tag),
                        "resolve": lambda n=name, t=tag: image_digest(n, t),
                    }
                )
            for match in ACTION_PIN.finditer(line):
                owner, repo, sha, tag = match.groups()
                if not tag:
                    raise RuntimeError(
                        "%s:%d pins %s/%s without a `# tag` comment; add the tag it belongs to"
                        % (path, number, owner, repo)
                    )
                pins.append(
                    {
                        "path": path,
                        "line": number,
                        "current": sha,
                        "label": "%s/%s # %s" % (owner, repo, tag),
                        "resolve": lambda o=owner, r=repo, t=tag: action_sha(o, r, t),
                    }
                )
    return pins


def main():
    parser = argparse.ArgumentParser(description="Report or rewrite Zoose dependency pins.")
    parser.add_argument("--write", action="store_true", help="rewrite the drifted pins in place")
    parser.add_argument("--root", default=None, help="repository root (default: the root this script sits in)")
    args = parser.parse_args()
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parent.parent

    try:
        pins = collect(scan_files(root))
    except RuntimeError as exc:
        print(exc)
        return 2
    if not pins:
        print("no pins found under %s" % root)
        return 2

    failures = 0
    for pin in pins:
        try:
            pin["upstream"] = pin["resolve"]()
        except Exception as exc:  # network, tag gone, rate limit: report, never guess
            pin["upstream"] = None
            pin["error"] = str(exc)
            failures += 1

    drift = []
    width = max(len(str(p["path"].relative_to(root))) + len(str(p["line"])) for p in pins) + 2
    print("%d pins in %d files" % (len(pins), len({str(p["path"]) for p in pins})))
    for pin in pins:
        where = ("%s:%d" % (pin["path"].relative_to(root), pin["line"])).ljust(width)
        if pin["upstream"] is None:
            print("ERROR %s %-44s %s" % (where, pin["label"], pin["error"]))
            continue
        if pin["upstream"] == pin["current"]:
            print("ok    %s %-44s %s" % (where, pin["label"], pin["current"][:SHORT]))
        else:
            drift.append(pin)
            print(
                "DRIFT %s %-44s %s -> %s"
                % (where, pin["label"], pin["current"][:SHORT], pin["upstream"][:SHORT])
            )

    if failures:
        print("unresolved: %d; nothing written" % failures)
        return 2
    if not drift:
        print("every pin is current")
        return 0
    if not args.write:
        print("%d of %d pins drift; run with --write to refresh them" % (len(drift), len(pins)))
        return 1

    by_file = {}
    for pin in drift:
        by_file.setdefault(pin["path"], []).append(pin)
    for path, file_pins in by_file.items():
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        for pin in file_pins:
            index = pin["line"] - 1
            if lines[index].count(pin["current"]) != 1:
                print("cannot rewrite %s:%d safely; nothing written" % (path, pin["line"]))
                return 2
            lines[index] = lines[index].replace(pin["current"], pin["upstream"])
        path.write_text("".join(lines), encoding="utf-8")
    print("updated %d pins in %d files" % (len(drift), len(by_file)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
