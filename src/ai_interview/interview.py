import json
import os
import random
import re
from copy import deepcopy
from datetime import datetime
from getpass import getpass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def get_api_key():
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    env_file = Path(__file__).resolve().parents[2] / ".env"
    if not key and env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            name, separator, value = line.partition("=")
            if separator and name.strip() == "DEEPSEEK_API_KEY":
                key = value.strip().strip("\"'").strip()
                break
    return key or getpass("DeepSeek API Key（输入时隐藏）：").strip()


def call_model(messages, api_key):
    payload = {"model": "deepseek-flash", "messages": messages}
    request = Request(
        "https://api.deepseek.com/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    try:
        # 最后一轮排障可能依次生成追问判断、技术纪要和 HR 首问。
        with urlopen(request, timeout=60) as response:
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
HR_STAGES = ("个人行动与协作", "岗位动机")
ROLE = "面试官 A（C 语言底层开发）"
HR = "HR 面试官"
COACH = "复盘教练"
GREETING = "你好，我是技术面试官 A。我们先聊 C 语言基础、项目和排障，再由 HR 了解你的经历和动机。最后你可以反问，复盘教练会给出练习建议。"


def read_card(name):
    text = Path(__file__).with_name(name + ".md").read_text(encoding="utf-8-sig").strip()
    if not text:
        raise RuntimeError(f"{name}角色卡为空。")
    return text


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


def parse_json(raw):
    return json.loads(raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip())


def topic_evidence(chain):
    # 每轮保留一段可核对的原话。长回答保留开头和结尾，分开标记以免拼成虚假引文。
    excerpts = []
    for turn in chain:
        answer = turn["回答"]
        item = {"轮次": turn["轮次"], "原话": answer[:120]}
        if len(answer) > 120:
            item["原话"] = answer[:80]
            item["末尾原话"] = answer[-40:]
            item["已截断"] = True
        excerpts.append(item)
    return excerpts


def build_minutes(turns, speaker, card, api_key):
    # 摘要供下一位面试官选题，逐轮证据供教练复核。
    groups = {}
    for turn in turns:
        if turn.get("角色", ROLE) == speaker:
            groups.setdefault(turn["维度"], []).append(turn)
    task = (
        "本段面试结束。现在只做内部交接，不提问、不评分。按输入的主题原名返回 JSON 对象，"
        "每个主题的值为对象，包含“要点”(80字内概括候选人的实际回答)、“证据轮次”(该主题最有代表性的整数轮次)、"
        "“原话”(逐字复制该轮回答中连续的1至100字)、“待确认”(一处尚缺的事实，已明确则填空字符串)。"
        "合并首答和追问中已经说清的事实，避免把已经回答的内容列为待确认。"
        "项目经验优先记录项目名称、个人职责、已确认的协作情况。禁止推断未提及的经历。"
    )
    raw = generate(card, groups, task, api_key)
    try:
        summary = parse_json(raw)
    except ValueError:
        summary = {}
    topics = {}
    for name, chain in groups.items():
        try:
            item = summary[name]
            number = item["证据轮次"]
            evidence = {turn["轮次"]: turn for turn in chain}[number]
            quote, points, gap = item["原话"], item["要点"], item["待确认"]
            if (type(number) is not int or not isinstance(quote, str) or not quote.strip()
                    or quote not in evidence["回答"] or len(quote) > 100
                    or not isinstance(points, str) or not points.strip() or not isinstance(gap, str)):
                raise ValueError
        except (TypeError, KeyError, ValueError):
            # 模型引用失实时，直接摘取该主题首答，避免把虚构的材料交给下一位。
            evidence = chain[0]
            quote = evidence["回答"][:100]
            points, gap = quote, ""
        topics[name] = {
            "主问题": chain[0]["问题"], "追问轮次": [turn["轮次"] for turn in chain[1:]],
            "要点": points[:160], "待确认": gap[:100], "证据轮次": evidence["轮次"],
            "原话": quote, "时间": evidence.get("时间"), "逐轮证据": topic_evidence(chain),
        }
    return {"来源": speaker, "主题": topics}


def make_report(record, api_key):
    card = read_card("复盘教练")
    by_round = {turn["轮次"]: turn for turn in record["问答"]}
    # 从保存的原文重建，引文不依赖模型生成的摘要，也能复盘旧版单条证据纪要。
    minutes = deepcopy(record["交接纪要"])
    topics = {}
    for note in minutes:
        for name, topic in note["主题"].items():
            chain = [turn for turn in record["问答"]
                     if turn["维度"] == name and turn.get("角色", ROLE) == note["来源"]]
            topic["逐轮证据"] = topic_evidence(chain)
            topics[name] = topic
    task = (
        "根据两份纪要生成一份报告。只返回 JSON 对象，顶层为“维度”和“优先练习”。"
        f"“维度”是对象，必须包含以下五个键：{'、'.join([*WEIGHTS, *HR_STAGES])}。"
        "每项综合本主题全部逐轮证据填写“判断”和“建议”，照抄主证据的整数“证据轮次”。"
        "若判断还依据其他轮，在“补充轮次”数组中列出同主题的其他整数轮次，最多两轮。前三项另填整数“得分”(1—5)。"
        "逐轮证据优先于摘要和待确认项，不得因单条引文没覆盖某事实就说候选人没提到。"
        "“优先练习”填五个维度名称中的一个。引用原话由程序完成。"
    )
    for _ in range(2):
        raw = generate(card, minutes, task, api_key)
        try:
            report = parse_json(raw)
            rows = {}
            total = 0
            for name in (*WEIGHTS, *HR_STAGES):
                row = report["维度"][name]
                number = row["证据轮次"]
                evidence = by_round[number]
                topic = topics[name]
                if (type(number) is not int or number != topic["证据轮次"] or evidence["维度"] != name
                        or not topic["原话"].strip() or topic["原话"] not in evidence["回答"]
                        or evidence.get("角色", ROLE) != (HR if name in HR_STAGES else ROLE)
                        or not all(isinstance(row[k], str) and row[k].strip() for k in ("判断", "建议"))):
                    raise ValueError
                extra = row.get("补充轮次", [])
                available = {item["轮次"]: item for item in topic["逐轮证据"]}
                if (not isinstance(extra, list) or len(extra) > 2
                        or any(type(n) is not int or n not in available for n in extra)):
                    raise ValueError
                rows[name] = {"证据轮次": number, "原话": topic["原话"],
                              "补充证据": [available[n] for n in dict.fromkeys(extra) if n != number],
                              "判断": row["判断"], "建议": row["建议"]}
                if name in WEIGHTS:
                    score = row["得分"]
                    if type(score) is not int or not 1 <= score <= 5:
                        raise ValueError
                    rows[name].update(得分=score, 权重=WEIGHTS[name])
                    total += score * WEIGHTS[name]
            priority = report["优先练习"]
            if priority not in rows:
                raise ValueError
            return {"维度": rows, "总分": total / 100, "结论": "优先练习：" + priority, "一票否决": None}
        except (TypeError, KeyError, ValueError):
            task += " 请核对 JSON 字段、分数和证据轮次，严格使用上述格式。"
    raise RuntimeError("评分格式或证据轮次有误，未生成有效报告。")


PROJECT_STAGES = [
    "L1 澄清一个尚不清楚的事实或边界。",
    "L2 深挖一次具体的实现决策及其依据。",
    "若决策仍不清楚，再追问其中一个细节；否则进入 L3，了解一次失败或反例。",
    "围绕一次实现失败或反例追问如何验证解决方案，避免重复已经问过的内容。",
    "进入 L4，追问从上述经历中获得的一点反思。",
    "按 L4 的停止条件判断反思是否充分；不足时，追问如何把经验迁移到另一个场景。",
    "反思充分就停止；否则针对迁移回答中尚不清楚的一点做最后一次追问。",
]
TECH_STAGES = [
    "按当前题目的追问方向追问，可联系候选人自己的程序。",
    "判断这道题是否还需要第二层追问；已获得足够证据就停止。",
]

# 角色切换和反问由程序控制，模型只能在允许的轮次请求换题。
CLOSING = re.compile(
    r"反问|问完了|(?:聊|谈|问|进行|面试|交流|就|先)到这|(?:面试|提问|问题).{0,8}(?:结束|告一段落|到此)"
    r"|(?:你|您).{0,12}(?:想问|要问|想了解|想咨询|想向我|有问题要)"
    r"|(?:还有|有什么|有其他).{0,8}(?:疑问|想问|想了解|要问|需要了解|问题吗)"
    r"|(?:HR|人事|招聘).{0,10}(?:联系|通知|接手|接下来)|感谢.{0,8}(?:参加|参与|面试)|下一题",
    re.IGNORECASE,
)
FALLBACK_QUESTIONS = {
    "基础技术知识": "能结合你刚才的回答，举一个实际写代码时需要注意的例子吗？",
    "模拟排障": "按你刚才的排查思路，看到什么现象能验证你的第一个猜想？",
    "个人行动与协作": "在刚才这件事里，你怎么确认自己的做法产生了效果？",
    "岗位动机": "能举一次让你更了解这个方向的具体尝试吗？",
}
PROJECT_FALLBACKS = (
    "你刚才提到的工作里，哪部分是你自己完成的？",
    "你当时为什么选择这种实现方式？",
    "这个方案在什么情况下可能出错？",
    "你当时怎样验证自己的判断？",
    "如果重新做一次，你最想调整哪一点？",
)


def ask_question(card, material, task, api_key, fallback):
    task += ("只输出一个以问号结尾的中文问题。区分候选人实际做过的事与假设方案，不把计划当作经历。"
             "不得收尾、邀请反问、预告后续安排或自行切换角色。")
    if fallback is None:
        task += " 如果已达到停止条件，只输出「下一题」三个字。"
    question = generate(card, material, task, api_key).strip()
    if CLOSING.search(question) or not question.endswith(("？", "?")):
        return fallback
    return question


def new_interview(card):
    questions = question_bank(card)
    return {
        "角色": ROLE, "状态": "进行中", "问答": [], "候选人反问": [], "反馈": None,
        "阶段": "基础技术知识", "追问数": 0, "当前问题": random.choice(questions[:3]), "交接纪要": [],
    }


def start_hr(record, card, api_key):
    minutes = build_minutes(record["问答"], ROLE, card, api_key)
    project = minutes["主题"]["具体项目经验"]
    record["交接纪要"] = [minutes]
    record["角色"] = HR
    record["阶段"] = HR_STAGES[0]
    record["追问数"] = 0
    task = (
        "你刚接手技术面。依据项目纪要和待确认事项，承接候选人的具体表述，问一个行为问题。"
        "避免重复已答内容，无项目时改问学习经历。只输出问题，程序会添加开场白。"
    )
    question = ask_question(read_card("HR面试官"), {"项目纪要": project}, task, api_key,
                            "结合刚才聊到的项目或学习经历，你亲自推动过哪件事？")
    record["当前问题"] = question
    return (f"你好，我是 HR 面试官。我们接着技术面第 {project['证据轮次']} 轮的回答聊。\n"
            f"第 {len(record['问答']) + 1} 轮：{question}")


def next_hr_question(record, api_key):
    card = read_card("HR面试官")
    turns = [turn for turn in record["问答"] if turn.get("角色") == HR]
    if record["追问数"] == 0:
        task = f"围绕{record['阶段']}，紧扣上一答中的具体表述，追问一个尚缺的事实、行动或结果。"
        fallback = FALLBACK_QUESTIONS[record["阶段"]]
        record["追问数"] = 1
    elif record["阶段"] == HR_STAGES[0]:
        record["阶段"] = HR_STAGES[1]
        record["追问数"] = 0
        task = "转入岗位动机，结合已有信息了解候选人选择练习 C 语言开发的原因。"
        fallback = "你为什么想练习 C 语言开发？"
    else:
        record["交接纪要"].append(build_minutes(turns, HR, card, api_key))
        record["阶段"] = "候选人反问"
        record["追问数"] = 0
        return ""
    material = {"技术面纪要": record["交接纪要"][0], "HR问答": turns}
    return ask_question(card, material, task, api_key, fallback)


def next_question(record, card, api_key):
    if record["角色"] == HR:
        return next_hr_question(record, api_key)
    stage = record["阶段"]
    depth = record["追问数"]
    is_project = stage == "具体项目经验"
    instructions = PROJECT_STAGES if is_project else TECH_STAGES
    if depth < len(instructions):
        task = f"当前阶段为{stage}。{instructions[depth]}紧扣上一答，协作与动机留给 HR，不预设经历。"
        fallback = None
        if is_project and depth < len(PROJECT_FALLBACKS):
            fallback = PROJECT_FALLBACKS[depth]
        elif not is_project and depth == 0:
            fallback = FALLBACK_QUESTIONS[stage]
        question = ask_question(card, record["问答"], task, api_key, fallback)
        if question:
            record["追问数"] += 1
            return question

    record["追问数"] = 0
    if stage == "基础技术知识":
        record["阶段"] = "具体项目经验"
        return "选一个你亲自写过的程序，你在里面具体负责哪部分？"
    if is_project:
        record["阶段"] = "模拟排障"
        return random.choice(question_bank(card)[3:])
    return ""


def answer_turn(record, answer, card, api_key):
    # 生成下一题或报告失败时保留提交前的状态，重试不会重复计轮。
    pending = deepcopy(record)
    reply = advance(pending, answer, card, api_key)
    record.update(pending)
    return reply


def advance(record, answer, card, api_key):
    command = answer.strip().rstrip("。！!？?")
    if command == "结束":
        record["状态"] = "提前结束"
        record["当前问题"] = ""
        return "本场练习已提前结束。"
    if command in {"提示", "给个提示", "给我一点提示", "能给个提示吗"}:
        if record["当前问题"]:
            if record["角色"] == HR:
                return "想一件真实的小事，说说当时的情境、你做了什么、后来发生了什么。"
            return "可以从你遇到过的具体场景入手，说说你会先观察什么。"
        return "你可以向面试官提问，或输入“没有”查看反馈。"
    if record["阶段"] == "候选人反问":
        if command in {"没有", "没有了", "无"}:
            # 第一版保存的技术面反问仍可继续进入 HR 面。
            if record["角色"] == ROLE:
                return start_hr(record, card, api_key)
            record["反馈"] = make_report(record, api_key)
            record["角色"] = COACH
            record["阶段"] = "综合复盘"
            record["状态"] = "已完成"
            return "我是复盘教练，已整理技术面和 HR 面的反馈。" + record["反馈"]["结论"] + "。"
        exchange = {"角色": record["角色"], "问题": answer, "回复": None}
        record["候选人反问"].append(exchange)
        current_card = read_card("HR面试官") if record["角色"] == HR else card
        exchanges = [item for item in record["候选人反问"] if item.get("角色", ROLE) == record["角色"]]
        exchange["回复"] = generate(current_card, exchanges,
                                "现在回答候选人最后的反问。简短回答，不泄题或承诺录用；未知的招聘安排说明未知。", api_key)
        return exchange["回复"]

    turns = record["问答"]
    speaker = record["角色"]
    turns.append({"轮次": len(turns) + 1, "角色": speaker, "维度": record["阶段"],
                  "问题": record["当前问题"], "回答": answer, "时间": datetime.now().isoformat(timespec="seconds")})
    record["当前问题"] = next_question(record, card, api_key)
    if record["当前问题"]:
        return f"第 {len(turns) + 1} 轮：{record['当前问题']}"
    if speaker == ROLE:
        return start_hr(record, card, api_key)
    return "面试题到这里。你有什么想问我的吗？直接输入问题，或输入“没有”查看反馈。"


def main():
    folder = Path(__file__).resolve().parent
    card = read_card("技术面试官")
    api_key = get_api_key()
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
                try:
                    print(answer_turn(record, answer, card, api_key))
                except (RuntimeError, OSError) as error:
                    print(error, "请重新提交本轮，或输入“结束”。")
            else:
                print("请输入回答，或输入“结束”。")
        report = record["反馈"]
        if not report:
            return
        for name, row in report["维度"].items():
            if "得分" in row:
                print(f"\n{name}（{row['权重']}%）：{row['得分']}/5")
            else:
                print(f"\nHR 面 · {name}")
            print(f"第 {row['证据轮次']} 轮原话：“{row['原话']}”")
            for item in row["补充证据"]:
                print(f"第 {item['轮次']} 轮补充：“{item['原话']}”")
                if item.get("末尾原话"):
                    print(f"该轮末尾：“{item['末尾原话']}”")
            print(f"判断：{row['判断']}\n建议：{row['建议']}")
        print(f"\n技术面加权分：{report['总分']:.1f}/5　{report['结论']}")
    except (KeyboardInterrupt, EOFError):
        record["状态"] = "提前结束"
        print("\n本场练习已结束。")
    finally:
        if record["问答"]:
            path = folder / f"interview_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
            path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
            print("记录已保存到", path)


if __name__ == "__main__":
    main()
