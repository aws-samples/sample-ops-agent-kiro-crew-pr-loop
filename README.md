# Closed-loop agentic pull requests

A Kiro Crew agent on Amazon EC2 fixes its own blocked pull requests by using AWS Ops Agent (formerly AWS DevOps Agent) Code Change Risk Analysis. A human approves and merges at the end.

Product claims in this repository trace to IDs in [FACT_SHEET.md](FACT_SHEET.md). The blog post is [blog/post.md](blog/post.md). How this copy was built and tested: [WALKTHROUGH.md](WALKTHROUGH.md), [TEST_LOG.md](TEST_LOG.md), [DECISIONS.md](DECISIONS.md), and [MANUAL_STEPS.md](MANUAL_STEPS.md).

## Architecture
![Architecture diagram: the Crew GitHub App opens a pull request, AWS Ops Agent reviews it, the poller on the Crew host runs the fixer on BLOCK, and a human approves.](blog/figures/figure-1-architecture.png)
1. A pull request labeled `crew` opens on the private demo repository. `scripts/demo.sh` mints a Crew GitHub App installation token and opens it from a seeded `risky/*` branch as the App, so the App is the author and you can approve.
2. Ops Agent Code Change Risk Analysis reviews the pull request automatically through the AWS DevOps Agent GitHub App, posts comments, and sets the commit status `aws-devops-agent/code-change-risk-analysis`. Automatic reviews run only on private repositories connected through the App. <!-- F-14 F-16 -->
3. A poller on the instance checks GitHub every 5 minutes from a systemd timer, with installation tokens minted per poll and scoped to the demo repository. When the status fails (BLOCK), it passes findings written by the verified Ops Agent bot, and no one else, to `crew/fix-pr.sh`, which pushes one fix commit as the App. After 3 rounds it labels the pull request `needs-human` and stops.
4. Branch protection on `main` should require the status check and one human approval, with `enforce_admins` so no one bypasses it. The status check alone is not a safe gate: it passes on Deploy with Caution and when a review times out or fails. <!-- F-07 --> The human approval is the gate.
The Mermaid source is [blog/architecture.mmd](blog/architecture.mmd), the icon-set description is [blog/architecture.md](blog/architecture.md), and `blog/architecture.py` renders it and the animated loop `blog/figures/figure-2-loop.gif`.
## Repository layout

| Path | Contents |
| --- | --- |
| `infra/` | One Terraform root: Agent Space (CloudFormation stack), VPC with private subnet and NAT gateway, KMS key, three empty Secrets Manager secrets (GitHub App, Kiro API key, token fallback), CloudWatch Logs groups, private S3 artifact bucket, instance role, and the EC2 Crew host. `env/example.tfvars` is the per-deployment var file template |
| `crew/` | kiro-cli custom agent `closed-loop-fixer`, its steering file, `fix-pr.sh`, `power-setup.sh` |
| `poller/` | Pull request poller (Python 3.9 standard library plus boto3 and cryptography for GitHub App JWTs) with unit tests |
| `github/` | Private repository bootstrap from `sample-app/`, `seed-branch.sh` for fresh risky branches, labels, branch protection |
| `sample-app/` | CRM sample backend with tests and three seeded risky changes as patches |
| `scripts/` | `demo.sh`, `request-review.py` (Ops Agent chat review), `check-post.py` (post linter), `check-links.py` (Markdown link check), `build-docx.py` and `qa-docx.py` (Word document), `capture/` (screenshot tooling) |
| `blog/` | Post, `metadata.json`, Word document `closed-loop-agentic-prs.docx`, submission checklist, architecture diagram, numbered screenshots and `SHOT_LIST.md` |

