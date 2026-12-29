#!/usr/bin/env bash
# End-to-end demo of the closed loop: private repository, labels, branch
# protection, a crew-labeled pull request opened by the Crew GitHub App from a
# seeded risky branch, the Ops Agent review status, then one poller run on the
# EC2 host through Systems Manager with its CloudWatch Logs output.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: scripts/demo.sh --repo OWNER/REPO [--branch risky/NAME] [--calibrate | --dry-run]

  --repo OWNER/REPO   private demo repository (created from sample-app/ if missing)
  --branch BRANCH     seeded branch to open the pull request from
                      (default: risky/wildcard-iam; others: risky/remove-db-timeout,
                      risky/rename-account-name, or one made by github/seed-branch.sh)
  --calibrate         open the pull request as the Crew GitHub App WITHOUT the crew
                      label, wait for the review status, print the login and type of
                      every comment author (to set OPS_AGENT_BOT_LOGIN) and the pull
                      request URL, then stop. The poller is not started.
  --dry-run           change nothing: show the open pull request for BRANCH (if any)
                      and run the poller locally with DRY_RUN=1, using the token
                      from `gh auth token` in this process's environment only
  -h, --help          show this help

Real run (no --calibrate, no --dry-run):
  1. checks that the AWS account of AWS_PROFILE matches terraform output account_id
  2. github/bootstrap-private-repo.sh, github/labels.sh, github/branch-protection.sh
     as your gh login (a 403 from branch protection is reported and the run continues)
  3. mints a short-lived installation token for the Crew GitHub App, scoped to REPO,
     and opens a pull request from BRANCH to main labeled crew as the App, or adds
     the crew label (as the App) to the open one, for example after --calibrate
  4. waits up to WAIT_MINUTES (default 30) for the commit status
     aws-devops-agent/code-change-risk-analysis on the head commit
  5. starts closed-loop-poller.service on the instance with aws ssm send-command
     and prints the poller's CloudWatch Logs
  The real run needs values in the GitHub App secret and the Kiro API key secret;
  --calibrate needs only the GitHub App secret. Both stop early if one is empty.
  The App token lives in a shell variable only and is passed inline as GH_TOKEN
  to the gh calls that write as the App; reads use your gh login.

Environment:
  AWS_PROFILE        AWS CLI profile for the demo account (default: default)
  AWS_REGION         Region (default: terraform output region, else us-east-1)
  TF_WORKSPACE       Terraform workspace whose outputs are used, for example demo
                     (Terraform reads it; unset means the default workspace)
  WAIT_MINUTES       minutes to wait for the review status (default: 30)
  OPS_AGENT_BOT_LOGIN, CREW_LOGIN
                     passed to the local dry-run poller (defaults: empty, gh login)
Requires: gh (signed in), aws, terraform (outputs from infra/), python3, uv.
EOF
}

REPO=""
BRANCH="risky/wildcard-iam"
DRY_RUN=0
CALIBRATE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo) REPO="${2:-}"; shift 2 ;;
    --branch) BRANCH="${2:-}"; shift 2 ;;
    --calibrate) CALIBRATE=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 64 ;;
  esac
done

