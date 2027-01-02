"""Destructive cases confined to randomly named projects created by compose.py."""

import hashlib
import json
import secrets
import subprocess
from concurrent.futures import ThreadPoolExecutor

from postgres import IMAGE, docker, inspect, sql
from storage import identity, require, volume


def fixture(project, slots, command, *, writable=False, destination=None):
    mounts = []
    for name in sorted(slots):
        for prefix, root, rw in [
            (project, "/src/", writable),
            (destination, "/dst/", True),
        ]:
            if not prefix:
                continue
            physical = prefix + "_" + name
            obj = inspect(physical)
            require(
                prefix.startswith("pyewittest")
                and obj["Driver"] == "local"
                and not obj["Options"]
                and obj["Labels"]["com.docker.compose.project"] == prefix
                and obj["Labels"]["com.docker.compose.volume"] == name,
                "foreign volume",
            )
            mounts.extend(
                [
                    "--mount",
                    f"type=volume,source={physical},target={root}{name},volume-nocopy"
                    + ("" if rw else ",readonly"),
                ]
            )
    return docker(
        "run",
        "--rm",
        "--network",
        "none",
        "--read-only",
        "--entrypoint",
        "sh",
        *mounts,
        IMAGE,
        "-ec",
        "cd /src; " + command,
    )


def fingerprint(project, slots):
    return fixture(
        project,
        slots,
        "(find . -mindepth 1 -printf '%p %y %U %G %m %n %T@\\n' | sort; find . -type f -exec sha256sum {} + | sort) | sha256sum",
    )


def rejected(compose, project, slots, **kw):
    before = fingerprint(project, slots)
    result = compose("up", "--pull", "never", "-d", check=False, **kw)
    require(
        result.returncode and not compose("ps", "-q").stdout.strip(),
        "storage failure started services",
    )
    logs = compose("logs").stdout
    require(
        "incomplete or incompatible storage" in logs,
        "check did not reject",
    )
    require(fingerprint(project, slots) == before, "rejection mutated storage")
    compose("down")
    return logs


def external_faults(compose, project, slots, values, db):
    compose("create", "--pull", "never")
    sql(
        db,
        "CREATE TABLE public.foreign_table(i int); INSERT INTO public.foreign_table VALUES(8)",
    )
    for changes in ({"PYEWIT_DB_ADDRESS": "127.0.0.1:1"}, {}):
        rejected(compose, project, slots, env_file=False, settings=values | changes)
        require(
            sql(
                db,
                "SELECT i FROM public.foreign_table WHERE to_regnamespace('pyewit') IS NULL",
            )
            == "8",
            "external bootstrap on occupied DB",
        )
    sql(db, "DROP TABLE public.foreign_table")


def maintenance(compose, role, *args, **kw):
    return compose(
        "run", "--pull", "never", "--rm", "--no-deps", role + "-init", *args, **kw
    )


def marker_faults(compose, project, slots, package):
    """Corrupt only Instance, including both copies of a Gateway identity."""
    targets = {
        "platform": [["platformadmin"]],
        "gateway": [["gatewaydata", "gatewayadmin"]],
        "runner": [["runnerdata"], ["sandboxmanagerdata"]],
    }
    for roots in targets[package]:
        if package == "platform":
            compose("stop", "platform")
            db = compose("ps", "-q", "postgres").stdout.strip()
            original = identity(project, db)
        else:
            compose("down")
        first = fixture(
            project,
            roots,
            f"""sed -n 's/.*"Instance":"\\([0-9a-f]\\).*/\\1/p' {roots[0]}/identity""",
        )
        require(len(first) == 1 and first in "0123456789abcdef", "invalid original ID")

        def replace(roots, old, new):
            fixture(
                project,
                roots,
                f"""for f in */identity; do
                    grep -q '"Instance":"{old}' "$f"
                    edited=$(sed 's/"Instance":"{old}/"Instance":"{new}/' "$f")
                    printf '%s' "$edited" > "$f"
                done""",
                writable=True,
            )

        replace(roots, first, "z")
        if package in ("gateway", "platform"):
            static = set(slots) - {"cluster"}
            before = fingerprint(project, static)
            result = maintenance(compose, package, "rotate", "1", check=False)
            require(
                result.returncode == 2 and fingerprint(project, static) == before,
                "rotation accepted invalid ID or changed role storage",
            )
            if package == "platform":
                require(identity(project, db) == original, "SQL or key changed")
                compose("down")
        rejected(compose, project, slots)
        replace(roots, "z", first)
    compose("up", "--pull", "never", "-d")
    print(package, "marker rejection OK", flush=True)


