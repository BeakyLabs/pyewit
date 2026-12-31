"""Small fixed-origin GHCR client. No ambient Docker login or credential redirects."""

import base64
import hashlib
import http.client
import json
import re
from urllib.parse import unquote, urlsplit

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
    if "/manifests/" in path.partition("?")[0]:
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


def field(headers, name, category, *, optional=False):
    # HTTPMessage permits repeated fields. Never silently choose the first.
    values = [value for k, value in headers.items() if k.lower() == name.lower()]
    if not values and optional:
        return None
    if len(values) > 1:
        raise RuntimeError(category + " multiple")
    if not values or not values[0]:
        raise RuntimeError(category + " missing")
    return values[0]


def location(headers, base, category):
    value = field(headers, "Location", category)
    # Reject ambiguous input before urlsplit can strip controls or parse an authority.
    if "#" in value:
        raise RuntimeError(category + " fragment")
    if re.search(r"[^a-zA-Z0-9._~:/?@!$&'()*+,;=%-]|%(?![0-9a-fA-F]{2})", value):
        raise RuntimeError(category + " syntax")
    try:
        parts = urlsplit(value)
    except ValueError:
        raise RuntimeError(category + " syntax") from None
    if parts.scheme and parts.scheme != "https":
        raise RuntimeError(category + " scheme")
    if parts.scheme:
        if parts.username is not None:
            raise RuntimeError(category + " authority userinfo")
        if parts.hostname != "ghcr.io":
            raise RuntimeError(category + " authority host")
        if parts.netloc.lower() not in ("ghcr.io", "ghcr.io:443"):
            raise RuntimeError(category + " authority port")
        if not parts.path:
            raise RuntimeError(category + " path")
    elif value.startswith("//"):
        raise RuntimeError(category + " authority ambiguous")

    # Resolve relative to the request, without rewriting escapes or empty segments.
    path = parts.path
    if not path:
        path = base
    elif not path.startswith("/"):
        path = base[: base.rindex("/") + 1] + path.removeprefix("./")
    decoded = unquote(path)
    if (
        decoded.startswith("//")
        or "\\" in decoded
        or re.search(r"[\x00-\x1f\x7f]", decoded)
        or any(segment in (".", "..") for segment in decoded.split("/"))
    ):
        raise RuntimeError(category + " path")
    return path, parts.query


def upload_target(headers, start, key):
    path, query = location(headers, start, "upload location")
    # An opaque upload route need not be under the initiating repository path.
    # Do not let a session select a manifest write or a second digest.
    decoded = unquote(path)
    if "/manifests/" in decoded or decoded == "/token":
        raise RuntimeError("upload location path")
    # A canonical OCI upload explicitly naming another repository is out of scope.
    if re.match(r"^/v2/.+/blobs/uploads/", decoded) and not decoded.startswith(start):
        raise RuntimeError("upload location repository")
    for item in re.split("[&;]", query):
        if unquote(item.partition("=")[0]).lower() == "digest":
            raise RuntimeError("upload location digest conflict")
    return path + "?" + (query + "&" if query else "") + "digest=" + key


def verify_blob(headers, key, size):
    if field(headers, "Docker-Content-Digest", "blob digest") != key:
        raise RuntimeError("blob digest mismatch")
    if field(headers, "Content-Length", "blob length") != str(size):
        raise RuntimeError("blob length mismatch")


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
        return request("ghcr.io", self.auth, method, path, statuses, data, media)

    def read(self, ref):
        status, headers, data = self.call(
            "GET", self.root + "manifests/" + ref, [200, 404]
        )
        if status == 404:
            return None
        if headers["Docker-Content-Digest"] != digest(data):
            raise RuntimeError("manifest digest mismatch")
        return data

    def _upload(self, content, key):
        start = self.root + "blobs/uploads/"
        _, headers, _ = self.call("POST", start, [202], b"")
        target = upload_target(headers, start, key)
        _, headers, _ = self.call(
            "PUT", target, [201], content, "application/octet-stream"
        )
        # Never follow the returned download URL. Confirm at the known blob address.
        receipt, _ = location(headers, target.partition("?")[0], "blob location")
        address = unquote(receipt)
        if (
            re.fullmatch(r"/v2/.+/blobs/sha256:[0-9a-f]{64}", address)
            and address != self.root + "blobs/" + key
        ):
            raise RuntimeError("blob location digest mismatch")
        claimed = field(headers, "Docker-Content-Digest", "blob digest", optional=True)
        if claimed is not None and claimed != key:
            raise RuntimeError("blob digest mismatch")

    def blob(self, content):
        key = digest(content)
        path = self.root + "blobs/" + key
        status, headers, _ = self.call("HEAD", path, [200, 404])
        if status == 404:
            self._upload(content, key)
        else:
            verify_blob(headers, key, len(content))
        _, headers, _ = self.call("HEAD", path, [200])
        verify_blob(headers, key, len(content))

    def put(self, ref, content, media):
        _, headers, _ = self.call(
            "PUT", self.root + "manifests/" + ref, [201], content, media
        )
        if (
            headers["Docker-Content-Digest"] != digest(content)
            or self.read(ref) != content
        ):
            raise RuntimeError("publication not confirmed")
