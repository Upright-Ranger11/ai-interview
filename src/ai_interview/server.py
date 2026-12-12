"""微信小程序和命令行共用的联合面试 HTTP 服务。"""

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_hex
from threading import Lock

if __package__:
    from . import interview as joint, legacy_technical as legacy
else:
    import interview as joint
    import legacy_technical as legacy

BASE_DIR = Path(__file__).resolve().parent
SESSION_RE = re.compile(r"[0-9a-f]{48}")


def joint_payload(state):
    record = state["record"]
    report = record["反馈"]
    # 对旧联合报告只在读取时补齐练习卡，原始记录保持可复查。
    if report and "首要练习" not in report and record.get("交接纪要"):
        rows = report.get("维度", {})
        graded = {name: row["得分"] / row.get("满分", 5) for name, row in rows.items() if "得分" in row}
        if graded:
            priority = min(graded, key=graded.get)
            turns = {turn["轮次"]: turn for turn in record["问答"]}
            # 旧版没有让教练单列亮点，只复用已存的高分维度判断并标明来源。
            best = max(graded, key=graded.get)
            strength = {"维度": best, "做法": rows[best]["判断"]} if graded[best] >= 0.8 else None
            try:
                focus = joint.coach_focus(rows, turns, priority, strength)
            except (KeyError, TypeError, ValueError):
                pass
            else:
                report = {**report, **focus, "旧报告回顾": True}
                record = {**record, "反馈": report}
    ongoing = record["状态"] == "进行中"
    current_round = f"第 {len(record['问答']) + 1} 轮" if record["当前问题"] else record["阶段"]
    info = {
        **state, "record": record, "session_id": state["id"], "current_role": record["角色"],
        "current_round": current_round if ongoing else record["状态"],
        "status": "ongoing" if ongoing else "finished", "session_status": record["状态"],
        "ai_reply": state["messages"][-1]["text"],
    }
    if not ongoing:
        lines = ["本场提前结束，已保存已有问答。"]
        if report:
            lines = [report["结论"], report.get("总结", "")]
            hr = report.get("HR汇总")
            if hr:
                lines.append(f"HR 面 {hr['总分']} / {hr['满分']} · {hr['模拟结论']}")
                lines.extend(f"{name}：{reason}" for name, reason in hr["最低分项"].items())
            for name, row in report["维度"].items():
                grade = f" {row['得分']}/{row.get('满分', 5)}" if "得分" in row else ""
                lines.extend([f"{name}{grade} · 第 {row['证据轮次']} 轮原话：“{row['原话']}”",
                              f"分析：{row['判断']}", f"建议：{row['建议']}"])
                for item in row.get("补充证据", []):
                    lines.append(f"第 {item['轮次']} 轮补充：“{item['原话']}” " + item.get("末尾原话", ""))
        info.update(score=round(report["总分"] * 20) if report else None, feedback="\n".join(lines))
    return info


class InterviewServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, address, folder, card, api_key, legacy_folder=None):
        self.legacy_folder = legacy_folder if legacy_folder is not None else BASE_DIR.parents[1] / "records"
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
        # 会话地址包含读取记录的凭据。
        pass

    def send_json(self, status, data):
        if "record" in data:
            # 客户端只接收当前问题，内部评分到复盘时才随报告展示。
            record = data["record"].copy()
            record.pop("HR计划", None)
            record["交接纪要"] = [
                {"来源": note["来源"], "主题": note["主题"]} for note in record.get("交接纪要", [])
            ]
            data = {**data, "record": record}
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

    def create_session(self):
        session = token_hex(24)
        record = joint.new_interview(self.server.card)
        state = {"id": session, "version": 0, "record": record, "messages": [
            {"role": "ai", "speaker": record["角色"], "text": joint.GREETING},
            {"role": "ai", "speaker": record["角色"], "text": "第 1 轮：" + record["当前问题"]},
        ]}
        self.server.save(self.server.folder / f"{session}.json", state)
        return 201, joint_payload(state)

    def joint_session(self, session, data):
        path = self.server.folder / f"{session}.json"
        with self.session_lock(session):
            if not path.is_file():
                return 404, {"error": "面试记录不存在，请重新开始。"}
            state = json.loads(path.read_text(encoding="utf-8"))
            if data is None:
                return 200, joint_payload(state)
            record = state["record"]
            if self.path in ("/chat", "/finish"):
                answer = data.get("user_msg")
                if answer in ("开始面试", "继续面试") or record["状态"] != "进行中":
                    return 200, joint_payload(state)
                if self.path == "/finish":
                    complete = record["阶段"] == "候选人反问" and record["角色"] == joint.HR
                    answer = "没有" if complete else "结束"
                data = {"version": data.get("version", state["version"]), "answer": answer}
            answer, version = data.get("answer"), data.get("version")
            if type(version) is not int or not isinstance(answer, str) or not answer.strip() or len(answer) > 8000:
                raise ValueError("请输入 1 至 8000 字的回答，并提供当前轮次版本。")
            if version != state["version"] or state["record"]["状态"] != "进行中":
                # 包括上次已经成功、客户端却没收到响应的情况。
                return 409, joint_payload(state)
            answer = answer.strip()
            answered = len(state["record"]["问答"])
            previous_stage = state["record"]["阶段"]
            reply = joint.answer_turn(state["record"], answer, self.server.card, self.server.api_key)
            record = state["record"]
            label = f"第 {len(record['问答']) + 1} 轮" if record["当前问题"] else record["阶段"]
            if record["状态"] != "进行中":
                label = record["状态"]
            state["messages"].extend([
                {"role": "user", "text": answer, "label": previous_stage if previous_stage == "候选人反问" else f"第 {answered + 1} 轮",
                 "round": answered + 1 if len(state["record"]["问答"]) > answered else None},
                {"role": "ai", "speaker": state["record"]["角色"], "text": reply, "label": label},
            ])
            state["version"] += 1
            self.server.save(path, state)
            return 200, joint_payload(state)

    def legacy_path(self, session):
        return self.server.legacy_folder / f"{session}.json"

    def load_state(self, session):
        path = self.legacy_path(session)
        if not path.is_file():
            raise ValueError("面试记录不存在，请重新开始。")
        return json.loads(path.read_text(encoding="utf-8"))

    def session_lock(self, session):
        return self.server.locks[int(session[:2], 16) % len(self.server.locks)]

    def chat_payload(self, state, reply, user_msg=""):
        version = state.get("version", 0)
        return {
            "ai_reply": reply,
            "session_id": state.get("id", ""),
            "current_role": state.get("角色", "技术面试官"),
            "current_round": legacy.round_label(state),
            "status": "ongoing" if state.get("状态") == "进行中" else "finished",
            "session_status": "进行中" if state.get("状态") == "进行中" else "已结束",
            "msg_id": f"ai_{state.get('id', 'session')}_{version}",
            "user_msg_id": f"user_{state.get('id', 'session')}_{version}" if user_msg else "",
        }

    def handle_chat(self, data):
        session = str(data.get("session_id") or "").strip()
        user_msg = data.get("user_msg")
        if not isinstance(user_msg, str) or not user_msg.strip():
            raise ValueError("请输入有效内容。")
        text = user_msg.strip()

        with self.session_lock(session):
            state = self.load_state(session)
            if state.get("状态") != "进行中":
                reply = "本次面试已结束，可以点击“查看反馈”。"
            elif text == "开始面试":
                reply = legacy.start_interview(state, self.server.card, self.server.api_key)
            elif text == "继续面试":
                reply = legacy.resume_interview(state)
                if not reply:
                    reply = legacy.start_interview(state, self.server.card, self.server.api_key)
            elif text == "提示":
                reply = legacy.build_hint(state, self.server.card, self.server.api_key)
                legacy.append_message(state, "ai", reply)
            else:
                reply = legacy.handle_answer(state, self.server.card, self.server.api_key, text)

            state["version"] = state.get("version", 0) + 1
            self.server.save(self.legacy_path(session), state)
            return 200, self.chat_payload(state, reply, text)

    def handle_finish(self, data):
        session = str(data.get("session_id") or "").strip()
        with self.session_lock(session):
            state = self.load_state(session)
            score, feedback = legacy.build_report(state, self.server.card, self.server.api_key)
            state["version"] = state.get("version", 0) + 1
            self.server.save(self.legacy_path(session), state)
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
        if self.path == "/interviews" and data is not None:
            return self.create_session()
        match = re.fullmatch(r"/interviews/([0-9a-f]{48})", self.path)
        if match:
            return self.joint_session(match[1], data)
        if data is None or self.path not in {"/chat", "/finish"}:
            return 404, {"error": "接口不存在。"}
        session = data.get("session_id")
        if not isinstance(session, str) or not SESSION_RE.fullmatch(session):
            raise ValueError("会话编号格式不正确。")
        path = self.server.folder / f"{session}.json"
        if not path.is_file():
            if not self.legacy_path(session).is_file():
                return 404, {"error": "面试记录不存在，请重新开始。"}
            return self.handle_chat(data) if self.path == "/chat" else self.handle_finish(data)

        return self.joint_session(session, data)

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


def main():
    parser = argparse.ArgumentParser(description="微信开发者工具本地面试服务")
    parser.add_argument("--host", default="127.0.0.1", help="开发机监听地址")
    args = parser.parse_args()
    card = joint.read_card("技术面试官")
    key = joint.get_api_key()
    if not key:
        raise SystemExit("启动联合面试需要 DeepSeek API Key。")
    with InterviewServer((args.host, 8765), BASE_DIR / "records", card, key) as server:
        print(f"面试服务已启动：http://{args.host}:8765，按 Ctrl+C 结束。", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
