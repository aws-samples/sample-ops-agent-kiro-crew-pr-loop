# Poller

One run of the poller looks at every open pull request labeled `crew` in one repository and decides what to do with it. On the EC2 host a systemd timer (`closed-loop-poller.timer`) starts it 2 minutes after boot and then every 5 minutes. It uses only the Python 3.9 standard library, plus boto3 to read Secrets Manager and `cryptography` to sign the GitHub App JWT.

## Decisions

For each pull request, `closed_loop_poller/logic.py` `decide()` returns one action:

| Action | When |
| --- | --- |
| `SKIP_NEEDS_HUMAN` | The pull request has the `needs-human` label. |
| `SKIP_PENDING` | The `aws-devops-agent/code-change-risk-analysis` status on the head commit is missing or `pending`. |
| `SKIP_PASSED` | The status is `success` (Standard or Deploy with Caution). Those findings are for the human reviewer. |
| `SKIP_ALREADY_HANDLED` | A marker comment `<!-- closed-loop:round=N sha=SHA -->` for the head commit exists, written by `CREW_LOGIN`, and is at most `FIXER_TIMEOUT_SECONDS` old. |
| `ESCALATE` | The status is `failure` or `error` and one of these holds: `MAX_ROUNDS` rounds were used; no finding came from the verified Ops Agent bot; or the marker for the unchanged head commit is older than `FIXER_TIMEOUT_SECONDS`, which means the fixer run was killed (unit timeout, reboot, instance replacement) before it pushed or escalated. The poller adds `needs-human` and one comment. |
| `FIX` | The status is `failure`, fewer than `MAX_ROUNDS` rounds were used, and the bot left findings on the head commit. The poller posts the marker, adds `closed-loop/round-N`, and runs `crew/fix-pr.sh` with the findings as a JSON file. If the fixer exits non-zero or times out, the pull request gets `needs-human`. |

Each run starts the fixer at most once. Other blocked pull requests wait for the next poll, so one run stays under the unit's `TimeoutStartSec=50min` with the default 40-minute fixer timeout.

A finding is trusted only when the comment author's login equals `OPS_AGENT_BOT_LOGIN` and the author's type is `Bot`. Inline review comments count when they were made on the head commit; conversation comments count when they are newer than the last Crew marker. Every other comment, including a human comment with the same text, is ignored, because pull request comments are a prompt-injection path.

State lives on the pull request (round labels and marker comments), so runs are idempotent and the instance keeps no database.

## Settings

| Variable | Default | Purpose |
| --- | --- | --- |
| `GITHUB_REPO` | (required) | `OWNER/REPO` to watch. |
| `OPS_AGENT_BOT_LOGIN` | empty | Login that posts Ops Agent review comments. Not documented; set it to the login on the first real review. Empty trusts nothing. |
| `CREW_LOGIN` | App `slug[bot]` or `GET /user` | Login of the Crew credential, which writes the markers. With App auth it comes from `GET /app`. |
| `GITHUB_APP_SECRET_ID` | empty | Secrets Manager secret with the Crew GitHub App credential, JSON `{"app_id", "installation_id", "private_key"}`. Each poll signs a 9-minute JWT, mints two installation tokens scoped to `GITHUB_REPO` (one for the poller, one with only `contents: write` for the fixer) and revokes both when the poll ends. |
| `GITHUB_TOKEN_SECRET_ID` / `GITHUB_TOKEN` | | Secrets Manager secret with a token, used when the App secret is not set or has no value yet, or a token in the environment for local runs (wins over both secrets). |
| `CREW_GIT_NAME`, `CREW_GIT_EMAIL` | empty | Commit identity passed to the fixer, for example the App bot user and its no-reply address. |
| `KIRO_API_KEY_SECRET_ID` | empty | Secrets Manager secret with the Kiro API key, passed to the fixer as `KIRO_API_KEY`. |
| `OPS_AGENT_SPACE_ID` | empty | Agent Space for the fixer's inner-loop review. |
| `STATUS_CONTEXT` | `aws-devops-agent/code-change-risk-analysis` | Commit status to read. |
| `MAX_ROUNDS` | `3` | Fix rounds before `needs-human`. |
| `TRIGGER_LABEL`, `NEEDS_HUMAN_LABEL`, `ROUND_LABEL_PREFIX` | `crew`, `needs-human`, `closed-loop/round-` | Labels. |
| `DRY_RUN` | `0` | `1` logs each decision and writes nothing to GitHub. |
| `FIXER_CMD` | `/opt/closed-loop/crew/fix-pr.sh` | Fixer script (absolute path). |
| `FIXER_TIMEOUT_SECONDS` | `2400` | Fixer run limit; also the age after which a marker on an unchanged head counts as a killed run. Keep it below the unit's `TimeoutStartSec` (50 minutes). |
| `LOG_FILE`, `FIXER_LOG_FILE` | empty | JSON-lines log files that the CloudWatch agent ships. |
| `FIXER_AGENT_USER` | empty | Run the agent and `make test` as this user through sudo (the EC2 host sets `crewagent`). See `crew/README.md`. |
| `AGENT_ROLE_ARN` | empty | IAM role the poller assumes for each fixer run; the agent gets only these session credentials. If the role can't be assumed, the fixer doesn't start and the pull request goes to `needs-human` (exit code 7). |
| `AGENT_HOME_TEMPLATE` | empty | Root-owned home directory copied into a fresh `HOME` for each agent run. |
| `REQUIRE_NO_IMDS` | `0` | `1` makes the agent step refuse to run if the agent user can reach instance metadata. |

If a secret exists but has no value yet, the poller logs `credential not configured` and exits 0. Log lines are JSON, and every line is redacted: GitHub token formats, AWS access key IDs, `Bearer` values, PEM private key blocks, JWTs, and the exact secret values loaded in that run are replaced with `[REDACTED]`.

## Run locally

```bash
cd poller
GITHUB_TOKEN="$(gh auth token)" DRY_RUN=1 GITHUB_REPO=OWNER/closed-loop-crm-demo \
  OPS_AGENT_BOT_LOGIN=<bot-login> CREW_LOGIN=<crew-login> \
  python3 -m closed_loop_poller --once
```

## Test

```bash
cd poller
uv run --python 3.9 --with-requirements requirements-dev.txt --with boto3 --with cryptography python -m pytest -q
```

The tests use an in-memory `FakeGitHub` (`tests/conftest.py`) and cover the bot filter, the round cap, idempotency, redaction, a killed fixer run, one fixer run per poll, the environment and timeout of `run_fixer`, and the GitHub App flow (JWT claims and signature, repo-scoped token requests, credential precedence, bot login, token revocation).

To print the App bot login or mint a repo-scoped token by hand (the output is only the login or the token):

```bash
cd poller
uv run --with boto3 --with cryptography python -m closed_loop_poller.github_app login \
  --key-file ~/crew-app-key.pem --app-id APP_ID --installation-id INSTALLATION_ID
```
