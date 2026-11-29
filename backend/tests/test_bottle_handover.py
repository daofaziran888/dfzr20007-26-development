"""Tests for bottle handover under restore_check (验收报告瓶样交接)."""
from __future__ import annotations

A9 = "GV-A9"
B7 = "GV-B7"


def _submit(client, **values):
    values.setdefault("report_id", A9)
    return client.post("/api/bottle-handovers", json={"values": values}).json()


def _act(client, handover_id, action, **values):
    return client.post(
        f"/api/bottle-handovers/{handover_id}/actions",
        json={"action": action, **values},
    ).json()


def _retests(client, report_id: int):
    items = client.get(f"/api/water_quality?size=200").json()["items"]
    return [row for row in items if row.get("_restore_check_id") == report_id]


class TestHandoverRegistration:
    def test_initial_handover_creates_one_retest(self, client):
        result = _submit(client, bottle_no="K2", seal_no="S-901", request_id="req-1")
        assert result["ok"] is True
        assert result["retest_created"] is True
        assert result["handover"]["状态"] == "待核对"
        assert result["handover"]["瓶号"] == "K2"
        assert result["retest"]["可读数"] is False

    def test_retry_same_request_returns_original(self, client):
        first = _submit(client, bottle_no="K2", seal_no="S-901", request_id="req-1")
        retry = _submit(client, bottle_no="K2", seal_no="S-901", request_id="req-1")
        assert retry["replayed"] is True
        assert retry["handover"]["id"] == first["handover"]["id"]
        assert retry["retest"]["id"] == first["retest"]["id"]
        assert len(_retests(client, 4)) == 1

    def test_same_bottle_without_request_id_is_retry(self, client):
        first = _submit(client, bottle_no="K2", seal_no="S-901")
        again = _submit(client, bottle_no="K2", seal_no="S-901")
        assert again["replayed"] is True
        assert again["handover"]["id"] == first["handover"]["id"]
        assert len(_retests(client, 4)) == 1

    def test_missing_seal_is_rejected(self, client):
        result = _submit(client, bottle_no="K2")
        assert result["ok"] is False
        assert "铅封" in result["message"]

    def test_two_reports_can_each_register_k2(self, client):
        _submit(client, report_id=A9, bottle_no="K2", seal_no="S-901")
        _submit(client, report_id=B7, bottle_no="K2", seal_no="S-702")
        reports = client.get("/api/bottle-handovers/reports-with-k2").json()
        names = {entry["报告登记号"] for entry in reports["items"]}
        assert {"REST-0004", "REST-0005"}.issubset(names)

    def test_generic_module_route_does_not_shadow_handover(self, client):
        response = client.get("/api/bottle-handovers")
        assert response.status_code == 200
        assert "items" in response.json()

    def test_overview_still_has_eighteen_modules(self, client):
        _submit(client, bottle_no="K2", seal_no="S-901")
        assert len(client.get("/api/overview").json()["modules"]) == 18


