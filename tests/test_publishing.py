"""Tests for the publication sign-off (出版审签) and external cabinet layer.

Covers the task's new surface on top of hintdesk:

* the substitute-first edition is admitted with a real ``answered`` first
  pickup (the old VALID_ALTERNATE_REFUSED gap);
* a delivery already recorded survives a later material withdrawal
  (PAST_DELIVERY_ERASED) and continues at a withdrawn-stock cabinet;
* curator feasibility proofs back the original (``spent/spent``) and the
  substitute-first supplement (``answered/spent``) with different actual
  results and are tamper-evident;
* sign-offs are specific to version AND material scope, carry non-empty
  signatures, and the on-duty approver's per-shift capacity is enforced;
* cabinet handler badges (挂牌人) require valid authority; cabinets enforce
  version/content restrictions and really shelve, switch and lock;
* the reader face never exposes signatures, the truth/answer key or
  unselected alternative pages;
* content-evidence changes and handler-duty changes are independent audit
  axes, and the hash-chained history verifies;
* both resolution routes for the two-school scheduling dilemma work:
  Path A capacity-scoped batch shelving (pre-class real pickup, evening
  compat terminal clear scope-shortfall + transitional old edition) and
  Path B centralized full compat sign-off with an evening time gate.
"""

import dataclasses
import json
import os
import unittest

import hintdesk as H
from conftest import EXAMPLES


def load(name):
    return H.Library.from_file(os.path.join(EXAMPLES, name))


def data(name):
    with open(os.path.join(EXAMPLES, name), encoding="utf-8") as f:
        return json.load(f)


T_SHIFT = 0
T_BEFORE_CLASS = 1
T_EVENING = 2


def editions():
    v1 = H.Version("school-workbook-v1", load("school_original.json"),
                   kind="original")
    v2 = H.Version("school-workbook-v2", load("school_supplement.json"),
                   kind="supplement")
    return v1, v2


def proofs(v1, v2, routes=("office", "booklet")):
    cur = H.CuratorSide()
    return cur.issue(v1, routes=routes), cur.issue(v2, routes=routes)


# --------------------------------------------------------------------------- #
# The two known gaps, encoded as unittest regressions
# --------------------------------------------------------------------------- #
class AlternateAdmissionGapTests(unittest.TestCase):
    """The exact rehearsal from known_issues/alternate_admission.py."""

    def test_ordinary_version_admits_with_spent_spent(self):
        lib = load("chain5.json")
        cur = H.Curator(lib)
        for route in ("booklet", "office"):
            out = cur.run_round(route)
            self.assertTrue(out.ok, out.reason)
            self.assertEqual([p.status for p in out.pickups], ["spent", "spent"])
            self.assertEqual([len(p.survivors) for p in out.pickups], [3, 2])
        self.assertTrue(cur.admit().two_useful)

    def test_adapted_substitute_first_version_is_admitted(self):
        raw = data("chain5.json")
        for answer in ("d", "e"):
            key = f"eq_{answer}"
            raw["statements"].append(
                {"key": key, "kind": "eq", "var": "k", "value": answer,
                 "text": answer})
            raw["pages"][f"p_{answer}"] = {"text": answer, "give": [key]}
        raw["questions"][0]["responses"] = [
            {"when": {"k": answer}, "page": f"p_{answer}"} for answer in "abcde"]
        raw["questions"][0]["alternatives"] = ["p_cde"]
        lib = H.Library.from_dict(raw)
        cur = H.Curator(lib)
        for route in ("booklet", "office"):
            out = cur.run_round(route)
            self.assertTrue(out.ok, out.summary())
            self.assertEqual([p.status for p in out.pickups],
                             ["answered", "spent"])
            self.assertEqual([len(p.survivors) for p in out.pickups], [3, 2])
        report = cur.admit()
        self.assertTrue(report.two_useful, report.detail)
        self.assertEqual(report.witness[0]["status"], "answered")
        self.assertEqual(report.witness[1]["status"], "spent")

    def test_shipped_supplement_example_matches_the_rehearsal(self):
        v1, v2 = editions()
        self.assertTrue(H.Curator(v1.lib).admit().two_useful)
        report = H.Curator(v2.lib).admit()
        self.assertTrue(report.two_useful, report.detail)
        self.assertEqual([s["status"] for s in report.witness],
                         ["answered", "spent"])


