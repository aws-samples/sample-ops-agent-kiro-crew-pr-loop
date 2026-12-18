import io
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from closed_loop_poller.config import Config  # noqa: E402
from closed_loop_poller.logging_util import JsonLogger, clear_secrets  # noqa: E402

REPO = "octo/demo"
BOT = "ops-agent-bot[bot]"
CREW = "crew-bot"
SHA1 = "a" * 40
SHA2 = "b" * 40


class FakeGitHub:
    """In-memory stand-in for GitHubClient that records every write."""

    def __init__(self):
        self.pulls = {}
        self.statuses = {}
        self.review = {}
        self.issue = {}
        self.writes = []
        self._clock = 0
        # Comment times start at the real current time, so markers are fresh
        # unless a test passes a later `now`.
        self.start = datetime.now(timezone.utc).replace(microsecond=0)

    def _now(self):
        self._clock += 1
        return (self.start + timedelta(seconds=self._clock)).strftime("%Y-%m-%dT%H:%M:%SZ")

    # setup helpers
    def add_pull(self, number, sha, labels=("crew",), branch="risky/wildcard-iam"):
        self.pulls[number] = {
            "number": number,
            "head": {"sha": sha, "ref": branch, "repo": {"full_name": REPO}},
            "labels": [{"name": name} for name in labels],
        }
        self.review.setdefault(number, [])
        self.issue.setdefault(number, [])

    def push(self, number, sha):
        self.pulls[number]["head"]["sha"] = sha

    def set_status(self, sha, state):
        self.statuses[sha] = state

    def add_review_comment(self, number, login, user_type, body, sha, path="infra/lambda-iam.tf", line=10):
        self.review[number].append({
            "user": {"login": login, "type": user_type},
            "body": body, "commit_id": sha, "original_commit_id": sha,
            "path": path, "line": line, "created_at": self._now(), "html_url": "https://example.invalid/c",
        })

    def add_issue_comment(self, number, login, user_type, body):
        self.issue[number].append({"user": {"login": login, "type": user_type}, "body": body, "created_at": self._now()})

    # GitHubClient interface
    def list_open_pulls(self, label):
        return [p for p in self.pulls.values() if label in {lab["name"] for lab in p["labels"]}]

    def commit_status(self, sha, context):
        return self.statuses.get(sha)

    def review_comments(self, number):
        return list(self.review[number])

    def issue_comments(self, number):
        return list(self.issue[number])

    def add_labels(self, number, labels):
        self.writes.append(("labels", number, list(labels)))
        existing = {lab["name"] for lab in self.pulls[number]["labels"]}
        for name in labels:
            if name not in existing:
                self.pulls[number]["labels"].append({"name": name})

    def post_comment(self, number, body):
        self.writes.append(("comment", number, body))
        self.add_issue_comment(number, CREW, "User", body)

    def label_writes(self, name):
        return [w for w in self.writes if w[0] == "labels" and name in w[2]]


class RecordingFixer:
    def __init__(self, exit_code=0):
        self.calls = []
        self.exit_code = exit_code

    def __call__(self, cfg, pr, action, secrets):
        self.calls.append({"pr": pr["number"], "round": action.round, "findings": action.findings})
        return self.exit_code


@pytest.fixture
def cfg():
    return Config(github_repo=REPO, ops_agent_bot_login=BOT, crew_login=CREW)


@pytest.fixture
def gh():
    return FakeGitHub()


@pytest.fixture
def fixer():
    return RecordingFixer()


@pytest.fixture
def log():
    return JsonLogger("test", stream=io.StringIO())


@pytest.fixture(autouse=True)
def _clear_secrets():
    clear_secrets()
    yield
    clear_secrets()