if [[ ! "${REPO}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then
  echo "--repo OWNER/REPO is required" >&2
  exit 64
fi
if [[ ! "${BRANCH}" =~ ^risky/[A-Za-z0-9._-]+$ ]]; then
  echo "--branch must be one of the seeded risky/* branches: ${BRANCH}" >&2
  exit 64
fi
if [[ "${REPO#*/}" == "anycompany-crm" ]]; then
  echo "Refusing to run against anycompany-crm" >&2
  exit 64
fi
if [[ "${DRY_RUN}" == "1" && "${CALIBRATE}" == "1" ]]; then
  echo "--calibrate and --dry-run cannot be combined" >&2
  exit 64
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export AWS_PROFILE="${AWS_PROFILE:-default}"
export AWS_REGION="${AWS_REGION:-$(terraform -chdir="${ROOT}/infra" output -raw region 2>/dev/null || echo us-east-1)}"
CONTEXT="aws-devops-agent/code-change-risk-analysis"
WAIT_MINUTES="${WAIT_MINUTES:-30}"

say() { printf '\n== %s\n' "$*"; }
tf_out() { terraform -chdir="${ROOT}/infra" output -raw "$1"; }
open_pr() {
  gh pr list --repo "${REPO}" --head "${BRANCH}" --base main --state open --json number --jq '.[0].number // empty'
}
status_of() {
  gh api "repos/${REPO}/commits/$1/status" --jq ".statuses[] | select(.context == \"${CONTEXT}\") | .state" || true
}
secret_has_value() {
  # Reads only the version metadata, never the secret value.
  local stages
  stages="$(aws secretsmanager describe-secret --secret-id "$1" --query VersionIdsToStages --output json)"
  [[ "${stages}" != "null" && "${stages}" != "{}" ]]
}
check_account() {
  # Stops before any write when AWS_PROFILE and the Terraform workspace point at different accounts.
  local actual expected
  actual="$(aws sts get-caller-identity --query Account --output text)"
  expected="$(tf_out account_id 2>/dev/null || true)"
  if [[ -z "${expected}" || "${actual}" != "${expected}" ]]; then
    echo "AWS_PROFILE ${AWS_PROFILE} is account ${actual}, but terraform output account_id in workspace ${TF_WORKSPACE:-default} is '${expected}'." >&2
    echo "Set AWS_PROFILE and TF_WORKSPACE for the same deployment (for example AWS_PROFILE=default TF_WORKSPACE=demo)." >&2
    exit 64
  fi
  echo "AWS account matches Terraform workspace ${TF_WORKSPACE:-default}"
}
app_token() {
  # Prints only the token; the caller keeps it in a variable and never echoes it.
  (
    cd "${ROOT}/poller"
    uv run --quiet --python 3.9 --with boto3 --with cryptography \
      python -m closed_loop_poller.github_app token \
      --secret-id "$(tf_out github_app_secret_arn)" --region "${AWS_REGION}" --repo "${REPO}"
  )
}

if [[ "${DRY_RUN}" == "1" ]]; then
  say "Dry run for ${REPO} (${BRANCH}); nothing is written to GitHub or AWS"
  echo "Would check: AWS account of ${AWS_PROFILE} equals terraform output account_id (workspace ${TF_WORKSPACE:-default})"
  echo "Would run: github/bootstrap-private-repo.sh ${REPO%%/*} ${REPO#*/}"
  echo "Would run: github/labels.sh ${REPO}"
  echo "Would run: github/branch-protection.sh ${REPO}"
  PR="$(open_pr)"
  if [[ -n "${PR}" ]]; then
    echo "Open pull request for ${BRANCH}: #${PR} ($(gh pr view "${PR}" --repo "${REPO}" --json url --jq .url))"
    SHA="$(gh pr view "${PR}" --repo "${REPO}" --json headRefOid --jq .headRefOid)"
    STATE="$(status_of "${SHA}")"
    echo "Status ${CONTEXT} on ${SHA:0:12}: ${STATE:-not set}"
    echo "Would add label crew to #${PR} as the Crew GitHub App"
  else
    echo "Would open a pull request from ${BRANCH} to main with label crew, as the Crew GitHub App"
  fi
  say "Poller, local, DRY_RUN=1"
  GITHUB_TOKEN="$(gh auth token)"
  export GITHUB_TOKEN
  (
    cd "${ROOT}/poller"
    DRY_RUN=1 GITHUB_REPO="${REPO}" \
      OPS_AGENT_BOT_LOGIN="${OPS_AGENT_BOT_LOGIN:-}" \
      CREW_LOGIN="${CREW_LOGIN:-$(gh api user --jq .login)}" \
      python3 -m closed_loop_poller --once
  )
  say "Dry run finished"
  exit 0
fi

say "Checking the AWS account"
check_account

if [[ "${CALIBRATE}" == "1" ]]; then
  REQUIRED_SECRETS=(github_app_secret_arn)
else
  REQUIRED_SECRETS=(github_app_secret_arn kiro_api_key_secret_arn)
fi
say "Checking that the Crew secrets have values"
for output in "${REQUIRED_SECRETS[@]}"; do
  if ! secret_has_value "$(tf_out "${output}")"; then
    echo "The secret in terraform output ${output} has no value yet (README.md, Deploy step 4)." >&2
    echo "Store it with aws secretsmanager put-secret-value, or run with --dry-run." >&2
    exit 3
  fi
done

say "Private repository, labels, branch protection"
"${ROOT}/github/bootstrap-private-repo.sh" "${REPO%%/*}" "${REPO#*/}"
"${ROOT}/github/labels.sh" "${REPO}"
if ! "${ROOT}/github/branch-protection.sh" "${REPO}"; then
  echo "warning: branch protection was not applied (it needs a paid GitHub plan for a private repository); the merge gate is procedural until it is" >&2
fi

say "Minting a Crew GitHub App installation token scoped to ${REPO}"
APP_TOKEN="$(app_token)"
if [[ -z "${APP_TOKEN}" ]]; then
  echo "No installation token was minted" >&2
  exit 1
fi
# Revoke the token as soon as the App calls are done (best effort; it expires in an hour anyway).
revoke_app_token() {
  if [[ -n "${APP_TOKEN:-}" ]]; then
    GH_TOKEN="${APP_TOKEN}" gh api -X DELETE installation/token --silent 2>/dev/null ||
      echo "warning: could not revoke the installation token; it expires within an hour" >&2
  fi
  unset APP_TOKEN
}
trap revoke_app_token EXIT

say "Pull request from ${BRANCH}"
PR="$(open_pr)"
if [[ -z "${PR}" ]]; then
  PR="$(GH_TOKEN="${APP_TOKEN}" gh api -X POST "repos/${REPO}/pulls" \
    -f base=main -f head="${BRANCH}" -f title="Demo: ${BRANCH#risky/}" \
    -f body="Seeded risky change for the closed-loop demo, opened by the Crew GitHub App. Crew fixes BLOCK findings; a human approves and merges." \
    --jq .number)"
  echo "Opened pull request #${PR} as the Crew GitHub App"
else
  echo "Reusing open pull request #${PR}"
fi
if [[ "${CALIBRATE}" == "0" ]]; then
  GH_TOKEN="${APP_TOKEN}" gh api -X POST "repos/${REPO}/issues/${PR}/labels" -f 'labels[]=crew' --silent
  echo "Added label crew as the Crew GitHub App"
fi
revoke_app_token
trap - EXIT
SHA="$(gh pr view "${PR}" --repo "${REPO}" --json headRefOid --jq .headRefOid)"
URL="$(gh pr view "${PR}" --repo "${REPO}" --json url --jq .url)"
echo "Pull request #${PR}, head ${SHA:0:12}, author $(gh pr view "${PR}" --repo "${REPO}" --json author --jq .author.login)"

say "Waiting up to ${WAIT_MINUTES} minutes for ${CONTEXT}"
STATE=""
for ((i = 0; i < WAIT_MINUTES * 2; i++)); do
  STATE="$(status_of "${SHA}")"
  if [[ -n "${STATE}" && "${STATE}" != "pending" ]]; then
    break
  fi
  sleep 30
done
echo "Status: ${STATE:-not set}"

if [[ "${CALIBRATE}" == "1" ]]; then
  say "Review comment authors (login<TAB>type)"
  gh api --paginate "repos/${REPO}/pulls/${PR}/comments" --jq '.[].user|[.login,.type]|@tsv' | sort -u
  say "Conversation comment authors (login<TAB>type)"
  gh api --paginate "repos/${REPO}/issues/${PR}/comments" --jq '.[].user|[.login,.type]|@tsv' | sort -u
  say "Calibration finished: ${URL}"
  echo "Set ops_agent_bot_login to the Bot login above, apply Terraform, then rerun without --calibrate to add the crew label."
  exit 0
fi

INSTANCE_ID="$(tf_out instance_id)"
LOG_GROUP="$(tf_out poller_log_group)"
say "Starting the poller on ${INSTANCE_ID}"
COMMAND_ID="$(aws ssm send-command --instance-ids "${INSTANCE_ID}" \
  --document-name AWS-RunShellScript \
  --comment "closed-loop demo: one poller run" \
  --parameters 'commands=["systemctl start closed-loop-poller.service","systemctl --no-pager status closed-loop-poller.service | head -5"]' \
  --query Command.CommandId --output text)"
aws ssm wait command-executed --command-id "${COMMAND_ID}" --instance-id "${INSTANCE_ID}" || true
aws ssm get-command-invocation --command-id "${COMMAND_ID}" --instance-id "${INSTANCE_ID}" \
  --query '[Status, StandardOutputContent]' --output text

say "Poller logs (${LOG_GROUP}, last 15 minutes)"
sleep 10
aws logs tail "${LOG_GROUP}" --since 15m --format short
say "Done. ${URL}: approve and merge as a human (for example your gh login); the Crew GitHub App authored the pull request and pushes the fixes, and it never approves or merges."
