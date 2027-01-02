"""Generate autonomous Compose packages from canonical service definitions."""

import sys
import textwrap
from pathlib import Path

ROOT = Path("compose")


def entrypoint():
    files = []
    for order, name in enumerate(("bootstrap.sql", "credentials.sh"), 1):
        content = (ROOT / name).read_text()
        files.append(
            f"  cat > /docker-entrypoint-initdb.d/0{order}-{name} <<'END_FILE'\n"
            f"{content}END_FILE"
        )
    shell = (ROOT / "postgres.sh").read_text()
    script = shell.replace("  # BOOTSTRAP", "\n".join(files)).replace("$", "$$")
    return textwrap.indent(script, "        ")


ROLES = {
    "platform": ("pyewit", 10001),
    "gateway": ("pyewit-gateway", 10002),
    "runner": ("pyewit-runner", 10003),
    "sandboxmanager": ("pyewit-sandbox-manager", 10004),
}
STORES = {
    "platform": ["platformkeys", "platformadmin"],
    "gateway": ["gatewaydata", "gatewaykeys", "gatewayadmin"],
    "runner": ["runnerdata"],
    "sandboxmanager": ["sandboxmanagerdata"],
    "postgres": ["cluster", "appauth", "migratorauth"],
}
TARGETS = {
    "gateway": ("GATEWAY_DATA", "gateway"),
    "runner": ("RUNNER_DATA", "runner"),
    "sandboxmanager": ("SANDBOX_ROOT", "sandboxes"),
}
PROXY = "${PYEWIT_PROXY_NETWORK:?set PYEWIT_PROXY_NETWORK per installation}"
CA = "${PYEWIT_DB_CA_FILE:-/etc/ssl/certs/ca-certificates.crt}"


def mount(source, target, ro=False):
    if source == CA:
        return f"""      - type: bind
        source: {source}
        target: /run/db/ca.pem
        read_only: true
        bind:
          create_host_path: false
"""
    return f"""      - type: volume
        source: {source}
        target: {target}
        read_only: {str(ro).lower()}
        volume:
          nocopy: true
"""


def identity(role):
    return {
        f"PYEWIT_{role.upper()}_{k}": "${PYEWIT_"
        + role.upper()
        + "_"
        + k
        + ":-"
        + str(ROLES[role][1])
        + "}"
        for k in ("UID", "GID")
    }


def dependency(*names):
    return "    depends_on:\n" + "".join(
        f"      {name}:\n        condition: "
        + (
            "service_healthy"
            if name == "postgres"
            else "service_completed_successfully"
        )
        + "\n"
        for name in names
    )


def postgres():
    body = (
        (ROOT / "postgres.yaml.in")
        .read_text()
        .replace("  # ENTRYPOINT\n", entrypoint())
    )
    targets = ("/var/lib/postgresql/data", "/run/pyewit-app", "/run/pyewit-migrator")
    return (
        body
        + "    volumes:\n"
        + "".join(mount(k, t) for k, t in zip(STORES["postgres"], targets, strict=True))
        + dependency("storage-check")
    )


def sql_client(env, login, local):
    if local:
        env.update(
            PYEWIT_DB_ADDRESS="pyewit-db-internal:5432",
            PYEWIT_DB_TLS="disable",
            PYEWIT_DB_PASSWORD_FILE="/run/db/password",
        )
        return mount(login + "auth", "/run/db", True)
    var = "PYEWIT_" + login.upper() + "_PASSWORD"
    env.update(
        PYEWIT_DB_ADDRESS="${PYEWIT_DB_ADDRESS:?set PYEWIT_DB_ADDRESS to host:port}",
        PYEWIT_DB_PASSWORD="${" + var + ":?set " + var + "}",
        PYEWIT_DB_TLS="${PYEWIT_DB_TLS:-verify-full}",
        PYEWIT_DB_CA="/run/db/ca.pem",
    )
    return mount(CA, None)


