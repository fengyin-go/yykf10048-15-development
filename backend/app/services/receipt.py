"""逐项签收单领域服务。

执行器按批次提交回执（C1/C2/C3…），签收单把批次拆成逐项结果：
每个回执编号独立核验、独立签收，批次内单项错误不影响其他独立租约。
同一回执重复提交只生效一次租约结案，历史批次保留每项原始签收结果。
签收完成后把办理结果回写到回执核验清单，并联动租约分配完成结案。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 逐项签收单状态：草稿登记 -> 已签收 / 已拒收；补报凭据只追加凭据不改原结论。
STATUS_DRAFT = "草稿"
STATUS_SIGNED = "已签收"
STATUS_REJECTED = "已拒收"
STATUS_EVIDENCED = "已补凭据"
# 回执核验清单的业务状态（“回执状态”字段）取值。
RESULT_PENDING = "待核验"
RESULT_SIGNED = "签收成功"
RESULT_REJECTED = "核验拒收"
RESULT_DUPLICATE = "重复提交"
RESULT_STALE = "旧轮回执"
# 网关判断执行器结果是否还能退回补报的标记。
RETURNABLE_NO = "不可退回"


class ReceiptService(BaseModuleService):
    MODULE = "receipt"
    ENTITY = "逐项签收单"
    OPERATION_TERM = "签收"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "签收单编号", "批次编号", "回执编号", "关联租约", "轮次",
        "签收结果", "结案编号", "提交时间", "签收时间", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["签收单编号", "批次编号", "回执编号", "关联租约", "轮次"]
    STATUS_ORDER = [STATUS_DRAFT, STATUS_SIGNED, STATUS_REJECTED, STATUS_EVIDENCED]
    ACTION_RULES = {
        "逐项签收": STATUS_SIGNED,
        "拒收登记": STATUS_REJECTED,
        "凭据补录": STATUS_EVIDENCED,
    }
    NEGATIVE_ACTIONS = ["拒收登记"]

    # ---- 工具方法 ------------------------------------------------------

    @staticmethod
    def _now() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def _next_id(self, rows: list[dict[str, Any]]) -> int:
        return max((int(row.get("id", 0)) for row in rows), default=0) + 1

    def _find_lease(self, lease_no: str) -> dict[str, Any] | None:
        return next(
            (row for row in store.rows("lease") if row.get("租约编号") == lease_no),
            None,
        )

    def _find_callback(self, receipt_no: str) -> dict[str, Any] | None:
        return next(
            (row for row in store.rows("callback") if row.get("回执编号") == receipt_no),
            None,
        )

    @staticmethod
    def _signed_history() -> list[dict[str, Any]]:
        """历史批次中已生效签收的原始记录（按提交顺序保留）。"""
        return [
            row for row in store.rows("receipt")
            if row.get("status") in (STATUS_SIGNED, STATUS_EVIDENCED) and row.get("回执编号")
        ]

    @staticmethod
    def _closure_no(lease: dict[str, Any]) -> str:
        existing = lease.get("结案编号")
        if existing:
            # 结案编号一经生成不再变更：补报、重连重送都沿用原号。
            return str(existing)
        return f"CLOSE-{lease['租约编号']}"

    # ---- 批次逐项签收 --------------------------------------------------

    def submit_batch(self, payload: dict[str, Any]) -> dict[str, Any]:
        """受理一个批次，逐项核验并返回每个回执独立的签收结果。"""
        batch_no = str(payload.get("批次编号") or "").strip()
        worker = str(payload.get("负责人") or "").strip()
        raw_items = payload.get("items") or []
        if not batch_no:
            return {"ok": False, "message": "缺少批次编号，无法建立逐项签收单", "items": []}
        if not isinstance(raw_items, list) or not raw_items:
            return {"ok": False, "message": "批次内没有可核验的回执项", "items": []}

        # 三项写入放在同一事务：签收单、回执核验清单、租约分配保持一致。
        with store.edit_many(["receipt", "callback", "lease"]):
            receipt_rows = store.rows("receipt")
            results: list[dict[str, Any]] = []
            accepted = 0
            for raw in raw_items:
                item = raw if isinstance(raw, dict) else {}
                receipt_no = str(item.get("回执编号") or "").strip()
                lease_no = str(item.get("关联租约") or "").strip()
                round_no = str(item.get("轮次") or "").strip()
                now = self._now()
                entry: dict[str, Any] = {
                    "id": self._next_id(receipt_rows),
                    "签收单编号": f"RCV-{batch_no}-{len(receipt_rows) + 1:03d}",
                    "批次编号": batch_no,
                    "回执编号": receipt_no,
                    "关联租约": lease_no,
                    "轮次": round_no,
                    "提交时间": now,
                    "签收时间": "",
                    "负责人": worker,
                    "结案编号": "",
                    "附注": "",
                }
                self._apply_decision(entry, self._verify_item(entry, item))
                receipt_rows.append(entry)
                accepted += 1 if entry["status"] == STATUS_SIGNED else 0
                results.append(self._result_view(entry))

        return {
            "ok": True,
            "message": f"批次 {batch_no} 已逐项签收：{accepted}/{len(raw_items)} 项完成租约结案",
            "批次编号": batch_no,
            "items": results,
        }

    def _apply_decision(self, entry: dict[str, Any], decision: dict[str, Any]) -> None:
        """把单项核验结论落到签收单条目上。"""
        entry["签收结果"] = decision["result"]
        entry["status"] = decision["status"]
        entry["pending"] = decision["status"] == STATUS_DRAFT
        entry["abnormal"] = decision["status"] == STATUS_REJECTED
        if decision["status"] == STATUS_SIGNED and not entry.get("签收时间"):
            entry["签收时间"] = self._now()
        if decision.get("closure_no"):
            entry["结案编号"] = decision["closure_no"]
        if decision.get("note"):
            entry["附注"] = decision["note"]

    @staticmethod
    def _result_view(entry: dict[str, Any]) -> dict[str, Any]:
        return {
            "回执编号": entry.get("回执编号", ""),
            "关联租约": entry.get("关联租约", ""),
            "轮次": entry.get("轮次", ""),
            "签收结果": entry.get("签收结果", ""),
            "签收单编号": entry.get("签收单编号", ""),
            "结案编号": entry.get("结案编号", ""),
            "附注": entry.get("附注", ""),
        }

    def _verify_item(
        self, entry: dict[str, Any], item: dict[str, Any]
    ) -> dict[str, Any]:
        """单项核验；任何失败都只落本项结论，不阻断同批其他租约。"""
        receipt_no = entry["回执编号"]
        lease_no = entry["关联租约"]
        round_no = entry["轮次"]

        if not receipt_no or not lease_no:
            return self._reject(entry, "核验拒收", "回执编号或关联租约缺失，无法核验")

        lease = self._find_lease(lease_no)
        if lease is None:
            return self._reject(entry, "核验拒收", f"关联租约 {lease_no} 不存在，拒绝签收")

        # 幂等：同一回执在历史批次里已生效过，重复提交不再触发第二次结案，
        # 但本批次仍保留一条原始签收记录。
        prior = next(
            (row for row in self._signed_history() if row.get("回执编号") == receipt_no),
            None,
        )
        if prior is not None:
            closure_no = str(prior.get("结案编号") or lease.get("结案编号") or "")
            self._write_callback(
                receipt_no, lease_no, round_no,
                RESULT_DUPLICATE, closure_no,
                f"重复提交：沿用批次 {prior.get('批次编号')} 的原签收结果与结案编号 {closure_no}",
            )
            return {
                "result": RESULT_DUPLICATE,
                "status": STATUS_SIGNED,
                "closure_no": closure_no,
                "note": f"重复提交只生效一次，结案编号仍为 {closure_no}",
            }

        callback = self._find_callback(receipt_no)
        if callback is None:
            return self._reject(entry, "核验拒收", f"回执 {receipt_no} 未在回执核验清单登记，拒绝签收")
        if str(callback.get("关联租约") or "") != lease_no:
            return self._reject(
                entry, "核验拒收",
                f"回执关联租约 {callback.get('关联租约')} 与签收单 {lease_no} 不一致",
            )

        # 旧轮回执：租约当前轮次与回执轮次不一致即判迟到，只能用新轮真实结果补办。
        current_round = str(lease.get("轮次") or "")
        if current_round and round_no and current_round != round_no:
            self._write_callback(
                receipt_no, lease_no, round_no, RESULT_STALE, "",
                f"旧轮（{round_no}）回执迟到，当前轮次为 {current_round}，拒绝结案",
            )
            return {
                "result": RESULT_STALE,
                "status": STATUS_REJECTED,
                "note": f"旧轮回执已拒收，C2 只能使用新轮 {current_round} 的真实结果补办",
            }

        if str(item.get("回执状态") or callback.get("回执状态") or "") in ("失败", "异常"):
            return self._reject(entry, "核验拒收", f"回执 {receipt_no} 业务结果异常，拒绝签收")

        # 正常回执：独立租约各自结案，结案编号首次生成后固定。
        closure_no = self._closure_no(lease)
        lease["status"] = "已确认"
        lease["pending"] = False
        lease["abnormal"] = False
        lease["结案编号"] = closure_no
        lease["结案时间"] = self._now()
        self._write_callback(
            receipt_no, lease_no, round_no, RESULT_SIGNED, closure_no,
            "逐项签收通过，租约已结案",
        )
        return {"result": RESULT_SIGNED, "status": STATUS_SIGNED, "closure_no": closure_no,
                "note": "签收答复已生成，可回复执行器"}

    def _reject(self, entry: dict[str, Any], result: str, note: str) -> dict[str, Any]:
        # 拒收同样回写回执核验清单，值班员可在原回执上看到拒收原因；
        # 回执编号缺失的坏数据无法定位清单，只留签收单拒收记录。
        if entry["回执编号"]:
            self._write_callback(
                entry["回执编号"], entry["关联租约"], entry["轮次"], result, "", note
            )
        return {"result": result, "status": STATUS_REJECTED, "note": note}

    def _write_callback(
        self, receipt_no: str, lease_no: str, round_no: str,
        result: str, closure_no: str, note: str,
    ) -> None:
        """把办理结果回写回执核验清单；清单里没有对应回执时补登记一条。"""
        row = self._find_callback(receipt_no)
        if row is None:
            rows = store.rows("callback")
            row = {
                "id": self._next_id(rows),
                "回执编号": receipt_no,
                "关联租约": lease_no,
                "轮次": round_no,
                "回执状态": result,
                "回执时间": self._now(),
                "负责人": "",
                "附注": note,
            }
            rows.append(row)
        row["回执状态"] = result
        row["办理结果"] = result
        row["结案编号"] = closure_no
        row["可退回"] = RETURNABLE_NO if result == RESULT_SIGNED else row.get("可退回", "")
        row["附注"] = note
        # 已签收/已拒收的回执都离开待确认队列；拒收保留异常标记。
        row["status"] = "已撤回" if result in (RESULT_REJECTED, RESULT_STALE) else "已确认"
        row["pending"] = False
        row["abnormal"] = result in (RESULT_REJECTED, RESULT_STALE)

    # ---- 恢复与凭据 ----------------------------------------------------

    def recover_pending(self, batch_no: str) -> dict[str, Any]:
        """重连恢复：只在原签收单条目上继续办理批次内的草稿项。

        草稿项就地出具终局结论（保留原签收单编号与原始关联），
        已签收项由重复提交幂等兜底（整批重送时返回原结案编号），
        已拒收项保持原结论，不会被恢复动作悄悄翻案。
        """
        with store.edit_many(["receipt", "callback", "lease"]):
            drafts = [
                row for row in store.rows("receipt")
                if row.get("批次编号") == batch_no and row.get("status") == STATUS_DRAFT
            ]
            if not drafts:
                return {"ok": True, "message": f"批次 {batch_no} 没有待恢复的签收项", "items": []}
            results: list[dict[str, Any]] = []
            for entry in drafts:
                item = {
                    "回执编号": entry.get("回执编号", ""),
                    "关联租约": entry.get("关联租约", ""),
                    "轮次": entry.get("轮次", ""),
                    "回执状态": RESULT_SIGNED,
                }
                self._apply_decision(entry, self._verify_item(entry, item))
                results.append(self._result_view(entry))
        return {
            "ok": True,
            "message": f"批次 {batch_no} 已恢复办理 {len(results)} 个草稿项",
            "批次编号": batch_no,
            "items": results,
        }

    def submit_evidence(self, receipt_no: str, evidence: str) -> dict[str, Any]:
        """执行器补交清理凭据：在原签收关联上继续核验，不新建关联、不改结案编号。"""
        if not str(receipt_no or "").strip():
            return {"ok": False, "message": "缺少回执编号，无法补录清理凭据"}
        if not str(evidence or "").strip():
            return {"ok": False, "message": "缺少实际清理凭据内容"}
        with store.edit_many(["receipt", "callback", "lease"]):
            history = [
                row for row in store.rows("receipt")
                if row.get("回执编号") == receipt_no
            ]
            if not history:
                return {"ok": False, "message": f"回执 {receipt_no} 没有历史签收记录，不能凭空补凭据"}
            original = next(
                (row for row in history
                 if row.get("status") in (STATUS_SIGNED, STATUS_EVIDENCED)),
                history[0],
            )
            original["清理凭据"] = evidence
            original["凭据时间"] = self._now()
            if original["status"] == STATUS_SIGNED:
                original["status"] = STATUS_EVIDENCED
            callback = self._find_callback(receipt_no)
            if callback is not None:
                callback["清理凭据"] = evidence
                callback["凭据时间"] = original["凭据时间"]
                callback["可退回"] = RETURNABLE_NO
                callback["附注"] = (
                    f"{callback.get('附注') or ''}｜已核对执行器清理凭据，原结果已清理不可退回补报"
                ).strip("｜")
            return {
                "ok": True,
                "message": f"回执 {receipt_no} 清理凭据已在原批次 {original.get('批次编号')} 关联上归档",
                "entry": original,
            }

    def returnable_status(self, receipt_no: str) -> dict[str, Any]:
        """网关查询：已签收且执行器可能已清理原结果的回执，不得再判成可退回补报。"""
        row = self._find_callback(receipt_no)
        signed = next(
            (item for item in self._signed_history() if item.get("回执编号") == receipt_no),
            None,
        )
        if row is None and signed is None:
            return {"ok": False, "message": f"回执 {receipt_no} 不存在", "可退回": ""}
        returnable = "" if row is None else str(row.get("可退回") or "")
        return {
            "ok": True,
            "回执编号": receipt_no,
            "可退回": returnable or (RETURNABLE_NO if signed else "可退回"),
            "结案编号": "" if row is None else row.get("结案编号", ""),
            "清理凭据": "" if row is None else row.get("清理凭据", ""),
        }

    def history_for_duty(self, lease_no: str) -> dict[str, Any]:
        """值班员对照：给出租约相关的每项历史原始签收结果与清理凭据。"""
        items = [
            {
                "批次编号": row.get("批次编号"),
                "签收单编号": row.get("签收单编号"),
                "回执编号": row.get("回执编号"),
                "轮次": row.get("轮次"),
                "签收结果": row.get("签收结果"),
                "结案编号": row.get("结案编号"),
                "清理凭据": row.get("清理凭据", ""),
                "附注": row.get("附注", ""),
            }
            for row in store.rows("receipt")
            if row.get("关联租约") == lease_no
        ]
        return {"ok": True, "关联租约": lease_no, "items": items}
