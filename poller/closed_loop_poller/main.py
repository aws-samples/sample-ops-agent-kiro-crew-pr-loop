"""One poll: find blocked Crew pull requests, run the fixer, or hand off.

Run with `python3 -m closed_loop_poller --once`. The systemd timer on the
instance starts it every 5 minutes; each run is short and stateless, and all
state lives on the pull request (round labels and marker comments).
"""

import argparse
import json
import os
# subprocess runs only the fixer script, with a fixed argument list and no shell.
import subprocess  # nosec B404
import sys
import tempfile
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from . import github_app, logic
from .config import Config, ConfigError, CredentialNotConfigured, read_secret
from .github_client import GitHubClient, GitHubError
from .logging_util import JsonLogger, redact, register_secret

Fixer = Callable[[Config, Dict[str, Any], logic.Action, Dict[str, str]], int]

ESCALATION_MARKER = "<!-- closed-loop:needs-human -->"
FIXER_ARGV0 = "fix-pr.sh"
EXIT_AGENT_CREDENTIALS = 7


def agent_credentials(cfg: Config, pr_number: int, round_number: int, sts=None) -> Dict[str, str]:
    """Return short-lived AWS credentials for the agent user.

    The poller assumes AGENT_ROLE_ARN, which can only call the demo Agent Space.
    The agent user cannot reach instance metadata, so these are the only AWS
    credentials it holds; they cannot read the GitHub App key.
    """
    if sts is None:
        import boto3  # imported lazily so unit tests and local runs do not need AWS
        sts = boto3.client("sts", region_name=cfg.aws_region)
    duration = max(900, min(3600, cfg.fixer_timeout_seconds + 300))
    response = sts.assume_role(RoleArn=cfg.agent_role_arn, DurationSeconds=duration,
                               RoleSessionName="crew-agent-pr%d-round%d" % (pr_number, round_number))
    creds = response["Credentials"]
    register_secret(creds["SecretAccessKey"])
    register_secret(creds["SessionToken"])
    return {"AWS_ACCESS_KEY_ID": creds["AccessKeyId"], "AWS_SECRET_ACCESS_KEY": creds["SecretAccessKey"],
            "AWS_SESSION_TOKEN": creds["SessionToken"]}


def run_fixer(cfg: Config, pr: Dict[str, Any], action: logic.Action, secrets: Dict[str, str]) -> int:
    """Run crew/fix-pr.sh for one round and return its exit code.

    The findings go to a temporary JSON file. The GitHub token and Kiro API
    key reach the script only through its environment. With App auth the
    token is a separate installation token limited to contents: write, and
    fix-pr.sh keeps it from the agent. With AGENT_ROLE_ARN set, the agent gets
    short-lived Agent Space-only credentials instead of the instance role.
    """
    payload = {
        "round": action.round,
        "head_sha": pr["head"]["sha"],
        "source": "Ops Agent review comments by %s" % cfg.ops_agent_bot_login,
        "recommended_action": "BLOCK",
        "findings": action.findings,
    }
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": os.path.expanduser("~"),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "GITHUB_TOKEN": secrets.get("fixer_github_token") or secrets["github_token"],
        "OPS_AGENT_SPACE_ID": cfg.ops_agent_space_id,
        "AWS_REGION": cfg.aws_region,
    }
    if cfg.crew_git_name:
        env["CREW_GIT_NAME"] = cfg.crew_git_name
    if cfg.crew_git_email:
        env["CREW_GIT_EMAIL"] = cfg.crew_git_email
    if secrets.get("kiro_api_key"):
        env["KIRO_API_KEY"] = secrets["kiro_api_key"]
    if os.environ.get("KIRO_HOME"):
        env["KIRO_HOME"] = os.environ["KIRO_HOME"]
    if cfg.fixer_agent_user:
        env["FIXER_AGENT_USER"] = cfg.fixer_agent_user
    if cfg.agent_home_template:
        env["AGENT_HOME_TEMPLATE"] = cfg.agent_home_template
    if cfg.require_no_imds:
        env["REQUIRE_NO_IMDS"] = "1"
    if cfg.agent_role_arn:
        try:
            env.update(agent_credentials(cfg, pr["number"], action.round))
        except Exception as exc:  # botocore errors without importing botocore
            if cfg.fixer_log_file:
                with open(cfg.fixer_log_file, "a", encoding="utf-8") as log:
                    log.write(redact("could not assume the agent role: %s\n" % exc))
            return EXIT_AGENT_CREDENTIALS
    with tempfile.NamedTemporaryFile("w", suffix=".json", prefix="findings-", delete=False) as handle:
        json.dump(payload, handle, indent=2)
        path = handle.name
    try:
        # Fixed argument list, no shell. argv[0] is a constant label; the
        # program is the operator-configured absolute path (Config rejects
        # anything else). fix-pr.sh validates the repo, number, and branch again.
        result = subprocess.run(  # nosec B603
            [FIXER_ARGV0, cfg.github_repo, str(pr["number"]), pr["head"]["ref"], path],
            executable=cfg.fixer_cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=cfg.fixer_timeout_seconds,
            check=False,
        )
        output = result.stdout.decode("utf-8", "replace")
        code = result.returncode
    except subprocess.TimeoutExpired:
        output, code = "fixer timed out after %d s\n" % cfg.fixer_timeout_seconds, 124
    finally:
        os.unlink(path)
    if cfg.fixer_log_file:
        with open(cfg.fixer_log_file, "a", encoding="utf-8") as log:
            log.write(redact(output))
    return code