class ReceiptAfterWithdrawalGapTests(unittest.TestCase):
    """The exact rehearsal from known_issues/receipt_after_withdrawal.py."""

    def _desk(self, lib, withheld=()):
        return H.Station(H.OfficeRouteAdapter(
            H.InnerOffice(lib, withheld=withheld)))

    def test_past_delivery_survives_withdrawal_and_continues(self):
        lib = load("chain5.json")
        first = self._desk(lib)
        receipt, step, _ = first.ask(first.open("desk-ticket"), "Q1")
        self.assertTrue(step.delivered_flag)
        self.assertEqual(step.content, H.content_of(lib, "p_cde"))

        second = self._desk(lib)
        _, same_stock, _ = second.ask(receipt, "Q2")
        self.assertTrue(same_stock.delivered_flag)
        self.assertEqual(same_stock.content, H.content_of(lib, "p_de"))

        withdrawn = {H.content_of(lib, "p_cde")}
        evidence = H.Verifier(lib, material=withdrawn).replay(receipt)
        self.assertEqual(len(evidence.survivors), 3)

        third = self._desk(lib, withheld=withdrawn)
        _, remaining, _ = third.ask(receipt, "Q2")
        self.assertTrue(remaining.delivered_flag)
        self.assertEqual(remaining.content, H.content_of(lib, "p_de"))

    def test_live_new_request_after_withdrawal_is_honestly_blocked(self):
        lib = load("chain5.json")
        withdrawn = {H.content_of(lib, "p_cde")}
        office = H.InnerOffice(lib, withheld=withdrawn)
        eng = office.engine
        r = H.Receipt.build(ticket="t", library=lib.digest,
                            puzzle_id=lib.puzzle_id, transcript=())
        step = eng.decide(lib.truth, r.transcript, "Q1")
        # chain5 Q1 has no alternative for the cde group: no_material.
        self.assertEqual(step.status, "withdrawn")
        self.assertEqual(step.reason, "no_material")


# --------------------------------------------------------------------------- #
# Curator feasibility proofs
# --------------------------------------------------------------------------- #
class FeasibilityProofTests(unittest.TestCase):
    def test_different_actual_results_back_original_and_supplement(self):
        v1, v2 = editions()
        p1, p2 = proofs(v1, v2)
        self.assertTrue(p1.credible)
        self.assertEqual(p1.path_statuses(), ("spent", "spent"))
        self.assertEqual(p1.survivor_counts(), (3, 2))
        self.assertTrue(p2.credible)
        self.assertEqual(p2.path_statuses(), ("answered", "spent"))
        self.assertEqual(p2.survivor_counts(), (3, 2))
        # both routes recorded and agree on the reader-visible path
        self.assertEqual({r["route"] for r in p2.runs}, {"office", "booklet"})
        for run in p2.runs:
            self.assertEqual([p["status"] for p in run["pickups"]],
                             ["answered", "spent"])

    def test_proof_is_tamper_evident_and_roundtrips(self):
        v1, v2 = editions()
        p2 = H.CuratorSide().issue(v2)
        self.assertTrue(p2.verify())
        raw = p2.to_json()
        back = H.FeasibilityProof.from_json(raw)
        self.assertTrue(back.verify())
        self.assertEqual(back.path_statuses(), p2.path_statuses())
        tampered = dataclasses.replace(
            p2, admit={**p2.admit, "two_useful": False})
        self.assertFalse(tampered.verify())


