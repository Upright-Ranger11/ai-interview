"""微信开发者工具使用的本地面试服务。"""

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_hex
from threading import Lock

from interview import GREETING, answer_turn, get_api_key, new_interview, read_card


class InterviewServer(ThreadingHTTPServer):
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

    def handle_interview(self, data=None):
        if self.path == "/interviews" and data is not None:
            session = token_hex(24)
            record = new_interview(self.server.card)
            state = {"id": session, "version": 0, "record": record, "messages": [
                {"role": "ai", "speaker": record["角色"], "text": GREETING},
                {"role": "ai", "speaker": record["角色"], "text": "第 1 轮：" + record["当前问题"]},
            ]}
            self.server.save(self.server.folder / f"{session}.json", state)
            return 201, state

        match = re.fullmatch(r"/interviews/([0-9a-f]{48})", self.path)
        if not match:
            return 404, {"error": "面试不存在。"}
        session = match[1]
        path = self.server.folder / f"{session}.json"
        with self.server.locks[int(session[:2], 16) % len(self.server.locks)]:
            if not path.is_file():
                return 404, {"error": "面试记录不存在，请重新开始。"}
            state = json.loads(path.read_text(encoding="utf-8"))
            if data is None:
                return 200, state
            answer, version = data.get("answer"), data.get("version")
            if type(version) is not int or not isinstance(answer, str) or not answer.strip() or len(answer) > 8000:
                raise ValueError("请输入 1 至 8000 字的回答，并提供当前轮次版本。")
            if version != state["version"] or state["record"]["状态"] != "进行中":
                # 包括上次已经成功、客户端却没收到响应的情况。
                return 409, state
            answer = answer.strip()
            reply = answer_turn(state["record"], answer, self.server.card, self.server.api_key)
            state["messages"].extend([
                {"role": "user", "text": answer},
                {"role": "ai", "speaker": state["record"]["角色"], "text": reply},
            ])
            state["version"] += 1
            self.server.save(path, state)
            return 200, state

    def do_GET(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch()

    def dispatch(self):
        try:
            data = self.read_body() if self.command == "POST" else None
            status, result = self.handle_interview(data)
        except ValueError as error:
            status, result = 400, {"error": str(error)}
        except RuntimeError as error:
            status, result = 502, {"error": str(error)}
        except OSError:
            status, result = 500, {"error": "读取或保存面试记录失败，请重试。"}
        self.send_json(status, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="技术面、HR 面与复盘教练本地服务")
    parser.add_argument("--host", default="127.0.0.1", help="开发机监听地址")
    args = parser.parse_args()
    folder = Path(__file__).resolve().parent
    key = get_api_key()
    if not key.strip():
        raise SystemExit("启动服务需要 DeepSeek API Key。")
    card = read_card("技术面试官")
    with InterviewServer((args.host, 8765), folder / "records", card, key.strip()) as server:
        print(f"面试服务已启动：http://{args.host}:8765，按 Ctrl+C 结束。", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
