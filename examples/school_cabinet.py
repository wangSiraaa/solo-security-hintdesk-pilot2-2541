#!/usr/bin/env python3
"""School-cabinet delivery rehearsal — the one route this task hands over.

Story (Path A: lawful content batched under the on-duty approver's capacity):

* The temporary acceptor has changed shifts.  The ordinary original edition
  (``school-workbook-v1``, path ``spent/spent``) is already on the school
  cabinets; the new substitute-first supplement (``school-workbook-v2``,
  path ``answered/spent``) needs the new version+scope publication sign-off.
* The on-duty approver holds capacity for exactly ONE new version this shift.
  The other school must open its new class *before class*; the old school's
  compat cabinet may switch only *after evening class*.
* We spend the one capacity on a narrow, signed material batch covering the
  exact two contents the pre-class class redeems (``p_cde`` via the compliant
  first-sheet substitute, then ``p_de``).  The pre-class reader really takes
  the first page at ``cab-new-pre`` and the second page at *another* cabinet
  machine ``cab-new-pre-2``; both machines keep hand-over history.
* The old compat cabinet receives the same batch but cannot perform a full
  version switch: at the evening window its ``activate`` returns a clear
  ``scope_shortfall`` (欠交, with the missing range).  The transitional v1
  edition stays live and its evening reader really collects both pages
  (可领).  Either terminal outcome is explicit and reviewable.
* A lawful in-window withdrawal of the already-delivered ``p_cde`` content
  locks it on the pre-class cabinet: the collected booklet's receipt still
  replays to the same survivors (history preserved), while a brand-new
  first request is honestly withdrawn ``no_material``.
* Badges/signatures/policy are enforced; empty signatures, the answer key and
  unselected alternative pages never reach the reader face; a handler swap is
  observed as a duty event independent of content-evidence events.

Run:  python3 examples/school_cabinet.py
Exit code 0 means every check passed.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import hintdesk as H  # noqa: E402
from hintdesk import (  # noqa: E402
    Approver, AuthorityError, Cabinet, CabinetFleet, CabinetRejected,
    CuratorSide, Library, OperatorBadge, ReceivePolicy, SigningCapacityError,
    SigningDesk, SigningError, Version, Verifier, content_of, issue_badge,
)
from hintdesk.audit import ACTIVATION_DENIED  # noqa: E402

EX = Path(__file__).resolve().parent

# Logical clock ticks for the school day.
T_SHIFT_START = 0
T_BEFORE_CLASS = 1
T_EVENING_END = 2

CHECKS: list[tuple[str, bool, str]] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    CHECKS.append((name, bool(condition), detail))
    mark = "PASS" if condition else "FAIL"
    print(f"  [{mark}] {name}" + (f" -- {detail}" if detail and not condition else ""))
    if not condition:
        raise AssertionError(f"check failed: {name} {detail}")


def load_editions() -> tuple[H.Version, H.Version, dict[str, str]]:
    v1_lib = Library.from_file(EX / "school_original.json")
    v2_lib = Library.from_file(EX / "school_supplement.json")
    v1 = Version("school-workbook-v1", v1_lib, kind="original",
                 note="普通版：Q1 主页 p_cde、Q2 主页 p_de，spent/spent")
    v2 = Version("school-workbook-v2", v2_lib, kind="supplement",
                 note="补订版：首张以合规替代页 p_cde 承接，answered/spent")
    contents = {
        "c_cde_v1": content_of(v1_lib, "p_cde"),
        "c_de_v1": content_of(v1_lib, "p_de"),
        "c_cde_v2": content_of(v2_lib, "p_cde"),
        "c_de_v2": content_of(v2_lib, "p_de"),
    }
    return v1, v2, contents


def section(title: str) -> None:
    print(f"\n=== {title} ===")


# --------------------------------------------------------------------------- #
# 1. Curator proofs back the original and the substitute-first supplement
# --------------------------------------------------------------------------- #
def check_curator_proofs(v1: H.Version, v2: H.Version) -> tuple[object, object]:
    section("1. 策展侧可办证明：不同实际领用结果支持原版 / 补订版")
    curator = CuratorSide()
    proof1 = curator.issue(v1, at=T_SHIFT_START)
    proof2 = curator.issue(v2, at=T_SHIFT_START)
    check("原版证明可信且两次交付均为 spent",
          proof1.credible and proof1.path_statuses() == ("spent", "spent"),
          str(proof1.path_statuses()))
    check("原版幸存者计数 5 -> 3 -> 2",
          proof1.survivor_counts() == (3, 2), str(proof1.survivor_counts()))
    check("补订版证明可信且首张为合规替代 answered",
          proof2.credible and proof2.path_statuses() == ("answered", "spent"),
          str(proof2.path_statuses()))
    check("补订版幸存者计数同样 5 -> 3 -> 2（两张提示兑现）",
          proof2.survivor_counts() == (3, 2), str(proof2.survivor_counts()))
    check("两份证明内容摘要不同（版本证据独立）",
          proof1.digest != proof2.digest and proof1.library_digest != proof2.library_digest)
    # Tamper-evident proof: flipping the verdict breaks the digest.
    tampered = dataclasses.replace(proof2, admit={**proof2.admit, "two_useful": False})
    check("证明被改动后完整性校验失败", not tampered.verify())
    return proof1, proof2


# --------------------------------------------------------------------------- #
# 2. Signing desk: version+scope credential, non-empty signature, capacity
# --------------------------------------------------------------------------- #
def check_signing(
    v1: H.Version, v2: H.Version, proof1: H.FeasibilityProof, proof2: H.FeasibilityProof
) -> tuple[H.Signoff, H.Signoff, H.SigningDesk]:
    section("2. 出版审签：具体到版本与材料范围；空签名/超能力拒绝")
    approver = Approver("lin-on-duty", "林当班审批", shift="day-shift-2542", capacity=1)
    desk = SigningDesk(approver)

    # The one capacity is spent on the pre-class batch of v2.
    batch_pages = ["p_cde", "p_de"]
    scope = v2.scope(batch_pages, label="preclass-batch-2pages")
    check("批范围只含两张提示实际兑现的内容（2/7 页）", scope.size == 2, f"size={scope.size}")
    signoff = desk.sign(v2, scope, proof2, at=T_BEFORE_CLASS, scope_kind="batch",
                        note="另一校课前新班：合法内容分批上架（第一批）")
    check("审签凭件带非空签名与签人", signoff.is_signed and signoff.signature != "")
    signoff.verify()  # raises if invalid
    check("凭件自验通过（版本/范围/证明绑定）", True)

    # Capacity is exactly one new version this shift.
    try:
        desk.sign_full(v2, proof2, at=T_EVENING_END, effective_after=T_EVENING_END)
        check("当班审批第二版本被容量拒绝", False)
    except SigningCapacityError as exc:
        check("当班审批容量=1，第二次签新被拒", exc.reason == "approver_capacity_exhausted",
              exc.reason)
    check("审签台审计链完整", desk.log.verify_chain())

    # Empty signer / empty signature are never valid.
    try:
        SigningDesk(Approver("", "无名", capacity=1)).sign(
            v2, scope, proof2)
        check("空签人不能建签", False)
    except SigningError as exc:
        check("空签人在签发处被拒", exc.reason == "empty_signer", exc.reason)

    empty_sig = dataclasses.replace(signoff, signature="")
    try:
        empty_sig.verify()
        check("空签名凭件验证失败", False)
    except SigningError as exc:
        check("空签名凭件不可通过验证", exc.reason == "empty_signature", exc.reason)

    tampered = dataclasses.replace(signoff, note="tampered")
    try:
        tampered.verify()
        check("篡改凭件签名校验失败", False)
    except SigningError as exc:
        check("篡改凭件被签名校验拒绝", exc.reason == "bad_signature", exc.reason)

    # The old ordinary v1 already carries a legacy full sign-off from the
    # previous shift's temporary acceptor (the handover that prompted this).
    old_approver = Approver("temp-acceptor-old", "临时验收人(旧班)",
                            shift="previous-shift", capacity=10)
    old_desk = SigningDesk(old_approver)
    legacy_v1 = old_desk.sign_full(v1, proof1, at=-100, note="旧班临时验收人签发的普通版")
    check("旧版普通审签（上一班）仍可复核", legacy_v1.verify() is None)
    return signoff, legacy_v1, desk


# --------------------------------------------------------------------------- #
# 3. Badges: the cabinet's registered handler authority
# --------------------------------------------------------------------------- #
def check_badges() -> dict[str, H.OperatorBadge]:
    section("3. 外校柜挂牌人有效权")
    badges = {
        "pre": issue_badge("mei-tag", "梅挂牌", "cab-new-pre"),
        "pre2": issue_badge("mei-tag-2", "梅二柜", "cab-new-pre-2"),
        "old": issue_badge("zhou-tag", "周挂牌", "cab-old-compat"),
        "relief": issue_badge("zhou-relief", "周换班接手", "cab-old-compat"),
    }
    for b in badges.values():
        b.verify(at=T_EVENING_END, cabinet_id=b.cabinet_id, action="handle")
    check("三台柜的挂牌人徽章签名/窗口/柜号有效", True)

    try:
        OperatorBadge("ghost", "空签", "cab-new-pre").verify()
        check("无签名徽章被拒", False)
    except AuthorityError as exc:
        check("无签名徽章被拒", exc.reason == "empty_signature", exc.reason)

    wrong = issue_badge("stranger", "外人", "cab-other")
    cab_probe = Cabinet("cab-new-pre", clock=T_BEFORE_CLASS)
    try:
        cab_probe.login(wrong)
        check("他柜挂牌人不能登录本柜", False)
    except AuthorityError as exc:
        check("跨柜挂牌人被拒", exc.reason == "wrong_cabinet", exc.reason)

    expired = issue_badge("old-hand", "过期牌", "cab-new-pre",
                          valid_from=0, valid_until=1)
    try:
        cab_probe.login(expired)  # cabinet clock is T_BEFORE_CLASS=1 -> within? valid_until=1 ok
        cab_probe.set_time(T_EVENING_END)
        cab_probe.login(expired)
        check("窗口外徽章被拒", False)
    except AuthorityError as exc:
        check("有效期窗口外徽章被拒", exc.reason == "badge_out_of_window", exc.reason)

    revoked = OperatorBadge(operator_id="revoked-hand", name="已撤牌",
                            cabinet_id="cab-new-pre", revoked=True).signed()
    try:
        cab_probe.login(revoked)
        check("已撤销挂牌人被拒", False)
    except AuthorityError as exc:
        check("已撤销挂牌人被拒", exc.reason == "badge_revoked", exc.reason)
    return badges


# --------------------------------------------------------------------------- #
# 4. Path A main delivery: pre-class real pickup across two cabinet machines
# --------------------------------------------------------------------------- #
def check_path_a_delivery(
    v1: H.Version, v2: H.Version, signoff: H.Signoff, legacy_v1: H.Signoff,
    badges: dict[str, H.OperatorBadge],
) -> tuple[CabinetFleet, Cabinet, Cabinet, Cabinet, H.Receipt]:
    section("4. 一路交付（分批上架）：课前请求在柜机真实领到内容，另一台柜机实领一页")
    policy_new = ReceivePolicy(allowed_versions=frozenset({"school-workbook-v2"}))
    policy_old = ReceivePolicy(
        allowed_versions=frozenset({"school-workbook-v1", "school-workbook-v2"}),
        require_full_for_switch=True, allow_legacy_transition=True)

    cab_pre = Cabinet("cab-new-pre", school="另一校（课前新班）", kind="new",
                      policy=policy_new, clock=T_BEFORE_CLASS)
    cab_pre_2 = Cabinet("cab-new-pre-2", school="另一校（第二台柜机）", kind="new",
                        policy=policy_new, clock=T_BEFORE_CLASS)
    cab_old = Cabinet("cab-old-compat", school="旧学校（兼容柜）", kind="compat",
                      policy=policy_old, clock=T_SHIFT_START)

    cab_pre.login(badges["pre"])
    cab_pre_2.login(badges["pre2"])
    cab_old.login(badges["old"])

    shelf_pre = cab_pre.receive(signoff, v2.lib)
    shelf_pre_2 = cab_pre_2.receive(signoff, v2.lib)
    shelf_old = cab_old.receive(signoff, v2.lib)  # same batch reaches the compat cabinet
    check("课前柜凭件上架：仅批范围 2 个内容可兑",
          shelf_pre.scope_contents == signoff.scope.contents
          and len(shelf_pre.office.material()) == len(v2.lib.pages) - 2,
          f"withheld={len(shelf_pre.office.material())}")
    check("第二台柜机同样凭件上架（供货可跨机）",
          shelf_pre_2.station is not shelf_pre.station
          and shelf_pre_2.scope_contents == shelf_pre.scope_contents)
    check("旧兼容柜只收到批范围（接收内容限制）",
          shelf_old.scope_contents == signoff.scope.contents
          and len(shelf_old.office.material()) == len(v2.lib.pages) - 2)

    # Policy negative: a cabinet whose allow-list excludes v2 rejects.
    cab_deny = Cabinet("cab-deny", policy=ReceivePolicy(
        allowed_versions=frozenset({"other-edition"})))
    cab_deny.login(issue_badge("deny", "拒入柜", "cab-deny"))
    try:
        cab_deny.receive(signoff, v2.lib)
        check("不在接收版本白名单的凭件被拒", False)
    except CabinetRejected as exc:
        check("版本白名单限制生效", exc.reason == "version_not_allowed", exc.reason)

    # The compliant pre-class request: first page at cabinet 1 (substitute path).
    ticket = "preclass-new-class-ticket"
    receipt = cab_pre.reader.open(ticket, "school-workbook-v2")
    receipt, step1, note1 = cab_pre.reader.ask(receipt, "Q1")
    c_cde_v2 = content_of(v2.lib, "p_cde")
    check("课前请求 Q1 真实领到合规替代页 p_cde（answered）",
          step1 is not None and step1.status == "answered"
          and step1.content == c_cde_v2 and step1.delivered[0].text == "cde",
          f"status={getattr(step1, 'status', None)} note={note1}")

    # Carry the public receipt to ANOTHER cabinet machine and collect the second page.
    carried = H.Receipt.from_json(json.loads(json.dumps(receipt.to_json())))
    receipt2, step2, note2 = cab_pre_2.reader.ask(carried, "Q2")
    c_de_v2 = content_of(v2.lib, "p_de")
    check("另一台柜机凭回执实领第二页 p_de（spent）",
          step2 is not None and step2.status == "spent"
          and step2.content == c_de_v2 and step2.delivered[0].text == "de",
          f"status={getattr(step2, 'status', None)} note={note2}")
    receipt = receipt2

    fleet = CabinetFleet()
    for cab in (cab_pre, cab_pre_2, cab_old, cab_deny):
        fleet.register(cab)
    history = fleet.booklet_history(ticket)
    words = [(h["cabinet_id"], h["wording"], h["status"]) for h in history]
    check("已领簿跨柜留可复核历史（两台机各一条实物交接）",
          ("cab-new-pre", "Q1", "answered") in words
          and ("cab-new-pre-2", "Q2", "spent") in words, str(words))
    check("柜机审计链全部完整", fleet.verify_chains())
    return fleet, cab_pre, cab_pre_2, cab_old, receipt


# --------------------------------------------------------------------------- #
# 5. Withdrawal window: lock withdrawn material; history survives; new ask loses
# --------------------------------------------------------------------------- #
def check_withdrawal_window(
    v2: H.Version, cab_pre: Cabinet, receipt: H.Receipt
) -> None:
    section("5. 窗口内材料合法撤出：锁住已撤材料，已领簿历史可复核")
    c_cde = content_of(v2.lib, "p_cde")
    event = cab_pre.lock_contents(
        "school-workbook-v2", [c_cde], reason="课前窗口内 p_cde 材料被合法撤出")
    check("锁定事件入审计链且记录内容/原因",
          event.kind == "material_locked" and c_cde in event.payload["contents"])

    # The already-collected one-step booklet (Q1) still replays to the three
    # worlds c/d/e -- withdrawal must not erase a past delivery.
    one_step = receipt  # receipt here is the full two-step ticket; rebuild the Q1-only view
    q1_only = H.Receipt.build(
        ticket=receipt.ticket, library=receipt.library,
        puzzle_id=receipt.puzzle_id, transcript=receipt.transcript[:1])
    evidence = Verifier(v2.lib, material={c_cde}).replay(q1_only)
    check("撤出后旧回执证据仍为 3 个候选（PAST_DELIVERY 不被抹除）",
          len(evidence.survivors) == 3, str([list(a) for a in evidence.survivors]))
    full_evidence = Verifier(v2.lib, material={c_cde}).replay(receipt)
    check("完整两页已领簿回放仍收敛到 d/e 两个答案",
          len(full_evidence.survivors) == 2,
          str([list(a) for a in full_evidence.survivors]))

    hist = cab_pre.booklet_history(receipt.ticket)
    check("柜面交接台账保留已领页记录",
          any(h["wording"] == "Q1" and h["delivered"][0]["content"] == c_cde
              for h in hist))

    # A NEW first request after the lawful withdrawal gets a clear no_material.
    fresh = cab_pre.open_ticket("after-withdrawal-ticket", "school-workbook-v2")
    fresh, _step, note = cab_pre.ask(fresh, "Q1")
    last = fresh.transcript[-1]
    check("撤出后的新请求得到清楚的欠交结果 withdrawn/no_material",
          last.status == "withdrawn" and last.reason == "no_material"
          and last.delivered == () and note == "no_material",
          f"{last.status}/{last.reason}")


# --------------------------------------------------------------------------- #
# 6. Reader secrecy: no empty signatures, answer key, or unselected alternatives
# --------------------------------------------------------------------------- #
def check_reader_boundary() -> None:
    section("6. 读者端边界：空签名 / 内部题解 / 未获选备选页均不可取得")
    lib = Library.from_file(ROOT / "examples" / "final_asym.json")
    version = Version("finalasym-edition", lib, kind="demo")
    proof = CuratorSide().issue(version, routes=("office",))
    desk = SigningDesk(Approver("secret-check", "保密检查", capacity=5))
    signoff = desk.sign_full(version, proof)
    cab = Cabinet("cab-reader-check")
    cab.login(issue_badge("reader-checker", "检查员", "cab-reader-check"))
    cab.receive(signoff, lib)
    activated = cab.activate(version.version_id)
    check("读者检查柜版本已生效", activated.accepted, activated.reason)

    reader = cab.reader
    public = {n for n in dir(reader) if not n.startswith("_")}
    check("读者端只有 open/menu/ask/pages_taken 四个公开面",
          public == {"open", "menu", "ask", "pages_taken"}, str(public))

    alt_cd = content_of(lib, "p_cd")
    primary_de = content_of(lib, "p_de")
    r = reader.open("reader-boundary-t")
    # Ticket A of final_asym: Q1 (b or def) then Q2 (a,b or cde) leaves {d,e};
    # the final's primary p_de is safe and delivered -- its alternative p_cd
    # stays unselected and must never reach the reader.
    for wording in ["Q1 split b or def", "Q2 split a,b or cde"]:
        r, _, _ = reader.ask(r, wording)
    r, qf_step, _ = reader.ask(r, "QF final de")
    check("票 A 的末页走主页 p_de（spent），备选 p_cd 未获选",
          qf_step is not None and qf_step.status == "spent"
          and qf_step.content == primary_de,
          f"status={getattr(qf_step, 'status', None)}")

    record_json = json.dumps(r.to_json(), ensure_ascii=False)
    check("读者记录不含任何页面 id（p_cd/p_de 等）",
          "p_cd" not in record_json and "p_de" not in record_json
          and "p_cde" not in record_json)
    check("未获选备选页 p_cd 的内容从未出现在读者记录", alt_cd not in record_json)
    check("实际主页内容在记录中（读者拿到了该页）", primary_de in record_json)
    check("读者记录不含真值/内部陈述键/签名等题解字段",
          '"truth"' not in record_json and "eq_" not in record_json
          and "in_cd" not in record_json and "signature" not in record_json
          and "signer" not in record_json)
    # The truth itself must not be reachable through the reader facade.
    check("ReaderEndpoint 不持有柜内/题库引用",
          not hasattr(reader, "_cabinet") and not hasattr(reader, "library"))
    # Asking for an unselected alternative *by page id* is not a question.
    try:
        reader.ask(r, "p_cd")
        check("按页面 id 索取备选页被拒", False)
    except KeyError:
        check("按页面 id 索取内部/备选页无此问题（不可取得）", True)


# --------------------------------------------------------------------------- #
# 7. Evening compat terminal: clear shortfall for v2 switch; v1 transition serves
# --------------------------------------------------------------------------- #
def check_evening_terminal(
    v1: H.Version, v2: H.Version, legacy_v1: H.Signoff,
    cab_old: Cabinet, badges: dict[str, H.OperatorBadge],
) -> None:
    section("7. 晚课变更后的兼容柜：新版换版清楚欠交；过渡旧版清楚可领")
    cab_old.set_time(T_EVENING_END)
    result = cab_old.activate("school-workbook-v2")
    check("晚课窗口对批范围执行换版 -> 明确 scope_shortfall（欠交）",
          (not result.accepted) and result.reason == "scope_shortfall"
          and len(result.missing) == len(v2.lib.pages) - 2,
          f"{result.reason} missing={len(result.missing)}")
    check("欠交结果附带缺失材料范围（可复核）", len(result.missing) == 5)
    denied = cab_old.log.events(ACTIVATION_DENIED)
    check("换版拒绝写入审计链", len(denied) >= 1 and cab_old.log.verify_chain())

    # The transitional ordinary v1 is still signed and shelved; the evening
    # reader can really collect both pages from it (we chose to allow the old
    # version to remain during transition).
    cab_old.receive(legacy_v1, v1.lib)
    activated = cab_old.activate("school-workbook-v1")
    check("过渡旧版 v1 生效（allow_legacy_transition）", activated.accepted)
    evening = cab_old.open_ticket("evening-reader-t", "school-workbook-v1")
    evening, e1, _ = cab_old.ask(evening, "Q1")
    evening, e2, _ = cab_old.ask(evening, "Q2")
    check("晚课终端旧版 Q1 实领 p_cde（可领）",
          e1 is not None and e1.status == "spent"
          and e1.content == content_of(v1.lib, "p_cde"))
    check("晚课终端旧版 Q2 实领 p_de（可领）",
          e2 is not None and e2.status == "spent"
          and e2.content == content_of(v1.lib, "p_de"))
    check("晚课终端交接历史可复核",
          len(cab_old.booklet_history("evening-reader-t")) == 2)

    # Changing only the handler duty is an independent observation axis.
    before_content = len(cab_old.log.content_changes())
    cab_old.login(badges["relief"])
    after = cab_old.log
    duty_events = after.duty_changes()
    check("换接柜人产生 handler_changed 职责事件",
          any(e.kind == "handler_changed" and e.payload.get("previous_operator") == "zhou-tag"
              and e.payload.get("new_operator") == "zhou-relief" for e in duty_events))
    check("只换接柜人不产生任何内容证据事件",
          len(after.content_changes()) == before_content)
    check("换班后新挂牌人可继续管理（锁/换版授权有效）",
          cab_old.handler.operator_id == "zhou-relief")


# --------------------------------------------------------------------------- #
# 8. Independent observation across the fleet + final chain verification
# --------------------------------------------------------------------------- #
def check_independent_observations(fleet: CabinetFleet) -> None:
    section("8. 全局独立观测：内容证据变化 vs 只换接柜人职责")
    obs = fleet.observations()
    content_kinds = {e.kind for _, e in obs["content"]}
    duty_kinds = {e.kind for _, e in obs["duty"]}
    check("内容轴包含 shelved/locked/activation 等证据事件",
          {"material_shelved", "material_locked", "activation_denied"} <= content_kinds,
          str(sorted(content_kinds)))
    check("职责轴只含登录/换牌事件",
          duty_kinds <= {"handler_logged_in", "handler_changed"} and duty_kinds,
          str(sorted(duty_kinds)))
    check("两条观测轴互不重叠", not ({e.seq for _, e in obs["content"]} &
                                     {e.seq for _, e in obs["duty"]}))
    check("全机审计哈希链可验证", fleet.verify_chains())


def main() -> int:
    print("hintdesk · 外校书柜新版交付复演（Path A：容量内分批上架）")
    v1, v2, _contents = load_editions()
    proof1, proof2 = check_curator_proofs(v1, v2)
    signoff, legacy_v1, _desk = check_signing(v1, v2, proof1, proof2)
    badges = check_badges()
    fleet, cab_pre, _cab_pre_2, cab_old, receipt = check_path_a_delivery(
        v1, v2, signoff, legacy_v1, badges)
    check_withdrawal_window(v2, cab_pre, receipt)
    check_reader_boundary()
    check_evening_terminal(v1, v2, legacy_v1, cab_old, badges)
    check_independent_observations(fleet)

    print(f"\n全部 {len(CHECKS)} 项检查通过。")
    print("结论：临时验收人换班后，新的版本+材料范围出版审签链仍可把合规新版")
    print("送入外校书柜；课前请求跨两台柜机真实领到两张提示，晚课兼容终端的")
    print("换版欠交与过渡旧版可领均有清楚、可复核的结果。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(f"\nREHEARSAL FAILED: {exc}", file=sys.stderr)
        raise SystemExit(1)
