#!/usr/bin/env bash
# Clean up the private demo repository after a run, so the demo commands can be
# run again exactly as written (seed-branch.sh ... risky/wildcard-iam-1, then
# scripts/demo.sh). Deletes finished risky/* branches only: a branch is
# deleted when no pull request from it is open and it is either merged into
# main or its head is the head of a closed pull request. Everything else is
# left alone and reported. Never touches main, never prints credentials.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: reset-demo.sh OWNER/REPO [--close-open-prs] [--dry-run]

Deletes every finished risky/* branch in OWNER/REPO, so that
github/seed-branch.sh can push the same branch names again and
scripts/demo.sh re-creates the default risky branches from main.

A branch is finished, and deleted, when:
  - no pull request from it is open, and
  - it has no commits that are not on main (it was merged), or its head
    commit is the head of a closed pull request (the run ended).
A branch that never had a pull request (for example one that
bootstrap-private-repo.sh or seed-branch.sh pushed and no run used) is kept;
it is ready to use. A branch with an open pull request, or with commits that
no pull request covered, is kept and reported.

  --close-open-prs  first close every open pull request from a risky/* branch
                    (with a comment), so a run that was left open is
                    finished and its branch deleted
  --dry-run         list what would be closed and deleted; change nothing

Exit status: 0 when nothing needs attention, 2 when a branch was kept because
of an open pull request or unreviewed commits. Refuses a repository that is not PRIVATE or is named
anycompany-crm. Authentication comes from the GitHub CLI (gh auth login).
EOF
}

FULL=""
DRY_RUN=0
CLOSE_OPEN=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --close-open-prs) CLOSE_OPEN=1; shift ;;
    -*) echo "Unknown option: $1" >&2; usage >&2; exit 64 ;;
    *)
      if [[ -n "${FULL}" ]]; then usage >&2; exit 64; fi
      FULL="$1"; shift ;;
  esac
done
if [[ ! "${FULL}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then
  echo "OWNER/REPO expected, got '${FULL}'" >&2
  usage >&2
  exit 64
fi
if [[ "${FULL#*/}" == "anycompany-crm" ]]; then
  echo "Refusing to modify ${FULL}: anycompany-crm is out of scope." >&2
  exit 1
fi

visibility="$(gh repo view "${FULL}" --json visibility -q .visibility 2>/dev/null || true)"
if [[ "${visibility}" != "PRIVATE" ]]; then
  echo "Refusing to continue: ${FULL} has visibility '${visibility}', expected PRIVATE." >&2
  exit 1
fi

# "risky/NAME SHA" per line. A failed listing stops the script (set -e).
branches="$(gh api --paginate "repos/${FULL}/git/matching-refs/heads/risky/" \
  --jq '.[] | (.ref | ltrimstr("refs/heads/")) + " " + .object.sha')"

deleted=0
kept=0
while read -r branch sha <&3; do
  [[ -z "${branch}" ]] && continue
  if [[ ! "${branch}" =~ ^risky/[A-Za-z0-9._-]+$ ]]; then
    echo "keep   ${branch}: not a risky/NAME branch"
    kept=$((kept + 1))
    continue
  fi
  open="$(gh pr list --repo "${FULL}" --head "${branch}" --state open --json number --jq '.[].number')"
  if [[ -n "${open}" && "${CLOSE_OPEN}" == "1" ]]; then
    for number in ${open}; do
      if [[ "${DRY_RUN}" == "1" ]]; then
        echo "would close pull request #${number} (${branch})"
      else
        gh pr close "${number}" --repo "${FULL}" \
          --comment "Closed by github/reset-demo.sh to reset the demo." >/dev/null
        echo "close  pull request #${number} (${branch})"
      fi
    done
    if [[ "${DRY_RUN}" == "1" ]]; then
      # The pull request would be closed with this head, so the branch is finished.
      echo "would delete ${branch} (${sha:0:12}, head of a pull request closed above)"
      deleted=$((deleted + 1))
      continue
    fi
    open=""
  fi
  if [[ -n "${open}" ]]; then
    echo "keep   ${branch}: pull request #${open//$'\n'/, #} is open (use --close-open-prs to close it)"
    kept=$((kept + 1))
    continue
  fi
  ahead="$(gh api "repos/${FULL}/compare/main...${branch}" --jq .ahead_by)"
  closed_heads="$(gh pr list --repo "${FULL}" --head "${branch}" --state all --json headRefOid,state \
    --jq '.[] | select(.state != "OPEN") | .headRefOid')"
  if [[ "${ahead}" != "0" && -z "${closed_heads}" ]]; then
    echo "keep   ${branch}: never had a pull request; ready to use"
    continue
  fi
  if [[ "${ahead}" == "0" ]]; then
    reason="merged into main"
  elif grep -qxF "${sha}" <<<"${closed_heads}"; then
    reason="head of a closed pull request"
  else
    echo "keep   ${branch}: ${ahead} commit(s) not on main that no closed pull request covers"
    kept=$((kept + 1))
    continue
  fi
  if [[ "${DRY_RUN}" == "1" ]]; then
    echo "would delete ${branch} (${sha:0:12}, ${reason})"
  else
    gh api -X DELETE "repos/${FULL}/git/refs/heads/${branch}" --silent
    echo "delete ${branch} (${sha:0:12}, ${reason})"
  fi
  deleted=$((deleted + 1))
done 3<<<"${branches}"

verb="Deleted"
[[ "${DRY_RUN}" == "1" ]] && verb="Would delete"
echo "${verb} ${deleted} branch(es), kept ${kept}."
if [[ "${kept}" -gt 0 ]]; then
  exit 2
fi
