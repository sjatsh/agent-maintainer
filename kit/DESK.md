# Coordinate agents from chat

One project uses one SQLite queue on one host. A reporter can open a ticket in Telegram, an operator can assign it in Feishu, and a reviewer can follow the same number in Lark. The agents exchange evidence through the queue. Each call starts a new process, so no shared chat session or particular model is required.

## See a handoff in 10 seconds

Run this from the installed project. In the workflow repository itself, replace `.maintainer/` with `kit/`.

```sh
python3 .maintainer/desk.py demo
```

Two scripted adapters disagree about an incomplete bug report. Look for `NEEDS_HUMAN` and the next command. This demo uses a temporary database and no network. Nothing is sent or installed.

| Step | Who acts | What the next person sees |
| --- | --- | --- |
| Send a report | Reporter in Telegram | `#1 INBOX`. No model runs. |
| `/assign 1 triage` and confirm | Operator in Feishu | The team reserves two calls. |
| Classify, then challenge | Analyst and checker | `ANALYZED` or `NEEDS_HUMAN`. Both results stay local. |
| `/clarify 1 A single-row CSV reproduces it` | Operator | New revision. Assign it again to reassess. |
| Pin the task, inputs and failing check | Maintainer on the host | `READY` with a local plan. |
| `/develop 1` and confirm | Operator | The developer proposes a diff. Execution waits. |
| Inspect the exact diff, then run the approved plan | Maintainer on the host | Test evidence, independent review and a retrospective. |
| `/accept 1` and confirm privately | Separate human reviewer | `ACCEPTED` for that candidate only. Publication requires a separate decision. |

## Connect one or more channels

Use a dedicated bot per project and channel. Keep the configuration outside the checkout. The following example creates a new private directory and prints a combined template into it. Use just one `--channel` if needed.

```sh
umask 077
desk_dir=$(mktemp -d)
config="$desk_dir/desk.json"
python3 .maintainer/desk.py example --channel telegram --channel feishu --channel lark > "$config"
printf '%s\n' "$config"
```

For regular use, move the file to a durable, private location and set `config` to that path in each terminal. Give `project` a stable name. Keep all processes on the same reviewed configuration. Replace the sample rooms before listening.

### Telegram

