from closed_loop_poller import logic
from closed_loop_poller.main import run_once

from conftest import BOT, SHA1, RecordingFixer

SECRETS = {"github_token": "t"}
ROUNDS = ("crew", "closed-loop/round-1", "closed-loop/round-2", "closed-loop/round-3")


def test_rounds_used_reads_highest_label():
    assert logic.rounds_used(["crew"]) == 0
    assert logic.rounds_used(["closed-loop/round-1", "closed-loop/round-3", "closed-loop/round-x"]) == 3


def test_round_three_failure_escalates_once(cfg, gh, fixer, log):
    gh.add_pull(7, SHA1, labels=ROUNDS)
    gh.set_status(SHA1, "failure")
    gh.add_review_comment(7, BOT, "Bot", "BLOCK: still wrong.", SHA1)

    first = run_once(cfg, gh, fixer, SECRETS, log)
    second = run_once(cfg, gh, fixer, SECRETS, log)

    assert first[0].kind == logic.ESCALATE
    assert second[0].kind == logic.SKIP_NEEDS_HUMAN
    assert fixer.calls == []
    assert len(gh.label_writes("needs-human")) == 1
    assert len([w for w in gh.writes if w[0] == "comment"]) == 1


def test_round_two_failure_runs_round_three(cfg, gh, fixer, log):
    gh.add_pull(7, SHA1, labels=ROUNDS[:3])
    gh.set_status(SHA1, "failure")
    gh.add_review_comment(7, BOT, "Bot", "BLOCK: one more.", SHA1)
    actions = run_once(cfg, gh, fixer, SECRETS, log)
    assert actions[0].kind == logic.FIX and actions[0].round == 3
    assert gh.label_writes("closed-loop/round-3")


def test_fixer_failure_hands_off_to_human(cfg, gh, log):
    failing = RecordingFixer(exit_code=3)
    gh.add_pull(7, SHA1)
    gh.set_status(SHA1, "failure")
    gh.add_review_comment(7, BOT, "Bot", "BLOCK: wildcard.", SHA1)
    run_once(cfg, gh, failing, SECRETS, log)
    assert len(failing.calls) == 1
    assert len(gh.label_writes("needs-human")) == 1


def test_passed_and_pending_are_skipped(cfg, gh, fixer, log):
    gh.add_pull(1, SHA1)
    assert run_once(cfg, gh, fixer, SECRETS, log)[0].kind == logic.SKIP_PENDING
    gh.set_status(SHA1, "pending")
    assert run_once(cfg, gh, fixer, SECRETS, log)[0].kind == logic.SKIP_PENDING
    gh.set_status(SHA1, "success")
    assert run_once(cfg, gh, fixer, SECRETS, log)[0].kind == logic.SKIP_PASSED
    assert gh.writes == [] and fixer.calls == []


def test_dry_run_writes_nothing(cfg, gh, fixer, log):
    cfg.dry_run = True
    gh.add_pull(1, SHA1, labels=ROUNDS)
    gh.add_pull(2, "c" * 40)
    gh.set_status(SHA1, "failure")
    gh.set_status("c" * 40, "failure")
    gh.add_review_comment(2, BOT, "Bot", "BLOCK", "c" * 40)
    kinds = sorted(a.kind for a in run_once(cfg, gh, fixer, SECRETS, log))
    assert kinds == [logic.ESCALATE, logic.FIX]
    assert gh.writes == [] and fixer.calls == []
