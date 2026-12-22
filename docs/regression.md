# 离线回归基线

在仓库根目录运行。Python 入口覆盖 `tests/` 和 `validation/`，会在终端列出各项结果和跳过原因。JSON 记录 Python 汇总，前端脚本单独检查退出码。

```powershell
python -m validation.run_all --result output/regression/python.json
if ($LASTEXITCODE) { throw "Python 回归失败" }
node validation/test_chat_markdown.cjs
if ($LASTEXITCODE) { throw "聊天 Markdown 检查失败" }
node validation/test_compare.cjs
if ($LASTEXITCODE) { throw "公司对比检查失败" }
node validation/test_paths.cjs
if ($LASTEXITCODE) { throw "关联路径检查失败" }
```

无需外部服务或 API Key。部分测试在本机回环地址启动临时 HTTP 服务。前端使用 Node.js 内置模块和仓库中的脚本，无需 npm 安装。

## 2026-12-22 基线

基于 `ad57001` 和本次测试改动，Windows、Python 3.12.14、Node.js 24.24.0。修改前本机 Python 213 项全部通过。新增一项合成数据回归，检查同一新闻在实际观测和历史回填两种时间口径下的可见性。

| 环境 | Python 发现 | 通过 | 跳过 | 失败或错误 | 前端脚本通过 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 隔离副本，仅标准库 | 214 | 196 | 18 | 0 | 3 |
| 本机完整离线样本和可选依赖 | 214 | 214 | 0 | 0 | 3 |

其中 `tests/` 有 61 项，`validation/` 有 153 项 Python 测试。对比基线时同时核对发现数、跳过原因和退出码。新增测试后按实际范围更新，避免漏掉整个目录仍显示成功。这里的结果仅覆盖离线软件行为，未验证在线采集、真实模型响应或研究效果。

## 样本与依赖

隔离运行只需复制 `stocksage/`、`configs/`、`tests/`、`validation/` 的版本管理文件到空目录，在其中用 `python -S -m validation.run_all` 禁用第三方包。单独使用 `-S` 仍会读取当前目录下存在的真实样本。

基础测试复用固定种子的 `generate_demo`、临时 SQLite 库、`configs/example_market.json`、`configs/fresh_energy_20261108.json` 和 `stocksage/news_knowledge/assets/` 下的冻结语料及 HTML 样例。保留独立维护的 `knowlegde_merge/` 作为新闻知识库上游，离线回归无需运行上游采集。

| 隔离环境跳过的检查 | 项数 | 运行条件 |
| --- | ---: | --- |
| 真实数据契约、来源及重放 | 8 | 完整的 `data/real_sample/`，含 raw 和 metadata.json |
| 真实新闻快照的两种时间口径 | 1 | 同上，合成样本另行覆盖 |
| 新能源数据与采集重放 | 3 | 两项需要 `data/fresh_energy_20261108/` 和 `data/fresh_energy_20261108_raw/`，一项只需后者 |
| 图谱结构、数据库一致性、HTML | 3 | `output/fresh_energy_20261108/report.json`，一致性检查还需要同目录的 stocksage.sqlite3，HTML 需要 pyvis |
| 本机模拟 LLM HTTP 协议 | 1 | requests |
| HTML 获取、快照重放与内置样例 | 2 | trafilatura 和 requests |

可选依赖使用 `python -m pip install ".[news,visualization]"`。本机验证使用 requests 2.34.2、trafilatura 2.3.1、markitdown 0.1.9、pyvis 0.3.2。无需安装 kg-gen 或 pytest。

真实样本继续保存在本地，按原始字节保留快照。基线使用 `cn-a-liquor-2025-jan-apr-v1-ce9080a6d80a` 和 `fresh-energy-2026-jul-nov-historical_assumption-0805caddabc1`。核对来源及重放方式可参考[真实数据验收](真实数据验收.md)和[新能源数据验收](新数据采集与验收_20261108.md)。重新联网采集可能得到不同数据。

## 持续集成

[GitHub Actions](../.github/workflows/ci.yml) 在推送、Pull Request 和手动触发时运行。独立的 quality 任务在 Ubuntu / Python 3.12 上按[开发规范](../CONTRIBUTING.md)运行 Ruff 和 mypy。两个回归任务检查语法、执行离线回归、构建源码包和 wheel，并在临时环境验证基础包。Node.js 24 单独执行三个前端脚本。构建和安装工具需要联网，测试不需要服务密钥或本机数据库。

- Ubuntu / Python 3.10 验证最低支持版本，不安装可选依赖，最多跳过 18 项。
- Windows / Python 3.12 安装新闻和图谱依赖，额外覆盖两项正文和一项本地 LLM 协议测试，最多跳过 15 项。历史报告渲染测试需要本地样本，CI 另用合成报告运行 `stocksage-graph` 验证 PyVis。

第三阶段新增 3 项命令行检查和 1 项工作台 SQLite 只读快照检查。第四阶段新增 4 项实验归档和重放检查、2 项研究快照检查。新闻更新新增 8 项，覆盖增量关联、改稿、删除、切换、恢复、事件隔离和失败保护。任一回归任务发现少于 232 项、跳过数超限或测试失败都会使 CI 失败。调整测试范围时同步核对工作流和本页。完整真实快照回归仍在有样本的本机运行。
