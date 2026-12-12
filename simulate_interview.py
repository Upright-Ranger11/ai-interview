"""从仓库根目录运行联合面试模拟。"""

from src.ai_interview.simulate_interview import main


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as error:
        raise SystemExit(str(error)) from None
