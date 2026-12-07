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

if __package__:
    from . import hr_flow
else:
    import hr_flow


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
LEGACY_HR = ("个人行动与协作", "岗位动机")
ROLE = "面试官 A（C 语言底层开发）"
HR = "HR 面试官"
COACH = "复盘教练"
GREETING = "你好，我是技术面试官 A。我们先聊 C 语言基础、项目和排障，再由 HR 面试官 B 了解你的经历和岗位期望。最后你可以反问，复盘教练会给出练习建议。"
MAX_TURNS = 2 * (1 + 2) + (1 + 7) + 17 + 1  # 技术面上限、HR 常规轮次、无冲突案例替补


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
        if turn.get("维度") in hr_flow.SAMPLED:
            item["问题"] = turn["问题"][:120]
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
        if turn.get("角色", ROLE) == speaker and not turn.get("跳过案例"):
            groups.setdefault(turn["维度"], []).append(turn)
    task = (
        "本段面试结束。现在只做内部交接，不提问。按输入的主题原名返回 JSON 对象，"
        "每个主题的值为对象，包含“要点”(80字内概括候选人的实际回答)、“证据轮次”(该主题最有代表性的整数轮次)、"
        "“原话”(逐字复制该轮回答中连续的1至100字)、“待确认”(一处尚缺的事实，已明确则填空字符串)。"
        "合并首答和追问中已经说清的事实，避免把已经回答的内容列为待确认。"
        "项目经验优先记录项目名称、个人职责、已确认的协作情况。禁止推断未提及的经历。"
    )
    legacy = speaker == HR and set(groups) == set(LEGACY_HR)
    scope = {name: hr_flow.asked_aspects(name, groups[name]) for name in hr_flow.SAMPLED if name in groups}
    if speaker == ROLE:
        task += "按技术卡为三个主题各填一个 1 至 5 的整数“得分”。"
    elif not legacy:
        task += (
            f"实际抽问的考察点和主问题轮次为{json.dumps(scope, ensure_ascii=False)}。"
            "抽问维度只根据这些考察点及对应追问评分。未抽到的方面不得计入扣分、待确认或最低分原因。"
            "候选人没有回答已问的问题时，才指出具体缺口并标明该问题轮次；待确认允许为空。"
            f"五项各填整数“得分”，各项满分为{json.dumps(hr_flow.LIMITS, ensure_ascii=False)}。"
            "常规从1分起，仅明确命中直接判最低分条件时填0分并附文本“最低分原因”，原话须证明该原因。"
            "没遇到冲突不扣分。未提供公司薪资范围和入职期限时，不得推断不匹配。"
            "另在顶层填“模拟结论”，选四档之一。结论仅用于本场练习，不预测真实录用。"
        )
    for attempt in range(2):
        try:
            summary = parse_json(generate(card, groups, task, api_key))
            if legacy:
                break
            if speaker == ROLE:
                for name in WEIGHTS:
                    value = summary[name]["得分"]
                    if type(value) is not int or not 1 <= value <= 5:
                        raise ValueError
            else:
                for name, asked in scope.items():
                    item = summary[name]
                    hr_flow.check_assessment(name, asked, item["要点"],
                                             gaps=(item["待确认"], item.get("最低分原因", "")))
                hr_result = hr_flow.score_hr(summary, summary["模拟结论"])
                for name in hr_result["最低分项"]:
                    item = summary[name]
                    quote = item["原话"]
                    if not (type(item["证据轮次"]) is int and isinstance(quote, str) and quote.strip()
                            and len(quote) <= 100 and any(turn["轮次"] == item["证据轮次"]
                            and quote in turn["回答"] for turn in groups[name])):
                        raise ValueError
            break
        except (TypeError, KeyError, ValueError):
            if attempt:
                raise RuntimeError(f"{speaker} 评分范围、格式或证据有误，请重新提交本轮。") from None
            task += "请按实际抽问范围重新评分，删去未考察项的评价。核对主题名、整数得分、原话及对应轮次，严格返回 JSON。"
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
        if name in scope:
            topics[name]["实际考察"] = scope[name]
    note = {"来源": speaker, "主题": topics}
    if not legacy:
        note["评分"] = {name: summary[name]["得分"] for name in topics}
        if speaker == HR:
            note["HR汇总"] = hr_result
    return note


def parse_review(raw, dimensions):
    report = parse_json(raw)
    rows = report["维度"]
    if isinstance(rows, list):
        # 部分模型把有序的维度对象写成带名称的数组。按名称匹配，避免轮次与分析错位。
        indexed = {}
        for item in rows:
            if not isinstance(item, dict):
                raise ValueError
            name = item.get("名称") or item.get("维度")
            if name in indexed:
                raise ValueError
            indexed[name] = item
        rows = indexed
    if not isinstance(rows, dict) or set(rows) != set(dimensions):
        raise ValueError
    summary = report["总结"]
    if isinstance(summary, dict) and all(isinstance(v, str) for v in summary.values()):
        summary = "\n".join(f"{k}：{v}" for k, v in summary.items() if v.strip())
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError
    return rows, summary.strip()


