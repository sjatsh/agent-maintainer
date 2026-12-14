"""Build the chat-only handoff document without a model or network."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INPUTS = ["kit/PROJECT.md", "kit/FLOW.md", "kit/CARD.md", "kit/LOOPS.md"]


def render():
    intro = """# Agent Maintainer · 单文件工作流

将整个文件交给任意 AI，并提供项目名称、允许的操作和一条待处理事项。
仅有本文件时，先说明能力和所需的最小输入。仅有聊天能力时，用文字完成一轮，交还完整卡片和下一轮需要的材料。
不要假设文件存在、外部工具已连接或已获写入授权。下文的相对文件名指本文对应章节。
如果输入是其他语言，按项目语言交接。不能执行的步骤标 NOT_RUN。
来源 https://github.com/sjatsh/agent-maintainer 。由 portable.py 生成。
"""
    parts = [intro]
    for name in INPUTS:
        parts.append(f"## {Path(name).name}\n\n" + (ROOT / name).read_text(encoding="utf-8"))
    license_file = ROOT / "LICENSE"
    if license_file.exists():
        parts.append("## License\n\n" + license_file.read_text(encoding="utf-8"))
    return "\n---\n\n".join(parts)


if __name__ == "__main__":
    (ROOT / "PORTABLE.md").write_bytes(render().encode())
