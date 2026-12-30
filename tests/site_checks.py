"""Verify the live Platform bundle and keep only filtered evidence before teardown."""

import hashlib
import io
import json
import re
import subprocess
import tarfile
from pathlib import Path

from process import DENIED, check_site, path_key, web_files
from storage import require


def inventory(container, report):
    # The scratch image has no shell. Read only the public tree, never mounts or env.
    files = web_files()
    paths = {str(file): path_key(url) for url, file in files.items()}
    for file in files.values():
        for parent in file.parents:
            if parent != Path("."):
                paths[str(parent)] = (
                    str(parent)
                    if str(parent)
                    in ("web", "web/dist", "web/dist/assets", "web/dist/brand")
                    else path_key(str(parent))
                )

    raw = subprocess.check_output(
        ["docker", "cp", container + ":/web", "-"], stderr=subprocess.PIPE, timeout=30
    )
    entries = report["entries"]
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for entry in archive:
            require(entry.name in paths, "unexpected web entry")
            name = paths[entry.name]
            require(name not in entries, "duplicate web entry")
            info = entries[name] = {
                "uid": entry.uid,
                "gid": entry.gid,
                "mode": oct(entry.mode),
                "source_mode": oct(Path(entry.name).stat().st_mode & 0o7777),
            }
            if entry.isfile():
                info["source_sha256"] = hashlib.sha256(
                    Path(entry.name).read_bytes()
                ).hexdigest()
                info["sha256"] = hashlib.sha256(
                    archive.extractfile(entry).read()
                ).hexdigest()
            else:
                require(entry.isdir(), "unexpected web entry type")
    require(entries.keys() == set(paths.values()), "incomplete web tree")


def verify_bundle(report, expected):
    for name, info in report["entries"].items():
        require(info["uid"] == info["gid"] == 0, "web ownership")
        if name in expected:
            require(
                info["mode"] == "0o444"
                and info["sha256"] == info["source_sha256"] == expected[name]["sha256"],
                "web file",
            )
        else:
            modes = ("0o755", "0o555") if name in ("web", "web/dist") else ("0o555",)
            require(info["mode"] in modes and "sha256" not in info, "web directory")
    require(
        expected.keys() | {"web", "web/dist"} <= report["entries"].keys(),
        "missing web entry",
    )
    denied = {path_key(path): {"status": 404} for path in DENIED}
    require(report["http"] == expected | denied, "incomplete web responses")


def expected_files():
    return {
        path_key(url): {
            "status": 200,
            "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
        }
        for url, file in web_files().items()
    }


def check_platform(package, phase, platform, migrator):
    report = {"stage": "identity", "entries": {}, "http": {}}
    try:
        user = platform["Config"]["User"]
        image = platform["Image"]
        require(re.fullmatch("sha256:[0-9a-f]{64}", image), "invalid image ID")
        report["image"] = image
        require(user == "65532:65532" and migrator["Image"] == image, "image or user")
        report["user"] = user
        report["stage"] = "inventory"
        inventory(platform["Id"], report)
        # Re-read the current container's address even if the alias did not change.
        address = next(iter(platform["NetworkSettings"]["Networks"].values()))[
            "IPAddress"
        ]
        report["stage"] = "http"
        check_site(address, 8080, results=report["http"])
        report["stage"] = "contents"
        verify_bundle(report, expected_files())
        report["stage"] = "complete"
    finally:
        destination = Path("reports", f"site-{package}-{phase}.json")
        destination.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


def verify_sites(directory, candidate):
    expected = expected_files()
    for package in ("full", "platform", "platform-external-db"):
        for phase in ("first", "final"):
            report = json.loads(
                (directory / f"site-{package}-{phase}.json").read_bytes()
            )
            require(
                report["stage"] == "complete"
                and report["user"] == "65532:65532"
                and (report["image"] == candidate) == (phase == "final"),
                "unverified Platform site",
            )
            verify_bundle(report, expected)