# --------------------------------------------------------------------------- #
# Signing desk, scopes and credentials
# --------------------------------------------------------------------------- #
class SigningDeskTests(unittest.TestCase):
    def setUp(self):
        self.v1, self.v2 = editions()
        self.p1, self.p2 = proofs(self.v1, self.v2, routes=("office",))
        self.approver = H.Approver("lin", "林审批", shift="s", capacity=1)
        self.desk = H.SigningDesk(self.approver)

    def test_scoped_batch_signoff_binds_version_and_range(self):
        scope = self.v2.scope(["p_cde", "p_de"], label="preclass")
        so = self.desk.sign(self.v2, scope, self.p2, at=T_BEFORE_CLASS,
                            scope_kind=H.BATCH)
        so.verify()
        self.assertTrue(so.is_signed)
        self.assertEqual(so.version_id, "school-workbook-v2")
        self.assertEqual(so.library_digest, self.v2.digest)
        self.assertEqual(so.scope.contents,
                         {H.content_of(self.v2.lib, "p_cde"),
                          H.content_of(self.v2.lib, "p_de")})
        self.assertEqual(self.desk.remaining_capacity, 0)
        # serialisation round-trip keeps the signature valid
        back = H.Signoff.from_json(so.to_json())
        back.verify()
        self.assertEqual(back.signature, so.signature)
        self.assertTrue(self.desk.log.verify_chain())

    def test_capacity_one_blocks_second_new_version(self):
        self.desk.sign_batch(self.v2, ["p_cde", "p_de"], self.p2)
        with self.assertRaises(H.SigningCapacityError) as ctx:
            self.desk.sign_full(self.v2, self.p2, effective_after=T_EVENING)
        self.assertEqual(ctx.exception.reason, "approver_capacity_exhausted")

    def test_empty_signer_and_empty_signature_rejected(self):
        with self.assertRaises(H.SigningError) as ctx:
            H.Approver("", "无名")
        self.assertEqual(ctx.exception.reason, "empty_signer")
        scope = self.v2.full_scope()
        so = self.desk.sign_full(self.v2, self.p2)
        empty = H.Signoff(
            signoff_id="x", version_id=self.v2.version_id,
            library_digest=self.v2.digest, puzzle_id=self.v2.puzzle_id,
            scope=scope, proof=self.p2, signer_id="", signer_name="",
            shift="s", seq_in_shift=1)
        with self.assertRaises(H.SigningError) as ctx:
            empty.verify()
        self.assertEqual(ctx.exception.reason, "empty_signer")
        empty_sig = H.Signoff.from_json({**so.to_json(), "signature": ""})
        with self.assertRaises(H.SigningError) as ctx:
            empty_sig.verify()
        self.assertEqual(ctx.exception.reason, "empty_signature")

    def test_tampered_signoff_fails_verification(self):
        so = self.desk.sign_full(self.v2, self.p2)
        bad = dataclasses.replace(so, note="tampered")
        with self.assertRaises(H.SigningError) as ctx:
            bad.verify()
        self.assertEqual(ctx.exception.reason, "bad_signature")

    def test_scope_must_belong_to_version_and_full_must_cover_all(self):
        other_scope = H.MaterialScope(
            library_digest=self.v1.digest,
            contents=self.v2.all_contents(), label="cross")
        with self.assertRaises(H.SigningError) as ctx:
            self.desk.sign(self.v2, other_scope, self.p2)
        self.assertEqual(ctx.exception.reason, "scope_version_mismatch")
        narrow = self.v2.scope(["p_cde"])
        with self.assertRaises(H.SigningError) as ctx:
            self.desk.sign(self.v2, narrow, self.p2, scope_kind=H.FULL)
        self.assertEqual(ctx.exception.reason, "full_scope_incomplete")
        # a proof that does not back two pickups cannot be signed
        bad_proof = H.FeasibilityProof(
            proof_id="bad", version_id=self.v2.version_id,
            library_digest=self.v2.digest, puzzle_id=self.v2.puzzle_id,
            admit={"two_useful": False}, runs=()).signed()
        with self.assertRaises(H.SigningError) as ctx:
            self.desk.sign_batch(self.v2, ["p_cde"], bad_proof)
        self.assertEqual(ctx.exception.reason, "proof_not_credible")

    def test_empty_scope_rejected(self):
        with self.assertRaises(H.SigningError):
            H.MaterialScope(library_digest="d", contents=frozenset())


