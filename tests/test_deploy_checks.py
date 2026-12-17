"""Exercise the deploy script with an isolated PATH. Never call GitHub or Docker."""

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "scenario,allowed",
    [
        ("missing", False),
        ("failed", False),
        ("skipped", False),
        ("unavailable", False),
        ("green", True),
        ("docs", True),
        ("newer", True),
        ("newer-workflow", True),
        ("newer-fails", False),
    ],
)
def test_only_a_checked_build_can_replace_the_service(tmp_path, scenario, allowed):
    directory = tmp_path / "scripts"
    directory.mkdir()
    deploy = directory / "deploy.sh"
    shutil.copy(Path(__file__).parents[1] / "scripts/deploy.sh", deploy)
    for program in ("bash", "timeout", "readlink", "dirname"):
        (directory / program).symlink_to(shutil.which(program))

    def fake(name, body):
        path = directory / name
        path.write_text("#!/bin/bash\nset -eu\n" + body)
        path.chmod(0o770)

    fake("sleep", "exit 0")
    fake(
        "git",
        """
case "$1 $2" in
  "rev-parse HEAD") if [[ -e updated ]]; then echo new; else echo old; fi ;;
  "pull --ff-only") if [[ -e fetched ]]; then : >updated; fi ;;
  "log -1") if [[ -e updated ]]; then echo new; else echo old; fi ;;
  "fetch --quiet") : >fetched ;;
  "rev-parse FETCH_HEAD") if [[ $scenario == newer* || $scenario == docs ]]; then echo new; else echo old; fi ;;
  "diff --quiet")
      [[ $* == *scripts/deploy.sh || $scenario == docs ]] && exit 0
      [[ $scenario == newer-workflow && $* == *"(exclude).github"* ]] && exit 0
      exit 1 ;;
  "merge --ff-only") [[ $scenario == docs ]] && echo "advanced docs" ;;
  "status --porcelain"|"submodule update") ;;
  *) exit 2 ;;
esac
""",
    )
    fake(
        "gh",
        """
case "$1 $2" in
  "api "*/workflows/ci.yml/runs*)
      [[ $scenario != unavailable ]] || exit 1
      [[ $scenario != missing ]] || exit 0
      [[ $2 == *branch=main*event=push* ]] || exit 1
      if [[ $2 == *head_sha=new* ]]; then echo 2; elif [[ $2 == *head_sha=old* ]]; then echo 1; else exit 1; fi ;;
  "run watch")
      echo "checked $3"
      [[ $scenario != failed && "$*" == *--exit-status* ]] || exit 1
      if [[ $scenario == newer-fails && $3 == 2 ]]; then exit 1; fi ;;
  "api "*/jobs) if [[ $scenario == skipped ]]; then echo backend; else echo 'backend frontend'; fi ;;
  *) exit 1 ;;
esac
""",
    )
    fake("docker", 'echo "container $*"')
    fake("curl", "echo 200")
    result = subprocess.run(
        [deploy],
        env={"PATH": str(directory), "scenario": scenario},
        text=True,
        capture_output=True,
        timeout=5,
    )
    assert (result.returncode == 0) == allowed, result
    assert ("container " in result.stdout) == allowed, result
    if scenario.startswith("newer"):
        assert "checked 1" in result.stdout and "checked 2" in result.stdout
    if scenario == "docs":
        assert "advanced docs" in result.stdout and "checked 2" not in result.stdout
    if allowed:
        assert result.stdout.count("container compose -f compose.yml build") == 1
