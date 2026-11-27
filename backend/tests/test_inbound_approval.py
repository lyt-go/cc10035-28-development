"""入站核准端到端测试：型号目录字段资格、在途帧冻结、修订冲突与时序采样。

覆盖需求剧本：
- T 型与 TP 型各发温度 18、压力 102，T 只有温度资格，压力拒绝并留存证据；
- TP 压力资格修订与在途报文冲突：帧已解析未入站，冻结旧目录判定；
- 工作台继续处理：首次记录使用的资格与实际采样结果相符；
- 修订生效后的新帧才按修订处理；再发 TP 帧只写温度（修订仍草案时）；
- T 的资格不受 TP 修订影响。
"""
from __future__ import annotations

from datetime import timedelta

from app.services.inbound_approval import SEED_BASE, inbound_service


def setup_function() -> None:
    inbound_service.reset_demo()


def _order(order_id: str) -> dict:
    detail = inbound_service.detail(order_id)
    assert detail is not None
    return detail


def test_seed_orders_freeze_judgement_by_sender_model_catalog() -> None:
    """两台设备同协议同帧内容，但资格只按各自实际型号目录判定。"""
    items, total = inbound_service.list_entries()
    assert total == 2

    t_order = _order("INB-0001")
    tp_order = _order("INB-0002")

    assert t_order["device"]["device_id"] == "DEV-T-01"
    assert t_order["device"]["model"] == "T"
    assert t_order["protocol"] == tp_order["protocol"]  # 共用同一协议
    assert t_order["status"] == "待核准"

    # 两帧的实测值完全一致。
    for order in (t_order, tp_order):
        assert order["parsed_fields"] == {"温度": 18, "压力": 102}

    t_by_field = {d["field"]: d for d in t_order["field_decisions"]}
    tp_by_field = {d["field"]: d for d in tp_order["field_decisions"]}

    # 温度合法时继续处理温度；两型温度均获准。
    assert t_by_field["温度"]["decision"] == "允许"
    assert tp_by_field["温度"]["decision"] == "允许"
    assert t_by_field["温度"]["actual_value"] == 18

    # T 与 TP 的 v1 目录均未登记压力，压力一律拒绝。
    assert t_by_field["压力"]["decision"] == "拒绝"
    assert tp_by_field["压力"]["decision"] == "拒绝"

    # 拒绝证据保留实际值与当时用于判定的型号目录快照。
    rejected = t_order["rejected_evidence"]
    assert len(rejected) == 1
    evidence = rejected[0]
    assert evidence["field"] == "压力"
    assert evidence["actual_value"] == 102
    assert evidence["catalog_snapshot"]["model"] == "T"
    assert evidence["catalog_snapshot"]["catalog_rev"] == "T-v1"
    assert "压力" not in evidence["catalog_snapshot"]["qualified_fields"]
    assert "T" in evidence["reason"]
    # 不能因为另一个型号（TP）将来兼容压力就给本机压力放行。
    assert "不向本机放行" in evidence["reason"]


def test_tp_revision_conflict_keeps_inflight_frame_frozen() -> None:
    """TP-v2 压力修订与在途帧冲突：页面须标明真正准入目录与待核对字段。"""
    tp_order = _order("INB-0002")

    # 修订仍为草案时，详情页已标明真正准入目录和仍需核对的字段。
    assert tp_order["admitted_catalog"]["rev"] == "TP-v1"
    assert tp_order["revision"]["draft_rev"] == "TP-v2"
    assert tp_order["revision"]["admitted_rev"] == "TP-v1"
    assert "压力" in tp_order["revision"]["notice"]

    result = inbound_service.publish_revision("TP", "TP-v2")
    assert result["ok"] is True
    assert "INB-0002" in result["affected_orders"]

    tp_order = _order("INB-0002")
    # 在途帧已解析未入站：冻结判定不变，真正准入目录仍是 TP-v1。
    assert tp_order["admitted_catalog"]["rev"] == "TP-v1"
    assert tp_order["revision"]["published_rev"] == "TP-v2"
    assert tp_order["revision"]["admitted_rev"] == "TP-v1"
    assert tp_order["revision"]["recheck_fields"] == ["压力"]
    pressure = next(d for d in tp_order["field_decisions"] if d["field"] == "压力")
    assert pressure["decision"] == "拒绝"
    assert pressure["catalog_rev"] == "TP-v1"
    assert tp_order["abnormal"] is True

    # 维护员核对修订：状态推进，但准入目录不改变。
    review = inbound_service.review_revision("INB-0002")
    assert review["ok"] is True
    tp_order = _order("INB-0002")
    assert tp_order["status"] == "修订待核对"
    assert tp_order["admitted_catalog"]["rev"] == "TP-v1"
    assert any(item["event"] == "型号修订生效" for item in tp_order["timeline"])
    assert any(item["event"] == "维护员核对修订" for item in tp_order["timeline"])


