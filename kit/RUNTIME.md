# Run a maintenance loop

Use the installed copy from the project root. Start with one cycle. The default is one cycle, a 120-second timeout per command and a one-hour wait between cycles. Each cycle polls the configured sources, then runs at most one job stage or one classification. A check can run several commands. Logs are JSON lines on stdout. Read the source result even when the job stage says idle.

For a supervised alternative to a single foreground loop, see [unattended delivery and supervision](DELIVERY.md). Run a source-only or job-only plan through `keeper.py` for persistent backoff, timeouts and health reporting. Remote merge and release have their own policy and process.

## 1. Collect reports

Save a trusted local plan **outside** the project in a new file. This example only reads public GitHub data and updates the local queue.

```json
{"github":"OWNER/REPO"}
```

```sh
python3 .maintainer/loop.py --plan /path/to/plan.json --cycles 2 --interval 60
python3 .maintainer/run.py list
```

The runner scans one page of up to 50 open issues and PRs per cycle, oldest first. A page and its next cursor commit together. After the final page it scans again. Identical versions are ignored. New timestamps, changed titles or a change to body inclusion can create a new card. Pagination can shift as issues close. Some short-lived events may go unseen between scans. It does not close cards automatically or fetch comments, patches or private repositories.

To classify one item per available cycle, supply a command array. The adapter receives the ID and title. Explicitly enabling include_body also stores and forwards up to 2,000 characters from a public report. Treat that content as untrusted. Use a tool-free model endpoint for unattended intake. A prompt alone cannot disable host tools.

```json
{
  "github": "OWNER/REPO",
  "include_body": false,
  "classifier": ["/absolute/path/to/approved-text-adapter"],
  "classification_limit": 10
}
```

The limit counts attempted classifications for that repository in this database, including failed ones. Restarting does not reset it. Once exhausted, collection continues without new model calls. Every plan with a classifier requires a limit, including single-cycle invocations by an external scheduler. Apply token, monetary and host access limits separately. Reports stay in INBOX regardless of classification. Inspect the saved result with `python3 .maintainer/loop.py --show ID`.

## 2. Detect a failing local check

Review all input files and commands before running them. Include the regression test and its dependencies in the snapshot. This example assumes a Python project with an existing or newly supplied failing test.

```sh
python3 .maintainer/loop.py --hash logic.py test_logic.py
```

Copy the returned digest to baseline. The runner invokes the check in a temporary directory containing only the listed inputs. It uses the host environment and permissions. Temporary copies protect the original inputs from ordinary test writes. They provide **no security isolation**. Use only trusted files and commands. Keep secrets and unrelated files out of snapshots, logs and model context.

```json
{
  "watch": {
    "summary": "An empty collection should total zero",
    "files": ["logic.py", "test_logic.py"],
    "baseline": "REPLACE_WITH_DIGEST",
    "check": ["python3", "-m", "unittest", "test_logic"],
    "expected_failure": "empty total"
  }
}
```

Run the plan once. A nonzero exit with the expected marker creates one INBOX card per distinct watch configuration. A different failure or changed snapshot stops the run. A successful check creates no card. The marker must identify the intended failure. Recheck it against actual output.

## 3. Propose one patch

After checking the scope, use the ID and revision from the [queue](CLI.md). These examples use a placeholder ID and assume the initial revision is 1.

```sh
python3 .maintainer/run.py move TASK_ID 1 READY lead 'Local patch proposal authorized for logic.py'
```

Save a job plan using that ID, the revision returned by move and the same snapshot digest. Worker and reviewer can be separate adapters. The following command arrays illustrate a non-interactive host. Check host permissions before running them. The runner only requests text. Use a host that enforces the permissions you need.

```json
{
  "job": {
    "id": "TASK_ID",
    "ready_rev": 2,
    "files": ["logic.py", "test_logic.py"],
    "baseline": "REPLACE_WITH_DIGEST",
    "edit": ["logic.py"],
    "check": ["python3", "-m", "unittest", "test_logic"],
    "expected_failure": "empty total",
    "extra_checks": [["python3", "-m", "unittest", "discover"]],
    "worker": ["codex", "exec", "--ephemeral", "--skip-git-repo-check", "--color", "never", "-"],
    "reviewer": ["codex", "exec", "--ephemeral", "--skip-git-repo-check", "--color", "never", "-"],
    "lesson_key": "empty-collection"
  }
}
```

```sh
python3 .maintainer/loop.py --plan /path/to/job.json
python3 .maintainer/loop.py --show TASK_ID
```

The worker receives the task, selected files, editable paths and failure evidence. A single unique replacement in an allowed UTF-8 file generates a unified diff. Files must end with a newline. The total input limit is 1 MB. The project stays untouched. Provide a stable lesson_key when possible to avoid different names for the same cause.

## 4. Verify and review

