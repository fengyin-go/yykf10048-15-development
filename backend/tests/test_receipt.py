# 逐项签收单：批次回执逐项核验、租约结案与重连恢复测试
from __future__ import annotations

import pytest

from app.services import SERVICES
from app.services.receipt import (
    RESULT_DUPLICATE,
    RESULT_SIGNED,
    RESULT_STALE,
    RETURNABLE_NO,
    ReceiptService,
)
from app.store import store


def _reset(rows: dict[str, list[dict]]) -> None:
    """每个用例重建相关模块数据，避免示例数据与历史用例互相干扰。"""
    with store.edit_many(list(rows)):
        for module, records in rows.items():
            current = store.rows(module)
            current.clear()
            current.extend(records)


def _lease(lease_id: int, no: str, round_no: str) -> dict:
    return {
        "id": lease_id, "status": "待确认", "pending": True, "abnormal": False,
        "租约编号": no, "任务类型": "抗体检测", "轮次": round_no,
        "分配时间": "2026-12-01 08:00:00", "过期时间": "2026-12-01 09:00:00",
        "负责人": "调度员甲", "附注": "",
    }


def _callback(cid: int, no: str, lease_no: str, round_no: str) -> dict:
    return {
        "id": cid, "status": "待确认", "pending": True, "abnormal": False,
        "回执编号": no, "关联租约": lease_no, "轮次": round_no,
        "回执状态": "待核验", "回执时间": "2026-12-01 08:30:00",
        "负责人": "执行器W1", "附注": "",
    }


@pytest.fixture()
def scenario():
    """C1/C3 当前轮 R1；C2 已滚动到新轮 R2，旧轮 R1 回执迟到。"""
    _reset({
        "lease": [_lease(1, "LEAS-C1", "R1"), _lease(2, "LEAS-C2", "R2"),
                  _lease(3, "LEAS-C3", "R1")],
        "callback": [_callback(1, "RC-C1", "LEAS-C1", "R1"),
                     _callback(2, "RC-C2", "LEAS-C2", "R1"),
                     _callback(3, "RC-C3", "LEAS-C3", "R1")],
        "receipt": [],
    })
    return SERVICES["receipt"]


def _batch(batch_no: str = "B1") -> dict:
    return {
        "批次编号": batch_no,
        "负责人": "执行器W1",
        "items": [
            {"回执编号": "RC-C1", "关联租约": "LEAS-C1", "轮次": "R1"},
            {"回执编号": "RC-C2", "关联租约": "LEAS-C2", "轮次": "R1"},
            {"回执编号": "RC-C3", "关联租约": "LEAS-C3", "轮次": "R1"},
        ],
    }


def test_batch_itemized_accept_and_reject(scenario: ReceiptService):
    """C1、C3 正常受理，C2 指向旧轮被拒收；错误项不影响其他独立租约。"""
    result = scenario.submit_batch(_batch())
    assert result["ok"] is True
    by_no = {item["回执编号"]: item for item in result["items"]}
    assert by_no["RC-C1"]["签收结果"] == RESULT_SIGNED
    assert by_no["RC-C3"]["签收结果"] == RESULT_SIGNED
    assert by_no["RC-C2"]["签收结果"] == RESULT_STALE

    lease1 = next(r for r in store.rows("lease") if r["租约编号"] == "LEAS-C1")
    lease2 = next(r for r in store.rows("lease") if r["租约编号"] == "LEAS-C2")
    lease3 = next(r for r in store.rows("lease") if r["租约编号"] == "LEAS-C3")
    assert lease1["status"] == "已确认" and lease1["结案编号"] == "CLOSE-LEAS-C1"
    assert lease3["status"] == "已确认"
    # C2 租约保持待结案，未被同批错误连带处理。
    assert lease2["status"] == "待确认" and "结案编号" not in lease2

    cb2 = next(r for r in store.rows("callback") if r["回执编号"] == "RC-C2")
    assert cb2["回执状态"] == RESULT_STALE and cb2["abnormal"] is True


def test_each_item_gets_own_receipt_record(scenario: ReceiptService):
    """批次拆成逐项签收单，每项一条原始签收结果。"""
    scenario.submit_batch(_batch())
    receipts = store.rows("receipt")
    assert len(receipts) == 3
    assert {r["批次编号"] for r in receipts} == {"B1"}
    assert len({r["签收单编号"] for r in receipts}) == 3
    # 历史批次保留每项原始签收结果。
    assert {r["签收结果"] for r in receipts} >= {RESULT_SIGNED, RESULT_STALE}


