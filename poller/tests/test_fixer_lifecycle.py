import json
import os
import stat
from datetime import timedelta

import pytest

from closed_loop_poller import logic
from closed_loop_poller.main import run_fixer, run_once

from conftest import BOT, SHA1, SHA2

SECRETS = {"github_token": "t"}


def _blocked(gh, number, sha):
    gh.add_pull(number, sha)
    gh.set_status(sha, "failure")
    gh.add_review_comment(number, BOT, "Bot", "BLOCK: wildcard.", sha)


def test_killed_fixer_escalates_after_the_fixer_timeout(cfg, gh, fixer, log):
    _blocked(gh, 1, SHA1)
    run_once(cfg, gh, fixer, SECRETS, log)  # marker posted, fixer "killed": no push, no escalation

    soon = gh.start + timedelta(seconds=cfg.fixer_timeout_seconds - 60)
    assert run_once(cfg, gh, fixer, SECRETS, log, now=soon)[0].kind == logic.SKIP_ALREADY_HANDLED
    assert gh.label_writes("needs-human") == []

    late = gh.start + timedelta(seconds=cfg.fixer_timeout_seconds + 60)
    action = run_once(cfg, gh, fixer, SECRETS, log, now=late)[0]
    assert action.kind == logic.ESCALATE and "did not finish" in action.reason
    assert len(gh.label_writes("needs-human")) == 1
    assert run_once(cfg, gh, fixer, SECRETS, log, now=late)[0].kind == logic.SKIP_NEEDS_HUMAN
    assert len(fixer.calls) == 1


def test_old_marker_for_an_earlier_sha_is_not_stale(cfg, gh, fixer, log):
    _blocked(gh, 1, SHA1)
    run_once(cfg, gh, fixer, SECRETS, log)
    gh.push(1, SHA2)
    gh.set_status(SHA2, "failure")
    gh.add_review_comment(1, BOT, "Bot", "BLOCK: still wrong.", SHA2)
    late = gh.start + timedelta(seconds=cfg.fixer_timeout_seconds + 60)
    action = run_once(cfg, gh, fixer, SECRETS, log, now=late)[0]
    assert action.kind == logic.FIX and action.round == 2


def test_one_fixer_run_per_poll(cfg, gh, fixer, log):
    _blocked(gh, 1, SHA1)
    _blocked(gh, 2, SHA2)
    first = run_once(cfg, gh, fixer, SECRETS, log)
    assert [a.kind for a in first] == [logic.FIX]
    assert [c["pr"] for c in fixer.calls] == [1]
    second = run_once(cfg, gh, fixer, SECRETS, log)
    assert [a.kind for a in second] == [logic.SKIP_ALREADY_HANDLED, logic.FIX]
    assert [c["pr"] for c in fixer.calls] == [1, 2]


def test_dry_run_has_no_fixer_budget(cfg, gh, fixer, log):
    cfg.dry_run = True
    _blocked(gh, 1, SHA1)
    _blocked(gh, 2, SHA2)
    assert [a.kind for a in run_once(cfg, gh, fixer, SECRETS, log)] == [logic.FIX, logic.FIX]
    assert fixer.calls == []


