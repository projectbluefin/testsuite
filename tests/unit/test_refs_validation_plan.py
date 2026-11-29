"""Tests for merged Refs-only validation planning."""
import json
import subprocess

import pytest

from scripts import refs_validation_plan as planner

SHA = 'a' * 40
BASE = 'b' * 40
HEAD = 'c' * 40
IMAGE = planner.IMAGE
PATH = 'tests/common/features/example.feature'
OLD = 'Feature: Example\n  Scenario: First\n    Given old\n  Scenario: Second\n    Given untouched\n'
NEW = OLD.replace('Given old', 'Given new')
DIFF = f'''diff --git a/{PATH} b/{PATH}
--- a/{PATH}
+++ b/{PATH}
@@ -1,5 +1,5 @@
 Feature: Example
   Scenario: First
-    Given old
+    Given new
   Scenario: Second
     Given untouched
'''


def eligible(body, messages=()):
    return planner.eligibility(body, list(messages), [IMAGE])


def test_only_body_refs_are_eligible_and_are_deduplicated():
    body = f'Refs #42, #3 and #42\nValidate-on: {IMAGE}'
    assert eligible(body, ['refs #8']) == ([3, 42], IMAGE)
    assert eligible(f'Validate-on: {IMAGE}', ['Refs #3']) == ([], '')


@pytest.mark.parametrize('closing', ['Fixes #42', 'CLOSES #42', 'Resolved #42', 'fixing org/repo#42'])
def test_only_the_issue_with_a_closing_reference_is_excluded(closing):
    body = f'Refs #42, #7\nValidate-on: {IMAGE}'
    assert eligible(body + '\n' + closing) == ([7], IMAGE)
    assert eligible(body, [closing]) == ([7], IMAGE)
    assert eligible(body, ['Fixes #99']) == ([7, 42], IMAGE)


def test_repo_qualified_refs_do_not_become_local_issues():
    body = f'Refs other/repo#9, #7\nValidate-on: {IMAGE}'
    assert eligible(body) == ([7], IMAGE)
    assert eligible(f'Refs other/repo#9\nValidate-on: {IMAGE}') == ([], '')
    assert eligible(body, ['Closes #7, #9']) == ([], '')


@pytest.mark.parametrize('line', [
    '', 'Validate-on: ghcr.io/projectbluefin/utah:latest',
    f'Validate-on: {IMAGE}; echo injected', f'Validate-on: {IMAGE} # comment',
    f'Validate-on: {IMAGE}\nValidate-on: evil', f'Validate-on: {IMAGE}@sha256:123',
    f'Validate-on: {IMAGE}\nValidate-on: {IMAGE}',
])
def test_image_must_be_single_exact_allowlisted_line(line):
    assert eligible(f'Refs #42\n{line}') == ([], '')


def test_historical_refs_without_image_are_ineligible():
    assert eligible('Refs #1335') == ([], '')
    assert planner.eligibility(f'Refs #42\nValidate-on: {IMAGE}', [], []) == ([], '')


def test_step_change_selects_enclosing_scenario():
    assert planner.touched_scenarios(PATH, DIFF, OLD, NEW) == ['First']


def test_added_feature_selects_all_its_scenarios():
    patch = f'''diff --git a/{PATH} b/{PATH}
--- /dev/null
+++ b/{PATH}
@@ -0,0 +1,5 @@
+Feature: Example
+  Scenario: First
+    Given old
+  Scenario: Second
+    Given untouched
'''
    assert planner.touched_scenarios(PATH, patch, '', OLD) == ['First', 'Second']


def test_scenario_tag_maps_to_following_scenario():
    old = OLD.replace('  Scenario: Second', '  @old\n  Scenario: Second')
    new = old.replace('@old', '@new')
    patch = '''@@ -2,5 +2,5 @@
   Scenario: First
     Given old
-  @old
+  @new
   Scenario: Second
     Given untouched
'''
    assert planner.touched_scenarios(PATH, patch, old, new) == ['Second']


@pytest.mark.parametrize('old,new,patch', [
    (OLD, NEW, '@@ -1,2 +1,2 @@\n Feature: Example\n   Scenario: First\n'),
    (OLD, NEW, DIFF.replace('Given old', 'Given wrong')),
    (OLD, OLD.replace('Feature: Example', 'Feature: Changed'),
     '@@ -1,2 +1,2 @@\n-Feature: Example\n+Feature: Changed\n   Scenario: First\n'),
    (OLD, OLD.replace('First', 'Renamed'), DIFF.replace('Given old', 'Given wrong')),
])
def test_incomplete_or_ambiguous_diff_fails_closed(old, new, patch):
    with pytest.raises(planner.PlanningError):
        planner.touched_scenarios(PATH, patch, old, new)


def test_outline_is_ignored_when_an_ordinary_scenario_changes():
    outline = '  Scenario Outline: untouched\n    Given <value>\n    Examples:\n      | value |\n      | x |\n'
    old, new = OLD + outline, NEW + outline
    assert planner.touched_scenarios(PATH, DIFF, old, new) == ['First']
    changed = old.replace('Given <value>', 'Given other <value>')
    patch = '''@@ -5,5 +5,5 @@
     Given untouched
   Scenario Outline: untouched
-    Given <value>
+    Given other <value>
     Examples:
       | value |
'''
    with pytest.raises(planner.PlanningError):
        planner.touched_scenarios(PATH, patch, old, changed)