Inspect the entire stored diff and commands. **Only after approval to execute that exact candidate**, add an `approve` field inside job with the candidate SHA-256 returned by the work stage. Leave all other fields untouched. Restart with the new plan. Do not automatically copy a model's output into the approval field.

```sh
python3 .maintainer/loop.py --plan /path/to/job.json --cycles 4 --interval 2
python3 .maintainer/loop.py --show TASK_ID
python3 .maintainer/run.py show TASK_ID
```

The runner checks the approved digest, reruns the regression and extra checks, then calls a fresh reviewer and asks for a retrospective. The review receives the baseline files, patch and test outputs. It is advisory even on pass. The retrospective records a lesson using UTC. The queue stays at REVIEW for a maintainer. Local acceptance, applying a patch, opening a PR and release each require their own project procedures.

Use a top-level `jobs` array instead of `job` to rotate between distinct, explicitly scoped tasks. A waiting task yields to another job or pending classification. This also works when a single job and a classifier share one plan. Each task has its own digest and approval. Jobs run sequentially. Combining patches requires a new baseline and review. Keep intake in a separate cycle if a long-running job delays it.

## 5. Inspect progress

```sh
python3 .maintainer/loop.py --status
```

This command opens the queue read-only and works while the runner holds the polling lock. It returns card counts, unverified proposal digests, current unfinished attempts and rule proposals based on at least three different dates. A proposal still needs a maintainer's decision.

The `runners` map preserves separate observations for source-only, job-only and combined processes. The top-level heartbeat shows the most recent observation. A heartbeat saved before upgrading from 8ba3eff appears under sources until replaced. The heartbeat records the latest cycle stage, update time and last completed cycle in Unix seconds. A successful poll can detect a failing watch. In that case the detail field says FAIL. A stale running entry can also mean a process died. Check the host process and compare timestamps with the expected interval and command duration before intervening. Pausing between cycles or stopping the process leaves the last observation in place.

## 6. Keep polling and recover

```sh
python3 .maintainer/loop.py --plan /path/to/plan.json --cycles 0 --interval 3600
```

The foreground process runs until stopped or an error exceeds its retry policy. Ctrl+C stops it. No daemon, boot service or cloud schedule is installed. A host scheduler can instead run the default single cycle repeatedly using the same persistent directory. The plan is read once per process. Restart after changing it. A source-only plan and a job-only plan can run concurrently. Two source pollers or two job runners cannot share the same lock. A combined plan holds both locks, including during sleep. Use a source-only plan with the [team desk](DESK.md) to let its development worker claim the job lock. Stop old processes before upgrading. Read-only inspection remains available.

- State lives in .maintainer/local/queue.sqlite. Back it up when stopped. Restrict access. The database contains logs, prompts' input excerpts and model outputs. No automatic expiry is configured.
- A completed stage is reused on restart. A failed or interrupted job is marked STOPPED or left RUNNING in the turn journal. Inspect the receipt, confirm there are no live processes and reconcile side effects. A recorded attempt is never retried automatically. To start a new job revision, move the card to BLOCKED with the reason, return to READY, and pin the new revision in a fresh plan without approval. Active work belongs to local-loop. Failed intake stays available for manual triage.
- I/O failures can be retried once on a later cycle. Timeout, invalid data, stale inputs and failed checks can stop the runner. A stopped job can halt the batch. Check the exit status and the journal before resuming. On POSIX the runner terminates the local process group on command timeout. Other hosts must supervise child processes separately.
- Adapters receive a single UTF-8 prompt on stdin. Return exactly one JSON object on stdout. Put diagnostics on stderr. Each response requires a nonempty reason. Intake returns kind (bug, feature, question or unknown). Work returns path, old and new. Review returns verdict (pass, fail or uncertain). Retro returns cause (lowercase letters, digits or hyphens). No model text is executed as a shell command.
- Markdown rules guide the adopting assistant. Only explicit plan settings and executable checks are enforced by the runner. Adapters and checks inherit host access. Prefer least privilege, a trusted executable path and an environment without unnecessary credentials. Treat logs and model responses as sensitive, untrusted data.

### Recover a stopped review or retrospective

Inspect the journal and confirm that the old call ended. If the job is still in REVIEW and the exact reviewed inputs are unchanged, you can authorize **one extra model call** for a STOPPED review or retrospective. Select only the matching job in the plan. Keep all job fields, including approval, unchanged. Remove other sources and jobs for this invocation.

```sh
python3 .maintainer/loop.py --show TASK_ID
python3 .maintainer/loop.py --plan /path/to/job.json --retry retro --timeout 240
python3 .maintainer/loop.py --status
```

Use `--retry review` for a stopped review. Resume normal cycles for any remaining stages. Both attempts remain in the journal. A failed retry requires investigation. The runner rejects retry requests for RUNNING calls, completed stages, changed plans and changed baselines. A successful review with a negative verdict is a completed stage. Rework the issue through a new revision.
