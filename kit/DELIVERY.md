# Unattended GitHub delivery

A trusted host can inspect PRs continuously, merge a reviewed head, wait for CI on the actual merge commit and publish a GitHub Release. The unit of work is an existing GitHub PR. Any agent or human can produce it. The local proposal queue remains a separate workflow. A local ACCEPTED card never grants remote write access.

**The default is preview.** Installation starts no services. A live run needs a reviewed policy outside the checkout, its exact SHA-256 on the command line and a dedicated delivery credential. A standing authorization can cover several PRs. A chat message, label or model response alone cannot authorize delivery.

## Choose a scope

Use a trusted, reviewed copy of the installed kit. Keep it separate from unreviewed branches. Run these commands from the adopting project root. Replace `.maintainer/` with `kit/` when trying the scripts in the workflow repository.

```sh
umask 077
settings=$(mktemp -d)
policy="$settings/delivery.json"
python3 .maintainer/ship.py example > "$policy"
python3 .maintainer/ship.py check --policy "$policy"
```

The example expires in the past. Keep it that way during setup. For long-lived services move the file to a private, durable directory outside the project and update the path. Set each field from verified project settings.

| Policy | Meaning |
| --- | --- |
| `repository`, `repository_id`, `base` | Exact GitHub.com owner/repo, numeric repository ID and protected target branch. Use one project and one delivery worker per database. |
| `mode` | `merge` stops after verifying the merge commit. `release` also permits a new lightweight tag and a published GitHub Release. |
| `label`, `author_ids` | Exact routing label and allowed numeric PR author IDs. Forks and drafts are excluded. |
| `reviewer_ids`, `publisher_id` | Approved reviewer IDs and the dedicated publishing user's numeric ID. Reviewer must differ from author and publisher. An independent agent account can supply the review. |
| `paths` | Explicit directory prefixes ending in a slash. Start with `["docs/"]`. Use low-risk directories without deployment, secrets, dependencies or executable policy. |
| `max_files`, `max_lines` | Limits on the full change, including deletions. Only additions and modifications with visible patch data qualify. Hidden paths, moves, missing patches and selected instruction files are excluded. |
| `checks`, `release_checks` | Map each exact check-run name to a trusted numeric GitHub App ID. The first set runs on the PR head. The second runs on the merge commit. Use unique names. |
| `tag_prefix` | Generates `PREFIX-prNUMBER-HEAD12`. Each tag is tied to one reviewed head. Existing tags or releases block a new attempt. |
| `expected_assets` | Names of files that CI attaches after publication. Leave empty for a source release. The worker checks uploaded state, positive size and a SHA-256 receipt. |
| `max_per_day` | Rolling 24-hour cap on admitted attempts, including failed ones. State survives restarts. |
| `wait_minutes` | Total deadline from the initial merge intent through release confirmation. Include polling delays, CI and asset upload time. |
| `expires_utc` | End of write authority in UTC, formatted like `2030-01-15T18:00:00Z`. Choose a short project-approved window. |

### Configure GitHub first

