"""Poller settings, read from environment variables.

On the EC2 instance the values come from /etc/closed-loop/poller.env, which
holds no secrets: the Crew GitHub App credential (or a GitHub token) and the
Kiro API key are read from AWS Secrets Manager at run time
(GITHUB_APP_SECRET_ID or GITHUB_TOKEN_SECRET_ID, KIRO_API_KEY_SECRET_ID).
For local dry runs, GITHUB_TOKEN can be set in the shell instead.
"""

import os
import re
from dataclasses import dataclass
from typing import Mapping, Optional

DEFAULT_STATUS_CONTEXT = "aws-devops-agent/code-change-risk-analysis"
DEFAULT_FIXER_CMD = "/opt/closed-loop/crew/fix-pr.sh"


class ConfigError(Exception):
    """A required setting is missing or invalid."""


class CredentialNotConfigured(Exception):
    """A Secrets Manager secret exists but has no value yet."""

    def __init__(self, name: str):
        super().__init__("credential not configured: " + name)
        self.name = name


_TRUE = {"1", "true", "yes", "on"}
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


@dataclass
class Config:
    github_repo: str
    ops_agent_bot_login: str = ""
    crew_login: str = ""
    status_context: str = DEFAULT_STATUS_CONTEXT
    max_rounds: int = 3
    trigger_label: str = "crew"
    needs_human_label: str = "needs-human"
    round_label_prefix: str = "closed-loop/round-"
    dry_run: bool = False
    github_token: str = ""
    github_token_secret_id: str = ""
    github_app_secret_id: str = ""
    kiro_api_key_secret_id: str = ""
    ops_agent_space_id: str = ""
    crew_git_name: str = ""
    crew_git_email: str = ""
    fixer_cmd: str = DEFAULT_FIXER_CMD
    fixer_timeout_seconds: int = 2400
    fixer_log_file: str = ""
    log_file: str = ""
    aws_region: str = "us-east-1"
    github_api_url: str = "https://api.github.com"
    # Agent isolation on the Crew host: the agent and `make test` run as
    # fixer_agent_user with credentials from agent_role_arn only.
    fixer_agent_user: str = ""
    agent_role_arn: str = ""
    agent_home_template: str = ""
    require_no_imds: bool = False

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "Config":
        env = os.environ if env is None else env
        repo = env.get("GITHUB_REPO", "").strip()
        if not _REPO_RE.match(repo):
            raise ConfigError("GITHUB_REPO must be OWNER/REPO, got %r" % repo)
        try:
            max_rounds = int(env.get("MAX_ROUNDS", "3"))
            fixer_timeout = int(env.get("FIXER_TIMEOUT_SECONDS", "2400"))
        except ValueError as exc:
            raise ConfigError("MAX_ROUNDS and FIXER_TIMEOUT_SECONDS must be integers") from exc
        if max_rounds < 1:
            raise ConfigError("MAX_ROUNDS must be at least 1")
        api_url = env.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
        if not api_url.startswith("https://"):
            raise ConfigError("GITHUB_API_URL must use https")
        fixer_cmd = env.get("FIXER_CMD", DEFAULT_FIXER_CMD).strip() or DEFAULT_FIXER_CMD
        if not os.path.isabs(fixer_cmd):
            raise ConfigError("FIXER_CMD must be an absolute path, got %r" % fixer_cmd)
        return cls(
            github_repo=repo,
            ops_agent_bot_login=env.get("OPS_AGENT_BOT_LOGIN", "").strip(),
            crew_login=env.get("CREW_LOGIN", "").strip(),
            status_context=env.get("STATUS_CONTEXT", DEFAULT_STATUS_CONTEXT).strip() or DEFAULT_STATUS_CONTEXT,
            max_rounds=max_rounds,
            trigger_label=env.get("TRIGGER_LABEL", "crew").strip() or "crew",
            needs_human_label=env.get("NEEDS_HUMAN_LABEL", "needs-human").strip() or "needs-human",
            round_label_prefix=env.get("ROUND_LABEL_PREFIX", "closed-loop/round-").strip() or "closed-loop/round-",
            dry_run=env.get("DRY_RUN", "0").strip().lower() in _TRUE,
            github_token=env.get("GITHUB_TOKEN", ""),
            github_token_secret_id=env.get("GITHUB_TOKEN_SECRET_ID", "").strip(),
            github_app_secret_id=env.get("GITHUB_APP_SECRET_ID", "").strip(),
            kiro_api_key_secret_id=env.get("KIRO_API_KEY_SECRET_ID", "").strip(),
            ops_agent_space_id=env.get("OPS_AGENT_SPACE_ID", "").strip(),
            crew_git_name=env.get("CREW_GIT_NAME", "").strip(),
            crew_git_email=env.get("CREW_GIT_EMAIL", "").strip(),
            fixer_cmd=fixer_cmd,
            fixer_timeout_seconds=fixer_timeout,
            fixer_log_file=env.get("FIXER_LOG_FILE", "").strip(),
            log_file=env.get("LOG_FILE", "").strip(),
            aws_region=env.get("AWS_REGION", "us-east-1").strip() or "us-east-1",
            github_api_url=api_url,
            fixer_agent_user=env.get("FIXER_AGENT_USER", "").strip(),
            agent_role_arn=env.get("AGENT_ROLE_ARN", "").strip(),
            agent_home_template=env.get("AGENT_HOME_TEMPLATE", "").strip(),
            require_no_imds=env.get("REQUIRE_NO_IMDS", "0").strip().lower() in _TRUE,
        )


def read_secret(secret_id: str, region: str, name: str, client=None) -> str:
    """Return the current value of a Secrets Manager secret.

    Raises CredentialNotConfigured when the secret has no value yet (Terraform
    creates the secrets without values) or the value is blank.
    """
    if client is None:
        import boto3  # imported lazily so unit tests and local runs do not need AWS

        client = boto3.client("secretsmanager", region_name=region)
    try:
        response = client.get_secret_value(SecretId=secret_id)
    except Exception as exc:  # botocore ClientError without importing botocore
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
        if code == "ResourceNotFoundException":
            raise CredentialNotConfigured(name) from None
        raise
    value = (response.get("SecretString") or "").strip()
    if not value:
        raise CredentialNotConfigured(name)
    return value
