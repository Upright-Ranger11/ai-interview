"""供升级前已经开始的单技术面会话续答和收尾。"""

import json
import re

if __package__:
    from .interview import WEIGHTS, generate
else:
    from interview import WEIGHTS, generate

GREETING = "你好，我是面试官 A。这场 C 语言底层开发初面会聊基础知识、你的项目和排障思路，最后留时间给你提问。"


def make_report(card, turns, api_key):
    task = (
        "面试已结束。按角色卡为三个维度评分，结合权重给出结论。只返回 JSON 对象。"
        "“维度”是对象，以三个维度的全名为键，每项含整数“得分”(1—5)、"
        "同维度的整数“证据轮次”、具体“判断”和可操作的“建议”。"
        "“结论”选四档之一。“一票否决”通常为 null；仅在原话明确证实严重诚信等问题时，"
        "填含“原因”和整数“证据轮次”的对象，并在结论中给出不推荐。答错或证据不足不能作为否决依据。"
    )
    for _ in range(2):
        raw = generate(card, turns, task, api_key)
        try:
            report = json.loads(raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip())
            rows = {}
            total = 0
            by_round = {turn["轮次"]: turn for turn in turns}
            for name, weight in WEIGHTS.items():
                row = report["维度"][name]
                score = row["得分"]
                evidence = by_round[row["证据轮次"]]
                if (type(score) is not int or not 1 <= score <= 5 or evidence["维度"] != name
                        or not all(isinstance(row[k], str) and row[k].strip() for k in ("判断", "建议"))):
                    raise ValueError
                rows[name] = {**row, "权重": weight, "原话": evidence["回答"]}
                total += score * weight
            conclusion = report["结论"]
            if conclusion not in ("强烈推荐", "推荐", "待定", "不推荐"):
                raise ValueError
            veto = report["一票否决"]
            if veto is not None:
                if not isinstance(veto["原因"], str) or not veto["原因"].strip() or conclusion != "不推荐":
                    raise ValueError
                veto["原话"] = by_round[veto["证据轮次"]]["回答"]
            return {"维度": rows, "总分": total / 100, "结论": conclusion, "一票否决": veto}
        except (TypeError, KeyError, ValueError):
            task += " 请核对 JSON 字段、分数和证据轮次，严格使用上述格式。"
    raise RuntimeError("评分格式或证据轮次有误，未生成有效报告。")


def round_label(state):
    if state.get("当前维度") == "候选人反问":
        return "候选人反问"
    return f"第 {len(state.get('问答', [])) + 1} 轮"


def strip_round_prefix(text):
    return re.sub(r"^\s*第\s*\d+\s*轮\s*[：:]\s*", "", (text or "").strip()).strip()


def format_question(round_no, text):
    clean = strip_round_prefix(text)
    return f"第 {round_no} 轮：{clean}" if clean else ""


def recent_turns(state, limit=8):
    return [dict(item) for item in state.get("问答", [])[-limit:]]


def normalize_model_text(text, fallback):
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return fallback
    answer = lines[0]
    indexes = [index for index in (answer.find("？"), answer.find("?")) if index >= 0]
    if indexes:
        answer = answer[: min(indexes) + 1]
    return answer or fallback


def ask_model(card, turns, task, api_key, fallback):
    if not api_key:
        return fallback
    try:
        text = generate(card, turns, task, api_key)
    except RuntimeError as error:
        raise RuntimeError(str(error)) from error
    return normalize_model_text(text, fallback)


def append_message(state, role, text):
    state.setdefault("messages", []).append(
        {"role": role, "speaker": state.get("角色", "技术面试官"), "text": text}
    )


def start_interview(state, card, api_key):
    if state.get("已开始"):
        return state["当前问题"]
    first_question = state["当前问题"]
    fallback = f"{GREETING}\n第 1 轮：{first_question}"
    task = (
        "面试刚开始。按角色卡用面试官本人的口吻简短开场，并问第一道问题。"
        "一次只问一个问题，不要替候选人回答，不要泄露答案。"
    )
    reply = ask_model(card, [], task, api_key, fallback)
    if "？" not in reply and "?" not in reply:
        reply = f"{reply.rstrip()}\n第 1 轮：{first_question}"
    state["已开始"] = True
    append_message(state, "ai", reply)
    return reply


