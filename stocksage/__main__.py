"""Unified command line for StockSage."""
import argparse
from importlib import import_module
import sys


COMMANDS = {
    "demo": ("demo", "运行离线分析与仪表盘"),
    "experiment": ("experiment", "冻结、校验和重放离线分析实验"),
    "update-news": ("update_news", "增量关联新闻、查看版本与切换知识库"),
    "workbench": ("workbench.__main__", "启动研究工作台"),
    "research": ("research", "管理研究任务和报告"),
    "graph": ("visualization", "生成交互式图谱"),
    "tushare": ("tushare.__main__", "管理 Tushare 市场数据"),
    "collect": ("collect", "采集或重放固定样本"),
    "collect-fresh": ("collect_fresh", "按配置采集或重放新样本"),
}


def main(argv: list[str] | None = None) -> int | None:
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(prog="stocksage", description="StockSage 新闻与股票研究")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, (_, description) in COMMANDS.items():
        commands.add_parser(name, help=description)
    # 只解析命令名，子命令自行处理 --help、位置参数及嵌套命令。
    command = parser.parse_args(argv[:1]).command
    module = import_module("." + COMMANDS[command][0], package=__package__)
    entry = module.cli if command == "research" else module.main
    return entry(argv[1:], prog=f"{parser.prog} {command}")


if __name__ == "__main__":
    raise SystemExit(main())
