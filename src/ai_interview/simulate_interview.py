"""手动运行一次联合面试。候选人也由模型扮演，只使用下面的虚构经历。"""

import json
from datetime import datetime
from pathlib import Path

if __package__:
    from .interview import MAX_TURNS, answer_turn, generate, get_api_key, new_interview, read_card
else:
    from interview import MAX_TURNS, answer_turn, generate, get_api_key, new_interview, read_card


CANDIDATE = """你是一名正在练习 C 语言岗位面试的大一学生，正在学习指针和动态内存。
你和两名同学合作做了一个命令行音乐播放器。你负责用单链表管理播放列表，
同学分别负责菜单和播放控制。你们最初对序号从 0 还是 1 开始意见不同，
你提议菜单从 1 开始，并和同学用三首歌的样例一起验证。
删除正在播放的节点后曾因继续使用已释放的指针崩溃。你用调试器定位问题，
改为释放前保存后继，删到末尾时回到表头，空表则停止。你测了首尾和单节点。
你想弄懂程序如何管理内存，还没有实习经历，也没调试过真实多线程项目。
用第一人称简短回答当前一题，保持前后连贯，不编造经历或数据。
没学过的内容坦诚说明。只输出回答，不发出提示、反问或结束指令。"""


def main():
    key = get_api_key()
    if not key:
        raise SystemExit("未读取到 DeepSeek API Key。")
    card = read_card("技术面试官")
    record = new_interview(card)
    record["场景"] = "自动模拟面试，候选人经历为虚构"
    path = Path(__file__).with_name(f"interview_sim_{datetime.now():%Y%m%d_%H%M%S_%f}.json")
    print("本场记录将保存到", path, flush=True)
    while record["状态"] == "进行中":
        if record["阶段"] == "候选人反问":
            answer = "没有"
            print("复盘教练正在生成报告…", flush=True)
        else:
            if len(record["问答"]) >= MAX_TURNS:
                raise RuntimeError("超出本版面试轮数，已停止调用。")
            print(record["角色"], record["当前问题"], flush=True)
            context = {"已答": record["问答"][-3:], "当前问题": record["当前问题"]}
            answer = generate(CANDIDATE, context, "以候选人身份回答当前问题，限 120 字。", key)
            print("模拟候选人", answer, flush=True)
        previous = len(record["问答"])
        answer_turn(record, answer, card, key)
        if record["状态"] == "进行中" and len(record["问答"]) == previous:
            raise RuntimeError("模拟回答未被记为有效回答，已停止调用。")
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)

    if not record["反馈"]:
        raise RuntimeError("面试提前结束，已保存现有记录。")
    for note in record["交接纪要"]:
        print("\n", note["来源"], "交接纪要")
        for name, item in note["主题"].items():
            print(name, item["要点"])
            print(f"第 {item['证据轮次']} 轮原话：“{item['原话']}”")
            if item["待确认"]:
                print("待确认", item["待确认"])
    print("\n技术面加权分", record["反馈"]["总分"], "/ 5")
    print(record["反馈"]["结论"])
    print("HR 面", record["反馈"]["HR汇总"]["总分"], "/ 40")
    print(record["反馈"]["总结"])
    print("完整纪要和报告已保存到", path)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as error:
        raise SystemExit(str(error)) from None