def test_duplicate_names_fail_closed():
    with pytest.raises(planner.PlanningError):
        planner.scenario_lines('Feature: f\n Scenario: x\n Scenario: x\n')


@pytest.fixture
def github(monkeypatch):
    metadata = {'merged': True, 'merge_commit_sha': SHA, 'base': {'ref': 'main', 'sha': BASE},
                'head': {'sha': HEAD}, 'body': f'Refs #9\nValidate-on: {IMAGE}',
                'commits': 1, 'changed_files': 1}
    commits = [{'commit': {'message': 'Refs #10'}}]
    files = [{'filename': PATH, 'status': 'modified'}]
    calls = []

    def api(endpoint, *, pages=False):
        calls.append((endpoint, pages))
        if '/commits?' in endpoint:
            return commits
        if '/files?' in endpoint:
            return files
        return metadata

    monkeypatch.setattr(planner, 'api', api)
    monkeypatch.setattr(planner, 'file_at', lambda path, sha: OLD if sha == BASE else NEW)
    monkeypatch.setattr(planner, 'command', lambda *args: DIFF)
    return metadata, commits, files, calls


def test_complete_plan_uses_merged_feature_and_hosted_suite(github):
    assert planner.build_plan(123, SHA, [IMAGE]) == {
        'work': True, 'issues': [9], 'image': IMAGE, 'suites': 'common',
        'scenarios': [{'path': PATH, 'name': 'First'}], 'sha': SHA, 'pr': 123,
    }
    assert github[3][1][1] and github[3][2][1]


def test_ineligible_pr_does_not_fetch_files_or_diff(github):
    github[0]['body'] = 'Refs #1335'
    result = planner.build_plan(123, SHA, [IMAGE])
    assert not result['work']
    assert len(github[3]) == 2


def test_no_vm_required_is_clean_no_work(github):
    github[2][:] = [{'filename': 'docs/example.md', 'status': 'modified'}]
    assert planner.build_plan(123, SHA, [IMAGE])['work'] is False


@pytest.mark.parametrize('mutation', ['wrong_merge', 'not_merged', 'wrong_base', 'missing_commits'])
def test_untrusted_pr_metadata_fails_closed(github, mutation):
    metadata, commits, files, _ = github
    if mutation == 'wrong_merge':
        metadata['merge_commit_sha'] = HEAD
    elif mutation == 'not_merged':
        metadata['merged'] = False
    elif mutation == 'wrong_base':
        metadata['base']['ref'] = 'other'
    else:
        commits.clear()
    with pytest.raises(planner.PlanningError):
        planner.build_plan(123, SHA, [IMAGE])


def test_merged_content_mismatch_reports_manual_validation(github, monkeypatch):
    monkeypatch.setattr(planner, 'file_at', lambda path, sha: OLD if sha in (BASE, SHA) else NEW)
    result = planner.build_plan(123, SHA, [IMAGE])
    assert not result['work']
    assert result['issues'] == [9]
    assert 'merged feature differs' in result['reason']


@pytest.mark.parametrize('case', ['missing_files', 'step_only', 'ambiguous'])
def test_eligible_refusal_reports_manual_validation(github, monkeypatch, case):
    if case == 'missing_files':
        github[2].clear()
    elif case == 'step_only':
        github[2][:] = [{'filename': 'tests/common/steps/example.py', 'status': 'modified'}]
    else:
        monkeypatch.setattr(planner, 'touched_scenarios', lambda *args: (_ for _ in ()).throw(planner.PlanningError('ambiguous scenario')))
    result = planner.build_plan(123, SHA, [IMAGE])
    assert not result['work']
    assert result['issues'] == [9]
    assert result['reason']


def test_cli_json_and_invalid_arguments(github, capsys):
    assert planner.main(['--pr', '123', '--sha', SHA, '--allowed-image', IMAGE]) == 0
    assert json.loads(capsys.readouterr().out)['work'] is True
    for args in [
        ['--pr', '123;echo bad', '--sha', SHA, '--allowed-image', IMAGE],
        ['--pr', '123', '--sha', SHA + ';echo bad', '--allowed-image', IMAGE],
        ['--pr', '123', '--sha', SHA, '--allowed-image', IMAGE + ';echo bad'],
    ]:
        with pytest.raises(SystemExit):
            planner.main(args)


def test_command_uses_argument_array(monkeypatch):
    calls = []
    def run(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, 0, stdout='ok')
    monkeypatch.setattr(planner.subprocess, 'run', run)
    assert planner.file_at('tests/a;echo bad.feature', SHA) == 'ok'
    args, kwargs = calls[0]
    assert args[:4] == ('gh', 'api', '-H', 'Accept: application/vnd.github.raw+json')
    assert '%3B' in args[4] and not kwargs.get('shell')