def _escalate(cfg: Config, gh, pr: Dict[str, Any], reason: str, log: JsonLogger) -> None:
    number = pr["number"]
    if cfg.dry_run:
        log.info("dry_run_skip_write", pr=number, would="add label %s and comment" % cfg.needs_human_label)
        return
    gh.add_labels(number, [cfg.needs_human_label])
    gh.post_comment(number, "%s\nCrew stopped: %s. A human needs to review this pull request." % (ESCALATION_MARKER, reason))


def handle_pull(cfg: Config, gh, fixer: Fixer, pr: Dict[str, Any], secrets: Dict[str, str], log: JsonLogger,
                now: Optional[datetime] = None) -> logic.Action:
    number = pr["number"]
    sha = pr["head"]["sha"]
    status = gh.commit_status(sha, cfg.status_context)
    comments = {"review": gh.review_comments(number), "issue": gh.issue_comments(number)}
    action = logic.decide(pr, status, comments, cfg, now or datetime.now(timezone.utc))
    log.info("decision", pr=number, head_sha=sha, status=status, action=action.kind, reason=action.reason,
             round=action.round, findings=len(action.findings), dry_run=cfg.dry_run)
    if action.kind == logic.ESCALATE:
        _escalate(cfg, gh, pr, action.reason, log)
    elif action.kind == logic.FIX:
        if cfg.dry_run:
            log.info("dry_run_skip_write", pr=number, would="post marker, add label %s%d, run fixer" % (cfg.round_label_prefix, action.round))
            return action
        gh.post_comment(number, "%s\nCrew is fixing %d Ops Agent finding(s) on %s (round %d of %d)." % (
            logic.marker(action.round, sha), len(action.findings), sha[:12], action.round, cfg.max_rounds))
        gh.add_labels(number, ["%s%d" % (cfg.round_label_prefix, action.round)])
        code = fixer(cfg, pr, action, secrets)
        log.info("fixer_finished", pr=number, round=action.round, exit_code=code)
        if code != 0:
            _escalate(cfg, gh, pr, "the fixer exited with code %d in round %d" % (code, action.round), log)
    return action


def run_once(cfg: Config, gh, fixer: Fixer, secrets: Dict[str, str], log: JsonLogger,
             now: Optional[datetime] = None) -> List[logic.Action]:
    """Handle every labeled pull request, running the fixer at most once.

    One fixer run per poll keeps a run under the systemd unit's
    TimeoutStartSec (50 min) with a fixer timeout of 40 min; other blocked
    pull requests wait for the next poll.
    """
    actions = []
    pulls = gh.list_open_pulls(cfg.trigger_label)
    log.info("poll", repo=cfg.github_repo, open_pulls_labeled=len(pulls), dry_run=cfg.dry_run)
    for index, pr in enumerate(pulls):
        head_repo = ((pr.get("head") or {}).get("repo") or {}).get("full_name")
        if head_repo != cfg.github_repo:
            log.info("skip_fork", pr=pr["number"], head_repo=head_repo)
            continue
        try:
            action = handle_pull(cfg, gh, fixer, pr, secrets, log, now)
        except GitHubError as exc:
            log.error("github_error", pr=pr["number"], error=str(exc))
            continue
        actions.append(action)
        if action.kind == logic.FIX and not cfg.dry_run and index + 1 < len(pulls):
            log.info("fixer_budget_used", deferred_pulls=[p["number"] for p in pulls[index + 1:]],
                     message="one fixer run per poll; the rest wait for the next poll")
            break
    return actions


def _load_app(cfg: Config, reader) -> Optional[github_app.AppCredentials]:
    """The App credential, or None when its secret has no value and a token secret is configured."""
    try:
        text = reader(cfg.github_app_secret_id, cfg.aws_region, "github-app")
    except CredentialNotConfigured:
        if cfg.github_token_secret_id:
            return None
        raise
    register_secret(text)
    app = github_app.parse_app_secret(text)
    register_secret(app.private_key)
    return app


