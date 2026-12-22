"""Start the workbench from a data source manifest or historical batches."""
import argparse
from pathlib import Path

from .data import load_batches
from .server import serve
from .sources import Sources


def main(argv=None, *, prog=None):
    parser = argparse.ArgumentParser(prog=prog, description="浏览多公司历史研究报告")
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--sources", type=Path, help="可重载的数据源清单")
    parser.add_argument("--port", type=int, default=8772)
    parser.add_argument("--database", type=Path, help="只读加载报告关联任务的图谱关系")
    args = parser.parse_args(argv)
    if args.sources or not args.folder:
        source = Sources(args.sources or Path("configs/workbench.json"))
    else:
        source = load_batches(args.folder, args.database)
    serve(None, port=args.port, workbench=source)


if __name__ == "__main__":
    main()
