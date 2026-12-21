"""End to end: crew/fix-pr.sh with run-agent.sh against a local bare repository.

A stub kiro-cli plays the agent. The bare repository stands in for GitHub
through a url.insteadOf rewrite passed in GIT_CONFIG_* variables.
"""
import json
import os
import stat
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
FIX_PR = os.path.join(ROOT, "crew", "fix-pr.sh")
REPO = "octo/demo"
BRANCH = "risky/wildcard-iam-9"


def _git(*args, cwd=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


def _stub_agent(path, body):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


@pytest.fixture
def remote(tmp_path):
    bare = tmp_path / "remote" / "octo" / "demo.git"
    bare.parent.mkdir(parents=True)
    _git("init", "--quiet", "--bare", "-b", "main", str(bare))
    work = tmp_path / "seed"
    _git("init", "--quiet", "-b", "main", str(work))
    (work / "Makefile").write_text("test:\n\t@grep -q scoped policy.tf\n")
    (work / "policy.tf").write_text("scoped\n")
    _git("add", "-A", cwd=work)
    _git("commit", "--quiet", "-m", "seed", cwd=work)
    _git("checkout", "--quiet", "-b", BRANCH, cwd=work)
    (work / "policy.tf").write_text("wildcard scoped\n")
    _git("commit", "--quiet", "-am", "risky", cwd=work)
    _git("push", "--quiet", str(bare), "main", BRANCH, cwd=work)
    return bare


def _run(tmp_path, remote, agent_body):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    _stub_agent(bin_dir / "kiro-cli", agent_body)
    findings = tmp_path / "findings.json"
    findings.write_text(json.dumps({"round": 1, "findings": [{"path": "policy.tf", "line": 1, "body": "BLOCK"}]}))
    base = str(remote.parent.parent) + "/"
    env = {
        "PATH": "%s:%s" % (bin_dir, os.environ["PATH"]),
        "HOME": str(tmp_path),
        "GITHUB_TOKEN": "not-a-real-token",
        "KIRO_API_KEY": "not-a-real-key",
        "OPS_AGENT_SPACE_ID": "space-1",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "url.%s.insteadOf" % base,
        "GIT_CONFIG_VALUE_0": "https://github.com/",
        "CREW_GIT_NAME": "crew-app[bot]",
        "CREW_GIT_EMAIL": "1+crew-app[bot]@users.noreply.github.com",
    }
    # Fixed argument list, no shell: argv[0] is a constant and the program is
    # this repository's crew/fix-pr.sh, passed as executable.
    result = subprocess.run(["fix-pr.sh", REPO, "9", BRANCH, str(findings)], executable=FIX_PR,  # nosec B603
                            env=env, capture_output=True, text=True, check=False)
    return result


def test_agent_patch_is_committed_and_pushed_by_fix_pr(tmp_path, remote):
    # The agent sees no GitHub token and edits the file in its own clone.
    result = _run(tmp_path, remote, 'test -z "$GITHUB_TOKEN" || exit 9\nprintf "scoped\\n" > policy.tf\n')
    assert result.returncode == 0, result.stderr
    log = _git("--git-dir", str(remote), "log", "--format=%an|%s", "-1", BRANCH)
    assert log.strip() == "crew-app[bot]|fix(crew): address Ops Agent BLOCK findings (round 1)"
    assert _git("--git-dir", str(remote), "show", "%s:policy.tf" % BRANCH) == "scoped\n"
    assert "not-a-real-token" not in result.stderr + result.stdout


def test_patch_touching_github_workflows_is_refused(tmp_path, remote):
    before = _git("--git-dir", str(remote), "rev-parse", BRANCH)
    result = _run(tmp_path, remote, "mkdir -p .github/workflows && echo x > .github/workflows/x.yml\n")
    assert result.returncode == 6
    assert _git("--git-dir", str(remote), "rev-parse", BRANCH) == before


def test_agent_that_commits_is_refused(tmp_path, remote):
    result = _run(tmp_path, remote, "printf 'scoped\\n' > policy.tf && git -c user.name=a -c user.email=a@b commit -qam x\n")
    assert result.returncode == 6


def test_failing_tests_stop_the_push(tmp_path, remote):
    before = _git("--git-dir", str(remote), "rev-parse", BRANCH)
    result = _run(tmp_path, remote, "printf 'nothing\\n' > policy.tf\n")
    assert result.returncode == 5
    assert _git("--git-dir", str(remote), "rev-parse", BRANCH) == before


def test_no_change_exits_2(tmp_path, remote):
    result = _run(tmp_path, remote, "true\n")
    # The unfixed file still contains "scoped", so make test passes and the
    # empty patch means nothing to commit.
    assert result.returncode == 2, result.stderr
