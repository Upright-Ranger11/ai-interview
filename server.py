"""微信开发者工具使用的本地面试服务。"""

import argparse
import json
import os
import random
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_hex
from threading import Lock

from interview import generate, make_report, question_bank


BASE_DIR = Path(__file__).resolve().parent
TECH_CARD_PATH = BASE_DIR / "miniprogram" / "src" / "ai_interview" / "技术面试官.md"
GREETING = "你好，我是面试官 A。这场 C 语言底层开发初面会聊基础知识、你的项目和排障思路，最后留时间给你提问。"
PROJECT_QUESTION = "选一个你亲自写过的程序，你在里面具体负责哪部分？"
REVERSE_QUESTION = "面试题到这里。你有什么想问我的吗？没有的话可以点击结束面试查看反馈。"
QUESTION_DETAIL_RE = re.compile(
    r"^\s*\d+\.\s*(.+?？)（(基础技术|排障)维度）\s*\n\s*追问方向：(.+?)\s*\n\s*期望信号：(.+?)\s*$",
    re.MULTILINE,
)
SESSION_RE = re.compile(r"[0-9a-f]{48}")


def get_api_key():
    return (os.getenv("DEEPSEEK_API_KEY") or "").strip()


def load_card(role_card_name):
    name = (role_card_name or "技术面试官").strip()
    if name != "技术面试官":
        raise ValueError("暂只支持技术面试官角色卡")
    return TECH_CARD_PATH.read_text(encoding="utf-8-sig")


def question_details(card):
    details = []
    for question, dimension, hint, _ in QUESTION_DETAIL_RE.findall(card):
        details.append((question.strip(), dimension.strip(), hint.strip()))
    if details:
        return details
    return [
        (question.strip(), dimension.strip(), "围绕这道题继续说明你的思路。")
        for question, dimension in question_bank(card)
    ]


def pick_question(details, keyword):
    matched = [item for item in details if keyword in item[1]]
    return random.choice(matched or details)


def follow_question(hint):
    clean = (hint or "围绕这道题继续说明你的思路。").rstrip("。！？!?")
    return f"围绕刚才的回答，{clean}，你能再具体说说吗？"


def build_question_queue(card):
    details = question_details(card)
    base = pick_question(details, "基础技术")
    diagnosis = pick_question(details, "排障")
    return [
        {"维度": "基础技术知识", "问题": base[0], "提示": base[2]},
        {"维度": "基础技术知识", "问题": follow_question(base[2]), "提示": base[2]},
        {"维度": "具体项目经验", "问题": PROJECT_QUESTION, "提示": "说清楚你本人负责的边界和一个具体决策。"},
        {"维度": "具体项目经验", "问题": "你在这个项目里做过哪个具体实现决策？为什么这样选？", "提示": "讲清一个决策及其依据。"},
        {"维度": "具体项目经验", "问题": "有没有一次失败或反例？你当时是怎么处理的？", "提示": "给一个你亲自处理的失败例子。"},
        {"维度": "具体项目经验", "问题": "从这段经历里，你反思出什么可以迁移到下一个项目？", "提示": "说一条能迁移的做法。"},
        {"维度": "模拟排障", "问题": diagnosis[0], "提示": diagnosis[2]},
        {"维度": "模拟排障", "问题": follow_question(diagnosis[2]), "提示": diagnosis[2]},
        {"维度": "候选人反问", "问题": REVERSE_QUESTION, "提示": "可以问流程或岗位，但不要要求承诺。"},
    ]


def new_state(session, role_name, card):
    queue = build_question_queue(card)
    first = queue[0]
    return {
        "id": session,
        "version": 0,
        "role_card_name": role_name,
        "角色": "技术面试官",
        "状态": "进行中",
        "问答": [],
        "候选人反问": [],
        "反馈": None,
        "问题队列": queue,
        "当前索引": 0,
        "当前问题": first["问题"],
        "当前维度": first["维度"],
        "当前提示": first["提示"],
        "已开始": False,
        "messages": [],
    }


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


def fallback_report(turns):
    if not turns:
        return 0, "本次面试还没有有效回答，暂无法生成反馈。建议：补充完整作答后再结束面试。"

    scores = {}
    for dimension in ("基础技术知识", "具体项目经验", "模拟排障"):
        matched = [item for item in turns if item.get("维度") == dimension]
        length_score = 1 if any(len(item.get("回答", "")) >= 40 for item in matched) else 0
        scores[dimension] = min(5, max(1, 2 + len(matched) // 2 + length_score))

    weights = {"基础技术知识": 20, "具体项目经验": 60, "模拟排障": 20}
    score = round(sum(scores[name] * weights[name] for name in weights) * 20 / 100)
    lines = [
        "本次使用本地规则反馈（未配置 DEEPSEEK_API_KEY），配置密钥后可获得模型复盘。",
        "亮点：能够连续作答，并保留可复盘的原话记录。",
        "建议：回答时补充具体场景、本人行动、实现边界和失败反例。",
    ]
    for item in turns[:4]:
        excerpt = item.get("回答", "")[:80]
        lines.append(f"第 {item.get('轮次', 0)} 轮原话：“{excerpt}”")
    return score, "\n".join(lines)


def build_report(state, card, api_key):
    if state.get("状态") == "已完成" and state.get("反馈"):
        stored = state["反馈"]
        return int(stored.get("score", 0)), stored.get("feedback", "")

    turns = state.get("问答", [])
    if not turns:
        score, feedback = 0, "本次面试还没有有效回答，暂无法生成反馈。建议：补充完整作答后再结束面试。"
    elif api_key:
        try:
            report = make_report(card, turns, api_key)
        except RuntimeError as error:
            raise RuntimeError(str(error)) from error
        score = round(float(report.get("总分", 0)) * 20)
        feedback = format_report(report)
    else:
        score, feedback = fallback_report(turns)

    state["状态"] = "已完成"
    state["反馈"] = {"score": score, "feedback": feedback}
    return score, feedback


class InterviewServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, address, folder, card, api_key):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.card = card
        self.api_key = api_key
        self.locks = [Lock() for _ in range(64)]
        super().__init__(address, InterviewHandler)

    def save(self, path, state):
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)


class InterviewHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if self.headers.get_content_type() != "application/json" or not 0 < length <= 65536:
            raise ValueError("需要有效的 JSON 请求。")
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError("需要 JSON 对象。")
        return data

    def state_path(self, session):
        if not SESSION_RE.fullmatch(session):
            raise ValueError("会话编号格式不正确。")
        return self.server.folder / f"{session}.json"

    def load_state(self, session):
        path = self.state_path(session)
        if not path.is_file():
            raise ValueError("面试记录不存在，请重新开始。")
        return json.loads(path.read_text(encoding="utf-8"))

    def state_lock(self, session):
        return self.server.locks[int(session[:2], 16) % len(self.server.locks)]

    def chat_payload(self, state, reply, user_msg=""):
        version = state.get("version", 0)
        return {
            "ai_reply": reply,
            "session_id": state.get("id", ""),
            "current_role": state.get("角色", "技术面试官"),
            "current_round": round_label(state),
            "status": "ongoing" if state.get("状态") == "进行中" else "finished",
            "session_status": "进行中" if state.get("状态") == "进行中" else "已结束",
            "msg_id": f"ai_{state.get('id', 'session')}_{version}",
            "user_msg_id": f"user_{state.get('id', 'session')}_{version}" if user_msg else "",
        }

    def create_interview(self, data):
        role_name = str(data.get("role_card_name") or "技术面试官").strip()
        card = self.server.card
        session = token_hex(24)
        state = new_state(session, role_name, card)
        self.server.save(self.state_path(session), state)
        return 201, {
            "session_id": session,
            "current_role": state["角色"],
            "current_round": round_label(state),
            "status": "ongoing",
            "session_status": "进行中",
        }

    def handle_chat(self, data):
        session = str(data.get("session_id") or "").strip()
        user_msg = data.get("user_msg")
        if not isinstance(user_msg, str) or not user_msg.strip():
            raise ValueError("请输入有效内容。")
        text = user_msg.strip()

        with self.state_lock(session):
            state = self.load_state(session)
            if state.get("状态") != "进行中":
                reply = "本次面试已结束，可以点击“查看反馈”。"
            elif text == "开始面试":
                reply = start_interview(state, self.server.card, self.server.api_key)
            elif text == "继续面试":
                reply = resume_interview(state)
                if not reply:
                    reply = start_interview(state, self.server.card, self.server.api_key)
            elif text == "提示":
                reply = build_hint(state, self.server.card, self.server.api_key)
                append_message(state, "ai", reply)
            else:
                reply = handle_answer(state, self.server.card, self.server.api_key, text)

            state["version"] = state.get("version", 0) + 1
            self.server.save(self.state_path(session), state)
            return 200, self.chat_payload(state, reply, text)

    def handle_finish(self, data):
        session = str(data.get("session_id") or "").strip()
        with self.state_lock(session):
            state = self.load_state(session)
            score, feedback = build_report(state, self.server.card, self.server.api_key)
            state["version"] = state.get("version", 0) + 1
            self.server.save(self.state_path(session), state)
            return 200, {
                "score": score,
                "feedback": feedback,
                "status": "finished",
                "session_status": "已结束",
                "current_role": state.get("角色", "技术面试官"),
                "current_round": "已完成",
            }

    def handle_request(self, data):
        if self.path == "/health" and self.command == "GET":
            return 200, {"ok": True}

        if self.command != "POST" or data is None:
            return 405, {"error": "仅支持 POST 请求。", "msg": "仅支持 POST 请求。"}

        if self.path == "/interviews":
            return self.create_interview(data)
        if self.path == "/chat":
            return self.handle_chat(data)
        if self.path == "/finish":
            return self.handle_finish(data)
        return 404, {"error": "接口不存在。", "msg": "接口不存在。"}

    def dispatch(self):
        try:
            data = self.read_body() if self.command == "POST" else None
            status, result = self.handle_request(data)
        except ValueError as error:
            status, result = 400, {"error": str(error), "msg": str(error)}
        except RuntimeError as error:
            status, result = 502, {"error": str(error), "msg": str(error)}
        except OSError:
            status, result = 500, {"error": "读取或保存面试记录失败，请重试。", "msg": "读取或保存面试记录失败，请重试。"}
        self.send_json(status, result)

    def do_GET(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="微信开发者工具本地面试服务")
    parser.add_argument("--host", default="127.0.0.1", help="开发机监听地址")
    args = parser.parse_args()
    card = TECH_CARD_PATH.read_text(encoding="utf-8-sig")
    with InterviewServer((args.host, 8765), BASE_DIR / "records", card, get_api_key()) as server:
        print(f"面试服务已启动：http://{args.host}:8765，按 Ctrl+C 结束。", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
