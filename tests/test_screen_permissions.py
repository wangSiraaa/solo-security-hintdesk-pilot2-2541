"""Tests for the two-zone shared-screen permission subsystem.

These encode the venue acceptance checklist from the task:

* the old alternate-delivery admission promise is restored (a compliant first
  substitute plus a second pickup is admitted);
* hint sheets are registered for zones 甲/乙 and the ticketing desk produces
  displayable choices from real substitute material, Q&A history and the
  purchased hint level;
* the projection controller gates on audience scope, host authorization and
  private-device vacancies, selects frames from real pickup records, and
  publishes / withdraws / serves party read-back;
* the privacy boundary forbids a frame that, combined with one person's
  history, leaves a single answer;
* the material-only axis and the scope-only axis each change the emitted frame;
* the independent-device route validates the new device and scope and never
  lets the shared picture carry another ticket;
* both issuance routes honour the same delivery promise.
"""

import copy
import json
import os
import unittest

import hintdesk as H
from conftest import EXAMPLES

VENUE = os.path.join(EXAMPLES, "venue.json")
Q1 = "第一问：本场答案落在哪组？"
Q2 = "第二问：能否再缩一档？"


def venue_lib():
    return H.Library.from_file(VENUE)


def venue_raw():
    with open(VENUE, encoding="utf-8") as f:
        return json.load(f)


def real_frame(lib, wording, withheld, ticket, zone, controller, channel=H.PUBLIC):
    from hintdesk.desk import InnerOffice
    from hintdesk.station import OfficeRouteAdapter, Station
    office = InnerOffice(lib, withheld=tuple(withheld))
    station = Station(OfficeRouteAdapter(office))
    receipt = station.open(ticket)
    receipt, step, _ = station.ask(receipt, wording)
    frames = controller.ingest_station(station, lib, zone_id=zone, channel=channel)
    return next(f for f in frames if f.source_ticket == ticket), receipt, step


class RestoredAlternateAdmission(unittest.TestCase):
    """The mandated 改发受理 check, inside the unittest suite."""

    def _adapted_chain5(self):
        with open(os.path.join(EXAMPLES, "chain5.json"), encoding="utf-8") as f:
            raw = json.load(f)
        for answer in ("d", "e"):
            key = f"eq_{answer}"
            raw["statements"].append(
                {"key": key, "kind": "eq", "var": "k", "value": answer, "text": answer})
            raw["pages"][f"p_{answer}"] = {"text": answer, "give": [key]}
        raw["questions"][0]["responses"] = [
            {"when": {"k": answer}, "page": f"p_{answer}"} for answer in "abcde"]
        raw["questions"][0]["alternatives"] = ["p_cde"]
        return H.Library.from_dict(raw)

    def test_admit_counts_substituted_first_pickup(self):
        lib = self._adapted_chain5()
        cur = H.Curator(lib)
        rep = cur.admit()
        self.assertTrue(rep.two_useful, rep.detail)
        statuses = [step["status"] for step in rep.witness]
        self.assertEqual(statuses, ["answered", "spent"])

    def test_both_routes_complete_the_substitute_round(self):
        lib = self._adapted_chain5()
        cur = H.Curator(lib)
        for route in ("booklet", "office"):
            out = cur.run_round(route)
            self.assertTrue(out.ok, out.summary())
            self.assertEqual([p.status for p in out.pickups],
                             ["answered", "spent"])
            self.assertEqual([len(p.survivors) for p in out.pickups], [3, 2])

    def test_plain_chain5_still_admits_primary_pair(self):
        lib = H.Library.from_file(os.path.join(EXAMPLES, "chain5.json"))
        rep = H.Curator(lib).admit()
        self.assertTrue(rep.two_useful)


