#!/usr/bin/env bash
# Push one new risky branch to the private demo repository: main plus one
# patch from sample-app/patches/. Refuses an existing branch, a repository
# that is not PRIVATE, and anycompany-crm. Never opens pull requests and
# never prints credentials.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: seed-branch.sh OWNER/REPO PATCH_FILE NEW_BRANCH

Clones main of OWNER/REPO into a temporary directory, applies PATCH_FILE with
git am, and pushes it as NEW_BRANCH (which must match risky/NAME and must not
exist yet). Example:

  github/seed-branch.sh OWNER/closed-loop-crm-demo \
    sample-app/patches/01-wildcard-iam.patch risky/wildcard-iam-2

Refuses to touch a repository that is not PRIVATE or is named anycompany-crm.
Authentication comes from the GitHub CLI (gh auth login); no token is read
from or written to disk by this script.

Environment:
  GIT_AUTHOR_NAME     commit author name  (default: shyamkulkarni)
  GIT_AUTHOR_EMAIL    commit author email (default: 23065353+shyamkulkarni@users.noreply.github.com)
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi
if [[ $# -ne 3 ]]; then
  usage >&2
  exit 64
fi

FULL="$1"
PATCH_FILE="$2"
BRANCH="$3"
if [[ ! "${FULL}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then
  echo "OWNER/REPO expected, got ${FULL}" >&2
  exit 64
fi
if [[ ! "${BRANCH}" =~ ^risky/[A-Za-z0-9._-]+$ ]]; then
  echo "NEW_BRANCH must match risky/NAME, got ${BRANCH}" >&2
  exit 64
fi
if [[ ! -f "${PATCH_FILE}" ]]; then
  echo "Patch file not found: ${PATCH_FILE}" >&2
  exit 64
fi
PATCH_FILE="$(cd "$(dirname "${PATCH_FILE}")" && pwd)/$(basename "${PATCH_FILE}")"
export GIT_AUTHOR_NAME="${GIT_AUTHOR_NAME:-shyamkulkarni}"
export GIT_AUTHOR_EMAIL="${GIT_AUTHOR_EMAIL:-23065353+shyamkulkarni@users.noreply.github.com}"
export GIT_COMMITTER_NAME="${GIT_AUTHOR_NAME}"
export GIT_COMMITTER_EMAIL="${GIT_AUTHOR_EMAIL}"

if [[ "${FULL#*/}" == "anycompany-crm" ]]; then
  echo "Refusing to modify ${FULL}: anycompany-crm is out of scope." >&2
  exit 1
fi

# Use gh as the git credential helper for this script's git calls only.
git_gh() {
  git -c credential.helper= -c 'credential.helper=!gh auth git-credential' "$@"
}

visibility="$(gh repo view "${FULL}" --json visibility -q .visibility 2>/dev/null || true)"
if [[ "${visibility}" != "PRIVATE" ]]; then
  echo "Refusing to continue: ${FULL} has visibility '${visibility}', expected PRIVATE." >&2
  exit 1
fi

work="$(mktemp -d)"
trap 'rm -rf "${work}"' EXIT
git -C "${work}" init -q -b main
git -C "${work}" remote add origin "https://github.com/${FULL}.git"
if git_gh -C "${work}" ls-remote --exit-code --heads origin "${BRANCH}" >/dev/null 2>&1; then
  echo "Branch ${BRANCH} already exists in ${FULL}; choose a new name." >&2
  exit 1
fi
git_gh -C "${work}" fetch -q origin main
git -C "${work}" checkout -q -b "${BRANCH}" origin/main
git -C "${work}" am -q --committer-date-is-author-date "${PATCH_FILE}"
if git -C "${work}" diff --quiet origin/main HEAD; then
  echo "The patch leaves no net change against main; nothing to push." >&2
  exit 1
fi
git_gh -C "${work}" push -q origin "${BRANCH}"
echo "Pushed ${BRANCH} ($(git -C "${work}" diff --name-only origin/main HEAD | tr '\n' ' '))"
