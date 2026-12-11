#!/usr/bin/env python3
"""Check that Zoose CI builds in one shared job and that both callers only call it.

Reads .github/workflows/build.yml, pull.yml and merge.yml as text. No YAML parser.
Run from the repository root, or pass the root as the first argument.
The last line is "N checks pass"; the exit code is 1 when any check fails.
"""

import re
import sys
from pathlib import Path

CHECKOUT = re.compile(r"actions/checkout@[0-9a-f]{40}")
SIZE_TABLE = "docker image ls"
SCRIPTS = (
    "check_docker.sh",
    "build_docker.sh",
    "check-jupyter-token.sh",
    "smoke-images.sh",
    "push_docker.sh",
)
CALLED = "uses: ./.github/workflows/build.yml"
GROUP = re.compile(r"group:\s*ci-\$\{\{\s*github\.workflow\s*\}\}\s*-\s*\$\{\{\s*github\.ref\s*\}\}")
PUBLISH = re.compile(r"publish:\s*(\S+)\s*$")


def read(root, name):
    try:
        return Path(root, ".github", "workflows", name).read_text(encoding="utf-8")
    except OSError:
        print(f"cannot read {name}")
        return None


def indent_of(line):
    return len(line) - len(line.lstrip(" "))


def step_condition(lines, index):
    """Return the `if:` text of the step that holds the line at `index`, or None.

    A step with no `if:` or with more than one returns None.
    """
    start = index
    if not lines[index].lstrip().startswith("-"):
        for i in range(index - 1, -1, -1):
            if lines[i].lstrip().startswith("-") and indent_of(lines[i]) < indent_of(lines[index]):
                start = i
                break
    base = indent_of(lines[start])
    conditions = []
    for j in range(start, len(lines)):
        line = lines[j]
        if j > start and line.strip() and indent_of(line) <= base:
            break
        match = re.match(r"\s*(?:-\s*)?if:\s*(.*?)\s*$", line)
        if match:
            conditions.append(match.group(1))
    return conditions[0] if len(conditions) == 1 else None


def gated_on_publish(text, token, negated_flag):
    """True when `token` appears once, in a step whose only `if:` gates it on inputs.publish."""
    lines = text.splitlines()
    hits = [i for i, line in enumerate(lines) if token in line]
    if len(hits) != 1:
        return False
    condition = step_condition(lines, hits[0])
    if condition is None or "inputs.publish" not in condition:
        return False
    return negated(condition) == negated_flag


def called_job(text):
    """Return the stripped lines of the job that calls the shared workflow, or None."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == CALLED:
            own = indent_of(line)
            block = []
            for later in lines[i + 1:]:
                if later.strip() and indent_of(later) < own:
                    break
                block.append(later.strip())
            return block
    return None


def negated(condition):
    return bool(re.match(r"!|\$\{\{\s*!", condition.strip()))


def check_build(text):
    if text is None:
        return ["build.yml is missing"]
    problems = []
    if not re.search(r"(?m)^\s*workflow_call:\s*$", text):
        problems.append("no workflow_call trigger")
    for label, token in [("the pinned checkout", CHECKOUT), (SIZE_TABLE, re.escape(SIZE_TABLE))] + [
        (name, re.escape(name)) for name in SCRIPTS
    ]:
        count = len(re.findall(token, text))
        if count != 1:
            problems.append(f"{label} appears {count} times, expected 1")
    return problems


def check_publish_gate(text):
    if text is None:
        return ["build.yml is missing"]
    problems = []
    for token, negated in (
        ("push_docker.sh", False),
        ("docker/login-action", False),
        ("smoke-images.sh", True),
    ):
        if not gated_on_publish(text, token, negated):
            state = "not inputs.publish" if negated else "inputs.publish"
            problems.append(f"{token} is not gated on {state} alone")
    return problems


def check_caller(text, name):
    if text is None:
        return [f"{name} is missing"]
    lines = text.splitlines()
    problems = []
    calls = sum(1 for line in lines if line.strip() == CALLED)
    if calls != 1:
        problems.append(f"calls the shared job {calls} times with `{CALLED}`, expected 1")
    block = called_job(text)
    if block is None:
        problems.append("no job calls the shared workflow")
    elif not any(re.fullmatch(r"secrets:\s*inherit", line) for line in block):
        problems.append("the calling job lacks `secrets: inherit`")
    if not re.search(r"(?m)^\s*cancel-in-progress:\s*true\s*$", text):
        problems.append("no `cancel-in-progress: true`")
    if not GROUP.search(text):
        problems.append("no concurrency group ci-<workflow>-<ref>")
    if not re.search(r"(?m)^permissions:\s*$", text):
        problems.append("no permissions block")
    for script in SCRIPTS:
        if script in text:
            problems.append(f"still names {script}")
    return problems


def check_publish_value(text, name, publish):
    """Check what a caller passes. `publish` true needs `publish: true`; false allows `publish: false` or nothing."""
    if text is None:
        return [f"{name} is missing"]
    block = called_job(text)
    if block is None:
        return [f"{name} does not call the shared job"]
    values = []
    for line in block:
        match = PUBLISH.search(line)
        if match:
            values.append(match.group(1))
    allowed = ("true",) if publish else ("false", "")
    if not all(value in allowed for value in values) or (publish and values != ["true"]):
        wanted = "`publish: true`" if publish else "`publish: false` or no publish value"
        found = ", ".join(values) if values else "none"
        return [f"{name} must pass {wanted}; it passes {found}"]
    other = "false" if publish else "true"
    if re.search(rf"(?m)^\s*publish:\s*{other}\s*$", text):
        return [f"{name} also passes `publish: {other}` outside the calling job"]
    return []


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    build = read(root, "build.yml")
    pull = read(root, "pull.yml")
    merge = read(root, "merge.yml")
    checks = [
        ("build.yml declares workflow_call and names each step once", check_build(build)),
        ("push runs only under inputs.publish", check_publish_gate(build)),
        ("pull.yml only calls the shared job", check_caller(pull, "pull.yml")),
        ("merge.yml only calls the shared job", check_caller(merge, "merge.yml")),
        (
            "each caller passes its publish value",
            check_publish_value(merge, "merge.yml", True)
            + check_publish_value(pull, "pull.yml", False),
        ),
    ]
    passed = 0
    for label, problems in checks:
        if problems:
            print(f"FAIL {label}")
            for problem in problems:
                print(f"     - {problem}")
        else:
            print(f"ok   {label}")
            passed += 1
    print(f"{passed} checks pass")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
