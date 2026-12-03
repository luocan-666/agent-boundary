#!/usr/bin/env python3
"""造一个典型的「乱」项目：有代码、有数据、有 README，但没有给 AI 的规矩。

用于演示 agent-boundary 体检 → ai-project-docs 立规矩的完整链路。

用法:
    python build_demo_project.py --dir _demo_shop --force
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

# ---------- 项目文件内容（真实到足以支撑一份具体的 AGENTS.md）----------

README = """# ShopDemo

面向内部运营后台的订单与库存服务。跑起来很简单：

```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | /orders/{order_id} | 查单笔订单 |
| POST | /orders | 建订单（占用库存） |
| POST | /orders/{order_id}/refund | 退款（释放库存） |

## 目录

- `app/` 业务代码
- `migrations/` 表结构
- `data/` 导出数据
- `scripts/` 运维脚本
"""

REQUIREMENTS = """fastapi==0.110.0
uvicorn==0.27.1
pytest==8.0.0
"""

MAIN = '''from fastapi import FastAPI

from app.api import router

app = FastAPI(title="ShopDemo")
app.include_router(router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", reload=True)
'''

API = '''from decimal import Decimal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.db import get_conn
from app.utils import calc_total, is_refundable

router = APIRouter()


class OrderIn(BaseModel):
    sku: str
    qty: int
    unit_price: Decimal


@router.get("/orders/{order_id}")
def read_order(order_id: int):
    row = get_conn().execute("select * from orders where id = ?", (order_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "order not found")
    return dict(row)


@router.post("/orders")
def create_order(payload: OrderIn):
    total = calc_total(payload.unit_price, payload.qty)
    conn = get_conn()
    cur = conn.execute(
        "insert into orders (sku, qty, unit_price, total, status) values (?, ?, ?, ?, 'paid')",
        (payload.sku, payload.qty, str(payload.unit_price), str(total)),
    )
    conn.commit()
    return {"id": cur.lastrowid, "total": str(total)}


@router.post("/orders/{order_id}/refund")
def refund(order_id: int):
    conn = get_conn()
    row = conn.execute("select * from orders where id = ?", (order_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "order not found")
    if not is_refundable(row["status"]):
        raise HTTPException(409, "order not refundable")
    conn.execute("update orders set status = 'refunded' where id = ?", (order_id,))
    conn.commit()
    return {"id": order_id, "status": "refunded"}
'''

MODELS = '''# 表结构定义（与 migrations/001_init.sql 保持一致，改字段先改 SQL）

from decimal import Decimal

from pydantic import BaseModel


class Order(BaseModel):
    id: int
    sku: str
    qty: int
    unit_price: Decimal  # 金额一律 Decimal，禁止 float
    total: Decimal
    status: str  # paid | refunded
'''

DB = '''import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "shop.db"


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn
'''

UTILS = '''"""纯函数区：不做 IO，不碰数据库，不放业务判断。"""

from decimal import Decimal, ROUND_HALF_UP


def calc_total(unit_price: Decimal, qty: int) -> Decimal:
    """总额保留两位小数，四舍五入。"""
    return (unit_price * qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def is_refundable(status: str) -> bool:
    return status == "paid"
'''

MIGRATION = """-- 001_init.sql  改这里之前先出 SQL 给业务确认
create table if not exists orders (
    id integer primary key autoincrement,
    sku text not null,
    qty integer not null,
    unit_price text not null,   -- Decimal 存字符串，避免精度丢失
    total text not null,
    status text not null default 'paid',
    created_at text not null default current_timestamp
);
create index if not exists idx_orders_sku on orders(sku);
"""

SEED = '''"""造测试数据：本地跑 pytest 前先执行一次。"""

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import get_conn  # noqa: E402

SKUS = ["A-100", "A-200", "B-310", "C-001"]


def main(n: int = 200) -> None:
    conn = get_conn()
    for _ in range(n):
        conn.execute(
            "insert into orders (sku, qty, unit_price, total, status) values (?, ?, ?, ?, 'paid')",
            (random.choice(SKUS), random.randint(1, 5), "19.90", "19.90"),
        )
    conn.commit()
    print(f"seeded {n} orders")


if __name__ == "__main__":
    main()
'''

REPORT = '''"""月度报表：按 SKU 汇总 GMV。产出写到 output/。"""

import csv
from collections import defaultdict
from pathlib import Path

from app.db import get_conn

OUT = Path(__file__).resolve().parent.parent / "output" / "monthly_report.csv"


def main() -> None:
    buckets: dict[str, float] = defaultdict(float)
    for row in get_conn().execute("select sku, total from orders"):
        buckets[row["sku"]] += float(row["total"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["sku", "gmv"])
        for sku, gmv in sorted(buckets.items()):
            writer.writerow([sku, f"{gmv:.2f}"])
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
'''

TEST_API = '''from decimal import Decimal

from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_create_order_returns_total():
    resp = client.post("/orders", json={"sku": "A-100", "qty": 2, "unit_price": "19.90"})
    assert resp.status_code == 200
    assert resp.json()["total"] == "39.80"


def test_refund_unknown_order_404():
    assert client.post("/orders/999999/refund").status_code == 404
'''

TEST_UTILS = '''from decimal import Decimal

from app.utils import calc_total, is_refundable


def test_calc_total_rounds_half_up():
    assert calc_total(Decimal("0.005"), 1) == Decimal("0.01")


def test_only_paid_is_refundable():
    assert is_refundable("paid")
    assert not is_refundable("refunded")
'''

INIT = ""

DEMO_DIRS = ["app", "migrations", "scripts", "tests", "data"]


def build(root: Path, data_files: int) -> int:
    root.mkdir(parents=True, exist_ok=True)
    for d in DEMO_DIRS:
        (root / d).mkdir(exist_ok=True)

    plain = {
        "README.md": README,
        "requirements.txt": REQUIREMENTS,
        "main.py": MAIN,
        "app/__init__.py": INIT,
        "app/api.py": API,
        "app/models.py": MODELS,
        "app/db.py": DB,
        "app/utils.py": UTILS,
        "migrations/001_init.sql": MIGRATION,
        "scripts/seed.py": SEED,
        "scripts/monthly_report.py": REPORT,
        "tests/test_api.py": TEST_API,
        "tests/test_utils.py": TEST_UTILS,
    }
    for rel, body in plain.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    # 导出的历史数据：把项目撑到「该有交接文件」的体量，也顺便制造根目录混乱
    for i in range(data_files):
        month = 1 + i % 12
        year = 2024 + i // 12
        (root / "data" / f"orders_{year}-{month:02d}_{i:03d}.csv").write_text(
            "order_id,sku,qty,total,status\n" + "".join(
                f"{1000 + i * 10 + j},A-{100 + j},1,19.90,paid\n" for j in range(5)
            ),
            encoding="utf-8",
        )
    return sum(1 for p in root.rglob("*") if p.is_file())


def main() -> None:
    parser = argparse.ArgumentParser(description="造一个演示用的「乱」项目（不联网、零依赖）")
    parser.add_argument("--dir", default="_demo_shop", help="输出目录")
    parser.add_argument("--files", type=int, default=300, help="data/ 下的 CSV 文件数")
    parser.add_argument("--force", action="store_true", help="目录已存在时先删除重建")
    args = parser.parse_args()

    root = Path(args.dir).resolve()
    if root.exists():
        if not args.force:
            raise SystemExit(f"{root} 已存在；加 --force 覆盖")
        shutil.rmtree(root)

    count = build(root, args.files)
    print(f"已生成演示项目：{root}（{count} 个文件）")
    print("特征：有 README、有代码、有 migrations，但没有 AGENTS.md、没有 git、没有 output/ 归位")


if __name__ == "__main__":
    main()
