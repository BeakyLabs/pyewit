"""Run network checks only against disposable Docker Compose projects."""

import json
import secrets

from postgres import IMAGE, docker
from storage import require

NAME = "PYEWIT_PROXY_NETWORK"
EXTERNAL = "PYEWIT_PROXY_EXTERNAL"


def topology(config, name=None, external=False):
    """Check all six resolved models, including services with implicit defaults."""
    services = config["services"]
    networks = config["networks"]
    web = "platform" in services
    bundled = "postgres" in services
    expected = {"default"}
    if bundled:
        expected.add("database")
        require(networks["database"].get("internal") is True, "non-private database")
    if web:
        expected.add("proxy")
        proxy = networks.get("proxy", {})
        require(
            name
            and proxy.get("name") == name
            and proxy.get("external", False) is external
            and not proxy.get("internal")
            and all(name != networks[k]["name"] for k in expected - {"proxy"}),
            "invalid proxy network",
        )
    require(set(networks) == expected, "unexpected project networks")
    for role, service in services.items():
        if role in (
            "sandboxmanager",
            "storage-check",
            "gateway-init",
            "runner-init",
            "sandboxmanager-init",
        ):
            require(
                service.get("network_mode") == "none"
                and not service.get("networks")
                and not service.get("ports"),
                "manager must use network_mode none",
            )
            continue
        required = {"default"}
        if bundled and role in ("postgres", "pyewit-migrator", "platform-init"):
            required = {"database"}
        if role == "platform":
            required = expected
            proxy_link = service["networks"].get("proxy") or {}
            require(name + "-platform" in proxy_link.get("aliases", []), "proxy alias")
        require(
            not service.get("ports")
            and not service.get("network_mode")
            and set(service["networks"]) == required,
            "unexpected service exposure",
        )


def check_settings(compose, values, resolved):
    name = values.get(NAME)
    topology(resolved, name)
    other = "pyewittest" + secrets.token_hex(7)
    settings = values | {NAME: other, EXTERNAL: "true"}
    alternate = compose("config", "--format", "json", env_file=False, settings=settings)
    topology(json.loads(alternate.stdout), other, True)
    if "platform" not in resolved["services"]:
        return
    for changes, key in [({NAME: ""}, NAME), ({EXTERNAL: "invalid"}, "boolean")]:
        result = compose(
            "config", "-q", env_file=False, settings=values | changes, check=False
        )
        require(result.returncode and key in result.stderr, "unsafe proxy setting")
    missing = {k: v for k, v in settings.items() if k != NAME}
    result = compose("config", "-q", env_file=False, settings=missing, check=False)
    require(result.returncode and NAME in result.stderr, "shared proxy default")


def network(name):
    (detail,) = json.loads(docker("network", "inspect", name))
    require(detail["Name"] == name, "wrong network")
    return detail


def absent(name):
    return name not in docker("network", "ls", "--format", "{{.Name}}").splitlines()


def check_manager(item):
    """Check both the engine configuration and the live network namespace."""
    require(
        item["HostConfig"]["NetworkMode"] == "none"
        and set(item["NetworkSettings"]["Networks"]) <= {"none"},
        "manager attached to a network",
    )
    interfaces = docker(
        "run",
        "--rm",
        "--pull=never",
        "--network",
        "container:" + item["Id"],
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65532:65532",
        "--entrypoint",
        "bash",
        IMAGE,
        "-ec",
        r'printf "%s\n" /sys/class/net/*',
    )
    require(interfaces.splitlines() == ["/sys/class/net/lo"], "manager interfaces")


def check_live(snapshot, name=None, project=None):
    for role, item in snapshot.items():
        if role == "sandboxmanager":
            check_manager(item)
        attached = item["NetworkSettings"]
        require(
            not item["HostConfig"]["PortBindings"]
            and not any((attached["Ports"] or {}).values())
            and (name in attached["Networks"]) == (role == "platform"),
            "unexpected host or proxy exposure",
        )
    if name is None:
        return
    detail = network(name)
    platform = snapshot["platform"]
    require(
        set(detail["Containers"]) == {platform["Id"]}
        and platform["NetworkSettings"]["Networks"][name]["NetworkID"] == detail["Id"],
        "proxy membership",
    )
    if project:
        require(
            detail["Labels"]["com.docker.compose.project"] == project,
            "shared managed network",
        )
    return detail["Id"]


def probe(name, db_ip=None):
    # A peer on this network must reach the intended upstream without host ports.
    docker(
        "run",
        "--rm",
        "--network",
        name,
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65532:65532",
        IMAGE,
        "bash",
        "-ec",
        r"""
        exec 3<>/dev/tcp/"$1"/8080
        printf 'GET / HTTP/1.1\r\nHost: local.invalid\r\nConnection: close\r\n\r\n' >&3
        read -r -t 5 status <&3
        [[ "$status" == "HTTP/1.1 200 "* ]]
        if [[ -n "$2" ]]; then
            code=0
            pg_isready -U probe -t 1 -h "$2" >/dev/null || code=$?
            test "$code" = 2
        fi
        """,
        "probe",
        name + "-platform",
        db_ip or "",
    )


def upstream(snapshot, name):
    db_ip = None
    if "postgres" in snapshot:
        (db,) = snapshot["postgres"]["NetworkSettings"]["Networks"].values()
        db_ip = db["IPAddress"]
    probe(name, db_ip)


def switch_networks(compose, ready, values, project, verify_data):
    """Reconfigure only via ENV, after disconnecting and preserving storage."""
    managed = values[NAME]
    external = project + "-external"
    settings = values | {NAME: external, EXTERNAL: "true"}

    def remote(*args, check=True):
        return compose(*args, env_file=False, settings=settings, check=check)

    compose("down")
    require(absent(managed) and absent(external), "unexpected existing network")
    failed = remote("up", "--pull", "never", "-d", check=False)
    require(
        failed.returncode
        and external in failed.stderr
        and absent(external)
        and not remote("ps", "-aq").stdout.strip(),
        "external network fallback",
    )
    created = docker("network", "create", external)
    try:
        try:
            remote("up", "--pull", "never", "-d")
            current = ready()
            require(check_live(current, external) == created, "wrong external network")
            upstream(current, external)
            verify_data(current)
            remote("restart", "platform")
            restarted = ready()
            require(
                restarted["platform"]["State"]["StartedAt"]
                != current["platform"]["State"]["StartedAt"]
                and check_live(restarted, external) == created,
                "external restart failed",
            )
            verify_data(restarted)
        finally:
            remote("down")
        require(network(external)["Id"] == created, "removed external network")
        compose("up", "--pull", "never", "-d")
        restored = ready()
        check_live(restored, managed, project)
        upstream(restored, managed)
        verify_data(restored)
        require(not network(external)["Containers"], "stale external endpoint")
    finally:
        docker("network", "rm", created)
