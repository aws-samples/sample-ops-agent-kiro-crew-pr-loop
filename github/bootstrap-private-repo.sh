#!/usr/bin/env bash
# Create (or update) a PRIVATE GitHub repository from sample-app/ and push the
# seeded risky branches from sample-app/patches/. Idempotent: an existing
# private repository is reused, existing branches are left as they are.
# Never opens pull requests and never prints credentials.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: bootstrap-private-repo.sh OWNER REPO

Creates OWNER/REPO as a PRIVATE GitHub repository if it does not exist, pushes
sample-app/ (without patches/) as branch main, then creates one branch per
patch in sample-app/patches/:
  01-wildcard-iam.patch        -> risky/wildcard-iam
  02-remove-db-timeout.patch   -> risky/remove-db-timeout
  03-rename-account-name.patch -> risky/rename-account-name

Refuses to touch a repository that is public or named anycompany-crm.
Authentication comes from the GitHub CLI (gh auth login); no token is read
from or written to disk by this script.

Environment:
  SAMPLE_APP_DIR      sample app directory (default: ../sample-app next to this script)
  GIT_AUTHOR_NAME     commit author name  (default: shyamkulkarni)
  GIT_AUTHOR_EMAIL    commit author email (default: 23065353+shyamkulkarni@users.noreply.github.com)
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi
if [[ $# -ne 2 ]]; then
  usage >&2
  exit 64
fi

OWNER="$1"
REPO="$2"
FULL="${OWNER}/${REPO}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SAMPLE_APP_DIR="${SAMPLE_APP_DIR:-${SCRIPT_DIR}/../sample-app}"
export GIT_AUTHOR_NAME="${GIT_AUTHOR_NAME:-shyamkulkarni}"
export GIT_AUTHOR_EMAIL="${GIT_AUTHOR_EMAIL:-23065353+shyamkulkarni@users.noreply.github.com}"
export GIT_COMMITTER_NAME="${GIT_AUTHOR_NAME}"
export GIT_COMMITTER_EMAIL="${GIT_AUTHOR_EMAIL}"

declare -a BRANCHES=(
  "01-wildcard-iam.patch:risky/wildcard-iam"
  "02-remove-db-timeout.patch:risky/remove-db-timeout"
  "03-rename-account-name.patch:risky/rename-account-name"
)

if [[ "${REPO}" == "anycompany-crm" ]]; then
  echo "Refusing to modify ${FULL}: anycompany-crm is out of scope." >&2
  exit 1
fi
if [[ ! -d "${SAMPLE_APP_DIR}/backend" ]]; then
  echo "Sample app not found at ${SAMPLE_APP_DIR}" >&2
  exit 1
fi

# Use gh as the git credential helper for this script's git calls only.
git_gh() {
  git -c credential.helper= -c 'credential.helper=!gh auth git-credential' "$@"
}

visibility="$(gh repo view "${FULL}" --json visibility -q .visibility 2>/dev/null || true)"
if [[ -z "${visibility}" ]]; then
  echo "Creating private repository ${FULL}"
  gh repo create "${FULL}" --private \
    --description "Private demo: closed-loop agentic pull requests with AWS Ops Agent code change risk analysis" >/dev/null
  visibility="$(gh repo view "${FULL}" --json visibility -q .visibility)"
fi
if [[ "${visibility}" != "PRIVATE" ]]; then
  echo "Refusing to continue: ${FULL} has visibility ${visibility}, expected PRIVATE." >&2
  exit 1
fi
echo "Repository ${FULL} is PRIVATE"

work="$(mktemp -d)"
trap 'rm -rf "${work}"' EXIT
remote="https://github.com/${FULL}.git"

git -C "${work}" init -q -b main
git -C "${work}" remote add origin "${remote}"
if git_gh -C "${work}" ls-remote --exit-code --heads origin main >/dev/null 2>&1; then
  git_gh -C "${work}" fetch -q origin main
  git -C "${work}" checkout -q -B main origin/main
fi

# Mirror sample-app/ (without patches/ and build output) into the work tree.
rsync -a --delete \
  --exclude .git --exclude patches --exclude __pycache__ --exclude .pytest_cache \
  --exclude .terraform --exclude '*.tfstate*' --exclude .DS_Store \
  "${SAMPLE_APP_DIR}/" "${work}/"
git -C "${work}" add -A
if git -C "${work}" diff --cached --quiet && git -C "${work}" rev-parse -q --verify HEAD >/dev/null; then
  echo "main is up to date"
else
  git -C "${work}" commit -q -m "feat: AnyCompany CRM sample application"
  git_gh -C "${work}" push -q origin main
  echo "Pushed main"
fi

for entry in "${BRANCHES[@]}"; do
  patch="${entry%%:*}"
  branch="${entry#*:}"
  if git_gh -C "${work}" ls-remote --exit-code --heads origin "${branch}" >/dev/null 2>&1; then
    echo "Branch ${branch} already exists; leaving it unchanged"
    continue
  fi
  git -C "${work}" checkout -q -b "${branch}" main
  git -C "${work}" am -q --committer-date-is-author-date "${SAMPLE_APP_DIR}/patches/${patch}"
  git_gh -C "${work}" push -q origin "${branch}"
  git -C "${work}" checkout -q main
  echo "Pushed ${branch}"
done

echo "Done: https://github.com/${FULL} (private)"