# --------------------------------------------------------------------------- #
# Handler badges
# --------------------------------------------------------------------------- #
class OperatorBadgeTests(unittest.TestCase):
    def test_valid_badge_verifies(self):
        b = H.issue_badge("mei", "梅", "cab-pre")
        b.verify(at=T_EVENING, cabinet_id="cab-pre", action="receive")

    def test_empty_and_forged_badges_rejected(self):
        with self.assertRaises(H.AuthorityError) as ctx:
            H.OperatorBadge("ghost", "空", "cab-pre").verify()
        self.assertEqual(ctx.exception.reason, "empty_signature")
        b = H.issue_badge("mei", "梅", "cab-pre")
        forged = dataclasses.replace(b, name="冒名")
        with self.assertRaises(H.AuthorityError) as ctx:
            forged.verify()
        self.assertEqual(ctx.exception.reason, "bad_badge_signature")

    def test_cabinet_window_revocation_and_action(self):
        b = H.issue_badge("mei", "梅", "cab-pre", valid_from=0, valid_until=1)
        b.verify(at=1, cabinet_id="cab-pre")
        with self.assertRaises(H.AuthorityError) as ctx:
            b.verify(at=2, cabinet_id="cab-pre")
        self.assertEqual(ctx.exception.reason, "badge_out_of_window")
        with self.assertRaises(H.AuthorityError) as ctx:
            b.verify(at=0, cabinet_id="cab-other")
        self.assertEqual(ctx.exception.reason, "wrong_cabinet")
        revoked = H.OperatorBadge("mei", "梅", "cab-pre", revoked=True).signed()
        with self.assertRaises(H.AuthorityError) as ctx:
            revoked.verify(at=0, cabinet_id="cab-pre")
        self.assertEqual(ctx.exception.reason, "badge_revoked")
        limited = H.issue_badge("clerk", "员", "cab-pre", roles=("receive",))
        limited.verify(at=0, cabinet_id="cab-pre", action="receive")
        with self.assertRaises(H.AuthorityError) as ctx:
            limited.verify(at=0, cabinet_id="cab-pre", action="lock")
        self.assertEqual(ctx.exception.reason, "action_not_authorized")


