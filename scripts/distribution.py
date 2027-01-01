"""Carry the four tested native images into one guarded multi-platform promotion."""

import gzip
import http.client
import io
import json
import os
import platform
import re
import subprocess
import sys
import tarfile
from pathlib import Path

from scripts.registry import BRANCH, INDEX, MANIFEST, REPO, Registry, current, digest

IMAGES = ("pyewit-gateway", "pyewit-runner", "pyewit-sandbox-manager", "pyewit")
ARCHES = ("amd64", "arm64")
OCI = "application/vnd.oci.image."


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def descriptor(data, media):
    return {"digest": digest(data), "mediaType": media, "size": len(data)}


def annotations(sha, image):
    return {
        "org.opencontainers.image." + k: v
        for k, v in {
            "source": "https://github.com/" + REPO,
            "revision": sha,
            "version": "0.3.0-dev." + sha,
            "title": image,
        }.items()
    }


def blobpath(value):
    require(re.fullmatch("sha256:[0-9a-f]{64}", value), "bad digest")
    return "blobs/sha256/" + value[7:]


def native(
    archive,
    sha,
    arch,
    image,
    *,
    version="0.3.0",
    target=None,
    evidence=None,
    epoch=None,
):
    """Check both Docker's load instructions and the exact OCI bytes to promote."""
    with tarfile.open(archive, "r:") as saved:
        names = saved.getnames()
        require(len(names) == len(set(names)), "duplicate archive entry")

        def read(name):
            item = saved.getmember(name)
            require(
                item.isfile() and item.size < 128 * 1024 * 1024,
                "unexpected archive entry",
            )
            return saved.extractfile(item).read()

        def blob(desc, media):
            raw = read(blobpath(desc["digest"]))
            require(
                descriptor(raw, media).items() <= desc.items(), "invalid descriptor"
            )
            require(not ({"urls", "data"} & desc.keys()), "unexpected blob source")
            return raw

        (row,) = json.loads(read("manifest.json"))
        (tag,) = row["RepoTags"]
        require(tag.endswith("/" + image + ":" + version), "wrong image")
        (ref,) = json.loads(read("index.json"))["manifests"]
        if target is not None:
            require(
                tag in (target, "docker.io/" + target)
                and ref["annotations"]["io.containerd.image.name"] == tag,
                "unexpected load target",
            )
        data = blob(ref, MANIFEST)
        manifest = json.loads(data)
        require(
            set(manifest) == {"schemaVersion", "mediaType", "config", "layers"}
            and manifest["schemaVersion"] == 2
            and manifest["mediaType"] == MANIFEST,
            "wrong manifest",
        )
        raw = blob(manifest["config"], OCI + "config.v1+json")
        require(row["Config"] == blobpath(digest(raw)), "unverified config")
        config = json.loads(raw)
        cfg = config["config"]
        if evidence is not None:
            evidence.update(
                manifest=digest(data),
                config=digest(raw),
                runtime=digest(encode(cfg)),
                history=[digest(encode(item)) for item in config["history"]],
                diff_ids=[],
                timestamps=[],
            )
        require(
            config["os"] == "linux"
            and config["architecture"] == arch
            and arch in ARCHES,
            "wrong platform",
        )
        require(
            cfg["User"] == "65532:65532"
            and cfg["Entrypoint"] == ["/pyewit"]
            and cfg["Cmd"] == ["serve"],
            "wrong runtime",
        )
        require(cfg["Labels"] == annotations(sha, image), "wrong image metadata")
        contents = [raw]
        for path, diff, desc in zip(
            row["Layers"], config["rootfs"]["diff_ids"], manifest["layers"], strict=True
        ):
            require(path == blobpath(desc["digest"]), "wrong layer path")
            compressed = blob(desc, OCI + "layer.v1.tar+gzip")
            limit = 128 * 1024 * 1024
            with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
                layer = stream.read(limit)
            require(len(layer) < limit, "oversized layer")
            actual = digest(layer)
            if evidence is not None:
                evidence["diff_ids"].append(actual)
            require(actual == diff, "layer changed")
            if epoch is not None:
                with tarfile.open(fileobj=io.BytesIO(layer), mode="r:") as entries:
                    times = [entry.mtime for entry in entries]
                if evidence is not None:
                    evidence["timestamps"].append(digest(encode(times)))
                require(times and max(times) <= epoch, "layer timestamp after commit")
            contents.append(compressed)
        require(len(contents) > 1, "missing layers")
        return data, contents


def verify_id(image_id, data, blobs):
    # Classic Docker identifies the config, containerd the single-image manifest.
    require(image_id in (digest(data), digest(blobs[0])), "unexpected image ID")


def bundle(folder, sha):
    result = {}
    for image in IMAGES:
        platforms = []
        variants = []
        for arch in ARCHES:
            root = folder / arch
            archive = root / (image + ".tar")
            record = json.loads((root / (image + ".json")).read_text())
            require(
                record["archive"] == digest(archive.read_bytes()), "archive changed"
            )
            data, blobs = native(archive, sha, arch, image)
            verify_id(record["id"], data, blobs)
            require(record["manifest"] == digest(data), "untested manifest")
            platforms.append(
                descriptor(data, MANIFEST)
                | {"platform": {"os": "linux", "architecture": arch}}
            )
            variants.append((data, blobs))
        index = encode(
            {
                "schemaVersion": 2,
                "mediaType": INDEX,
                "manifests": platforms,
                "annotations": annotations(sha, image),
            }
        )
        result[image] = (index, variants)
    return result


