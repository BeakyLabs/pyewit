"""Detect retired names in the source tree and assembled product."""

import hashlib
import re
import subprocess
from pathlib import Path

# Character classes let this check cover its own implementation.
OLD = re.compile(rb"forg[i]a|fucin[a]", re.IGNORECASE)
FIXTURE = Path("internal/platform/testdata/preview")
# Pin each original negative migration input as historical evidence.
ARCHIVE = {
    name: digest
    for digest, name in (
        row.split() for row in Path("tests/preview.sha256").read_text().splitlines()
    )
}


def compact(data):
    # Split HTML words, interpolation boundaries and concatenation.
    plain = re.sub(rb"</?[a-zA-Z][^<>]{0,512}>", b"", data)
    return re.sub(rb"""[\s._'"{}$+\x60/-]+""", b"", plain)


def check(name, data):
    if OLD.search(compact(name.encode())):
        raise ValueError(f"retired path: {name}")
    path = Path(name)
    if path.parent == FIXTURE and path.name in ARCHIVE:
        if hashlib.sha256(data).hexdigest() != ARCHIVE[path.name]:
            raise ValueError(f"changed migration fixture: {name}")
        return
    if name == "internal/platform/preview_test.go":
        # Only the negative test maps archived SQL to a disposable database.
        adapter = (
            rb'^\treturn strings\.ReplaceAll\(string\(data\), "forg[i]a", "pyewit"\)$'
        )
        data, matches = re.subn(adapter, b"", data, flags=re.MULTILINE)
        if matches != 1:
            raise ValueError("unexpected historical fixture adapter")
    if OLD.search(data) or (b"\0" not in data and OLD.search(compact(data))):
        raise ValueError(f"retired identity in {name}")


def tracked():
    names = subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0")
    paths = {Path(name) for name in names if name}
    if not {FIXTURE / name for name in ARCHIVE} <= paths:
        raise ValueError("missing migration fixture")
    for path in sorted(paths):
        if path.is_symlink():
            raise ValueError(f"unexpected source link: {path}")
        check(str(path), path.read_bytes())


def generated():
    for role in ("platform", "gateway", "runner", "sandboxmanager"):
        path = Path("bin", role)
        check(str(path), path.read_bytes())
    for file in Path("web/dist").rglob("*"):
        if file.is_file():
            check(str(file), file.read_bytes())
    if b"<title>Pyewit</title>" not in Path("web/dist/index.html").read_bytes():
        raise ValueError("unexpected page title")


if __name__ == "__main__":
    generated()
