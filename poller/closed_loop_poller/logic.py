"""Pure decision logic: which pull requests to fix, skip, or hand to a human.

Nothing here talks to GitHub, so every rule is unit-tested in isolation.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .config import Config

SKIP_PENDING = "SKIP_PENDING"
SKIP_PASSED = "SKIP_PASSED"
SKIP_NEEDS_HUMAN = "SKIP_NEEDS_HUMAN"
SKIP_ALREADY_HANDLED = "SKIP_ALREADY_HANDLED"
ESCALATE = "ESCALATE"
FIX = "FIX"

# Commit status states that mean the review blocked the change. Code Change
# Risk Analysis sets "failure" only for BLOCK; "error" is treated the same
# way so a broken review is never mistaken for a pass.
BLOCKED_STATES = {"failure", "error"}

_MARKER_RE = re.compile(r"<!-- closed-loop:round=(\d+) sha=([0-9a-f]{7,40}) -->")


@dataclass
class Action:
    kind: str
    reason: str
    round: Optional[int] = None
    findings: List[Dict[str, Any]] = field(default_factory=list)


def marker(round_number: int, sha: str) -> str:
    return "<!-- closed-loop:round=%d sha=%s -->" % (round_number, sha)


def label_names(pr: Dict[str, Any]) -> List[str]:
    return [label.get("name", "") for label in pr.get("labels", [])]


def rounds_used(labels: List[str], prefix: str = "closed-loop/round-") -> int:
    used = 0
    for name in labels:
        if name.startswith(prefix):
            suffix = name[len(prefix):]
            if suffix.isdigit():
                used = max(used, int(suffix))
    return used


def _login(comment: Dict[str, Any]) -> str:
    return (comment.get("user") or {}).get("login", "")


def is_trusted_finding(comment: Dict[str, Any], cfg: Config) -> bool:
    """A finding counts only if the verified Ops Agent bot wrote it.

    Both the login and the account type must match: a human account cannot
    have type "Bot", and a bot with a different login is not Ops Agent.
    An empty OPS_AGENT_BOT_LOGIN trusts nothing.
    """
    user = comment.get("user") or {}
    return bool(cfg.ops_agent_bot_login) and user.get("login") == cfg.ops_agent_bot_login and user.get("type") == "Bot"


def crew_markers(issue_comments: List[Dict[str, Any]], cfg: Config) -> List[Dict[str, Any]]:
    """Marker comments written by the Crew identity, oldest first."""
    found = []
    for comment in issue_comments:
        if cfg.crew_login and _login(comment) == cfg.crew_login:
            match = _MARKER_RE.search(comment.get("body") or "")
            if match:
                found.append({"round": int(match.group(1)), "sha": match.group(2), "created_at": comment.get("created_at", "")})
    return sorted(found, key=lambda m: m["created_at"])


def already_handled(sha: str, issue_comments: List[Dict[str, Any]], cfg: Config) -> bool:
    return any(m["sha"] == sha for m in crew_markers(issue_comments, cfg))


def _parse_time(value: str) -> Optional[datetime]:
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def stale_marker(sha: str, issue_comments: List[Dict[str, Any]], cfg: Config, now: Optional[datetime]) -> Optional[Dict[str, Any]]:
    """The newest Crew marker for sha if it is older than the fixer timeout.

    The marker is posted just before the fixer starts, and a finished fixer
    either pushes a new head commit or escalates. A marker for the unchanged
    head that is older than FIXER_TIMEOUT_SECONDS therefore means the fixer
    run was killed (unit timeout, reboot, instance replacement).
    """
    if now is None:
        return None
    for found in reversed(crew_markers(issue_comments, cfg)):
        if found["sha"] != sha:
            continue
        created = _parse_time(found["created_at"])
        if created is not None and (now - created).total_seconds() > cfg.fixer_timeout_seconds:
            return found
        return None
    return None


def trusted_findings(sha: str, comments: Dict[str, List[Dict[str, Any]]], cfg: Config) -> List[Dict[str, Any]]:
    """Findings from the Ops Agent bot for the current head commit.

    Inline review comments count when they were made on the head commit.
    Pull request (issue) comments count when they are newer than the last
    Crew marker, so findings from earlier rounds are not fixed twice.
    """
    findings = []
    for comment in comments.get("review", []):
        if not is_trusted_finding(comment, cfg):
            continue
        if sha not in (comment.get("commit_id"), comment.get("original_commit_id")):
            continue
        findings.append({
            "path": comment.get("path"),
            "line": comment.get("line") or comment.get("original_line"),
            "body": comment.get("body") or "",
            "url": comment.get("html_url"),
        })
    markers = crew_markers(comments.get("issue", []), cfg)
    since = markers[-1]["created_at"] if markers else ""
    for comment in comments.get("issue", []):
        if not is_trusted_finding(comment, cfg):
            continue
        if (comment.get("created_at") or "") <= since:
            continue
        findings.append({"path": None, "line": None, "body": comment.get("body") or "", "url": comment.get("html_url")})
    return findings


def decide(pr: Dict[str, Any], status: Optional[str], comments: Dict[str, List[Dict[str, Any]]], cfg: Config,
           now: Optional[datetime] = None) -> Action:
    """Decide what to do with one open pull request labeled for Crew.

    status is the state of cfg.status_context on the head commit (None when
    the review has not set it). comments holds "review" (inline) and "issue"
    (conversation) comments. now (UTC) enables the stale-marker check; when
    it is None, an existing marker always means SKIP_ALREADY_HANDLED.
    """
    labels = label_names(pr)
    sha = pr["head"]["sha"]
    if cfg.needs_human_label in labels:
        return Action(SKIP_NEEDS_HUMAN, "labeled %s" % cfg.needs_human_label)
    if status is None or status == "pending":
        return Action(SKIP_PENDING, "status %s is %s" % (cfg.status_context, status or "not set"))
    if status not in BLOCKED_STATES:
        return Action(SKIP_PASSED, "status is %s" % status)
    if already_handled(sha, comments.get("issue", []), cfg):
        stale = stale_marker(sha, comments.get("issue", []), cfg, now)
        if stale:
            return Action(ESCALATE, "the round %d fixer run on %s did not finish within %d s and the head did not change" % (
                stale["round"], sha[:12], cfg.fixer_timeout_seconds))
        return Action(SKIP_ALREADY_HANDLED, "marker for %s exists" % sha[:12])
    used = rounds_used(labels, cfg.round_label_prefix)
    if used >= cfg.max_rounds:
        return Action(ESCALATE, "still blocked after %d of %d rounds" % (used, cfg.max_rounds))
    findings = trusted_findings(sha, comments, cfg)
    if not findings:
        return Action(ESCALATE, "status is %s but no finding from the verified Ops Agent bot" % status)
    return Action(FIX, "blocked with %d trusted finding(s)" % len(findings), round=used + 1, findings=findings)
