"""crew/power-setup.sh points the installed agent at the deployment Region."""
import json
import os
import stat
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
POWER_SETUP = os.path.join(ROOT, "crew", "power-setup.sh")
SPACE_ID = "0123abcd-0123-abcd-0123-0123456789ab"


def _run(tmp_path, *args):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name in ("kiro-cli", "uvx"):
        stub = bin_dir / name
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, PATH=f"{bin_dir}:/usr/bin:/bin", KIRO_HOME=str(tmp_path / "kiro"))
    return subprocess.run(["bash", POWER_SETUP, SPACE_ID, "", *args], env=env,
                          capture_output=True, text=True, check=False)


def _installed_args(tmp_path):
    with open(tmp_path / "kiro" / "agents" / "closed-loop-fixer.json", encoding="utf-8") as handle:
        return json.load(handle)["mcpServers"]["ops-agent"]["args"]


@pytest.mark.parametrize("region", ["us-east-1", "us-west-2", "eu-central-1"])
def test_agent_endpoint_and_sigv4_region_follow_the_argument(tmp_path, region):
    result = _run(tmp_path, region)
    assert result.returncode == 0, result.stderr
    args = _installed_args(tmp_path)
    assert f"https://connect.aidevops.{region}.api.aws/mcp" in args
    assert args[args.index("--region") + 1] == region
    assert f"export AWS_REGION={region}" in result.stdout


def test_default_region_is_us_east_1(tmp_path):
    result = _run(tmp_path)
    assert result.returncode == 0, result.stderr
    args = _installed_args(tmp_path)
    assert args[args.index("--region") + 1] == "us-east-1"


@pytest.mark.parametrize("region", ["US-EAST-1", "us-east", "us-east-1; rm -rf /", "../evil"])
def test_rejects_values_that_are_not_region_codes(tmp_path, region):
    result = _run(tmp_path, region)
    assert result.returncode == 64
    assert not (tmp_path / "kiro" / "agents").exists()
