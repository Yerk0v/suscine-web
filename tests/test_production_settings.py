"""Validate the settings workflow without calling GitHub or GCP."""

from pathlib import Path

import pytest


@pytest.fixture
def planner(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import production

    return production


@pytest.fixture
def values():
    return {
        "SUSCINE_ENABLE_CINEMARK": "true",
        "SUSCINE_ENABLE_CINEPOLIS": "false",
        "SUSCINE_ENABLE_EMAIL": "true",
        "SUSCINE_ENABLE_SCHEDULE": "false",
        "SUSCINE_WORKER_INTERVAL_MINUTES": "30",
        "SUSCINE_WORKER_MAX_REQUESTS": "350",
        "SUSCINE_WORKER_LOOKAHEAD_DAYS": "3",
    }


def test_settings(planner, values):
    assert planner.settings(values) == dict(
        enable_cinemark=True,
        enable_cinepolis=False,
        enable_email=True,
        enable_schedule=False,
        worker_interval_minutes=30,
        worker_max_requests=350,
        worker_lookahead_days=3,
    )
    for key in values:
        with pytest.raises(ValueError, match=key):
            planner.settings({k: v for k, v in values.items() if k != key})
        with pytest.raises(ValueError, match=key):
            planner.settings(values | {key: "30; invalid"})


def test_plan_review(planner, values):
    change = {"actions": ["update"], "before": {"paused": False}, "after": {"paused": True}}
    plan = {"resource_changes": [{"address": planner.SCHEDULE, "change": change}]}
    digest = planner.plan_digest(plan, values)
    assert digest
    assert digest == planner.plan_digest(plan, dict(reversed(list(values.items()))))
    assert digest != planner.plan_digest(plan, values | {"SUSCINE_ENABLE_EMAIL": "false"})
    change["after"]["schedule"] = "0 * * * *"
    assert digest != planner.plan_digest(plan, values)
    change["after"]["http_target"] = "changed"
    with pytest.raises(ValueError):
        planner.plan_digest(plan, values)
    assert planner.plan_digest({"resource_changes": []}, values) == ""


def test_reject_unrelated_changes(planner):
    with pytest.raises(ValueError):
        planner.validate_change("google_compute_network.worker[0]", {"actions": ["delete"]})
    with pytest.raises(ValueError):
        planner.validate_change(planner.WORKER, {"actions": ["delete", "create"]})
    viewer = {"template": [{"containers": [{"image": "release"}]}]}
    for updated in [
        viewer | {"invoker_iam_disabled": True},
        {"template": [{"containers": [{"image": "old"}]}]},
    ]:
        with pytest.raises(ValueError):
            planner.validate_change(
                planner.VIEWER, {"actions": ["update"], "before": viewer, "after": updated}
            )


def test_refuse_stale_mail_settings(planner):
    with pytest.raises(ValueError, match="pins"):
        planner.mail_settings(
            "https://example.org",
            [{"name": "SMTP_PASSWORD", "value_source": [{"secret_key_ref": [{"version": "2"}]}]}],
        )
    with pytest.raises(ValueError, match="origin"):
        planner.mail_settings(
            "https://example.org",
            [{"name": "SUSCINE_PUBLIC_URL", "value": "https://other.example"}],
        )
