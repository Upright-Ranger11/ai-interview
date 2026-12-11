"""HR 正式卡的提问顺序、计分维度和分值。"""

import random
import re
from typing import NamedTuple


MATCH = "动机与岗位匹配"
STABILITY = "稳定性"
TEAM = "沟通协作与人际关系"
CULTURE = "文化与价值观契合"
TERMS = "薪资与到岗"
LIMITS = {MATCH: 10, STABILITY: 10, TEAM: 10, CULTURE: 5, TERMS: 5}
WEIGHTS = {MATCH: 25, STABILITY: 25, TEAM: 25, CULTURE: 15, TERMS: 10}
STAGES = {
    "开场与自我介绍": MATCH,
    "履历与背景核实": MATCH,
    "动机": MATCH,
    "稳定性": STABILITY,
    "协作与冲突案例": TEAM,
    "文化与价值观": CULTURE,
    "薪资、到岗与反问": TERMS,
}
STABILITY_QUESTIONS = (
    "未来两三年，你希望在这个方向上取得什么进展？",
    "如果项目临时需要加班，你能接受怎样的安排？",
    "如果工作需要出差，你能接受怎样的频率？",
    "遇到业务高峰期，你会怎样安排自己的工作节奏？",
)
CONFLICT = "你有过和别人意见不一致、需要一起解决分歧的经历吗？"
COOPERATION = "你更习惯哪种合作方式？"
RELATIONS = ("你通常怎样和新同事建立工作默契？", "如果你和负责人对任务的理解不同，你会怎样沟通？")


class Aspect(NamedTuple):
    name: str
    keywords: str
    follow_up: str
    assessment_pattern: str = ""


# 固定主问题也能识别旧记录。只从实际发出的主问题确定范围，不从候选人的回答猜测。
SAMPLED = {
    STABILITY: {
        STABILITY_QUESTIONS[0]: Aspect("未来规划", r"规划|计划|目标|未来|两三年|进展|阶段性",
                                       "你打算用什么具体成果检查这段时间的目标是否达成？",
                                       r"规划|职业目标|发展目标|未来.{0,5}(?:年|计划|发展)|两三年"),
        STABILITY_QUESTIONS[1]: Aspect("加班", r"加班|延长工时|额外工时",
                                       "如果需要临时加班，你希望提前多久沟通安排？"),
        STABILITY_QUESTIONS[2]: Aspect("出差", r"出差|差旅|外派",
                                       "安排一次短期出差前，你需要先确认哪些条件？"),
        STABILITY_QUESTIONS[3]: Aspect("业务高峰期", r"高峰|旺季|忙季|业务繁忙",
                                       "业务高峰期多个任务同时到来时，你会怎样排优先级？"),
    },
    TEAM: {
        CONFLICT: Aspect("冲突处理", r"冲突|分歧|争执|矛盾|意见不一|达成一致",
                         "在这次分歧中，你做了什么来推动双方达成一致？"),
        COOPERATION: Aspect("合作模式", r"合作|协作|分工|配合",
                            "你怎样判断这种合作方式对团队有效？",
                            r"(?:合作|协作|配合|分工)(?:方式|模式|偏好|习惯)"),
        RELATIONS[0]: Aspect("同事关系", r"同事|同级|同伴",
                             "你会怎样确认和新同事对任务的理解一致？"),
        RELATIONS[1]: Aspect("上下级关系", r"上下级|上级|下属|主管|领导|负责人",
                             "沟通后你怎么和负责人确认双方达成了共识？"),
    },
}


def asked_aspects(dimension, turns):
    questions = SAMPLED.get(dimension, {})
    return {questions[t["问题"]].name: t["轮次"] for t in turns
            if t["问题"] in questions and not t.get("跳过案例")}


def on_topic(aspect, question):
    # 即使前半句复述了“出差”，也不能在后半句改问选岗动机。
    return bool(re.search(aspect.keywords, question) and not re.search(
        r"选岗|求职动机|岗位动机|(?:为什么|为何|什么原因|什么吸引).{0,14}(?:岗位|职位|应聘|方向)"
        r"|(?:选择|应聘|投递).{0,12}(?:岗位|职位|方向).{0,8}(?:原因|考虑|动机)", question))


def check_assessment(dimension, asked, *texts, gaps=()):
    """抽题维度里，未抽到的方向不能成为缺口、练习要求或扣分理由。"""
    if not asked:
        return
    for aspect in SAMPLED[dimension].values():
        if aspect.name in asked:
            continue
        pattern = aspect.assessment_pattern or aspect.keywords
        # 待确认和最低分原因本身就表示缺口，有时只有“加班接受度”这样的短语。
        if any(re.search(pattern, gap) for gap in gaps):
            raise ValueError(f"{dimension}未考察{aspect.name}")
        for text in texts:
            if not isinstance(text, str):
                raise ValueError
            for clause in re.split(r"[。！？；\n]", text):
                if (re.search(pattern, clause)
                        and re.search(r"未(?!来)|缺|没有|没说|没提|无法|不够|不清|不明|不足|待确认|"
                                      r"补充|补上|补一|补个|需补|建议|练习|扣分|不接受", clause)):
                    raise ValueError(f"{dimension}未考察{aspect.name}")