def test_duplicate_receipt_closes_lease_once(scenario: ReceiptService):
    """同一 C1 在另一批次补报：重复提交只生效一次，结案编号仍为原号。"""
    first = scenario.submit_batch(_batch("B1"))
    original_no = next(i["结案编号"] for i in first["items"] if i["回执编号"] == "RC-C1")

    second = scenario.submit_batch({
        "批次编号": "B2",
        "负责人": "执行器W1",
        "items": [{"回执编号": "RC-C1", "关联租约": "LEAS-C1", "轮次": "R1"}],
    })
    item = second["items"][0]
    assert item["签收结果"] == RESULT_DUPLICATE
    assert item["结案编号"] == original_no

    lease1 = next(r for r in store.rows("lease") if r["租约编号"] == "LEAS-C1")
    assert lease1["结案编号"] == original_no
    # 两次批次都留下原始记录，但只有第一次是真正的签收生效。
    c1_rows = [r for r in store.rows("receipt") if r["回执编号"] == "RC-C1"]
    assert len(c1_rows) == 2
    assert [r["批次编号"] for r in c1_rows] == ["B1", "B2"]


def test_signed_receipt_not_returnable_after_worker_cleanup(scenario: ReceiptService):
    """执行器凭 C1 签收答复清理原结果并断线：网关不能再把 C1 判成可退回补报。"""
    scenario.submit_batch(_batch())
    status = scenario.returnable_status("RC-C1")
    assert status["ok"] is True
    assert status["可退回"] == RETURNABLE_NO
    assert status["结案编号"] == "CLOSE-LEAS-C1"


def test_reconnect_recover_keeps_c3_closable(scenario: ReceiptService):
    """断线后重连重送：C1 已结案走幂等，C3 仍可恢复结案，C2 旧轮继续拒收。"""
    # 第一批只送达 C1/C2，C3 随断线留在队列里（签收单没有它的终局结论）。
    first = scenario.submit_batch({
        "批次编号": "B1",
        "负责人": "执行器W1",
        "items": [
            {"回执编号": "RC-C1", "关联租约": "LEAS-C1", "轮次": "R1"},
            {"回执编号": "RC-C2", "关联租约": "LEAS-C2", "轮次": "R1"},
        ],
    })
    assert {i["签收结果"] for i in first["items"]} == {RESULT_SIGNED, RESULT_STALE}
    # 队列里残留的 C3 补登为待处理签收单项。
    with store.edit_many(["receipt"]):
        rows = store.rows("receipt")
        rows.append({
            "id": max(int(r["id"]) for r in rows) + 1,
            "status": "草稿", "pending": True, "abnormal": False,
            "签收单编号": "RCV-B1-003", "批次编号": "B1",
            "回执编号": "RC-C3", "关联租约": "LEAS-C3", "轮次": "R1",
            "签收结果": "", "结案编号": "", "提交时间": "2026-12-01 08:31:00",
            "签收时间": "", "负责人": "执行器W1", "附注": "断线残留待恢复",
        })

    recovered = scenario.recover_pending("B1")
    assert recovered["ok"] is True
    assert recovered["items"][0]["回执编号"] == "RC-C3"
    assert recovered["items"][0]["签收结果"] == RESULT_SIGNED
    lease3 = next(r for r in store.rows("lease") if r["租约编号"] == "LEAS-C3")
    assert lease3["status"] == "已确认"
    assert lease3["结案编号"] == "CLOSE-LEAS-C3"

    # 执行器重连后把整批再重送一遍：C1/C3 全部走重复幂等，不产生第二次结案。
    again = scenario.submit_batch(_batch("B1-重连"))
    assert all(i["签收结果"] == RESULT_DUPLICATE
               for i in again["items"] if i["回执编号"] in ("RC-C1", "RC-C3"))
    lease1 = next(r for r in store.rows("lease") if r["租约编号"] == "LEAS-C1")
    assert lease1["结案编号"] == "CLOSE-LEAS-C1"
    # C2 旧轮结果无论重送多少次都不能结案。
    lease2 = next(r for r in store.rows("lease") if r["租约编号"] == "LEAS-C2")
    assert "结案编号" not in lease2
    # 恢复动作对没有草稿项的批次是无操作，不会重翻旧结论。
    idle = scenario.recover_pending("B1")
    assert idle["items"] == []


