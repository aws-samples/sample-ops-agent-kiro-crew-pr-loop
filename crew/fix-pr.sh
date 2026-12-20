#!/usr/bin/env bash
# Fix one pull request branch: clone it, have run-agent.sh run the
# closed-loop-fixer kiro-cli agent and `make test`, then check, commit, and
# push the agent's patch. Used by hand and by the poller.
# The GitHub token is read from the environment through a GIT_ASKPASS helper;
# it never appears on a command line, in a file, or in output. The agent runs
# without it, and on the Crew host it runs as a separate user (FIXER_AGENT_USER)
# that cannot reach instance metadata.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: fix-pr.sh OWNER/REPO PR_NUMBER BRANCH FINDINGS_JSON

Clones BRANCH of OWNER/REPO into a temporary directory. run-agent.sh then
clones that checkout into its own workspace, runs
  kiro-cli chat --no-interactive --agent closed-loop-fixer --trust-tools=<list>
with the findings file as data, runs `make test`, and returns a patch. This
script checks the patch, commits it with the message
"fix(crew): address Ops Agent BLOCK findings (round N)", and pushes BRANCH
(never force).

FINDINGS_JSON is a JSON object:
  {"round": 1, "head_sha": "...", "source": "...", "recommended_action": "BLOCK",
   "findings": [{"path": "...", "line": 49, "body": "..."}]}
"round" defaults to 1 when missing.

