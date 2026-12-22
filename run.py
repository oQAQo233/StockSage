"""保留从源码启动离线演示的默认输出目录。"""
from pathlib import Path

from stocksage.demo import main as run_demo


def main():
    run_demo(default_output=Path(__file__).parent / "output")


if __name__ == "__main__":
    main()
