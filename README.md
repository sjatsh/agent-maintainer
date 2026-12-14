# Agent Maintainer

Give an assistant one link to set up a maintenance workflow in an existing project. Keep the rules, evidence and handoffs when you switch models.

> Set up https://github.com/sjatsh/agent-maintainer in this project. Read START.md first. Preserve existing rules, adapt the workflow, run a local trial and report the gaps. Leave scheduling and external writes off.

**[Start here](START.md)** | [Single-file edition](PORTABLE.md) | [Host adapters](ADAPTERS.md) | [Run a loop](kit/RUNTIME.md) | [Manage agents from chat](kit/DESK.md) | [Field tests](FIELD-TESTS.md)

## What runs on its own?

| Mode | What you get | Where it stops |
| --- | --- | --- |
| Chat | One structured turn and a portable handoff card | The conversation ends |
| Local queue | Persistent claims, version checks and lessons | A person or a host invokes the next command |
| Team desk | Telegram, Feishu and Lark share tickets, assignments, subscriptions and confirmations | Dedicated bot setup and permission to send replies are required |
| Polling | Repeated public GitHub scans or a pinned local regression check | New reports enter INBOX |
| Approved jobs | A proposed diff, baseline evidence, candidate checks, a separate review call and a retrospective | Inspect the exact diff before running candidate code. Delivery stays under project control |

The optional Python runner has no third-party dependencies. Choose a trusted CLI or the included HTTPS adapter for DeepSeek and compatible endpoints. The same workflow fits Codex, Claude Code, OpenCode, ZCode, OpenClaw and custom harnesses. There is no hosted service, automatic merge, public reply or release. You can use the [plain-text workflow](kit/FLOW.md) without Git, a model API or Python.

## Try it in a project

From a reviewed copy of this repository, preview the file changes before applying them.

```sh
python3 install.py /path/to/project
python3 install.py /path/to/project --apply
cd /path/to/project
python3 .maintainer/run.py doctor
python3 .maintainer/run.py demo
```

Fill in `.maintainer/PROJECT.md` from the project's own instructions and tests. The demo uses fictional work in a temporary database. For a live read-only GitHub trial, create a new JSON file **outside** the project containing `{"github":"OWNER/REPO"}`. Replace the placeholder with a public repository you may read.

```sh
python3 .maintainer/loop.py --plan /path/to/plan.json --cycles 2 --interval 60
python3 .maintainer/loop.py --status
python3 .maintainer/run.py list
```

This scans one page per cycle. It records local cards without sending them to a model. Use [the runtime guide](kit/RUNTIME.md) to configure a classifier, watch a check, review a patch, bound costs and resume after an interruption.

For continuous polling on a running host, use `--cycles 0 --interval 3600` after approving the schedule. For a managed service, configure the host to invoke a single cycle against persistent storage. Installing the kit does not enable a schedule.

In [two public project trials](FIELD-TESTS.md), the runner collected a real feature request once across restarts and verified a multiplication fix against a failing Go regression. A maintainer supplied the regression case and inspected the candidate before execution.

## Coordinate an agent team

Try `python3 kit/desk.py demo` in this repository. It walks through a Telegram report, a Feishu assignment and a Lark status check with two scripted agents and no network access.

[Connect the team desk](kit/DESK.md) to a project to use real adapters. An optional, budgeted rule sends new reports from one GitHub repository to an analyst and a checker. Run source collection, chat, analysis and local development in separate processes. Use `/watch queue` for new arrivals and `/history 1` to see who needs to act next.

A passing classification leaves the ticket in INBOX. A scoped job can propose a patch. Candidate execution requires inspection on the host. Final acceptance in chat records a decision for a specific version. The [field tests](FIELD-TESTS.md#multi-agent-handoffs) distinguish live model calls from simulated chat events.

## One workflow, three loops

1. **Intake.** Identify the report, preserve the evidence and define a checkable outcome.
2. **Work and review.** Reproduce the problem, propose a small change and test the approved candidate. Give the reviewer the exact version and evidence.
3. **Retrospective.** Turn recurring mistakes into regression cases. Propose a rule after three distinct days with the same cause.

[Prompts](kit/LOOPS.md) | [Manual example](EXAMPLE.md) | [Queue reference](kit/CLI.md) | [Contributing](CONTRIBUTING.md)

Inspired by [Magpie's lessons](https://github.com/yetone/magpie/blob/main/LESSONS.md) and [its engineering standards](https://github.com/yetone/magpie/blob/main/docs/code-standards.md). Independently implemented under the [MIT license](LICENSE).