Environment:
  GITHUB_TOKEN         token with Contents read/write on OWNER/REPO (required); the
                       poller passes a GitHub App installation token limited to
                       contents: write and to OWNER/REPO
  OPS_AGENT_SPACE_ID   Agent Space ID the agent sends its inner-loop review to (required)
  DRY_RUN=1            clone, run the agent (skipped if kiro-cli is not signed in)
                       and `make test`, show the diff, but do not commit or push
  KIRO_TRUST_TOOLS     tools trusted up front (default: the agent's file, shell
                       and Ops Agent review tools). With --agent in headless
                       mode kiro-cli 3.11 runs only the agent's allowedTools,
                       so agents/closed-loop-fixer.json lists the same tools
                       (see crew/README.md)
  KIRO_AGENT           agent name (default: closed-loop-fixer, installed by power-setup.sh)
  CREW_GIT_NAME        commit author name  (default: shyamkulkarni; the poller sets
                       the Crew GitHub App bot user from its CREW_GIT_NAME)
  CREW_GIT_EMAIL       commit author email (default: 23065353+shyamkulkarni@users.noreply.github.com;
                       the poller sets the App bot's no-reply address from CREW_GIT_EMAIL)
  FIXER_AGENT_USER     run run-agent.sh as this user through sudo (the Crew host
                       sets crewagent); empty runs it as the current user
  AGENT_HOME_TEMPLATE, REQUIRE_NO_IMDS, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY,
  AWS_SESSION_TOKEN    passed through to run-agent.sh
  KEEP_WORKDIR=1       keep the temporary directory for inspection

Exit codes: 0 fix pushed (or dry run finished), 2 nothing to commit,
3 kiro-cli not signed in, 4 agent run failed, 5 tests failed,
6 change rejected by a safety check, 64 usage error.
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi
if [[ $# -ne 4 ]]; then
  usage >&2
  exit 64
fi

REPO="$1"
PR="$2"
BRANCH="$3"
FINDINGS="$4"
DRY_RUN="${DRY_RUN:-0}"
CREW_GIT_NAME="${CREW_GIT_NAME:-shyamkulkarni}"
CREW_GIT_EMAIL="${CREW_GIT_EMAIL:-23065353+shyamkulkarni@users.noreply.github.com}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
log() { printf '%s fix-pr %s\n' "$(date -u +%FT%TZ)" "$*" >&2; }

if [[ ! "${REPO}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then
  echo "OWNER/REPO is not valid: ${REPO}" >&2
  exit 64
fi
if [[ ! "${PR}" =~ ^[0-9]+$ ]]; then
  echo "PR_NUMBER must be a number: ${PR}" >&2
  exit 64
fi
if [[ -z "${BRANCH}" || "${BRANCH}" == "main" || "${BRANCH}" == -* ]] || ! git check-ref-format --branch "${BRANCH}" >/dev/null 2>&1; then
  echo "BRANCH must be a valid pull request branch other than main: ${BRANCH}" >&2
  exit 64
fi
if [[ ! -r "${FINDINGS}" ]]; then
  echo "Findings file not readable: ${FINDINGS}" >&2
  exit 64
fi
if [[ -z "${GITHUB_TOKEN:-}" ]]; then
  echo "GITHUB_TOKEN is not set." >&2
  exit 64
fi
if [[ -z "${OPS_AGENT_SPACE_ID:-}" ]]; then
  echo "OPS_AGENT_SPACE_ID is not set." >&2
  exit 64
fi

ROUND="$(python3 -c 'import json,sys; r=json.load(open(sys.argv[1])).get("round",1); print(int(r))' "${FINDINGS}")"

WORKDIR="$(mktemp -d)"
cleanup() {
  if [[ "${KEEP_WORKDIR:-0}" == "1" ]]; then
    log "kept workdir ${WORKDIR}"
  else
    rm -rf "${WORKDIR}"
  fi
}
trap cleanup EXIT

# Git ignores user and system config (no stored credential helpers); the only
# credential is the token handed over by this helper, which reads it from env.
export GIT_CONFIG_NOSYSTEM=1
export GIT_CONFIG_GLOBAL=/dev/null
export GIT_TERMINAL_PROMPT=0
ASKPASS="${WORKDIR}/askpass.sh"
cat >"${ASKPASS}" <<'EOF'
#!/bin/sh
case "$1" in
  Username*) echo x-access-token ;;
  *) printf '%s\n' "${GITHUB_TOKEN}" ;;
esac
EOF
chmod 700 "${ASKPASS}"

CLONE="${WORKDIR}/repo"
log "round=${ROUND} pr=${REPO}#${PR} branch=${BRANCH} dry_run=${DRY_RUN} cloning"
GIT_ASKPASS="${ASKPASS}" git clone --quiet --no-tags --branch "${BRANCH}" \
  "https://github.com/${REPO}.git" "${CLONE}"
GIT_ASKPASS="${ASKPASS}" git -C "${CLONE}" fetch --quiet --no-tags origin main:refs/remotes/origin/main
START_SHA="$(git -C "${CLONE}" rev-parse HEAD)"
log "head=${START_SHA}"

# A branch that ships its own Kiro config could add hooks or MCP servers to
# the agent run; refuse it and leave the pull request to a human.
if [[ -e "${CLONE}/.kiro" ]]; then
  log "branch contains .kiro/; refusing to run the agent on it"
  exit 6
fi
# run-agent.sh clones the branch into its own workspace; keep a local main
# so the agent can compare against it.
git -C "${CLONE}" branch --quiet --force main refs/remotes/origin/main
cp "${FINDINGS}" "${WORKDIR}/findings.json"

# The agent and `make test` run PR content, so they run as a separate user
# when FIXER_AGENT_USER is set (the Crew host sets crewagent). That user gets
# read access to this checkout and the findings only; the GitHub token, the
# askpass helper, and the push stay with this script.
PATCH="${WORKDIR}/fix.patch"
AGENT_ENV=(OPS_AGENT_SPACE_ID="${OPS_AGENT_SPACE_ID}" DRY_RUN="${DRY_RUN}")
for name in KIRO_API_KEY KIRO_AGENT KIRO_TRUST_TOOLS AWS_REGION AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AGENT_HOME_TEMPLATE REQUIRE_NO_IMDS; do
  if [[ -n "${!name:-}" ]]; then AGENT_ENV+=("${name}=${!name}"); fi
done
AGENT_ARGS=("${CLONE}" "${BRANCH}" "${WORKDIR}/findings.json" "${PR}" "${REPO}" "${ROUND}")
set +e
if [[ -n "${FIXER_AGENT_USER:-}" ]]; then
  setfacl -m "u:${FIXER_AGENT_USER}:rx" "${WORKDIR}"
  setfacl -R -m "u:${FIXER_AGENT_USER}:rX" "${CLONE}"
  setfacl -m "u:${FIXER_AGENT_USER}:r" "${WORKDIR}/findings.json"
  log "running the agent as ${FIXER_AGENT_USER}"
  # sudo resets the environment and keeps only the names in the sudoers
  # env_keep list (infra/templates/user-data.sh.tftpl). The patch file is
  # written by this user on purpose, so the redirect stays outside sudo.
  # shellcheck disable=SC2024
  sudo -n -u "${FIXER_AGENT_USER}" "${AGENT_ENV[@]}" \
    "${SCRIPT_DIR}/run-agent.sh" "${AGENT_ARGS[@]}" >"${PATCH}"
else
  env -i PATH="${PATH}" HOME="${HOME}" LANG="${LANG:-C.UTF-8}" "${AGENT_ENV[@]}" \
    "${SCRIPT_DIR}/run-agent.sh" "${AGENT_ARGS[@]}" >"${PATCH}"
fi
AGENT_CODE=$?
set -e
if [[ "${AGENT_CODE}" -ne 0 ]]; then
  log "agent step exited with ${AGENT_CODE}"
  exit "${AGENT_CODE}"
fi

if [[ ! -s "${PATCH}" ]]; then
  [[ "${DRY_RUN}" == "1" ]] && { log "dry run: the agent made no change"; exit 0; }
  log "nothing to commit"
  exit 2
fi
# Check the patch before it touches this checkout: no workflow or Kiro config
# changes and no symlinks.
# setfacl above changed every file's ctime, so refresh the index stat data
# first; otherwise `git apply --index` reports "does not match index".
git -C "${CLONE}" update-index -q --refresh || true
if ! git -C "${CLONE}" apply --check --index "${PATCH}"; then
  log "the agent's patch does not apply; refusing to push"
  exit 6
fi
if git -C "${CLONE}" apply --numstat "${PATCH}" | cut -f3- | grep -E '^"?(\.github|\.kiro)/' >/dev/null \
  || git -C "${CLONE}" apply --summary "${PATCH}" | grep -E 'mode 120000' >/dev/null; then
  log "the patch touches .github/ or .kiro/ or adds a symlink; refusing to push"
  exit 6
fi
git -C "${CLONE}" apply --index "${PATCH}"
git -C "${CLONE}" status --short >&2
git -C "${CLONE}" --no-pager diff --cached --stat >&2
if [[ "${DRY_RUN}" == "1" ]]; then
  log "dry run: not committing or pushing"
  exit 0
fi
GIT_AUTHOR_NAME="${CREW_GIT_NAME}" GIT_AUTHOR_EMAIL="${CREW_GIT_EMAIL}" \
GIT_COMMITTER_NAME="${CREW_GIT_NAME}" GIT_COMMITTER_EMAIL="${CREW_GIT_EMAIL}" \
  git -C "${CLONE}" -c core.hooksPath=/dev/null commit --quiet -m "fix(crew): address Ops Agent BLOCK findings (round ${ROUND})"
GIT_ASKPASS="${ASKPASS}" git -C "${CLONE}" -c core.hooksPath=/dev/null push --quiet origin "HEAD:refs/heads/${BRANCH}"
log "pushed $(git -C "${CLONE}" rev-parse HEAD) to ${BRANCH}"
