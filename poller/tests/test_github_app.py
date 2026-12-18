import base64
import io
import json

import pytest

from closed_loop_poller import github_app
from closed_loop_poller import main as poller_main
from closed_loop_poller.config import Config, ConfigError, CredentialNotConfigured
from closed_loop_poller.github_client import GitHubError
from closed_loop_poller.logging_util import JsonLogger

cryptography = pytest.importorskip("cryptography")
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import padding, rsa  # noqa: E402

REPO = "octo/demo"
# Secrets Manager IDs and a local credential for the fixtures. Not real values;
# named constants keep the literals out of keyword arguments that look like credentials.
APP_REF = "app"
PAT_REF = "tok"
KIRO_REF = "kiro"
LOCAL_PAT = "local"


@pytest.fixture(scope="module")
def rsa_key():
    # Generated at run time, so the source holds no key material.
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def pem(rsa_key):
    return rsa_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption()).decode("ascii")


@pytest.fixture
def app(pem):
    return github_app.AppCredentials("6254123", "193772373", pem)


def _secret(pem, **override):
    data = {"app_id": "6254123", "installation_id": "193772373", "private_key": pem}
    data.update(override)
    return json.dumps(data)


def _unb64(part):
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


class FakeAppClient:
    def __init__(self, repositories=(REPO,), slug="crew-app"):
        self.repositories = list(repositories)
        self.slug = slug
        self.calls = []
        self.count = 0

    def create_installation_token(self, installation_id, body):
        self.calls.append((installation_id, body))
        self.count += 1
        return {"token": "ghs_" + str(self.count) * 36,
                "repositories": [{"full_name": name} for name in self.repositories]}

    def get_app(self):
        return {"slug": self.slug}

    def revoke_installation_token(self):
        self.calls.append(("revoke",))


def test_jwt_header_claims_and_signature(rsa_key, pem):
    token = github_app.make_jwt("6254123", pem, now=1_000_000)
    header, claims, signature = token.split(".")
    assert json.loads(_unb64(header)) == {"alg": "RS256", "typ": "JWT"}
    assert json.loads(_unb64(claims)) == {"iat": 1_000_000 - 60, "exp": 1_000_000 + 540, "iss": "6254123"}
    rsa_key.public_key().verify(_unb64(signature), ("%s.%s" % (header, claims)).encode("ascii"),
                                padding.PKCS1v15(), hashes.SHA256())


def test_token_request_names_only_the_one_repo(app):
    client = FakeAppClient()
    token = github_app.mint_installation_token(app, REPO, client=client)
    assert token.startswith("ghs_")
    assert client.calls == [("193772373", {"repositories": ["demo"]})]


def test_token_request_passes_permissions(app):
    client = FakeAppClient()
    github_app.mint_installation_token(app, REPO, permissions={"contents": "write"}, client=client)
    assert client.calls[0][1] == {"repositories": ["demo"], "permissions": {"contents": "write"}}


@pytest.mark.parametrize("repositories", [("octo/other",), (REPO, "octo/other"), ()], ids=["other", "extra", "none"])
def test_token_for_the_wrong_repo_is_rejected(app, repositories):
    with pytest.raises(ConfigError):
        github_app.mint_installation_token(app, REPO, client=FakeAppClient(repositories))


# Built at run time so the source holds no key-shaped literals.
PEM_HEADER = "-----BEGIN " + "PRIVATE KEY-----"


@pytest.mark.parametrize("text", [
    "not json",
    "[]",
    json.dumps({"installation_id": "1", "private_key": PEM_HEADER}),
    json.dumps({"app_id": "x1", "installation_id": "1", "private_key": PEM_HEADER}),
    json.dumps({"app_id": "1", "private_key": PEM_HEADER}),
    json.dumps({"app_id": "1", "installation_id": "1", "private_key": "not a key"}),
], ids=["not-json", "not-object", "no-app-id", "bad-app-id", "no-installation", "no-pem"])
def test_bad_app_secret_is_a_config_error(text):
    with pytest.raises(ConfigError):
        github_app.parse_app_secret(text)


def test_parse_app_secret_accepts_numbers(pem):
    app = github_app.parse_app_secret(_secret(pem, app_id=6254123, installation_id=193772373))
    assert (app.app_id, app.installation_id) == ("6254123", "193772373")


def test_bot_login_is_slug_bot(app):
    assert github_app.app_bot_login(app, client=FakeAppClient(slug="crew-closed-loop-shyam")) == "crew-closed-loop-shyam[bot]"


def test_revoke_calls_delete(app):
    client = FakeAppClient()
    github_app.revoke("ghs_x", client=client)
    assert client.calls == [("revoke",)]


# load_secrets precedence


class Minter:
    def __init__(self):
        self.calls = []

    def __call__(self, app, repo, api_url, permissions=None):
        self.calls.append((repo, permissions))
        return "ghs_" + ("fixer" if permissions else "poller") + "x" * 30


def _reader(values):
    def reader(secret_id, region, name, client=None):
        value = values.get(name)
        if value is None:
            raise CredentialNotConfigured(name)
        return value
    return reader


def _log():
    return JsonLogger("t", stream=io.StringIO())


def test_app_secret_wins_over_token_secret(pem):
    cfg = Config(github_repo=REPO, github_app_secret_id=APP_REF, github_token_secret_id=PAT_REF)
    minter = Minter()
    secrets = poller_main.load_secrets(cfg, _log(), reader=_reader({"github-app": _secret(pem), "github-token": "pat"}),
                                       minter=minter)
    assert secrets["github_token"].startswith("ghs_poller")
    assert secrets["fixer_github_token"].startswith("ghs_fixer")
    assert minter.calls == [(REPO, None), (REPO, {"contents": "write"})]
    assert json.loads(secrets["github_app"])["installation_id"] == "193772373"


