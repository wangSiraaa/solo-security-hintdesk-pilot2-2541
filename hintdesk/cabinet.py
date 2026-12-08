"""External school cabinets (外校书柜 / 柜机).

A :class:`Cabinet` is the machine at a school that receives a published
workbook *credential* (:class:`hintdesk.publishing.Signoff`) together with
the edition's :class:`~hintdesk.content.Library`, and turns it into real
service:

* ``receive`` -- verify the 挂牌人's :class:`OperatorBadge` authority and the
  credential's signature/version/scope, enforce the cabinet's content
  restrictions, then **shelve** exactly the signed material range by building
  a live :class:`~hintdesk.station.Station` whose office can honour only that
  range (everything outside the scope is in the material ledger as withheld);
* ``activate`` -- **switch version** (换版), gated by the credential's
  ``effective_after`` window (the old compat cabinet may switch only after the
  evening class) and by the compat terminal's requirement for a complete
  centralized scope.  A refused switch returns a structured
  :class:`ApplyResult` with a reviewable reason and the missing range -- the
  terminal's clear 可领/欠交 result;
* ``lock_contents`` -- **lock withdrawn material** (锁住已撤材料) in the
  office ledger; future draws route around it while already-collected
  receipts stay replayable thanks to past-delivery grandfathering;
* ``ask`` / ``menu`` -- serve readers through the ordinary stations.  Each
  station keeps its own hand-over ledger and the cabinet keeps an audit
  chain, so every already-collected booklet has a复核able history;
* :class:`ReaderEndpoint` -- the reader-side face: only public Step records
  and menus.  It has no path to the truth, internal office notes, signing
  credentials, signatures, or pages that were never delivered (including
  unselected alternative pages).

:class:`CabinetFleet` aggregates several machines (e.g. the pre-class cabinet
and a second cabinet machine where the same ticket physically collects its
next page) and gives the two independent observation axes -- content-evidence
changes versus handler-duty changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .audit import (
    AuditLog, HANDLER_CHANGED, HANDLER_LOGGED_IN, MATERIAL_LOCKED,
    MATERIAL_SHELVED, READER_DELIVERY, VERSION_ACTIVATED, ACTIVATION_DENIED,
)
from .content import Library
from .desk import InnerOffice
from .engine import Step, content_of
from .publishing import (
    AuthorityError, OperatorBadge, SigningError, Signoff,
)
from .receipts import Receipt
from .station import OfficeRouteAdapter, Station
from .util import digest


class CabinetError(Exception):
    """A cabinet operation cannot be completed honestly."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(reason if not detail else f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


class CabinetAuthError(CabinetError):
    """The 挂牌人 badge is missing or not authorised for this cabinet."""


class CabinetRejected(CabinetError):
    """The received credential fails signature, version or scope policy."""


@dataclass(frozen=True)
class ReceivePolicy:
    """The cabinet's accepted versions and maximum received material range."""

    allowed_versions: frozenset[str] = frozenset()   # empty = any signed version
    allowed_contents: frozenset[str] | None = None   # None = no content cap
    require_full_for_switch: bool = True             # compat terminals switch on full scope
    allow_legacy_transition: bool = True             # keep serving the old active version


@dataclass
class Shelf:
    """One shelved edition on a cabinet: the credential, the restricted
    office/station, and the extra contents locked after shelving."""

    version_id: str
    library: Library
    signoff: Signoff
    station: Station
    office: InnerOffice
    locked: set[str] = field(default_factory=set)
    status: str = "shelved"          # shelved | active

    @property
    def scope_contents(self) -> frozenset[str]:
        return self.signoff.scope.contents


@dataclass(frozen=True)
class ApplyResult:
    """The clear outcome of a cabinet management action."""

    accepted: bool
    action: str
    reason: str = ""
    detail: str = ""
    version_id: str = ""
    missing: tuple[str, ...] = ()
    event_seq: int = -1

    def as_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted, "action": self.action,
            "reason": self.reason, "detail": self.detail,
            "version_id": self.version_id, "missing": list(self.missing),
            "event_seq": self.event_seq,
        }