def make_report(record, api_key):
    card = read_card("复盘教练")
    by_round = {turn["轮次"]: turn for turn in record["问答"]}
    # 从保存的原文重建，引文不依赖模型生成的摘要，也能复盘旧版单条证据纪要。
    minutes = deepcopy(record["交接纪要"])
    topics = {}
    scores = {}
    for note in minutes:
        scores.update(note.get("评分", {}))
        for name, topic in note["主题"].items():
            chain = [turn for turn in record["问答"]
                     if turn["维度"] == name and turn.get("角色", ROLE) == note["来源"] and not turn.get("跳过案例")]
            topic["逐轮证据"] = topic_evidence(chain)
            if name in hr_flow.SAMPLED:
                topic["实际考察"] = hr_flow.asked_aspects(name, chain)
                # 旧纪要的待确认可能来自整张角色卡，复盘时直接依据实际问题与回答。
                topic.pop("待确认", None)
            topics[name] = topic
    hr_result = minutes[-1].get("HR汇总")
    dimensions = [*WEIGHTS, *(hr_flow.LIMITS if hr_result else LEGACY_HR)]
    maxima = {**dict.fromkeys(WEIGHTS, 5), **hr_flow.LIMITS}
    if hr_result:
        dimensions.sort(key=lambda name: scores[name] / maxima[name])
    template = {name: {"证据轮次": topics[name]["证据轮次"], "补充轮次": [], "判断": "", "建议": ""}
                for name in dimensions}
    task = (
        "根据两份纪要生成一份报告。只返回 JSON 对象。“维度”为以维度全名为键的对象，“总结”为单个字符串。"
        "按所给模板顺序补全全部维度，每项分析和建议各限80字。"
        "每项综合本主题全部逐轮证据填写“判断”和“建议”，照抄主证据的整数“证据轮次”。"
        "“判断”字段只写基于原话的原因分析。若还依据其他轮，在“补充轮次”数组中列出同主题的其他整数轮次，最多两轮。"
        "逐轮证据优先于摘要和待确认项，不得因单条引文没覆盖某事实就说候选人没提到。"
        "带“实际考察”的主题只分析列出的考察点。先核对每轮问了什么，再判断是否答到。"
        "未被问及的方面不能作为不足、建议或总结内容。面试官偏题不归责于候选人。"
        "在“总结”中概括一项可继续练习的动作和一项值得保留的做法，引用对应轮次。"
        "只分析本次实际记录，不臆测历史进步。引用原话由程序完成。"
    )
    if not hr_result:
        task += "旧版记录缺少面试官评分，技术三项按原规则补充1至5的整数“得分”，HR两项只作文字分析。"
        for name in WEIGHTS:
            template[name]["得分"] = None
    else:
        task += f"面试官已评分，各项满分{json.dumps(maxima, ensure_ascii=False)}。低分项先讲如何练习，高分项总结可复用做法。"
    task += "严格按此 JSON 模板填写：" + json.dumps({"维度": template, "总结": ""}, ensure_ascii=False)
    for _ in range(2):
        raw = generate(card, minutes, task, api_key)
        try:
            analysis, summary = parse_review(raw, dimensions)
            for name in hr_flow.SAMPLED:
                if name in topics:
                    row = analysis[name]
                    hr_flow.check_assessment(name, topics[name]["实际考察"], row["判断"], row["建议"], summary)
            rows = {}
            total = 0
            for name in dimensions:
                row = analysis[name]
                number = row["证据轮次"]
                evidence = by_round[number]
                topic = topics[name]
                if (type(number) is not int or number != topic["证据轮次"] or evidence["维度"] != name
                        or not topic["原话"].strip() or topic["原话"] not in evidence["回答"]
                        or evidence.get("角色", ROLE) != (ROLE if name in WEIGHTS else HR)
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
                    score = scores[name] if hr_result else row["得分"]
                    if type(score) is not int or not 1 <= score <= 5:
                        raise ValueError
                    rows[name].update(得分=score, 权重=WEIGHTS[name], 满分=5)
                    total += score * WEIGHTS[name]
                elif hr_result:
                    rows[name].update(得分=scores[name], 满分=maxima[name], 权重=hr_flow.WEIGHTS[name])
                    if name == hr_flow.TERMS:
                        rows[name]["建议"] = hr_flow.terms_advice(row["建议"])
            priority = dimensions[0] if hr_result else min(WEIGHTS, key=lambda name: rows[name]["得分"])
            return {"维度": rows, "总分": total / 100, "HR汇总": hr_result, "总结": summary,
                    "结论": "优先练习：" + priority, "一票否决": None}
        except (TypeError, KeyError, ValueError):
            task += " 请仅分析实际提问过的考察点，核对 JSON 字段、分数和证据轮次，严格使用上述格式。"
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
    if (CLOSING.search(question) or not question.endswith(("？", "?"))
            or re.search(r"[?？]", question[:-1])
            or re.search(r"婚姻|结婚|生育|备孕|家庭结构|家庭成员|婚育|保证录用|承诺录用", question)):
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
    record["HR计划"] = hr_flow.new_plan()
    record["阶段"], fallback = record["HR计划"][0]
    record["追问数"] = 0
    task = (
        "你刚接手技术面。根据项目纪要，引导候选人结合已有经历做简短自我介绍。"
        "无项目时改问学习经历。只输出一个问题，程序会添加开场白。"
    )
    question = ask_question(read_card("HR面试官"), {"项目纪要": project}, task, api_key, fallback)
    record["当前问题"] = question
    return (f"你好，我是 HR 面试官 B。我们接着技术面第 {project['证据轮次']} 轮的回答聊。\n"
            f"第 {len(record['问答']) + 1} 轮：{question}")


def next_hr_question(record, api_key):
    card = read_card("HR面试官")
    turns = [turn for turn in record["问答"] if turn.get("角色") == HR]
    plan = record.get("HR计划")
    if plan is None:
        return legacy_hr_question(record, turns, card, api_key)
    if hr_flow.skip_missing_case(plan, turns[-1]["回答"]):
        turns[-1]["跳过案例"] = True
        record["追问数"] = 0
        return plan[0][1]
    plan.pop(0)
    if not plan:
        record["交接纪要"].append(build_minutes(turns, HR, card, api_key))
        record["阶段"] = "候选人反问"
        record["追问数"] = 0
        return ""

    stage, question = plan[0]
    depth = record["追问数"] + 1 if stage == record["阶段"] else 0
    record["阶段"], record["追问数"] = stage, depth
    # 由程序落实抽题、到岗等必问项，模型负责结合上下文核实背景和追问。
    dimension = hr_flow.STAGES[stage]
    if dimension in hr_flow.SAMPLED:
        if depth in (0, 2):
            return question
        # 同一环节会抽两个不同的主问题。追问只看正在回答的这一题，兼容旧计划中的通用提示。
        last = turns[-1]
        aspect = hr_flow.SAMPLED[dimension].get(last["问题"])
        if aspect:
            task = (
                f"本轮只追问“{aspect.name}”，问题中要明确提到这个考察点。"
                f"根据上一答中仍不明确的细节提问，可参考：{aspect.follow_up}"
                "已经答清楚的内容不要重复。不得回到其他主题或询问选岗原因。"
            )
            follow_up = ask_question(card, {"主问题": last["问题"], "上一答": last["回答"]},
                                     task, api_key, aspect.follow_up)
            if not hr_flow.on_topic(aspect, follow_up):
                return aspect.follow_up
            return follow_up
    if stage == "薪资、到岗与反问" or (stage == "文化与价值观" and depth != 1):
        return question
    task = (
        f"当前环节为{stage}，本轮只询问以下内容：{question} 根据技术面纪要和上一答调整措辞，"
        "只核实未说清的细节。未知意向公司时只问岗位，禁止假设雇主、履历、薪资范围和到岗期限。"
    )
    material = {"项目纪要": record["交接纪要"][0]["主题"]["具体项目经验"], "近期HR问答": turns[-3:]}
    return ask_question(card, material, task, api_key, question)


def legacy_hr_question(record, turns, card, api_key):
    """让已进入旧版 HR 流程的在途会话按原题量完成。"""
    if record["追问数"] == 0:
        task = f"围绕{record['阶段']}，紧扣上一答中的具体表述，追问一个尚缺的事实、行动或结果。"
        fallback = FALLBACK_QUESTIONS[record["阶段"]]
        record["追问数"] = 1
    elif record["阶段"] == LEGACY_HR[0]:
        record["阶段"] = LEGACY_HR[1]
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
    stage = record["阶段"]
    dimension = hr_flow.STAGES.get(stage, stage) if speaker == HR else stage
    turns.append({"轮次": len(turns) + 1, "角色": speaker, "环节": stage, "维度": dimension,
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
                print(f"\n{name}（{row['权重']}%）：{row['得分']}/{row['满分']}")
            else:
                print(f"\nHR 面 · {name}")
            print(f"第 {row['证据轮次']} 轮原话：“{row['原话']}”")
            for item in row["补充证据"]:
                print(f"第 {item['轮次']} 轮补充：“{item['原话']}”")
                if item.get("末尾原话"):
                    print(f"该轮末尾：“{item['末尾原话']}”")
            print(f"分析：{row['判断']}\n建议：{row['建议']}")
        print(f"\n技术面加权分：{report['总分']:.1f}/5　{report['结论']}")
        hr = report["HR汇总"]
        if hr:
            print(f"HR 面：{hr['总分']}/40，模拟结论：{hr['模拟结论']}")
            for name, reason in hr["最低分项"].items():
                print(f"最低分项（总分按 60% 计）：{name}，{reason}")
        print(report["总结"])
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