def load_secrets(cfg: Config, log: JsonLogger, reader=None, minter=None, revoker=None) -> Dict[str, str]:
    """Load the Crew credential and the Kiro API key.

    Order: GITHUB_TOKEN in the environment, then the GitHub App secret (two
    installation tokens scoped to GITHUB_REPO: one for the poller, one with
    contents: write only for the fixer), then GITHUB_TOKEN_SECRET_ID. With App
    auth, secrets["github_app"] holds the App secret so main() can derive the
    bot login and revoke the tokens. If a later step fails, the tokens minted so
    far are revoked here, because main() never receives them.
    """
    reader = reader or read_secret
    minter = minter or github_app.mint_installation_token
    secrets = {"github_token": cfg.github_token, "kiro_api_key": os.environ.get("KIRO_API_KEY", "")}
    try:
        if not secrets["github_token"] and cfg.github_app_secret_id:
            app = _load_app(cfg, reader)
            if app is not None:
                secrets["github_app"] = json.dumps({"app_id": app.app_id, "installation_id": app.installation_id,
                                                    "private_key": app.private_key})
                secrets["github_token"] = minter(app, cfg.github_repo, cfg.github_api_url)
                register_secret(secrets["github_token"])
                secrets["fixer_github_token"] = minter(app, cfg.github_repo, cfg.github_api_url, {"contents": "write"})
                register_secret(secrets["fixer_github_token"])
        if not secrets["github_token"]:
            if not cfg.github_token_secret_id:
                raise ConfigError("set GITHUB_APP_SECRET_ID or GITHUB_TOKEN_SECRET_ID (or GITHUB_TOKEN for local runs)")
            secrets["github_token"] = reader(cfg.github_token_secret_id, cfg.aws_region, "github-token")
        if cfg.kiro_api_key_secret_id and not secrets["kiro_api_key"]:
            try:
                secrets["kiro_api_key"] = reader(cfg.kiro_api_key_secret_id, cfg.aws_region, "kiro-api-key")
            except CredentialNotConfigured:
                if not cfg.dry_run:
                    raise
                # "secret" names the secret; it is not a value.
                log.warning("credential_not_configured", secret="kiro-api-key", message="credential not configured (dry run continues)")  # nosec B106
    except BaseException:
        _revoke_app_tokens(cfg, secrets, log, revoker)
        raise
    for value in secrets.values():
        register_secret(value)
    return secrets


def _revoke_app_tokens(cfg: Config, secrets: Dict[str, str], log: JsonLogger, revoker=None) -> None:
    """Revoke the installation tokens of this poll; a failure is only a warning (they expire in an hour)."""
    if not secrets.get("github_app"):
        return
    revoker = revoker or github_app.revoke
    for key in ("github_token", "fixer_github_token"):
        if secrets.get(key):
            try:
                revoker(secrets[key], cfg.github_api_url)
            except Exception as exc:  # never fail the poll on cleanup
                log.warning("token_revoke_failed", token=key, error=str(exc))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="closed_loop_poller", description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", required=True, help="run one poll and exit")
    parser.parse_args(argv)
    log = JsonLogger("poller", path=os.environ.get("LOG_FILE") or None)
    cfg: Optional[Config] = None
    secrets: Dict[str, str] = {}
    try:
        cfg = Config.from_env()
        log.path = cfg.log_file or None
        secrets = load_secrets(cfg, log)
        if not cfg.ops_agent_bot_login:
            log.warning("bot_login_not_set", message="OPS_AGENT_BOT_LOGIN is empty: no finding is trusted, blocked pull requests go to a human")
        gh = GitHubClient(cfg.github_repo, secrets["github_token"], cfg.github_api_url)
        if not cfg.crew_login:
            if secrets.get("github_app"):
                app = github_app.parse_app_secret(secrets["github_app"])
                cfg.crew_login = github_app.app_bot_login(app, cfg.github_api_url)
            else:
                cfg.crew_login = gh.authenticated_login()
        run_once(cfg, gh, run_fixer, secrets, log)
    except CredentialNotConfigured as exc:
        log.warning("credential_not_configured", secret=exc.name, message="credential not configured; nothing to do until the secret has a value")
        return 0
    except ConfigError as exc:
        log.error("config_error", error=str(exc))
        return 2
    except GitHubError as exc:
        log.error("github_error", error=str(exc))
        return 1
    finally:
        if cfg is not None:
            _revoke_app_tokens(cfg, secrets, log)
    return 0


if __name__ == "__main__":
    sys.exit(main())