def service(name, role, roles, local):
    guard = name == "storage-check"
    init = name.endswith("-init")
    migrate = name == "pyewit-migrator"
    temporary = guard or init or migrate
    root = guard or init
    env = {
        "PYEWIT_PROJECT": "${COMPOSE_PROJECT_NAME}",
        "PYEWIT_POSTGRES_PASSWORD": "masked",
        "PYEWIT_APP_PASSWORD": "masked",
        "PYEWIT_MIGRATOR_PASSWORD": "masked",
    }
    for r in roles if guard else [role]:
        env.update(identity(r))
    user = "0:0" if root else ":".join(identity(role).values())
    args = ["init" if init else "migrate" if migrate else "serve"]
    mounts = ""
    extra = ""
    after = None
    if guard:
        group = roles + (["postgres"] if local else [])
        args = ["check", *group]
        mounts += mount("membership", "/check/membership", True)
        extra += "    cap_add: [DAC_OVERRIDE]\n"
        for component in group:
            for store in STORES[component]:
                mounts += mount(store, "/check/" + store, True)
    elif init:
        args.extend(roles)
        after = "storage-check" if role == roles[0] else roles[0] + "-init"
        mounts += mount("membership", "/storage/membership", role != roles[0])
        extra += "    cap_add: [CHOWN, DAC_OVERRIDE, FOWNER]\n"
        mounts += "".join(mount(k, "/storage/" + k) for k in STORES[role])
    else:
        after = None
        if role in TARGETS:
            key, path = TARGETS[role]
            env["PYEWIT_" + key] = "/var/lib/pyewit/" + path
            mounts += mount(role + "data", env["PYEWIT_" + key])
        if role in ("platform", "gateway"):
            mounts += mount(role + "keys", "/run/secrets", True)
            if role == "gateway":
                env["PYEWIT_GATEWAY_KEY_FILE"] = "/run/secrets/gateway.key"
            else:
                env["PYEWIT_KEY_DIR"] = "/run/secrets"
    if guard or role == "sandboxmanager" or (init and role != "platform"):
        extra += "    network_mode: none\n"
    if role == "platform" and not guard:
        mounts += sql_client(env, "app" if name == "platform" else "migrator", local)
        if local:
            extra += '    group_add: ["999"]\n'
        if name == "platform":
            after = "pyewit-migrator"
            extra += """    healthcheck:
      test: ["CMD", "/pyewit", "health"]
      interval: 5s
      timeout: 3s
      retries: 12
    networks:
      default: {}
"""
            if local:
                extra += "      database: {}\n"
            extra += '      proxy:\n        aliases: ["' + PROXY + '-platform"]\n'
        elif local:
            extra += "    networks: [database]\n"
            if init:
                after = "postgres"
    if after:
        extra += dependency(after)
    elif not guard:
        extra += dependency(*(r + "-init" for r in roles))
    prefix = "${PYEWIT_IMAGE_PREFIX:-ghcr.io/beakylabs}"
    version = "${PYEWIT_VERSION:-0.3.0}"
    if name == "platform":
        env.update(PYEWIT_IMAGE_PREFIX=prefix, PYEWIT_VERSION=version)
    settings = "".join(f"      {k}: {v}\n" for k, v in env.items())
    return f"""  {name}:
    image: {prefix}/{ROLES[role][0]}:{version}
    pull_policy: always
    restart: {'"no"' if temporary else "unless-stopped"}
    user: "{user}"
    read_only: true
    cap_drop: [ALL]
    security_opt: ["no-new-privileges:true"]
    command: [{", ".join(args)}]
{extra}    environment:
{settings}    volumes:
{mounts}"""


def package(roles, local=False):
    body = "services:\n" + service("storage-check", roles[0], roles, local)
    for role in roles:
        for name in (role, role + "-init"):
            body += service(name, role, roles, local)
    if "platform" in roles:
        body += service("pyewit-migrator", "platform", roles, local)
    if local:
        body += postgres()
    body += "volumes:\n  membership: {}\n"
    for role in roles + (["postgres"] if local else []):
        body += "".join("  " + store + ": {}\n" for store in STORES[role])
    if "platform" in roles:
        body += "networks:\n"
        if local:
            body += "  database:\n    internal: true\n"
        body += (
            "  proxy:\n    name: "
            + PROXY
            + "\n    external: ${PYEWIT_PROXY_EXTERNAL:-false}\n"
        )
    return body


def packages():
    yield "full", package(list(ROLES), True)
    yield "platform", package(["platform"], True)
    yield "platform-external-db", package(["platform"])
    yield "gateway", package(["gateway"])
    yield "runner", package(["runner", "sandboxmanager"])
    yield "node", package(["gateway", "runner", "sandboxmanager"])


if __name__ == "__main__":
    for label, text in packages():
        path = ROOT / (label + ".yaml")
        if sys.argv[1:] == ["--write"]:
            path.write_text(text)
        elif text != path.read_text():
            sys.exit(
                "Outdated Compose package. Run python3 scripts/packages.py --write"
            )