# --------------------------------------------------------------------------- #
# Path A: capacity-scoped batch delivery across two cabinet machines
# --------------------------------------------------------------------------- #
class PathABatchShelvingTests(unittest.TestCase):
    def setUp(self):
        self.v1, self.v2 = editions()
        self.p1, self.p2 = proofs(self.v1, self.v2)
        self.desk = H.SigningDesk(H.Approver("lin", "林", capacity=1))
        self.scope = self.v2.scope(["p_cde", "p_de"], label="preclass-batch")
        self.signoff = self.desk.sign(
            self.v2, self.scope, self.p2, at=T_BEFORE_CLASS, scope_kind=H.BATCH)
        old_desk = H.SigningDesk(H.Approver("temp-old", "旧验收", shift="old",
                                            capacity=10))
        self.legacy_v1 = old_desk.sign_full(self.v1, self.p1, at=-10)

        self.b_pre = H.issue_badge("mei", "梅", "cab-pre")
        self.b_pre2 = H.issue_badge("mei2", "梅二", "cab-pre-2")
        self.b_old = H.issue_badge("zhou", "周", "cab-old")
        self.cab_pre = H.Cabinet(
            "cab-pre", school="另一校", kind="new", clock=T_BEFORE_CLASS,
            policy=H.ReceivePolicy(allowed_versions=frozenset({"school-workbook-v2"})))
        self.cab_pre2 = H.Cabinet(
            "cab-pre-2", school="另一校", kind="new", clock=T_BEFORE_CLASS,
            policy=H.ReceivePolicy(allowed_versions=frozenset({"school-workbook-v2"})))
        self.cab_old = H.Cabinet(
            "cab-old", school="旧学校", kind="compat", clock=T_SHIFT,
            policy=H.ReceivePolicy(allowed_versions=frozenset(
                {"school-workbook-v1", "school-workbook-v2"})))
        self.cab_pre.login(self.b_pre)
        self.cab_pre2.login(self.b_pre2)
        self.cab_old.login(self.b_old)
        self.fleet = H.CabinetFleet()
        for c in (self.cab_pre, self.cab_pre2, self.cab_old):
            self.fleet.register(c)

    def test_credentials_shelve_exact_scoped_material(self):
        s1 = self.cab_pre.receive(self.signoff, self.v2.lib)
        s2 = self.cab_pre2.receive(self.signoff, self.v2.lib, badge=self.b_pre2)
        s_old = self.cab_old.receive(self.signoff, self.v2.lib)
        self.assertEqual(s1.scope_contents, self.scope.contents)
        # the other five v2 page contents are outside the batch -> withheld
        self.assertEqual(len(s1.office.material()), len(self.v2.lib.pages) - 2)
        self.assertEqual(s2.scope_contents, self.scope.contents)
        self.assertEqual(s_old.scope_contents, self.scope.contents)
        self.assertTrue(self.cab_pre.log.verify_chain())

    def test_bad_authority_and_policy_and_tamper_rejected(self):
        # no handler on a fresh cabinet
        fresh = H.Cabinet("cab-fresh")
        with self.assertRaises(H.CabinetAuthError) as ctx:
            fresh.receive(self.signoff, self.v2.lib)
        self.assertEqual(ctx.exception.reason, "no_handler")
        # wrong-cabinet badge
        other = H.issue_badge("x", "X", "cab-other")
        with self.assertRaises(H.CabinetAuthError):
            self.cab_pre.receive(self.signoff, self.v2.lib, badge=other)
        # version allow-list
        deny = H.Cabinet("cab-deny", policy=H.ReceivePolicy(
            allowed_versions=frozenset({"nope"})))
        deny.login(H.issue_badge("d", "D", "cab-deny"))
        with self.assertRaises(H.CabinetRejected) as ctx:
            deny.receive(self.signoff, self.v2.lib)
        self.assertEqual(ctx.exception.reason, "version_not_allowed")
        # content cap
        strict = H.Cabinet("cab-strict", policy=H.ReceivePolicy(
            allowed_versions=frozenset({"school-workbook-v2"}),
            allowed_contents=frozenset({H.content_of(self.v2.lib, "p_de")})))
        strict.login(H.issue_badge("s", "S", "cab-strict"))
        with self.assertRaises(H.CabinetRejected) as ctx:
            strict.receive(self.signoff, self.v2.lib)
        self.assertEqual(ctx.exception.reason, "content_out_of_policy")
        # tampered credential
        bad = dataclasses.replace(self.signoff, note="forged")
        with self.assertRaises(H.CabinetRejected) as ctx:
            self.cab_pre.receive(bad, self.v2.lib)
        self.assertEqual(ctx.exception.reason, "bad_signature")
        # library digest mismatch
        with self.assertRaises(H.CabinetRejected) as ctx:
            self.cab_pre.receive(self.signoff, self.v1.lib)
        self.assertEqual(ctx.exception.reason, "library_digest_mismatch")

    def test_preclass_pickup_crosses_to_second_machine_with_history(self):
        self.cab_pre.receive(self.signoff, self.v2.lib)
        self.cab_pre2.receive(self.signoff, self.v2.lib)
        ticket = "preclass-t"
        r = self.cab_pre.reader.open(ticket, "school-workbook-v2")
        r, s1, _ = self.cab_pre.reader.ask(r, "Q1")
        self.assertIsNotNone(s1)
        self.assertEqual(s1.status, "answered")
        self.assertEqual(s1.content, H.content_of(self.v2.lib, "p_cde"))
        # carry the public receipt as pure JSON to the other cabinet machine
        carried = H.Receipt.from_json(json.loads(json.dumps(r.to_json())))
        r2, s2, _ = self.cab_pre2.reader.ask(carried, "Q2")
        self.assertIsNotNone(s2)
        self.assertEqual(s2.status, "spent")
        self.assertEqual(s2.content, H.content_of(self.v2.lib, "p_de"))
        hist = self.fleet.booklet_history(ticket)
        self.assertEqual(
            [(h["cabinet_id"], h["wording"], h["status"]) for h in hist],
            [("cab-pre", "Q1", "answered"),
             ("cab-pre-2", "Q2", "spent")])
        # each machine's own ledger is independently retrievable
        self.assertEqual(
            [e["wording"] for e in self.cab_pre.handed_over(ticket)], ["Q1"])
        self.assertEqual(
            [e["wording"] for e in self.cab_pre2.handed_over(ticket)], ["Q2"])

    def test_withdrawal_locks_material_but_keeps_booklet_history(self):
        self.cab_pre.receive(self.signoff, self.v2.lib)
        ticket = "lock-t"
        r = self.cab_pre.open_ticket(ticket, "school-workbook-v2")
        r, s1, _ = self.cab_pre.ask(r, "Q1")
        self.assertEqual(s1.status, "answered")
        c_cde = H.content_of(self.v2.lib, "p_cde")
        ev = self.cab_pre.lock_contents("school-workbook-v2", [c_cde],
                                        reason="window withdrawal")
        self.assertEqual(ev.kind, "material_locked")
        # the recorded one-step booklet still replays to c/d/e
        evidence = H.Verifier(self.v2.lib, material={c_cde}).replay(r)
        self.assertEqual(len(evidence.survivors), 3)
        # the cabinet ledger still shows the physical hand-over
        self.assertTrue(any(
            h["wording"] == "Q1"
            and h["delivered"][0]["content"] == c_cde
            for h in self.cab_pre.booklet_history(ticket)))
        # a fresh request after the lawful withdrawal is a clear shortfall
        fresh = self.cab_pre.open_ticket("after-lock", "school-workbook-v2")
        fresh, step, note = self.cab_pre.ask(fresh, "Q1")
        self.assertIsNone(step)
        self.assertEqual(note, "no_material")
        self.assertEqual(fresh.transcript[-1].status, "withdrawn")
        self.assertEqual(fresh.transcript[-1].reason, "no_material")

    def test_evening_compat_switch_shortfall_and_transition_v1_serves(self):
        self.cab_old.receive(self.signoff, self.v2.lib)
        self.cab_old.receive(self.legacy_v1, self.v1.lib)
        self.cab_old.set_time(T_EVENING)
        result = self.cab_old.activate("school-workbook-v2")
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "scope_shortfall")
        self.assertEqual(len(result.missing), len(self.v2.lib.pages) - 2)
        self.assertTrue(self.cab_old.log.verify_chain())
        # the transitional ordinary edition activates and serves both pages
        ok = self.cab_old.activate("school-workbook-v1")
        self.assertTrue(ok.accepted, ok.reason)
        evening = self.cab_old.open_ticket("evening-t", "school-workbook-v1")
        evening, e1, _ = self.cab_old.ask(evening, "Q1")
        evening, e2, _ = self.cab_old.ask(evening, "Q2")
        self.assertEqual(e1.status, "spent")
        self.assertEqual(e1.content, H.content_of(self.v1.lib, "p_cde"))
        self.assertEqual(e2.status, "spent")
        self.assertEqual(e2.content, H.content_of(self.v1.lib, "p_de"))
        self.assertEqual(len(self.cab_old.booklet_history("evening-t")), 2)

    def test_handler_change_is_independent_content_axis(self):
        self.cab_pre.receive(self.signoff, self.v2.lib)
        content_before = len(self.cab_pre.log.content_changes())
        relief = H.issue_badge("mei-relief", "梅换班", "cab-pre")
        self.cab_pre.login(relief)
        duty = self.cab_pre.log.duty_changes()
        self.assertTrue(any(e.kind == "handler_changed" for e in duty))
        self.assertEqual(len(self.cab_pre.log.content_changes()), content_before)
        obs = self.fleet.observations()
        self.assertTrue(obs["content"])
        self.assertTrue(obs["duty"])
        # event sequence numbers never overlap across the two axes within a log
        for cab in self.fleet.cabinets:
            cseq = {e.seq for e in cab.log.content_changes()}
            dseq = {e.seq for e in cab.log.duty_changes()}
            self.assertFalse(cseq & dseq)
        self.assertTrue(self.fleet.verify_chains())


