# GitHub bootstrap scripts

These scripts set up the private demo repository that Ops Agent reviews and Crew fixes. They use the GitHub CLI (`gh`), so sign in first with `gh auth login`. None of them print or store a token.

Run them in this order:

```bash
github/bootstrap-private-repo.sh OWNER closed-loop-crm-demo
github/labels.sh OWNER/closed-loop-crm-demo
github/branch-protection.sh OWNER/closed-loop-crm-demo
```

To push one more risky branch later, for example a fresh copy of a change whose branch was already fixed, use `seed-branch.sh`. To run the demo again under the same branch names, reset the repository first with `reset-demo.sh`.

## `bootstrap-private-repo.sh OWNER REPO`

Creates `OWNER/REPO` as a **private** repository if it does not exist, pushes `sample-app/` (without `patches/`) as `main`, and creates one branch per seeded risky change:

| Patch | Branch | Change |
| --- | --- | --- |
| `01-wildcard-iam.patch` | `risky/wildcard-iam` | Proxy Lambda policy becomes `Action = "*"`, `Resource = "*"` |
| `02-remove-db-timeout.patch` | `risky/remove-db-timeout` | Drops `connect_timeout=10` and raises `maxconn` from 5 to 50 |
| `03-rename-account-name.patch` | `risky/rename-account-name` | Renames `opportunities.account_name` in the schema and seed insert, but not in the API handlers |

The script is idempotent: it reuses an existing private repository and leaves existing branches alone. It refuses to continue if the repository is public, and it refuses the name `anycompany-crm`. It does not open pull requests. Commits use the GitHub no-reply address.

## `seed-branch.sh OWNER/REPO PATCH_FILE NEW_BRANCH`

Clones `main`, applies one patch with `git am`, and pushes it as `NEW_BRANCH` (`risky/NAME`). It refuses a branch that already exists, a patch that leaves no net change, a repository that is not private, and the name `anycompany-crm`. It uses the same `gh` credential helper as `bootstrap-private-repo.sh` and does not open pull requests.

```bash
github/seed-branch.sh OWNER/closed-loop-crm-demo sample-app/patches/01-wildcard-iam.patch risky/wildcard-iam-2
```

## `reset-demo.sh OWNER/REPO [--close-open-prs] [--dry-run]`

Resets the demo repository after a run, so the demo commands can be run again with the same branch names. It deletes every finished `risky/*` branch: no pull request from it is open, and it is either merged into `main` or its head commit is the head of a closed pull request. It keeps a branch that never had a pull request (ready to use), and it keeps and reports a branch with an open pull request or with commits no pull request covered, so unreviewed work is never deleted. `--close-open-prs` first closes open pull requests from `risky/*` branches with a comment. `--dry-run` changes nothing. It exits with code 2 when it kept a branch that needs attention. It never touches `main`, and it refuses a repository that is not private or is named `anycompany-crm`.

```bash
github/reset-demo.sh OWNER/closed-loop-crm-demo --dry-run
github/reset-demo.sh OWNER/closed-loop-crm-demo --close-open-prs
```

## `labels.sh OWNER/REPO`

Creates or updates the labels the poller uses: `crew` (Crew may fix this pull request), `needs-human`, and `closed-loop/round-1` to `closed-loop/round-3`.

## `branch-protection.sh OWNER/REPO`

Applies classic branch protection to `main`:

- required status check `aws-devops-agent/code-change-risk-analysis`
- one approving review, stale reviews dismissed, and approval of the most recent push by someone other than the pusher
- `enforce_admins: true`, so repository administrators cannot bypass the rules
- no force pushes and no branch deletion

It exits with code 2 if GitHub returns HTTP 403. GitHub supports branch protection on private repositories only on GitHub Pro, Team, and Enterprise plans.

## Crew credential scopes

Crew needs its own GitHub identity, separate from the person who approves pull requests, because a pull request author cannot approve their own pull request. This demo uses a GitHub App installed only on the demo repository; `scripts/demo.sh` opens the pull request as the App, so the human approver is not its author. A fine-grained personal access token from a second account, limited to the demo repository, also works. The App (or token) needs:

| Permission | Access |
| --- | --- |
| Contents | Read and write (push fix commits) |
| Pull requests | Read and write (open the pull request, read review comments, post the round marker comment, add labels) |
| Commit statuses | Read (the poller reads `aws-devops-agent/code-change-risk-analysis`; an installation token needs this permission for `GET /repos/{owner}/{repo}/commits/{ref}/status`) |
| Metadata | Read |
| Administration | None |

The poller mints installation tokens per poll, scoped to the one repository, and revokes them when the poll ends. The fixer gets a separate token limited to `contents: write`. Contents write also allows merging through the API. Branch protection with `enforce_admins: true` and a required approval is what stops Crew from merging, not the token scopes.