def test_confirm_writes_only_qualified_fields_and_matches_record() -> None:
    """从工作台继续处理：首次采样记录的资格与实际结果相符。"""
    # 先确认 T 型核准单。
    result = inbound_service.confirm_order("INB-0001")
    assert result["ok"] is True
    t_order = _order("INB-0001")
    assert t_order["status"] == "已入站"
    assert t_order["sampled_fields"] == ["温度"]

    samples = inbound_service.sample_list()
    assert len(samples) == 1
    sample = samples[0]
    assert sample["device_id"] == "DEV-T-01"
    assert sample["field"] == "温度"
    assert sample["value"] == 18
    # 首次记录使用的资格目录与实际写入结果相符。
    assert sample["qualification_rev"] == "T-v1"
    assert sample["source_order"] == "INB-0001"

    # 压力没有时序值，但实测值 102 与目录快照仍在拒绝证据里。
    assert all(item["field"] != "压力" for item in samples)
    evidence = t_order["rejected_evidence"][0]
    assert evidence["actual_value"] == 102
    assert evidence["catalog_snapshot"]["catalog_rev"] == "T-v1"

    # TP 在途单（修订草案尚未生效）确认后同样只写温度。
    result = inbound_service.confirm_order("INB-0002")
    assert result["ok"] is True
    tp_order = _order("INB-0002")
    assert tp_order["sampled_fields"] == ["温度"]
    tp_samples = inbound_service.sample_list("DEV-TP-01")
    assert len(tp_samples) == 1
    assert tp_samples[0]["field"] == "温度"
    assert tp_samples[0]["qualification_rev"] == "TP-v1"
    assert tp_order["rejected_evidence"][0]["field"] == "压力"


def test_new_frame_after_revision_uses_revised_catalog() -> None:
    """修订生效后的新帧按修订内容处理：TP 新帧温度与压力均获准。"""
    inbound_service.publish_revision("TP", "TP-v2")
    frame = inbound_service.ingest_frame(
        "DEV-TP-01", {"温度": 18, "压力": 102},
        received_at=SEED_BASE + timedelta(hours=2),
    )
    assert frame["ok"] is True
    new_order_id = frame["order"]["order_id"]
    new_order = _order(new_order_id)
    assert new_order["admitted_catalog"]["rev"] == "TP-v2"
    decisions = {d["field"]: d for d in new_order["field_decisions"]}
    assert decisions["温度"]["decision"] == "允许"
    assert decisions["压力"]["decision"] == "允许"
    assert new_order["rejected_evidence"] == []
    assert new_order["abnormal"] is False

    inbound_service.confirm_order(new_order_id)
    tp_samples = inbound_service.sample_list("DEV-TP-01")
    fields = {item["field"] for item in tp_samples}
    assert fields == {"温度", "压力"}
    pressure_sample = next(item for item in tp_samples if item["field"] == "压力")
    assert pressure_sample["value"] == 102
    assert pressure_sample["qualification_rev"] == "TP-v2"


def test_resend_tp_frame_before_revision_only_samples_temperature() -> None:
    """再发 TP 帧（修订仍草案）只写温度；T 的资格不受 TP 修订影响。"""
    frame = inbound_service.ingest_frame(
        "DEV-TP-01", {"温度": 18, "压力": 102},
        received_at=SEED_BASE + timedelta(hours=1),
    )
    new_order_id = frame["order"]["order_id"]
    new_order = _order(new_order_id)
    assert new_order["admitted_catalog"]["rev"] == "TP-v1"  # 草案不提前生效
    decisions = {d["field"]: d for d in new_order["field_decisions"]}
    assert decisions["温度"]["decision"] == "允许"
    assert decisions["压力"]["decision"] == "拒绝"

    inbound_service.confirm_order(new_order_id)
    tp_samples = inbound_service.sample_list("DEV-TP-01")
    assert [item["field"] for item in tp_samples] == ["温度"]

    # TP 的修订活动不改变 T 的目录：T 再发同内容帧，压力依旧拒绝。
    inbound_service.publish_revision("TP", "TP-v2")
    t_frame = inbound_service.ingest_frame(
        "DEV-T-01", {"温度": 18, "压力": 102},
        received_at=SEED_BASE + timedelta(hours=3),
    )
    t_new = _order(t_frame["order"]["order_id"])
    assert t_new["admitted_catalog"]["rev"] == "T-v1"
    t_decisions = {d["field"]: d for d in t_new["field_decisions"]}
    assert t_decisions["温度"]["decision"] == "允许"
    assert t_decisions["压力"]["decision"] == "拒绝"
    assert t_new["rejected_evidence"][0]["catalog_snapshot"]["model"] == "T"


def test_recheck_inflight_frame_applies_revision_explicitly() -> None:
    """修订生效后维护员可显式按新目录重核在途帧，旧证据同步更新。"""
    inbound_service.publish_revision("TP", "TP-v2")
    result = inbound_service.recheck_with_revision("INB-0002")
    assert result["ok"] is True
    order = _order("INB-0002")
    assert order["admitted_catalog"]["rev"] == "TP-v2"
    decisions = {d["field"]: d for d in order["field_decisions"]}
    assert decisions["压力"]["decision"] == "允许"
    assert order["rejected_evidence"] == []
    assert any(item["event"] == "按修订重新核对" for item in order["timeline"])


def test_unknown_device_and_projection_consistency() -> None:
    """未登记设备拒绝入站；通用列表投影与仓库保持同步。"""
    result = inbound_service.ingest_frame("DEV-X-99", {"温度": 18})
    assert result["ok"] is False

    items, total = inbound_service.list_entries(filters={"设备编号": "DEV-T-01"})
    assert total == 1
    assert items[0]["设备型号"] == "T"
    assert items[0]["温度实测值"] == 18
    assert items[0]["压力实测值"] == 102
    assert items[0]["准入目录"] == "T-v1"

    from app.store import store
    assert len(store.rows("inbound_approval")) == 2