class Cabinet:
    def __init__(self, cabinet_id: str, *, school: str = "",
                 kind: str = "standard", policy: ReceivePolicy | None = None,
                 log: AuditLog | None = None, clock: int = 0):
        self.cabinet_id = cabinet_id
        self.school = school
        self.kind = kind                    # "standard" | "compat"
        self.policy = policy or ReceivePolicy()
        self.log = log or AuditLog(owner=f"cabinet:{cabinet_id}")
        self.clock = clock
        self.handler: OperatorBadge | None = None
        self.shelves: dict[str, Shelf] = {}
        self.active_version: str | None = None
        self._digest_to_version: dict[str, str] = {}
        self.reader = ReaderEndpoint(self)

    # -- time and handler ---------------------------------------------------
    def set_time(self, tick: int) -> int:
        self.clock = int(tick)
        return self.clock

    def advance(self, ticks: int = 1) -> int:
        self.clock += int(ticks)
        return self.clock

    def login(self, badge: OperatorBadge) -> "AuditEvent":
        """Register (or change) the cabinet's 挂牌人 after verifying authority."""
        badge.verify(at=self.clock, cabinet_id=self.cabinet_id, action="handle")
        previous = self.handler.operator_id if self.handler else ""
        if previous and previous != badge.operator_id:
            event = self.log.append(
                HANDLER_CHANGED, actor=badge.operator_id, at=self.clock,
                target=self.cabinet_id,
                previous_operator=previous, new_operator=badge.operator_id,
                new_name=badge.name,
            )
        else:
            event = self.log.append(
                HANDLER_LOGGED_IN, actor=badge.operator_id, at=self.clock,
                target=self.cabinet_id, operator=badge.operator_id,
                name=badge.name,
            )
        self.handler = badge
        return event

    def _authorize(self, badge: OperatorBadge | None, action: str) -> OperatorBadge:
        badge = badge or self.handler
        if badge is None:
            raise CabinetAuthError(
                "no_handler", f"cabinet {self.cabinet_id!r} has no registered 挂牌人")
        try:
            badge.verify(at=self.clock, cabinet_id=self.cabinet_id, action=action)
        except AuthorityError as exc:
            raise CabinetAuthError(exc.reason, exc.detail) from exc
        return badge

    # -- receiving credentials and shelving ---------------------------------
    def receive(self, signoff: Signoff, library: Library,
                badge: OperatorBadge | None = None) -> Shelf:
        """Verify the凭件 and really shelve its signed material range."""
        handler = self._authorize(badge, "receive")
        try:
            signoff.verify()
        except SigningError as exc:
            self._reject(signoff.version_id, "receive", exc.reason, exc.detail,
                         handler.operator_id)
            raise CabinetRejected(exc.reason, exc.detail) from exc

        if signoff.library_digest != library.digest:
            reason, detail = ("library_digest_mismatch",
                              f"credential {signoff.library_digest[:12]} != "
                              f"library {library.digest[:12]}")
            self._reject(signoff.version_id, "receive", reason, detail,
                         handler.operator_id)
            raise CabinetRejected(reason, detail)
        if signoff.puzzle_id != library.puzzle_id:
            reason, detail = ("puzzle_mismatch", "credential and library differ")
            self._reject(signoff.version_id, "receive", reason, detail,
                         handler.operator_id)
            raise CabinetRejected(reason, detail)
        if not signoff.proof.credible:
            reason, detail = ("proof_not_credible",
                              "the curator proof does not back two pickups")
            self._reject(signoff.version_id, "receive", reason, detail,
                         handler.operator_id)
            raise CabinetRejected(reason, detail)

        lib_contents = frozenset(content_of(library, pid) for pid in library.pages)
        outside = signoff.scope.contents - lib_contents
        if outside:
            reason, detail = ("scope_unknown_content",
                               f"scope references {len(outside)} content(s) absent "
                               "from the library")
            self._reject(signoff.version_id, "receive", reason, detail,
                         handler.operator_id)
            raise CabinetRejected(reason, detail)

        if self.policy.allowed_versions and \
                signoff.version_id not in self.policy.allowed_versions:
            reason, detail = ("version_not_allowed",
                              f"cabinet {self.cabinet_id!r} accepts only "
                              f"{sorted(self.policy.allowed_versions)}")
            self._reject(signoff.version_id, "receive", reason, detail,
                         handler.operator_id)
            raise CabinetRejected(reason, detail)
        if self.policy.allowed_contents is not None and \
                not signoff.scope.contents <= self.policy.allowed_contents:
            reason, detail = ("content_out_of_policy",
                              "the signed material range exceeds this cabinet's "
                              "received-content restriction")
            self._reject(signoff.version_id, "receive", reason, detail,
                         handler.operator_id)
            raise CabinetRejected(reason, detail)

        shelf = self._build_shelf(signoff, library)
        self.shelves[signoff.version_id] = shelf
        self._digest_to_version[library.digest] = signoff.version_id
        event = self.log.append(
            MATERIAL_SHELVED, actor=handler.operator_id, at=self.clock,
            target=self.cabinet_id, version=signoff.version_id,
            library_digest=library.digest, scope_digest=signoff.scope.digest(),
            scope_label=signoff.scope.label, scope_kind=signoff.scope_kind,
            contents=sorted(signoff.scope.contents), scope_size=signoff.scope.size,
            signoff_id=signoff.signoff_id, signer=signoff.signer_id,
            proof_id=signoff.proof.proof_id,
        )
        return shelf

    def _reject(self, version_id: str, action: str, reason: str, detail: str,
                actor: str) -> AuditEvent:
        return self.log.append(
            "credential_rejected", actor=actor, at=self.clock,
            target=self.cabinet_id, version=version_id, action=action,
            accepted=False, reason=reason, detail=detail,
        )

    def _build_shelf(self, signoff: Signoff, library: Library) -> Shelf:
        # The cabinet honours exactly the signed range: every page content
        # outside the scope is in the material ledger as withheld.
        all_contents = frozenset(content_of(library, pid) for pid in library.pages)
        withheld = all_contents - signoff.scope.contents
        office = InnerOffice(library, withheld=withheld)
        station = Station(OfficeRouteAdapter(office))
        return Shelf(version_id=signoff.version_id, library=library,
                     signoff=signoff, station=station, office=office)

    # -- version switching (换版) ------------------------------------------
    def activate(self, version_id: str, badge: OperatorBadge | None = None,
                 *, at: int | str | None = None) -> ApplyResult:
        handler = self._authorize(badge, "switch")
        tick = self.clock if at is None else int(at)
        shelf = self.shelves.get(version_id)
        if shelf is None:
            ev = self.log.append(
                ACTIVATION_DENIED, actor=handler.operator_id, at=tick,
                target=self.cabinet_id, version=version_id, action="activate",
                accepted=False, reason="version_not_shelved",
            )
            return ApplyResult(False, "activate", "version_not_shelved",
                               f"no signed credential for {version_id!r} is on "
                               f"cabinet {self.cabinet_id!r}",
                               version_id, event_seq=ev.seq)

        so = shelf.signoff
        if so.effective_after is not None and tick < so.effective_after:
            ev = self.log.append(
                ACTIVATION_DENIED, actor=handler.operator_id, at=tick,
                target=self.cabinet_id, version=version_id, action="activate",
                accepted=False, reason="gate_closed",
                effective_after=so.effective_after,
            )
            return ApplyResult(False, "activate", "gate_closed",
                               f"version may not switch before tick "
                               f"{so.effective_after} (current {tick})",
                               version_id, event_seq=ev.seq)

        required = frozenset(
            content_of(shelf.library, pid) for pid in shelf.library.pages
        )
        missing = so.scope.missing(required) if (
            self.kind == "compat" and self.policy.require_full_for_switch
        ) else frozenset()
        if missing:
            ev = self.log.append(
                ACTIVATION_DENIED, actor=handler.operator_id, at=tick,
                target=self.cabinet_id, version=version_id, action="activate",
                accepted=False, reason="scope_shortfall",
                missing=sorted(missing), scope_kind=so.scope_kind,
            )
            return ApplyResult(
                False, "activate", "scope_shortfall",
                f"compat cabinet {self.cabinet_id!r} needs the full centralized "
                f"scope; {len(missing)} signed content range(s) are missing",
                version_id, missing=tuple(sorted(missing)), event_seq=ev.seq)

        self.active_version = version_id
        shelf.status = "active"
        ev = self.log.append(
            VERSION_ACTIVATED, actor=handler.operator_id, at=tick,
            target=self.cabinet_id, version=version_id,
            library_digest=shelf.library.digest, scope_kind=so.scope_kind,
            scope_digest=so.scope.digest(),
        )
        return ApplyResult(True, "activate", version_id=version_id,
                           event_seq=ev.seq)

    # -- locking withdrawn material (锁住已撤材料) -------------------------
    def lock_contents(self, version_id: str, contents: Iterable[str], *,
                      reason: str = "material withdrawn within window",
                      badge: OperatorBadge | None = None) -> AuditEvent:
        handler = self._authorize(badge, "lock")
        shelf = self.shelves.get(version_id)
        if shelf is None:
            raise CabinetError("version_not_shelved",
                               f"cannot lock material on unshelved {version_id!r}")
        locked = tuple(dict.fromkeys(contents))
        for c in locked:
            shelf.office.withhold(c, note=reason)
            shelf.locked.add(c)
        return self.log.append(
            MATERIAL_LOCKED, actor=handler.operator_id, at=self.clock,
            target=self.cabinet_id, version=version_id,
            contents=sorted(locked), reason=reason,
            locked_total=sorted(shelf.locked),
        )

    # -- reader service -----------------------------------------------------
    def _shelf_for_receipt(self, receipt: Receipt) -> Shelf:
        vid = self._digest_to_version.get(receipt.library)
        if vid is None:
            raise CabinetError(
                "wrong_library",
                f"cabinet {self.cabinet_id!r} holds no edition with digest "
                f"{receipt.library[:12]!r}")
        return self.shelves[vid]

    def open_ticket(self, ticket: str, version_id: str | None = None) -> Receipt:
        if version_id is None:
            version_id = self.active_version
        if version_id is None or version_id not in self.shelves:
            raise CabinetError("no_active_version",
                               f"cabinet {self.cabinet_id!r} has no active edition")
        return self.shelves[version_id].station.open(ticket)

    def menu(self, receipt: Receipt) -> list[dict]:
        return self._shelf_for_receipt(receipt).station.menu(receipt)

    def ask(self, receipt: Receipt, wording: str
            ) -> tuple[Receipt, Step | None, str]:
        shelf = self._shelf_for_receipt(receipt)
        new_receipt, step, note = shelf.station.ask(receipt, wording)
        if step is not None and step.delivered_flag:
            self.log.append(
                READER_DELIVERY, actor="reader", at=self.clock,
                target=self.cabinet_id, ticket=receipt.ticket,
                version=shelf.version_id, wording=wording,
                status=step.status, content=step.content,
            )
        return new_receipt, step, note

    # -- reviewable history for collected booklets --------------------------
    def handed_over(self, ticket: str | None = None,
                   version_id: str | None = None) -> list[dict[str, Any]]:
        """Every page this cabinet physically handed out, with edition."""
        out: list[dict[str, Any]] = []
        for vid, shelf in self.shelves.items():
            if version_id is not None and vid != version_id:
                continue
            for entry in shelf.station.handed_over(ticket):
                out.append({"cabinet_id": self.cabinet_id, "school": self.school,
                            "version_id": vid, **entry})
        return out

    def booklet_history(self, ticket: str) -> list[dict[str, Any]]:
        """The复核able hand-over history of one collected booklet/ticket."""
        return self.handed_over(ticket=ticket)

    def audit_report(self) -> dict[str, Any]:
        return {
            "cabinet_id": self.cabinet_id, "school": self.school,
            "kind": self.kind, "clock": self.clock,
            "handler": self.handler.operator_id if self.handler else "",
            "active_version": self.active_version or "",
            "chains_valid": self.log.verify_chain(),
            "events": self.log.to_json()["events"],
            "handed_over": self.handed_over(),
        }


