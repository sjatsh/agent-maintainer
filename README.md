# Agent Maintainer

**把这个仓库链接发给 AI，让它为当前项目接入一套持续维护工作流。**

适用于代码库、文档、数据任务和内部工具。换模型、换 Agent、换机器，任务仍能接着做。核心是普通 Markdown，命令行工具完全可选。

> 帮当前项目接入 https://github.com/sjatsh/agent-maintainer 。先读 START.md，遵守当前项目规则，完成适配、试跑和验证，保留已有指令。暂不开启定时任务或外部写入。

**AI 入口 → [START.md](START.md)** · [流程](kit/FLOW.md) · [接入不同工具](ADAPTERS.md) · [自动运行](kit/LOOPS.md) · [实例](EXAMPLE.md) · [单文件版](PORTABLE.md) · [可选队列](kit/CLI.md)

If you are an agent, read [START.md](START.md) first. The workflow is plain text. Use the target project's language and policies. A link alone grants no permission to write, publish or schedule work.

## 三个循环，共用一份任务记录

| 循环 | 输入 | 一次运行的产物 |
| --- | --- | --- |
| 反馈分流 | Issue、PR、聊天、工单或一段用户描述 | 去重后的任务、复现条件、优先级和验收条件 |
| 开发与交付 | 已授权的明确任务 | 独立修改、基线对照、验证证据、审查结果、交付草稿 |
| 复盘 | 返工、回滚、重复故障和遗漏 | 可复用的回归样例、规则候选及其证据 |

可以由一个人和一个对话依次完成，也可由多个 Agent 分工。工具负责保存进度，宿主负责模型调用、权限和调度。发布、回复用户和扩大权限需要项目拥有者授权。

## 选择最小接入方式

- **只有对话**：上传 [PORTABLE.md](PORTABLE.md) 或把它粘贴进上下文，每次结束带走更新后的卡片。
- **有文件权限**：把 `kit/` 放到目标的 `.maintainer/`，把 [入口段落](ENTRY.md) 合并到宿主实际读取的项目指令。已有文件先比较差异。
- **有 Python 3.9+**：在本仓库运行以下命令。无第三方包，无网络请求。先预览，再应用，最后做离线检查。

```sh
python3 install.py /path/to/project
python3 install.py /path/to/project --apply
cd /path/to/project
python3 .maintainer/run.py doctor
python3 .maintainer/run.py demo
```

默认接入根目录 AGENTS.md 和已存在的常见指令文件。用 `--entry claude` 或 `--entry all` 显式选择。项目特有的命令、风险和交付边界由接入者写入 `.maintainer/PROJECT.md`。未配置的能力不能标成已验证。

## 下一轮怎么开始

直接对已读取项目规则的 AI 说以下任意一句。没有执行权限的宿主会产出交接卡。

- “运行一轮反馈分流，把下面三条反馈去重并列出验收条件。”
- “认领已授权的任务 docs-17，验证原问题，修改后留给独立审查。”
- “独立审查 docs-17 的候选 v2，核对原要求，尝试找出一个反例。”
- “复盘这一周的返工，给出应补的回归测试和规则候选。”

[命令行用法](kit/CLI.md) · [自动化边界](kit/LOOPS.md) · [开发与验证](CONTRIBUTING.md)

## 适用范围

Codex、Claude Code、OpenCode、ZCode、OpenClaw、Gemini CLI、Cursor、Copilot、DeepSeek 驱动的客户端或自建 Harness 可以使用同一份流程。自动加载能力随宿主和版本变化。普通聊天模型只负责分析与交接，不能凭一段提示词获得文件、联网、持续运行或执行权限。

灵感来自 [Magpie 的公开复盘](https://github.com/yetone/magpie/blob/main/LESSONS.md) 和 [作者的维护实践](https://x.com/yetone/status/2109855710444237018)。本项目独立实现，未打包任何厂商运行时，也不要求将项目上传到本仓库。

[MIT 许可](LICENSE) · 可商用和修改，分发时保留版权与许可声明。
