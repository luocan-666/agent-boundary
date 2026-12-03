#!/usr/bin/env python3
"""Agent 工作边界体检：只读扫描一个项目，给出分数、四层状态与「最该修的一处」。

用法:
    python audit_workspace.py [项目路径]          # 默认当前目录
    python audit_workspace.py [项目路径] --json   # 机器可读，供 agent 组织报告

设计约束:
    - 只读，不创建/修改/删除任何文件。
    - 零依赖，纯标准库，不联网。
    - 脚本只能判定「文件层」（70 分）；「行为层」（30 分）靠四问补，见 SKILL.md。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

# 只要能表达「给 agent 读的规矩」，都算数；README 单独降权，因为它通常不是写给 agent 的
STRICT_RULE_FILES = ["AGENTS.md", "AGENT.md", "CLAUDE.md", ".cursorrules", ".windsurfrules"]
LOOSE_RULE_FILES = ["README.md", "CONTRIBUTING.md"]
HANDOFF_FILES = ["HANDOFF.md", "handoff.md", ".workbuddy/HANDOFF.md"]
SKILL_DIRS = [".workbuddy/skills", "skills", ".claude/skills"]
OUTPUT_DIRS = ["output", "docs", "assets", "deliverables"]

FILE_LAYER_MAX = 70
BEHAVIOR_LAYER_MAX = 30


def run_git(root: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", *args],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if out.returncode != 0:
            return None
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def top_level_entries(root: Path) -> list[str]:
    try:
        return sorted(p.name for p in root.iterdir() if not p.name.startswith(".git"))
    except OSError:
        return []


CODE_EXT = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".kt", ".rb",
    ".php", ".c", ".cpp", ".h", ".hpp", ".cs", ".swift", ".sh", ".sql", ".vue",
}
DOC_EXT = {".md", ".txt", ".pdf", ".docx", ".doc", ".tex", ".bib", ".pptx"}
MEDIA_EXT = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".psd", ".ai",
    ".mp4", ".mov", ".avi", ".wav", ".mp3", ".m4a", ".raw",
}
TYPE_LABEL = {
    "empty": "空项目",
    "code": "研发型",
    "docs": "文稿型",
    "research": "研究型（论文）",
    "tender": "文档型（标书）",
    "media": "素材型",
    "mixed": "混合型",
}


def dir_stats(
    root: Path, limit_files: int = 4000, name_cap: int = 2000
) -> tuple[int, int, dict[str, int], list[str]]:
    """返回 (文件数, 总字节数, 按类型计数, 名字样本)，超大目录提前截断以免卡住。

    名字样本用于判定文档子类型（论文 / 标书）。目录名带尾斜杠，文件名带扩展名，
    都转小写——只用来做关键词匹配，不读内容。
    """
    files = 0
    size = 0
    counts = {"code": 0, "docs": 0, "media": 0, "other": 0}
    names: list[str] = []
    for base, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if d not in {".git", "node_modules", ".venv", "__pycache__", ".worktrees", "dist", "build"}
        ]
        if len(names) < name_cap:
            names.extend(d.lower() + "/" for d in dirnames[: name_cap - len(names)])
        for name in filenames:
            files += 1
            ext = os.path.splitext(name)[1].lower()
            if ext in CODE_EXT:
                counts["code"] += 1
            elif ext in DOC_EXT:
                counts["docs"] += 1
            elif ext in MEDIA_EXT:
                counts["media"] += 1
            else:
                counts["other"] += 1
            if len(names) < name_cap:
                names.append(name.lower())
            try:
                size += os.path.getsize(os.path.join(base, name))
            except OSError:
                pass
            if files >= limit_files:
                return files, size, counts, names
    return files, size, counts, names


# 论文与标书是两种完全不同的活：前者讲引用与可复现，后者讲条款响应与不得虚构。
# 只说「文档型」会把标书用户推给论文话术，这是实测发现的话术缺陷。
RESEARCH_HINTS = {
    "论文", "开题", "综述", "投稿", "文献", "参考文献", "研究", "实验", "摘要",
    "manuscript", "thesis", "dissertation", "literature", "bibliography", "abstract",
}
TENDER_HINTS = {
    "招标", "投标", "标书", "评分", "询价", "采购", "响应", "应答", "资质",
    "业绩", "标段", "答疑", "保证金", "开标", "澄清", "中标",
    "tender", "bidding", "rfp", "rfq", "prequalification",
}


def detect_doc_subtype(names: list[str]) -> tuple[str, dict[str, int]]:
    """在「文档类」项目里细分研究型 / 文档型（标书），分不出来就退回通用文稿型。

    只看文件名与目录名。宁可退回 doc，也不要用错话术——错话术比不说话更伤口。
    """
    research_hits: set[str] = set()
    tender_hits: set[str] = set()
    tex = bib = 0
    for n in names:
        if n.endswith(".tex"):
            tex += 1
        elif n.endswith(".bib"):
            bib += 1
        for h in RESEARCH_HINTS:
            if h in n:
                research_hits.add(h)
        for h in TENDER_HINTS:
            if h in n:
                tender_hits.add(h)

    # .tex/.bib 是论文的强信号：标书不会用 LaTeX 写，也不用 BibTeX 管文献
    research = len(research_hits) + (3 if tex else 0) + (2 if bib else 0)
    tender = len(tender_hits)
    # 至少两个独立信号才算认定，单个关键词容易误判（比如一个叫「研究」的目录）
    if research >= 2 and research > tender:
        subtype = "research"
    elif tender >= 2 and tender > research:
        subtype = "tender"
    else:
        subtype = "doc"
    return subtype, {"research": len(research_hits), "tender": len(tender_hits), "tex": tex, "bib": bib}


MANIFESTS = ["package.json", "pyproject.toml", "go.mod", "Cargo.toml", "pom.xml", "requirements.txt"]


def detect_type(counts: dict[str, int], files: int, root: Path | None = None) -> str:
    """粗分类型：只看扩展名分布 + 构建清单，够用即可——精确判定交给 ai-project-docs。

    分母只算「能分类的文件」，否则几百个数据文件会把代码项目稀释成「混合型」。
    """
    if files == 0:
        return "empty"
    if root is not None and any((root / m).exists() for m in MANIFESTS):
        return "code"
    if root is not None and any((root / d).is_dir() for d in ("src", "tests", "test", "lib")):
        return "code"
    denom = counts["code"] + counts["docs"] + counts["media"]
    if denom == 0:
        return "mixed"
    # 代码是强信号：文档库里几乎不会出现源码
    if counts["code"] >= 3 and counts["code"] / denom >= 0.3:
        return "code"
    top = max(("code", "docs", "media"), key=lambda k: counts[k])
    if counts[top] / denom < 0.35:
        return "mixed"
    return top


def band(score: int, max_score: int) -> str:
    if max_score <= 0:
        return "na"
    ratio = score / max_score
    if ratio >= 0.8:
        return "green"
    if ratio >= 0.5:
        return "yellow"
    return "red"


def audit(root: Path) -> dict:
    strict_rules = [f for f in STRICT_RULE_FILES if (root / f).exists()]
    loose_rules = [f for f in LOOSE_RULE_FILES if (root / f).exists()]
    handoffs = sorted({f for f in HANDOFF_FILES if (root / f).exists()})
    # Windows 大小写不敏感，HANDOFF.md 与 handoff.md 会同时命中，去重保一个
    seen_case: set[str] = set()
    handoffs = [f for f in handoffs if not (f.lower() in seen_case or seen_case.add(f.lower()))]
    skill_dirs = [d for d in SKILL_DIRS if (root / d).is_dir()]
    output_dirs = [d for d in OUTPUT_DIRS if (root / d).is_dir()]

    is_repo = (root / ".git").exists()
    branch = run_git(root, "rev-parse", "--abbrev-ref", "HEAD") if is_repo else None
    dirty = None
    worktrees: list[str] = []
    if is_repo:
        status = run_git(root, "status", "--porcelain")
        dirty = bool(status) if status is not None else None
        wt = run_git(root, "worktree", "list", "--porcelain")
        if wt:
            worktrees = [line.split(" ", 1)[1] for line in wt.splitlines() if line.startswith("worktree ")]

    files, size, type_counts, names = dir_stats(root)
    ptype = detect_type(type_counts, files, root)
    # 文档类再细分一次：论文和标书要的是两套完全不同的话术
    doc_subtype, doc_signals = ("doc", {"research": 0, "tender": 0, "tex": 0, "bib": 0})
    if ptype == "docs":
        doc_subtype, doc_signals = detect_doc_subtype(names)
        if doc_subtype in {"research", "tender"}:
            ptype = doc_subtype
    # 规模不够就不打分：5 个文件以下，除非已经有规矩文件、已经是 git 仓库、
    # 或者已经有 3 个以上源码文件——这三种说明这摊活是真的开了，只是还小。
    # 只有一个 README 的 2 文件目录不算：这时候催人建 AGENTS.md，就是在教人为
    # 一次性任务建结构，和技能自己的主张打架。
    unstarted = (
        files < 5
        and not strict_rules
        and not is_repo
        and not (ptype == "code" and files >= 3)
    )
    scored = not unstarted

    findings: list[dict] = []

    def add(level: str, weight: int, issue: str, action: str, skill: str) -> None:
        findings.append(
            {"level": level, "weight": weight, "issue": issue, "action": action, "skill": skill}
        )

    rule_action = {
        "code": "建一份 AGENTS.md：风格 / 禁忌 / 验收，一页以内就够",
        "mixed": "建一份 AGENTS.md：风格 / 禁忌 / 验收，一页以内就够",
        "research": "建一份 AGENTS.md：写作口径 / 禁用表述 / 引用与出处规则（引用格式、文献可追溯、数据版本）",
        "tender": "建一份 AGENTS.md：条款响应口径 / 不得虚构的素材（资质、业绩）/ 递交前检查（格式、签章、截止时间）",
        "docs": "建一份 AGENTS.md：写作口径 / 禁用表述 / 交付标准（格式、字数、交付时间）",
        "media": "建一份 AGENTS.md：命名规范 / 尺寸与格式 / 交付清单",
    }.get(ptype, "建一份 AGENTS.md：风格 / 禁忌 / 验收，一页以内就够")

    # ---------- 项目层 ----------
    if not scored:
        project_score = 0
        project_note = "还没有实质内容，先别建规矩"
    elif strict_rules:
        project_score = 25
        project_note = f"已有 {'、'.join(strict_rules)}"
    elif loose_rules:
        project_score = 8
        project_note = f"只有 {'、'.join(loose_rules)}，通常不是写给 agent 读的"
        add("high", 90, "缺少给 agent 读的规矩文件，每次新对话都得口头复述要求",
            rule_action, "ai-project-docs")
    else:
        project_score = 0
        project_note = "没有任何规矩文件"
        add("high", 100, "没有任何给 agent 读的规矩文件，新对话进来是毛坯房",
            rule_action, "ai-project-docs")

    # ---------- 对话层（文件视角）----------
    if handoffs:
        conversation_score = 15
        conversation_note = f"已有 {'、'.join(handoffs)}"
    elif files <= 60:
        conversation_score = 12
        conversation_note = "体量还小，暂时不需要交接文件"
    else:
        conversation_score = 0
        conversation_note = "项目已够大，但没有交接文件"
        add("medium", 70, f"项目已有 {files} 个文件却从没落过 HANDOFF.md，长对话一断就接不上",
            "下次收尾时写一份 HANDOFF.md：已完成 / 已定规矩 / 关键文件 / 卡点 / 下一步",
            "context-handoff")

    # ---------- 沙盒层 ----------
    if is_repo and not dirty:
        sandbox_score = 15
        sandbox_note = f"git 就绪（{branch or '分支未知'}），工作区干净"
    elif is_repo and dirty:
        sandbox_score = 8
        sandbox_note = f"git 就绪（{branch or '分支未知'}），但工作区有未提交改动"
        add("high", 60, "工作区有未提交改动，此时交接或开 worktree 都会带上脏状态",
            "先 commit 或 stash，再谈隔离", "worktree-sandbox")
    elif is_repo:
        sandbox_score = 12
        sandbox_note = "是 git 仓库，状态未取到"
    else:
        sandbox_score = 0
        sandbox_note = "不是 git 仓库，改坏了没法回退"
        if scored:
            # 「方案试错」「并行」是研发语言；写标书的人真正怕的是改到第九稿分不清改了什么
            sandbox_issue = {
                "research": "改稿没有版本历史，写完的段落被覆盖就找不回来",
                "tender": "改稿没有版本历史，标书改到第九稿时谁也说不清改了哪",
                "docs": "改稿没有版本历史，改坏了回不去",
            }.get(ptype, "不是 git 仓库，方案试错没有退路，也无法并行")
            sandbox_action = {
                "research": "git init 并提交首版；或用「日期_版本」另存，每稿可回溯",
                "tender": "git init 并提交首版，响应稿按版本留痕；或每稿另存「日期_版本」",
                "docs": "git init 并提交首版；或用「日期_版本」另存，每稿可回溯",
            }.get(ptype, "git init 并做首次提交；之后要多方案并行再用 worktree")
            add("medium", 50, sandbox_issue, sandbox_action, "worktree-sandbox")

    # ---------- 结构层 ----------
    structure_action = {
        "media": "把素材按批次或用途分目录，根目录只留入口文件与说明",
        "tender": "把招标原件、响应稿、资质业绩分开：tender/ drafts/ sources/",
        "research": "把稿件、文献、数据、导出物分开：drafts/ refs/ data/ output/",
        "docs": "把稿件、素材、导出物分开：drafts/ sources/ output/",
    }.get(ptype, "建 output/ 按日期或版本收纳产出，素材放 assets/")

    if output_dirs:
        structure_score = 15
        structure_note = f"产出已归位（{'、'.join(output_dirs)}）"
    elif files <= 20:
        structure_score = 12
        structure_note = "体量尚小，不用急着分层"
    else:
        structure_score = 3
        structure_note = "产出物散在根目录"
        add("low", 30, "文件全堆在根目录，每次得靠猜哪个是要用的", structure_action, "ai-project-docs")

    # ---------- 其他 ----------
    # 技能目录只对写代码的项目有意义，对素材库/文稿库提这个是纯噪音
    if not skill_dirs and files > 120 and ptype in {"code", "mixed"}:
        add("low", 25, "没有项目级技能目录，同一个流程每次都得重新讲一遍",
            "把出现第 2 次的固定流程写成 .workbuddy/skills/<name>/SKILL.md", "ai-project-docs")
    if len(worktrees) > 4:
        add("medium", 25, f"存在 {len(worktrees)} 个 worktree，容易忘记清理、越攒越乱",
            "git worktree list 逐个确认，已合并的 git worktree remove 掉", "worktree-sandbox")
    if files >= 4000:
        add("low", 15, f"文件数已达 {files}（统计已截断），整仓库扫描会很烧上下文",
            "在 AGENTS.md 写明只读哪些目录，或给 agent 指定检索范围", "ai-project-docs")
    if not scored:
        add("low", 5, f"只有 {files} 个文件，还谈不上工作边界",
            "先干活；等这摊活跨天了再回来跑一次，别为一次性任务建结构", "ai-project-docs")

    project_max, conversation_max, sandbox_max, structure_max = 25, 15, 15, 15
    file_score = project_score + conversation_score + sandbox_score + structure_score

    layers = [
        {
            "key": "project",
            "name": "项目层",
            "question": "规矩写下来了吗",
            "score": project_score,
            "max": project_max,
            "band": band(project_score, project_max),
            "note": project_note,
        },
        {
            "key": "conversation",
            "name": "对话层",
            "question": "断了还能接上吗",
            "score": conversation_score,
            "max": conversation_max,
            "band": band(conversation_score, conversation_max),
            "note": conversation_note,
        },
        {
            "key": "sandbox",
            "name": "沙盒层",
            "question": "试错有没有退路",
            "score": sandbox_score,
            "max": sandbox_max,
            "band": band(sandbox_score, sandbox_max),
            "note": sandbox_note,
        },
        {
            "key": "structure",
            "name": "结构层",
            "question": "产出归位了吗",
            "score": structure_score,
            "max": structure_max,
            "band": band(structure_score, structure_max),
            "note": structure_note,
        },
    ]

    top_fix = max(findings, key=lambda f: f["weight"]) if findings else None

    return {
        "root": str(root),
        "entries": top_level_entries(root)[:40],
        "rule_files": strict_rules + loose_rules,
        "handoff_files": handoffs,
        "skill_dirs": skill_dirs,
        "output_dirs": output_dirs,
        "is_git_repo": is_repo,
        "branch": branch,
        "dirty": dirty,
        "worktrees": worktrees,
        "file_count": files,
        "size_mb": round(size / 1048576, 1),
        "project_type": ptype,
        "project_type_label": TYPE_LABEL.get(ptype, ptype),
        "doc_subtype": doc_subtype,
        "doc_signals": doc_signals,
        "type_counts": type_counts,
        "scored": scored,
        "layers": layers,
        "file_score": file_score if scored else None,
        "file_max": FILE_LAYER_MAX,
        "behavior_max": BEHAVIOR_LAYER_MAX,
        "findings": findings,
        "top_fix": top_fix,
    }


def score_bar(score: int, max_score: int) -> str:
    if max_score <= 0:
        return "----"
    cells = 10
    filled = max(0, min(cells, round(score / max_score * cells)))
    return "█" * filled + "░" * (cells - filled)


def render(report: dict) -> str:
    tc = report["type_counts"]
    lines = [
        f"项目：{report['root']}",
        f"类型：{report['project_type_label']}｜代码 {tc['code']} · 文稿 {tc['docs']} · 素材 {tc['media']}",
        f"规模：{report['file_count']} 个文件 / {report['size_mb']} MB"
        + (f" / git {report['branch']}" if report["branch"] else " / 非 git"),
    ]

    if not report["scored"]:
        lines += [
            "",
            f"体量太小（{report['file_count']} 个文件），暂不打分。",
            "这个阶段建规矩、建目录，只会变成空目录里的摆设——先干活。",
            "等这摊活跨天了（要交接、要复用、要回归），再回来跑一次。",
        ]
        if report["findings"] and "先干活" not in (report["top_fix"] or {}).get("action", ""):
            lines += ["", "如果确定要现在开始，只做这一件："]
            top = report["top_fix"]
            lines.append(f"  → {top['action']}")
        return "\n".join(lines)

    lines += [
        "",
        f"文件层得分：{report['file_score']} / {report['file_max']}"
        f"（另有行为层 {report['behavior_max']} 分需回答四问，见 SKILL.md）",
        "",
        "四层状态：",
    ]
    for layer in report["layers"]:
        mark = {"green": "●", "yellow": "◐", "red": "○"}.get(layer["band"], "·")
        lines.append(
            f"  {mark} {layer['name']}  {score_bar(layer['score'], layer['max'])} "
            f"{layer['score']}/{layer['max']}  {layer['question']}"
        )
        lines.append(f"      {layer['note']}")

    top = report["top_fix"]
    if top:
        lines += ["", "最该修的一处：", f"  [{top['level']}] {top['issue']}", f"  → {top['action']}　· 交给 {top['skill']}"]
        rest = [f for f in report["findings"] if f is not top]
        if rest:
            lines += ["", "其余缺口："]
            for i, f in enumerate(sorted(rest, key=lambda x: -x["weight"]), 1):
                lines.append(f"  {i}. [{f['level']}] {f['issue']}")
    else:
        lines += ["", "四层都到位，直接推进任务即可。"]

    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Agent 工作边界体检（只读，零依赖）")
    parser.add_argument("path", nargs="?", default=".", help="项目根目录，默认当前目录")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = parser.parse_args(argv)

    root = Path(args.path).expanduser().resolve()
    if not root.is_dir():
        print(f"路径不是目录：{root}", file=sys.stderr)
        return 2

    report = audit(root)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
