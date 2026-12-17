"""A second access log would copy private URLs even when the proxy omits them."""

import json
import shlex
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_every_uvicorn_launch_omits_request_urls():
    commands = {}
    for name in ("compose.yml", "compose.override.yml"):
        line = next(
            line.strip()
            for line in (ROOT / name).read_text().splitlines()
            if line.strip().startswith("command: uvicorn ")
        )
        commands[name] = shlex.split(line.removeprefix("command: "))
    image = (ROOT / "Dockerfile").read_text().splitlines()
    commands["Dockerfile"] = json.loads(next(line[4:] for line in image if line.startswith("CMD ")))
    for name, command in commands.items():
        assert "--no-access-log" in command and "--access-log" not in command, name
