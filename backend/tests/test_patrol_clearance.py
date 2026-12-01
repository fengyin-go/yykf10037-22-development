"""测试路段整组复查、通行核查联与交通发车核验。"""
from __future__ import annotations

import unittest

from app.services import patrol_clearance as pc
from app.services.patrol import PatrolService
from app.services.transport import TransportService
from app.store import store


class SegmentBatchTestCase(unittest.TestCase):
    def setUp(self) -> None:
        from app.seed import SEED_ROWS

        pc.reset_state()
        # 还原种子数据里的路段与车辆状态，保证每个用例从同一现场开始。
        for patrol_id in (5, 6):
            original = next(row for row in SEED_ROWS["patrol"] if row["id"] == patrol_id)
            current = store.find("patrol", patrol_id)
            current.clear()
            current.update(dict(original))
        for transport_id in (5, 6):
            original = next(row for row in SEED_ROWS["transport"] if row["id"] == transport_id)
            current = store.find("transport", transport_id)
            current.clear()
            current.update(dict(original))
        self.patrol = PatrolService()
        self.transport = TransportService()


class TestSegmentBatch(SegmentBatchTestCase):
    def test_open_batch_with_two_segments(self):
        """北环两段可以一起打开同一组复查。"""
        batch = pc.open_batch(patrol_ids=[5, 6])
        self.assertEqual(batch["segment_ids"], [5, 6])
        self.assertEqual(len(batch["segments"]), 2)
        self.assertEqual(batch["status"], "待复查")
        # 巡逻记录上留下批次号
        self.assertEqual(store.find("patrol", 5)["复查批次"], batch["batch_no"])

    def test_retry_opens_same_batch(self):
        """回包中断后重试应打开原来那组路段，不生成第二组。"""
        first = pc.open_batch(patrol_ids=[5, 6])
        second = pc.open_batch(patrol_ids=[6, 5])
        self.assertEqual(first["batch_no"], second["batch_no"])
        self.assertEqual(len(pc.BATCHES), 1)

    def test_batch_requires_segments(self):
        with self.assertRaises(ValueError):
            pc.open_batch(patrol_ids=[1])  # 不是路段记录

    def test_confirm_marks_pass_and_rectify(self):
        """一段通行、一段整改，批次办结后按路段分别签发/作废。"""
        batch = pc.open_batch(patrol_ids=[5, 6])
        detail = pc.confirm_batch(batch["batch_no"], [
            {"patrol_id": 5, "复查结果": "通行", "复查结论": "甲段路障已清除"},
            {"patrol_id": 6, "复查结果": "整改", "现场结果": "边坡塌方阻断半幅车道"},
        ])
        self.assertEqual(detail["status"], "已办结")
        segs = {seg["路段"]: seg for seg in detail["segments"]}
        self.assertEqual(segs["北环甲段"]["复查结果"], "通行")
        self.assertEqual(segs["北环乙段"]["复查结果"], "整改")
        self.assertEqual(segs["北环乙段"]["现场结果"], "边坡塌方阻断半幅车道")

        # 甲段签发原件核查联，乙段没有
        certs_a = pc.list_clearances(segment="北环甲段", originals_only=True)
        certs_b = pc.list_clearances(segment="北环乙段")
        self.assertEqual(len(certs_a), 1)
        self.assertTrue(certs_a[0]["原件"])
        self.assertEqual(certs_b, [])
        # 记录上注明路段与现场结果
        self.assertEqual(store.find("patrol", 6)["现场结果"], "边坡塌方阻断半幅车道")
        self.assertEqual(store.find("patrol", 6)["status"], "已处置")

    def test_confirm_is_idempotent(self):
        """重复确认沿用原批次与原核查联号，不重新签发。"""
        batch = pc.open_batch(patrol_ids=[5, 6])
        first = pc.confirm_batch(batch["batch_no"], [
            {"patrol_id": 5, "复查结果": "通行"},
            {"patrol_id": 6, "复查结果": "整改"},
        ])
        cert_no = next(s for s in first["segments"] if s["路段"] == "北环甲段")["核查联号"]
        second = pc.confirm_batch(batch["batch_no"], [
            {"patrol_id": 5, "复查结果": "通行"},
            {"patrol_id": 6, "复查结果": "整改"},
        ])
        self.assertEqual(second["batch_no"], first["batch_no"])
        self.assertEqual(
            next(s for s in second["segments"] if s["路段"] == "北环甲段")["核查联号"],
            cert_no,
        )
        self.assertEqual(len(pc.list_clearances(segment="北环甲段")), 1)

    def test_late_collapse_invalidates_cert(self):
        """乙段补报塌方后，不得凭甲段清障把乙段写成畅通。"""
        batch = pc.open_batch(patrol_ids=[5, 6])
        pc.confirm_batch(batch["batch_no"], [
            {"patrol_id": 5, "复查结果": "通行"},
            {"patrol_id": 6, "复查结果": "通行"},
        ])
        self.assertTrue(pc.list_clearances(segment="北环乙段", status="有效"))

        # 补登乙段塌方 → 立即复检并作废乙段核查联
        detail, message = self.patrol.run_action(
            6, "补登现场结果", {"现场结果": "乙段边坡塌方，半幅阻断"},
        )
        self.assertIsNotNone(detail, message)
        seg_b = next(s for s in detail["segments"] if s["路段"] == "北环乙段")
        self.assertEqual(seg_b["复查结果"], "整改")
        self.assertEqual(pc.list_clearances(segment="北环乙段", status="有效"), [])
        self.assertEqual(store.find("patrol", 6)["复查结果"], "整改")

        # 乙段仍可进入整改，不影响甲段放行凭据
        outcome = pc.verify_dispatch(store.find("transport", 5), consume=False)
        self.assertTrue(outcome["ok"])
        self.assertEqual(pc.list_clearances(segment="北环甲段", status="有效")[0]["原件"], True)

    def test_review_segment_follow_up(self):
        """复查人员可逐条跟进通行或仍要整改的结果。"""
        pc.open_batch(patrol_ids=[5, 6])
        pc.review_segment(5, "通行", conclusion="甲段已清障")
        batch = pc.get_batch(store.find("patrol", 5)["复查批次"])
        seg_a = next(s for s in batch["segments"] if s["路段"] == "北环甲段")
        self.assertEqual(seg_a["复查结果"], "通行")
        self.assertEqual(batch["status"], "待复查")  # 乙段还没结果

        pc.review_segment(6, "整改", scene="新补报塌方")
        batch = pc.get_batch(store.find("patrol", 5)["复查批次"])
        self.assertEqual(batch["status"], "已办结")
        self.assertEqual(len(pc.list_batches()), 1)


