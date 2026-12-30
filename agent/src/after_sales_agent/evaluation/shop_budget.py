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
FLASH = "qwen3.8-flash"
VECTOR = "text-embedding-v4"
# 北京同步文本原价，单位为千万分之一元/Token。Max 保留原批次输入限制。
INPUT_LIMIT = {CHAT: 32_768, FLASH: 991_808, VECTOR: 8192}
OUTPUT_LIMIT = 1536
RATES = {CHAT: (100, 300), FLASH: (8, 27), VECTOR: (5, 0)}
PROVIDER = "alibaba_model_studio"


class BudgetStop(RuntimeError):
    """只传递稳定停测码，不携带问题、供应商报文和密钥。"""


def check(ok, code):
    if not ok:
        raise BudgetStop(code)


def charge(phase, inputs, outputs, chat_model=CHAT):
    check(chat_model in (CHAT, FLASH) and phase in CAPS, "INVALID_PROFILE")
    if phase in ("plan", "answer"):
        check(type(inputs) is int and 0 < inputs <= INPUT_LIMIT[chat_model] and
              type(outputs) is int and 0 <= outputs <= OUTPUT_LIMIT, "INVALID_CHAT_USAGE")
        price_in, price_out = RATES[chat_model]
        return price_in * inputs + price_out * outputs
    check(type(inputs) is int and 0 < inputs <= INPUT_LIMIT[VECTOR] and outputs is None, "INVALID_VECTOR_USAGE")
    return RATES[VECTOR][0] * inputs


class ShopLedger:
    """每批唯一的 SQLite 文件，拒绝重开后继续派发和并行在途请求。"""

    def __init__(self, path: Path, run_id: str, *, chat_model=CHAT, flash_pilot=False, flash_live=False):
        check(chat_model in (CHAT, FLASH), "INVALID_PROFILE")
        check(not (flash_pilot and flash_live) and (not (flash_pilot or flash_live) or chat_model == FLASH),
              "INVALID_PROFILE")
        self.flash_live = flash_live
        self.flash_pilot = flash_pilot
        self.chat_model = chat_model
        self.path = path.resolve()
        self.run_id = str(UUID(run_id))
        self.path.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE batch(run_id TEXT PRIMARY KEY, chat_model TEXT NOT NULL, stop TEXT, closed INTEGER DEFAULT 0)")
            db.execute("INSERT INTO batch(run_id,chat_model) VALUES(?,?)", (self.run_id, self.chat_model))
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
            check(batch["chat_model"] == self.chat_model, "WRONG_MODEL")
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
            model = self.chat_model if chat else VECTOR
            maximum = INPUT_LIMIT[model]
            check(type(bound) is int and 0 < bound <= maximum, "UNPROVEN_INPUT")
            if self.chat_model == FLASH:
                check(bound == maximum, "FULL_CAPACITY_REQUIRED")
            held = charge(phase, maximum, OUTPUT_LIMIT if chat else None, self.chat_model)
            rows = db.execute("SELECT * FROM dispatch").fetchall()
            check(all(row["settled"] for row in rows), "PENDING")
            caps = {"plan": 3, "answer": 3} if self.flash_pilot else CAPS
            check(len(rows) < sum(caps.values()) and sum(r["phase"] == phase for r in rows) < caps.get(phase, 0),
                  "CALL_LIMIT")
            seen = {r["phase"] for r in rows if r["turn_id"] == turn}
            check(not any(r["call_id"] == call for r in rows) and phase not in seen, "DUPLICATE")
            if self.flash_live:
                check(basis == "provider_max" and digest and len(digest) == 64, "LIVE_BOUND")
                check((phase == "document") == (len(rows) < 2), "WRONG_SEQUENCE")
            if self.flash_pilot:
                # 向量仅使用本地测试数据，不计入付费派发或 Java 模型日志。
                check(basis == "provider_max" and digest and len(digest) == 64, "PILOT_BOUND")
                check((phase == "plan" and not seen) or
                      (phase == "answer" and seen == {"plan"} and rows[-1]["turn_id"] == turn), "WRONG_SEQUENCE")
            elif phase in ("document", "plan"):
                check(not seen and (phase == "document" or len(rows) >= 2), "WRONG_SEQUENCE")
            else:
                check("plan" in seen and rows[-1]["turn_id"] == turn and
                      (phase == "query" or "query" in seen), "WRONG_SEQUENCE")
            check(sum(r["actual"] for r in rows) + held <= LIMIT, "MONEY_LIMIT")
            db.execute("""INSERT INTO dispatch(call_id,turn_id,phase,model,bound,held,request_digest,bound_basis)
                          VALUES(?,?,?,?,?,?,?,?)""", (call, turn, phase, model, bound, held, digest, basis))

    def receipt(self, call, supplier_id, inputs, outputs):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM dispatch WHERE call_id=?", (call,)).fetchone()
            check(row and row["supplier_id"] is None, "UNEXPECTED_RECEIPT")
            cost = charge(row["phase"], inputs, outputs, self.chat_model)
            check(inputs <= row["bound"] and cost <= row["held"], "BOUND_EXCEEDED")
            check(isinstance(supplier_id, str) and 0 < len(supplier_id) <= 200 and
                  supplier_id.strip() == supplier_id and supplier_id.isprintable(), "INVALID_RECEIPT")
            check(not db.execute("SELECT 1 FROM dispatch WHERE supplier_id=?", (supplier_id,)).fetchone(),
                  "DUPLICATE_RECEIPT")
            db.execute("UPDATE dispatch SET supplier_id=?,inputs=?,outputs=?,actual=? WHERE call_id=?",
                       (supplier_id, inputs, outputs, cost, call))

    def match(self, rows, records):
        check(isinstance(records, list) and len(records) == len(rows), "LOG_COUNT")
        expected = []
        for r in rows:
            chat = r["phase"] in ("plan", "answer")
            model = self.chat_model if chat else VECTOR
            check(r["model"] == model and r["held"] == charge(
                r["phase"], INPUT_LIMIT[model], OUTPUT_LIMIT if chat else None, self.chat_model), "RESERVATION_MISMATCH")
            check(r["supplier_id"] and charge(r["phase"], r["inputs"], r["outputs"], self.chat_model) == r["actual"],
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