def gateway_faults(compose, project, slots, values):
    # Pre-create only empty volumes with the correct Compose ownership.
    compose("create", "--pull", "never")
    compose("down")
    for damage, repair in [
        ("touch stranger", "unlink stranger"),
        ("chmod 700 .", "chmod 755 ."),
        ("chown 17:18 .", "chown 0:0 ."),
    ]:
        volume(project, "gatewaydata", damage)
        rejected(compose, project, slots)
        volume(project, "gatewaydata", repair)
    compose("up", "--pull", "never", "-d")
    before = fingerprint(project, slots)
    require(
        maintenance(compose, "gateway", "rotate", "1", check=False).returncode == 2,
        "rotation ignored reader",
    )
    require(before == fingerprint(project, slots), "live key changed")
    compose("down")
    with ThreadPoolExecutor(2) as pool:

        def rotate(_):
            return maintenance(
                compose, "gateway", "rotate", "1", check=False
            ).returncode

        require(sorted(pool.map(rotate, range(2))) == [0, 2], "rotation race")
    old = volume(project, "gatewayadmin", "test -s 1.key; sha256sum identity")
    revised = values | {"PYEWIT_GATEWAY_UID": "17521", "PYEWIT_GATEWAY_GID": "17522"}
    logs = rejected(compose, project, slots, env_file=False, settings=revised)
    require(
        all(
            v in logs
            for v in (
                "/check/gatewaydata",
                "17521:17522",
                "gateway-init owner OLD_UID OLD_GID",
            )
        ),
        "missing ownership diagnosis",
    )
    maintenance(
        compose, "gateway", "owner", "10002", "10002", env_file=False, settings=revised
    )
    compose("up", "--pull", "never", "-d", env_file=False, settings=revised)
    compose("down")
    maintenance(compose, "gateway", "owner", "17521", "17522")
    for lost in (["gatewaykeys"], ["gatewaydata"], ["gatewaydata", "gatewaykeys"]):
        for slot in lost:
            volume(
                project,
                slot,
                "mv "
                + ("gateway.key" if slot == "gatewaykeys" else "identity")
                + " offline",
            )
        rejected(compose, project, slots)
        for slot in lost:
            volume(
                project,
                slot,
                "mv offline "
                + ("gateway.key" if slot == "gatewaykeys" else "identity"),
            )
    # Recreate actual empty data and key volumes while retaining history.
    for slot in ("gatewaydata", "gatewaykeys"):
        fixture(project, [slot], "true")
        docker("volume", "rm", project + "_" + slot)
        compose("create", "--pull", "never")
        compose("down")
        rejected(compose, project, slots)
    compose("down", "--volumes")
    compose("up", "--pull", "never", "-d")
    require(
        old != volume(project, "gatewayadmin", "sha256sum identity"),
        "total loss did not install anew",
    )
    compose("down", "--volumes")
    print("gateway loss and maintenance OK", flush=True)


def membership(project):
    raw = volume(
        project,
        "membership",
        "test $(stat -c %u:%g:%a .) = 0:0:700; test $(stat -c %u:%g:%a manifest) = 0:0:400; cat manifest",
    )
    record = json.loads(raw)
    require(
        set(record) == {"Installation", "Roles", "SQL"} and raw == encode(record),
        "manifest format",
    )
    return raw


def encode(record):
    def canonical():
        return json.dumps(record, separators=(",", ":"), sort_keys=True)

    record["Installation"] = ""
    record["Installation"] = hashlib.sha256(canonical().encode()).hexdigest()
    return canonical()


def sql_mismatch(compose, project, slots, external, original):
    # Keep every physical role and the SQL key proof valid. Alter only the
    # expected database UUID and recompute the installation ID independently.
    compose("down")
    raw = membership(project)
    doc = json.loads(raw)
    require(doc["SQL"] == original[0].split("|")[0], "wrong manifest SQL")
    doc["SQL"] = ("0" if doc["SQL"][0] != "0" else "1") + doc["SQL"][1:]

    def replace(data):
        require("'" not in data, "unsafe fixture")
        volume(project, "membership", f"printf %s '{data}' > manifest")

    replace(encode(doc))
    static = set(slots) - {"cluster"}
    before = fingerprint(project, static)
    failed = compose("up", "--pull", "never", "-d", check=False)
    require(
        failed.returncode
        and "SQL installation mismatch" in compose("logs", "platform-init").stdout,
        "wrong SQL acceptance or cause",
    )
    for name in ("platform", "pyewit-migrator"):
        state = inspect(compose("ps", "-aq", name).stdout.strip())["State"]
        require(state["Status"] == "created", "SQL mismatch started a client")
    db = external or compose("ps", "-q", "postgres").stdout.strip()
    require(
        identity(project, db) == original and fingerprint(project, static) == before,
        "SQL mismatch changed storage",
    )
    compose("down")
    replace(raw)
    print("external" if external else "local", "SQL mismatch OK", flush=True)


