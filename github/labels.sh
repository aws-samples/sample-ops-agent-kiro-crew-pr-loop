#!/usr/bin/env bash
# Create or update the pull request labels the closed loop uses.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: labels.sh OWNER/REPO

Creates or updates these labels (gh label create --force):
  crew                 Crew may fix this pull request
  needs-human          the loop stopped; a person must take over
  closed-loop/round-1  Crew fix round 1 used
  closed-loop/round-2  Crew fix round 2 used
  closed-loop/round-3  Crew fix round 3 used (last round)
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

if [[ "${FULL#*/}" == "anycompany-crm" ]]; then
  echo "Refusing to modify ${FULL}: anycompany-crm is out of scope." >&2
  exit 1
fi

create() {
  gh label create "$1" --repo "${FULL}" --force --color "$2" --description "$3" >/dev/null
  echo "Label $1"
}

create "crew" "1d76db" "Kiro Crew may fix blocked findings on this pull request"
create "needs-human" "d93f0b" "Closed loop stopped; a person must take over"
create "closed-loop/round-1" "c5def5" "Crew fix round 1 used"
create "closed-loop/round-2" "bfd4f2" "Crew fix round 2 used"
create "closed-loop/round-3" "a2bdeb" "Crew fix round 3 used (last round)"
