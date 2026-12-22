"""Portable offline experiments for the CSV analysis pipeline."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess

from .contracts import local_file
from .data import generate_demo
from .domain import digest
from .pipeline import run_pipeline


def _read(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"预期 JSON 对象：{path}")
    return data


def _files(folder: Path) -> dict[str, str]:
    hashes = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"实验目录不允许符号链接：{path}")
        if path.is_file():
            checksum = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    checksum.update(block)
            hashes[path.relative_to(folder).as_posix()] = checksum.hexdigest()
    return hashes


def _environment() -> dict[str, str | None]:
    package = Path(__file__).resolve().parent
    sources = {p.relative_to(package).as_posix(): p.read_text(encoding="utf-8")
               for p in package.rglob("*.py")}
    commit = None
    if (package.parent / ".git").exists() and shutil.which("git"):
        git = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=package.parent,
                             capture_output=True, text=True)
        if git.returncode == 0:
            commit = git.stdout.strip()
    return dict(python=platform.python_version(), git_commit=commit, source_sha256=digest(sources))


def _copy(source: Path, destination: Path, name: str) -> None:
    if not isinstance(name, str) or Path(name).anchor or ".." in Path(name).parts:
        raise ValueError(f"快照必须使用目录内相对路径：{name}")
    target = local_file(destination, name)
    target.parent.mkdir(parents=True, exist_ok=True)
    with local_file(source, name).open("rb") as src, target.open("xb") as dst:
        shutil.copyfileobj(src, dst)


def _freeze(inputs: Path, data_dir: Path | None, snapshot: Path | None) -> None:
    dataset = inputs / "dataset"
    if data_dir is None:
        generate_demo(dataset)
    else:
        names = {"stocks.csv", "prices.csv", "news.csv"}
        if (data_dir / "metadata.json").exists():
            _copy(data_dir, dataset, "metadata.json")
            metadata = _read(dataset / "metadata.json")
            if "contract_version" in metadata:
                if not isinstance(metadata.get("sha256"), dict):
                    raise ValueError("数据契约缺少文件摘要")
                names.update(metadata["sha256"])
        for name in sorted(names):
            _copy(data_dir, dataset, name)
    if snapshot is not None:
        news = inputs / "news"
        news.mkdir()
        shutil.copyfile(snapshot, news / "manifest.json")
        _copy(snapshot.parent, news, _read(news / "manifest.json")["documents_ref"])


def _result_hash(results: Path) -> str:
    report = _read(results / "report.json")
    del report["generated_at"]
    # A moved archive records a different absolute path to the same news snapshot.
    report["knowledge"]["ingestion"].pop("parent_snapshot", None)
    news = json.loads((results / "normalized_news.json").read_text(encoding="utf-8"))
    return digest([report, news])


def verify(folder: Path) -> dict:
    manifest = _read(folder / "experiment.json")
    if manifest.get("version") != 1:
        raise ValueError("不支持的实验清单版本")
    content = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    if digest(content) != manifest["manifest_sha256"] or digest(manifest["config"]) != manifest["config_sha256"]:
        raise ValueError("实验清单摘要不匹配")
    for name in ("inputs", "results"):
        files = _files(local_file(folder, name))
        expected = manifest[name]
        if not isinstance(expected, dict) or not expected:
            raise ValueError(f"缺少实验文件列表：{name}")
        for path in sorted(files.keys() | expected.keys()):
            if path not in files or files[path] != expected.get(path):
                raise ValueError(f"实验文件缺失、新增或内容变化：{name}/{path}")
    if digest(manifest["inputs"]) != manifest["data_version"] or _result_hash(folder / "results") != manifest["result_sha256"]:
        raise ValueError("实验数据或计算结果摘要不匹配")
    return manifest


def run(output: Path, *, data_dir: Path | None = None, snapshot: Path | None = None,
        backend: str = "rule", time_mode: str = "observed", limit: int = 20,
        original: Path | None = None) -> dict:
    if original is not None:
        baseline = verify(original)
        if output.resolve().is_relative_to(original.resolve()):
            raise ValueError("重放目录不能位于原实验内")
        config = baseline["config"]
    else:
        config = dict(knowledge_backend=backend, news_source="snapshot" if snapshot else "dataset")
        if snapshot:
            config.update(news_time_mode=time_mode, news_limit=limit)
    if (not isinstance(config, dict) or set(config) - {"knowledge_backend", "news_source", "news_time_mode", "news_limit"}
            or config.get("knowledge_backend") not in ("rule", "none")
            or config.get("news_source") not in ("dataset", "snapshot")):
        raise ValueError("仅支持离线实验")
    if data_dir is not None and output.resolve().is_relative_to(data_dir.resolve()):
        raise ValueError("实验目录不能位于原始数据内")
    output.mkdir(parents=True, exist_ok=False)
    inputs, results = output / "inputs", output / "results"
    if original is None:
        _freeze(inputs, data_dir, snapshot)
    else:
        shutil.copytree(original / "inputs", inputs)
    files = _files(inputs)
    if original is not None and files != baseline["inputs"]:
        raise ValueError("复制期间原始输入发生变化")
    environment = _environment()
    snapshot_path = inputs / "news/manifest.json" if config["news_source"] == "snapshot" else None
    report = run_pipeline(inputs / "dataset", results, news_snapshot=snapshot_path, **config)
    if files != _files(inputs):
        raise ValueError("分析期间输入发生变化")
    manifest = dict(version=1, created_at=report["generated_at"], dataset_id=report["dataset"].get("dataset_id"),
                    data_version=digest(files), inputs=files, config=config, config_sha256=digest(config),
                    environment=environment, results=_files(results), result_sha256=_result_hash(results))
    if original is not None:
        manifest["replay_of"] = baseline["manifest_sha256"]
        manifest["same_environment"] = environment == baseline["environment"]
        manifest["matched"] = manifest["result_sha256"] == baseline["result_sha256"]
    manifest["manifest_sha256"] = digest(manifest)
    with (output / "experiment.json").open("x", encoding="utf-8") as out:
        json.dump(manifest, out, ensure_ascii=False, indent=2, allow_nan=False)
    if manifest.get("matched") is False:
        raise ValueError("重放计算结果不同，已保留新实验以供比较")
    return manifest


def main(argv: list[str] | None = None, *, prog: str | None = None) -> None:
    parser = argparse.ArgumentParser(prog=prog, description="冻结、校验和重放 CSV 离线实验")
    commands = parser.add_subparsers(dest="action", required=True)
    create = commands.add_parser("run", help="保存新实验，默认使用固定种子的合成数据")
    create.add_argument("--data-dir", type=Path)
    create.add_argument("--knowledge-backend", choices=("rule", "none"), default="rule")
    create.add_argument("--news-snapshot", type=Path, help="已采集的新闻 manifest.json")
    create.add_argument("--news-time-mode", choices=("observed", "historical_assumption"))
    create.add_argument("--news-limit", type=int)
    check = commands.add_parser("verify", help="核对实验清单、输入和产物")
    replay = commands.add_parser("replay", help="用冻结输入重新计算并比较结果")
    for cmd in (check, replay):
        cmd.add_argument("folder", type=Path)
    for cmd in (create, replay):
        cmd.add_argument("--output-dir", type=Path, required=True, help="尚不存在的新目录")
    args = parser.parse_args(argv)
    try:
        if args.action == "verify":
            result = verify(args.folder)
        elif args.action == "replay":
            result = run(args.output_dir, original=args.folder)
        else:
            if not args.news_snapshot and (args.news_time_mode or args.news_limit is not None):
                parser.error("新闻时间口径及数量参数需要 --news-snapshot")
            result = run(args.output_dir, data_dir=args.data_dir, snapshot=args.news_snapshot,
                         backend=args.knowledge_backend, time_mode=args.news_time_mode or "observed",
                         limit=20 if args.news_limit is None else args.news_limit)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, f"实验失败：{error}\n")
    print(json.dumps({k: v for k, v in result.items() if k not in ("inputs", "results")}, indent=2))