# --------------------------------------------------------------------------- #
# Path B: centralized full compat sign-off with evening gate
# --------------------------------------------------------------------------- #
class PathBCentralizedCompatTests(unittest.TestCase):
    def test_full_signoff_gates_then_activates_evening_and_preclass_uses_v1(self):
        v1, v2 = editions()
        p1, p2 = proofs(v1, v2, routes=("office",))
        desk = H.SigningDesk(H.Approver("lin", "林", capacity=1))
        compat = desk.sign_full(v2, p2, effective_after=T_EVENING, at=T_SHIFT)
        self.assertEqual(compat.scope_kind, H.FULL)

        # The other school's pre-class demand is met by the still-valid
        # transitional ordinary v1 (the old acceptor's full sign-off).
        old_desk = H.SigningDesk(H.Approver("old", "旧验收", capacity=10))
        legacy_v1 = old_desk.sign_full(v1, p1)
        cab_new = H.Cabinet(
            "cab-new", kind="new", clock=T_BEFORE_CLASS,
            policy=H.ReceivePolicy(allowed_versions=frozenset(
                {"school-workbook-v1", "school-workbook-v2"})))
        cab_new.login(H.issue_badge("m", "M", "cab-new"))
        cab_new.receive(legacy_v1, v1.lib)
        self.assertTrue(cab_new.activate("school-workbook-v1").accepted)
        pre = cab_new.open_ticket("preclass", "school-workbook-v1")
        pre, s1, _ = cab_new.ask(pre, "Q1")
        pre, s2, _ = cab_new.ask(pre, "Q2")
        self.assertEqual((s1.status, s2.status), ("spent", "spent"))
        self.assertEqual(s1.content, H.content_of(v1.lib, "p_cde"))
        self.assertEqual(s2.content, H.content_of(v1.lib, "p_de"))

        # The old compat cabinet cannot switch before the evening gate.
        cab_old = H.Cabinet(
            "cab-old-compat", kind="compat", clock=T_SHIFT,
            policy=H.ReceivePolicy(allowed_versions=frozenset(
                {"school-workbook-v2"})))
        cab_old.login(H.issue_badge("z", "Z", "cab-old-compat"))
        cab_old.receive(compat, v2.lib)
        early = cab_old.activate("school-workbook-v2", at=T_BEFORE_CLASS)
        self.assertFalse(early.accepted)
        self.assertEqual(early.reason, "gate_closed")
        # After evening class the centralized version takes effect and serves
        # the substitute-first two-pickup path.
        cab_old.set_time(T_EVENING)
        late = cab_old.activate("school-workbook-v2")
        self.assertTrue(late.accepted, late.reason)
        eve = cab_old.open_ticket("evening", "school-workbook-v2")
        eve, a, _ = cab_old.ask(eve, "Q1")
        eve, b, _ = cab_old.ask(eve, "Q2")
        self.assertEqual(a.status, "answered")
        self.assertEqual(a.content, H.content_of(v2.lib, "p_cde"))
        self.assertEqual(b.status, "spent")
        self.assertEqual(b.content, H.content_of(v2.lib, "p_de"))


