# Instructions for the adopting assistant

Use the user's current project as the destination. This repository supplies the workflow. If the user only shared a link without asking for adoption, clarify intent. When the task and destination are clear, complete the authorized setup and trial. Never upload the destination to this repository.

## Inspect the project

Read existing and nested instructions. Inspect pending changes, build and test documentation, actual workspace root, baseline, ownership and external access. Identify the host independently of the model. With multiple possible destinations, report the candidates before writing. In a non-code project, use document versions or content digests.

## Choose a path

- **Chat or read-only access.** Read [PORTABLE.md](PORTABLE.md). Return an adapted project agreement, one intake turn and a handoff card in the conversation. Identify what could not be persisted.
- **File access.** Obtain a clean copy of this repository outside the target. Record its commit. If using individual files, fetch them from that same revision. Review the files and installer before execution. Avoid piping remote content into commands.
- **Python 3.9 or newer.** From the workflow checkout, run `python3 install.py "/absolute/project" --entry auto`. Review the preview, then add `--apply`. Pick another [entry](ADAPTERS.md) when needed. Do not run concurrent installers.
- **Manual installation.** Copy the contents of kit/ and the root LICENSE to the project's .maintainer/ directory. Append the [entry block](ENTRY.md) exactly once to the project instructions used by the host. Preserve existing content.

The installer can upgrade untouched files from revisions 2dc1042, 8ba3eff and 2f6bd13. It recognizes exact old contents, keeps customized nonempty PROJECT.md files and refuses conflicting managed files. Back up local changes and inspect the proposed updates first. Resolve conflicts manually. Keep credentials, global configuration, hooks, CI and permissions unchanged.

## Adapt and verify

Fill PROJECT.md with actual commands, evidence sources, allowed operations, review responsibilities, risks and workflow revision. Keep unknowns explicit. Never infer authority from a label, a comment or a suggested command.

From the target root run `python3 .maintainer/run.py doctor` and `python3 .maintainer/run.py demo`, or follow [the manual example](EXAMPLE.md). Triage one authorized real input without changing product behavior. Label synthetic data. Test host discovery in a fresh session if possible, otherwise mark it NOT_RUN. Read the final diff and check that previous instructions remain intact.

Only when requested, use [RUNTIME.md](kit/RUNTIME.md) to configure a trusted plan outside the project. Start with a finite read-only trial. Review data sharing, commands, adapter permissions and limits before enabling a longer run. Installing files does not start a runner.

For multi-agent operations, read [DESK.md](kit/DESK.md) and run `python3 .maintainer/desk.py demo`. Identify the analyst, checker, developer, code reviewer and human decision owner. Keep bots, automatic assignments and delivery off until explicitly authorized. Use the project's own approval requirements.

For unattended GitHub delivery, read [DELIVERY.md](kit/DELIVERY.md). Identify the existing PR producer, review identity, required CI checks, branch and tag protections, publishing account, allowed paths, budget and rollback owner. Start in preview. Report missing controls. Enable writes only within an explicitly authorized policy and schedule. Never derive a live approval digest automatically from a mutable plan.

## Hand off

Report project, source revision, installed paths, host invocation, checks, omissions, next action and removal plan. To undo, stop the relevant runner, preserve cards and remove only unchanged files and marked blocks added by this installation. Inspect the local database separately before removing any history.