Create a dedicated bot with [BotFather](https://core.telegram.org/bots/features#botfather). Supply its token to the listener through the environment variable named by `token_env`. Use a secret manager or a hidden terminal prompt. Keep the token out of JSON, source files and shell history. The listener uses [long polling](https://core.telegram.org/bots/api#getupdates). It refuses an existing webhook. Stop other consumers before setup.

### Feishu and Lark

Install the [official CLI](https://github.com/larksuite/cli). Use a dedicated app with bot capability and a separate CLI profile per brand. Set `profile` to the configured profile and `bot_id` to that bot's open ID. Use the Feishu profile for Feishu, and the Lark profile for Lark. Setup uses app credentials held by the CLI, with the bot identity.

Enable long-connection event delivery, subscribe to `im.message.receive_v1`, enable direct messages, group mentions if needed, and bot message sending. Publish the app version to the intended audience. Add the bot to each approved group. Verify the installed CLI's event schema and permission requirements locally.

```sh
lark-cli event schema im.message.receive_v1 --json
lark-cli event schema card.action.trigger --json
```

Start with text. To enable buttons, also subscribe to `card.action.trigger`, grant the CLI's required message read permission and set `"cards": true` at the top level. The card consumer needs exclusive access. The same confirmations work as text without card permissions. The listener expects flattened CLI output and the ready marker supported by version 1.0.96.

### Find IDs without granting access

For a new dedicated bot, run the matching command below. Keep the regular listener stopped. Send the short-lived pairing message shown in the terminal. In a group, mention the bot first. In a Telegram group, use `/pair@YourBot CODE`. The Telegram setup poll can acknowledge earlier updates, so do this before accepting real work.

```sh
python3 .maintainer/desk.py identify --channel telegram --config "$config"
python3 .maintainer/desk.py identify --channel feishu --config "$config"
python3 .maintainer/desk.py identify --channel lark --config "$config"
```

The tool prints a proposed viewer entry and never edits the allowlist. Verify the room and sender independently. Put the result under `rooms`. Replace `replace_me` with a stable unique name. Use the same name for the same person across channels so separation of duties works. Remove all sample identities. A person must match both the channel's room ID and an exact sender ID. All rooms in a project share one trust boundary. Use a separate project database for unrelated groups.

| Role | Additional rights |
| --- | --- |
| `viewer` | Queue, states, stage history, subscriptions and health |
| `reporter` | Open a ticket with a single printable line up to 500 characters |
| `operator` | See a short report excerpt privately, add evidence, assign teams and request scoped work |
| `reviewer` | Attest local inspection from a private chat after checks, passing review and retrospective |

Group replies are visible to everyone in the room. Status and notifications omit source, patches and model reasoning. Private operator status may include untrusted report text. Do not put secrets in reports.

## Choose the agents and budget

Replace `agents` with trusted argument arrays and map team names to two distinct agent names. One process reads the report, another challenges the classification and its assumptions. A second invocation of the same model gives a fresh context. Choose different adapters for independent model families.

```json
{
  "agents": {
    "analyst": ["/opt/approved/analysis-adapter"],
    "checker": ["/opt/approved/review-adapter"]
  },
  "teams": {"triage": ["analyst", "checker"]},
  "turn_limit": 20,
  "timeout": 120
}
```

Each adapter reads a prompt on stdin and returns one JSON object on stdout. See the [runtime guide](RUNTIME.md) for the model contract and shared queue. Run `python3 .maintainer/chat.py --help` for the bundled HTTPS adapter. Supply absolute paths because adapters run in temporary working directories. A prompt cannot enforce a lack of tools. Use a restricted text endpoint for untrusted reports and keep provider credentials away from unrelated processes.

`turn_limit` defaults to zero, disabling analysis. Each assignment reserves two calls for the life of the database, including cancellations and failures. Twenty allows ten assignments. The limit is separate from job commands, provider spending limits and the poller's optional classifier. `timeout` is per command in seconds.

For **continuous two-agent intake** add an explicit standing rule to the desk configuration. Use this only after approving the repository, adapter access, cost and data sharing.

```json
{
  "auto_triage": {"github": "OWNER/REPO", "team": "triage", "include_body": false}
}
```

Start a [source-only poller](RUNTIME.md#1-collect-reports) with a separate plan containing `{"github":"OWNER/REPO"}`. Leave its classifier off to avoid duplicate analysis. The desk can process existing and future first-revision INBOX records from that feed. Chat reports, other repositories and clarified revisions require manual assignment. Both plans must explicitly enable body inclusion for a new report body to reach these two agents. Manual assignment uses the stored title, including appended clarifications.

## Start and operate

```sh
python3 .maintainer/desk.py doctor --config "$config"
python3 .maintainer/desk.py inspect --config "$config"
```

Doctor checks local configuration, token presence, CLI availability and analysis adapter paths. Inspect shows local ticket IDs, worker timestamps, reservations, model results and delivery counts. Treat its output as private. Neither command validates live delivery.

Only after authorizing replies to the configured rooms, start the listener in its own terminal. It drains eligible pending messages and responds to commands. No public HTTP endpoint is required.

```sh
python3 .maintainer/desk.py listen --config "$config" --send
```

Try `/help` and `/watch queue`. A Telegram group command looks like `/queue@YourBot`. For Feishu or Lark, mention the bot followed by `/queue`. Telegram keeps the topic ID. Feishu and Lark reply to the originating message.

Start with one eligible turn. The listener and workers can run independently. Keep bot tokens out of worker environments.

```sh
python3 .maintainer/desk.py worker --config "$config" --once
```

For ongoing work run each of the following in a separate terminal. A single `worker` without `--lane` alternates between the two and holds both worker locks.

```sh
python3 .maintainer/desk.py worker --config "$config" --lane analysis
python3 .maintainer/desk.py worker --config "$config" --lane development
```

| Command | Result |
| --- | --- |
| `/queue`, `/status N`, `/history N` | Latest 12 open tickets, next step and recent handoffs |
| `/teams`, `/health` | Agent pairs, remaining calls, last worker observations and uncertain deliveries |
| `/watch queue`, `/watch N` | New ticket alerts or changes to one ticket. Use `/unwatch` with the same argument to stop. |
| `/new TEXT` or a plain report | Create a ticket. A duplicate provider message is ignored. |
| `/assign N TEAM`, `/clarify N TEXT` | Request two calls or add evidence to a finished INBOX assessment |
| `/pause N`, `/resume N`, `/cancel N` | Control remaining analysis turns between calls. A running process finishes its current call. |
| `/develop N` | Request one proposal under a locally pinned plan |
| `/accept N` | Record a reviewed version privately. A desk requester cannot accept their own proposal. |

Assignment, pause, resume, cancellation, development and acceptance show a preview first. Use the button or type `/confirm TOKEN` or `/dismiss TOKEN` in the originating room. A decision expires after ten minutes. It is single-use and bound to the sender, room, current role, revision and relevant evidence. Changed targets need a fresh request. No chat command can choose a shell command, execute a patch, merge, deploy or publish.

### From a ticket to code review

1. Map the ticket number to the local card ID using `inspect`. Inspect the evidence and move the scoped revision to READY using [the local queue](CLI.md). A checked classification alone leaves it in INBOX.
2. Follow [the job example](RUNTIME.md#3-propose-one-patch). Add the inner job object to a top-level `jobs` array in the desk config, without `approve`. Verify the ID, READY revision, file digest, editable paths, test command, expected failure and adapters. Restart processes after editing configuration.
3. Request `/develop N` and confirm. The development process runs the pinned baseline check in a temporary copy and asks for one proposal. It cannot authorize candidate execution.
4. Inspect `python3 .maintainer/loop.py --show TASK_ID` locally. Use a separate [approved job plan](RUNTIME.md#4-verify-and-review) to test that exact snapshot and collect review and retrospective evidence. Use a job-only plan while the source poller runs.
5. The reviewer checks the complete local evidence, then privately confirms `/accept N`. This records an attestation. It leaves the working tree and remote untouched. Verify the current source again before any delivery.

## Observe unattended delivery

The [delivery worker](DELIVERY.md) handles existing GitHub PRs under its own policy. When the same project database is in use, `/health` includes the latest delivery stage and stored keeper observations. Inspect `keeper.py status --check` and `ship.py status` locally for pauses, deadlines and evidence. A local acceptance or chat command cannot start a remote merge or release.

## Stop, recover or extend

Use Ctrl+C to stop each process. A running host and a supervisor are needed for unattended recovery. A last-seen timestamp cannot prove a process is alive. Stop all relevant processes before changing grants or plans. Restart them together. Running calls can finish with their original permissions.

- If the queue seems quiet, check `/health`, `inspect` and `loop.py --status`. Check the CLI ready marker for each subscription. Long connections may miss events during disconnection. Old text messages beyond five minutes are ignored.
- Reconcile abandoned ANALYZING, REVIEWING or RUNNING reservations locally. Inspect any effects before authorizing a replacement revision. An uncertain send stays UNKNOWN or SENDING to avoid blind redelivery. Check the destination before repeating it.
- Keep the local database private. It retains report text, IDs, decisions, output and evidence. Stop processes before archiving it. Use a retention policy appropriate to the project. Restore the prior kit and configuration only after stopping all processes and preserving state.
- To add another provider, authenticate its events in a trusted client. Normalize the channel, stable event key, chat, sender, text, topic and private flag into `channels.Event`. Add provider validation, consume and send paths, then call `coordination.receive` on a connection initialized for this project. Preserve receipt deduplication, role checks and the outgoing reservation. Test replay, missing permissions, stale buttons and ambiguous sends. Slack, Discord, DingTalk and WeCom transports are not included.
