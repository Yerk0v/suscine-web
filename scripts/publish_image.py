"""Publish one tested image for a verified release. Never move an existing tag."""

import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REVISION = "org.opencontainers.image.revision"


def registry_digest(image: str, tag: str, token: str) -> str | None:
    host, project, repo, package = image.split("/")
    region = host.removesuffix("-docker.pkg.dev")
    url = (
        f"https://artifactregistry.googleapis.com/v1/projects/{project}/locations/{region}"
        f"/repositories/{repo}/packages/{package}/tags/{tag}"
    )
    request = Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urlopen(request, timeout=30) as response:
            digest = json.load(response)["version"].rsplit("/", 1)[-1]
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Invalid registry digest")
    return digest


def smoke_test(image: str) -> None:
    base = ["docker", "run", "--rm", "--init", "--network", "none"]
    subprocess.run([*base, image, "worker", "--plan"], check=True)
    with Path("tests/container_smoke.py").open("rb") as smoke:
        subprocess.run([*base, "-i", "--entrypoint", "python", image, "-"], stdin=smoke, check=True)


def publish(image: str, tag: str, sha: str, token: str) -> str:
    if not re.fullmatch(
        r"[a-z]+-[a-z]+[0-9]+-docker\.pkg\.dev/[a-z][a-z0-9-]{4,28}[a-z0-9]/scin-prod/app", image
    ):
        raise ValueError("Expected the Suscine Artifact Registry image path")
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("Invalid release tag or commit")
    if not token:
        raise ValueError("Missing deployer access token")

    digest = registry_digest(image, tag, token)
    tagged = f"{image}:{tag}"
    if digest is None:
        subprocess.run(
            ["docker", "build", "--label", f"{REVISION}={sha}", "-t", tagged, "."], check=True
        )
        smoke_test(tagged)

    with TemporaryDirectory() as config:
        docker = ["docker", "--config", config]
        host = image.split("/")[0]
        subprocess.run(
            [*docker, "login", "-u", "oauth2accesstoken", "--password-stdin", host],
            input=token,
            text=True,
            check=True,
        )
        if digest is None:
            subprocess.run([*docker, "push", tagged], check=True)
            digest = registry_digest(image, tag, token)
            if digest is None:
                raise RuntimeError("Tag missing after push")
        pinned = f"{image}@{digest}"
        subprocess.run([*docker, "pull", pinned], check=True)

    metadata = json.loads(subprocess.check_output(["docker", "image", "inspect", pinned]))
    if metadata[0]["Config"]["Labels"].get(REVISION) != sha:
        raise RuntimeError("Published image belongs to a different commit")
    smoke_test(pinned)
    return pinned


if __name__ == "__main__":
    pinned = publish(
        os.environ["IMAGE"],
        os.environ["GITHUB_REF_NAME"],
        os.environ["GITHUB_SHA"],
        os.environ.pop("ACCESS_TOKEN"),
    )
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        print(f"image={pinned}", file=output)
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        print(f"Verified release image `{pinned}`", file=summary)