class HintSheetRegistrationAndTicketingChoices(unittest.TestCase):
    def setUp(self):
        self.lib = venue_lib()
        self.controller = H.ScreenController()
        self.desk = H.TicketDesk(self.controller)
        self.desk.register_zone("A", self.lib, sheet_id="SHEET-JIA",
                                title="甲活动区提示单", promised_level=1,
                                channel=H.PRIVATE)
        self.desk.register_zone("B", self.lib, sheet_id="SHEET-YI",
                                title="乙活动区提示单", promised_level=1,
                                channel=H.PUBLIC)

    def test_two_zones_registered_with_promised_level(self):
        self.assertEqual(set(self.desk.zones), {"A", "B"})
        self.assertEqual(self.desk.zone("A").sheet.promised_level, 1)
        self.assertEqual(H.promise_level("两份"), 2)
        self.assertEqual(H.promise_level("one_useful"), 1)

    def test_plan_uses_history_material_and_level(self):
        ticket = self.desk.register_ticket("T-JIA", "A", promised_level=1)
        plan = self.desk.plan("T-JIA", Q1)
        self.assertTrue(plan.choices)
        primary = plan.choices[0]
        # truth d: every exact primary over-reveals -> the rule re-issues the
        # first held alternative p_cd, a useful 5->2 hint.  The primary plan
        # choice is the exact resolved step the desk will really deliver.
        self.assertEqual(primary.frame.page_id, "p_cd")
        self.assertEqual(primary.frame.source_status, "answered")
        self.assertTrue(primary.useful)
        self.assertTrue(primary.safe)
        self.assertEqual(primary.survivors_before, 5)
        self.assertEqual(primary.survivors_after, 2)
        # alternatives are listed in preference order with material availability
        alt_choices = plan.choices[1:]
        alt_pages = [c.frame.page_id for c in alt_choices]
        self.assertEqual(alt_pages, ["p_cde", "p_de", "p_bcd"])
        self.assertTrue(all(c.frame.source_status == "prospective" for c in alt_choices))

    def test_material_change_changes_the_plan(self):
        self.desk.register_ticket("T-M1", "A")
        self.desk.register_ticket("T-M2", "A")
        c = {pid: H.content_of(self.lib, pid) for pid in self.lib.pages}
        # early batch: only the broad BCD substitute is redeemable
        for pid in ("p_cd", "p_cde", "p_de"):
            self.desk.recall("A", c[pid])
        early = self.desk.plan("T-M1", Q1).choices[0]
        self.assertEqual(early.frame.page_id, "p_bcd")
        # the finer CD material arrives
        self.desk.arrive("A", c["p_cd"])
        late = self.desk.plan("T-M2", Q1).choices[0]
        self.assertEqual(late.frame.page_id, "p_cd")
        self.assertNotEqual(early.frame.content, late.frame.content)

    def test_issue_produces_real_record_and_ingests_frame(self):
        self.desk.register_ticket("T-JIA", "A", promised_level=1)
        issue = self.desk.issue("T-JIA", Q1, channel=H.PRIVATE)
        self.assertIsNotNone(issue.step)
        self.assertTrue(issue.choice.useful and issue.choice.safe)
        self.assertEqual(issue.frame.source_ticket, "T-JIA")
        self.assertEqual(issue.frame.channel, H.PRIVATE)
        # the station ledger really holds the hand-over
        ledger = self.desk.zone("A").station.handed_over("T-JIA")
        self.assertEqual(len(ledger), 1)
        self.assertEqual(ledger[0]["delivered"][0]["content"], issue.frame.content)
        # and the frame pool was fed from that record
        self.assertIn(issue.frame, self.controller.frames)

    def test_promised_level_two_requires_two_pickups(self):
        # The venue library is tuned for one owed hint plus boundary variants;
        # the lantern library backs the standard two-useful-pickups promise.
        lantern = H.Library.from_file(os.path.join(EXAMPLES, "lantern.json"))
        ctrl = H.ScreenController()
        desk = H.TicketDesk(ctrl)
        desk.register_zone("L", lantern, sheet_id="SHEET-L",
                           title="灯案双领提示单", promised_level=2)
        desk.register_ticket("T-2", "L", promised_level=2)
        i1 = desk.issue("T-2", "现场可能是谁？")
        i2 = desk.issue("T-2", "灯在哪间屋亮过？")
        self.assertIsNotNone(i1.choice)
        self.assertIsNotNone(i2.choice)
        self.assertTrue(i1.choice.useful and i2.choice.useful)
        self.assertTrue(i1.choice.safe and i2.choice.safe)
        self.assertEqual(i1.choice.survivors_before, 120)
        self.assertEqual(i1.choice.survivors_after, 24)
        self.assertEqual(i2.choice.survivors_after, 6)
        rb = desk.readback("T-2")
        self.assertEqual(len(rb.records), 2)
        self.assertEqual(len(rb.survivors), 6)


class PrivacyBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.lib = venue_lib()
        self.boundary = H.PrivacyBoundary({self.lib.digest: self.lib})
        self.c = {pid: H.content_of(self.lib, pid) for pid in self.lib.pages}
        self.ctrl = H.ScreenController(self.boundary)

    def _frame_from_page(self, pid, fid=None):
        page = self.lib.pages[pid]
        return H.Frame(
            frame_id=fid or f"F-{pid}", text=page.text, content=self.c[pid],
            library=self.lib.digest, puzzle_id=self.lib.puzzle_id, zone_id="B",
            source_ticket="T-REC", source_wording=Q1, source_status="answered",
            channel=H.PUBLIC, give=tuple(sorted(page.give)), page_id=pid)

    def _viewer_with_history(self, ticket, wording, withheld=()):
        from hintdesk.desk import InnerOffice
        from hintdesk.station import OfficeRouteAdapter, Station
        office = InnerOffice(self.lib, withheld=tuple(withheld))
        st = Station(OfficeRouteAdapter(office))
        r = st.open(ticket)
        r, _step, _ = st.ask(r, wording)
        return H.Viewer(f"v-{ticket}", "B", ticket, receipt=r)

    def test_frame_plus_rich_history_collapsing_to_one_is_blocked(self):
        f_bcd = self._frame_from_page("p_bcd")
        yi2 = self._viewer_with_history("T-YI2", Q2)   # survivors {d,e}
        scope = H.AudienceScope.single(yi2, "SCOPE-RICH")
        verdict = self.boundary.check(f_bcd, scope)
        self.assertFalse(verdict.allowed)
        self.assertEqual(verdict.reason, H.R_BOUNDARY_REVEAL)
        self.assertEqual(verdict.viewer_verdicts[0].combined_answers, 1)
        # the controller refuses the publish in strict mode and records denial
        self.ctrl.register_screen("PUB", H.PUBLIC_SCREEN)
        grant = self.ctrl.authorize_host("h", screens=["PUB"])
        with self.assertRaises(H.ScreenDenied) as ctx:
            self.ctrl.publish("PUB", f_bcd, host=grant, scope=scope)
        self.assertEqual(ctx.exception.reason, H.R_BOUNDARY_REVEAL)
        self.assertIsNone(self.ctrl.screen_view("PUB")["showing"])

    def test_same_frame_safe_for_fresh_audience(self):
        f_bcd = self._frame_from_page("p_bcd")
        fresh = H.Viewer("v-fresh", "B", "T-FRESH",
                         receipt=H.Receipt.build(ticket="T-FRESH",
                                                 library=self.lib.digest,
                                                 puzzle_id=self.lib.puzzle_id,
                                                 transcript=()))
        scope = H.AudienceScope.single(fresh)
        verdict = self.boundary.check(f_bcd, scope)
        self.assertTrue(verdict.allowed)
        self.assertEqual(verdict.viewer_verdicts[0].combined_answers, 3)

    def test_broader_frame_stays_safe_for_rich_history(self):
        f_cde = self._frame_from_page("p_cde")
        yi2 = self._viewer_with_history("T-YI2B", Q2)
        verdict = self.boundary.check(f_cde, H.AudienceScope.single(yi2))
        self.assertTrue(verdict.allowed)
        self.assertEqual(verdict.viewer_verdicts[0].combined_answers, 2)

    def test_publish_non_strict_returns_outcome_and_audit_event(self):
        f_bcd = self._frame_from_page("p_bcd")
        yi2 = self._viewer_with_history("T-YI2C", Q2)
        self.ctrl.register_screen("PUB", H.PUBLIC_SCREEN)
        grant = self.ctrl.authorize_host("h", screens=["PUB"])
        out = self.ctrl.publish("PUB", f_bcd, host=grant,
                                scope=H.AudienceScope.single(yi2), strict=False)
        self.assertFalse(out.ok)
        self.assertEqual(out.reason, H.R_BOUNDARY_REVEAL)
        self.assertTrue(any(e["action"] == "publish" and not e["ok"]
                             for e in self.ctrl.audit("PUB")))


