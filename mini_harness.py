
# mini_harness.py — 最小 Harness 演示（教学用，非生产代码）
import json
import re
import time

TOOLS = {
    "read_file": {
        "description": "读取文件内容",
        "parameters": {"path": {"type": "string"}},
        "concurrency_safe": True,
        "destructive": False,
    },
    "write_file": {
        "description": "写入文件（全量覆盖）",
        "parameters": {
            "path": {"type": "string"},
            "content": {"type": "string"}
        },
        "concurrency_safe": False,  # 写入必须串行
        "destructive": True,        # 不可逆 -> 走强权限
    },
    "run_bash": {
        "description": "执行 shell 命令",
        "parameters": {"command": {"type": "string"}},
        "concurrency_safe": False,
        "destructive": True,
    },
    "finish": {
        "description": "完成任务并退出循环",
        "parameters": {"summary": {"type": "string"}},
        "concurrency_safe": False,
        "destructive": False,
    }
}


# ---------- ① 权限链：硬逻辑（确定性） ----------
DENY_PATTERNS = [r"rm\s+-rf", r"DROP\s+DATABASE"]
DENY_PATHS = ["/etc/", "/var/lib/mysql", "production/"]


def permission_check(tool: str, args: dict) -> tuple[bool, str]:
    """权限检查：命中规则直接拒绝，不依赖模型理解。"""
    if tool == "run_bash":
        for pat in DENY_PATTERNS:
            if re.search(pat, args["command"]):
                return False, f"拒绝：命令命中禁止模式 {pat}"

    if tool in ("write_file", "run_bash"):
        path = args.get("path", "") if tool == "write_file" else ""
        for p in DENY_PATHS:
            if p in path:
                return False, f"拒绝：路径 {p} 受保护"

    return True, ""


# ---------- ② Hook：退出拦截（确定性验证） ----------
HAS_RUN_TESTS = {"flag": False}


def pre_finish_hook(summary: str) -> tuple[bool, str]:
    """finish 前置验证：没跑过测试不允许退出。"""
    if not HAS_RUN_TESTS["flag"]:
        return False, "不允许退出：尚未运行测试，请先运行测试命令并确认通过。"

    return True, ""


# ---------- ③ 上下文预算：超过阈值触发压缩 ----------
CTX_BUDGET = 10  # 演示用小阈值：消息超过 10 条就压缩


def compress_history(history: list[dict]) -> list[dict]:
    """把累积消息压缩成一条摘要（真实实现调用 LLM，这里用占位）。"""
    old = history[:-4]

    summary = {
        "role": "system",
        "content": f"[历史摘要] 已完成 {len(old)} 轮交互，关键决策已提取。"
    }

    return [summary] + history[-4:]


# ---------- ④ 执行循环 ----------
def agent_loop(model_call, max_steps=8, max_cost=1.0):
    history = [
        {
            "role": "system",
            "content": "你是编程助手。完成任务后必须调用 finish。"
        }
    ]

    cost = 0.0

    for step in range(max_steps):

        if cost >= max_cost:
            print("停止：预算耗尽")
            break

        if len(history) > CTX_BUDGET:
            history = compress_history(history)

        reply = model_call(history)  # 模型输出（文本或工具调用）

        tool_call = parse_tool_call(reply)

        if tool_call is None:
            history.append({"role": "assistant", "content": reply})
            continue

        name, args = tool_call

        ok, msg = permission_check(name, args)  # 权限链

        if not ok:
            history.append({
                "role": "tool",
                "content": f"权限拒绝：{msg}"
            })
            continue

        if name == "finish":
            ok, msg = pre_finish_hook(args["summary"])  # Hook 拦截

            if not ok:
                history.append({"role": "tool", "content": msg})
                continue

            print("任务完成：", args["summary"])
            break

        result = execute_tool(name, args)  # 执行

        if name == "run_bash" and "test" in args["command"]:
            HAS_RUN_TESTS["flag"] = True  # 记录“跑过测试”

        history.append({
            "role": "tool",
            "content": json.dumps(result, ensure_ascii=False)
        })

        cost += 0.01  # 成本记录

    else:
        print("停止：达到最大步数仍未 finish")
