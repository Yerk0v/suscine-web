"""Prepare a settings-only Terraform plan. Never upload state or saved plans."""

import copy
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "infra" / "production"
VIEWER = "google_cloud_run_v2_service.viewer[0]"
WORKER = "google_cloud_run_v2_job.worker[0]"
SCHEDULE = "google_cloud_scheduler_job.worker[0]"
GRANTS = {"google_cloud_run_v2_job_iam_member.scheduler[0]"} | {
    f'google_secret_manager_secret_iam_member.{account}["SMTP_{key}"]'
    for account in ("worker", "viewer")
    for key in ("USERNAME", "PASSWORD")
}


def settings(values):
    result = {}
    for key in (
        "enable_schedule",
        "enable_cinemark",
        "enable_cinepolis",
        "enable_email",
        "worker_interval_minutes",
        "worker_max_requests",
        "worker_lookahead_days",
    ):
        name = "SUSCINE_" + key.upper()
        value = values.get(name, "")
        if key.startswith("enable_"):
            if value not in ("true", "false"):
                raise ValueError(f"Set {name} to true or false")
        elif not re.fullmatch("[1-9][0-9]*", value):
            raise ValueError(f"Set {name} to a positive integer")
        result[key] = json.loads(value)
    return result


def terraform(*args):
    return subprocess.check_output(["terraform", *args], cwd=ROOT, text=True)


def validate_change(address, change):
    actions = change["actions"]
    if address in GRANTS and actions in (["create"], ["delete"]):
        return
    if actions != ["update"] or address not in (VIEWER, WORKER, SCHEDULE):
        raise ValueError(f"Unexpected production change to {address}")
    # Compare the complete resource apart from the runtime settings we manage.
    before, after = change["before"], change["after"]

    def fixed_fields(resource):
        if address == SCHEDULE:
            return {k: v for k, v in resource.items() if k not in ("paused", "schedule")}
        fixed = copy.deepcopy(resource)
        template = fixed["template"][0]
        if address == WORKER:
            template = template["template"][0]
        container = template["containers"][0]
        container.pop("env", None)
        container.pop("args", None)
        return fixed

    if fixed_fields(before) != fixed_fields(after):
        raise ValueError(f"Unexpected infrastructure change to {address}")


def plan_digest(plan, inputs):
    changes = {}
    for resource in plan["resource_changes"]:
        change = resource["change"]
        if change["actions"] == ["no-op"]:
            continue
        address = resource["address"]
        validate_change(address, change)
        changes[address] = change
    if not changes:
        return ""
    return hashlib.sha256(json.dumps([inputs, changes], sort_keys=True).encode()).hexdigest()


def mail_settings(origin, env):
    # Version numbers only. Update both pins during a reviewed credential rotation.
    pins = {"SMTP_USERNAME": "1", "SMTP_PASSWORD": "1"}
    for entry in env:
        key = entry["name"]
        if key in pins and entry["value_source"][0]["secret_key_ref"][0]["version"] != pins[key]:
            raise ValueError("Review SMTP version pins before changing settings")
        if key == "SUSCINE_PUBLIC_URL" and entry["value"] != origin:
            raise ValueError("Review the trusted mail origin before changing settings")
    return dict(
        public_url=origin,
        username_version=pins["SMTP_USERNAME"],
        password_version=pins["SMTP_PASSWORD"],
    )


def main():
    saved = ROOT / "settings.tfplan"
    if saved.exists():
        raise SystemExit("Review or discard the previous settings.tfplan before planning again.")
    if os.getenv("GITHUB_ACTIONS") == "true":
        values = os.environ
    else:
        raw = subprocess.check_output(
            [
                "gh",
                "variable",
                "list",
                "--env",
                "production",
                "--json",
                "name,value",
            ],
            text=True,
        )
        values = {entry["name"]: entry["value"] for entry in json.loads(raw)}
    inputs = settings(values)
    state = json.loads(terraform("show", "-json"))
    resources = {r["address"]: r["values"] for r in state["values"]["root_module"]["resources"]}
    viewer = resources[VIEWER]
    if viewer["name"] != "scin-prod-web" or viewer["project"] != "suscine-side-project":
        raise ValueError("Expected the Suscine production backend")
    container = viewer["template"][0]["containers"][0]
    worker = resources[WORKER]["template"][0]["template"][0]["containers"][0]
    if worker["image"] != container["image"]:
        raise ValueError("Resolve mixed release images before updating settings")
    inputs.update(
        project_id=viewer["project"],
        region=viewer["location"],
        image_digest=container["image"].split("@")[1],
        enable_worker_egress=True,
        public_viewer=viewer["invoker_iam_disabled"],
    )
    if inputs.pop("enable_email"):
        # Fail closed if a rotation or domain change has superseded this release.
        inputs["mail"] = mail_settings(viewer["uri"], container["env"])
    else:
        inputs["mail"] = None
    args = [f"-var={k}={json.dumps(v) if not isinstance(v, str) else v}" for k, v in inputs.items()]
    draft = ROOT / "settings-draft.tfplan"
    try:
        subprocess.run(
            ["terraform", "plan", "-input=false", "-no-color", *args, f"-out={draft}"],
            cwd=ROOT,
            check=True,
        )
        digest = plan_digest(json.loads(terraform("show", "-json", draft.name)), inputs)
        if digest:
            draft.replace(saved)
        if os.getenv("GITHUB_ACTIONS") == "true":
            with open(os.environ["GITHUB_OUTPUT"], "a") as output:
                print(f"digest={digest}", file=output)
    finally:
        draft.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
