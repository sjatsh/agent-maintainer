# 按能力接入

所有宿主共用 [FLOW.md](kit/FLOW.md)。入口仅用于找到流程。识别宿主后选择最小入口，不能读取文件时直接把正文放进对话。没有自动发现功能也能使用。

| 宿主 | 建议入口 | install.py 参数 |
| --- | --- | --- |
| [Codex](https://developers.openai.com/codex/guides/agents-md/)、[OpenCode](https://opencode.ai/docs/instructions)、[ZCode Agent](https://zcode.z.ai/cn/docs/agents) | 打开目标工作区根目录，AGENTS.md 中放直接可读的入口。ZCode 不依赖嵌套或导入 | agents |
| [Claude Code](https://code.claude.com/docs/en/memory) | 项目 CLAUDE.md | claude |
| [Gemini CLI](https://geminicli.com/docs/cli/gemini-md/) | 项目 GEMINI.md | gemini |
| [OpenClaw](https://docs.openclaw.ai/concepts/agent) | 仅当目标就是专用工作区时用根 AGENTS.md。共享工作区把路径和提示词传给指定任务 | agents 或 manual |
| [GitHub Copilot](https://docs.github.com/en/copilot/reference/custom-instructions-support) | 支持仓库指令的功能用 .github/copilot-instructions.md | copilot |
| [Cursor](https://cursor.com/docs/rules)、其他 IDE | 支持 AGENTS.md 时用它，否则在项目规则中引入 ENTRY.md 的内容 | agents 或 manual |
| [DeepSeek API](https://api-docs.deepseek.com/guides/tool_calls/)、任意模型 API | 由客户端加载文本并执行已批准的工具调用。使用 DeepSeek 的 IDE 选择对应 IDE 入口 | manual |
| 任意 Agent、聊天、CI、内部 Harness | 将项目说明、流程、当轮提示词和上一张卡片组合成一次输入 | manual |

`auto` 写 AGENTS.md 及已存在的上述专用指令文件。`all` 写四个入口。可重复指定 `--entry agents --entry claude`。manual 只放置工具和流程。不同版本或托管策略可能限制指令加载。新建会话要求复述项目验证方法和禁止动作，对照 PROJECT.md 检查，未加载时显式附上文件。禁止为接入而改动用户全局设置。

## 纯对话启动词

> 使用下文维护流程。你不能访问项目或运行工具，依据我提供的材料做一次分流。输出一张可交给其他人的卡片、缺失证据和下一步，不能声称已修改或已验证。以下是项目约定、流程、任务卡和标明来源的反馈。

## 自动化接口

运行 [单轮提示词](kit/LOOPS.md) 后由宿主决定如何传入下一轮。可使用 [Codex 非交互模式](https://developers.openai.com/codex/noninteractive/) 或其他 CLI、定时任务、队列消费者与人工审查。无须安装专属插件。只向获准的模型提供准许外发的内容。项目不附带联网采集器、模型密钥、长期服务或生产发布权限。