class TwoAxesAndEndToEndDemo(unittest.TestCase):
    """The task's two discriminative axes and the live demonstration."""

    @classmethod
    def setUpClass(cls):
        cls.report = H.run_demo(verbose=False)

    def test_full_demo_report_passes(self):
        self.assertTrue(self.report.ok,
                        "\n".join(f"{c.name}: {c.detail}" for c in self.report.checks
                                  if not c.ok))
        self.assertGreaterEqual(self.report.summary()["passed"], 20)

    def test_material_axis_differs(self):
        lib = venue_lib()
        c = {pid: H.content_of(lib, pid) for pid in lib.pages}
        ctrl = H.ScreenController()
        grant = ctrl.authorize_host("h", screens=[])
        ctrl.register_screen("M1", H.PUBLIC_SCREEN)
        ctrl.register_screen("M2", H.PUBLIC_SCREEN)
        viewer = H.Viewer("ax", "A", "T-AX",
                          receipt=H.Receipt.build(ticket="T-AX", library=lib.digest,
                                                  puzzle_id=lib.puzzle_id, transcript=()))
        scope = H.AudienceScope.single(viewer)
        early, _r1, s1 = real_frame(lib, Q1, [c["p_cd"], c["p_cde"], c["p_de"]],
                                    "T-EARLY", "A", ctrl)
        late, _r2, s2 = real_frame(lib, Q1, [], "T-LATE", "A", ctrl)
        ctrl.publish("M1", early, host=grant, scope=scope)
        ctrl.publish("M2", late, host=grant, scope=scope)
        self.assertEqual(s1.status, "answered")
        self.assertEqual(s2.status, "answered")
        self.assertNotEqual(ctrl.screen_view("M1")["showing"]["text"],
                            ctrl.screen_view("M2")["showing"]["text"])

    def test_scope_axis_differs_with_fixed_pool(self):
        lib = venue_lib()
        ctrl = H.ScreenController()
        grant = ctrl.authorize_host("h", screens=[])
        ctrl.register_screen("S1", H.PUBLIC_SCREEN)
        ctrl.register_screen("S2", H.PUBLIC_SCREEN)
        f_bcd, _, _ = real_frame(lib, Q1,
                                 [H.content_of(lib, "p_cd"),
                                  H.content_of(lib, "p_cde"),
                                  H.content_of(lib, "p_de")],
                                 "T-BCD", "B", ctrl)
        f_cde, _, _ = real_frame(lib, Q1,
                                 [H.content_of(lib, "p_cd"),
                                  H.content_of(lib, "p_de")],
                                 "T-CDE", "B", ctrl)
        yi_fresh = H.Viewer("fresh", "B", "T-F",
                            receipt=H.Receipt.build(ticket="T-F", library=lib.digest,
                                                    puzzle_id=lib.puzzle_id, transcript=()))
        yi_rich, r_rich, _ = real_frame(lib, Q2, [], "T-RICH", "B", ctrl)
        rich = H.Viewer("rich", "B", "T-RICH", receipt=r_rich)
        o1 = ctrl.select("S1", [f_bcd, f_cde], host=grant,
                         scope=H.AudienceScope.single(yi_fresh))
        o2 = ctrl.select("S2", [f_bcd, f_cde], host=grant,
                         scope=H.AudienceScope.single(rich))
        self.assertEqual(o1.frame.frame_id, f_bcd.frame_id)
        self.assertEqual(o2.frame.frame_id, f_cde.frame_id)
        self.assertNotEqual(o1.frame.text, o2.frame.text)