## Prerequisites
- An AWS account and Region where Ops Agent is available, such as US East (N. Virginia), and a role that can create IAM roles, VPC resources, EC2 instances, KMS keys, Secrets Manager secrets, S3 buckets, and CloudFormation stacks. <!-- F-61 -->
- Terraform 1.6 or later, the AWS CLI, Python 3.9 or later, [uv](https://docs.astral.sh/uv/), the GitHub CLI (`gh auth login`), shellcheck, and gitleaks.
- A GitHub account whose plan supports branch protection on private repositories (GitHub Pro, Team, or Enterprise). <!-- F-54 -->
- A GitHub App for Crew installed only on the demo repository, with Contents and Pull requests read and write, Commit statuses read, and Metadata read, and its private key. The App opens the demo pull request and pushes the fixes, so your own GitHub login can approve. <!-- F-45 F-82 -->
- A Kiro subscription that can create API keys (Pro, Pro+, Pro Max, or Power) for headless kiro-cli. <!-- F-38 -->
## Deploy
Each deployment uses its own Terraform workspace and var file, so it never touches another deployment's state. The real run used workspace `acct-466` and `infra/env/466.tfvars` (gitignored).
1. Create the private demo repository and labels (branch protection needs a paid plan for a private repository):
   ```bash
   github/bootstrap-private-repo.sh OWNER closed-loop-crm-demo
   github/labels.sh OWNER/closed-loop-crm-demo
   github/branch-protection.sh OWNER/closed-loop-crm-demo
   ```
2. Copy `infra/env/example.tfvars` to `infra/env/<name>.tfvars` and set `expected_account_id`, `aws_profile`, `auto_delete_date`, `github_repo`, and the App's `crew_login`, `crew_git_name`, and `crew_git_email`. Then deploy:
   ```bash
   terraform -chdir=infra init
   terraform -chdir=infra workspace new acct-466
   TF_WORKSPACE=acct-466 terraform -chdir=infra apply -var-file=env/466.tfvars
   ```
   A postcondition stops the plan if your credentials point at a different account than `expected_account_id`.
3. Connect the repository to the new Agent Space with the AWS DevOps Agent GitHub App and turn on automatic change review for target branch `^main$` (a browser flow; MANUAL_STEPS.md step 1). <!-- F-19 -->
4. Store the App secret (one JSON value with `app_id`, `installation_id`, and `private_key`) and the Kiro API key. Terraform creates the secrets empty and never writes their values:
   ```bash
   umask 077
   tmp="$(mktemp -d)"
   python3 - "$tmp/app.json" <<'EOF'
   import json, sys
   key = open("crew-app-key.pem").read()
   json.dump({"app_id": "APP_ID", "installation_id": "INSTALLATION_ID", "private_key": key}, open(sys.argv[1], "w"))
   EOF
   aws secretsmanager put-secret-value \
     --secret-id "$(TF_WORKSPACE=acct-466 terraform -chdir=infra output -raw github_app_secret_arn)" \
     --secret-string "file://$tmp/app.json"
   rm -rf "$tmp"
   ```
   Store the Kiro API key the same way into `kiro_api_key_secret_arn`, then delete the key file.
5. Open a calibration pull request and read the Ops Agent bot login (`scripts/demo.sh --calibrate`, below). Set `ops_agent_bot_login` in the var file and apply again. Until it is set, the poller trusts no finding and hands every blocked pull request to a human. The login on the real run was `aws-devops-agent-us-east-1[bot]`. <!-- F-57 -->
## Run the demo
```bash
github/seed-branch.sh OWNER/closed-loop-crm-demo sample-app/patches/01-wildcard-iam.patch risky/wildcard-iam-2
TF_WORKSPACE=acct-466 scripts/demo.sh --calibrate --repo OWNER/closed-loop-crm-demo --branch risky/wildcard-iam-2
TF_WORKSPACE=acct-466 scripts/demo.sh --repo OWNER/closed-loop-crm-demo --branch risky/wildcard-iam-2
```
`--calibrate` opens the pull request as the App without the `crew` label, waits for the review status, and prints the login and type of every comment author. The run without `--calibrate` adds the `crew` label as the App, starts `closed-loop-poller.service` on the instance with `aws ssm send-command`, and prints the poller's CloudWatch Logs. It stops before writing anything if a secret is empty or the account does not match. Add `--dry-run` to change nothing and run the poller locally with `DRY_RUN=1`.
Open a shell on the instance, or forward the loopback Kiro Crew dashboard, through Session Manager:
```bash
aws ssm start-session --target "$(TF_WORKSPACE=acct-466 terraform -chdir=infra output -raw instance_id)"
aws ssm start-session --target "$(TF_WORKSPACE=acct-466 terraform -chdir=infra output -raw instance_id)" \
  --document-name AWS-StartPortForwardingSession \
  --parameters '{"portNumber":["5476"],"localPortNumber":["5476"]}'
```
## Security

- The instance has no public IP and its security group has no inbound rules; egress is TCP 443 only. sshd is disabled, and access is through Session Manager only. <!-- F-59 -->
- IMDSv2 is required with a hop limit of 1. <!-- F-58 --> The root volume, secrets, log groups, and artifact bucket are encrypted with one customer managed KMS key with rotation.
- The instance role names its resources in every statement and uses no wildcard actions: Systems Manager core, `GetSecretValue` on the Crew secrets, `kms:Decrypt` only through Secrets Manager and S3, log writes on two log groups, `s3:GetObject` on the artifacts, and the Ops Agent chat and review actions on the demo Agent Space only.
- Secret values live only in Secrets Manager: not in Terraform state, user data, code, or logs. Poller logs are JSON lines with token redaction.
- The poller accepts findings only from the configured Ops Agent bot login with GitHub user type `Bot`, because pull request comments are a prompt-injection path. <!-- F-15 --> The fixer agent runs without the GitHub token in its environment, but that does not isolate it: the agent has a trusted shell as the same user, on a host whose instance role can read the GitHub App private key, so a prompt injection could mint installation tokens with every permission of the installation (REVIEW.md S11, DECISIONS.md D-38, D-44). Before production use, run the agent as a separate user with no route to instance metadata, scoped Ops Agent credentials, and root-owned agent config and binaries.
- The Crew credential could merge with Contents write; branch protection with `enforce_admins` and a required human approval is what prevents it. <!-- F-47 F-49 --> On the real run the account was on GitHub Free, branch protection returned HTTP 403, and pull request #3 was merged before its approval (F-86).
- In this demo the Agent Space monitors the same account that runs the agent's compute (DECISIONS.md D-42). For production, keep agent compute out of the monitored accounts.
- Scan results (checkov, gitleaks, bandit, shellcheck) and every skipped check with its reason are in [TEST_LOG.md](TEST_LOG.md) and [REVIEW.md](REVIEW.md). See also [SECURITY.md](SECURITY.md).

## Cost
Code Change Risk Analysis is generally available and is available at no additional cost through February 2, 2027; after that, static analysis and verification testing are billed as separate line items ([Ops Agent pricing](https://aws.amazon.com/devops-agent/pricing/)). <!-- F-02 F-03 --> The infrastructure costs about $71 per month in US East (N. Virginia) before data and logs: EC2 `t3.medium` ($0.0416 per hour), one NAT gateway ($0.045 per hour plus $0.045 per GB) with one public IPv4 address ($0.005 per hour), 30 GiB of gp3 ($0.08 per GB-month), 3 secrets ($0.40 each per month), and one KMS key ($1 per month). <!-- F-70 F-71 F-72 F-73 F-74 F-75 F-76 --> Run the destroy command below when you finish.
## Cleanup
One command removes every AWS resource this sample creates in the workspace, including the Agent Space:
```bash
TF_WORKSPACE=acct-466 terraform -chdir=infra destroy -var-file=env/466.tfvars
```
The secrets and the KMS key enter a 7-day deletion window. Delete the private GitHub repository yourself if you no longer need it (`gh repo delete OWNER/closed-loop-crm-demo`), uninstall the AWS DevOps Agent GitHub App and the Crew App from it, delete the Crew App's private key, and revoke the Kiro API key.
## Before publishing

This repository is not published. Before it can move to a public repository such as aws-samples, complete these items:

- [ ] Open-source clearance for the CRM sample code taken from the internal workshop (DECISIONS.md D-08, D-17).
- [ ] Sample code self-certification and the security review required for aws-samples (RESEARCH.md, section "aws-samples requirements").
- [ ] Rename the repository to start with `sample-`.
- [ ] Confirm every product claim in the README and blog post cites a CONFIRMED ID in FACT_SHEET.md.
- [ ] Remove the run records that hold account IDs, resource ARNs, and internal references (`WALKTHROUGH.md`, `TEST_LOG.md`, `MANUAL_STEPS.md`, `DECISIONS.md`, `RESEARCH.md`, `blog/screenshots/`), or rewrite them as reader instructions.
- [ ] Remove the account-specific defaults (`aws_profile = "second-account"` in `infra/variables.tf`, the profile argument default of `crew/power-setup.sh`, the no-reply commit identity in `crew/fix-pr.sh`, `github/bootstrap-private-repo.sh` and `github/seed-branch.sh`).
- [ ] Isolate the fixer agent from the GitHub token (separate OS user, instance metadata blocked for it, scoped Ops Agent credentials, root-owned config and binaries), or keep the limit stated in README Security and the post (REVIEW.md S11, DECISIONS.md D-38).
- [ ] Tighten the CORS default in the copied sample code: `sample-app/backend/rest-api/proxy/cors_handler.py` falls back to `ALLOWED_ORIGINS = ["*"]` when the variable is unset or invalid (REVIEW.md S12).
- [ ] Complete the blog submission items in [blog/submission-checklist.md](blog/submission-checklist.md).
- [ ] Run the secrets scan and security scans again on the final tree and history.

## License

This library is licensed under the MIT-0 License. See the [LICENSE](LICENSE) file.