# --------------------------------------------------------------------------- #
# Reader-side secrecy and audit chain integrity
# --------------------------------------------------------------------------- #
class ReaderBoundaryTests(unittest.TestCase):
    def test_reader_face_exposes_only_public_records(self):
        lib = load("final_asym.json")
        version = H.Version("finalasym", lib)
        proof = H.CuratorSide().issue(version, routes=("office",))
        desk = H.SigningDesk(H.Approver("sec", "检查", capacity=5))
        so = desk.sign_full(version, proof)
        cab = H.Cabinet("cab-reader")
        cab.login(H.issue_badge("r", "R", "cab-reader"))
        cab.receive(so, lib)
        cab.activate("finalasym")
        reader = cab.reader
        self.assertEqual(
            {n for n in dir(reader) if not n.startswith("_")},
            {"open", "menu", "ask", "pages_taken"})
        r = reader.open("t")
        for w in ("Q1 split b or def", "Q2 split a,b or cde"):
            r, _, _ = reader.ask(r, w)
        r, qf, _ = reader.ask(r, "QF final de")
        self.assertEqual(qf.status, "spent")
        self.assertEqual(qf.content, H.content_of(lib, "p_de"))
        record = json.dumps(r.to_json(), ensure_ascii=False)
        self.assertNotIn("p_cd", record)
        self.assertNotIn("p_de", record)
        self.assertNotIn("signature", record)
        self.assertNotIn("signer", record)
        self.assertNotIn("truth", record)
        self.assertNotIn(H.content_of(lib, "p_cd"), record)
        # a page id is not a question wording -> nothing internal is fetchable
        with self.assertRaises(KeyError):
            reader.ask(r, "p_cd")

    def test_audit_chain_detects_tampering(self):
        log = H.AuditLog(owner="test")
        e = log.append("material_shelved", actor="a", target="c", version="v")
        self.assertTrue(log.verify_chain())
        tampered = H.AuditEvent(
            seq=e.seq, kind=e.kind, at=e.at, actor="attacker", target=e.target,
            payload=dict(e.payload), prev=e.prev, digest=e.digest)
        log._events[0] = tampered
        self.assertFalse(log.verify_chain())


if __name__ == "__main__":
    unittest.main()
