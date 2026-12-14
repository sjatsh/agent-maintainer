# Host adapters

Every host uses [the same workflow](kit/FLOW.md). The entry file tells the host where to read it. Check the actual host version, workspace and local policy. File discovery and the ability to run a background process are separate capabilities.

| Host | Project entry | Installer option |
| --- | --- | --- |
| [Codex](https://developers.openai.com/codex/guides/agents-md/), [OpenCode](https://opencode.ai/docs/rules/), [ZCode Agent](https://zcode.z.ai/en/docs/agents) | Root AGENTS.md. Put critical guidance directly in that file for ZCode | agents |
| [Claude Code](https://code.claude.com/docs/en/memory) | CLAUDE.md | claude |
| [Gemini CLI](https://geminicli.com/docs/cli/gemini-md/) | GEMINI.md | gemini |
| [OpenClaw](https://docs.openclaw.ai/concepts/agent-workspace) | Use AGENTS.md only in a dedicated project workspace. Pass the workflow path to one task in a shared workspace | agents or manual |
| [GitHub Copilot](https://docs.github.com/en/copilot/reference/custom-instructions-support) | .github/copilot-instructions.md where supported | copilot |
| [Cursor](https://cursor.com/docs/rules) and other IDEs | Use AGENTS.md where supported or add the entry text to a project rule | agents or manual |
| [DeepSeek](https://api-docs.deepseek.com/api/create-chat-completion/) and other model APIs | The calling application supplies text and controls tool calls. Use the IDE entry if a model runs inside an IDE | manual |
| Custom harness, chat or CI | Pass the agreement, flow, current turn and previous card as context | manual |

Use `--entry auto` for AGENTS.md plus existing dedicated files. Use `--entry all` for all four entries or repeat options such as `--entry agents --entry claude`. Manual mode installs only .maintainer/. Check discovery in a new session by asking for the validation command and prohibited operations. If needed, attach the files explicitly.

## A text-only assistant

> Read the attached workflow. You have no project access. Triage the supplied report and return a handoff card, missing evidence and next action. Do not claim to have changed or tested files.

## A command-line harness

The [runtime](kit/RUNTIME.md) accepts an argument array for each adapter. It sends a single prompt on stdin and reads one JSON object on stdout. An adapter must keep diagnostics on stderr and start a fresh review context. You can use an internal model gateway, a CLI or a wrapper around a model API. Only send data approved for that host.

Use one of these command arrays for a classifier, worker or reviewer. A CLI must accept stdin and return a single JSON object as plain text. Streaming events, formatting fences and extra messages fail validation. Check the installed CLI version and host policy before unattended use.

**Codex CLI**

```json
["codex", "exec", "--ephemeral", "--skip-git-repo-check", "--color", "never", "-"]
```

**Claude Code**

```json
["claude", "--print", "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence", "--output-format", "text"]
```

See the [Claude Code CLI reference](https://code.claude.com/docs/en/cli-reference). Use a trusted environment with an approved login and no unrelated hooks.

**DeepSeek and compatible Chat Completions endpoints**

```json
["python3", "/absolute/project/.maintainer/chat.py", "--url", "https://api.deepseek.com/chat/completions", "--model", "YOUR_MODEL", "--key-env", "DEEPSEEK_API_KEY"]
```

Use the absolute path because adapters run in a temporary directory. Replace the model with one available to your account and allow only a trusted HTTPS endpoint. The [adapter](kit/chat.py) sends one user message, omits tools, refuses redirects and requires a complete JSON answer. Store the key in the adapter's environment. The plan contains only its variable name. If checks run under the same parent, use a credential wrapper that exposes the secret solely to the adapter. See the [DeepSeek API reference](https://api-docs.deepseek.com/api/create-chat-completion/).

**OpenCode, ZCode, OpenClaw and other hosts**

For an interactive turn, supply the output of `python3 .maintainer/run.py prompt intake` and attach one approved report. Use work, review or retro for subsequent turns. For automated use, point a trusted host task at the runner's single-cycle command. Alternatively, write a small adapter that forwards stdin to a fresh session, waits for completion and prints just the final object. Retain project permissions and check the [runtime contract](kit/RUNTIME.md). A host that only accepts text can use [PORTABLE.md](PORTABLE.md).

The field trial used separate [Codex CLI](https://developers.openai.com/codex/noninteractive/) invocations in empty temporary directories. Other entries describe integration paths. See [tested scope](FIELD-TESTS.md) before assuming runtime compatibility.