class TestSealCheckAndClaim:
    def test_wrong_seal_marks_unsendable(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901")["handover"]
        result = _act(client, handover["id"], "核对铅封", seal_no="S-999")
        assert result["ok"] is True
        assert result["sendable"] is False
        assert result["handover"]["状态"] == "不可送测"
        assert client.get("/api/bottle-handovers/claimable").json()["total"] == 0

    def test_matching_seal_makes_bottle_claimable(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901")["handover"]
        result = _act(
            client, handover["id"], "核对铅封",
            seal_no="S-901", receipt_no=handover["回执编号"],
        )
        assert result["sendable"] is True
        claimable = client.get("/api/bottle-handovers/claimable").json()
        assert [entry["瓶号"] for entry in claimable["items"]] == ["K2"]

    def test_mismatched_receipt_blocks_testing(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901")["handover"]
        result = _act(client, handover["id"], "核对铅封", seal_no="S-901", receipt_no="BHR-9999")
        assert result["sendable"] is False
        assert "回执" in result["message"]

    def test_cannot_claim_before_seal_check(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901")["handover"]
        result = _act(client, handover["id"], "领瓶", claimant="检验员")
        assert result["ok"] is False
        assert "核对铅封" in result["message"]

    def test_claim_after_seal_check(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901")["handover"]
        _act(client, handover["id"], "核对铅封", seal_no="S-901")
        result = _act(client, handover["id"], "领瓶", claimant="检验员")
        assert result["ok"] is True
        assert result["handover"]["状态"] == "已领瓶"
        assert result["handover"]["领瓶回执"].startswith("CLAIM-")


class TestCorrectionRetestUniqueness:
    def _read_k2(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901", request_id="req-1")["handover"]
        _act(client, handover["id"], "核对铅封", seal_no="S-901")
        _act(client, handover["id"], "领瓶", claimant="实验员")
        _act(client, handover["id"], "读数", **{"pH值": "7.1", "氨氮浓度": "0.30"})
        return handover

    def test_correction_requires_kind_and_reason(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901")["handover"]
        no_kind = _submit(client, bottle_no="K3", seal_no="S-903", previous_bottle_no="K2",
                          correction_reason="笔误")
        assert no_kind["ok"] is False
        no_reason = _submit(client, bottle_no="K3", seal_no="S-903", previous_bottle_no="K2",
                            correction_kind="编号笔误")
        assert no_reason["ok"] is False
        assert "原因" in no_reason["message"]
        assert handover["id"]

    def test_misentry_correction_reuses_same_physical_bottle(self, client):
        k2 = self._read_k2(client)
        result = _submit(
            client, bottle_no="K3", seal_no="S-903", previous_bottle_no="K2",
            correction_kind="编号笔误",
            correction_reason="初录把K3误记为K2，原封条与双人交样单证明是同一实物",
            request_id="req-2",
        )
        assert result["ok"] is True
        assert result["retest_created"] is False
        assert _retests(client, 4)[0]["_physical_bottle_id"] == "4-K2"
        readable = [row for row in _retests(client, 4) if row.get("可读数")]
        assert len(readable) == 1
        assert result["handover"]["更正类型"] == "编号笔误"
        assert result["handover"]["更正原因"]
        # 原 K2 交接单不能删除，应保留并标注已归档；重新读取才能看到最新状态。
        original = client.get(f"/api/bottle-handovers/{k2['id']}").json()["handover"]
        assert original["状态"] == "已归档"
        assert original["瓶号"] == "K2"

    def test_archiving_keeps_original_report_k2_and_result(self, client):
        self._read_k2(client)
        result = _submit(
            client, bottle_no="K3", seal_no="S-903", previous_bottle_no="K2",
            correction_kind="编号笔误", correction_reason="初录笔误",
            request_id="req-2",
        )
        archived = result["handover"]["归档保留"]
        assert archived["修复报告"] == "REST-0004"
        assert archived["原瓶号"] == "K2"
        assert "7.1" in archived["读数"]

        archive = client.post("/api/bottle-handovers/archive", json={"report_id": A9}).json()
        assert archive["ok"] is True
        snapshot = [s for s in archive["snapshots"] if s["原瓶号"] == "K2"]
        assert snapshot, "归档必须保留 K2 的原始记录"
        assert snapshot[0]["读数"] == archived["读数"]

    def test_swap_bottle_gets_new_physical_retest(self, client):
        self._read_k2(client)
        result = _submit(
            client, bottle_no="K3", seal_no="S-903", previous_bottle_no="K2",
            correction_kind="换瓶复测", correction_reason="K2铅封破损，现场补交K3新瓶",
            request_id="req-2",
        )
        assert result["ok"] is True
        assert result["retest_created"] is True
        k2_readable = [r for r in _retests(client, 4) if r["_physical_bottle_id"] == "4-K2"]
        k3_readable = [r for r in _retests(client, 4) if r["_physical_bottle_id"] != "4-K2"]
        assert len(k2_readable) == 1
        assert len([r for r in k3_readable if r.get("可读数")]) == 0


class TestPendingCorrection:
    def _pending_handover(self, client):
        _submit(client, bottle_no="K2", seal_no="S-901", request_id="req-1")
        result = _submit(
            client, bottle_no="K3", seal_no="S-903", previous_bottle_no="K2",
            correction_kind="换瓶复测", correction_reason="K2封条破损，补交K3",
            request_id="req-2", **{"封条证据": "原封条S-903", "双人交样单": "GW-112"},
        )
        assert result["ok"] is True
        return result["handover"], result["retest"]

    def test_correction_carries_evidence_and_pending_signature(self, client):
        handover, _retest = self._pending_handover(client)
        assert handover["封条证据"] == "原封条S-903"
        assert handover["双人交样单"] == "GW-112"
        assert handover["登记号补正"]["状态"] == "待签"

    def test_pending_correction_blocks_reading_and_release(self, client):
        handover, _retest = self._pending_handover(client)
        _act(client, handover["id"], "核对铅封", seal_no="S-903")
        read = _act(client, handover["id"], "读数", **{"pH值": "7.0"})
        assert read["ok"] is False
        assert "补正" in read["message"]
        release = _act(client, handover["id"], "签发正式浓度", )
        assert release["ok"] is False
        assert "不得签发" in release["message"]

    def test_pending_correction_allows_claim_and_centrifuge(self, client):
        handover, _retest = self._pending_handover(client)
        claim = _act(client, handover["id"], "领瓶", claimant="实验员")
        assert claim["ok"] is True
        assert claim["handover"]["状态"] == "留样准备"
        prep = _act(client, handover["id"], "留样准备", **{"离心参数": "5000rpm/10min"})
        assert prep["ok"] is True
        assert prep["prep"]["离心参数"] == "5000rpm/10min"

    def test_reading_and_release_after_correction_signed(self, client):
        handover, _retest = self._pending_handover(client)
        _act(client, handover["id"], "核对铅封", seal_no="S-903")
        _act(client, handover["id"], "领瓶", claimant="实验员")
        sign = _act(client, handover["id"], "登记号补正", signer="委托核对人")
        assert sign["ok"] is True
        read = _act(client, handover["id"], "读数", **{"pH值": "7.0", "氨氮浓度": "0.28"})
        assert read["ok"] is True
        release = _act(client, handover["id"], "签发正式浓度", **{"正式浓度": "NH3-N 0.28mg/L"})
        assert release["ok"] is True
        assert release["official_concentration"] == "NH3-N 0.28mg/L"


class TestWrongDeliveryAndCancel:
    def test_return_wrong_delivery_records_location_and_reason(self, client):
        handover = _submit(client, report_id=B7, bottle_no="K2", seal_no="S-702")["handover"]
        _act(client, handover["id"], "核对铅封", seal_no="S-702")
        _act(client, handover["id"], "领瓶", claimant="检验员")
        result = _act(client, handover["id"], "送错退回", reason="瓶身标签与回执不符")
        assert result["ok"] is True
        assert result["return_info"]["退回处"].startswith("WT-2026-GW-B7")
        assert result["handover"]["状态"] == "已退回"
        reopened = client.post("/api/bottle-handovers/reopen", json={"report_id": B7}).json()
        assert reopened["ok"] is True
        assert reopened["returns"][0]["原因"] == "瓶身标签与回执不符"

    def test_return_requires_reason(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901")["handover"]
        result = _act(client, handover["id"], "送错退回")
        assert result["ok"] is False
        assert "原因" in result["message"]

    def test_cancel_from_original_commission_keeps_reusable_prep(self, client):
        _submit(client, bottle_no="K2", seal_no="S-901", request_id="req-1")
        handover = _submit(
            client, bottle_no="K3", seal_no="S-903", previous_bottle_no="K2",
            correction_kind="换瓶复测", correction_reason="K2封条破损，补交K3",
            request_id="req-2",
        )["handover"]
        _act(client, handover["id"], "核对铅封", seal_no="S-903")
        # 补正未签：实验台先领瓶做留样准备
        _act(client, handover["id"], "领瓶", claimant="实验员")
        _act(client, handover["id"], "留样准备", **{"离心参数": "5000rpm/10min"})
        # 再由验收岗从原委托取消本次送检
        result = _act(client, handover["id"], "取消送检", operator="验收岗",
                      reason="补正未签，从原委托取消")
        assert result["ok"] is True
        assert result["return_location"] == "WT-2026-GW-A9原委托验收端"
        assert result["reusable_prep"][0]["可随原委托续用"] is True
        assert result["reusable_prep"][0]["离心参数"] == "5000rpm/10min"

        resumed = client.post("/api/bottle-handovers/reopen", json={"report_id": A9}).json()
        assert resumed["ok"] is True
        assert resumed["reusable_prep"][0]["续用委托"] == "WT-2026-GW-A9"
        assert resumed["report"]["本次送检"] == "已从原委托取消"

    def test_cancelled_handover_cannot_be_claimed(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901")["handover"]
        _act(client, handover["id"], "核对铅封", seal_no="S-901")
        _act(client, handover["id"], "取消送检", operator="验收岗")
        result = _act(client, handover["id"], "领瓶", claimant="检验员")
        assert result["ok"] is False
        assert "已取消" in result["message"]

    def test_report_can_be_reentered_after_cancel(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901")["handover"]
        _act(client, handover["id"], "取消送检", operator="验收岗")
        reopened = client.post("/api/bottle-handovers/reopen", json={"report_id": A9}).json()
        assert reopened["ok"] is True
        assert reopened["report"]["可重新进入"] is True
        assert reopened["report"]["登记编号"] == "REST-0004"


class TestLabRefresh:
    def test_refresh_lists_receipts_per_bottle(self, client):
        _submit(client, report_id=A9, bottle_no="K2", seal_no="S-901")
        _submit(client, report_id=B7, bottle_no="K2", seal_no="S-702")
        result = client.post("/api/bottle-handovers/refresh", json={"report_id": A9}).json()
        assert result["ok"] is True
        assert len(result["receipts"]) == 1
        receipt = result["receipts"][0]
        assert receipt["瓶号"] == "K2"
        assert receipt["回执编号"].startswith("BHR-")
        assert receipt["复测记录ID"] is not None

    def test_refresh_only_touches_requested_report(self, client):
        _submit(client, report_id=A9, bottle_no="K2", seal_no="S-901")
        _submit(client, report_id=B7, bottle_no="K2", seal_no="S-702")
        before = len(_retests(client, 5))
        client.post("/api/bottle-handovers/refresh", json={"report_id": A9})
        assert len(_retests(client, 5)) == before


class TestHandoverSummarySurfaces:
    def test_cancel_records_return_location(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901")["handover"]
        _act(client, handover["id"], "核对铅封", seal_no="S-901")
        result = _act(client, handover["id"], "取消送检", operator="验收岗")
        assert result["handover"]["退回信息"]["退回处"] == "WT-2026-GW-A9原委托验收端"
        assert result["handover"]["退回信息"]["退回状态"] == "待退回"

    def test_summary_exposes_returns_and_reusable_prep(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901")["handover"]
        _act(client, handover["id"], "核对铅封", seal_no="S-901")
        _act(client, handover["id"], "领瓶", claimant="实验员")
        _act(client, handover["id"], "留样准备", **{"离心参数": "4000rpm/10min"})
        _act(client, handover["id"], "取消送检", operator="验收岗")
        summary = client.get(f"/api/bottle-handovers/summary?report_id={A9}").json()
        assert summary["returns"][0]["退回状态"] == "待退回"
        assert summary["reusable_prep"][0]["离心参数"] == "4000rpm/10min"
        assert summary["cancelled"][0]["状态"] == "已取消"

    def test_reopen_after_archive_is_rejected(self, client):
        _submit(client, bottle_no="K2", seal_no="S-901")
        client.post("/api/bottle-handovers/archive", json={"report_id": A9})
        result = client.post("/api/bottle-handovers/reopen", json={"report_id": A9}).json()
        assert result["ok"] is False
        assert "已归档" in result["message"]

    def test_report_level_action_via_handover_path(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901")["handover"]
        result = _act(client, handover["id"], "刷新水质检测")
        assert result["ok"] is True
        assert result["receipts"][0]["瓶号"] == "K2"

    def test_unknown_handover_returns_404(self, client):
        assert client.get("/api/bottle-handovers/999").status_code == 404


class TestNarrativeReplay:
    """按叙述把桂湾 A9 的交接再走一遍，确认每一步都留下可查证据。"""

    def _read_k2(self, client):
        handover = _submit(client, bottle_no="K2", seal_no="S-901", request_id="first")["handover"]
        _act(client, handover["id"], "核对铅封", seal_no="S-901")
        _act(client, handover["id"], "领瓶", claimant="实验员")
        _act(client, handover["id"], "读数", **{"pH值": "7.1", "氨氮浓度": "0.31"})
        return handover

    def test_retry_after_reading_does_not_add_readable_retest(self, client):
        self._read_k2(client)
        retry = _submit(client, bottle_no="K2", seal_no="S-901", request_id="first")
        assert retry["replayed"] is True
        readable = [row for row in _retests(client, 4) if row.get("可读数")]
        assert len(readable) == 1

    def test_after_correction_only_k3_is_claimable_in_a9(self, client):
        self._read_k2(client)
        k3 = _submit(
            client, bottle_no="K3", seal_no="S-903", previous_bottle_no="K2",
            correction_kind="编号笔误", correction_reason="初录误记",
            request_id="corr",
        )["handover"]
        assert k3["更正类型"] == "编号笔误"
        _act(client, k3["id"], "核对铅封", seal_no="S-903")
        claimable = client.get(f"/api/bottle-handovers/claimable?report_id={A9}").json()
        assert [row["瓶号"] for row in claimable["items"]] == ["K3"]
        assert client.get(f"/api/bottle-handovers/reports-with-k2?report_id={A9}").json()["total"] == 0

    def test_other_report_still_holds_k2(self, client):
        self._read_k2(client)
        _submit(client, report_id=B7, bottle_no="K2", seal_no="S-702", request_id="b7")
        _submit(
            client, bottle_no="K3", seal_no="S-903", previous_bottle_no="K2",
            correction_kind="编号笔误", correction_reason="初录误记", request_id="corr",
        )
        assert client.get(f"/api/bottle-handovers/reports-with-k2?report_id={B7}").json()["total"] == 1

    def test_swap_bottle_must_state_kind_and_keep_reason(self, client):
        self._read_k2(client)
        result = _submit(
            client, bottle_no="K3", seal_no="S-903", previous_bottle_no="K2",
            correction_kind="换瓶复测", correction_reason="K2铅封破损，现场补交K3",
            request_id="corr",
        )
        assert result["ok"] is True
        assert result["handover"]["更正类型"] == "换瓶复测"
        assert result["handover"]["更正原因"] == "K2铅封破损，现场补交K3"
        assert result["retest"]["更正类型"] == "换瓶复测"
        # 不同实物瓶各有一张复测，不会互相覆盖
        physicals = {row["_physical_bottle_id"] for row in _retests(client, 4)}
        assert len(physicals) == 2
