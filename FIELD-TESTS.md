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

## What remains outside the runner

Only the Codex adapter was tested with a live model. Chat Completions tests used simulated responses. Installation tests covered all four entry files. Automatic discovery outside Codex remains unverified. The portable instructions work as text. Actual discovery and execution depend on the host. The runner does not maintain a fleet, automatically authorize reports, repair arbitrary multi-file projects, merge changes, publish releases or verify a production rollout. A foreground loop needs a running host. A durable service requires a separately configured supervisor and a cost policy.
