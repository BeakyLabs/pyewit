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


def packages():
    platform = (ROOT / "platform.yaml").read_text()
    front = platform.split("      - |\n")[0]
    back = platform.split("\n    environment:\n      POSTGRES_DB:")[1]
    platform = (
        front
        + "      - |\n"
        + entrypoint()
        + "    environment:\n      POSTGRES_DB:"
        + back
    )
    yield "platform", platform
    head, tail = platform.split("volumes:\n  pyewitkeys:")
    node = (ROOT / "node.yaml").read_text().removeprefix("services:\n")
    gateway, runner = node.split("  runner:\n")
    services, volumes = node.split("\nvolumes:\n")
    yield "gateway", "services:\n" + gateway + "volumes:\n  pyewitgatewaydata: {}\n"
    yield (
        "runner",
        "services:\n  runner:\n" + runner.replace("  pyewitgatewaydata: {}\n", ""),
    )
    yield "full", head + services + "\nvolumes:\n" + volumes + "  pyewitkeys:" + tail


if __name__ == "__main__":
    for package, text in packages():
        path = ROOT / (package + ".yaml")
        if sys.argv[1:] == ["--write"]:
            path.write_text(text)
        elif text != path.read_text():
            sys.exit(
                "Outdated Compose package. Run python3 scripts/packages.py --write"
            )