def snapshot():
    return {
        image: subprocess.check_output(
            [
                "docker",
                "image",
                "inspect",
                "--format",
                "{{.Id}}",
                os.environ["PYEWIT_IMAGE_PREFIX"] + "/" + image + ":0.3.0",
            ],
            text=True,
        ).strip()
        for image in IMAGES
    }


def native_arch():
    arch = {"x86_64": "amd64", "aarch64": "arm64"}[platform.machine()]
    require(
        platform.system() == "Linux" and arch == os.environ.get("NATIVE_ARCH", arch),
        "unexpected runner",
    )
    return arch


def tested_images(sha):
    reports = Path("reports")
    before = json.loads((reports / "tested-ids.json").read_text())
    first, second = [
        json.loads((reports / f"images-{n}.json").read_text()) for n in (1, 2)
    ]
    require(
        first == second
        and first["revision"] == sha
        and first["stage"] == "complete"
        and set(first["images"]) == set(IMAGES)
        and {k: v["id"] for k, v in first["images"].items()} == before,
        "unverified rebuild",
    )
    return first["images"]


def checked_images(sha):
    images = tested_images(sha)
    require(
        snapshot() == {k: v["id"] for k, v in images.items()},
        "image changed during preflight",
    )
    return images


def pack(folder, sha):
    arch = native_arch()
    tested = checked_images(sha)
    for image in IMAGES:
        record = tested[image]
        archive = folder / (image + ".tar")
        data, blobs = native(archive, sha, arch, image)
        verify_id(record["id"], data, blobs)
        require(record["manifest"] == digest(data), "untested manifest")
        (folder / (image + ".json")).write_bytes(
            encode(
                {
                    "id": record["id"],
                    "archive": digest(archive.read_bytes()),
                    "manifest": digest(data),
                }
            )
        )
        print("verified", sha, image, arch, record["id"], digest(data))


def promote(images, sha, clients, check):
    tag = "0.3.0-dev." + sha
    require(
        tuple(images) == IMAGES and all(len(v) == 2 for _, v in images.values()),
        "missing image",
    )
    check()
    for name, (index, _) in images.items():
        require(clients[name].read(tag) in (None, index), "immutable tag conflict")
    for name, (index, variants) in images.items():
        client = clients[name]
        for data, blobs in variants:
            for blob in blobs:
                client.blob(blob)
            if client.read(digest(data)) != data:
                client.put(digest(data), data, MANIFEST)
        existing = client.read(tag)
        if existing is None:
            client.put(tag, index, INDEX)
        else:
            require(existing == index, "immutable tag conflict")
    for name, (index, variants) in images.items():
        client = clients[name]
        require(
            client.read(tag) == index
            and all(client.read(digest(data)) == data for data, _ in variants),
            "incomplete set",
        )
        print(
            tag,
            name,
            digest(index),
            *(
                arch + "=" + digest(data)
                for arch, (data, _) in zip(ARCHES, variants, strict=True)
            ),
        )
    check()
    for name, (index, _) in images.items():
        client = clients[name]
        if client.read("develop") != index:
            check()
            client.put("develop", index, INDEX)
    require(
        all(
            clients[name].read("develop") == index
            for name, (index, _) in images.items()
        ),
        "incomplete promotion",
    )
    check()
    print("develop verified", sha)


def trusted(env, event, sha):
    return (
        env["GITHUB_EVENT_NAME"] == "push"
        and env["GITHUB_REPOSITORY"] == REPO
        and env["GITHUB_REF"] == "refs/heads/" + BRANCH
        and event["repository"]["fork"] is False
        and event["repository"]["full_name"] == REPO
        and event["deleted"] is False
        and sha == event["after"] == env["GITHUB_SHA"]
        and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", sha) is not None
    )


def main():
    mode, directory = sys.argv[1:]
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    folder = Path(directory)
    if mode == "check":
        require(folder == Path("reports"), "unexpected reports directory")
        checked_images(sha)
        return
    if mode == "pack":
        pack(folder, sha)
        return
    env = os.environ
    require(
        mode == "publish"
        and trusted(env, json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text()), sha),
        "unauthorized event",
    )
    images = bundle(folder, sha)
    token = env["GITHUB_TOKEN"]

    def check():
        current(token, sha)

    check()
    clients = {
        name: Registry(name, env["GITHUB_ACTOR"], token, check) for name in IMAGES
    }
    promote(images, sha, clients, check)


if __name__ == "__main__":
    try:
        main()
    except (
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        OSError,
        http.client.HTTPException,
        tarfile.TarError,
        subprocess.SubprocessError,
    ) as exc:
        # Never log registry responses, upload URLs, environment or credentials.
        sys.exit(
            "Distribution stopped ("
            + (str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__)
            + "). Verify the entire set before use."
        )