class HostDeviceAndChannelGates(unittest.TestCase):
    def setUp(self):
        self.lib = venue_lib()
        self.ctrl = H.ScreenController()
        self.grant = self.ctrl.authorize_host("host", name="主持人",
                                              zones=["A", "B"],
                                              screens=["PUB", "DEV1"])
        self.ctrl.register_screen("PUB", H.PUBLIC_SCREEN)
        self.ctrl.register_screen("DEV1", H.PRIVATE_SCREEN, zone_id="A",
                                  device_id="DEV1")
        self.ctrl.devices.register_device("DEV1", "A", capacity=1)
        self.frame_pub, _, _ = real_frame(self.lib, Q1, [], "T-PUB", "B",
                                          self.ctrl, H.PUBLIC)
        self.frame_priv, _, _ = real_frame(self.lib, Q1, [], "T-JIA", "A",
                                           self.ctrl, H.PRIVATE)
        self.jia = H.Viewer("jia", "A", "T-JIA",
                            receipt=H.Receipt.build(ticket="T-JIA",
                                                    library=self.lib.digest,
                                                    puzzle_id=self.lib.puzzle_id,
                                                    transcript=()))
        self.scope_jia = H.AudienceScope.single(self.jia)
        self.scope_all = H.AudienceScope.of(
            self.jia,
            H.Viewer("yi", "B", "T-YI",
                     receipt=H.Receipt.build(ticket="T-YI", library=self.lib.digest,
                                             puzzle_id=self.lib.puzzle_id, transcript=())),
            scope_id="ALL")

    def test_host_must_be_authorized(self):
        with self.assertRaises(H.ScreenDenied) as ctx:
            self.ctrl.publish("PUB", self.frame_pub, host="nobody", scope=self.scope_all)
        self.assertEqual(ctx.exception.reason, H.R_HOST_UNKNOWN)
        limited = self.ctrl.hosts.authorize("other", screens=["OTHER"])
        with self.assertRaises(H.ScreenDenied) as ctx:
            self.ctrl.publish("PUB", self.frame_pub, host=limited, scope=self.scope_all)
        self.assertEqual(ctx.exception.reason, H.R_HOST_NOT_AUTHORIZED)

    def test_private_device_validation_and_slot(self):
        # unknown device
        with self.assertRaises(H.ScreenDenied) as ctx:
            self.ctrl.devices.connect("NOPE", self.jia, self.scope_jia)
        self.assertEqual(ctx.exception.reason, H.R_DEVICE_UNKNOWN)
        # wrong zone
        self.ctrl.devices.register_device("DEV-B", "B")
        with self.assertRaises(H.ScreenDenied) as ctx:
            self.ctrl.devices.connect("DEV-B", self.jia, self.scope_jia)
        self.assertEqual(ctx.exception.reason, H.R_DEVICE_ZONE_MISMATCH)
        # viewer outside scope (the scope here contains only a zone-B viewer)
        self.ctrl.devices.register_device("DEV-A2", "A")
        scope_other = H.AudienceScope.single(
            H.Viewer("yi-only", "B", "T-YI-ONLY",
                     receipt=H.Receipt.build(ticket="T-YI-ONLY",
                                              library=self.lib.digest,
                                              puzzle_id=self.lib.puzzle_id,
                                              transcript=())),
            "SCOPE-OTHER")
        with self.assertRaises(H.ScreenDenied) as ctx:
            self.ctrl.devices.connect("DEV-A2", self.jia, scope_other)
        self.assertEqual(ctx.exception.reason, H.R_VIEWER_OUT_OF_SCOPE)
        # successful connect consumes the single vacancy
        lease = self.ctrl.devices.connect("DEV1", self.jia, self.scope_jia)
        self.assertEqual(self.ctrl.devices.vacancies("DEV1"), 0)
        jia2 = H.Viewer("jia2", "A", "T-JIA2",
                         receipt=H.Receipt.build(ticket="T-JIA2",
                                                 library=self.lib.digest,
                                                 puzzle_id=self.lib.puzzle_id,
                                                 transcript=()))
        with self.assertRaises(H.ScreenDenied) as ctx:
            self.ctrl.devices.connect("DEV1", jia2, H.AudienceScope.single(jia2))
        self.assertEqual(ctx.exception.reason, H.R_NO_VACANCY)
        self.ctrl.devices.release("DEV1")
        self.assertEqual(self.ctrl.devices.vacancies("DEV1"), 1)
        self.assertIsNotNone(lease.slot_id)

    def test_channel_and_owner_enforcement(self):
        # private ticket frame cannot go to the shared public screen
        with self.assertRaises(H.ScreenDenied) as ctx:
            self.ctrl.publish("PUB", self.frame_priv, host=self.grant,
                              scope=self.scope_jia)
        self.assertEqual(ctx.exception.reason, H.R_CHANNEL_DENIED)
        # private screen without a connected lease
        with self.assertRaises(H.ScreenDenied) as ctx:
            self.ctrl.publish("DEV1", self.frame_priv, host=self.grant,
                              scope=self.scope_jia)
        self.assertEqual(ctx.exception.reason, H.R_DEVICE_NOT_CONNECTED)
        # connect the right device to the right viewer -> private display works
        self.ctrl.devices.connect("DEV1", self.jia, self.scope_jia)
        out = self.ctrl.publish("DEV1", self.frame_priv, host=self.grant,
                                scope=self.scope_jia)
        self.assertTrue(out.ok)
        self.assertEqual(self.ctrl.screen_view("DEV1")["showing"]["text"],
                         self.frame_priv.text)
        # another ticket's private frame must not ride the same device
        other, _, _ = real_frame(self.lib, Q1, [], "T-OTHER", "A", self.ctrl,
                                 H.PRIVATE)
        with self.assertRaises(H.ScreenDenied) as ctx:
            self.ctrl.publish("DEV1", other, host=self.grant, scope=self.scope_jia)
        self.assertEqual(ctx.exception.reason, H.R_OWNER_MISMATCH)

    def test_publish_withdraw_and_party_readback(self):
        out = self.ctrl.publish("PUB", self.frame_pub, host=self.grant,
                                scope=self.scope_all)
        self.assertTrue(out.ok)
        self.assertEqual(self.ctrl.current_frame("PUB").frame_id,
                         self.frame_pub.frame_id)
        event = self.ctrl.withdraw("PUB", self.grant)
        self.assertEqual(event.action, H.ACTION_WITHDRAW)
        self.assertIsNone(self.ctrl.current_frame("PUB"))
        rb = self.ctrl.party_readback("T-PUB")
        self.assertEqual([f.source_ticket for f in rb.frames], ["T-PUB"])
        with self.assertRaises(H.ScreenDenied) as ctx:
            self.ctrl.party_readback("T-PUB", self.jia)
        self.assertEqual(ctx.exception.reason, H.R_NOT_PARTY)


