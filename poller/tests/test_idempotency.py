from closed_loop_poller import logic
from closed_loop_poller.main import run_once

from conftest import BOT, SHA1, SHA2

SECRETS = {"github_token": "t"}


def test_marker_format():
    assert logic.marker(2, SHA1) == "<!-- closed-loop:round=2 sha=%s -->" % SHA1


def test_same_failing_sha_is_fixed_once(cfg, gh, fixer, log):
    gh.add_pull(1, SHA1)
    gh.set_status(SHA1, "failure")
    gh.add_review_comment(1, BOT, "Bot", "BLOCK: wildcard.", SHA1)

    first = run_once(cfg, gh, fixer, SECRETS, log)
    second = run_once(cfg, gh, fixer, SECRETS, log)

    assert first[0].kind == logic.FIX and first[0].round == 1
    assert second[0].kind == logic.SKIP_ALREADY_HANDLED
    assert len(fixer.calls) == 1
    assert len(gh.label_writes("closed-loop/round-1")) == 1


def test_new_sha_after_fix_starts_next_round(cfg, gh, fixer, log):
    gh.add_pull(1, SHA1)
    gh.set_status(SHA1, "failure")
    gh.add_review_comment(1, BOT, "Bot", "BLOCK: wildcard.", SHA1)
    run_once(cfg, gh, fixer, SECRETS, log)

    gh.push(1, SHA2)
    assert run_once(cfg, gh, fixer, SECRETS, log)[0].kind == logic.SKIP_PENDING
    gh.set_status(SHA2, "failure")
    gh.add_review_comment(1, BOT, "Bot", "BLOCK: new problem in the fix.", SHA2)
    actions = run_once(cfg, gh, fixer, SECRETS, log)

    assert actions[0].kind == logic.FIX and actions[0].round == 2
    assert [c["round"] for c in fixer.calls] == [1, 2]
    assert [f["body"] for f in fixer.calls[1]["findings"]] == ["BLOCK: new problem in the fix."]


def test_marker_from_someone_else_does_not_count(cfg, gh, fixer, log):
    gh.add_pull(1, SHA1)
    gh.set_status(SHA1, "failure")
    gh.add_review_comment(1, BOT, "Bot", "BLOCK", SHA1)
    gh.add_issue_comment(1, "mallory", "User", logic.marker(1, SHA1))
    actions = run_once(cfg, gh, fixer, SECRETS, log)
    assert actions[0].kind == logic.FIX
    assert len(fixer.calls) == 1


def test_bot_issue_comment_before_marker_is_not_reused(cfg, gh, fixer, log):
    gh.add_pull(1, SHA1)
    gh.set_status(SHA1, "failure")
    gh.add_issue_comment(1, BOT, "Bot", "BLOCK: summary for round 1")
    run_once(cfg, gh, fixer, SECRETS, log)
    gh.push(1, SHA2)
    gh.set_status(SHA2, "failure")
    actions = run_once(cfg, gh, fixer, SECRETS, log)
    assert actions[0].kind == logic.ESCALATE
    assert len(fixer.calls) == 1
