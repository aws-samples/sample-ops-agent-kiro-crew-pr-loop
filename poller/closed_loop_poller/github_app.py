"""GitHub App authentication for the Crew credential.

The App private key never leaves this process. Each poll signs a short JWT
(at most 10 minutes) and exchanges it for installation tokens that are
scoped to the one watched repository and expire after an hour. The poller
revokes them when the poll ends.

CLI (prints only the token or the login):

    python3 -m closed_loop_poller.github_app token --repo OWNER/REPO \\
        (--secret-id ARN [--region R] | --key-file PATH --app-id N --installation-id N) \\
        [--permissions contents=write,pull_requests=write]
    python3 -m closed_loop_poller.github_app login (--secret-id ... | --key-file ...)
"""

import argparse
import base64
import json
import os
import sys
import time
from dataclasses import dataclass
from typing import Dict, Optional

from .config import ConfigError, read_secret
from .github_client import GitHubClient
from .logging_util import redact

DEFAULT_API_URL = "https://api.github.com"


@dataclass
class AppCredentials:
    app_id: str
    installation_id: str
    private_key: str


def parse_app_secret(text: str) -> AppCredentials:
    """Parse the Secrets Manager value {"app_id", "installation_id", "private_key"}."""
    try:
        data = json.loads(text)
    except ValueError:
        raise ConfigError("the GitHub App secret is not valid JSON") from None
    if not isinstance(data, dict):
        raise ConfigError("the GitHub App secret must be a JSON object")
    app_id = str(data.get("app_id", "")).strip()
    installation_id = str(data.get("installation_id", "")).strip()
    private_key = data.get("private_key") or ""
    if not app_id.isdigit():
        raise ConfigError("the GitHub App secret needs a numeric app_id")
    if not installation_id.isdigit():
        raise ConfigError("the GitHub App secret needs a numeric installation_id")
    if not isinstance(private_key, str) or "PRIVATE KEY-----" not in private_key:
        raise ConfigError("the GitHub App secret needs a PEM private_key")
    return AppCredentials(app_id, installation_id, private_key)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def make_jwt(app_id: str, private_key_pem: str, now: Optional[int] = None) -> str:
    """Return an RS256 App JWT: issued 60 s in the past, valid for 9 minutes."""
    # Imported lazily so the poller tests and token-based runs do not need it.
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    now = int(time.time()) if now is None else now
    header = {"alg": "RS256", "typ": "JWT"}
    claims = {"iat": now - 60, "exp": now + 540, "iss": str(app_id)}
    signing_input = "%s.%s" % (
        _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8")),
        _b64url(json.dumps(claims, separators=(",", ":")).encode("utf-8")),
    )
    key = serialization.load_pem_private_key(private_key_pem.encode("utf-8"), password=None)
    signature = key.sign(signing_input.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return signing_input + "." + _b64url(signature)


def _app_client(app: AppCredentials, repo: str, api_url: str) -> GitHubClient:
    return GitHubClient(repo, make_jwt(app.app_id, app.private_key), api_url)


def mint_installation_token(app: AppCredentials, repo: str, api_url: str = DEFAULT_API_URL,
                            permissions: Optional[Dict[str, str]] = None, client=None) -> str:
    """Return an installation token that can reach only OWNER/REPO.

    The request names the one repository, and a response that lists any
    other repository is rejected.
    """
    client = client or _app_client(app, repo, api_url)
    body = {"repositories": [repo.split("/", 1)[1]]}
    if permissions:
        body["permissions"] = dict(permissions)
    response = client.create_installation_token(app.installation_id, body)
    names = [r.get("full_name", "") for r in (response.get("repositories") or [])]
    if [n.lower() for n in names] != [repo.lower()]:
        raise ConfigError("the installation token is not scoped to exactly %s (got %s)" % (repo, names))
    return response["token"]


def app_bot_login(app: AppCredentials, api_url: str = DEFAULT_API_URL, client=None) -> str:
    """Login that the App's comments and commits show: SLUG[bot]."""
    client = client or _app_client(app, "", api_url)
    return client.get_app()["slug"] + "[bot]"


def revoke(token: str, api_url: str = DEFAULT_API_URL, client=None) -> None:
    """Revoke an installation token before it expires."""
    client = client or GitHubClient("", token, api_url)
    client.revoke_installation_token()


def _parse_permissions(text: str) -> Dict[str, str]:
    permissions = {}
    for item in filter(None, (part.strip() for part in text.split(","))):
        name, sep, level = item.partition("=")
        if not sep or level not in ("read", "write"):
            raise ConfigError("--permissions takes NAME=read|write,... (got %r)" % item)
        permissions[name] = level
    return permissions


def _load_app(args) -> AppCredentials:
    if args.secret_id:
        return parse_app_secret(read_secret(args.secret_id, args.region, "github-app"))
    if not (args.key_file and args.app_id and args.installation_id):
        raise ConfigError("pass --secret-id, or --key-file with --app-id and --installation-id")
    with open(args.key_file, encoding="utf-8") as handle:
        private_key = handle.read()
    return parse_app_secret(json.dumps({"app_id": args.app_id, "installation_id": args.installation_id,
                                        "private_key": private_key}))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="closed_loop_poller.github_app",
                                     description="Mint a repo-scoped GitHub App installation token, or print the App bot login.")
    parser.add_argument("command", choices=["token", "login"])
    parser.add_argument("--repo", default="", help="OWNER/REPO the token is scoped to (required for token)")
    parser.add_argument("--secret-id", default="", help="Secrets Manager secret with app_id, installation_id, private_key")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION") or "us-east-1",
                        help="Region of the secret (default: AWS_REGION, else us-east-1)")
    parser.add_argument("--key-file", default="", help="PEM private key file (local use)")
    parser.add_argument("--app-id", default="")
    parser.add_argument("--installation-id", default="")
    parser.add_argument("--permissions", default="", help="NAME=read|write,... to narrow the token")
    parser.add_argument("--api-url", default=DEFAULT_API_URL)
    args = parser.parse_args(argv)
    try:
        app = _load_app(args)
        if args.command == "login":
            print(app_bot_login(app, args.api_url))
            return 0
        if "/" not in args.repo:
            raise ConfigError("token needs --repo OWNER/REPO")
        print(mint_installation_token(app, args.repo, args.api_url, _parse_permissions(args.permissions) or None))
        return 0
    except ConfigError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    except Exception as exc:  # GitHubError, AWS errors; the message is redacted
        print("error: %s: %s" % (type(exc).__name__, redact(str(exc))), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
