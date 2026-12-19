"""Exercise first-run checks without using real credentials or cloud resources."""

import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check-bootstrap.sh"


@pytest.fixture
def check(tmp_path):
    gcloud = tmp_path / "gcloud"
    gcloud.write_text("""#!/bin/bash
set -eu
case "$*" in
  "auth list "*) echo owner@example.org ;;
  "auth application-default print-access-token") echo hidden-token; exit "$ADC_STATUS" ;;
  "projects describe demo-cinema "*) echo ACTIVE ;;
  "billing projects describe demo-cinema "*) echo "$BILLING" ;;
  "services list --enabled --project=demo-cinema "*) echo "$SERVICES" ;;
  "storage buckets list --project=demo-cinema "*) echo "$BUCKET" ;;
  *) echo "Unexpected command: $*" >&2; exit 2 ;;
esac
""")
    gcloud.chmod(0o755)
    (tmp_path / "terraform").symlink_to("/usr/bin/false")

    def run(**overrides):
        env = dict(
            PATH=f"{tmp_path}:/usr/bin:/bin",
            TF_VAR_project_id="demo-cinema",
            ADC_STATUS="0",
            BILLING="True",
            SERVICES="serviceusage.googleapis.com\nstorage.googleapis.com",
            BUCKET="unrelated",
        )
        result = subprocess.run(
            [str(SCRIPT)], env=env | overrides, text=True, capture_output=True, check=False
        )
        assert "hidden-token" not in result.stdout + result.stderr
        return result

    return run


def test_new_project(check):
    result = check()
    assert result.returncode == 0, result.stderr
    assert "Project checks passed" in result.stdout


@pytest.mark.parametrize(
    ("settings", "error"),
    [
        ({"TF_VAR_project_id": "--help"}, "Invalid project ID"),
        ({"ADC_STATUS": "1"}, "Application Default Credentials"),
        ({"BILLING": "False"}, "billing account"),
        ({"SERVICES": "serviceusage.googleapis.com"}, "storage.googleapis.com"),
        ({"BUCKET": "scin-prod-tfstate"}, "already exists"),
        ({"BUCKET": "scin-dev-tfstate"}, "already exists"),
        ({"BUCKET": "demo-cinema-suscine-tfstate"}, "already exists"),
    ],
)
def test_stop_before_bootstrap(check, settings, error):
    result = check(**settings)
    assert result.returncode == 1
    assert error in result.stderr
