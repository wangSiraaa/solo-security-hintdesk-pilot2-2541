"""Append-only, hash-chained audit history for publication and cabinets.

Every management action -- a proof issued, a sign-off created, a credential
received, material shelved, a version switched, material locked, or the
cabinet's registered handler (挂牌人) changed -- is recorded as an
``AuditEvent``.  Events are chained by a digest so a review can tell whether
the history was tampered with, and the two kinds of change the task asks to
observe independently live in distinct event kinds:

* content-evidence changes (``proof_issued``, ``signoff_created``,
  ``material_shelved``, ``version_activated``, ``material_locked``, ...)
  carry the version/library/scope evidence;
* duty changes (``handler_logged_in``, ``handler_changed``) carry only the
  operator dimension.

A handler swap therefore appends a duty event and nothing about content, and
publishing new content appends content events even when the handler is the
same person.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from .util import digest


# Event kinds -- the independent observation axes.
PROOF_ISSUED = "proof_issued"
SIGNOFF_CREATED = "signoff_created"
CREDENTIAL_REJECTED = "credential_rejected"
HANDLER_LOGGED_IN = "handler_logged_in"
HANDLER_CHANGED = "handler_changed"
MATERIAL_SHELVED = "material_shelved"
VERSION_ACTIVATED = "version_activated"
ACTIVATION_DENIED = "activation_denied"
MATERIAL_LOCKED = "material_locked"
READER_DELIVERY = "reader_delivery"

CONTENT_KINDS = frozenset({
    PROOF_ISSUED, SIGNOFF_CREATED, CREDENTIAL_REJECTED, MATERIAL_SHELVED,
    VERSION_ACTIVATED, ACTIVATION_DENIED, MATERIAL_LOCKED,
})
DUTY_KINDS = frozenset({HANDLER_LOGGED_IN, HANDLER_CHANGED})


@dataclass(frozen=True)
class AuditEvent:
    seq: int
    kind: str
    at: int | str
    actor: str
    target: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    prev: str = ""
    digest: str = ""

    def body(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "kind": self.kind,
            "at": self.at,
            "actor": self.actor,
            "target": self.target,
            "payload": self.payload,
            "prev": self.prev,
        }

    def compute_digest(self) -> str:
        return digest(self.body())

    def signed_copy(self) -> "AuditEvent":
        return AuditEvent(
            seq=self.seq, kind=self.kind, at=self.at, actor=self.actor,
            target=self.target, payload=dict(self.payload), prev=self.prev,
            digest=self.compute_digest(),
        )

    def to_json(self) -> dict[str, Any]:
        out = self.body()
        out["digest"] = self.digest
        return out

    @staticmethod
    def from_json(d: Mapping[str, Any]) -> "AuditEvent":
        return AuditEvent(
            seq=int(d["seq"]), kind=d["kind"], at=d["at"], actor=d.get("actor", ""),
            target=d.get("target", ""), payload=dict(d.get("payload", {})),
            prev=d.get("prev", ""), digest=d.get("digest", ""),
        )

    @property
    def is_content_change(self) -> bool:
        return self.kind in CONTENT_KINDS

    @property
    def is_duty_change(self) -> bool:
        return self.kind in DUTY_KINDS


class AuditLog:
    """An ordered, digest-chained event log owned by one desk or cabinet."""

    def __init__(self, owner: str = ""):
        self.owner = owner
        self._events: list[AuditEvent] = []

    # -- writing ------------------------------------------------------------
    def append(self, kind: str, *, actor: str = "", at: int | str = 0,
               target: str = "", **payload: Any) -> AuditEvent:
        seq = len(self._events)
        prev = self._events[-1].digest if self._events else ""
        event = AuditEvent(
            seq=seq, kind=kind, at=at, actor=actor, target=target,
            payload=dict(payload), prev=prev,
        ).signed_copy()
        self._events.append(event)
        return event

    # -- reading ------------------------------------------------------------
    def events(self, kind: str | None = None) -> tuple[AuditEvent, ...]:
        out = self._events
        if kind is not None:
            out = [e for e in out if e.kind == kind]
        return tuple(out)

    def all(self) -> tuple[AuditEvent, ...]:
        return tuple(self._events)

    def content_changes(self) -> tuple[AuditEvent, ...]:
        return tuple(e for e in self._events if e.is_content_change)

    def duty_changes(self) -> tuple[AuditEvent, ...]:
        return tuple(e for e in self._events if e.is_duty_change)

    def kinds(self) -> tuple[str, ...]:
        return tuple(e.kind for e in self._events)

    def __len__(self) -> int:
        return len(self._events)

    def __iter__(self) -> Iterable[AuditEvent]:
        return iter(self._events)

    # -- verification / serialisation --------------------------------------
    def verify_chain(self) -> bool:
        """Recompute every link; a single tampered event breaks the chain."""
        prev = ""
        for e in self._events:
            if e.prev != prev:
                return False
            if e.digest != e.compute_digest():
                return False
            prev = e.digest
        return True

    def to_json(self) -> dict[str, Any]:
        return {"owner": self.owner, "events": [e.to_json() for e in self._events]}

    @staticmethod
    def from_json(d: Mapping[str, Any]) -> "AuditLog":
        log = AuditLog(owner=d.get("owner", ""))
        for raw in d.get("events", []):
            log._events.append(AuditEvent.from_json(raw))
        return log
