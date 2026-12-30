"""github/reset-demo.sh deletes only finished demo branches.

A stub gh answers from a JSON scenario (and records closed pull requests in
it), and logs every call.
"""
import json
import os
import stat
import subprocess

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RESET = os.path.join(ROOT, "github", "reset-demo.sh")
REPO = "octo/demo"
A = "a" * 40
B = "b" * 40

GH_STUB = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
path = os.environ["STUB_STATE"]
state = json.load(open(path))
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(" ".join(args) + "\n")
def flag(name):
    return args[args.index(name) + 1] if name in args else None
branches = state.get("branches", {})
if args[:2] == ["repo", "view"]:
    print(state["visibility"])
elif args[:2] == ["pr", "list"]:
    prs = [pr for pr in state.get("prs", []) if pr["head"] == flag("--head")]
    for pr in prs:
        if flag("--state") == "open" and pr["state"] == "OPEN":
            print(pr["number"])
        elif flag("--state") == "all" and pr["state"] != "OPEN":
            print(branches[pr["head"]]["sha"] if pr.get("at_head") else pr.get("sha", "0" * 40))
elif args[:2] == ["pr", "close"]:
    for pr in state["prs"]:
        if str(pr["number"]) == args[2]:
            pr["state"] = "CLOSED"
            pr["at_head"] = True
    json.dump(state, open(path, "w"))
elif args[0] == "api" and "DELETE" in args:
    pass
elif args[0] == "api" and "matching-refs" in " ".join(args):
    for name, info in branches.items():
        print(name + " " + info["sha"])
elif args[0] == "api" and "/compare/main..." in args[1]:
    print(branches[args[1].split("...", 1)[1]]["ahead"])
else:
    sys.stderr.write("unexpected gh call: %s\n" % args)
    sys.exit(99)
'''


def _run(tmp_path, state, *flags, repo=REPO):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(GH_STUB)
    gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps(state))
    log = tmp_path / "gh.log"
    log.write_text("")
    env = dict(os.environ, PATH="%s:%s" % (bin_dir, os.environ["PATH"]),
               STUB_STATE=str(state_file), STUB_LOG=str(log))
    # Fixed argument list, no shell; the program is this repository's script.
    result = subprocess.run(["reset-demo.sh", repo, *flags], executable=RESET,  # nosec B603
                            env=env, capture_output=True, text=True, check=False)
    return result, log.read_text().splitlines()


def _deleted(calls):
    return sorted(call.split("/git/refs/heads/")[1].split()[0] for call in calls if "DELETE" in call)


def _closed(calls):
    return [call.split()[2] for call in calls if call.startswith("pr close")]


def _state(prs=(), **branches):
    return {"visibility": "PRIVATE", "branches": branches, "prs": list(prs)}


def test_merged_and_closed_runs_are_deleted_and_unused_branches_kept(tmp_path):
    state = _state(
        prs=[{"number": 2, "state": "MERGED", "head": "risky/wildcard-iam-1", "at_head": True},
             {"number": 3, "state": "CLOSED", "head": "risky/remove-db-timeout", "at_head": True}],
        **{"risky/wildcard-iam-1": {"sha": A, "ahead": 0},
           "risky/remove-db-timeout": {"sha": B, "ahead": 1},
           "risky/rename-account-name": {"sha": A, "ahead": 1}})
    result, calls = _run(tmp_path, state)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _deleted(calls) == ["risky/remove-db-timeout", "risky/wildcard-iam-1"]
    assert "risky/rename-account-name: never had a pull request" in result.stdout


def test_open_pull_request_keeps_the_branch_and_exits_2(tmp_path):
    state = _state(prs=[{"number": 4, "state": "OPEN", "head": "risky/wildcard-iam-1"}],
                   **{"risky/wildcard-iam-1": {"sha": A, "ahead": 1}})
    result, calls = _run(tmp_path, state)
    assert result.returncode == 2
    assert "pull request #4 is open" in result.stdout
    assert _deleted(calls) == [] and _closed(calls) == []


def test_close_open_prs_closes_then_deletes(tmp_path):
    state = _state(prs=[{"number": 4, "state": "OPEN", "head": "risky/wildcard-iam-1"}],
                   **{"risky/wildcard-iam-1": {"sha": A, "ahead": 1}})
    result, calls = _run(tmp_path, state, "--close-open-prs")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _closed(calls) == ["4"]
    assert _deleted(calls) == ["risky/wildcard-iam-1"]
    close = next(i for i, call in enumerate(calls) if call.startswith("pr close"))
    delete = next(i for i, call in enumerate(calls) if "DELETE" in call)
    assert close < delete


def test_commits_after_a_closed_pull_request_keep_the_branch(tmp_path):
    # The closed pull request ended at an older commit; the new one was never reviewed.
    state = _state(prs=[{"number": 3, "state": "CLOSED", "head": "risky/wildcard-iam-1", "sha": B}],
                   **{"risky/wildcard-iam-1": {"sha": A, "ahead": 2}})
    result, calls = _run(tmp_path, state)
    assert result.returncode == 2
    assert "2 commit(s) not on main" in result.stdout
    assert _deleted(calls) == []


def test_dry_run_changes_nothing(tmp_path):
    state = _state(prs=[{"number": 2, "state": "MERGED", "head": "risky/wildcard-iam-1", "at_head": True},
                        {"number": 5, "state": "OPEN", "head": "risky/wildcard-iam-2"}],
                   **{"risky/wildcard-iam-1": {"sha": A, "ahead": 0},
                      "risky/wildcard-iam-2": {"sha": B, "ahead": 1}})
    result, calls = _run(tmp_path, state, "--close-open-prs", "--dry-run")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "would delete risky/wildcard-iam-1" in result.stdout
    assert "would close pull request #5" in result.stdout
    assert _deleted(calls) == [] and _closed(calls) == []


def test_public_repository_is_refused(tmp_path):
    state = _state(**{"risky/wildcard-iam-1": {"sha": A, "ahead": 0}})
    state["visibility"] = "PUBLIC"
    result, calls = _run(tmp_path, state)
    assert result.returncode == 1
    assert _deleted(calls) == []


def test_anycompany_crm_is_refused_before_any_call(tmp_path):
    result, calls = _run(tmp_path, _state(), repo="octo/anycompany-crm")
    assert result.returncode == 1
    assert calls == []
