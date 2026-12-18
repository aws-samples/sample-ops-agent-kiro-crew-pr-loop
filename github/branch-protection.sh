#!/usr/bin/env bash
# Apply classic branch protection to main so that no one, including
# repository administrators and the Crew credential, can merge without the
# Ops Agent status check passing and one approval from someone other than the
# last pusher.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: branch-protection.sh OWNER/REPO

Sets classic branch protection on main:
  required status check  aws-devops-agent/code-change-risk-analysis (strict: false)
  enforce_admins         true
  required reviews       1 approval, dismiss stale reviews, require last push approval
  force pushes/deletion  not allowed
Then prints the resulting protection.

Exit codes: 0 applied, 2 GitHub refused with HTTP 403 (for example, a private
repository on a plan without branch protection), 1 any other error.
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi
if [[ $# -ne 1 || "$1" != */* ]]; then
  usage >&2
  exit 64
fi
FULL="$1"
CONTEXT="${STATUS_CONTEXT:-aws-devops-agent/code-change-risk-analysis}"

if [[ "${FULL#*/}" == "anycompany-crm" ]]; then
  echo "Refusing to modify ${FULL}: anycompany-crm is out of scope." >&2
  exit 1
fi

body="$(cat <<EOF
{
  "required_status_checks": {"strict": false, "contexts": ["${CONTEXT}"]},
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "required_approving_review_count": 1,
    "dismiss_stale_reviews": true,
    "require_last_push_approval": true
  },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
EOF
)"

errfile="$(mktemp)"
trap 'rm -f "${errfile}"' EXIT
if ! printf '%s' "${body}" | gh api -X PUT "repos/${FULL}/branches/main/protection" --input - >/dev/null 2>"${errfile}"; then
  cat "${errfile}" >&2
  if grep -q "403" "${errfile}"; then
    echo "GitHub returned HTTP 403. Branch protection on a private repository needs GitHub Pro, Team, or Enterprise." >&2
    exit 2
  fi
  exit 1
fi

echo "Branch protection applied to ${FULL}@main:"
gh api "repos/${FULL}/branches/main/protection" --jq '{
  contexts: .required_status_checks.contexts,
  enforce_admins: .enforce_admins.enabled,
  required_approving_review_count: .required_pull_request_reviews.required_approving_review_count,
  dismiss_stale_reviews: .required_pull_request_reviews.dismiss_stale_reviews,
  require_last_push_approval: .required_pull_request_reviews.require_last_push_approval,
  allow_force_pushes: .allow_force_pushes.enabled,
  allow_deletions: .allow_deletions.enabled
}'
