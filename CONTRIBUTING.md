# StockSage 开发规范

[项目首页](README.md) · [架构与接口](docs/架构与接口.md) · [文档索引](docs/README.md)

## 开发环境

在源码根目录用 Python 3.12 创建独立环境，与 CI 的质量检查任务一致。主包支持 Python 3.10 及以上版本。

```sh
python -m venv .venv
# PowerShell
.venv/Scripts/Activate.ps1
# Linux 或 macOS 改用 source .venv/bin/activate
python -m pip install -e ".[dev]"
python -m ruff check
python -m mypy
```

工具版本、范围和规则统一维护在 [pyproject.toml](pyproject.toml)。处理新闻和图谱时可改装 `.[dev,news,visualization]`。基础演示保持标准库可运行，新增可选依赖放在对应功能组，避免在基础入口加载。

## 代码与类型

- Ruff 检查主包、脚本、测试和验证代码中的导入、未定义名称、语句错误、可变默认值和默认参数调用。遵循所在模块的风格，避免整库重排。导入直接指向实现模块，删除旧入口时同步迁移调用者。
- mypy 按 Python 3.10 检查主包和工具脚本，包含未标注函数的函数体。领域契约、Tushare 模型、预测、实验和统一入口要求完整函数签名。其余模块优先标注改动的公共接口，逐步收紧。
- 为固定字段复用现有数据类或 TypedDict，在 CSV、JSON、SQLite 和外部服务边界核对空值、单位和来源。缺少可选库的类型信息时只针对相应导入配置例外。
- 命令路由集中在 `stocksage/__main__.py`。工作台请求处理负责参数与响应，读取数据沿用数据访问模块，计算逻辑留在分析或研究模块。修改公共行为时检查旧入口和已有报告的兼容性。
- `knowlegde_merge/` 是独立维护的新闻知识库上游。主项目通过其产物对接，检查与格式化范围限于主项目。

## 验证变更

为修复补充能重现问题的离线用例。使用合成或冻结输入，避免依赖实时服务。先运行相关测试，再从仓库根目录执行完整检查。

```sh
python -m validation.run_all --result output/regression/python.json
node validation/test_chat_markdown.cjs
node validation/test_compare.cjs
node validation/test_paths.cjs
```

前端 CI 使用 Node.js 24。按[回归基线](docs/regression.md)核对发现数和跳过原因，测试范围变化时同步更新[工作流](.github/workflows/ci.yml)和基线。涉及打包、资源、依赖或命令入口时，按[安装与构建](README.md#安装与构建)验证 wheel。

## 数据、文档与提交

- 维护[统一数据契约](docs/统一数据契约.md)中的时间口径和来源信息。按[实验说明](docs/实验说明.md)保存输入版本、运行参数与结果，重放写入新目录。密钥、本地数据库和实验输出留在本机。
- 用户操作写入[使用指南](docs/使用指南.md)，接口和研究假设更新对应专题。新增专题加入[文档索引](docs/README.md)。历史验收保留当时的样本、环境和结论。
- 每次提交聚焦一个目的，连同相关测试和文档一起审查。提交前查看暂存差异，沿用 `feat: ...`、`fix: ...` 等简短标题。变更说明列出行为影响、验证结果及未覆盖的环境。
