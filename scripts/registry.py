"""Small fixed-origin GHCR client. No ambient Docker login or credential redirects."""

import base64
import hashlib
import http.client
import json
from urllib.parse import urlsplit

REPO = "FucinaLabs/forgIA"
BRANCH = "develop/0.3.0"
INDEX = "application/vnd.oci.image.index.v1+json"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
ACCEPT = f"{INDEX}, {MANIFEST}, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json"


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def request(host, auth, method, path, statuses, data=None, media=None):
    connection = http.client.HTTPSConnection(host, timeout=90)
    headers = {"User-Agent": "forgia-quality", "Authorization": auth}
    if media:
        headers["Content-Type"] = media
    if "/manifests/" in path:
        headers["Accept"] = ACCEPT
    try:
        connection.request(method, path, data, headers)
        response = connection.getresponse()
        if response.status not in statuses:
            raise RuntimeError(f"{host} {method} failed ({response.status})")
        return response.status, response.headers, response.read()
    finally:
        connection.close()


def current(token, sha):
    _, _, data = request(
        "api.github.com",
        "Bearer " + token,
        "GET",
        f"/repos/{REPO}/git/ref/heads/{BRANCH}",
        [200],
    )
    ref = json.loads(data)
    if ref["ref"] != "refs/heads/" + BRANCH or ref["object"]["sha"] != sha:
        raise RuntimeError("superseded push")


class Registry:
    def __init__(self, image, actor, token, check):
        name = "fucinalabs/" + image
        self.root = "/v2/" + name + "/"
        self.check = check
        auth = base64.b64encode(f"{actor}:{token}".encode()).decode()
        _, _, data = request(
            "ghcr.io",
            "Basic " + auth,
            "GET",
            f"/token?service=ghcr.io&scope=repository:{name}:pull,push",
            [200],
        )
        self.auth = "Bearer " + json.loads(data)["token"]

    def call(self, method, path, statuses, data=None, media=None):
        if method in ("POST", "PUT"):
            self.check()
        return request(
            "ghcr.io", self.auth, method, self.root + path, statuses, data, media
        )

    def read(self, ref):
        status, headers, data = self.call("GET", "manifests/" + ref, [200, 404])
        if status == 404:
            return None
        if headers["Docker-Content-Digest"] != digest(data):
            raise RuntimeError("manifest digest mismatch")
        return data

    def blob(self, content):
        key = digest(content)
        path = "blobs/" + key
        if self.call("HEAD", path, [200, 404])[0] == 404:
            _, headers, _ = self.call("POST", "blobs/uploads/", [202], b"")
            loc = urlsplit(headers["Location"])
            if (
                (loc.scheme, loc.netloc) not in [("https", "ghcr.io"), ("", "")]
                or not loc.path.startswith(self.root + "blobs/uploads/")
                or ".." in loc.path
                or loc.fragment
            ):
                raise RuntimeError("unexpected upload location")
            dest = loc.path.removeprefix(self.root) + "?"
            if loc.query:
                dest += loc.query + "&"
            self.call(
                "PUT",
                dest + "digest=" + key,
                [201],
                content,
                "application/octet-stream",
            )
        _, headers, _ = self.call("HEAD", path, [200])
        if headers["Docker-Content-Digest"] != key or int(
            headers["Content-Length"]
        ) != len(content):
            raise RuntimeError("uploaded blob mismatch")

    def put(self, ref, content, media):
        _, headers, _ = self.call("PUT", "manifests/" + ref, [201], content, media)
        if (
            headers["Docker-Content-Digest"] != digest(content)
            or self.read(ref) != content
        ):
            raise RuntimeError("publication not confirmed")
