#!/usr/bin/env python3
"""Plan validation of merged Refs-only pull requests; print one JSON object."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from urllib.parse import quote

if __package__:
    from . import vm_validation_plan
else:
    import vm_validation_plan

IMAGE = "ghcr.io/projectbluefin/utah:testing"
SHA = re.compile(r"[0-9a-fA-F]{40}")
REFERENCES = r"(?:[\w.-]+/[\w.-]+)?#[1-9][0-9]*"
REF = re.compile(r"\brefs?\s*:?\s*(" + REFERENCES + r"(?:\s*(?:,|and)\s*" + REFERENCES + r")*)", re.I)
CLOSING = re.compile(r"\b(?:close[sd]?|closing|fix(?:e[sd]|ing)?|resolve[sd]?|resolving)\b\s*:?[ \t]*(" + REFERENCES + r"(?:\s*(?:,|and)\s*" + REFERENCES + r")*)", re.I)
REFERENCE = re.compile(r"(?:(?P<repo>[\w.-]+/[\w.-]+))?#(?P<number>[1-9][0-9]*)")
OUTLINE = "\0outline"
HEADER = re.compile(r"^\s*(Scenario(?: Outline| Template)?|Example|Background|Feature|Rule):\s*(.*?)\s*$", re.I)
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class PlanningError(Exception):
    pass


def command(*args: str) -> str:
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stdout


def api(endpoint: str, *, pages: bool = False):
    args = ["gh", "api"]
    if pages:
        args += ["--paginate", "--slurp"]
    data = json.loads(command(*args, endpoint))
    return [item for page in data for item in page] if pages else data


def file_at(path: str, sha: str) -> str:
    endpoint = f"repos/{{owner}}/{{repo}}/contents/{quote(path, safe='/')}?ref={sha}"
    return command("gh", "api", "-H", "Accept: application/vnd.github.raw+json", endpoint)


def eligibility(body: str, messages: list[str], allowed_images: list[str]) -> tuple[list[int], str]:
    issues = {
        int(ref.group("number"))
        for match in REF.finditer(body)
        for ref in REFERENCE.finditer(match.group(1))
        if not ref.group("repo")
    }
    closed = {
        int(ref.group("number"))
        for text in [body, *messages]
        for match in CLOSING.finditer(text)
        for ref in REFERENCE.finditer(match.group(1))
    }
    issues = sorted(issues - closed)
    lines = [line.strip() for line in body.splitlines() if re.match(r"^\s*Validate-on\s*:", line, re.I)]
    if not issues or lines != [f"Validate-on: {IMAGE}"] or IMAGE not in allowed_images:
        return [], ""
    return issues, IMAGE


def scenario_lines(text: str) -> tuple[list[str | None], set[str]]:
    """Map source lines to scenarios, refusing ambiguous Gherkin constructs."""
    lines = text.splitlines()
    result: list[str | None] = [None] * len(lines)
    names: set[str] = set()
    current = None
    doc = None
    tags = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if doc:
            result[i] = current
            if stripped.startswith(doc):
                doc = None
            continue
        if stripped.startswith(('"""', '```')):
            doc = stripped[:3]
            result[i] = current
            continue
        if stripped.startswith('@'):
            tags.append(i)
        match = HEADER.match(line)
        if match:
            kind, name = match.groups()
            kind = kind.lower()
            if kind in ('scenario outline', 'scenario template'):
                current = OUTLINE
            elif kind in ('scenario', 'example'):
                if not name or name in names:
                    raise PlanningError('empty or duplicate scenario name')
                names.add(name)
                current = name
            else:
                current = None
        result[i] = current
    if doc:
        raise PlanningError('unterminated doc string')
    for i in tags:
        j = i + 1
        while j < len(lines) and (not lines[j].strip() or lines[j].lstrip().startswith(('@', '#'))):
            j += 1
        match = HEADER.match(lines[j]) if j < len(lines) else None
        result[i] = result[j] if match and match.group(1).lower() in ('scenario', 'example', 'scenario outline', 'scenario template') else None
    return result, names


def touched_scenarios(path: str, patch: str, old: str, new: str) -> list[str]:
    old_lines, new_lines = old.splitlines(), new.splitlines()
    old_map, _ = scenario_lines(old)
    new_map, new_names = scenario_lines(new)
    touched: set[str] = set()
    saw_hunk = in_hunk = False
    old_pos = new_pos = old_left = new_left = 0
    previous_old = previous_new = 0
    for line in patch.splitlines():
        match = HUNK.match(line)
        if match:
            if in_hunk and (old_left or new_left):
                raise PlanningError(f'incomplete diff for {path}')
            saw_hunk = in_hunk = True
            old_left, new_left = int(match[2] or '1'), int(match[4] or '1')
            old_pos = int(match[1]) - (1 if old_left else 0)
            new_pos = int(match[3]) - (1 if new_left else 0)
            if (old_pos < previous_old or new_pos < previous_new or
                    old_lines[previous_old:old_pos] != new_lines[previous_new:new_pos]):
                raise PlanningError(f'diff omits changes in {path}')
            continue
        if not in_hunk or line.startswith('\\ No newline at end of file'):
            continue
        if not line or line[0] not in ' +-':
            raise PlanningError(f'invalid diff for {path}')
        marker, content = line[0], line[1:]
        if marker in ' -':
            if old_left <= 0 or old_pos >= len(old_lines) or old_lines[old_pos] != content:
                raise PlanningError(f'old diff does not match {path}')
            if marker == '-':
                name = old_map[old_pos]
                if name is None or name not in new_names:
                    raise PlanningError(f'change outside a surviving scenario in {path}')
                touched.add(name)
            old_pos += 1
            old_left -= 1
        if marker in ' +':
            if new_left <= 0 or new_pos >= len(new_lines) or new_lines[new_pos] != content:
                raise PlanningError(f'new diff does not match {path}')
            if marker == '+':
                name = new_map[new_pos]
                if name == OUTLINE:
                    raise PlanningError(f'changed scenario outline in {path}')
                if name is None and not old_lines:
                    touched.update(new_names)
                elif name is None:
                    raise PlanningError(f'change outside a scenario in {path}')
                else:
                    touched.add(name)
            new_pos += 1
            new_left -= 1
        previous_old, previous_new = old_pos, new_pos
    if not saw_hunk or old_left or new_left or not touched:
        raise PlanningError(f'no complete scenario changes in {path}')
    if old_lines[previous_old:] != new_lines[previous_new:]:
        raise PlanningError(f'diff omits trailing changes in {path}')
    return sorted(touched)


def build_plan(pr: int, sha: str, allowed_images: list[str]) -> dict:
    result = {'work': False, 'issues': [], 'image': '', 'suites': '', 'scenarios': [], 'sha': sha, 'pr': pr}
    metadata = api(f'repos/{{owner}}/{{repo}}/pulls/{pr}')
    if not metadata.get('merged') or metadata.get('base', {}).get('ref') != 'main' or (metadata.get('merge_commit_sha') or '').lower() != sha.lower():
        raise PlanningError('PR is not merged into main at the supplied SHA')
    commits = api(f'repos/{{owner}}/{{repo}}/pulls/{pr}/commits?per_page=100', pages=True)
    if len(commits) != metadata['commits']:
        raise PlanningError('incomplete PR commit list')
    issues, image = eligibility(metadata.get('body') or '', [c['commit']['message'] for c in commits], allowed_images)
    if not issues:
        return result
    try:
        return plan_eligible(result, metadata, issues, image)
    except PlanningError as exc:
        result.update(issues=issues, image=image, reason=str(exc))
        return result


def plan_eligible(result: dict, metadata: dict, issues: list[int], image: str) -> dict:
    pr, sha = result['pr'], result['sha']
    files = api(f'repos/{{owner}}/{{repo}}/pulls/{pr}/files?per_page=100', pages=True)
    if len(files) != metadata['changed_files']:
        raise PlanningError('incomplete PR file list')
    paths = [f['filename'] for f in files]
    lanes = vm_validation_plan.plan(paths)
    if not lanes['vm_required']:
        return result
    if lanes.get('no_hosted_lane') or lanes.get('composite_action'):
        raise PlanningError('PR requires a validation lane not supported by this planner')
    suites = lanes['suites']
    features = [f for f in files if f['filename'].endswith('.feature')]
    if not features or not suites:
        raise PlanningError('eligible PR has no hosted suites or feature scenarios')
    diff = command('gh', 'pr', 'diff', str(pr))
    sections = re.split(r'(?m)(?=^diff --git )', diff)
    scenarios = []
    for feature in features:
        path = feature['filename']
        status = feature['status']
        if status not in ('added', 'modified') or any(c in path for c in '\n\r\t"'):
            raise PlanningError(f'unsupported feature change: {path}')
        header = f'diff --git a/{path} b/{path}'
        matches = [s for s in sections if s.splitlines() and s.splitlines()[0] == header]
        if len(matches) != 1:
            raise PlanningError(f'missing or ambiguous full diff for {path}')
        old = '' if status == 'added' else file_at(path, metadata['base']['sha'])
        new = file_at(path, metadata['head']['sha'])
        if file_at(path, sha) != new:
            raise PlanningError(f'merged feature differs from PR head: {path}')
        scenarios.extend({'path': path, 'name': name} for name in touched_scenarios(path, matches[0], old, new))
    if not scenarios:
        raise PlanningError('no scenarios identified')
    result.update(work=True, issues=issues, image=image, suites=','.join(suites), scenarios=scenarios)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pr', type=int, required=True)
    parser.add_argument('--sha', required=True)
    parser.add_argument('--allowed-image', action='append', required=True, choices=[IMAGE])
    args = parser.parse_args(argv)
    if args.pr <= 0 or not SHA.fullmatch(args.sha):
        parser.error('--pr must be positive and --sha must be a full commit SHA')
    try:
        print(json.dumps(build_plan(args.pr, args.sha, args.allowed_image)))
    except (PlanningError, subprocess.CalledProcessError, KeyError, ValueError, TypeError) as exc:
        print(f'refs validation planner: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