def test_cleanup_evidence_continues_on_original_link(scenario: ReceiptService):
    """补交实际清理凭据：在原关联上继续核验，值班员可对照旧批次结果。"""
    scenario.submit_batch(_batch())
    outcome = scenario.submit_evidence("RC-C1", "执行器W1已删除本地结果目录并清空重试缓存")
    assert outcome["ok"] is True
    assert outcome["entry"]["批次编号"] == "B1"
    assert outcome["entry"]["清理凭据"].startswith("执行器W1")

    history = scenario.history_for_duty("LEAS-C1")
    assert len(history["items"]) == 1
    assert history["items"][0]["清理凭据"]
    assert history["items"][0]["结案编号"] == "CLOSE-LEAS-C1"

    cb1 = next(r for r in store.rows("callback") if r["回执编号"] == "RC-C1")
    assert cb1["可退回"] == RETURNABLE_NO and cb1["清理凭据"]


def test_stale_c2_can_only_reapply_with_new_round_result(scenario: ReceiptService):
    """C2 旧轮拒收后，只能使用新轮 R2 的真实结果补办，补办成功才结案。"""
    scenario.submit_batch(_batch())
    # 再拿旧轮结果撞一次：仍然拒收，不结案。
    retry_old = scenario.submit_batch({
        "批次编号": "B2",
        "items": [{"回执编号": "RC-C2", "关联租约": "LEAS-C2", "轮次": "R1"}],
    })
    assert retry_old["items"][0]["签收结果"] == RESULT_STALE
    lease2 = next(r for r in store.rows("lease") if r["租约编号"] == "LEAS-C2")
    assert "结案编号" not in lease2

    # 新轮真实结果：回执清单轮次更新到 R2 后补办。
    with store.edit_many(["callback"]):
        cb2 = next(r for r in store.rows("callback") if r["回执编号"] == "RC-C2")
        cb2["轮次"] = "R2"
        cb2["回执状态"] = "待核验"
        cb2["status"] = "待确认"
        cb2["pending"] = True
        cb2["abnormal"] = False
    retry_new = scenario.submit_batch({
        "批次编号": "B3",
        "items": [{"回执编号": "RC-C2", "关联租约": "LEAS-C2", "轮次": "R2"}],
    })
    assert retry_new["items"][0]["签收结果"] == RESULT_SIGNED
    lease2 = next(r for r in store.rows("lease") if r["租约编号"] == "LEAS-C2")
    assert lease2["status"] == "已确认"
    assert lease2["结案编号"] == "CLOSE-LEAS-C2"
    # 旧批次的拒收原始结果仍然保留。
    stale_rows = [r for r in store.rows("receipt")
                  if r["回执编号"] == "RC-C2" and r["签收结果"] == RESULT_STALE]
    assert stale_rows and all(r["批次编号"] in ("B1", "B2") for r in stale_rows)


def test_missing_lease_or_callback_rejected_without_side_effect(scenario: ReceiptService):
    """关联租约或回执不存在的单项直接拒收，不影响同批其他项。"""
    result = scenario.submit_batch({
        "批次编号": "BX",
        "items": [
            {"回执编号": "RC-GHOST", "关联租约": "LEAS-NOPE", "轮次": "R1"},
            {"回执编号": "RC-C3", "关联租约": "LEAS-C3", "轮次": "R1"},
        ],
    })
    by_no = {i["回执编号"]: i for i in result["items"]}
    assert by_no["RC-GHOST"]["签收结果"] == "核验拒收"
    assert by_no["RC-C3"]["签收结果"] == RESULT_SIGNED


def test_evidence_without_history_rejected(scenario: ReceiptService):
    outcome = scenario.submit_evidence("RC-UNKNOWN", "凭据")
    assert outcome["ok"] is False


def test_history_keeps_every_original_item_result(scenario: ReceiptService):
    """历史批次必须保留每项原始签收结果，值班员按租约逐项对照。"""
    scenario.submit_batch(_batch("B1"))
    scenario.submit_batch({
        "批次编号": "B2",
        "items": [
            {"回执编号": "RC-C1", "关联租约": "LEAS-C1", "轮次": "R1"},
            {"回执编号": "RC-C2", "关联租约": "LEAS-C2", "轮次": "R1"},
        ],
    })
    c2_history = scenario.history_for_duty("LEAS-C2")["items"]
    assert len(c2_history) == 2
    assert all(item["签收结果"] == RESULT_STALE for item in c2_history)
    assert [item["批次编号"] for item in c2_history] == ["B1", "B2"]
    c1_history = scenario.history_for_duty("LEAS-C1")["items"]
    assert [item["签收结果"] for item in c1_history] == [RESULT_SIGNED, RESULT_DUPLICATE]
    assert all(item["结案编号"] == "CLOSE-LEAS-C1" for item in c1_history)
