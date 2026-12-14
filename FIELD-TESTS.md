# Field tests | December 14, 2026

These were short trials on macOS arm64 with local project copies, Python 3.9.6, Go 1.27.1 and separate Codex CLI 0.174.0 processes. No issue replies, upstream changes, merge or deployment occurred. The trials exercised the runner during development. Offline tests cover additional scheduling and error paths.

## Adoption and upgrade

A fresh Codex CLI session in the test project identified all three instruction paths, the NOT_RUN rule and the scheduling restriction without being given those details in the prompt. We also installed [the previous revision](https://github.com/sjatsh/agent-maintainer/tree/2dc104296a0fe3ab47752d412b56d1d897e10eab) in a separate directory, added a queue item, then upgraded all four entry files. Existing rules, CRLF line endings and the card survived. A second installation reported zero changes.

## Public intake

The input was [tank issue 1](https://github.com/sjatsh/tank/issues/1) at [fc34b5c](https://github.com/sjatsh/tank/tree/fc34b5cb0e103c124ba924adb5216955c419b639).

The original prompt command printed instructions and left the queue empty. The new poller read one open report over three cycles, created one card for that version and classified it once. A title-only probe and the first classifier disagreed about bug versus feature. With a bounded body excerpt the classifier identified a request for new behavior. The extra context changed the input digest, so the two probes had different IDs.

The bundled frontend source map showed a single file selection in the list view. The [upload handler](https://github.com/sjatsh/tank/blob/fc34b5cb0e103c124ba924adb5216955c419b639/src/tank/rest/matter_controller.go#L258-L263) also reads one file per request. The separate frontend project and deployed environment were outside this trial. The card stayed in INBOX.

A fresh trial set the lifetime classification limit to one. It ran three finite cycles, three continuous polls before an intentional interrupt, then one more cycle after restart. All seven polls saw the issue. The same database held one card and one model attempt. The process exited with code 130 on interrupt. The classification budget survived the restart. The test did not measure multi-day reliability, sleep or reboot recovery.

## Regression to review

The trial used [uint128 at 578752b](https://github.com/sjatsh/uint128/tree/578752bd051cad20ccf126edcd6a9a7165c6d118).

The original suite passed. An investigator supplied a focused multiplication boundary test. The watchdog reproduced the assertion twice, with a single local alert. After a local scope decision, a model proposed a two-line change. The runner waited for inspection of the exact candidate before executing it. A later trial produced a smaller change that added a missing carry check to the overflow condition. This variability is why the runner binds approval to each candidate.

The input multiplied an integer with low word `2^64 - 1` and high word `(2^64 - 1) / 3` by three, in both operand orders. The valid control case doubled `2^127 - 1`. The [original function](https://github.com/sjatsh/uint128/blob/578752bd051cad20ccf126edcd6a9a7165c6d118/uint128.go#L175-L185) missed overflow when the first addition to the high word carried out.

```sh
go test -count=1 -run '^TestMulBoundaryCarry$' ./...
go test -count=1 ./...
go vet ./...
go test -race -count=1 ./...
```

These commands refer to a local copy with the additional boundary test.

| Stage | Observed result |
| --- | --- |
| Original suite | Exit 0 |
| Focused regression before the fix | Exit 1, required overflow panic missing |
| Same regression after the fix | Exit 0 |
| Full Go suite, vet and race | Exit 0 for each |
| Separate model review | Advisory pass |
| Retrospective | Recorded a carry-handling invariant and a proposed boundary check |
| Restart | Completed turns reused. Card still in REVIEW |

The latest candidate snapshot digest was `be446bd2765dda329e025d225b2f5594ffedf687c56a99f393be32f6eed8d4a0`. A separate local copy also passed five repetitions of the full suite, race and vet. The model did not discover the issue unaided. The baseline test, task scope and approval were supplied during the trial.

## Failures that changed the runner

- A single job awaiting approval prevented classification of unrelated reports. A regression test now verifies that intake proceeds while the candidate waits.
- The latest retrospective exceeded the 120-second limit. The journal showed STOPPED, and a normal restart refused to replay it. After inspection, a [one-stage retry](kit/RUNTIME.md#recover-a-stopped-review-or-retrospective) succeeded. Comparing the journal before and after showed exactly one new entry. The five previous entries, including the timeout, were unchanged.
- The retrospective copied a placeholder from its prompt into the lesson key. We removed the example, rejected that placeholder and excluded it from automatic proposals. A separate live call with the revised prompt returned `uint128-mul-missed-c0-overflow`. Use a project-defined lesson key to group related findings consistently.
- The former prompt command had no durable heartbeat. The runner now records its latest cycle separately from the last successful poll. The status command also exposes unfinished attempts and unverified proposals.

## Scope of the original local trials

Only the Codex adapter was tested with a live model. Chat Completions tests used simulated responses. Installation tests covered all four entry files. Automatic discovery outside Codex remains unverified. The portable instructions work as text. Actual discovery and execution depend on the host. The original local runner did not maintain a fleet, authorize reports, repair arbitrary multi-file projects, merge changes, publish releases or verify a production rollout. See the separate delivery tests below. A foreground loop needs a running host. A durable service requires a separately configured supervisor and a cost policy.

## Multi-agent handoffs

### What Magpie documents

At [7d0aa4b](https://github.com/yetone/magpie/tree/7d0aa4bf59ecfcbd091fb647af635cca5a75f4c4), Magpie identifies [Discord as a feedback channel](https://github.com/yetone/magpie/blob/7d0aa4bf59ecfcbd091fb647af635cca5a75f4c4/README.md#community). Its [lessons](https://github.com/yetone/magpie/blob/7d0aa4bf59ecfcbd091fb647af635cca5a75f4c4/LESSONS.md#L4-L19) describe agent-led development and nightly review. Its [engineering standards](https://github.com/yetone/magpie/blob/7d0aa4bf59ecfcbd091fb647af635cca5a75f4c4/docs/code-standards.md#L168-L195) tie merge evidence to a reviewed commit and check the actual release.

[An account of the author's October workflow](https://u1-lab.xiaoxia.io/yetone-loop-workflow/) describes concurrent work on GitHub and Discord, X feedback and periodic cleanup. The current repository limits who can open PRs. Treat the account as historical. We found no public confirmation that the team uses Feishu, Lark or Telegram to assign or approve engineering work. The shared queue, chat commands, roles and confirmation protocol here are our own design.

### What we ran

We installed the kit in fresh copies of the public revisions above. The source pollers, model processes and regression command ran directly on macOS. Chat inputs were simulated in memory. The delivery queue had no live sender. The final run exercised the following paths.

| Trial | Observation |
| --- | --- |
| tank | A real GitHub scan collected issue 1. Two successive worker invocations with fresh Codex processes classified the report as a feature and agreed on that classification. A third invocation made no new assignment. One INBOX card remained. |
| uint128 | A local watch detected the supplied failing Go regression. A simulated Feishu request and confirmation selected a locally pinned job. The developer proposed a patch while the source poller was still running. A subsequent worker did not execute the patch. |
| Handoff | Telegram subscribed to queue changes. Feishu followed the ticket and Lark queried the intervening stage. Each project had one local ticket and eight unsent entries. The two source pollers exited with status 130 after intentional interrupts. |
| Candidate identity | The final proposal had digest `b7ac009d0cf884a4724b8f38a0edd7fb3cff5bcb067320940cd5468f7d7dea49`. It stayed ACTIVE. The earlier Go verification in this report belongs to a different run. |
| Provider checks | The installed Lark CLI 1.0.96 schemas matched the message and card fields. Both text and card send and reply commands passed `--dry-run`. The Telegram API, Lark long connection, actual card clicks and message delivery were NOT_RUN against live accounts. |

An earlier title-only classification received an uncertain second opinion. An operator added evidence in the local trial, then two new calls agreed on the classification. The queue never promoted that result to a development job. We then separated classification review from patch review in the trusted prompt. A fresh scan and two new calls still produced a feature classification and a passing second opinion.

The original poller held the job lock even between source scans. We reproduced that contention on 8ba3eff with a local check. With separate source and job locks, a developer could claim work during polling. A second source poller was rejected on both versions. An early test harness also missed an interrupt in a background process. Repeating the trial with explicit signal handling let both pollers stop cleanly. This was a short concurrency test. It does not establish unattended uptime, delivery reliability or automatic releases.

Run `python3 kit/desk.py demo` and `python3 -m unittest discover -s tests -v` to reproduce the offline checks. The approval test uses a tiny local file and scripted model results. It exercises proposal, candidate testing, code review, retrospective, a changed evidence record and private human acceptance without contacting any chat provider.

## Unattended delivery and recovery

The [delivery worker](kit/DELIVERY.md) was tested on the host Mac. Local Git 2.55.0 created a bare repository, real file trees, a two-parent merge commit and a lightweight tag. A simulated GitHub service supplied reviews, checks, ref operations and release receipts. No PR, branch, tag, deployment or release was created in a remote repository during these tests.

| Trial | Result |
| --- | --- |
| Default behavior | A credential-free read of the public agent-maintainer PR list returned IDLE. The fake provider also produced a successful preview with zero writes. |
| Normal path | The simulated service received one merge, one tag creation and one release creation across separate worker invocations. Git resolved the tag to the merged tree. Merge-only mode issued only the merge. |
| Failure handling | A changed PR head, removed review, foreign author, unprotected branch, untrusted check app, missing check, cancelled CI and incomplete evidence prevented admission. Unexpected merge parents, a retargeted tag and a foreign release receipt stopped further progress. |
| Lost responses | Each simulated write succeeded remotely and lost its response once. The restarted worker verified each effect by reading the service. Three distinct writes completed the sequence without duplicates. A crash before the first write reached HOLD after the simulated deadline. |
| Assets | A pending asset delayed completion. A simulated uploaded asset with a size and SHA-256 receipt completed the run. A zero-byte asset stopped it. Binary contents were not downloaded. |
| Real restart | A pinned, intentionally failing local check ran five times, stopped on SIGTERM and resumed for 150 more turns in approximately 171 seconds total. The final database had 155 attempts, one card, one check receipt and a passing SQLite integrity check. |
| Simulated scheduler time | Over 8,000 turns across 30 simulated days, with every 97th turn failing, retained one scheduler state row. Separate tests exercised a real child timeout, persisted cooldown, missed heartbeat, credential isolation, pause and recovery. |
| Host services | macOS `plutil -lint` accepted the generated LaunchAgent. The systemd template passed structural tests on macOS. Service registration, reboot and Linux runtime checks were NOT_RUN. |

The first restart trial counted a wait for a persisted deadline as one of the requested turns. The revised scheduler counts actual attempts. The measured run above used that fix. The synthetic check's expected failure was a successful detection by the poller. No live model or chat provider was called for these trials.

Reproduce the deterministic cases with `python3 -m unittest discover -s tests -p 'test_ship.py' -v` and the same command with `test_keeper.py`. These tests exercise the state machine and transport contract. Live GitHub writes, a real project's CI and credential permissions, package publication, deployment, host sleep and multi-day uptime remain unverified.
