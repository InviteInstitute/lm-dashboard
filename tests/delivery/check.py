"""Exhaust the dashboard models and verify each controlled failure with TLC."""

import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TLC_SHA256 = "b6cd3c359d6b9f5ee8af6699fb8e0e87606cbbff644954fbe79fd8f4b68da6f7"
CONTROLS = {
    "WriteReceipt": {
        "appendAgain": "AtMostOnce",
        "trustId": "OriginalInput",
        "revive": "StayArchived",
    },
    "BoardOutbox": {
        "recoverActive": "OnlyInterrupted",
        "clearFirst": "Recoverable",
        "newKey": "NoDuplicate",
        "trustOther": "Recoverable",
    },
    "BoardReset": {"early": "NoLostNote", "samePath": "NoLostNote", "wipeNew": "NoLostNote"},
    "StudyArchive": {
        "subscribeLast": "CaughtUp",
        "skipCatchup": "CaughtUp",
        "selectedOnly": "Authorized",
        "trustMirror": "Current",
        "failOpen": "Confirmed",
    },
}


def check(jar, model, fault="none", violation=None):
    with tempfile.TemporaryDirectory() as folder:
        shutil.copyfile(HERE / f"{model}.tla", Path(folder) / f"{model}.tla")
        config = (HERE / f"{model}.cfg").read_text()
        if violation:
            # Isolate the rule being tested, even when the fault breaks several.
            config = config.replace('Fault = "none"', f'Fault = "{fault}"')
            config = re.sub(r"^INVARIANTS .*", f"INVARIANT {violation}", config, flags=re.M)
        (Path(folder) / "Run.cfg").write_text(config)
        result = subprocess.run(
            [
                "java",
                "-Xmx384m",
                "-XX:ActiveProcessorCount=2",
                "-XX:+UseParallelGC",
                "-cp",
                jar,
                "tlc2.TLC",
                "-workers",
                "1",
                "-noGenerateSpecTE",
                "-config",
                "Run.cfg",
                model,
            ],
            cwd=folder,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=90,
        )
    output = result.stdout
    if violation:
        if (
            result.returncode == 12
            and f"Invariant {violation} is violated." in output
            and "State 1:" in output
        ):
            print(f"Expected counterexample {model} {fault} {violation}")
            return
    else:
        states = re.search(r"([\d,]+) distinct states found, 0 states left on queue\.", output)
        if result.returncode == 0 and states and "No error has been found" in output:
            print(f"PASS {model} {states[1]} distinct states")
            return
    print(output)
    raise SystemExit(f"Unexpected TLC result for {model} {fault} (exit {result.returncode})")


if __name__ == "__main__":
    jar = Path(sys.argv[1]).resolve()
    if hashlib.sha256(jar.read_bytes()).hexdigest() != TLC_SHA256:
        raise SystemExit("Expected the official v1.8.0 tla2tools.jar. Check the download.")
    for model, controls in CONTROLS.items():
        check(jar, model)
        for fault, violation in controls.items():
            check(jar, model, fault, violation)
