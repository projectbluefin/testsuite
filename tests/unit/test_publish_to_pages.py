"""Run publish-to-pages.yml's data steps against a stub registry client."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/publish-to-pages.yml").read_text())
JOBS = WORKFLOW["jobs"]
STEPS = {step["name"]: step for step in JOBS["build"]["steps"]}
CHECKOUT = "Checkout Existing Screenshots (gh-pages)"
DIGESTS = "Check GHCR digests for changes"
PULL = "Pull screenshots and run logs from GHCR"
RESTORE = "Copy existing historical runs if available"
COMPILE = "Compile Rollup Data Index"
GOOD_TAGS = ("bluefin-testing-smoke-latest", "bluefin-testing-vanilla-gnome-latest")
CREATED = "2026-09-26T02:27:26Z"
# Named so that compile_data.py indexes it.
INDEXED = "run_20260926_0800_dakota-testing"

ORAS = """#!/usr/bin/env bash
case "$1" in
  login) cat >/dev/null ;;
  pull)
    case "$2" in *:bluefin-testing-smoke-latest|*:bluefin-testing-vanilla-gnome-latest) ;; *) exit 1 ;; esac
    echo '[]' > "$4/results.json"; echo png > "$4/shot.png" ;;
  manifest)
    echo '{"annotations":{"io.github.projectbluefin.run_id":"111","org.opencontainers.image.created":"%s"}}' ;;
esac
""" % CREATED


@pytest.fixture
def workspace(tmp_path):
    """A checkout holding the publish scripts and one committed sample run."""
    if not shutil.which("jq"):
        pytest.skip("jq is required by the workflow steps")
    shutil.copytree(ROOT / "dashboard/scripts", tmp_path / "dashboard/scripts")
    runs = tmp_path / "dashboard/src/data/runs"
    runs.mkdir(parents=True)
    (runs / "run-success.json").write_text('{"id": "run-success"}')
    stub = tmp_path / "bin/oras"
    stub.parent.mkdir()
    stub.write_text(ORAS)
    stub.chmod(0o755)
    return tmp_path


def run_steps(workspace, *names):
    # Keep coverage out of the child processes: it would measure the temporary
    # copies of the scripts, which are gone when the report is written.
    env = {key: value for key, value in os.environ.items() if not key.startswith("COVERAGE_")}
    env["PATH"] = f"{workspace / 'bin'}:{env['PATH']}"
    env["GITHUB_ACTOR"] = "test"
    for name in names:
        script = STEPS[name]["run"].replace("${{ github.token }}", "unused")
        subprocess.run(["bash", "-e", "-c", script], cwd=workspace, env=env, check=True)


def run_names(workspace):
    return {path.stem for path in (workspace / "dashboard/src/data/runs").iterdir()}


@pytest.fixture
def published(workspace):
    """The workspace after the pull, restore and compile steps ran."""
    archive = workspace / "old-gh-pages/data/runs"
    archive.mkdir(parents=True)
    for name in ("run-failed", "99", "111-bluefin-testing-smoke", INDEXED):
        (archive / f"{name}.json").write_text('{"id": "%s", "suite": "archived"}' % name)
    tags = (*GOOD_TAGS, "dakota-testing-smoke-latest")
    (workspace / "_new_digests.json").write_text(json.dumps(dict.fromkeys(tags, "sha256:1")))
    run_steps(workspace, PULL, RESTORE, COMPILE)
    return workspace


def test_archived_runs_survive_and_samples_are_dropped(published):
    assert run_names(published) == {
        "99", INDEXED, "111-bluefin-testing-smoke", "111-bluefin-testing-vanilla-gnome",
    }
    fresh = json.loads((published / "dashboard/src/data/runs/111-bluefin-testing-smoke.json").read_text())
    assert (fresh["suite"], fresh["timestamp"]) == ("smoke", CREATED)


def test_fresh_results_rank_above_restored_history(workspace):
    # compile_data.py sorts by modification time and keeps the newest 200.
    archived = workspace / "old-gh-pages/data/runs/99.json"
    archived.parent.mkdir(parents=True)
    archived.write_text('{"id": "99"}')
    os.utime(archived, (1_000_000_000, 1_000_000_000))
    run_steps(workspace, PULL, RESTORE)
    runs = workspace / "dashboard/src/data/runs"
    fresh = runs / "111-bluefin-testing-smoke.json"
    assert (runs / "99.json").stat().st_mtime < fresh.stat().st_mtime


def test_samples_stay_while_no_real_run_is_indexed(workspace):
    run_steps(workspace, RESTORE, COMPILE)
    assert run_names(workspace) == {"run-success"}
    index = json.loads((workspace / "dashboard/src/data/compiled/summary-index.json").read_text())
    assert [run["id"] for run in index["runs"]] == ["run-success"]


def test_a_failed_download_is_retried_next_time(published):
    assert set(json.loads((published / "_new_digests.json").read_text())) == set(GOOD_TAGS)


def test_every_image_list_tracks_the_same_images():
    # A slug missing from the digest check is never noticed as changed; one
    # missing from the pull step is never published.
    lists = [
        re.findall(r"[\w-]+", body)
        for name in (DIGESTS, PULL)
        for body in re.findall(r"^\s*slugs\s*=\s*[(\[]([^)\]]*)[)\]]", STEPS[name]["run"], re.I | re.M)
    ]
    assert lists == [["bluefin-testing", "bluefin-lts-testing", "dakota-testing", "utah-testing"]] * 3


def test_deploy_never_runs_without_the_previous_site():
    assert "continue-on-error" not in STEPS[CHECKOUT]
    assert "continue-on-error" not in STEPS[RESTORE]


def test_npm_dependencies_never_run_with_a_write_token():
    assert WORKFLOW["permissions"] == {}
    for name, job in JOBS.items():
        if any("npm " in step.get("run", "") for step in job["steps"]):
            assert "write" not in job["permissions"].values(), name
            for step in job["steps"]:
                if step.get("uses", "").startswith("actions/checkout@"):
                    assert step["with"]["persist-credentials"] is False, (name, step["name"])
    assert JOBS["deploy"]["needs"] == "build"
    assert JOBS["deploy"]["permissions"] == {"contents": "write"}
    assert STEPS["Hand the built site to the deploy job"]["with"]["include-hidden-files"] is True