- Require [branch protection](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) with up-to-date branches, trusted required checks, stale approval dismissal and no bypass for the publisher. Enable merge commits. Protect the tag namespace from deletion and retargeting. Verify who can push to PR branches and change workflows.
- The client checks the protected flag. It cannot establish all server-side rules. The [merge API](https://docs.github.com/en/rest/pulls/pulls#merge-a-pull-request) accepts the expected head SHA. There is no equivalent expected base parameter here. Server enforcement matters in the interval after the last read. A mismatched merge parent stops subsequent release work. That check cannot undo a merge.
- Use a dedicated, repository-scoped user token. The worker checks `GET /user`. Allow PR and contents writes, plus the reads needed for branches, checks, reviews and releases. Do not grant administration or bypass. Installation tokens, merge queues, squash-only repositories, GitHub Enterprise Server and legacy commit status contexts need other adapters.
- Keep the publisher credential out of agent and CI environments. Use a secret manager to inject `MAINTAINER_GITHUB_TOKEN` into the delivery process only. On POSIX you can instead pass `--token-file /private/path/token` containing only the token, owned by the service user with mode 0600, outside the checkout. Use a separate OS identity if adapters can read local files. Host processes have normal host access.
- Inspect existing tag, release and deployment triggers. Creating a tag or release can start other workflows. Authorize those effects separately before switching to release mode. Use a single publisher for this tag namespace.

## Preview and activate

First inspect a specific existing PR. Omit `--pr` to preview a candidate from the first page. The check command validates local settings. A preview reads GitHub and never calls a remote write endpoint.

```sh
python3 .maintainer/ship.py run --policy "$policy" --pr 7
python3 .maintainer/ship.py status
```

A successful preview shows the base and head SHAs, review ID, reviewer ID, check-run IDs and proposed tag. `SKIP` explains an unmet condition. `IDLE` means this scan found no eligible candidate. It does not certify a clean repository.

When the project owner authorizes a policy, set its expiry and review the final file. Run `check` again. Copy the reviewed `policy_sha256` into `approved`. Do not recompute the approved digest automatically at startup.

```sh
python3 .maintainer/ship.py check --policy "$policy"
approved=REPLACE_WITH_REVIEWED_POLICY_SHA256
python3 .maintainer/ship.py run --policy "$policy" --apply "$approved"
```

**This last command can merge a PR.** It advances at most one remote write. The next invocation reads back the result. An active delivery takes priority over discovery. The live scanner rotates through pages of 50 open PRs and inspects one eligible candidate at a time. Pages can shift as PRs close. A skipped candidate can be reconsidered on a later sweep.

| Stored stage | Evidence required to proceed |
| --- | --- |
| MERGING | Same repository and head, intended base branch, expected publisher, exact two merge parents in order, protected branch at the new commit |
| MERGED | All required checks on that exact merge commit and an unused tag and release name |
| TAGGING | New tag points directly to that commit. Checks and protected branch still match. |
| PUBLISHING | Published, non-draft, stable release with the expected tag, author, unique run marker and any configured asset receipts |
| DONE | Verified merge in merge mode, or verified publication in release mode |
| HOLD | New admissions stop until an operator reconciles the remote state |

GitHub check and review evidence is limited to one complete page of 100 items each. Truncated evidence, missing or duplicate required checks, pending runs, an outstanding change request or stale approval prevent admission. One check name and App ID cannot distinguish different workflows under that same app. Keep required workflow definitions and check origins under server-side control.

The release uses the [GitHub Releases API](https://docs.github.com/en/rest/releases/releases#create-a-release) with `make_latest` disabled. An existing Git tag can override the API's target commit, so the worker checks its reference separately. It creates no build artifacts. Publication is visible before the optional asset check. The receipt validates provider metadata, without downloading or independently hashing binaries. Use a separate draft-and-promote process if public visibility must wait for signed assets. This worker does not publish packages, deploy to production or roll back automatically.

## Keep it running

`keeper.py` supervises finite turns. Start one foreground process per lane on a running host. Omit `--apply` for repeated read-only delivery previews. For one bounded trial add `--ticks 1`. A live delivery needs multiple turns to finish.

```sh
python3 .maintainer/keeper.py run --lane delivery --plan "$policy" --interval 60 --apply "$approved"
```

| Lane | Input and effect |
| --- | --- |
| `sources` | A source-only [runtime plan](RUNTIME.md) for GitHub reports or a pinned local check |
| `jobs` | A job-only runtime plan with one or more scoped jobs. Candidate execution still requires approval. |
| `analysis` | A [desk configuration](DESK.md) for one analysis turn per wake-up |
| `development` | A desk configuration for one locally authorized proposal per wake-up |
| `delivery` | The GitHub policy above. A separate external delivery token is required for writes. |

Use dedicated plans outside the project and persistent local storage. Do not run a second scheduler for a lane or synchronize a live SQLite database between machines. The desk listener stays a separate process. Never give the delivery token to chat listeners.

Each lane records start time, last successful turn, deadline, failures and next due time. A lock prevents duplicate local keepers. Restart preserves the deadline and retry delay. A lost RUNNING turn is treated as interrupted. A worker timeout defaults to 900 seconds for the entire turn. Set `--timeout` above the sum of the child command budgets. The watchdog interrupts the child and allows five seconds for cleanup before forcing it to stop. On non-POSIX hosts supervise descendant processes separately.

Failures back off with jitter. Five consecutive failures enter a cooldown of at least 15 minutes. The next turn probes for recovery. GitHub rate-limit delays are also stored locally. A completed check can still detect a regression. An idle worker or a successful API read is not a completed release.

### Restart after a process exit

Render a user service for the host and review it before installation. The following examples render **preview** services. Add `--apply "$approved"` to the unit generation command only for an authorized writer. A service may pass `--token-file` by absolute path. The template contains no token value.

```sh
python3 .maintainer/keeper.py unit --format launchd --lane delivery --plan "$policy" > "$settings/maintainer.plist"
python3 .maintainer/keeper.py unit --format systemd --lane delivery --plan "$policy" > "$settings/maintainer.service"
```

On macOS validate with `plutil -lint` and use a [LaunchAgent](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/CreatingLaunchdJobs.html) in the intended user's login session. On Linux review the [systemd service](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html) with `systemd-analyze verify` and use a user service. Registration, login persistence and service startup remain host decisions. Keep plans and executable paths stable. A sleeping laptop cannot run turns.

## Health, pause and recovery

```sh
python3 .maintainer/keeper.py status --lane delivery --check
python3 .maintainer/ship.py status
touch .maintainer/local/PAUSE-delivery
```

The health check exits nonzero for missing, paused, overdue or failing lanes. Poll it from an independent monitor. Chat `/health` shows stored observations. Use `ship.py status` for the latest admission decision, recent transitions and exact evidence. No messages are sent by the delivery worker.

- `PAUSE-delivery` stops new delivery actions. `PAUSE` pauses all keeper lanes. These files do not stop standalone source or desk workers. In-flight network requests can finish. Remove only your own pause file after inspection.
- A write intent is committed before each request. After a lost response or process crash, the worker only checks the remote effect. It does not retry an ambiguous write. Missing evidence eventually reaches HOLD. A crashed process can leave an intent even when no request reached GitHub.
- On HOLD, pause and inspect the actual PR head, merge parents, branch, tag, release and assets. If a remote change is wrong, use the project's authorized revert or forward-fix procedure. Retiring a record cannot reverse external actions.
- If delivery cannot safely continue, reconcile manually. While paused run `python3 .maintainer/ship.py retire --reconciled-head FULL_PR_HEAD_SHA` to retire that attempt permanently. Check status before resuming. The same PR will stay excluded. This also handles an expired or changed policy with an unfinished attempt.
- Stop supervisors before upgrading, backing up or moving the local database. Retain receipts for reconciliation. Restoring an old database can lose evidence of remote writes. Verify remote state before enabling a restored service. Monitor free disk space, keep an archive policy and rotate host logs.
