# MarkupSafe · AI 工作规矩

> 一页以内。只写三类：风格、禁忌、验收。用不上的条目已删。

## 这是什么

零运行时依赖的 HTML/XML 转义库（`Markup` / `escape`）。有两套实现：纯 Python 的 `_native.py` 与 C 扩展 `_speedups.c`，性能敏感但语义必须完全一致。

## 首读

动手前先读这三个，不要扫全库：

1. `README.md`（对外语义与边界）
2. `src/markupsafe/__init__.py`（导出的公共契约）
3. `src/markupsafe/_native.py`（纯 Python 实现，C 扩展不可用时走这里）

## 风格

- 代码、注释、提交信息用英文（PR 面向国际贡献者）；和我讨论用中文
- 保持零运行时依赖——这个库的核心卖点就是「没有依赖」
- 公共 API 或行为变更，必须在 `CHANGES.rst` 顶部加一条
- 类型标注要完整：`py.typed` 已发布，类型退化算破坏兼容

## 禁忌

- **不要只改一半**：`_native.py` 与 `_speedups.c` 必须行为一致，改一处就同步另一处，并在 `tests/` 加对应用例
- **不要手改 `uv.lock`**：用 `uv lock` 生成
- **不要抬高 `requires-python` 下限**（当前 `>=3.11`），这是兼容性承诺
- **不要引入运行时依赖**：需要什么先说明理由
- **不要在 `src/` 下新增模块**而不更新 `MANIFEST.in` 与打包配置
- 不要直接改 `main` 并推送，开分支提 PR

## 验收

- 跑 `pytest` 全绿；只跑子集要说明范围（如 `pytest tests/test_escape.py`）
- 改完跑 `pre-commit run --all-files`，格式与 lint 必须过
- 类型相关改动跑 `mypy`
- 什么算完成：`pytest` 全绿 **且** `pre-commit` 通过 **且** `CHANGES.rst` 有对应条目

## 文档

`docs/` 是 Sphinx 文档。改公共行为时同步对应页面，不要只改代码。