class TestDispatchVerification(SegmentBatchTestCase):
    def _pass_a_fail_b(self):
        batch = pc.open_batch(patrol_ids=[5, 6])
        pc.confirm_batch(batch["batch_no"], [
            {"patrol_id": 5, "复查结果": "通行"},
            {"patrol_id": 6, "复查结果": "整改"},
        ])
        return batch

    def test_vehicle_on_cleared_segment_can_depart(self):
        """运补车只走甲段，甲段清障后可发车，并消耗本车路线对应的核查联。"""
        self._pass_a_fail_b()
        entry, message = self.transport.run_action(5, "确认发车")
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["status"], "运输中")
        self.assertEqual(entry["发车核查联"], ["HCL-0001-北环甲段"])
        cert = pc.find_clearance("HCL-0001-北环甲段")
        self.assertEqual(cert["status"], "已消耗")
        self.assertEqual(cert["consumed_by"], "TRAN-闽A-66005")

        # 甲段原件仍可按号查询，内容仍是原件
        self.assertTrue(cert["原件"])

    def test_vehicle_on_failed_segment_blocked(self):
        """绕河车要经过甲乙两段，乙段整改时不能凭甲段清障放行。"""
        self._pass_a_fail_b()
        entry, message = self.transport.run_action(6, "确认发车")
        self.assertIsNone(entry)
        self.assertIn("北环乙段", message)
        self.assertIn("不得发车", message)
        self.assertEqual(store.find("transport", 6)["status"], "待确认")
        # 失败不消耗甲段的核查联
        self.assertEqual(pc.find_clearance("HCL-0001-北环甲段")["status"], "有效")

    def test_route_mismatch_blocks(self):
        """实际路线与需求路段不一致不得发车。"""
        self._pass_a_fail_b()
        store.find("transport", 5)["通行路线"] = "北环甲段,北环乙段"
        entry, message = self.transport.run_action(5, "确认发车")
        self.assertIsNone(entry)
        self.assertIn("不一致", message)

    def test_two_vehicles_on_same_segment(self):
        """同一路段两辆车先后发车，第二辆不能重复消耗原件。"""
        self._pass_a_fail_b()
        store.find("transport", 6)["通行路线"] = "北环甲段"
        store.find("transport", 6)["需求路段"] = "北环甲段"
        first, _ = self.transport.run_action(5, "确认发车")
        second, message = self.transport.run_action(6, "确认发车")
        self.assertIsNotNone(second, message)
        self.assertEqual(first["发车核查联"], ["HCL-0001-北环甲段"])
        self.assertNotEqual(second["发车核查联"], ["HCL-0001-北环甲段"])
        self.assertTrue(second["发车核查联"][0].endswith("TRAN-闽A-77006"))

    def test_cannot_dispatch_without_route(self):
        entry, message = self.transport.run_action(2, "确认发车")  # 老交通单没有路线
        self.assertIsNone(entry)
        self.assertIn("通行路线", message)


