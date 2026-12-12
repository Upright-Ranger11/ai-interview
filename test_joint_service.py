"""联合面试和新版小程序 HTTP 接口的离线回归测试。"""

import json
import tempfile
import unittest
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from src.ai_interview import interview
from src.ai_interview.server import InterviewServer


def model_reply(card, material, task, api_key):
    if isinstance(material, dict) and "本段面试结束" in task:
        rows = {}
        for name, turns in material.items():
            turn = turns[0]
            rows[name] = {"得分": 4, "证据轮次": turn["轮次"], "原话": turn["回答"],
                          "要点": turn["回答"], "待确认": ""}
        rows["模拟结论"] = "推荐"
        return json.dumps(rows)
    if "根据两份纪要生成一份报告" in task:
        rows = {name: {"证据轮次": topic["证据轮次"], "判断": "回答有实例", "建议": "保留验证过程"}
                for note in material for name, topic in note["主题"].items()}
        return json.dumps({"维度": rows, "首练维度": "稳定性",
                           "保留做法": {"维度": "具体项目经验", "做法": "保留样例验证过程"}})
    return "下一题"


class JointServiceTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.server = self.enterContext(InterviewServer(
            ("127.0.0.1", 0), Path(folder) / "joint", interview.read_card("技术面试官"),
            "test", legacy_folder=Path(folder) / "legacy"))
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.enterContext(patch.object(interview, "generate", side_effect=model_reply))

    def request(self, path, data=None, expected=200):
        url = f"http://127.0.0.1:{self.server.server_port}{path}"
        req = Request(url, data=json.dumps(data).encode() if data is not None else None,
                      headers={"Content-Type": "application/json"})
        try:
            response = urlopen(req, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            body = json.load(response)
            self.assertEqual(response.status, expected, body.get("error"))
            return body

    def test_full_interview_through_miniprogram(self):
        state = self.request("/interviews", {"role_card_name": "技术面试官"}, 201)
        session = state["session_id"]
        def chat(text, version=None, expected=200):
            return self.request("/chat", {"session_id": session, "user_msg": text,
                                         "version": state["version"] if version is None else version}, expected)
        self.assertEqual(chat("开始面试")["version"], 0)
        state = chat("提示")
        self.assertEqual(state["record"]["问答"], [])
        self.assertEqual(chat("继续面试"), state)
        first_version = state["version"]
        for n in range(interview.MAX_TURNS):
            state = chat(f"第{n+1}次练习，我用样例检查了结果。")
            self.assertEqual(state["messages"][-2]["round"], n + 1)
            self.assertNotIn("HR计划", state["record"])
            if n == 0:
                self.assertEqual(chat("重试", first_version, 409), state)
            if state["record"]["阶段"] == "候选人反问":
                break
        self.assertEqual(state["current_role"], interview.HR)
        self.assertEqual(len(state["record"]["交接纪要"]), 2)
        state = chat("没有")
        self.assertEqual(state["current_role"], interview.COACH)
        self.assertEqual(state["status"], "finished")
        self.assertEqual(state["record"]["反馈"]["总分"], 4)
        self.assertEqual(state["record"]["反馈"]["HR汇总"]["满分"], 40)
        report = state["record"]["反馈"]
        practice = report["首要练习"]
        self.assertEqual(report["结论"], "优先练习：" + practice["维度"])
        turn = state["record"]["问答"][practice["轮次"] - 1]
        self.assertEqual(practice["原题"], turn["问题"])
        self.assertIn(turn["问题"], report["总结"])
        self.assertIn(report["值得保留"]["做法"], report["总结"])
        self.assertIn("原话", state["feedback"])
        self.assertEqual(self.request("/interviews/" + session), state)
        self.assertEqual(self.request("/finish", {"session_id": session}), state)

    def test_early_finish_and_saved_legacy_session(self):
        state = self.request("/interviews", {}, 201)
        response = self.request("/finish", {"session_id": state["id"], "version": 0})
        self.assertIsNone(response["score"])
        self.assertEqual(response["record"]["状态"], "提前结束")

        legacy = self.server.legacy_folder
        legacy.mkdir()
        session = "a" * 48
        data = {"id": session, "version": 3, "角色": "技术面试官", "状态": "进行中",
                "已开始": True, "当前问题": "你会如何排查？", "当前维度": "模拟排障", "问答": []}
        self.server.save(legacy / (session + ".json"), data)
        resumed = self.request("/chat", {"session_id": session, "user_msg": "继续面试"})
        self.assertIn(data["当前问题"], resumed["ai_reply"])
        self.assertFalse((self.server.folder / (session + ".json")).exists())

    def test_offline_eight_answers_remain_unscored_after_reopen(self):
        self.server.api_key = ""
        folder = self.server.legacy_folder
        folder.mkdir()
        session = "b" * 48
        path = folder / (session + ".json")
        dimensions = ["基础技术知识"] * 2 + ["具体项目经验"] * 4 + ["模拟排障"] * 2 + ["候选人反问"]
        queue = [{"维度": dim, "问题": f"题目{i}？", "提示": "举例说明"} for i, dim in enumerate(dimensions, 1)]
        self.server.save(path, {"id": session, "问答": [], "状态": "进行中", "已开始": True,
                                "问题队列": queue, "当前问题": queue[0]["问题"], "当前维度": dimensions[0]})
        for _ in range(8):
            self.request("/chat", {"session_id": session, "user_msg": "不知道"})
        for _ in range(2):
            reply = self.request("/finish", {"session_id": session})
            self.assertIsNone(reply["score"])
            self.assertIn("未评分", reply["feedback"])
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual([turn["回答"] for turn in saved["问答"]], ["不知道"] * 8)
        saved["反馈"] = {"score": 72, "feedback": "本次使用本地规则反馈（未配置 DEEPSEEK_API_KEY）"}
        self.server.save(path, saved)
        self.server.api_key = "test"
        self.assertIsNone(self.request("/finish", {"session_id": session})["score"])