NO_CONFLICT = re.compile(
    r"^(?:我|暂时|目前|还|确实|好像|应该|印象中|之前|自己|一直|都|从来|并|其实|基本|真的|\s)*"
    r"(?:没(?:有)?(?:过|遇到过|碰到过|经历过|发生过)?(?:[，。！,!\s]|$)|无[。！!\s]*$)"
    r"|(?:没|从未|不曾|想不出|想不起)[^，。！？]{0,12}(?:冲突|分歧|矛盾|案例|争执|意见不合|这种经历|这样的经历)"
)


def new_plan():
    # 每个问题由环节、主问题或追问方向组成。抽题只在接棒时执行一次，重进沿用原计划。
    plan = [
        ("开场与自我介绍", "能结合刚才的项目，简单介绍一下你自己吗？"),
        ("履历与背景核实", "在刚才提到的经历中，你具体承担了哪些职责？"),
        ("履历与背景核实", "你能举一件能体现这些职责的具体小事吗？"),
        ("动机", "结合刚才的经历，你为什么选择这个 C 语言开发岗位？"),
    ]
    for question in random.sample(STABILITY_QUESTIONS, 2):
        plan.extend([("稳定性", question), ("稳定性", SAMPLED[STABILITY][question].follow_up)])
    # 先问冲突或合作，保证至少覆盖其中之一。没有冲突案例时留出一个替补问题。
    first = random.choice((CONFLICT, COOPERATION))
    choices = list(RELATIONS)
    if first == CONFLICT:
        choices.append(COOPERATION)
    for question in (first, random.choice(choices)):
        plan.extend([("协作与冲突案例", question), ("协作与冲突案例", SAMPLED[TEAM][question].follow_up)])
    plan.extend([
        ("文化与价值观", "你喜欢怎样的团队氛围？"),
        ("文化与价值观", "这样的氛围对你有什么具体帮助？"),
        ("文化与价值观", "你更希望主管以什么方式给你反馈？"),
        ("薪资、到岗与反问", "对这个岗位，你的期望薪资范围是多少？"),
        ("薪资、到岗与反问", "你最早什么时候可以到岗？"),
    ])
    return plan


def skip_missing_case(plan, answer):
    if plan[0][1] != CONFLICT or not NO_CONFLICT.search(answer.strip()):
        return False
    if plan[2][1] == COOPERATION:
        plan[2] = ("协作与冲突案例", random.choice(RELATIONS))
        plan[3] = ("协作与冲突案例", SAMPLED[TEAM][plan[2][1]].follow_up)
    plan[0] = ("协作与冲突案例", COOPERATION)
    plan[1] = ("协作与冲突案例", SAMPLED[TEAM][COOPERATION].follow_up)
    return True


def score_hr(scores, conclusion):
    if conclusion not in ("强烈推荐", "推荐", "待定", "不推荐"):
        raise ValueError("HR 模拟结论无效")
    minimums = {}
    total = 0
    for name, maximum in LIMITS.items():
        row = scores[name]
        value = row["得分"]
        if type(value) is not int or not 0 <= value <= maximum:
            raise ValueError("HR 分数越界")
        if value == 0:
            reason = row.get("最低分原因")
            if name == MATCH or not isinstance(reason, str) or not reason.strip():
                raise ValueError("最低分必须符合角色卡并说明原因")
            minimums[name] = reason.strip()
        total += value
    return {
        "原始分": total, "满分": sum(LIMITS.values()), "最低分项": minimums,
        "总分": round(total * 0.6, 1) if minimums else total, "模拟结论": conclusion,
    }


def terms_advice(advice):
    # 角色卡把到岗日期视作既定条件，避免模型替候选人承诺到岗前的安排。
    if re.search(
        r"远程|提前.{0,10}(?:上班|到岗|入职|工作|参与|自学|熟悉|适应)|"
        r"(?:到岗|入职)前.{0,10}(?:可以|先|准备|学习|参与|熟悉)|"
        r"(?:调整|更改|改变|协调|推迟|适应).{0,6}(?:到岗|入职|日程)|"
        r"(?:到岗|入职).{0,5}(?:太晚|过晚|提前|挪到|改为)", advice,
    ):
        return "复述时分开说明薪资期望的依据和本人能确定的最早到岗时间，保留真实的时间限制。"
    return advice