class BothRoutesSamePromise(unittest.TestCase):
    """Booklet (route A) and inner office (route B) hand the same promise."""

    def test_venue_q1_identical_across_routes(self):
        lib = venue_lib()
        office = H.Station(H.OfficeRouteAdapter(H.InnerOffice(lib)))
        booklet = H.Booklet.compile(lib)
        book = H.Station(H.BookletRouteAdapter(booklet, lib.truth))

        ro = office.open("T-JIA")
        ro, so, _ = office.ask(ro, Q1)
        rb = book.open("T-JIA-B")
        rb, sb, _ = book.ask(rb, Q1)
        self.assertEqual(so.to_json(), sb.to_json())
        self.assertEqual(so.status, "answered")
        self.assertEqual(so.content, H.content_of(lib, "p_cd"))
        # both records replay to the same two survivors
        self.assertEqual(H.Verifier(lib).replay(ro).survivors,
                         H.Verifier(lib).replay(rb).survivors)
        self.assertEqual(len(H.Verifier(lib).replay(ro).survivors), 2)

    def test_projection_module_alias_exports(self):
        import hintdesk.projection as proj
        self.assertIs(proj.ScreenController, H.ScreenController)
        self.assertIs(proj.TicketDesk, H.TicketDesk)
        self.assertTrue(hasattr(proj, "ProjectionController"))

    def test_screens_shim_and_venue_facade_work(self):
        import hintdesk.screens as screens
        self.assertIs(screens.ScreenController, H.ScreenController)
        self.assertIs(screens.Venue, H.Venue)

        lib = venue_lib()
        venue = H.Venue(lib)
        venue.add_zone("A", sheet_id="SHEET-JIA", title="甲", promised_level=1,
                       channel=H.PRIVATE)
        venue.add_zone("B", sheet_id="SHEET-YI", title="乙", promised_level=1)
        venue.authorize_host("h", zones=["A", "B"], screens=["PUB"])
        venue.add_screen("PUB", H.PUBLIC_SCREEN, label="共用屏")
        venue.register_ticket("T1", "B")
        issue = venue.issue("T1", Q1)
        self.assertTrue(issue.choice.useful and issue.choice.safe)
        scope = H.AudienceScope.single(
            H.Viewer("v1", "B", "T1", receipt=issue.receipt))
        out = venue.select("PUB", [issue.frame], host="h", scope=scope)
        self.assertTrue(out.ok)
        self.assertEqual(venue.view("PUB")["showing"]["text"], issue.frame.text)
        venue.withdraw("PUB", "h")
        self.assertIsNone(venue.current_frame("PUB"))
        rb = venue.party_readback("T1")
        self.assertEqual([f.source_ticket for f in rb.frames], ["T1"])

    def test_pick_uses_ingested_record_pool(self):
        lib = venue_lib()
        ctrl = H.ScreenController()
        grant = ctrl.authorize_host("h", screens=["PUB"])
        ctrl.register_screen("PUB", H.PUBLIC_SCREEN)
        # ingest one real public record (Q1 full -> the CD substitute)
        f_cd, receipt, _ = real_frame(lib, Q1, [], "T-POOL", "B", ctrl, H.PUBLIC)
        scope = H.AudienceScope.single(
            H.Viewer("v", "B", "T-POOL", receipt=receipt))
        out = ctrl.pick("PUB", host=grant, scope=scope)
        self.assertTrue(out.ok)
        self.assertEqual(out.frame.frame_id, f_cd.frame_id)
        self.assertEqual(ctrl.current_frame("PUB").frame_id, f_cd.frame_id)


if __name__ == "__main__":
    unittest.main()
