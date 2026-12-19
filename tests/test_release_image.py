"""Test release gates and registry retries without credentials or network calls."""

import io
import json
import os
import subprocess
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40
IMAGE = "southamerica-west1-docker.pkg.dev/demo-cinema/scin-prod/app"
DIGEST = "sha256:" + "b" * 64


@pytest.fixture
def publisher(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import publish_image

    monkeypatch.setattr(
        publish_image, "urlopen", Mock(side_effect=AssertionError("Unexpected HTTP"))
    )
    monkeypatch.setattr(subprocess, "run", Mock())
    metadata = [{"Config": {"Labels": {publish_image.REVISION: SHA}}}]
    monkeypatch.setattr(subprocess, "check_output", Mock(return_value=json.dumps(metadata)))
    return publish_image


def manifest():
    return io.BytesIO(json.dumps({"version": f"packages/app/versions/{DIGEST}"}).encode())


def test_build_and_test_before_push(publisher):
    publisher.urlopen.side_effect = [HTTPError("", 404, "missing", {}, None), manifest()]
    assert publisher.publish(IMAGE, "v0.4.0", SHA, "fake") == f"{IMAGE}@{DIGEST}"
    calls = subprocess.run.call_args_list
    assert [
        call.args[0][1] if call.args[0][1] != "--config" else call.args[0][3] for call in calls
    ] == ["build", "run", "run", "login", "push", "pull", "run", "run"]
    assert calls[3].kwargs["input"] == "fake"
    assert all("fake" not in call.args[0] for call in calls)
    assert all("--network" in call.args[0] for call in calls if "run" in call.args[0])


@pytest.mark.parametrize("wrong_commit", [False, True])
def test_retry_never_replaces_tag(publisher, wrong_commit):
    publisher.urlopen.side_effect = [manifest()]
    if wrong_commit:
        with pytest.raises(RuntimeError, match="different commit"):
            publisher.publish(IMAGE, "v0.4.0", "c" * 40, "fake")
    else:
        assert publisher.publish(IMAGE, "v0.4.0", SHA, "fake") == f"{IMAGE}@{DIGEST}"
    for call in subprocess.run.call_args_list:
        assert "push" not in call.args[0] and "build" not in call.args[0]


def test_registry_failure_cannot_trigger_push(publisher):
    publisher.urlopen.side_effect = HTTPError("", 403, "forbidden", {}, None)
    with pytest.raises(HTTPError):
        publisher.publish(IMAGE, "v0.4.0", SHA, "fake")
    subprocess.run.assert_not_called()


@pytest.mark.parametrize(
    "image", ["example.org/project/scin-prod/app", IMAGE.replace("prod", "dev")]
)
def test_reject_untrusted_registry(publisher, image):
    with pytest.raises(ValueError):
        publisher.publish(image, "v0.4.0", SHA, "fake")
    publisher.urlopen.assert_not_called()
    subprocess.run.assert_not_called()


@pytest.mark.parametrize(
    "override",
    [
        {},
        {"GITHUB_REF_NAME": "v0.4.0-rc.1"},
        {"GITHUB_REF_NAME": "v0.4.1"},
        {"TAG_TYPE": "commit"},
        {"TAG_SHA": "b" * 40},
        {"MAIN_SHA": "c" * 40},
        {"CI_RESULT": "failure"},
        {"REVIEWERS": "[]"},
        {"REVIEWERS": "[71664180,123]"},
    ],
)
def test_verify_release(tmp_path, override):
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "0.4.0"\n')
    for name, script in {
        "git": """
case "$1" in
  cat-file) echo "$TAG_TYPE" ;;
  rev-parse) echo "$TAG_SHA" ;;
  rev-list) echo "$MAIN_SHA" ;;
  *) exit 2 ;;
esac""",
        "gh": """
case "$1" in
  run) echo "$CI_RESULT" ;;
  api) echo "$REVIEWERS" ;;
  *) exit 2 ;;
esac""",
    }.items():
        tool = tmp_path / name
        tool.write_text("#!/bin/sh\n" + script)
        tool.chmod(0o755)
    env = dict(
        PATH=f"{tmp_path}:{os.environ['PATH']}",
        GITHUB_REPOSITORY="Yerk0v/suscine-web",
        GITHUB_SHA=SHA,
        GITHUB_REF_NAME="v0.4.0",
        TAG_TYPE="tag",
        TAG_SHA=SHA,
        MAIN_SHA=SHA,
        CI_RESULT="success",
        REVIEWERS="[71664180]",
    )
    result = subprocess.run([ROOT / "scripts/verify-release.sh"], cwd=tmp_path, env=env | override)
    assert (result.returncode == 0) == (not override)