def test_run_fixer_environment_and_findings_file(cfg, tmp_path, monkeypatch):
    dump = tmp_path / "env.json"
    script = tmp_path / "fixer.sh"
    script.write_text(
        "#!/bin/sh\n"
        "python3 -c 'import json,os,sys; json.dump({\"env\": dict(os.environ), \"args\": sys.argv[1:],"
        " \"findings\": json.load(open(sys.argv[4]))}, open(sys.argv[5], \"w\"))' \"$@\" " + str(dump) + "\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "not-for-the-fixer")
    monkeypatch.setenv("UNRELATED", "x")
    cfg.fixer_cmd = str(script)
    cfg.ops_agent_space_id = "space-1"
    pr = {"number": 5, "head": {"sha": SHA1, "ref": "risky/wildcard-iam"}}
    action = logic.Action(logic.FIX, "test", round=2, findings=[{"path": "a.tf", "line": 1, "body": "BLOCK"}])

    code = run_fixer(cfg, pr, action, {"github_token": "tok", "kiro_api_key": "kiro"})

    assert code == 0
    seen = json.loads(dump.read_text())
    assert seen["args"][:3] == [cfg.github_repo, "5", "risky/wildcard-iam"]
    assert not os.path.exists(seen["args"][3])  # findings file removed after the run
    assert seen["findings"]["round"] == 2 and seen["findings"]["head_sha"] == SHA1
    env = seen["env"]
    assert env["GITHUB_TOKEN"] == "tok" and env["KIRO_API_KEY"] == "kiro"
    assert env["OPS_AGENT_SPACE_ID"] == "space-1"
    assert "AWS_SECRET_ACCESS_KEY" not in env and "UNRELATED" not in env


def test_run_fixer_timeout_returns_124(cfg, tmp_path):
    script = tmp_path / "slow.sh"
    script.write_text("#!/bin/sh\nsleep 5\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    cfg.fixer_cmd = str(script)
    cfg.fixer_timeout_seconds = 1
    pr = {"number": 5, "head": {"sha": SHA1, "ref": "risky/wildcard-iam"}}
    action = logic.Action(logic.FIX, "test", round=1, findings=[])
    assert run_fixer(cfg, pr, action, {"github_token": "tok"}) == 124


def test_run_fixer_gets_the_fixer_token_and_git_identity(cfg, tmp_path):
    dump = tmp_path / "env.json"
    script = tmp_path / "fixer.sh"
    script.write_text("#!/bin/sh\npython3 -c 'import json,os,sys; json.dump(dict(os.environ), open(sys.argv[1], \"w\"))' " + str(dump) + "\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    cfg.fixer_cmd = str(script)
    cfg.crew_git_name = "crew-app[bot]"
    cfg.crew_git_email = "1+crew-app[bot]@users.noreply.github.com"
    pr = {"number": 5, "head": {"sha": SHA1, "ref": "risky/wildcard-iam"}}
    action = logic.Action(logic.FIX, "test", round=1, findings=[])
    assert run_fixer(cfg, pr, action, {"github_token": "poller-tok", "fixer_github_token": "fixer-tok"}) == 0
    env = json.loads(dump.read_text())
    assert env["GITHUB_TOKEN"] == "fixer-tok"
    assert env["CREW_GIT_NAME"] == "crew-app[bot]"
    assert env["CREW_GIT_EMAIL"] == "1+crew-app[bot]@users.noreply.github.com"


def test_fixer_cmd_must_be_an_absolute_path():
    from closed_loop_poller.config import Config, ConfigError
    assert Config.from_env({"GITHUB_REPO": "octo/demo"}).fixer_cmd == "/opt/closed-loop/crew/fix-pr.sh"
    with pytest.raises(ConfigError):
        Config.from_env({"GITHUB_REPO": "octo/demo", "FIXER_CMD": "fix-pr.sh"})


class FakeSts:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def assume_role(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("AccessDenied")
        return {"Credentials": {"AccessKeyId": "ASIAEXAMPLEEXAMPLE00", "SecretAccessKey": "s" * 40,
                                "SessionToken": "t" * 60}}


def test_agent_credentials_are_short_lived_and_named(cfg):
    from closed_loop_poller.main import agent_credentials
    cfg.agent_role_arn = "arn:aws:iam::111122223333:role/crew-agent"
    sts = FakeSts()
    creds = agent_credentials(cfg, 5, 2, sts=sts)
    assert sts.calls == [{"RoleArn": cfg.agent_role_arn, "DurationSeconds": 2700,
                          "RoleSessionName": "crew-agent-pr5-round2"}]
    assert set(creds) == {"AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"}


def test_run_fixer_passes_isolation_settings_and_agent_credentials(cfg, tmp_path, monkeypatch):
    from closed_loop_poller import main as poller_main
    dump = tmp_path / "env.json"
    script = tmp_path / "fixer.sh"
    script.write_text("#!/bin/sh\npython3 -c 'import json,os,sys; json.dump(dict(os.environ), open(sys.argv[1], \"w\"))' " + str(dump) + "\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    cfg.fixer_cmd = str(script)
    cfg.fixer_agent_user = "crewagent"
    cfg.agent_home_template = "/opt/closed-loop/agent-home"
    cfg.require_no_imds = True
    cfg.agent_role_arn = "arn:aws:iam::111122223333:role/crew-agent"
    monkeypatch.setattr(poller_main, "agent_credentials", lambda cfg, n, r: {"AWS_ACCESS_KEY_ID": "ASIAX", "AWS_SECRET_ACCESS_KEY": "k", "AWS_SESSION_TOKEN": "t"})
    pr = {"number": 5, "head": {"sha": SHA1, "ref": "risky/wildcard-iam"}}
    action = logic.Action(logic.FIX, "test", round=1, findings=[])
    assert run_fixer(cfg, pr, action, {"github_token": "tok"}) == 0
    env = json.loads(dump.read_text())
    assert env["FIXER_AGENT_USER"] == "crewagent" and env["REQUIRE_NO_IMDS"] == "1"
    assert env["AGENT_HOME_TEMPLATE"] == "/opt/closed-loop/agent-home"
    assert env["AWS_ACCESS_KEY_ID"] == "ASIAX" and env["AWS_SESSION_TOKEN"] == "t"


def test_run_fixer_stops_when_the_agent_role_cannot_be_assumed(cfg, tmp_path, monkeypatch):
    from closed_loop_poller import main as poller_main
    marker = tmp_path / "ran"
    script = tmp_path / "fixer.sh"
    script.write_text("#!/bin/sh\ntouch " + str(marker) + "\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    cfg.fixer_cmd = str(script)
    cfg.agent_role_arn = "arn:aws:iam::111122223333:role/crew-agent"
    def boom(cfg, n, r):
        raise RuntimeError("AccessDenied")
    monkeypatch.setattr(poller_main, "agent_credentials", boom)
    pr = {"number": 5, "head": {"sha": SHA1, "ref": "risky/wildcard-iam"}}
    action = logic.Action(logic.FIX, "test", round=1, findings=[])
    assert run_fixer(cfg, pr, action, {"github_token": "tok"}) == poller_main.EXIT_AGENT_CREDENTIALS
    assert not marker.exists()