def test_empty_app_secret_falls_back_to_token_secret():
    cfg = Config(github_repo=REPO, github_app_secret_id=APP_REF, github_token_secret_id=PAT_REF)
    minter = Minter()
    secrets = poller_main.load_secrets(cfg, _log(), reader=_reader({"github-token": "pat-value"}), minter=minter)
    assert secrets["github_token"] == "pat-value"
    assert "fixer_github_token" not in secrets and "github_app" not in secrets
    assert minter.calls == []


def test_empty_app_secret_without_token_secret_is_not_configured():
    cfg = Config(github_repo=REPO, github_app_secret_id=APP_REF)
    with pytest.raises(CredentialNotConfigured) as info:
        poller_main.load_secrets(cfg, _log(), reader=_reader({}), minter=Minter())
    assert info.value.name == "github-app"


def test_github_token_env_wins_over_app(pem):
    cfg = Config(github_repo=REPO, github_token=LOCAL_PAT, github_app_secret_id=APP_REF)
    minter = Minter()
    secrets = poller_main.load_secrets(cfg, _log(), reader=_reader({"github-app": _secret(pem)}), minter=minter)
    assert secrets["github_token"] == LOCAL_PAT and minter.calls == []


def test_main_derives_crew_login_from_app_and_revokes_tokens(monkeypatch, pem, capsys):
    monkeypatch.setenv("GITHUB_REPO", REPO)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("CREW_LOGIN", raising=False)
    monkeypatch.delenv("LOG_FILE", raising=False)
    monkeypatch.setenv("GITHUB_APP_SECRET_ID", "app")
    monkeypatch.setenv("OPS_AGENT_BOT_LOGIN", "ops[bot]")
    monkeypatch.setattr(poller_main, "read_secret", _reader({"github-app": _secret(pem)}))
    monkeypatch.setattr(github_app, "mint_installation_token", Minter())
    monkeypatch.setattr(github_app, "app_bot_login", lambda app, api_url: "crew-closed-loop-shyam[bot]")
    revoked = []
    monkeypatch.setattr(github_app, "revoke", lambda token, api_url: revoked.append(token))
    seen = {}

    def fake_run_once(cfg, gh, fixer, secrets, log):
        seen["crew_login"] = cfg.crew_login
        seen["token"] = gh._token
        return []

    monkeypatch.setattr(poller_main, "run_once", fake_run_once)
    assert poller_main.main(["--once"]) == 0
    assert seen["crew_login"] == "crew-closed-loop-shyam[bot]"
    assert seen["token"].startswith("ghs_poller")
    assert [t[:10] for t in revoked] == ["ghs_poller", "ghs_fixerx"]
    out = capsys.readouterr().out
    assert "ghs_" not in out and "PRIVATE KEY" not in out


def test_failed_fixer_mint_revokes_the_poller_token(pem):
    cfg = Config(github_repo=REPO, github_app_secret_id=APP_REF)
    revoked = []

    def minter(app, repo, api_url, permissions=None):
        if permissions:
            raise GitHubError(503, "POST", "/app/installations/1/access_tokens", "unavailable")
        return "ghs_poller" + "x" * 30

    with pytest.raises(GitHubError):
        poller_main.load_secrets(cfg, _log(), reader=_reader({"github-app": _secret(pem)}), minter=minter,
                                 revoker=lambda token, api_url: revoked.append(token))
    assert [t[:10] for t in revoked] == ["ghs_poller"]


def test_failed_kiro_read_revokes_both_tokens(pem):
    cfg = Config(github_repo=REPO, github_app_secret_id=APP_REF, kiro_api_key_secret_id=KIRO_REF)
    revoked = []
    with pytest.raises(CredentialNotConfigured):
        poller_main.load_secrets(cfg, _log(), reader=_reader({"github-app": _secret(pem)}), minter=Minter(),
                                 revoker=lambda token, api_url: revoked.append(token))
    assert [t[:10] for t in revoked] == ["ghs_poller", "ghs_fixerx"]


def test_revoke_failure_is_a_warning(monkeypatch):
    stream = io.StringIO()
    log = JsonLogger("t", stream=stream)

    def boom(token, api_url):
        raise RuntimeError("network down")

    poller_main._revoke_app_tokens(Config(github_repo=REPO), {"github_app": "{}", "github_token": "a" * 10}, log, boom)
    record = json.loads(stream.getvalue().strip())
    assert record["event"] == "token_revoke_failed" and record["level"] == "WARNING"


def test_cli_login_prints_only_the_login(monkeypatch, tmp_path, pem, capsys):
    key = tmp_path / "key.pem"
    key.write_text(pem)
    monkeypatch.setattr(github_app, "app_bot_login", lambda app, api_url: "crew-closed-loop-shyam[bot]")
    assert github_app.main(["login", "--key-file", str(key), "--app-id", "6254123", "--installation-id", "193772373"]) == 0
    assert capsys.readouterr().out == "crew-closed-loop-shyam[bot]\n"


def test_cli_rejects_bad_permissions(monkeypatch, tmp_path, pem, capsys):
    key = tmp_path / "key.pem"
    key.write_text(pem)
    code = github_app.main(["token", "--repo", REPO, "--key-file", str(key), "--app-id", "1", "--installation-id", "2",
                            "--permissions", "contents=admin"])
    assert code == 2
    assert capsys.readouterr().out == ""