class ReaderEndpoint:
    """The reader-side face of a cabinet.

    Only the public record surface is reachable: opening a ticket, the menu
    and asking a question.  The endpoint keeps bound callbacks only -- it
    holds no reference to the cabinet's shelves, library truth, office notes,
    signing credentials or audit log -- so an empty signature, an internal
    answer key or an unselected alternative page cannot be obtained through
    the reader end.
    """

    __slots__ = ("_open", "_menu", "_ask")

    def __init__(self, cabinet: "Cabinet"):
        self._open = cabinet.open_ticket
        self._menu = cabinet.menu
        self._ask = cabinet.ask

    def open(self, ticket: str, version_id: str | None = None) -> Receipt:
        return self._open(ticket, version_id)

    def menu(self, receipt: Receipt) -> list[dict]:
        return self._menu(receipt)

    def ask(self, receipt: Receipt, wording: str) -> tuple[Receipt, Step | None, str]:
        return self._ask(receipt, wording)

    @staticmethod
    def pages_taken(receipt: Receipt) -> list[dict]:
        return receipt.delivered_pages()


class CabinetFleet:
    """Several cabinet machines serving one supply chain (cross-machine)."""

    def __init__(self) -> None:
        self.cabinets: list[Cabinet] = []

    def register(self, cabinet: Cabinet) -> Cabinet:
        self.cabinets.append(cabinet)
        return cabinet

    def handed_over(self, ticket: str | None = None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for cab in self.cabinets:
            out.extend(cab.handed_over(ticket))
        return out

    def booklet_history(self, ticket: str) -> list[dict[str, Any]]:
        return self.handed_over(ticket)

    def observations(self) -> dict[str, list[tuple[str, Any]]]:
        """The two independently observable change axes across all machines."""
        content: list[tuple[str, Any]] = []
        duty: list[tuple[str, Any]] = []
        for cab in self.cabinets:
            for event in cab.log.content_changes():
                content.append((cab.cabinet_id, event))
            for event in cab.log.duty_changes():
                duty.append((cab.cabinet_id, event))
        return {"content": content, "duty": duty}

    def verify_chains(self) -> bool:
        return all(cab.log.verify_chain() for cab in self.cabinets)

    def find(self, cabinet_id: str) -> Cabinet:
        for cab in self.cabinets:
            if cab.cabinet_id == cabinet_id:
                return cab
        raise CabinetError("unknown_cabinet", cabinet_id)


def credential_fingerprint(signoff: Signoff) -> str:
    """A short stable id for a received凭件 (used in receipts/records)."""
    return digest(signoff.to_json())[:16]
