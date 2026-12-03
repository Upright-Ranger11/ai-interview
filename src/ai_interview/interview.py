import json
import os
import random
import re
from datetime import datetime
from getpass import getpass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def call_model(messages, api_key):
    payload = {"model": "deepseek-flash", "messages": messages}
    request = Request(
        "https://api.deepseek.com/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=90) as response:
            result = json.load(response)
        content = result["choices"][0]["message"]["content"]
        if isinstance(content, str) and content.strip():
            return content.strip()
    except HTTPError as error:
        raise RuntimeError(f"模型请求失败（HTTP {error.code}），请检查密钥、余额或服务状态。") from error
    except (URLError, TimeoutError, OSError) as error:
        raise RuntimeError("连接模型失败，请检查网络后重试。") from error
    except (KeyError, IndexError, ValueError, TypeError) as error:
        raise RuntimeError("模型返回的数据格式异常。") from error
    raise RuntimeError("模型返回了空内容。")


WEIGHTS = {"基础技术知识": 20, "具体项目经验": 60, "模拟排障": 20}


def generate(card, turns, task, api_key):
    # 把对话作为材料传入，当前任务和角色规则由系统消息指定。
    return call_model([
        {"role": "system", "content": card + "\n\n本轮任务：" + task},
        {"role": "user", "content": json.dumps(turns, ensure_ascii=False)},
    ], api_key)


def question_bank(card):
    questions = re.findall(r"^\d+\. (.+?？)（(?:基础技术|排障)维度）", card, re.MULTILINE)
    if len(questions) != 5:
        raise ValueError("角色卡题库应包含三道基础题、两道排障题，请检查题目及维度标记。")
    return questions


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


ROLE = "面试官 A（C 语言底层开发）"
GREETING = "你好，我是面试官 A。这场 C 语言底层开发初面会聊基础知识、你的项目和排障思路，最后留时间给你提问。"
PROJECT_STAGES = [
    "L1 澄清一个尚不清楚的事实或边界。",
    "L2 深挖一次具体的实现决策及其依据。",
    "若决策仍不清楚，再追问其中一个细节；否则进入 L3，了解一次失败或反例。",
    "围绕一个具体协作事例问候选人本人的行动；独立项目则问一次失败或反例，不预设有队友。",
    "进入 L4，追问从上述经历中获得的一点反思。",
    "按 L4 的停止条件判断反思是否充分；不足时，追问如何把经验迁移到另一个场景。",
    "反思充分就停止；否则针对迁移回答中尚不清楚的一点做最后一次追问。",
]
TECH_STAGES = [
    "按当前题目的追问方向追问，可联系候选人自己的程序。",
    "判断这道题是否还需要第二层追问；已获得足够证据就停止。",
]


def new_interview(card):
    questions = question_bank(card)
    return {
        "角色": ROLE, "状态": "进行中", "问答": [], "候选人反问": [], "反馈": None,
        "阶段": "基础技术知识", "追问数": 0, "当前问题": random.choice(questions[:3]),
    }


def next_question(record, card, api_key):
    stage = record["阶段"]
    depth = record["追问数"]
    is_project = stage == "具体项目经验"
    instructions = PROJECT_STAGES if is_project else TECH_STAGES
    if depth < len(instructions):
        optional = depth >= (5 if is_project else 1)
        task = instructions[depth] + " 紧扣上一答，面向候选人，只输出一个简短的问题。"
        if optional:
            task += " 如果已达到停止条件，只输出「下一题」三个字。"
        question = generate(card, record["问答"], task, api_key)
        if not optional or question.strip("「」。.!！ ") != "下一题":
            record["追问数"] += 1
            return question

    record["追问数"] = 0
    if stage == "基础技术知识":
        record["阶段"] = "具体项目经验"
        return "选一个你亲自写过的程序，你在里面具体负责哪部分？"
    if is_project:
        record["阶段"] = "模拟排障"
        return random.choice(question_bank(card)[3:])
    record["阶段"] = "候选人反问"
    return ""


def answer_turn(record, answer, card, api_key):
    command = answer.strip().rstrip("。！!？?")
    if command == "结束":
        record["状态"] = "提前结束"
        record["当前问题"] = ""
        return "本场练习已提前结束。"
    if command in {"提示", "给个提示", "给我一点提示", "能给个提示吗"}:
        if record["当前问题"]:
            return "可以从你遇到过的具体场景入手，说说你会先观察什么。"
        return "你可以向面试官提问，或输入“没有”查看反馈。"
    if record["阶段"] == "候选人反问":
        if command in {"没有", "没有了", "无"}:
            record["反馈"] = make_report(card, record["问答"], api_key)
            record["状态"] = "已完成"
            return "本场面试已完成，可以查看反馈报告。"
        exchange = {"问题": answer, "回复": None}
        record["候选人反问"].append(exchange)
        exchange["回复"] = generate(card, record["候选人反问"],
                                "现在回答候选人最后的反问。简短回答，不泄题或承诺录用；未知的招聘安排说明未知。", api_key)
        return exchange["回复"]

    turns = record["问答"]
    turns.append({"轮次": len(turns) + 1, "维度": record["阶段"], "问题": record["当前问题"], "回答": answer})
    record["当前问题"] = next_question(record, card, api_key)
    if record["当前问题"]:
        return f"第 {len(turns) + 1} 轮：{record['当前问题']}"
    return "面试题到这里。你有什么想问我的吗？直接输入问题，或输入“没有”查看反馈。"


def main():
    folder = Path(__file__).resolve().parent
    card = (folder / "技术面试官.md").read_text(encoding="utf-8-sig")
    api_key = os.getenv("DEEPSEEK_API_KEY") or getpass("DeepSeek API Key（输入时隐藏）：")
    if not api_key.strip():
        print("需要 API Key 才能生成追问和反馈。")
        return

    record = new_interview(card)
    print(GREETING, "输入“结束”可以提前退出，输入“提示”可以获得一个思考方向。")
    print("第 1 轮：" + record["当前问题"])
    try:
        while record["状态"] == "进行中":
            answer = input("你：").strip()
            if answer:
                print(answer_turn(record, answer, card, api_key))
            else:
                print("请输入回答，或输入“结束”。")
        report = record["反馈"]
        if not report:
            return
        for name, row in report["维度"].items():
            print(f"\n{name}（{row['权重']}%）：{row['得分']}/5")
            print(f"第 {row['证据轮次']} 轮原话：“{row['原话']}”\n判断：{row['判断']}\n建议：{row['建议']}")
        print(f"\n加权总分：{report['总分']:.1f}/5　结论：{report['结论']}")
        if report["一票否决"]:
            veto = report["一票否决"]
            print(f"一票否决：{veto['原因']}（第 {veto['证据轮次']} 轮：“{veto['原话']}”）")
    except (KeyboardInterrupt, EOFError):
        record["状态"] = "提前结束"
        print("\n本场练习已结束。")
    except RuntimeError as error:
        record["状态"] = "模型调用或评分失败"
        print(error)
    finally:
        if record["问答"]:
            path = folder / f"interview_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
            path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
            print("记录已保存到", path)


if __name__ == "__main__":
    main()
