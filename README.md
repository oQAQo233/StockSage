# StockSage · 新闻与股票多维度数据融合

StockSage 用时间对齐的新闻和行情构建知识图谱，生成事件分析、预测和可追溯的证据摘要。

[使用指南](docs/使用指南.md) · [文档索引](docs/README.md) · [开发规范](CONTRIBUTING.md) · [回归基线](docs/regression.md)

## 快速运行

需要 **Python 3.10 或以上**。当前 demo 只用 Python 标准库，**不需要 pip install、不需要 API Key、不访问网络**。

```powershell
python -m stocksage demo
```

若 Windows 提供的是 Python Launcher，可使用 `py -3 -m stocksage demo`。也可以运行带解释器检测的启动脚本：

```powershell
powershell -ExecutionPolicy Bypass -File .\start_demo.ps1
```

在浏览器打开 **http://127.0.0.1:8765**，按 `Ctrl+C` 停止。该地址仅在本机访问。端口被占用时使用 `python -m stocksage demo --port 8766`。

```powershell
# 不启动网页，仅运行分析和导出
python -m stocksage demo --no-server

# 运行 tests/ 和 validation/ 的 Python 离线回归
python -m validation.run_all --result output/regression/python.json

# 导入符合约定的自有 CSV；可参考自动生成的 output/demo_data
python -m stocksage demo --data-dir ./my_data --output-dir ./output/imported
```

[回归基线与离线样本](docs/regression.md)列出了前端检查命令、可选依赖、真实快照和预期跳过项。

默认运行自动生成三只**虚构股票**、每只 110 个工作日的合成行情与新闻。模拟日历未处理法定节假日。每次生成使用固定随机种子，不覆盖用户指定的数据目录。

## 统一命令入口

在源码根目录运行 `python -m stocksage --help`。安装后可直接使用 `stocksage`，各子命令支持 `--help`。

| 命令 | 用途 |
| --- | --- |
| `stocksage demo --no-server` | 生成离线仪表盘报告和 SQLite 数据库 |
| `stocksage experiment --help` | 冻结 CSV 实验、校验版本和离线重放 |
| `stocksage update-news` | [增量更新新闻、发布与回滚](docs/news_updates.md) |
| `stocksage workbench --sources configs/workbench.json` | 启动多数据源研究工作台 |
| `stocksage research demo` | 验证研究任务、恢复和报告生成 |
| `stocksage graph --report output/report.json` | 用 PyVis 生成交互式图谱 |
| `stocksage tushare --help` | 查询市场数据采集和本地库命令 |
| `stocksage collect --help` | 查看固定样本采集和快照重放参数 |
| `stocksage collect-fresh --help` | 查看按配置采集和快照重放参数 |

`stocksage demo` 默认写入当前目录下的 `output/`。原有模块命令、`stocksage-graph`、`stocksage-research`、`stocksage-tushare` 仍可使用。安装后从其他目录启动工作台时，请用 `--sources` 指定自己的清单路径。

## 保存和复现实验

每次运行使用新目录。省略 `--data-dir` 时生成合成数据，使用真实样本时在 `run` 后指定数据目录。

```powershell
python -m stocksage experiment run --output-dir output/experiments/baseline
python -m stocksage experiment verify output/experiments/baseline
python -m stocksage experiment replay output/experiments/baseline --output-dir output/experiments/replay
```

清单记录输入、参数、代码与结果的摘要。重放使用冻结副本和当前代码，结果不同会保留两次输出并返回非零退出码。详见[实验与复现说明](docs/实验说明.md)。

## 安装与构建

以下命令在项目根目录执行，建议使用独立虚拟环境。基础包没有第三方运行依赖。开发时可用 `python -m pip install -e .` 安装，按需要选择 [pyproject.toml](pyproject.toml) 中的可选组。

| 功能 | 安装命令 |
| --- | --- |
| 新闻采集和正文转换 | `python -m pip install ".[news]"` |
| 交互式图谱 | `python -m pip install ".[visualization]"` |
| 两者一起安装 | `python -m pip install ".[news,visualization]"` |
| 开发检查与构建 | `python -m pip install -e ".[dev]"` |
| KGGen 后端 | `python -m pip install ".[kggen]"` |

`requirements-news.txt` 保留旧安装命令，引用新闻和图谱两个组，并安装主包。依赖版本只在 pyproject.toml 中维护。独立子项目 `knowlegde_merge/` 沿用自己的配置。

```powershell
# 构建源码包，再从源码包生成 wheel。首次安装构建工具和隔离构建依赖需要包索引。
python -m pip install build
python -m build

# dist/ 中应只有一个 StockSage wheel。验收过程不下载依赖。
python tools/verify_wheel.py
```

验收脚本核对网页和新闻资源，在临时虚拟环境中安装 wheel，执行 `pip check`，验证统一入口、旧命令、离线仪表盘和本地模拟研究任务。根目录的 `configs/` 用于源码运行。

## 使用本地知识库

按[工作台说明](docs/workbench_sources.md)配置本地知识库、历史报告或自定义 JSON，然后启动服务并访问 http://127.0.0.1:8772/events 。

```powershell
python -m stocksage workbench --sources configs/workbench.json --port 8772
```

真实数据和历史报告需另行准备。`knowlegde_merge/` 由上游独立维护，为项目提供新闻知识库。主项目的离线演示不依赖该目录。