def manifest_faults(compose, project, slots):
    compose("down")
    saved = membership(project)
    for damage, repair in (
        ("mv manifest manifest.new", "mv manifest.new manifest"),
        ("chmod 644 manifest", "chmod 400 manifest"),
        ("printf '{' >manifest", f"printf %s '{saved}' >manifest"),
        (
            "unlink manifest; chmod 755 .",
            f"chmod 700 .; printf %s '{saved}' >manifest; chmod 400 manifest",
        ),
    ):
        volume(project, "membership", damage)
        require(
            "installation membership mismatch" in rejected(compose, project, slots),
            "manifest failure cause",
        )
        volume(project, "membership", repair)
    require(membership(project) == saved, "manifest not restored")
    print("manifest damage OK", flush=True)


def recovery(compose, project, slots, base, env):
    # Snapshot all volumes of a cleanly stopped full installation. Transfer key
    # material separately. Re-associate the copies offline, never the originals.
    other = "pyewittest" + secrets.token_hex(7)
    cmd = [other if a == project else a for a in base]

    def target(*args, check=True):
        return subprocess.run(
            cmd + ["--env-file", "/dev/null", *args],
            env=env | {"PYEWIT_PROXY_NETWORK": other + "-proxy"},
            capture_output=True,
            check=check,
            text=True,
            timeout=140,
        )

    db = compose("ps", "-q", "postgres").stdout.strip()
    before = identity(project, db)
    binding = membership(project)
    compose("stop", "platform", "gateway")
    for role in ("platform", "gateway"):
        maintenance(compose, role, "rotate", "1")
        require(
            maintenance(compose, role, "rotate", "1", check=False).returncode == 2,
            "obsolete version accepted",
        )
    require(membership(project) == binding, "rotation changed membership")
    after = identity(project, db)
    require(
        before[0].split("|")[0] == after[0].split("|")[0]
        and "|2|" in after[0]
        and before[1] != after[1],
        "rewrap failed",
    )
    compose("down")
    source = fingerprint(project, slots)
    try:
        target("create", "--pull", "never")
        sensitive = {k for k in slots if k.endswith(("keys", "admin", "auth"))}
        for group in (set(slots) - sensitive, sensitive):
            fixture(
                project,
                group,
                'for d in *; do test -z "$(ls -A /dst/$d)"; cp -a "$d/." "/dst/$d/"; done',
                destination=other,
            )
        require(fingerprint(other, slots) == source, "incomplete copy")
        failed = target("up", "--pull", "never", "-d", check=False)
        require(
            failed.returncode and fingerprint(other, slots) == source,
            "implicit adoption",
        )
        fixture(
            other,
            slots,
            f"""for f in */identity cluster/cluster/pyewit-storage; do
            grep -q {project} "$f"
            content=$(sed 's/{project}/{other}/' "$f")
            printf '%s' "$content" > "$f"
        done
        printf '\\n' >>cluster/cluster/pyewit-storage""",
            writable=True,
        )
        volume(other, "platformkeys", "mv platform.key saved")
        target("down")
        rejected(target, other, slots)
        volume(other, "platformkeys", "mv saved platform.key")
        target("up", "--pull", "never", "-d", "--wait", "--wait-timeout", "120")
        restored = target("ps", "-q", "postgres").stdout.strip()
        require(
            membership(other) == binding
            and identity(other, restored) == after
            and sql(
                restored,
                "SELECT count(*) FROM pyewit.organizations WHERE state='ready'",
            )
            == "2",
            "database restore mismatch",
        )
        for role in ("gateway", "runner", "sandboxmanager"):
            require(volume(other, role + "data", "cat marker") == role, "lost marker")
        for slot in sensitive:
            require(
                volume(
                    other,
                    slot,
                    "sha256sum *.key"
                    if not slot.endswith("auth")
                    else "sha256sum password",
                )
                == volume(
                    project,
                    slot,
                    "sha256sum *.key"
                    if not slot.endswith("auth")
                    else "sha256sum password",
                ),
                "sensitive copy changed",
            )
        require(fingerprint(project, slots) == source, "backup modified")
        print("full cold restore OK", flush=True)
    finally:
        target("down", "--volumes")