class TestInterruptedRetry(SegmentBatchTestCase):
    def test_reconfirm_after_dispatch_keeps_original(self):
        """甲段凭据发出后再次批量确认，不得另签一张新原件。"""
        batch = pc.open_batch(patrol_ids=[5, 6])
        pc.confirm_batch(batch["batch_no"], [
            {"patrol_id": 5, "复查结果": "通行"},
            {"patrol_id": 6, "复查结果": "整改"},
        ])
        original = pc.list_clearances(segment="北环甲段", originals_only=True)[0]
        self.transport.run_action(5, "确认发车")

        again = pc.confirm_batch(batch["batch_no"], [
            {"patrol_id": 5, "复查结果": "通行"},
            {"patrol_id": 6, "复查结果": "整改"},
        ])
        seg_a = next(s for s in again["segments"] if s["路段"] == "北环甲段")
        self.assertEqual(seg_a["核查联号"], original["cert_no"])
        self.assertEqual(len(pc.list_clearances(segment="北环甲段", originals_only=True)), 1)

    def test_late_collapse_after_dispatch_blocks_next_vehicle(self):
        """甲段放行凭据已随车发出后补报塌方，后续车辆不能再凭旧结果发车。"""
        batch = pc.open_batch(patrol_ids=[5, 6])
        pc.confirm_batch(batch["batch_no"], [
            {"patrol_id": 5, "复查结果": "通行"},
            {"patrol_id": 6, "复查结果": "整改"},
        ])
        self.transport.run_action(5, "确认发车")
        detail, _ = self.patrol.run_action(5, "补登现场结果", {"现场结果": "甲段新塌方阻断"})
        self.assertIsNotNone(detail)
        seg_a = next(s for s in detail["segments"] if s["路段"] == "北环甲段")
        self.assertEqual(seg_a["复查结果"], "整改")

        store.find("transport", 6)["通行路线"] = "北环甲段"
        store.find("transport", 6)["需求路段"] = "北环甲段"
        blocked, message = self.transport.run_action(6, "确认发车")
        self.assertIsNone(blocked)
        self.assertIn("北环甲段", message)
        # 首辆车已消耗的凭据保留发车事实，不追溯抹掉
        self.assertEqual(pc.find_clearance("HCL-0001-北环甲段")["status"], "已消耗")

    def test_retry_after_break_reuses_original_certificate(self):
        """断开办结页后重新进入列表：原批次仍在，甲段凭据仍是原件。"""
        batch = pc.open_batch(patrol_ids=[5, 6])
        pc.confirm_batch(batch["batch_no"], [
            {"patrol_id": 5, "复查结果": "通行"},
            {"patrol_id": 6, "复查结果": "整改"},
        ])
        original_cert = pc.list_clearances(segment="北环甲段", originals_only=True)[0]
        self.transport.run_action(5, "确认发车")

        # 模拟前端丢失本地状态后重新进入列表：按路段重新打开同一组
        reopened = pc.open_batch(patrol_ids=[5, 6])
        self.assertEqual(reopened["batch_no"], batch["batch_no"])

        # 甲段已发出的凭据仍是原件，且仍记在这辆车上
        cert_after = pc.find_clearance(original_cert["cert_no"])
        self.assertTrue(cert_after["原件"])
        self.assertEqual(cert_after["status"], "已消耗")
        self.assertEqual(cert_after["consumed_by"], "TRAN-闽A-66005")
        self.assertTrue(original_cert["原件"])

        # 乙段仍在整改，可继续处理
        seg_b = next(s for s in reopened["segments"] if s["路段"] == "北环乙段")
        self.assertEqual(seg_b["复查结果"], "整改")
        again = pc.review_segment(6, "通行", scene="塌方土石已清运")
        seg_b = next(s for s in again["segments"] if s["路段"] == "北环乙段")
        self.assertEqual(seg_b["复查结果"], "通行")


if __name__ == "__main__":
    unittest.main()
