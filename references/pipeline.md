# 五件套流水线 Runbook

`agent-boundary` 是入口，负责判定该进哪一段；下面五个技能各管一段，产物互相引用。

```
Stage 0  边界体检      agent-boundary（scripts/audit_workspace.py）
   ↓  缺口清单
Stage 1  立规矩        ai-project-docs（L0 一页 AGENTS.md → 按需 docs/）
   ↓  办公室建好
Stage 2  推进 + 交接    context-handoff（HANDOFF.md + 待续接标记）
   ↓  换对话无损续接
Stage 3  重活外包      web-offload（output/<任务>-brief.md）
   ↓  结论回收
Stage 4  多方案并行    worktree-sandbox（.worktrees/<方案名>）
   ↓  合并 / 丢弃
Stage 5  收尾归档      交接 + 清理 + 回写文档
```

不是每次都要跑全流程：一次性小活直接干；长期项目从 Stage 0 或 1 进；已经在推进中的项目从 2/3/4 进。

## Stage 0 · 边界体检

- **入口**：接手任何长期项目；用户说「越用越乱」「不知道从哪下手」。
- **动作**：

```bash
python ~/.workbuddy/skills/agent-boundary/scripts/audit_workspace.py <项目路径>
```

- **看什么**：规矩文件有无、交接文件有无、项目技能目录有无、是否 git 仓库、工作区是否脏、worktree 是否堆积。
- **出口**：一句判定 + 缺口清单。缺规矩文件 → 进 Stage 1；只是脏/堆沙盒 → 直接就地清理；什么都不缺 → 直接干。

## Stage 1 · 立规矩（办公室）

- **入口**：新项目启动、已有项目接入、Stage 0 报「缺少规矩文件」。
- **用技能**：`ai-project-docs`。
- **产出**（默认只做 L0，别越级）：

```
L0（默认）  AGENTS.md                       # 一页：风格 / 禁忌 / 验收
L1（跨天）  + docs/PROJECT_CONTEXT.md、docs/TASKS.md
L2（长期）  + docs/DECISIONS.md、docs/CHANGELOG.md、docs/changelog/YYYY-MM-DD.md
              + 按类型的专属文档（PROJECT_STRUCTURE / MODULES / LITERATURE / METHOD / REQUIREMENTS / SOURCES）
```

- **出口标准**：新开一个对话只说「按项目规矩来」，它能自己找到 `AGENTS.md` 并复述出禁忌与验收标准。做不到就是没建好——文件路径不对，或写得太抽象。不确定的信息标 `Unknown`，不臆测。
- **纪律**：先文档、后代码。文档没被确认前不改业务代码。一页装得下就别建目录。
- **与 Stage 2 的接口**：`AGENTS.md` 的首读清单里必须写明「会话开始先读 `HANDOFF.md`（若存在）」。

## Stage 2 · 推进与交接（工单）

- **入口信号**（出现任意两条）：同一件事解释第 3 遍、输出与前文自相矛盾、重复提出已被否掉的方案、出现上下文压缩提示、连续两次以上返工。
- **用技能**：`context-handoff`。
- **动作**：核对（读文件/git 实际状态）→ 提炼 9 节模板 → 归档旧版到 `.workbuddy/handoff/HANDOFF_<日期>.md` → 覆盖写 `HANDOFF.md` → 在 `.workbuddy/memory/MEMORY.md` 写 `⏳ 待续接：<日期> <任务摘要> → 见 HANDOFF.md`。
- **续接**：新对话第一句「继续」，该技能会读 `HANDOFF.md`、3–5 句复述状态、确认后再动手。
- **出口标准**：新会话读完 `HANDOFF.md` 后，复述的目标、进展、卡点、下一步与实际情况一致，不需要追问。
- **纪律**：交接过程中绝不顺手改代码或修 bug；文档必须自足，禁止「如上所述」这类指代。

## Stage 3 · 重活外包

- **入口**：三个条件同时满足——独立子任务、结论可压缩、不依赖本地执行。
- **用技能**：`web-offload`。
- **产出**：`assets/offload-brief.md` 填好的外包单 → 回填 `output/<任务名>-brief.md`。
- **出口标准**：抽查至少 1 条出处能在原材料中定位；未决疑问带回主对话，不自动补全。
- **纪律**：只回收「结论 + 证据表 + 未决疑问」三段，不整段粘贴对方对话。

## Stage 4 · 多方案并行

- **入口**：≥2 个方案要同时改同一项目，且 `git status` 干净。
- **用技能**：`worktree-sandbox`。
- **动作**：

```bash
python ~/.workbuddy/skills/worktree-sandbox/scripts/wt.py create <方案名>
python ~/.workbuddy/skills/worktree-sandbox/scripts/wt.py diff <方案名>
python ~/.workbuddy/skills/worktree-sandbox/scripts/wt.py merge <方案名>
python ~/.workbuddy/skills/worktree-sandbox/scripts/wt.py remove <方案名>
```

- **出口标准**：`wt.py list` 只剩主工作副本；胜出方案已合并且验收通过；落选方案的分支已删（需要时仍可从 git 历史复活）。
- **纪律**：一个 worktree 只放一个方案；合并前先在沙盒内 rebase 主干。

## Stage 5 · 收尾归档

1. 合并或丢弃方案 → 清理 `.worktrees/` → `git worktree prune`。
2. 回写文档：`docs/TASKS.md` 勾掉完成项、`docs/DECISIONS.md` 追加本次关键取舍。
3. 做一次交接（Stage 2），把「下一步」留给下一个会话。

## 产物流向表

| 产物 | 谁写 | 谁读 | 位置 |
|---|---|---|---|
| `AGENTS.md` | ai-project-docs | 每个新会话首读 | `<repo>/AGENTS.md` |
| `docs/*.md` | ai-project-docs | 需要结构/模块/决策时 | `<repo>/docs/` |
| `HANDOFF.md` | context-handoff | 新会话续接 | `<repo>/HANDOFF.md` |
| `HANDOFF_<日期>.md` | context-handoff | 回溯历史交接 | `<repo>/.workbuddy/handoff/` |
| `MEMORY.md` 待续接标记 | context-handoff | 新会话发现待续接 | `<repo>/.workbuddy/memory/` |
| `<任务>-brief.md` | web-offload | 主对话引用结论 | `<repo>/output/` |
| `.worktrees/<方案>` | worktree-sandbox | 对应方案的对话 | `<repo>/.worktrees/` |

## 三条衔接纪律

1. **各管一段，不越权**：交接时不改代码，外包时不本地执行，合并时不在冲突修复里夹带业务改动。
2. **路径可寻址**：所有引用写绝对路径或相对仓库根的路径，禁止「上面那个文件」这类只在当前对话成立的指代。
3. **每段留一行状态**：Stage 结束在 `HANDOFF.md` 或当日 memory 里留一行「做了什么 / 产出在哪 / 下一步」，下一个会话不用重新考古。

## 一次真实走法（长期项目，第 3 天）

```
Day 3 开场：读 AGENTS.md → 读 HANDOFF.md（昨天交接）→ 直接接着干
中途：来了个「调研三家竞品」的活 → Stage 3 外包，拿回对比表落 output/竞品-brief.md
推进到一半：上下文开始漂 → Stage 2 交接 → 开新对话说「继续」
同一需求想试两版设计 → Stage 4 开两个沙盒，各自改
收工：合并 A 版、丢弃 B 版、清沙盒 → 回写 TASKS/DECISIONS → 再做一次交接
```

整条链路里，主对话从头到尾没读过竞品原文、没碰过两个沙盒的全量代码，也没在超长上下文里硬撑。