def resume_interview(state):
    if not state.get("已开始"):
        return ""
    reply = format_question(len(state.get("问答", [])) + 1, state["当前问题"])
    if state.get("状态") != "进行中":
        reply = "本次面试已结束，可以点击“查看反馈”。"
    append_message(state, "ai", reply)
    return reply


def build_hint(state, card, api_key):
    current_question = state.get("当前问题", "")
    hint = state.get("当前提示") or "先说一个具体例子，再说明你的判断依据。"
    fallback = f"可以沿着这个方向想：{hint.rstrip('。！？!?')}。先给一个具体例子，不急着下结论。"
    task = (
        f"候选人请求提示。当前题目是：{current_question}。"
        "只给方向性提示，不要给答案，不要泄题，不要评分，输出一句话。"
    )
    return ask_model(card, recent_turns(state), task, api_key, fallback)


def handle_answer(state, card, api_key, text):
    answer = text.strip()
    dimension = state.get("当前维度") or "基础技术知识"
    queue = state["问题队列"]

    if dimension == "候选人反问":
        if answer.rstrip("。.!！？?") in {"没有", "没有了", "无"}:
            reply = "好的，接下来可以点击“结束面试”查看反馈。"
        else:
            fallback = "这个问题我先记下，具体招聘安排会在面试结束后结合流程说明。"
            task = f"候选人最后反问：{answer}。按角色卡简短回答，不承诺录用或薪资，输出一句话。"
            reply = ask_model(card, recent_turns(state), task, api_key, fallback)
            state.setdefault("候选人反问", []).append({"问题": answer, "回复": reply})
        append_message(state, "ai", reply)
        return reply

    turn_no = len(state["问答"]) + 1
    state["问答"].append(
        {
            "轮次": turn_no,
            "维度": dimension,
            "问题": state.get("当前问题", ""),
            "回答": answer,
        }
    )

    next_index = min(state.get("当前索引", 0) + 1, len(queue) - 1)
    next_item = queue[next_index]
    fallback = format_question(turn_no + 1, next_item["问题"])
    task = (
        "候选人刚回答了上一题。请根据角色卡和已有问答，决定继续追问还是进入下一阶段。"
        "一次只输出面试官的下一句提问，不要给答案，不要一次问多个问题。"
    )
    reply = ask_model(card, recent_turns(state), task, api_key, fallback)

    state["当前索引"] = next_index
    state["当前问题"] = strip_round_prefix(reply) or next_item["问题"]
    state["当前维度"] = next_item["维度"]
    state["当前提示"] = next_item["提示"]
    display = format_question(turn_no + 1, state["当前问题"])
    append_message(state, "ai", display)
    return display


def format_report(report):
    lines = [f"结论：{report.get('结论', '待定')}"]
    for name, row in report.get("维度", {}).items():
        lines.append(
            f"{name}：{row.get('得分', 0)}/5。判断：{row.get('判断', '')} "
            f"建议：{row.get('建议', '')} 原话：“{row.get('原话', '')}”"
        )
    veto = report.get("一票否决")
    if veto:
        lines.append(f"一票否决：{veto.get('原因', '')}")
    lines.append("亮点：能把回答落到具体经历或思路。" if report.get("结论") in {"强烈推荐", "推荐"} else "建议：补充更多具体原话和实现细节。")
    return "\n".join(lines)


def build_report(state, card, api_key):
    turns = state.get("问答", [])
    stored = state.get("反馈") or {}
    if state.get("状态") == "已完成" and stored:
        feedback = stored.get("feedback", "")
        if not feedback.startswith(("本次使用本地规则反馈", "本次面试还没有有效回答")):
            return stored.get("score"), feedback
        # 旧报告的本地估分即使后来配好密钥，也不能当作模型评分。
        api_key = None

    if not turns:
        score, feedback = None, "未评分。本次面试还没有有效回答。"
    elif api_key:
        report = make_report(card, turns, api_key)
        score = round(report["总分"] * 20)
        feedback = format_report(report)
    else:
        score, feedback = None, "未评分。本场未生成模型评分，已保存逐轮问答，可在聊天记录中回看。"

    state["状态"] = "已完成"
    state["反馈"] = {"score": score, "feedback": feedback}
    return score, feedback
