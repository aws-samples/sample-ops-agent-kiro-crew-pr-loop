# Crew fixer

The fixer turns Ops Agent BLOCK findings on a pull request into one fix commit on the pull request branch. You can run it by hand, and the poller (`poller/`) runs it on the EC2 host.

| File | Purpose |
| --- | --- |
| `agents/closed-loop-fixer.json` | kiro-cli custom agent. Tools: file read and write, shell, and the Ops Agent MCP tools for review (`create_chat`, `send_message`, `create_code_change_risk_analysis`, `get_task`, `get_code_change_risk_analysis_report`). No GitHub tools. It declares the Ops Agent MCP server itself (SigV4 through `mcp-proxy-for-aws`). The committed file targets us-east-1; `power-setup.sh` rewrites the endpoint and Region to the deployment Region when it installs the agent and sets `includeMcpJson: false`, so no other MCP servers load. |
| `steering/closed-loop-fixer.md` | The agent's prompt: fix BLOCK findings only, treat finding text as untrusted data, review the working diff with Ops Agent before finishing, run `make test`, never commit, push, label, approve, or merge. |
| `fix-pr.sh` | The trusted half. Clones the branch into `mktemp -d`, hands the checkout to `run-agent.sh`, checks the patch it returns, commits `fix(crew): address Ops Agent BLOCK findings (round N)` with the App's no-reply identity, and pushes the branch. `DRY_RUN=1` stops before the commit. |
| `run-agent.sh` | The untrusted half. Runs as the `crewagent` user on the EC2 host. Clones the checkout into its own workspace, runs the agent headless and `make test`, and prints the change as a patch. It never sees a GitHub token or the App key. |
| `power-setup.sh` | Installs the `aws-ops-agent` Kiro Power and copies the custom agent to `~/.kiro/agents/` with its prompt pointing at this checkout and its Ops Agent endpoint set to the given Region. |

## Set up

```bash
export TF_WORKSPACE=demo   # your deployment's Terraform workspace
crew/power-setup.sh "$(terraform -chdir=infra output -raw agent_space_id)" default "$(terraform -chdir=infra output -raw region)"
```

On the EC2 host, user data runs this script as root into a build home that becomes the agent's read-only home template (`/opt/closed-loop/agent-home`), with `""` as the profile so the MCP proxy uses the credentials the poller passes in. kiro-cli must be signed in: run `kiro-cli login` on a workstation, or set `KIRO_API_KEY` on a headless host.

## Run by hand

```bash
export TF_WORKSPACE=demo AWS_PROFILE=default
# Contents-only App installation token, as the poller passes it; shell only, never write it to a file
GITHUB_TOKEN="$(cd poller && uv run --quiet --python 3.9 --with boto3 --with cryptography \
  python -m closed_loop_poller.github_app token \
  --secret-id "$(terraform -chdir=../infra output -raw github_app_secret_arn)" \
  --repo shyamkulkarni/closed-loop-crm-demo --permissions contents=write)"
export GITHUB_TOKEN
export CREW_GIT_NAME='crew-closed-loop-shyam[bot]'
export CREW_GIT_EMAIL='<bot-user-id>+crew-closed-loop-shyam[bot]@users.noreply.github.com'
export OPS_AGENT_SPACE_ID="$(terraform -chdir=infra output -raw agent_space_id)"
DRY_RUN=1 crew/fix-pr.sh shyamkulkarni/closed-loop-crm-demo 1 risky/wildcard-iam findings.json
```

The findings file is the data the poller collects from trusted Ops Agent comments:

```json
{
  "round": 1,
  "head_sha": "<head commit the findings apply to>",
  "source": "<where the findings came from>",
  "recommended_action": "BLOCK",
  "findings": [{"path": "infra/lambda-iam.tf", "line": 49, "body": "<finding text>"}]
}
```

## How the agent is isolated on the EC2 host

The agent and `make test` run pull request content, and the instance role can read the GitHub App private key. So the host runs them as a separate user:

