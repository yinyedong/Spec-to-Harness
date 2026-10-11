# P0 进度：抽离与去硬编码

> 计划见对话中已批准的产品化方案。本文件记录 P0 的**实际执行结果**，不是计划复述。

## 已完成

| # | 计划项 | 状态 | 证据 |
|---|---|---|---|
| 1 | 仓库骨架 + `pyproject.toml`（核心 stdlib-only） | ✅ | `pyproject.toml` 的 `dependencies = []` |
| 2 | `taskfamilies/` → `eval/families/`，**只改 import** | ✅ | 全部为相对导入（`from .base import`），**迁移零改动** |
| 3 | 元指令由中文硬编码改为模板文件 | ✅ | `src/specharness/prompts/*.txt`，zh 逐字抽取 + en 手写 |
| 4 | `HarnessSpec` 取代 `DESC`/`IO_SCHEMA`/`SKELETON` | ✅ | `src/specharness/spec.py` |
| 5 | 等价性验证 | ✅ | **5/5 族逐字节复现**原 `labeled_spec()` |

## 关键证据

```
=== spec extraction ===
  OK  graph_bfs        rendered   1802 chars  digest ac5c07f0264c
  OK  graph_parents    rendered   1786 chars  digest c0d9eac2ed38
  OK  agg_counting     rendered   1676 chars  digest fabb185ce0bd
  OK  agg_user         rendered   1697 chars  digest da3d29076863
  OK  agg_timeline     rendered   1695 chars  digest ea534ecb73dc

5/5 families reproduce the prototype byte-for-byte
```

```
16 passed in 0.05s
```

**等价性是构造性证明的**，不是抽查：`tools/extract_specs.py` 从研究代码读出常量 →
构造 spec → 用新代码路径渲染 → 与原 `labeled_spec()` 做**逐字节比较**，并在失败时
打印首个差异字符位置与上下文。测试 `tests/test_spec_equivalence.py` 把它固化为回归门禁。

**顺带验证到的一条事实**：`M4_META == M3_META` 插入附加条款 —— 即论文消融里
"带四条原则"与"不带"两臂的**唯一差异**确实是那四条原则。`tools/dump_prompts.py` 断言了这一点。

## 设计决策与偏离

1. **spec 格式以 JSON 为准**，YAML 为可选依赖（`specharness[yaml]`）。
   偏离原因：核心必须 stdlib-only（成功标准 S7），而 stdlib 无 YAML。
   `HarnessSpec.load()` 遇到 `.yaml` 且无 PyYAML 时**明确报错**并给出替代方案，不静默降级。
2. **`input_skeleton` 存完整 prompt**，1500 字符截断放在渲染时做 —— 与原实现同构且不丢信息。
3. **`format_fingerprint` 不参与 `digest()`** —— 它是运行期护栏提示，不应改变"合成器被告知了什么"。
4. **凭据改为纯环境变量**（`SPECHARNESS_LLM_KEY` / `SPECHARNESS_LLM_BASE`）。
   研究原型会从源码树向上搜索一个密钥文件；该搜索已删除：
   发布的库不该在自身配置之外寻找凭据，而仓库内的密钥文件正是泄密的主要途径。

## 尚未完成（后续阶段）

- **P1**：`Carrier` 协议 + `PromptStateCarrier`（迁 `PromptExecutor`）/ `CodeStateCarrier`（自 `m0_spine.py` 抽 `sandbox.py`）
- **P2**：`select.py` / `runtime.py` / `guard.py`（无标签退化护栏）
- **P3**：`bundle.py` / `to_essence()` / `renderers/dsh.py`（复用 `dsh-meta-harness/adapter/render.js`）
- **P4**：`eval/report.py` 分层指标 + 配对检验 + 论文数字回归锚点
- **P5**：README / `KNOWN-LIMITS.md` / `CITATION.cff` / CLI / 卫生清理

## 待清理（P5 记录）

| 项 | 位置 | 说明 |
|---|---|---|
| `task-set-free` 旧术语 | `eval/families/{__init__,base,harnesses}.py` 的 docstring | 旧项目身份用词，改为 `label-free` / `zero-shot` |
| `.pytest_cache/` | 仓库根 | 需进 `.gitignore` |
| `*.egg-info/` | `src/` | 需进 `.gitignore` |
| 无 `.gitignore` / `LICENSE` / `README.md` / `CITATION.cff` | 仓库根 | P5 |

> 判据说明：`sk-` 模式的 7 处命中经核查**全部是误报**（"ta**sk-**set"、"ta**sk-**family" 的子串），
> 不是密钥。
