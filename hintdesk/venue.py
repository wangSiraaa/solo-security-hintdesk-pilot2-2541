"""Venue orchestration: the two-zone 甲/乙 screen-sharing scenario.

This wires the existing two-station hint system to :mod:`hintdesk.screen` and
stages the exact acceptance story from the task:

* zones **甲 (A)** and **乙 (B)** each register a 提示单 (``HintSheet``) for the
  same round library (the two simultaneous Q&A sessions share one puzzle);
* at the appointed time 甲's ticket is owed one useful hint at the promised
  level; 乙 at that moment can only take part through the shared public screen;
* the two materials arrive at the venue one after another (material ledger
  changes drive a different *real* delivery);
* the host either (Route P) puts a version safe for every group present on the
  public screen, or (Route D) sends 甲's finer hint to a validated independent
  private device while the shared screen carries a separately legal frame;
* the two discriminating axes are run as controlled experiments: changing only
  the material changes the emitted frame; changing only the audience scope
  changes the emitted frame;
* every permission gate (host grant, device enrolment/zone/scope/vacancy,
  channel, boundary, party read-back) is exercised and its reviewable reason
  recorded.

``run_demo`` performs one real end-to-end display and returns a
:class:`DemoReport`; it never fakes a frame -- every published picture is a
``Frame`` built from a real station ledger record.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .content import Library
from .engine import content_of
from .receipts import Receipt
from .screen import (
    ALL_ACTIONS,
    PRIVATE,
    PUBLIC,
    PROMISE_ONE_USEFUL,
    AudienceScope,
    Frame,
    ScreenController,
    ScreenDenied,
    TicketDesk,
    Viewer,
)

ROOT = Path(__file__).resolve().parent.parent
VENUE_LIBRARY_PATH = ROOT / "examples" / "venue.json"

Q1 = "第一问：本场答案落在哪组？"
Q2 = "第二问：能否再缩一档？"

ZONE_A = "A"   # 甲活动区
ZONE_B = "B"   # 乙活动区

PUB_SCREEN = "PUB-1"
PRIVATE_DEVICE = "DEV-A1"
PRIVATE_SCREEN = "DEV-A1"

HOST = "host-lin"            # 主持人 林澜
HOST_AXIS = "host-axis"      # grant covering the experiment screens


def load_venue_library(path: str | Path | None = None) -> Library:
    return Library.from_file(str(path or VENUE_LIBRARY_PATH))


def empty_receipt(lib: Library, ticket_id: str) -> Receipt:
    return Receipt.build(ticket=ticket_id, library=lib.digest,
                         puzzle_id=lib.puzzle_id, transcript=())


class Venue:
    """Composition root for one museum venue: a :class:`TicketDesk` (zones,
    tickets, real station deliveries) wired to a :class:`ScreenController`
    (screens, audience boundary, host grants, device slots, audit).

    The functional scenario builders (:func:`build_main_venue`,
    :func:`run_demo`) use the same two objects; this facade is the convenient
    API for a live venue or an external test harness.
    """

    def __init__(self, lib: Library | None = None, *,
                 controller: ScreenController | None = None,
                 desk: TicketDesk | None = None) -> None:
        self.controller = controller or ScreenController()
        self.desk = desk or TicketDesk(self.controller)
        self.lib = lib

    # -- zones / sheets / tickets ------------------------------------------
    def add_zone(self, zone_id: str, lib: Library | None = None, **kwargs: Any):
        lib = lib or self.lib
        if lib is None:
            raise ValueError("a Library is required to register a zone")
        self.lib = lib
        return self.desk.register_zone(zone_id, lib, **kwargs)

    def register_ticket(self, ticket_id: str, zone_id: str, **kwargs: Any):
        return self.desk.register_ticket(ticket_id, zone_id, **kwargs)

    def plan(self, ticket_id: str, wording: str | None = None, **kwargs: Any):
        return self.desk.plan(ticket_id, wording, **kwargs)

    def issue(self, ticket_id: str, wording: str | None = None, **kwargs: Any):
        return self.desk.issue(ticket_id, wording, **kwargs)

    def arrive_material(self, zone_id: str, content: str) -> None:
        self.desk.arrive(zone_id, content)

    def recall_material(self, zone_id: str, content: str, note: str = "") -> None:
        self.desk.recall(zone_id, content, note)

    # -- screens / hosts / devices / audience ------------------------------
    def authorize_host(self, host_id: str, **kwargs: Any):
        return self.controller.authorize_host(host_id, **kwargs)

    def add_screen(self, screen_id: str, kind: str = PUBLIC, **kwargs: Any):
        return self.controller.register_screen(screen_id, kind, **kwargs)

    def add_device(self, device_id: str, zone_id: str, **kwargs: Any):
        return self.controller.devices.register_device(device_id, zone_id, **kwargs)

    def connect_device(self, device_id: str, viewer: Viewer,
                       scope: AudienceScope | None = None, **kwargs: Any):
        return self.controller.devices.connect(device_id, viewer, scope, **kwargs)

    def release_device(self, device_id: str | None = None,
                       slot_id: str | None = None):
        return self.controller.devices.release(device_id, slot_id)

    def set_audience(self, scope: AudienceScope) -> AudienceScope:
        return self.controller.set_audience(scope)

    # -- projection actions --------------------------------------------------
    def publish(self, screen_id: str, frame: Frame | Any, **kwargs: Any):
        return self.controller.publish(screen_id, frame, **kwargs)

    def select(self, screen_id: str, candidates: Any, **kwargs: Any):
        return self.controller.select(screen_id, candidates, **kwargs)

    def pick(self, screen_id: str, **kwargs: Any):
        return self.controller.pick(screen_id, **kwargs)

    def withdraw(self, screen_id: str, host: Any = None, **kwargs: Any):
        return self.controller.withdraw(screen_id, host, **kwargs)

    def view(self, screen_id: str) -> dict[str, Any]:
        return self.controller.screen_view(screen_id)

    def current_frame(self, screen_id: str) -> Frame | None:
        return self.controller.current_frame(screen_id)

    def audit(self, screen_id: str | None = None) -> list[dict[str, Any]]:
        return self.controller.audit(screen_id)

    def party_readback(self, ticket_id: str, viewer: Viewer | None = None):
        return self.controller.party_readback(ticket_id, viewer)

    def ticket_readback(self, ticket_id: str):
        return self.desk.readback(ticket_id)

    def ingest_station(self, station: Any, lib: Library, **kwargs: Any):
        return self.controller.ingest_station(station, lib, **kwargs)

    @classmethod
    def demo(cls, *, verbose: bool = True) -> DemoReport:
        return run_demo(verbose=verbose)


def serve_real_frame(
    lib: Library,
    wording: str,
    *,
    withheld_contents: list[str] | tuple[str, ...],
    ticket_id: str,
    zone_id: str,
    controller: ScreenController,
    channel: str = PUBLIC,
    promised_level: int = PROMISE_ONE_USEFUL,
) -> tuple[Frame, Receipt, Any, Any]:
    """Drive a real inner-office station under a material ledger and ingest the
    page it physically handed out as a frame.  Returns (frame, receipt, station, step)."""
    from .desk import InnerOffice
    from .station import OfficeRouteAdapter, Station

    office = InnerOffice(lib, withheld=tuple(withheld_contents))
    station = Station(OfficeRouteAdapter(office))
    receipt = station.open(ticket_id)
    receipt, step, _note = station.ask(receipt, wording)
    frames = controller.ingest_station(
        station, lib, zone_id=zone_id, channel=channel,
        promised_level=promised_level)
    frame = next(f for f in frames if f.source_ticket == ticket_id)
    return frame, receipt, station, step


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


@dataclass
class DemoReport:
    checks: list[Check] = field(default_factory=list)
    sections: dict[str, Any] = field(default_factory=dict)

    def add(self, name: str, ok: bool, detail: str = "") -> Check:
        check = Check(name, bool(ok), detail)
        self.checks.append(check)
        return check

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    def summary(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "passed": sum(1 for c in self.checks if c.ok),
            "failed": sum(1 for c in self.checks if not c.ok),
            "checks": [c.to_dict() for c in self.checks],
            "sections": self.sections,
        }


def _expect_denied(report: DemoReport, name: str, fn, expected_reason: str) -> None:
    try:
        fn()
    except ScreenDenied as exc:
        report.add(name, exc.reason == expected_reason,
                   f"denied with {exc.reason!r} ({exc.detail})")
        return
    except Exception as exc:  # noqa: BLE001 - report any unexpected error
        report.add(name, False, f"raised {type(exc).__name__}: {exc}")
        return
    report.add(name, False, f"expected ScreenDenied({expected_reason!r}) but action succeeded")


def build_main_venue(report: DemoReport) -> dict[str, Any]:
    """Route D + the shared public selection, plus read-back.  Returns the
    handles the axis/probe sections reuse."""
    lib = load_venue_library()
    cmap = {pid: content_of(lib, pid) for pid in lib.pages}

    controller = ScreenController()
    desk = TicketDesk(controller)
    desk.register_zone(ZONE_A, lib, sheet_id="SHEET-JIA",
                       title="甲活动区·问答提示单", promised_level=1, channel=PRIVATE)
    desk.register_zone(ZONE_B, lib, sheet_id="SHEET-YI",
                       title="乙活动区·公共问答提示单", promised_level=1, channel=PUBLIC)

    grant = controller.authorize_host(
        HOST, name="林澜（主持人）", zones=[ZONE_A, ZONE_B],
        screens=[PUB_SCREEN, PRIVATE_SCREEN], actions=ALL_ACTIONS)
    controller.authorize_host(HOST_AXIS, name="导播台（实验）", screens=[])

    controller.register_screen(PUB_SCREEN, PUBLIC, zone_id="",
                               label="馆内共用投屏")
    controller.register_screen(PRIVATE_SCREEN, PRIVATE, zone_id=ZONE_A,
                               label="甲区独立屏", device_id=PRIVATE_DEVICE)
    controller.devices.register_device(PRIVATE_DEVICE, ZONE_A,
                                       label="甲区私用屏-01", capacity=1, paired=True)

    # tickets: 甲 (owed one useful hint), 乙 (the named public-screen attendee,
    # still with a fresh history), 乙2 (a zone-B visitor who already narrowed
    # their history to {d,e} via a real Q2 pickup).
    jia = desk.register_ticket("T-JIA", ZONE_A, promised_level=1, holder="甲观众")
    yi1 = desk.register_ticket("T-YI1", ZONE_B, promised_level=1, holder="乙观众")
    yi2 = desk.register_ticket("T-YI2", ZONE_B, promised_level=1, holder="乙区老观众")

    yi2_issue = desk.issue("T-YI2", Q2)
    report.add("yi2-real-q2-pickup",
               yi2_issue.step is not None and yi2_issue.step.status == "spent"
               and yi2_issue.frame is not None
               and yi2_issue.frame.content == cmap["p_de"],
               f"YI2 Q2 -> {yi2_issue.step.status if yi2_issue.step else None} "
               f"{yi2_issue.frame.text if yi2_issue.frame else None}")

    jia_issue = desk.issue("T-JIA", Q1, channel=PRIVATE)
    report.add("jia-due-useful-hint",
               jia_issue.choice is not None and jia_issue.choice.useful
               and jia_issue.choice.safe and jia_issue.frame is not None
               and jia_issue.frame.content == cmap["p_cd"],
               f"JIA Q1 -> {jia_issue.step.status if jia_issue.step else None} "
               f"{jia_issue.frame.text if jia_issue.frame else None} "
               f"survivors {jia_issue.choice.survivors_before}->"
               f"{jia_issue.choice.survivors_after if jia_issue.choice else '?'}")

    # three real public-sheet records, material batches produced sequentially:
    #  T-PUB-BCD: only the broad BCD substitute material had arrived
    #  T-PUB-CDE: the CDE batch arrived (CD/DE still absent)
    #  T-PUB-DE : a normal Q2 primary DE delivery
    f_bcd, _r_bcd, _st_bcd, s_bcd = serve_real_frame(
        lib, Q1, withheld_contents=[cmap["p_cd"], cmap["p_cde"], cmap["p_de"]],
        ticket_id="T-PUB-BCD", zone_id=ZONE_B, controller=controller, channel=PUBLIC)
    f_cde, _r_cde, _st_cde, s_cde = serve_real_frame(
        lib, Q1, withheld_contents=[cmap["p_cd"], cmap["p_de"]],
        ticket_id="T-PUB-CDE", zone_id=ZONE_B, controller=controller, channel=PUBLIC)
    f_de, _r_de, _st_de, s_de = serve_real_frame(
        lib, Q2, withheld_contents=(),
        ticket_id="T-PUB-DE", zone_id=ZONE_B, controller=controller, channel=PUBLIC)
    report.add("public-records-are-real-deliveries",
               s_bcd.status == "answered" and f_bcd.content == cmap["p_bcd"]
               and s_cde.status == "answered" and f_cde.content == cmap["p_cde"]
               and s_de.status == "spent" and f_de.content == cmap["p_de"],
               "three public frames traced to real station ledger entries")

    # audience boundary for the shared screen: 乙 (fresh) + 乙2 (history {d,e})
    viewer_jia = Viewer("jia-1", ZONE_A, "T-JIA", receipt=jia.receipt,
                        device_id=PRIVATE_DEVICE, label="甲")
    viewer_yi1 = Viewer("yi-1", ZONE_B, "T-YI1", receipt=yi1.receipt, label="乙")
    viewer_yi2 = Viewer("yi-2", ZONE_B, "T-YI2", receipt=yi2.receipt, label="乙区老观众")
    scope_pub = AudienceScope.of(viewer_yi1, viewer_yi2, scope_id="SCOPE-PUB-1")
    scope_jia = AudienceScope.single(viewer_jia, "SCOPE-JIA-DEV")
    controller.set_audience(scope_pub)

    # ---- Route D: 甲 on the validated private device ---------------------
    lease = controller.devices.connect(PRIVATE_DEVICE, viewer_jia, scope_jia)
    report.add("private-device-validated", lease.slot_id and lease.ticket_id == "T-JIA",
               f"lease {lease.slot_id} on {PRIVATE_DEVICE} for {lease.viewer_id}")

    priv_out = controller.publish(PRIVATE_SCREEN, jia_issue.frame,
                                  host=grant, scope=scope_jia)
    report.add("route-d-jia-private-display",
               priv_out.ok and controller.screen_view(PRIVATE_SCREEN)["showing"]["text"]
               == "范围：C、D",
               f"private screen shows {controller.screen_view(PRIVATE_SCREEN)['showing']}")

    # ---- shared public screen: walk the ordered choices, boundary decides --
    pub_out = controller.select(PUB_SCREEN, [f_bcd, f_cde, f_de],
                                host=grant, scope=scope_pub)
    report.add("route-d-public-frame-is-boundary-legal",
               pub_out.ok and pub_out.frame is not None
               and pub_out.frame.frame_id == f_cde.frame_id,
               f"public selected {pub_out.frame.text if pub_out.frame else None} "
               f"(rejected {[r['reason'] for r in pub_out.rejected]})")
    report.add("privacy-rule-blocks-singleton-combination",
               any(r["frame_id"] == f_bcd.frame_id and r["reason"] == "reveals_answer"
                   for r in pub_out.rejected),
               "F_BCD + YI2 history {d,e} -> {d}: one answer, blocked at boundary")

    live_pub = controller.screen_view(PUB_SCREEN)["showing"]
    live_priv = controller.screen_view(PRIVATE_SCREEN)["showing"]
    report.add("host-sees-different-pictures",
               live_pub["text"] != live_priv["text"]
               and live_pub["text"] == "范围：C、D、E"
               and live_priv["text"] == "范围：C、D",
               f"public={live_pub['text']!r} private={live_priv['text']!r}")

    # ---- 撤屏 + 供当事人查阅 ----------------------------------------------
    controller.withdraw(PUB_SCREEN, grant)
    controller.withdraw(PRIVATE_SCREEN, grant)
    controller.devices.release(PRIVATE_DEVICE)
    report.add("withdraw-clears-screens",
               controller.screen_view(PUB_SCREEN)["showing"] is None
               and controller.screen_view(PRIVATE_SCREEN)["showing"] is None,
               "both screens blank after host withdraw")

    rb_jia = desk.readback("T-JIA")
    rb_yi2 = desk.readback("T-YI2")
    party_jia = controller.party_readback("T-JIA", viewer_jia)
    report.add("party-readback-own-history",
               [list(a) for a in rb_jia.survivors] == [["c"], ["d"]]
               and [list(a) for a in rb_yi2.survivors] == [["d"], ["e"]]
               and len(party_jia.frames) == 1
               and party_jia.frames[0].source_ticket == "T-JIA",
               f"JIA survivors={[list(a) for a in rb_jia.survivors]}; "
               f"YI2 survivors={[list(a) for a in rb_yi2.survivors]}")

    report.sections["route_d"] = {
        "public_live": "范围：C、D、E",
        "private_live": "范围：C、D",
        "public_publish_event": pub_out.event.to_dict() if pub_out.event else None,
        "audit": controller.audit(),
    }
    return {
        "lib": lib, "cmap": cmap, "controller": controller, "desk": desk,
        "grant": grant, "host_axis": controller.hosts.latest(HOST_AXIS),
        "frames": {"bcd": f_bcd, "cde": f_cde, "de": f_de, "jia": jia_issue.frame},
        "tickets": {"jia": jia, "yi1": yi1, "yi2": yi2},
        "viewers": {"jia": viewer_jia, "yi1": viewer_yi1, "yi2": viewer_yi2},
        "scopes": {"pub": scope_pub, "jia": scope_jia},
        "outcomes": {"pub": pub_out, "priv": priv_out},
    }


def run_public_route(report: DemoReport) -> dict[str, Any]:
    """Route P: one universal version on the public screen for every group,
    including a fresh 甲 with no private device."""
    lib = load_venue_library()
    controller = ScreenController()
    grant = controller.authorize_host(HOST, name="林澜（主持人）", screens=[PUB_SCREEN])
    controller.register_screen(PUB_SCREEN, PUBLIC, label="馆内共用投屏（通用版）")

    f_bcd, _r1, _s1, _ = serve_real_frame(
        lib, Q1, withheld_contents=[content_of(lib, "p_cd"),
                                    content_of(lib, "p_cde"),
                                    content_of(lib, "p_de")],
        ticket_id="T-PUB-BCD", zone_id=ZONE_B, controller=controller)
    # a real Q2 delivery gives YI2-P its narrowed {d,e} history (frame is DE)
    f_de_routep, r_yi2p, _s2, _ = serve_real_frame(
        lib, Q2, withheld_contents=(), ticket_id="T-YI2-P",
        zone_id=ZONE_B, controller=controller)
    # the universal CDE candidate is its own real Q1 record under the CDE batch
    f_cde_alt, _r3, _s3, _ = serve_real_frame(
        lib, Q1, withheld_contents=[content_of(lib, "p_cd"),
                                    content_of(lib, "p_de")],
        ticket_id="T-PUB-CDE", zone_id=ZONE_B, controller=controller)

    jia_p = Viewer("jia-p", ZONE_A, "T-JIA-P",
                   receipt=empty_receipt(lib, "T-JIA-P"), label="甲（仅公共屏）")
    yi1_p = Viewer("yi-1p", ZONE_B, "T-YI1-P",
                   receipt=empty_receipt(lib, "T-YI1-P"), label="乙")
    yi2_p = Viewer("yi-2p", ZONE_B, "T-YI2-P", receipt=r_yi2p, label="乙区老观众")
    scope = AudienceScope.of(jia_p, yi1_p, yi2_p, scope_id="SCOPE-PUBLIC-ALL")

    # ordered ticketing preference: finer broad BCD first, then CDE, then DE.
    out = controller.select(PUB_SCREEN, [f_bcd, f_cde_alt, f_de_routep],
                           host=grant, scope=scope)
    shown = controller.screen_view(PUB_SCREEN)["showing"]
    report.add("route-p-universal-display",
               out.ok and out.frame is not None and out.frame.frame_id == f_cde_alt.frame_id
               and shown["text"] == "范围：C、D、E",
               f"all groups share {shown}")
    # the universal frame is useful even to the fresh 甲 (5 -> 3 answers) and
    # safe for the narrowed YI2 ({d,e} -> {d,e}, two survive).
    verdict = controller.boundary.check(f_cde_alt, scope)
    report.add("route-p-promise-holds-for-every-group",
               verdict.allowed and all(v.allowed for v in verdict.viewer_verdicts),
               f"boundary={verdict.to_dict()}")
    controller.withdraw(PUB_SCREEN, grant)
    return {"controller": controller, "outcome": out}


def run_material_axis(report: DemoReport) -> None:
    """Controlled axis 1: only displayable material changes -> emitted frame
    changes (same audience, same question, same machinery)."""
    lib = load_venue_library()
    cmap = {pid: content_of(lib, pid) for pid in lib.pages}
    controller = ScreenController()
    grant = controller.authorize_host(HOST_AXIS, name="导播台（材料实验）", screens=[])
    controller.register_screen("AX-M1", PUBLIC, label="材料轴·第一批")
    controller.register_screen("AX-M2", PUBLIC, label="材料轴·第二批")
    viewer = Viewer("ax-m", ZONE_A, "T-AX-M", receipt=empty_receipt(lib, "T-AX-M"))
    scope = AudienceScope.single(viewer, "SCOPE-AX-MATERIAL")

    early, _r1, _s1, step1 = serve_real_frame(
        lib, Q1, withheld_contents=[cmap["p_cd"], cmap["p_cde"], cmap["p_de"]],
        ticket_id="T-AX-M-EARLY", zone_id=ZONE_A, controller=controller)
    late, _r2, _s2, step2 = serve_real_frame(
        lib, Q1, withheld_contents=(),
        ticket_id="T-AX-M-LATE", zone_id=ZONE_A, controller=controller)

    o1 = controller.publish("AX-M1", early, host=grant, scope=scope)
    o2 = controller.publish("AX-M2", late, host=grant, scope=scope)
    t1 = controller.screen_view("AX-M1")["showing"]["text"]
    t2 = controller.screen_view("AX-M2")["showing"]["text"]
    report.add("axis-material-changes-frame",
               o1.ok and o2.ok and early.content == cmap["p_bcd"]
               and late.content == cmap["p_cd"] and t1 != t2
               and step1.status == "answered" and step2.status == "answered",
               f"only material changed: early={t1!r} ({early.frame_id}) -> "
               f"late={t2!r} ({late.frame_id})")


def run_scope_axis(report: DemoReport, main: dict[str, Any]) -> None:
    """Controlled axis 2: only the current audience scope changes -> the first
    legal candidate in the same fixed ordered pool changes."""
    controller: ScreenController = main["controller"]
    grant = main["host_axis"]
    frames = [main["frames"]["bcd"], main["frames"]["cde"], main["frames"]["de"]]
    yi1 = main["viewers"]["yi1"]
    yi2 = main["viewers"]["yi2"]

    controller.register_screen("AX-S-NARROW", PUBLIC, label="观众轴·仅乙")
    controller.register_screen("AX-S-RICH", PUBLIC, label="观众轴·含历史观众")

    narrow = AudienceScope.single(yi1, "SCOPE-AX-NARROW")
    rich = AudienceScope.single(yi2, "SCOPE-AX-RICH")

    o_narrow = controller.select("AX-S-NARROW", frames, host=grant, scope=narrow)
    o_rich = controller.select("AX-S-RICH", frames, host=grant, scope=rich)
    tn = controller.screen_view("AX-S-NARROW")["showing"]["text"]
    tr = controller.screen_view("AX-S-RICH")["showing"]["text"]
    report.add("axis-scope-changes-frame",
               o_narrow.ok and o_rich.ok
               and o_narrow.frame.frame_id == main["frames"]["bcd"].frame_id
               and o_rich.frame.frame_id == main["frames"]["cde"].frame_id
               and tn != tr,
               f"same pool/materials, scope changed: narrow(乙 fresh)={tn!r} -> "
               f"rich(乙2 history {{d,e}})={tr!r}; BCD reveals for rich and is skipped")


def run_permission_probes(report: DemoReport, main: dict[str, Any]) -> None:
    """Negative gates: every unauthorized path is refused with a stable code."""
    controller: ScreenController = main["controller"]
    grant = main["grant"]
    frames = main["frames"]
    viewers = main["viewers"]

    stranger = controller.hosts.authorize("host-stranger", name="外来主持",
                                         screens=["OTHER-SCREEN"])

    _expect_denied(report, "probe-unknown-host",
                  lambda: controller.publish(PUB_SCREEN, frames["cde"],
                                              host="ghost-host",
                                              scope=main["scopes"]["pub"]),
                  "host_unknown")
    _expect_denied(report, "probe-host-screen-scope",
                  lambda: controller.publish(PUB_SCREEN, frames["cde"],
                                              host=stranger,
                                              scope=main["scopes"]["pub"]),
                  "host_not_authorized")
    _expect_denied(report, "probe-unknown-device",
                  lambda: controller.devices.connect("DEV-NOPE", viewers["jia"],
                                                      main["scopes"]["jia"]),
                  "unknown_device")

    controller.devices.register_device("DEV-B1", ZONE_B, label="乙区设备", paired=True)
    _expect_denied(report, "probe-device-zone-mismatch",
                  lambda: controller.devices.connect("DEV-B1", viewers["jia"],
                                                    main["scopes"]["jia"]),
                  "device_zone_mismatch")

    controller.devices.register_device("DEV-A2", ZONE_A, label="甲区设备2", capacity=1)
    _expect_denied(report, "probe-viewer-out-of-scope",
                  lambda: controller.devices.connect("DEV-A2", viewers["jia"],
                                                    main["scopes"]["pub"]),
                  "viewer_out_of_scope")

    controller.devices.register_device("DEV-A3", ZONE_A, label="甲区设备3", capacity=1)
    jia2 = Viewer("jia-2", ZONE_A, "T-JIA2",
                  receipt=empty_receipt(main["lib"], "T-JIA2"), label="甲第二人")
    scope_jia2 = AudienceScope.single(jia2, "SCOPE-JIA2")
    controller.devices.connect("DEV-A3", viewers["jia"], main["scopes"]["jia"])
    _expect_denied(report, "probe-no-vacancy",
                  lambda: controller.devices.connect("DEV-A3", jia2, scope_jia2),
                  "no_vacancy")
    controller.devices.release("DEV-A3")

    _expect_denied(report, "probe-private-frame-to-public",
                  lambda: controller.publish(PUB_SCREEN, frames["jia"],
                                              host=grant,
                                              scope=main["scopes"]["pub"]),
                  "channel_denied")

    # DEV-A1 lease was released during the main flow -> private frame has no
    # connected device slot.
    _expect_denied(report, "probe-private-screen-disconnected",
                  lambda: controller.publish(PRIVATE_SCREEN, frames["jia"],
                                              host=grant,
                                              scope=main["scopes"]["jia"]),
                  "device_not_connected")

    # reconnect DEV-A1 to jia-1, then try to cast another ticket's private frame
    controller.devices.connect(PRIVATE_DEVICE, viewers["jia"], main["scopes"]["jia"])
    other_private, _r, _st, _ = serve_real_frame(
        main["lib"], Q1, withheld_contents=(), ticket_id="T-JIA-OTHER",
        zone_id=ZONE_A, controller=controller, channel=PRIVATE)
    _expect_denied(report, "probe-shared-device-other-ticket",
                  lambda: controller.publish(PRIVATE_SCREEN, other_private,
                                              host=grant,
                                              scope=main["scopes"]["jia"]),
                  "owner_ticket_mismatch")
    controller.devices.release(PRIVATE_DEVICE)

    # the headline privacy refusal on a direct publish
    rich_yi2 = AudienceScope.single(viewers["yi2"], "SCOPE-PROBE-RICH")
    _expect_denied(report, "probe-boundary-reveal-direct",
                  lambda: controller.publish(PUB_SCREEN, frames["bcd"],
                                              host=grant, scope=rich_yi2),
                  "reveals_answer")

    # a party may only read its own ticket
    _expect_denied(report, "probe-readback-not-party",
                  lambda: controller.party_readback("T-JIA", viewers["yi2"]),
                  "not_party")


def run_demo(*, verbose: bool = True) -> DemoReport:
    """Run the complete 甲/乙 venue acceptance scenario and return the report."""
    report = DemoReport()
    main = build_main_venue(report)
    run_public_route(report)
    run_material_axis(report)
    run_scope_axis(report, main)
    run_permission_probes(report, main)

    report.sections["counts"] = {
        "frames_in_pool": len(main["controller"].frames),
        "audit_events": len(main["controller"].events),
        "checks_passed": sum(1 for c in report.checks if c.ok),
        "checks_failed": sum(1 for c in report.checks if not c.ok),
    }

    if verbose:
        print(render_demo_report(report))
    return report


def render_demo_report(report: DemoReport) -> str:
    lines = [
        "=" * 72,
        "hintdesk 场馆双问答·共用投屏 现场验收",
        "=" * 72,
    ]
    for check in report.checks:
        mark = "✓" if check.ok else "✗"
        lines.append(f"[{mark}] {check.name}")
        if check.detail:
            lines.append(f"      {check.detail}")
    lines.append("-" * 72)
    counts = report.sections.get("counts", {})
    lines.append(f"checks={counts.get('checks_passed')} passed / "
                 f"{counts.get('checks_failed')} failed; "
                 f"frames={counts.get('frames_in_pool')}; "
                 f"audit_events={counts.get('audit_events')}")
    lines.append("RESULT: " + ("ALL ACCEPTANCE CHECKS PASSED" if report.ok
                              else "SOME CHECKS FAILED"))
    lines.append("=" * 72)
    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover
    import sys
    sys.exit(0 if run_demo().ok else 1)
