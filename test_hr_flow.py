import json
import unittest
from unittest.mock import patch

from src.ai_interview import hr_flow as hr, interview


class SampledQuestionsTest(unittest.TestCase):
    def test_travel_follow_up_with_old_plan(self):
        travel = hr.STABILITY_QUESTIONS[2]
        answer = "短期出差可以，频率要和课程安排协调。"
        for reply in ("你选择这个方向主要考虑了什么？", "说到出差，你为什么选择这个岗位？",
                      "短期出差需要提前几天通知你？"):
            with self.subTest(reply=reply):
                record = {
                    "阶段": hr.STABILITY, "追问数": 2,
                    "HR计划": [[hr.STABILITY, travel], [hr.STABILITY, "你做这个选择时，主要考虑了什么？"]],
                    "问答": [{"角色": interview.HR, "问题": "为什么选择这个岗位？", "回答": "兴趣。"},
                           {"角色": interview.HR, "问题": travel, "回答": answer}],
                }
                with patch.object(interview, "generate", return_value=reply) as model:
                    question = interview.next_hr_question(record, "test")
                self.assertEqual(model.call_args.args[1], {"主问题": travel, "上一答": answer})
                self.assertEqual(question, reply if "提前几天" in reply else hr.SAMPLED[hr.STABILITY][travel].follow_up)

    def test_skipped_conflict_and_unasked_supervisor(self):
        turns = [{"问题": hr.CONFLICT, "轮次": 19, "跳过案例": True},
                 {"问题": hr.COOPERATION, "轮次": 20}, {"问题": hr.RELATIONS[0], "轮次": 22}]
        asked = hr.asked_aspects(hr.TEAM, turns)
        self.assertEqual(asked, {"合作模式": 20, "同事关系": 22})
        for text in ("缺少冲突案例", "补一个与主管或跨角色协作的实例"):
            with self.assertRaises(ValueError):
                hr.check_assessment(hr.TEAM, asked, text)

    def test_overtime_can_be_assessed_when_asked(self):
        asked = hr.asked_aspects(hr.STABILITY, [{"问题": hr.STABILITY_QUESTIONS[1], "轮次": 15}])
        hr.check_assessment(hr.STABILITY, asked, "加班上限未明确", gaps=("临时加班频率",))
        with self.assertRaises(ValueError):
            hr.check_assessment(hr.STABILITY, asked, gaps=("出差接受度",))

    def test_minutes_and_coach_retry_out_of_scope_feedback(self):
        questions = {**dict.fromkeys(interview.WEIGHTS, "技术问题？"),
                     **dict.fromkeys(hr.LIMITS, "其他问题？"),
                     hr.STABILITY: hr.STABILITY_QUESTIONS[0], hr.TEAM: hr.COOPERATION}
        turns = [{"轮次": i, "角色": interview.ROLE if name in interview.WEIGHTS else interview.HR,
                  "维度": name, "问题": question, "回答": "回答示例"}
                 for i, (name, question) in enumerate(questions.items(), 1)]
        turns.append({"轮次": 17, "角色": interview.HR, "维度": hr.STABILITY,
                      "问题": hr.STABILITY_QUESTIONS[2], "回答": "可短期出差。"})
        items = {t["维度"]: {"要点": t["回答"], "证据轮次": t["轮次"], "原话": t["回答"],
                           "得分": 4, "待确认": ""} for t in turns}
        tech = {k: items[k] for k in interview.WEIGHTS}
        good = {k: items[k] for k in hr.LIMITS}
        good["模拟结论"] = "推荐"
        bad = {**good, hr.STABILITY: {**good[hr.STABILITY], "得分": 1, "待确认": "加班与业务高峰期的接受度"}}
        with patch.object(interview, "generate", side_effect=list(map(json.dumps, (tech, bad, good)))):
            notes = [interview.build_minutes(turns, role, "", "test") for role in (interview.ROLE, interview.HR)]
        topic = notes[-1]["主题"][hr.STABILITY]
        self.assertEqual(topic["实际考察"], {"未来规划": 5, "出差": 17})
        self.assertEqual(notes[-1]["评分"][hr.STABILITY], 4)
        topic["待确认"] = "加班接受度未明确"  # 模拟旧纪要
        rows = {k: {"证据轮次": v["证据轮次"], "判断": "有依据", "建议": "保留做法"} for k, v in items.items()}
        bad_rows = {**rows, hr.STABILITY: {**rows[hr.STABILITY], "判断": "加班与业务高峰接受度未表态"}}
        replies = [json.dumps({"维度": data, "首练维度": hr.STABILITY, "保留做法": None}) for data in (bad_rows, rows)]
        with patch.object(interview, "generate", side_effect=replies) as model:
            report = interview.make_report({"问答": turns, "交接纪要": notes}, "test")
        self.assertEqual(report["维度"][hr.STABILITY]["判断"], "有依据")
        self.assertNotIn("待确认", model.call_args.args[1][-1]["主题"][hr.STABILITY])
        self.assertEqual(topic["待确认"], "加班接受度未明确")


    def test_hr_opens_with_unresolved_handoff(self):
        project = {"要点": "本人写了播放列表", "证据轮次": 3, "原话": "我负责播放列表",
                   "待确认": "模块接口如何联调"}
        for reply in ("你负责哪一部分？", "你习惯如何学习？", "你们当时怎么验证接口？"):
            with self.subTest(reply=reply), patch.object(interview, "build_minutes",
                    return_value={"主题": {"具体项目经验": project}}), patch.object(interview, "generate", return_value=reply):
                record = {"问答": []}
                interview.start_hr(record, "", "")
                self.assertIn("接口", record["当前问题"])
                self.assertNotIn("负责哪一部分", record["当前问题"])
        project["待确认"] = ""
        with patch.object(interview, "build_minutes", return_value={"主题": {"具体项目经验": project}}), patch.object(
                interview, "generate", return_value="请做个自我介绍？"):
            record = {"问答": []}
            interview.start_hr(record, "", "")
            self.assertIn("决定", record["当前问题"])
