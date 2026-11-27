"""入站核准领域服务：按发报设备的实际型号目录审核报文字段资格。

业务背景：
- 设备注册允许不同型号共用同一通信协议，但字段资格只能按发报设备自身的
  型号目录判定，不能因为同协议的另一个型号兼容某字段就对本机放行。
- 报文在解码后、正式入站前生成「入站核准单」，服务端逐字段给出允许/拒绝判定，
  维护员在详情页核对：允许字段随核准写入时序测点，拒绝字段保留实测值与当时
  用于判定的型号目录快照作为证据。
- 核准过程中遇到型号目录修订时，在途帧仍按帧到达时生效的目录冻结判定；
  页面标明真正准入的目录与仍需核对的字段，修订生效后的新帧才按修订内容处理。

状态只存在内存里（与仓库其余模块一致），通过 reset_demo() 可恢复演示剧本。
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

CST = timezone(timedelta(hours=8))

# 演示剧本里的固定时间，保证在途帧与修订生效时刻可比较。
SEED_BASE = datetime(2026, 11, 27, 9, 0, 0, tzinfo=CST)
CATALOG_EFFECTIVE = datetime(2026, 11, 1, 0, 0, 0, tzinfo=CST)


def _now() -> datetime:
    return datetime.now(CST)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


class InboundApprovalService(BaseModuleService):
    """入站核准单领域服务，同时持有型号目录、设备目录与时序采样记录。"""

    MODULE = "inbound_approval"
    ENTITY = "入站核准单"
    OPERATION_TERM = "核准"
    LIST_FIELDS = [
        "核准单号", "设备编号", "设备型号", "协议类型", "报文帧号",
        "温度实测值", "压力实测值", "准入目录", "创建时间",
    ]
    REQUIRED_FIELDS: list[str] = []  # 通用登记入口已停用，帧只能走 /frames 入站
    STATUS_ORDER = ["待核准", "修订待核对", "已入站", "已驳回"]
    ACTION_RULES = {
        "核对修订": "修订待核对",
        "确认准入": "已入站",
    }
    NEGATIVE_ACTIONS: list[str] = []

    def __init__(self) -> None:
        self.catalogs: dict[str, dict[str, Any]] = {}
        self.devices: dict[str, dict[str, Any]] = {}
        self.orders: list[dict[str, Any]] = []
        self.samples: list[dict[str, Any]] = []
        self._order_seq = 0
        self._frame_seq = 0
        self._sample_seq = 0
        self.reset_demo()

    # ------------------------------------------------------------------
    # 演示剧本初始化
    # ------------------------------------------------------------------
    def reset_demo(self) -> dict[str, Any]:
        """恢复 T/TP 双型号、共用协议与两张在途核准单的演示初始状态。"""
        self.catalogs = {
            "T": {
                "model": "T",
                "model_name": "T 型温度传感器",
                "revisions": [
                    {
                        "rev": "T-v1",
                        "qualified_fields": ["温度"],
                        "effective_at": _iso(CATALOG_EFFECTIVE),
                        "status": "已生效",
                        "change_note": "初版目录，仅准入温度字段",
                    },
                ],
            },
            "TP": {
                "model": "TP",
                "model_name": "TP 型温压传感器",
                "revisions": [
                    {
                        "rev": "TP-v1",
                        "qualified_fields": ["温度"],
                        "effective_at": _iso(CATALOG_EFFECTIVE),
                        "status": "已生效",
                        "change_note": "初版目录，仅准入温度字段",
                    },
                    {
                        "rev": "TP-v2",
                        "qualified_fields": ["温度", "压力"],
                        "effective_at": None,
                        "status": "修订草案",
                        "change_note": "拟新增压力字段资格，尚未生效",
                    },
                ],
            },
        }
        self.devices = {
            "DEV-T-01": {
                "device_id": "DEV-T-01",
                "model": "T",
                "protocol": "Modbus-RTU 通用协议",
                "device_name": "T 型测温终端 01",
            },
            "DEV-TP-01": {
                "device_id": "DEV-TP-01",
                "model": "TP",
                "protocol": "Modbus-RTU 通用协议",
                "device_name": "TP 型温压终端 01",
            },
        }
        self.orders = []
        self.samples = []
        self._order_seq = 0
        self._frame_seq = 1000
        self._sample_seq = 0

        # 两型设备各发一帧：温度 18、压力 102；帧均已解析、尚未入站。
        self.ingest_frame(
            "DEV-T-01",
            {"温度": 18, "压力": 102},
            received_at=SEED_BASE,
            raw_hex="01 03 04 00 12 00 66 B9 C2",
        )
        self.ingest_frame(
            "DEV-TP-01",
            {"温度": 18, "压力": 102},
            received_at=SEED_BASE + timedelta(minutes=5),
            raw_hex="02 03 04 00 12 00 66 7A 0D",
        )
        self._sync_store()
        return {"ok": True, "message": "入站核准演示数据已重置", "orders": len(self.orders)}

    # ------------------------------------------------------------------
    # 型号目录
    # ------------------------------------------------------------------
    def effective_revision(self, model: str, at: datetime) -> dict[str, Any] | None:
        """返回指定时刻真正生效的型号目录修订（草案不计入）。"""
        catalog = self.catalogs.get(model)
        if catalog is None:
            return None
        effective = [
            rev for rev in catalog["revisions"]
            if rev["status"] == "已生效"
            and rev["effective_at"] is not None
            and datetime.fromisoformat(rev["effective_at"]) <= at
        ]
        if not effective:
            return None
        return max(effective, key=lambda rev: datetime.fromisoformat(rev["effective_at"]))

    def draft_revision(self, model: str) -> dict[str, Any] | None:
        catalog = self.catalogs.get(model)
        if catalog is None:
            return None
        drafts = [rev for rev in catalog["revisions"] if rev["status"] == "修订草案"]
        return drafts[0] if drafts else None

    def publish_revision(self, model: str, rev_id: str) -> dict[str, Any]:
        """发布型号目录修订；只影响发布后的新帧，在途帧的冻结判定不被改写。"""
        catalog = self.catalogs.get(model)
        if catalog is None:
            return {"ok": False, "message": f"型号 {model} 的目录不存在"}
        target = next((rev for rev in catalog["revisions"] if rev["rev"] == rev_id), None)
        if target is None:
            return {"ok": False, "message": f"目录修订 {rev_id} 不存在"}
        if target["status"] == "已生效":
            return {"ok": False, "message": f"目录修订 {rev_id} 已生效，无需重复发布"}

        effective_at = _iso(_now())
        target["status"] = "已生效"
        target["effective_at"] = effective_at

        # 在途核准单标注冲突：真正准入目录仍是帧到达时的旧版，压力等字段仍需核对。
        affected = []
        for order in self.orders:
            if order["device"]["model"] != model or order["status"] == "已入站":
                continue
            order["revision"] = {
                **order.get("revision", {}),
                "published_rev": rev_id,
                "published_at": effective_at,
                "admitted_rev": order["admitted_catalog"]["rev"],
                "recheck_fields": [
                    decision["field"]
                    for decision in order["field_decisions"]
                    if decision["decision"] == "拒绝"
                    and decision["field"] in target["qualified_fields"]
                ],
                "notice": (
                    f"修订 {rev_id} 已生效；本单在途帧仍按真正准入目录 "
                    f"{order['admitted_catalog']['rev']} 冻结判定，可按修订重核或等待新帧"
                ),
            }
            order["timeline"].append({
                "at": effective_at,
                "event": "型号修订生效",
                "detail": (
                    f"型号 {model} 目录 {rev_id} 生效；本单冻结目录 "
                    f"{order['admitted_catalog']['rev']} 不变，待核对字段："
                    f"{'、'.join(order['revision']['recheck_fields']) or '无'}"
                ),
            })
            affected.append(order["order_id"])
        self._sync_store()
        return {
            "ok": True,
            "message": f"型号 {model} 目录修订 {rev_id} 已生效，新帧将按修订内容审核",
            "effective_at": effective_at,
            "affected_orders": affected,
        }

    def catalog_overview(self) -> list[dict[str, Any]]:
        result = []
        for catalog in self.catalogs.values():
            result.append({
                "model": catalog["model"],
                "model_name": catalog["model_name"],
                "revisions": [dict(rev) for rev in catalog["revisions"]],
            })
        return result

    # ------------------------------------------------------------------
    # 帧入站与字段资格判定
    # ------------------------------------------------------------------
    def ingest_frame(
        self,
        device_id: str,
        values: dict[str, Any],
        *,
        received_at: datetime | None = None,
        raw_hex: str | None = None,
    ) -> dict[str, Any]:
        """接收一帧已解析报文并生成入站核准单。

        字段资格完全按发报设备的实际型号目录在帧到达时刻的生效修订判定，
        判定结果（含目录快照）随核准单冻结，后续目录修订不会偷偷改写在途帧。
        """
        device = self.devices.get(device_id)
        if device is None:
            return {"ok": False, "message": f"设备 {device_id} 未在设备目录登记"}
        if not values:
            return {"ok": False, "message": "报文中没有可审核的字段"}

        arrived = received_at or _now()
        revision = self.effective_revision(device["model"], arrived)
        if revision is None:
            return {"ok": False, "message": f"型号 {device['model']} 在 {_iso(arrived)} 无生效目录"}

        self._order_seq += 1
        self._frame_seq += 1
        order_id = f"INB-{self._order_seq:04d}"
        frame_id = f"FRM-{device['model']}-{self._frame_seq}"
        parsed = {field: value for field, value in values.items() if value is not None}

        decisions, rejected_evidence = self._build_decisions(
            device=device, revision=revision, parsed=parsed, decided_at=arrived,
        )
        draft = self.draft_revision(device["model"])
        revision_info = {
            "admitted_rev": revision["rev"],
            "draft_rev": draft["rev"] if draft else None,
            "draft_fields": list(draft["qualified_fields"]) if draft else [],
            "published_rev": None,
            "recheck_fields": [],
            "notice": self._revision_notice(device["model"], revision, draft),
        }

        order = {
            "order_id": order_id,
            "frame_id": frame_id,
            "device": dict(device),
            "protocol": device["protocol"],
            "raw_hex": raw_hex or self._pseudo_hex(parsed),
            "received_at": _iso(arrived),
            "parsed_fields": dict(parsed),
            "admitted_catalog": {
                "model": device["model"],
                "rev": revision["rev"],
                "qualified_fields": list(revision["qualified_fields"]),
                "effective_at": revision["effective_at"],
            },
            "field_decisions": decisions,
            "rejected_evidence": rejected_evidence,
            "revision": revision_info,
            "sampled_fields": [],
            "status": "待核准",
            "pending": True,
            "abnormal": bool(rejected_evidence),
            "timeline": [{
                "at": _iso(arrived),
                "event": "帧已解析待入站",
                "detail": (
                    f"帧 {frame_id} 按型号 {device['model']} 生效目录 "
                    f"{revision['rev']} 完成字段资格判定"
                ),
            }],
        }
        self.orders.append(order)
        self._sync_store()
        return {"ok": True, "message": f"入站核准单 {order_id} 已生成", "order": order}

    def _build_decisions(
        self,
        *,
        device: dict[str, Any],
        revision: dict[str, Any],
        parsed: dict[str, Any],
        decided_at: datetime,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """逐字段判定资格，并为拒绝字段冻结实测值与型号目录快照。"""
        decisions: list[dict[str, Any]] = []
        evidence: list[dict[str, Any]] = []
        qualified = set(revision["qualified_fields"])
        # 同协议其它型号的资格只用于提示，绝不参与本机判定。
        peer_models = [
            model for model, info in self.catalogs.items()
            if model != device["model"]
            and any(rev["status"] == "已生效" for rev in info["revisions"])
        ]

        for field, actual_value in parsed.items():
            allowed = field in qualified
            snapshot = {
                "model": device["model"],
                "catalog_rev": revision["rev"],
                "qualified_fields": list(revision["qualified_fields"]),
                "effective_at": revision["effective_at"],
                "decided_at": _iso(decided_at),
            }
            if allowed:
                basis = (
                    f"发报设备实际型号 {device['model']} 的准入目录 "
                    f"{revision['rev']} 已登记字段「{field}」，准予入站"
                )
            else:
                peer_note = (
                    f"；同协议型号 {'、'.join(peer_models)} 的字段资格不向本机放行"
                    if peer_models else ""
                )
                basis = (
                    f"发报设备实际型号 {device['model']} 的准入目录 "
                    f"{revision['rev']} 未登记字段「{field}」，拒绝入站{peer_note}"
                )
            decision = {
                "field": field,
                "actual_value": actual_value,
                "decision": "允许" if allowed else "拒绝",
                "catalog_rev": revision["rev"],
                "catalog_snapshot": snapshot,
                "basis": basis,
                "decided_at": _iso(decided_at),
            }
            decisions.append(decision)
            if not allowed:
                evidence.append({
                    "field": field,
                    "actual_value": actual_value,
                    "reason": basis,
                    "catalog_snapshot": deepcopy(snapshot),
                })
        return decisions, evidence

    def _revision_notice(
        self,
        model: str,
        admitted: dict[str, Any],
        draft: dict[str, Any] | None,
    ) -> str:
        if draft is None:
            return (
                f"当前无待发布修订；真正准入目录为 {model} {admitted['rev']}"
            )
        extra = [
            field for field in draft["qualified_fields"]
            if field not in admitted["qualified_fields"]
        ]
        return (
            f"核准期间型号 {model} 存在修订草案 {draft['rev']}；真正准入目录仍为 "
            f"{admitted['rev']}，仍需核对字段：{'、'.join(extra) or '无'}"
        )

    @staticmethod
    def _pseudo_hex(parsed: dict[str, Any]) -> str:
        parts = ["AA"]
        for value in parsed.values():
            try:
                parts.append(f"{int(value):04X}")
            except (TypeError, ValueError):
                parts.append("0000")
        return " ".join(parts)

    # ------------------------------------------------------------------
    # 核准动作
    # ------------------------------------------------------------------
    def review_revision(self, order_id: str) -> dict[str, Any]:
        """维护员核对修订冲突：标注已核对，真正准入目录保持不变。"""
        order = self._find_order(order_id)
        if order is None:
            return {"ok": False, "message": f"入站核准单 {order_id} 不存在"}
        if order["status"] == "已入站":
            return {"ok": False, "message": "核准单已入站，不能再核对修订"}
        revision = order["revision"]
        if not revision.get("draft_rev") and not revision.get("published_rev"):
            return {"ok": False, "message": "该核准单没有待核对的型号修订"}
        order["status"] = "修订待核对"
        order["timeline"].append({
            "at": _iso(_now()),
            "event": "维护员核对修订",
            "detail": (
                f"已核对修订信息；真正准入目录仍为 {revision['admitted_rev']}，"
                f"待核对字段：{'、'.join(revision['recheck_fields']) or '无'}"
            ),
        })
        self._sync_store()
        return {"ok": True, "message": "修订冲突已核对，准入目录未变更", "order": order}

    def confirm_order(self, order_id: str) -> dict[str, Any]:
        """确认准入：仅对判定为允许的字段采样，拒绝证据原样保留。"""
        order = self._find_order(order_id)
        if order is None:
            return {"ok": False, "message": f"入站核准单 {order_id} 不存在"}
        if order["status"] == "已入站":
            return {"ok": False, "message": "核准单已入站，请勿重复确认"}

        written = []
        for decision in order["field_decisions"]:
            if decision["decision"] != "允许":
                continue
            if decision["field"] in order["sampled_fields"]:
                continue
            self._sample_seq += 1
            sample = {
                "sample_id": f"TS-{self._sample_seq:05d}",
                "device_id": order["device"]["device_id"],
                "model": order["device"]["model"],
                "field": decision["field"],
                "value": decision["actual_value"],
                "qualification_rev": decision["catalog_rev"],
                "qualification_basis": decision["basis"],
                "source_order": order["order_id"],
                "source_frame": order["frame_id"],
                "sampled_at": _iso(_now()),
            }
            self.samples.append(sample)
            order["sampled_fields"].append(decision["field"])
            written.append(sample)

        rejected = [d["field"] for d in order["field_decisions"] if d["decision"] == "拒绝"]
        order["status"] = "已入站"
        order["pending"] = False
        order["timeline"].append({
            "at": _iso(_now()),
            "event": "确认准入",
            "detail": (
                f"按准入目录 {order['admitted_catalog']['rev']} 写入字段："
                f"{'、'.join(order['sampled_fields']) or '无'}；"
                f"拒绝字段保留证据：{'、'.join(rejected) or '无'}"
            ),
        })
        self._sync_store()
        return {
            "ok": True,
            "message": (
                f"核准单 {order_id} 已入站，时序采样 {len(written)} 条；"
                f"拒绝字段 {len(rejected)} 个，证据已留存"
            ),
            "order": order,
            "samples": written,
        }

    def recheck_with_revision(self, order_id: str) -> dict[str, Any]:
        """修订生效后对在途帧按新目录重新核对（显式动作，不自动改写旧判定）。"""
        order = self._find_order(order_id)
        if order is None:
            return {"ok": False, "message": f"入站核准单 {order_id} 不存在"}
        if order["status"] == "已入站":
            return {"ok": False, "message": "核准单已入站，请通过新帧应用修订内容"}
        model = order["device"]["model"]
        latest = self.effective_revision(model, _now())
        if latest is None or latest["rev"] == order["admitted_catalog"]["rev"]:
            return {"ok": False, "message": "没有已生效的更新目录可用于重新核对"}

        arrived = datetime.fromisoformat(order["received_at"])
        decisions, evidence = self._build_decisions(
            device=order["device"],
            revision=latest,
            parsed=order["parsed_fields"],
            decided_at=arrived,
        )
        order["field_decisions"] = decisions
        order["rejected_evidence"] = evidence
        order["admitted_catalog"] = {
            "model": model,
            "rev": latest["rev"],
            "qualified_fields": list(latest["qualified_fields"]),
            "effective_at": latest["effective_at"],
        }
        order["revision"]["admitted_rev"] = latest["rev"]
        order["revision"]["recheck_fields"] = []
        order["revision"]["notice"] = f"已按生效修订 {latest['rev']} 重新核对全部字段"
        order["abnormal"] = bool(evidence)
        order["timeline"].append({
            "at": _iso(_now()),
            "event": "按修订重新核对",
            "detail": f"在途帧改按目录 {latest['rev']} 重新判定字段资格",
        })
        self._sync_store()
        return {"ok": True, "message": f"已按修订 {latest['rev']} 重新核对", "order": order}

    # ------------------------------------------------------------------
    # 查询投影
    # ------------------------------------------------------------------
    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = [self._projection(order) for order in self.orders]
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword:
            rows = [
                row for row in rows
                if keyword.casefold() in str(row.get("核准单号", "")).casefold()
            ]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        if 1 <= entry_id <= len(self.orders):
            return self._projection(self.orders[entry_id - 1])
        return None

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        return None, []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        return None, "请打开入站核准单详情页执行核对修订、确认准入等专属动作"

    def detail(self, order_id: str) -> dict[str, Any] | None:
        order = self._find_order(order_id)
        if order is None:
            return None
        result = deepcopy(order)
        result["related_samples"] = [
            dict(sample) for sample in self.samples
            if sample["source_order"] == order_id
        ]
        return result

    def sample_list(self, device_id: str | None = None) -> list[dict[str, Any]]:
        if device_id:
            return [dict(sample) for sample in self.samples if sample["device_id"] == device_id]
        return [dict(sample) for sample in self.samples]

    def _projection(self, order: dict[str, Any]) -> dict[str, Any]:
        parsed = order["parsed_fields"]
        return {
            "id": self.orders.index(order) + 1,
            "status": order["status"],
            "pending": order["pending"],
            "abnormal": order["abnormal"],
            "核准单号": order["order_id"],
            "设备编号": order["device"]["device_id"],
            "设备型号": order["device"]["model"],
            "协议类型": order["protocol"],
            "报文帧号": order["frame_id"],
            "温度实测值": parsed.get("温度", "—"),
            "压力实测值": parsed.get("压力", "—"),
            "准入目录": order["admitted_catalog"]["rev"],
            "创建时间": order["received_at"],
        }

    def _find_order(self, order_id: str) -> dict[str, Any] | None:
        return next((order for order in self.orders if order["order_id"] == order_id), None)

    def _sync_store(self) -> None:
        """把扁平投影同步进通用仓库，让运营概览与导出仍能统计本模块。"""
        store.rows(self.MODULE).clear()
        store.rows(self.MODULE).extend(self._projection(order) for order in self.orders)


inbound_service = InboundApprovalService()
