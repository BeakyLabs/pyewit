"""Carry the four tested native images into one guarded multi-platform promotion."""

import gzip
import http.client
import json
import os
import platform
import re
import subprocess
import sys
import tarfile
from pathlib import Path

from scripts.registry import BRANCH, INDEX, MANIFEST, REPO, Registry, current, digest

IMAGES = ("forgia-gateway", "forgia-runner", "forgia-sandbox-manager", "forgia")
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


def native(archive, sha, arch, image, image_id):
    # Never extract an artifact to the filesystem or execute imported code.
    with tarfile.open(archive, "r:") as saved:

        def read(name):
            item = saved.getmember(name)
            require(
                item.isfile() and item.size < 128 * 1024 * 1024,
                "unexpected archive entry",
            )
            return saved.extractfile(item).read()

        (row,) = json.loads(read("manifest.json"))
        (tag,) = row["RepoTags"]
        require(tag.endswith("/" + image + ":0.3.0"), "wrong image")
        raw = read(row["Config"])
        config = json.loads(raw)
        cfg = config["config"]
        require(
            config["os"] == "linux"
            and config["architecture"] == arch
            and arch in ARCHES,
            "wrong platform",
        )
        require(
            cfg["User"] == "65532:65532"
            and cfg["Entrypoint"] == ["/forgia"]
            and cfg["Cmd"] == ["serve"],
            "wrong runtime",
        )
        require(cfg["Labels"] == annotations(sha, image), "wrong image metadata")
        # Classic Docker reports the config ID, containerd the manifest ID.
        if digest(raw) != image_id:
            manifest = read("blobs/sha256/" + image_id.split(":")[1])
            require(
                digest(manifest) == image_id
                and json.loads(manifest)["config"]["digest"] == digest(raw),
                "unverified config",
            )
        contents = [raw]
        layers = []
        for path, diff in zip(row["Layers"], config["rootfs"]["diff_ids"], strict=True):
            layer = read(path)
            if layer.startswith(b"\x1f\x8b"):
                layer = gzip.decompress(layer)
            require(digest(layer) == diff, "layer changed")
            blob = gzip.compress(layer, compresslevel=6, mtime=0)
            layers.append(descriptor(blob, OCI + "layer.v1.tar+gzip"))
            contents.append(blob)
        require(layers, "missing layers")
        return encode(
            {
                "schemaVersion": 2,
                "mediaType": MANIFEST,
                "config": descriptor(raw, OCI + "config.v1+json"),
                "layers": layers,
            }
        ), contents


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
            data, blobs = native(archive, sha, arch, image, record["id"])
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
                os.environ["FORGIA_IMAGE_PREFIX"] + "/" + image + ":0.3.0",
            ],
            text=True,
        ).strip()
        for image in IMAGES
    }


def pack(folder, sha):
    arch = {"x86_64": "amd64", "aarch64": "arm64"}[platform.machine()]
    require(
        platform.system() == "Linux" and arch == os.environ.get("NATIVE_ARCH", arch),
        "unexpected runner",
    )
    before = json.loads(Path("reports/tested-ids.json").read_text())
    require(snapshot() == before, "image changed during preflight")
    folder.mkdir(parents=True, exist_ok=False)
    for image in IMAGES:
        tag = os.environ["FORGIA_IMAGE_PREFIX"] + "/" + image + ":0.3.0"
        image_id = before[image]
        archive = folder / (image + ".tar")
        subprocess.run(["docker", "image", "save", "-o", archive, tag], check=True)
        data, _ = native(archive, sha, arch, image, image_id)
        (folder / (image + ".json")).write_bytes(
            encode({"id": image_id, "archive": digest(archive.read_bytes())})
        )
        print("verified", sha, image, arch, image_id, digest(data))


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
    if mode == "snapshot":
        (folder / "tested-ids.json").write_bytes(encode(snapshot()))
        return
    if mode == "compare":
        require(
            snapshot() == json.loads((folder / "tested-ids.json").read_text()),
            "image changed on rebuild",
        )
        print("identical image IDs on uncached rebuild", sha)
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
