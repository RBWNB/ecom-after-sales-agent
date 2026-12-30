"""商店验收共用账本。金额单位为千万分之一元，失败后仅允许查看原账。"""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
from uuid import UUID

LIMIT = 50_000_000
CAPS = {"document": 2, "plan": 47, "query": 47, "answer": 47}
TYPES = {"document": "INDEX_EMBEDDING", "query": "QUERY_EMBEDDING",
         "plan": "AGENT_CHAT", "answer": "AGENT_CHAT"}
CHAT = "qwen4-max"
VECTOR = "text-embedding-v4"
PROVIDER = "alibaba_model_studio"


class BudgetStop(RuntimeError):
    """只传递稳定停测码，不携带问题、供应商报文和密钥。"""


def check(ok, code):
    if not ok:
        raise BudgetStop(code)


def charge(phase, inputs, outputs):
    if phase in ("plan", "answer"):
        check(type(inputs) is int and 0 < inputs <= 32768 and
              type(outputs) is int and 0 <= outputs <= 1536, "INVALID_CHAT_USAGE")
        return 100 * inputs + 300 * outputs
    check(type(inputs) is int and 0 < inputs <= 8192 and outputs is None, "INVALID_VECTOR_USAGE")
    return 5 * inputs


class ShopLedger:
    """每批唯一的 SQLite 文件，拒绝重开后继续派发和并行在途请求。"""

    def __init__(self, path: Path, run_id: str):
        self.path = path.resolve()
        self.run_id = str(UUID(run_id))
        self.path.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE batch(run_id TEXT PRIMARY KEY, stop TEXT, closed INTEGER DEFAULT 0)")
            db.execute("INSERT INTO batch(run_id) VALUES(?)", (self.run_id,))
            db.execute("""CREATE TABLE dispatch(
                call_id TEXT PRIMARY KEY, turn_id TEXT NOT NULL, phase TEXT NOT NULL,
                model TEXT NOT NULL, bound INTEGER NOT NULL, held INTEGER NOT NULL,
                request_digest TEXT, bound_basis TEXT,
                supplier_id TEXT UNIQUE, inputs INTEGER, outputs INTEGER, actual INTEGER,
                settled INTEGER DEFAULT 0, UNIQUE(turn_id,phase))""")

    @staticmethod
    def snapshot(path: Path):
        """重启后只读查看余额和未结笔数，不能据此重新派发。"""
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            batch = dict(db.execute("SELECT * FROM batch").fetchone())
            rows = db.execute("SELECT phase,held,actual,settled FROM dispatch").fetchall()
            spent = sum(row["actual"] for row in rows if row["settled"])
            pending = [row["held"] for row in rows if not row["settled"]]
            return {**batch, "calls": len(rows), "settled_units": spent, "held_units": sum(pending),
                    "pending": len(pending), "remaining_units": LIMIT - spent - sum(pending),
                    "by_phase": {p: sum(r["phase"] == p for r in rows) for p in CAPS}}

    @contextmanager
    def transaction(self):
        # 不存在的文件不得被 sqlite 自动重建。异常时回滚本步，另存首个停测原因。
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            batch = db.execute("SELECT * FROM batch").fetchone()
            check(batch["run_id"] == self.run_id, "WRONG_BATCH")
            check(not batch["stop"] and not batch["closed"], batch["stop"] or "CLOSED")
            db.execute("SAVEPOINT step")
            try:
                yield db
            except BaseException as exc:
                db.execute("ROLLBACK TO step")
                code = str(exc) if isinstance(exc, BudgetStop) else "LEDGER_ERROR"
                db.execute("UPDATE batch SET stop=?", (code,))
                db.commit()
                raise BudgetStop(code) from None
            db.commit()

    def stop(self, code):
        with self.transaction():
            raise BudgetStop(code)

    def reserve(self, call, turn, phase, bound, *, digest=None, basis=None):
        with self.transaction() as db:
            check(phase in CAPS and str(UUID(call)) == call and str(UUID(turn)) == turn, "INVALID_SCOPE")
            chat = phase in ("plan", "answer")
            check(type(bound) is int and 0 < bound <= (32768 if chat else 8192), "UNPROVEN_INPUT")
            held = charge(phase, 32768, 1536) if chat else charge(phase, 8192, None)
            rows = db.execute("SELECT * FROM dispatch").fetchall()
            check(all(row["settled"] for row in rows), "PENDING")
            check(len(rows) < sum(CAPS.values()) and sum(r["phase"] == phase for r in rows) < CAPS[phase], "CALL_LIMIT")
            seen = {r["phase"] for r in rows if r["turn_id"] == turn}
            check(not any(r["call_id"] == call for r in rows) and phase not in seen, "DUPLICATE")
            if phase in ("document", "plan"):
                check(not seen and (phase == "document" or len(rows) >= 2), "WRONG_SEQUENCE")
            else:
                check("plan" in seen and rows[-1]["turn_id"] == turn and
                      (phase == "query" or "query" in seen), "WRONG_SEQUENCE")
            check(sum(r["actual"] for r in rows) + held <= LIMIT, "MONEY_LIMIT")
            db.execute("""INSERT INTO dispatch(call_id,turn_id,phase,model,bound,held,request_digest,bound_basis)
                          VALUES(?,?,?,?,?,?,?,?)""", (call, turn, phase, CHAT if chat else VECTOR, bound, held, digest, basis))

    def receipt(self, call, supplier_id, inputs, outputs):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM dispatch WHERE call_id=?", (call,)).fetchone()
            check(row and row["supplier_id"] is None, "UNEXPECTED_RECEIPT")
            cost = charge(row["phase"], inputs, outputs)
            check(inputs <= row["bound"] and cost <= row["held"], "BOUND_EXCEEDED")
            check(isinstance(supplier_id, str) and 0 < len(supplier_id) <= 200 and
                  supplier_id.strip() == supplier_id and supplier_id.isprintable(), "INVALID_RECEIPT")
            check(not db.execute("SELECT 1 FROM dispatch WHERE supplier_id=?", (supplier_id,)).fetchone(),
                  "DUPLICATE_RECEIPT")
            db.execute("UPDATE dispatch SET supplier_id=?,inputs=?,outputs=?,actual=? WHERE call_id=?",
                       (supplier_id, inputs, outputs, cost, call))

    @staticmethod
    def match(rows, records):
        check(isinstance(records, list) and len(records) == len(rows), "LOG_COUNT")
        expected = []
        for r in rows:
            check(r["supplier_id"] and charge(r["phase"], r["inputs"], r["outputs"]) == r["actual"],
                  "INCOMPLETE_RECEIPT")
            expected.append(dict(call_id=r["call_id"], turn_id=r["turn_id"], node_name="shop_" + r["phase"],
                                 provider=PROVIDER, model_name=r["model"], call_type=TYPES[r["phase"]],
                                 input_tokens=r["inputs"], output_tokens=r["outputs"], status="SUCCESS"))
        for wanted, got in zip(expected, sorted(records, key=lambda x: x["call_id"])):
            check(wanted == got and all(type(got[k]) is type(v) for k, v in wanted.items()), "LOG_MISMATCH")

    def settle(self, call, records):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM dispatch WHERE call_id=? AND settled=0", (call,)).fetchone()
            check(row, "UNEXPECTED_SETTLEMENT")
            self.match(db.execute("SELECT * FROM dispatch WHERE turn_id=? ORDER BY call_id",
                                  (row["turn_id"],)).fetchall(), records)
            db.execute("UPDATE dispatch SET settled=1 WHERE call_id=?", (call,))

    def turns(self):
        with self.transaction() as db:
            check(not db.execute("SELECT 1 FROM dispatch WHERE settled=0").fetchone(), "PENDING")
            return [r[0] for r in db.execute("SELECT DISTINCT turn_id FROM dispatch")]

    def close(self, logs):
        with self.transaction() as db:
            rows = db.execute("SELECT * FROM dispatch ORDER BY call_id").fetchall()
            check(all(r["settled"] for r in rows), "PENDING")
            check({r["turn_id"] for r in rows} == set(logs), "LOG_COUNT")
            for turn, records in logs.items():
                self.match([r for r in rows if r["turn_id"] == turn], records)
            db.execute("UPDATE batch SET closed=1")
            return {"run_id": self.run_id, "calls": len(rows), "units": sum(r["actual"] for r in rows),
                    "by_phase": {p: sum(r["phase"] == p for r in rows) for p in CAPS}}
