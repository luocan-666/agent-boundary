#!/usr/bin/env python3
"""agent-boundary 回归检查：挡住两类致命退步——空目录吓人、好项目误报。

用法:
    python check_regression.py            # 跑全部
    python check_regression.py --keep     # 失败时保留临时目录，便于排查
    python check_regression.py -v         # 打印每条断言的细节

设计原则：不联网、不依赖第三方包、不动你的真实项目（全部在系统临时目录里造）。
任何一条失败即退出码 1，可直接挂进提交前检查。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
# 优先用仓库内的脚本（dev/ 的上一级就是技能根），其次退回已安装的技能目录
LOCAL_SKILL = HERE.parent
SKILL_DIR = Path(
    os.environ.get(
        "AGENT_BOUNDARY_SKILL",
        LOCAL_SKILL if (LOCAL_SKILL / "scripts" / "audit_workspace.py").exists()
        else Path.home() / ".workbuddy/skills/agent-boundary",
    )
)
AUDIT_PY = SKILL_DIR / "scripts" / "audit_workspace.py"

if not AUDIT_PY.exists():
    raise SystemExit(f"找不到体检脚本：{AUDIT_PY}\n用 AGENT_BOUNDARY_SKILL=<技能目录> 指定。")

sys.path.insert(0, str(AUDIT_PY.parent))
sys.path.insert(0, str(HERE))

import audit_workspace as aw  # noqa: E402
import build_demo_project as demo  # noqa: E402

VERBOSE = False
results: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str) -> None:
    results.append((name, bool(cond), detail))
    mark = "PASS" if cond else "FAIL"
    print(f"  [{mark}] {name}" + (f" — {detail}" if VERBOSE or not cond else ""))


def audit(root: Path) -> dict:
    return aw.audit(root)


def git(root: Path, *args: str) -> bool:
    try:
        out = subprocess.run(
            ["git", *args], cwd=str(root), capture_output=True, text=True, timeout=20, check=False
        )
        return out.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def has_git() -> bool:
    try:
        return subprocess.run(["git", "--version"], capture_output=True, timeout=10, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def make_clean_repo(root: Path) -> None:
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "output").mkdir(parents=True, exist_ok=True)
    (root / "AGENTS.md").write_text("# 规矩\n\n## 禁忌\n- 不要直接改 main\n", encoding="utf-8")
    (root / "docs" / "PROJECT_CONTEXT.md").write_text("# 背景\n", encoding="utf-8")
    (root / "src" / "main.py").write_text("print(1)\n", encoding="utf-8")
    (root / "output" / ".keep").write_text("", encoding="utf-8")
    git(root, "init", "-q", ".")
    git(root, "config", "user.email", "check@local")
    git(root, "config", "user.name", "check")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "init")


# ---------------- 场景 ----------------

def case_empty(tmp: Path) -> None:
    """A · 空目录：不打分，且不能催人建结构。"""
    root = tmp / "empty"
    root.mkdir()
    r = audit(root)
    check("空目录不打分", r["scored"] is False, f"scored={r['scored']}")
    check("空目录 file_score 为空", r["file_score"] is None, f"score={r['file_score']}")
    check("空目录不报「不是 git」", not any("git 仓库" in f["issue"] for f in r["findings"]),
          "出现了 git 相关缺口，空目录不该有")
    check("空目录 top_fix 是「先干活」", "先干活" in (r["top_fix"] or {}).get("action", ""),
          f"top_fix={(r['top_fix'] or {}).get('action')}")


def case_good_repo(tmp: Path) -> None:
    """D · 规范仓库：不能误报。这是最重要的一条。"""
    root = tmp / "good"
    root.mkdir()
    make_clean_repo(root)
    r = audit(root)
    check("规范仓库高分", (r["file_score"] or 0) >= 65, f"score={r['file_score']}")
    check("规范仓库无误报", not r["findings"], f"仍有 {len(r['findings'])} 条缺口：{[f['issue'] for f in r['findings']]}")
    check("规范仓库无红灯层", all(layer["band"] == "green" for layer in r["layers"]),
          f"红灯层：{[l['name'] for l in r['layers'] if l['band'] == 'red']}")
    check("规范仓库类型判定为研发型", r["project_type"] == "code", f"type={r['project_type']}")


def case_dirty_repo(tmp: Path) -> None:
    """脏工作区：应成为 top_fix，而不是被误判成缺规矩文件。"""
    root = tmp / "dirty"
    root.mkdir()
    make_clean_repo(root)
    (root / "src" / "main.py").write_text("print(2)\n", encoding="utf-8")
    r = audit(root)
    top = r["top_fix"] or {}
    check("脏工作区被识别", top.get("skill") == "worktree-sandbox", f"top_fix={top.get('issue')}")
    check("脏工作区只扣 7 分", r["file_score"] == 60, f"score={r['file_score']}")


def case_media(tmp: Path) -> None:
    """C · 素材库：类型判对，且不说程序员的话。"""
    root = tmp / "media"
    root.mkdir()
    for i in range(60):
        (root / f"asset_{i:03d}.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    r = audit(root)
    check("素材库判为素材型", r["project_type"] == "media", f"type={r['project_type']}")
    check("素材库不报技能目录", not any("技能目录" in f["issue"] for f in r["findings"]),
          "对素材库提技能目录是噪音")
    check("素材库的规矩建议用素材语言", "命名规范" in (r["top_fix"] or {}).get("action", ""),
          f"action={(r['top_fix'] or {}).get('action')}")


def case_tiny(tmp: Path) -> None:
    """起步项目（2 个文件 + README）：不打分，更不许催人建规矩。"""
    root = tmp / "tiny"
    root.mkdir()
    (root / "README.md").write_text("# 一个想法\n", encoding="utf-8")
    (root / "main.py").write_text("print(1)\n", encoding="utf-8")
    r = audit(root)
    check("2 文件项目不打分", r["scored"] is False, f"scored={r['scored']} score={r['file_score']}")
    check("2 文件项目不催建 AGENTS.md",
          all("AGENTS.md" not in f["action"] for f in r["findings"]),
          f"findings={[f['action'] for f in r['findings']]}")
    text = aw.render(r)
    check("2 文件项目输出不重复劝退", "如果确定要现在开始" not in text, text[:80])


def case_docs(tmp: Path) -> None:
    """通用文稿库：分不出论文还是标书时，说中性话，不许押注。"""
    root = tmp / "paper"
    root.mkdir()
    for i in range(40):
        (root / f"section_{i:02d}.md").write_text("# 章节\n", encoding="utf-8")
    r = audit(root)
    action = (r["top_fix"] or {}).get("action", "")
    check("文稿库判为文档型", r["project_type"] == "docs", f"type={r['project_type']}")
    check("文稿库的规矩建议用写作语言", "写作口径" in action, f"action={action}")
    check("文稿库不乱猜论文或标书", all(w not in action for w in ("引用格式", "条款", "审稿")),
          f"action={action}")


def case_paper(tmp: Path) -> None:
    """研究型：论文项目要说引用与出处，不能套标书话术。"""
    root = tmp / "thesis"
    root.mkdir()
    (root / "chapters").mkdir()
    for i in range(12):
        (root / "chapters" / f"chapter_{i:02d}.md").write_text("# 章节\n", encoding="utf-8")
    (root / "main.tex").write_text("\\documentclass{article}\n", encoding="utf-8")
    (root / "references.bib").write_text("@article{a, title={x}}\n", encoding="utf-8")
    (root / "论文初稿.docx").write_bytes(b"PK\x03\x04")
    (root / "文献综述.md").write_text("# 综述\n", encoding="utf-8")
    r = audit(root)
    action = (r["top_fix"] or {}).get("action", "")
    check("论文项目判为研究型", r["project_type"] == "research",
          f"type={r['project_type']} signals={r['doc_signals']}")
    check("论文项目说引用与出处", "引用" in action, f"action={action}")
    check("论文项目不套标书话术", all(w not in action for w in ("条款", "资质", "签章")),
          f"action={action}")


def case_tender(tmp: Path) -> None:
    """文档型：标书项目要说条款响应与不得虚构，不能套论文话术。"""
    root = tmp / "bid"
    (root / "招标文件").mkdir(parents=True)
    (root / "资质材料").mkdir()
    (root / "招标文件" / "招标文件正文.docx").write_bytes(b"PK\x03\x04")
    (root / "招标文件" / "评分办法.xlsx").write_bytes(b"PK\x03\x04")
    (root / "投标文件_第三稿.docx").write_bytes(b"PK\x03\x04")
    (root / "资质材料" / "营业执照.pdf").write_bytes(b"%PDF-1.4")
    (root / "业绩证明_2023.pdf").write_bytes(b"%PDF-1.4")
    r = audit(root)
    action = (r["top_fix"] or {}).get("action", "")
    check("标书项目判为文档型", r["project_type"] == "tender",
          f"type={r['project_type']} signals={r['doc_signals']}")
    check("标书项目说条款与素材", "条款" in action and "资质" in action, f"action={action}")
    check("标书项目不套论文话术", all(w not in action for w in ("引用格式", "审稿", "文献")),
          f"action={action}")
    check("标书项目标签点明是标书", "标书" in r["project_type_label"],
          f"label={r['project_type_label']}")
    blob = " ".join(f["issue"] + f["action"] for f in r["findings"])
    check("标书项目不用研发词讲版本", all(w not in blob for w in ("方案试错", "并行", "worktree")),
          f"findings={blob}")


def case_chain(tmp: Path) -> None:
    """主链路：体检 11 → 立规矩 → 28。"""
    root = tmp / "shop"
    demo.build(root, 300)
    before = audit(root)
    check("演示项目体检为 11", before["file_score"] == 11, f"before={before['file_score']}")
    check("演示项目判为研发型", before["project_type"] == "code", f"type={before['project_type']}")
    check("演示项目 top_fix 是缺规矩", (before["top_fix"] or {}).get("skill") == "ai-project-docs",
          f"top_fix={(before['top_fix'] or {}).get('issue')}")

    ref = HERE / "fixtures" / "AGENTS.md"
    shutil.copy(ref, root / "AGENTS.md")
    after = audit(root)
    check("立规矩后升到 28", after["file_score"] == 28, f"after={after['file_score']}")
    check("立规矩后项目层满分", after["layers"][0]["score"] == 25, f"项目层={after['layers'][0]['score']}")
    check("其余三层未被顺手改动", [l["score"] for l in after["layers"][1:]] == [0, 0, 3],
          f"其余={[l['score'] for l in after['layers'][1:]]}")


CASES = [
    ("A 空目录", case_empty),
    ("· 2 文件起步项目", case_tiny),
    ("D 规范仓库", case_good_repo),
    ("· 脏工作区", case_dirty_repo),
    ("C 素材库", case_media),
    ("· 文稿库", case_docs),
    ("· 论文项目", case_paper),
    ("· 标书项目", case_tender),
    ("主链路 体检→立规矩", case_chain),
]


def main() -> int:
    global VERBOSE
    parser = argparse.ArgumentParser(description="agent-boundary 回归检查（造临时项目，不动真实目录）")
    parser.add_argument("--keep", action="store_true", help="失败时保留临时目录")
    parser.add_argument("-v", "--verbose", action="store_true", help="打印每条断言")
    args = parser.parse_args()
    VERBOSE = args.verbose

    if not has_git():
        print("git 不可用，跳过与 git 相关的断言\n")

    tmp = Path(tempfile.mkdtemp(prefix="agent-boundary-check-"))
    print(f"临时工作区：{tmp}\n")
    failed = 0
    try:
        for title, fn in CASES:
            print(f"{title}")
            mark = len(results)
            try:
                fn(tmp)
            except Exception as exc:  # 单条崩了不要拖垮整轮
                results.append((title, False, f"异常：{exc}"))
                print(f"  [FAIL] 场景异常 — {exc}")
            failed += sum(1 for _, ok, _ in results[mark:] if not ok)
    finally:
        if failed and args.keep:
            print(f"\n失败场景已保留：{tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)

    total = len(results)
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{'=' * 46}")
    print(f"{passed}/{total} 条通过" + ("" if failed == 0 else f"，{failed} 条失败"))
    if failed:
        print("\n失败明细：")
        for name, ok, detail in results:
            if not ok:
                print(f"  - {name}：{detail}")
        return 1
    print("没有退步。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
