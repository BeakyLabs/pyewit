"""Detect retired names in the source tree and assembled product."""

import hashlib
import re
import subprocess
import sys
from pathlib import Path

# Character classes let this check cover its own implementation.
OLD = re.compile(rb"forg[i]a|fucin[a]", re.IGNORECASE)
FIXTURE = Path("internal/platform/testdata/preview")
MANIFEST = Path("tests/preview.sha256")
MANIFEST_HASH = "9175891a026c61e399050f94b2b9931ff721556bf4fbcfeee4a5e9acb089b0c0"


def compact(data):
    # Split HTML words, interpolation boundaries and concatenation.
    plain = re.sub(rb"</?[a-zA-Z][^<>]{0,512}>", b"", data)
    return re.sub(rb"""[\s._'"{}$+\x60/-]+""", b"", plain)


def check(name, data):
    raw = name.encode()
    if OLD.search(raw) or OLD.search(compact(raw)):
        raise ValueError(f"retired path: {name}")
    if OLD.search(data) or OLD.search(compact(data)):
        raise ValueError(f"retired identity in {name}")


def git(*args):
    # Keep the caller's index, including the temporary one used by a partial commit.
    return subprocess.check_output(["git", "--no-replace-objects", *args])


def tracked(revision=None):
    records = (
        git("ls-tree", "-rz", revision)
        if revision
        else git("ls-files", "--stage", "-z")
    )
    fixtures = {}
    manifest = None
    for record in records.split(b"\0"):
        if not record:
            continue
        meta, raw = record.split(b"\t", 1)
        mode, second, third = meta.split()
        kind, oid = (second, third) if revision else (third, second)
        if mode not in (b"100644", b"100755") or kind != (
            b"blob" if revision else b"0"
        ):
            raise ValueError("unexpected source entry")
        name = raw.decode()
        path = Path(name)
        data = git("cat-file", "blob", oid)
        check(name, data)
        if not revision:
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"unexpected source file: {path}")
            working = path.read_bytes()
            if working != data:
                check(name, working)
                if path == MANIFEST or path.parent == FIXTURE:
                    raise ValueError("unstaged migration fixture")
        if path == MANIFEST:
            manifest = data
        if path.parent == FIXTURE:
            fixtures[path.name] = hashlib.sha256(data).hexdigest()
    if manifest is None or hashlib.sha256(manifest).hexdigest() != MANIFEST_HASH:
        raise ValueError("unexpected migration manifest")
    expected = {
        name: digest
        for digest, name in (line.split() for line in manifest.decode().splitlines())
    }
    if fixtures != expected:
        raise ValueError("missing or changed migration fixture")


def generated():
    for role in ("platform", "gateway", "runner", "sandboxmanager"):
        path = Path("bin", role)
        check(str(path), path.read_bytes())
    for file in Path("web/dist").rglob("*"):
        if file.is_symlink():
            raise ValueError("unexpected product link")
        if file.is_dir():
            check(str(file), b"")
        if file.is_file():
            check(str(file), file.read_bytes())
    if b"<title>Pyewit</title>" not in Path("web/dist/index.html").read_bytes():
        raise ValueError("unexpected page title")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        generated()
    elif sys.argv[1:] == ["--index"]:
        tracked()
    elif len(sys.argv) == 3 and sys.argv[1] == "--commit":
        tracked(
            git("rev-parse", "--verify", "--end-of-options", sys.argv[2] + "^{commit}")
            .strip()
            .decode()
        )
    else:
        raise SystemExit(2)
