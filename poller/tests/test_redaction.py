import io
import json

import pytest

from closed_loop_poller import main as poller_main
from closed_loop_poller.config import CredentialNotConfigured, read_secret
from closed_loop_poller.logging_util import JsonLogger, redact, register_secret

# Built at run time so the source holds no token-shaped literals.
GH_TOKEN = "ghp_" + "A1b2C3d4" * 5
PAT = "github_pat_" + "11ABCDEFG0" * 4
AWS_KEY = "AKIA" + "ABCDEFGHIJKLMNOP"


@pytest.mark.parametrize(
    "secret",
    [GH_TOKEN, PAT, AWS_KEY, "gho_" + "x" * 36, "ghs_" + "y" * 36],
    ids=["classic-pat", "fine-grained-pat", "aws-key-id", "oauth-token", "app-token"],  # keep token-shaped values out of test IDs
)
def test_known_token_formats_are_redacted(secret):
    out = redact("value=%s end" % secret)
    assert secret not in out
    assert "[REDACTED]" in out


def test_bearer_header_is_redacted():
    out = redact("Authorization: Bearer abc.def-ghi")
    assert "abc.def-ghi" not in out


def test_registered_secret_is_redacted_in_json_log():
    kiro_key = "kiro-" + "k" * 30
    register_secret(kiro_key)
    stream = io.StringIO()
    JsonLogger("t", stream=stream).error("boom", error="failed with %s and %s" % (kiro_key, GH_TOKEN))
    line = stream.getvalue()
    record = json.loads(line)
    assert kiro_key not in line and GH_TOKEN not in line
    assert record["event"] == "boom"


class _Missing(Exception):
    response = {"Error": {"Code": "ResourceNotFoundException"}}


class _NoValueClient:
    def get_secret_value(self, SecretId):
        raise _Missing("no AWSCURRENT")


class _BlankClient:
    def get_secret_value(self, SecretId):
        return {"SecretString": "  "}


@pytest.mark.parametrize("client", [_NoValueClient(), _BlankClient()], ids=["no-version", "blank"])
def test_secret_without_value_is_not_configured(client):
    with pytest.raises(CredentialNotConfigured) as info:
        read_secret("arn:aws:secretsmanager:us-east-1:111122223333:secret:x", "us-east-1", "github-token", client=client)
    assert info.value.name == "github-token"


def test_main_logs_credential_not_configured_without_secret(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_REPO", "octo/demo")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN_SECRET_ID", "github-token-secret")
    monkeypatch.delenv("LOG_FILE", raising=False)

    def reader(secret_id, region, name, client=None):
        raise CredentialNotConfigured(name)

    monkeypatch.setattr(poller_main, "read_secret", reader)
    assert poller_main.main(["--once"]) == 0
    out = capsys.readouterr().out
    record = json.loads(out.strip().splitlines()[-1])
    assert record["event"] == "credential_not_configured"
    assert record["message"].startswith("credential not configured")


# Built at run time so the source holds no key-shaped literals.
PEM = "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIEow" + "Q" * 60 + "\n" + "Z" * 64 + "\n-----END " + "RSA PRIVATE KEY-----"
JWT = "eyJ" + "hbGciOiJSUzI1NiJ9" + ".eyJ" + "pc3MiOiIxIn0" + "." + "s1gnatur3_-" * 4


@pytest.mark.parametrize("text", [PEM, json.dumps({"private_key": PEM})], ids=["raw", "json-escaped"])
def test_pem_private_key_is_redacted(text):
    out = redact("secret=%s end" % text)
    assert "MIIEow" not in out and "Z" * 64 not in out
    assert out.startswith("secret=") and out.endswith(" end")


def test_jwt_is_redacted():
    out = redact("jwt %s done" % JWT)
    assert "s1gnatur3" not in out and "[REDACTED]" in out
