#!/usr/bin/env bash
# Install the AWS Ops Agent Kiro Power and the closed-loop-fixer custom agent
# for the current user, and print the environment the fixer needs.
# Writes only under ~/.kiro (or KIRO_HOME); reads no secrets.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: power-setup.sh AGENT_SPACE_ID [AWS_PROFILE] [AWS_REGION]

  AGENT_SPACE_ID  the demo Agent Space (terraform -chdir=infra output -raw agent_space_id)
  AWS_PROFILE     profile for SigV4 calls to Ops Agent; use "" on EC2 to use
                  the instance role (default: second-account)
  AWS_REGION      Region of the Agent Space; the agent's Ops Agent MCP
                  endpoint and SigV4 Region are set to it (default: us-east-1)

Steps:
  1. kiro-cli powers install aws-ops-agent
  2. Copy crew/agents/closed-loop-fixer.json to ~/.kiro/agents/ with its
     prompt pointing at this checkout's crew/steering/closed-loop-fixer.md
     and its Ops Agent MCP endpoint and Region set to AWS_REGION
  3. Print the environment variables to export before running fix-pr.sh

The agent declares the Ops Agent MCP server (SigV4 through mcp-proxy-for-aws)
itself, so the Power's own mcp.json and token variables are not needed.
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi
if [[ $# -lt 1 || $# -gt 3 ]]; then
  usage >&2
  exit 64
fi

SPACE_ID="$1"
PROFILE="${2-second-account}"
REGION="${3:-us-east-1}"
if [[ ! "${SPACE_ID}" =~ ^[0-9a-f-]{36}$ ]]; then
  echo "AGENT_SPACE_ID does not look like an Agent Space ID: ${SPACE_ID}" >&2
  exit 64
fi
if [[ ! "${REGION}" =~ ^[a-z]{2}(-[a-z]+)+-[0-9]+$ ]]; then
  echo "AWS_REGION does not look like an AWS Region code: ${REGION}" >&2
  exit 64
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGENT_SRC="${SCRIPT_DIR}/agents/closed-loop-fixer.json"
STEERING="${SCRIPT_DIR}/steering/closed-loop-fixer.md"
AGENTS_DIR="${KIRO_HOME:-${HOME}/.kiro}/agents"

command -v kiro-cli >/dev/null || { echo "kiro-cli not found (install: curl -fsSL https://cli.kiro.dev/install piped to bash)" >&2; exit 1; }
command -v uvx >/dev/null || echo "warning: uvx not found; the Ops Agent MCP server (mcp-proxy-for-aws) needs uv" >&2

kiro-cli powers install aws-ops-agent

mkdir -p "${AGENTS_DIR}"
python3 - "${AGENT_SRC}" "${STEERING}" "${AGENTS_DIR}/closed-loop-fixer.json" "${REGION}" <<'EOF'
import json, sys
src, steering, dest, region = sys.argv[1:5]
with open(src, encoding="utf-8") as handle:
    agent = json.load(handle)
agent["prompt"] = "file://" + steering
# The committed agent targets us-east-1. Point the MCP endpoint and the SigV4
# Region at the Agent Space's Region, so both always name the same Region.
args = agent["mcpServers"]["ops-agent"]["args"]
endpoint = [i for i, arg in enumerate(args) if arg.startswith("https://connect.aidevops.")]
flag = [i for i, arg in enumerate(args) if arg == "--region"]
if len(endpoint) != 1 or len(flag) != 1 or flag[0] + 1 >= len(args):
    sys.exit("closed-loop-fixer.json: expected one Ops Agent endpoint and one --region argument")
args[endpoint[0]] = "https://connect.aidevops." + region + ".api.aws/mcp"
args[flag[0] + 1] = region
with open(dest, "w", encoding="utf-8") as handle:
    json.dump(agent, handle, indent=2)
    handle.write("\n")
print("Installed agent closed-loop-fixer at " + dest + " (Ops Agent Region " + region + ")")
EOF

cat <<EOF
Export before running crew/fix-pr.sh:
  export OPS_AGENT_SPACE_ID=${SPACE_ID}
  export AWS_REGION=${REGION}
EOF
if [[ -n "${PROFILE}" ]]; then
  echo "  export AWS_PROFILE=${PROFILE}"
fi
