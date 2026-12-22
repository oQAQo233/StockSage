"""Install a built wheel offline and exercise it outside the source tree."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import venv
from zipfile import ZipFile


def verify(wheel):
    root = Path(__file__).resolve().parents[1]
    with ZipFile(wheel) as package:
        for folder in ("stocksage/web", "stocksage/news_knowledge/assets"):
            for path in (root / folder).rglob("*"):
                if path.is_file() and package.read(path.relative_to(root).as_posix()) != path.read_bytes():
                    raise ValueError(f"Packaged resource differs from source: {path}")

    with tempfile.TemporaryDirectory() as tmp:
        env = Path(tmp) / "venv"
        venv.create(env, with_pip=True)
        scripts = env / ("Scripts" if os.name == "nt" else "bin")

        def run(command, *args):
            executable = scripts / (command + ".exe" if os.name == "nt" else command)
            subprocess.run([executable, *args], cwd=tmp, check=True,
                           env={**os.environ, "PYTHONPATH": "", "PYTHONNOUSERSITE": "1"})

        run("python", "-m", "pip", "install", "--no-index", wheel.resolve())
        run("python", "-m", "pip", "check")
        run("stocksage", "workbench", "--help")
        run("stocksage", "update-news", "--help")
        run("stocksage", "demo", "--no-server", "--output-dir", "dashboard")
        run("stocksage", "experiment", "run", "--data-dir", "dashboard/demo_data", "--output-dir", "baseline")
        run("stocksage", "experiment", "replay", "baseline", "--output-dir", "replay")
        run("stocksage-graph", "--help")
        run("stocksage-tushare", "--help")
        run("stocksage-research", "demo", "--output", "demo")
        result = json.loads((Path(tmp) / "demo/acceptance.json").read_text(encoding="utf-8"))
        if result["status"] != "passed":
            raise RuntimeError(result)


if __name__ == "__main__":
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("dist")
    wheels = list(directory.glob("stocksage-*.whl"))
    if len(wheels) != 1:
        raise SystemExit(f"Expected one StockSage wheel in {directory}, found {len(wheels)}")
    verify(wheels[0])