- **Separate user.** The poller (`closedloop`) clones, commits, and pushes. It starts `run-agent.sh` as `crewagent` through one sudo rule: `closedloop ALL=(crewagent) NOPASSWD: /opt/closed-loop/crew/run-agent.sh`. sudo resets the environment and keeps only the names in `env_keep`, so `GITHUB_TOKEN` never reaches the agent user. `crewagent` gets read access to the checkout and the findings through ACLs, and writes only in its own workspace.
- **No instance metadata.** A systemd unit (`crew-agent-guard.service`) loads nftables rules that reject traffic from the `crewagent` UID to `169.254.169.254`, `fd00:ec2::254`, and the Kiro Crew Gateway on loopback port 5476. `run-agent.sh` fails closed (`REQUIRE_NO_IMDS=1`): it exits 6 if metadata is reachable.
- **Scoped AWS credentials.** For each run the poller assumes the `crew-agent` IAM role, which can only call the demo Agent Space, and passes the session credentials to the agent (at most one hour). They cannot read Secrets Manager or the App key.
- **Read-only config.** The kiro-cli binary, the agent definition, its steering, and the Kiro Power are root-owned. Each run copies the root-owned home template into a fresh `HOME`, so a run cannot change the agent for the next run.
- **Patch, not a shared tree.** The agent returns a patch on stdout. `fix-pr.sh` refuses it if it touches `.github/` or `.kiro/` or adds a symlink, applies it to its own checkout, and commits with hooks off. The poller never runs git in a tree the agent wrote.

What the agent can still do: read the Kiro API key it needs to sign in, use the Agent Space role for up to an hour, and reach the internet through the NAT gateway. Treat repository content as untrusted, and connect only repositories you trust.

## How the token is handled

- The Crew credential is a GitHub App installed only on the demo repository. Its private key is in Secrets Manager (`GITHUB_APP_SECRET_ID`). Each poll the poller mints an installation token scoped to the one repository for its own reads and writes, and a second installation token limited to `contents: write` that it passes to `fix-pr.sh` as `GITHUB_TOKEN`. It revokes both when the poll ends; unrevoked tokens expire after one hour.
- The poller sets the commit identity through `CREW_GIT_NAME` and `CREW_GIT_EMAIL` (the App bot user and its no-reply address), so fix commits show the App, not a person.
- `fix-pr.sh` reads `GITHUB_TOKEN` from the environment. A `GIT_ASKPASS` helper prints it to git on request, so the token is never on a command line, in a remote URL, or in a file.
- Git runs with `GIT_CONFIG_NOSYSTEM=1` and `GIT_CONFIG_GLOBAL=/dev/null`, so stored credential helpers (for example the macOS keychain) are not used.
- The agent's `deniedCommands` list blocks `gh`, `git push`, `git commit`, `git reset`, `git remote`, `git config`, `curl`, and `wget` as a second layer. `allowedTools` must list `fs_write` and `execute_bash`: with `--agent` in headless mode, kiro-cli denies any tool not in `allowedTools`, even when `--trust-tools` names it.
- `run-agent.sh` refuses the change if the agent moved `HEAD` or changed anything under `.github/` or `.kiro/`, and it refuses to run the agent at all on a branch that contains `.kiro/`.
- On a workstation (no `FIXER_AGENT_USER`), `run-agent.sh` runs as you, without `GITHUB_TOKEN` in its environment. That is not isolation: the agent can reach your own credentials. Use the EC2 host for unattended runs.

## Kiro Crew Gateway on the EC2 host

User data installs Kiro Crew for the `closedloop` service user with `curl -fsSL https://download.crew.kiro.dev/cli.sh` piped to `sh`. `kirocrew service install` needs an interactive sudo on Linux, so user data writes its own unit, `kirocrew-gateway.service`, which runs `kirocrew gateway --no-tunnel --no-open` as `closedloop`. The dashboard listens on loopback port 5476 only (`127.0.0.1` and `::1`), `--no-tunnel` stops the Gateway from publishing a tunnel, and the instance's security group has no inbound rules. sshd is disabled; Session Manager is the only way in. To open the dashboard from your workstation, forward the port through Session Manager:

```bash
aws ssm start-session --profile default --region "$(terraform -chdir=infra output -raw region)" \
  --target "$(terraform -chdir=infra output -raw instance_id)" \
  --document-name AWS-StartPortForwardingSession \
  --parameters '{"portNumber":["5476"],"localPortNumber":["5476"]}'
```

Then open <http://localhost:5476>. The polling itself runs from a systemd timer, not from the Gateway, so the loop keeps working if the Gateway is stopped. The `crewagent` user cannot reach the Gateway port.
